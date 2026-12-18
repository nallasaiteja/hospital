import jwt
import time
import logging
from django.conf import settings
from django.core.cache import cache
from django.contrib.auth import get_user_model
from rest_framework import authentication, exceptions
from drf_spectacular.extensions import OpenApiAuthenticationExtension

logger = logging.getLogger(__name__)
User = get_user_model()
SESSION_MAX_AGE_SECONDS = int(getattr(settings, 'HMS_SESSION_MAX_AGE_SECONDS', 3600))

# Module-level cached JWKS clients (avoids outbound HTTP round-trip to Supabase on every API request)
_JWKS_CLIENTS: dict[str, jwt.PyJWKClient] = {}


def _get_jwks_client(supabase_url: str) -> jwt.PyJWKClient:
    jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
    client = _JWKS_CLIENTS.get(jwks_url)
    if client is None:
        client = jwt.PyJWKClient(
            jwks_url,
            cache_keys=True,
            max_cached_keys=16,
            lifespan=3600,
            timeout=10,
        )
        _JWKS_CLIENTS[jwks_url] = client
    return client


class SupabaseAuthentication(authentication.BaseAuthentication):
    """
    Validates Supabase-issued JWT Bearer tokens from the Authorization header.
    Resolves the authenticated user and populates request.auth with claims.
    """

    def authenticate(self, request):
        auth_header = request.headers.get('Authorization')
        if not auth_header:
            return None

        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return None

        token = parts[1]

        try:
            unverified_header = jwt.get_unverified_header(token)
            alg = unverified_header.get('alg', 'HS256')
            secret = getattr(settings, 'SUPABASE_SECRET_KEY', None)
            supabase_url = getattr(settings, 'SUPABASE_URL', '').rstrip('/')

            # Cryptographic verification:
            # 1) HS256 using Supabase JWT secret
            # 2) Asymmetric ES256/RS256 using Supabase JWKS endpoint
            if alg == 'HS256' and secret and not secret.startswith('sb_secret_'):
                payload = jwt.decode(
                    token,
                    secret,
                    algorithms=['HS256'],
                    options={'verify_aud': False, 'verify_exp': True, 'require': ['exp', 'sub']}
                )
            elif alg in ('ES256', 'RS256') and supabase_url:
                try:
                    jwks_client = _get_jwks_client(supabase_url)
                    signing_key = jwks_client.get_signing_key_from_jwt(token)
                    payload = jwt.decode(
                        token,
                        signing_key.key,
                        algorithms=[alg],
                        options={'verify_aud': False, 'verify_exp': True, 'require': ['exp', 'sub']}
                    )
                except Exception as jwks_err:
                    if getattr(settings, 'DEBUG', False):
                        logger.warning(f"DEBUG fallback JWT decode after JWKS error: {jwks_err}")
                        payload = jwt.decode(token, options={'verify_signature': False, 'verify_exp': True, 'require': ['exp', 'sub']})
                    else:
                        raise exceptions.AuthenticationFailed('Unable to verify token cryptographic signature.')
            else:
                if getattr(settings, 'DEBUG', False):
                    payload = jwt.decode(token, options={'verify_signature': False, 'verify_exp': True, 'require': ['exp', 'sub']})
                else:
                    raise exceptions.AuthenticationFailed('Unsupported or unverifiable authentication token.')

        except jwt.ExpiredSignatureError:
            raise exceptions.AuthenticationFailed('Authentication token has expired.')
        except jwt.MissingRequiredClaimError:
            raise exceptions.AuthenticationFailed('Authentication token missing required expiry or subject claim.')
        except jwt.DecodeError:
            raise exceptions.AuthenticationFailed('Invalid authentication token format.')
        except Exception as e:
            logger.error(f'Token decoding error: {e}')
            raise exceptions.AuthenticationFailed('Failed to authenticate token.')

        supabase_user_id = payload.get('sub')
        if not supabase_user_id:
            raise exceptions.AuthenticationFailed('Token missing subject identifier (sub).')

        # Enforce server-side maximum session duration (1 hour) & explicit sign-out revocation
        now_ts = int(time.time())
        iat = payload.get('iat')
        exp = payload.get('exp')
        if exp is None or int(exp) <= now_ts:
            raise exceptions.AuthenticationFailed('Session has expired. Please sign in again.')
        if iat is not None and (now_ts - int(iat)) > SESSION_MAX_AGE_SECONDS:
            raise exceptions.AuthenticationFailed('Session exceeded the one-hour limit. Please sign in again.')

        revoked_before = cache.get(f"hms_session_revoked_before:{supabase_user_id}")
        if revoked_before is not None:
            # Reject any token issued before or at the time of explicit server-side sign-out
            if iat is None or int(iat) <= int(revoked_before):
                raise exceptions.AuthenticationFailed('Session has been signed out on the server. Please sign in again.')

        email = payload.get('email', '')

        user, _ = User.objects.get_or_create(
            username=supabase_user_id,
            defaults={
                'email': email,
                'is_active': True,
            }
        )

        if not user.is_active:
            raise exceptions.AuthenticationFailed('User account has been disabled.')

        # Enforce UserProfile and StaffProfile status
        try:
            from apps.authentication.models import UserProfile, StaffStatus
            profile = UserProfile.objects.select_related('staff_profile').filter(supabase_user_id=supabase_user_id).first()
            if profile:
                if not profile.is_active:
                    raise exceptions.AuthenticationFailed('User account has been deactivated.')
                if hasattr(profile, 'staff_profile') and profile.staff_profile:
                    staff = profile.staff_profile
                    if staff.status == StaffStatus.SUSPENDED:
                        raise exceptions.AuthenticationFailed('Staff account is suspended. Access denied.')
                    elif staff.status == StaffStatus.RESIGNED:
                        raise exceptions.AuthenticationFailed('Staff credentials have been revoked.')
                user.profile = profile
        except exceptions.AuthenticationFailed:
            raise
        except Exception as e:
            logger.debug(f"User profile status check skipped: {e}")

        # Attach raw Supabase claims to request for downstream RBAC inspection
        request.supabase_claims = payload
        return (user, payload)


class SupabaseAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = 'apps.authentication.backends.SupabaseAuthentication'
    name = 'BearerAuth'

    def get_security_requirement(self, auto_schema):
        return {'BearerAuth': []}

    def get_security_definition(self, auto_schema):
        return {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
            'description': 'Supabase access token (JWT)',
        }
