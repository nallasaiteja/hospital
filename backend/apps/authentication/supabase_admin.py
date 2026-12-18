"""
Supabase Auth Admin helper for creating/updating staff & hospital admin credentials
and resetting employee passwords directly in Supabase Auth.
"""

import json
import logging
import secrets
import string
import urllib.error
import urllib.request
import uuid
from typing import Optional, Tuple

from django.conf import settings

logger = logging.getLogger(__name__)


def generate_secure_password(prefix: str = 'Merugu') -> str:
    """Generate a memorable, strong unique password like Merugu@7K4m9X."""
    alphabet = string.ascii_letters + string.digits
    token = ''.join(secrets.choice(alphabet) for _ in range(7))
    digit = secrets.choice(string.digits)
    upper = secrets.choice(string.ascii_uppercase)
    return f"{prefix}@{upper}{digit}{token}"


def _supabase_headers() -> Tuple[str, dict]:
    supabase_url = (getattr(settings, 'SUPABASE_URL', '') or '').rstrip('/')
    secret_key = getattr(settings, 'SUPABASE_SECRET_KEY', '') or ''
    if not supabase_url or not secret_key or supabase_url.startswith('https://placeholder'):
        return '', {}
    return supabase_url, {
        'apikey': secret_key,
        'Authorization': f'Bearer {secret_key}',
        'Content-Type': 'application/json',
    }


def _find_supabase_user_by_email(supabase_url: str, headers: dict, email: str) -> Optional[str]:
    try:
        req = urllib.request.Request(
            f"{supabase_url}/auth/v1/admin/users?per_page=1000",
            headers=headers,
            method='GET',
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
            target = email.lower().strip()
            for u in data.get('users', []):
                if (u.get('email') or '').lower().strip() == target:
                    return u.get('id')
    except Exception as exc:
        logger.warning(f"Could not lookup Supabase user by email ({email}): {exc}")
    return None


def create_or_update_supabase_user(
    email: str,
    password: str,
    first_name: str = '',
    last_name: str = '',
    role: str = '',
) -> Tuple[uuid.UUID, bool]:
    """
    Creates a confirmed Supabase Auth user with email + password (or updates password if email already exists).
    Returns (supabase_user_uuid, synced_with_supabase: bool).
    """
    clean_email = email.lower().strip()
    supabase_url, headers = _supabase_headers()
    if not supabase_url:
        return uuid.uuid4(), False

    payload = {
        'email': clean_email,
        'password': password,
        'email_confirm': True,
        'user_metadata': {
            'first_name': first_name,
            'last_name': last_name,
            'role': role,
        },
    }

    # Try creating first
    try:
        req = urllib.request.Request(
            f"{supabase_url}/auth/v1/admin/users",
            data=json.dumps(payload).encode('utf-8'),
            headers=headers,
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            created = json.loads(resp.read().decode())
            return uuid.UUID(str(created['id'])), True
    except urllib.error.HTTPError as http_err:
        # User may already exist in Supabase Auth -> look up and update password
        if http_err.code in (400, 409, 422):
            existing_id = _find_supabase_user_by_email(supabase_url, headers, clean_email)
            if existing_id:
                ok = reset_supabase_user_password(existing_id, password, email=clean_email)
                return uuid.UUID(str(existing_id)), ok
        logger.warning(f"Supabase create user failed ({http_err.code}) for {clean_email}: {http_err}")
        return uuid.uuid4(), False
    except Exception as exc:
        logger.warning(f"Supabase create user error for {clean_email}: {exc}")
        return uuid.uuid4(), False


def reset_supabase_user_password(
    supabase_user_id,
    new_password: str,
    email: Optional[str] = None,
) -> bool:
    """
    Resets an existing Supabase Auth user's password via Admin API.
    If the UUID is not found in Supabase and `email` is provided, looks up by email.
    """
    supabase_url, headers = _supabase_headers()
    if not supabase_url:
        return False

    uid_str = str(supabase_user_id)
    body = json.dumps({'password': new_password, 'email_confirm': True}).encode('utf-8')

    try:
        req = urllib.request.Request(
            f"{supabase_url}/auth/v1/admin/users/{uid_str}",
            data=body,
            headers=headers,
            method='PUT',
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as http_err:
        if http_err.code == 404 and email:
            existing_id = _find_supabase_user_by_email(supabase_url, headers, email)
            if existing_id:
                try:
                    req2 = urllib.request.Request(
                        f"{supabase_url}/auth/v1/admin/users/{existing_id}",
                        data=body,
                        headers=headers,
                        method='PUT',
                    )
                    with urllib.request.urlopen(req2, timeout=15) as resp2:
                        return 200 <= resp2.status < 300
                except Exception as exc2:
                    logger.warning(f"Supabase fallback password reset failed for {email}: {exc2}")
        logger.warning(f"Supabase password reset failed ({http_err.code}) for {uid_str}: {http_err}")
        return False
    except Exception as exc:
        logger.warning(f"Supabase password reset error for {uid_str}: {exc}")
        return False
