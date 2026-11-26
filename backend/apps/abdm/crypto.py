import base64
import hashlib
import hmac
import os
import re
from django.conf import settings


def _derive_key_bytes() -> bytes:
    raw = os.getenv('ABDM_ENCRYPTION_KEY') or getattr(settings, 'SECRET_KEY', 'abdm-dev-fallback-key')
    return hashlib.sha256(raw.encode('utf-8')).digest()


def _fernet_instance():
    try:
        from cryptography.fernet import Fernet
        key = base64.urlsafe_b64encode(_derive_key_bytes())
        return Fernet(key)
    except ImportError:
        return None


def encrypt_sensitive(value: str) -> str:
    """
    Encrypts sensitive ABHA numbers or ABDM client credentials for protected storage at rest.
    """
    if not value:
        return ''
    f = _fernet_instance()
    if f is not None:
        return 'fernet:' + f.encrypt(value.encode('utf-8')).decode('utf-8')
    # Fallback XOR+HMAC stream only if cryptography package is unavailable
    key = _derive_key_bytes()
    data = value.encode('utf-8')
    xored = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
    sig = hmac.new(key, xored, hashlib.sha256).hexdigest()[:16]
    return f"encv1:{sig}:{base64.urlsafe_b64encode(xored).decode('utf-8')}"


def decrypt_sensitive(token: str) -> str:
    if not token:
        return ''
    if token.startswith('fernet:'):
        f = _fernet_instance()
        if f is None:
            return ''
        return f.decrypt(token[len('fernet:'):].encode('utf-8')).decode('utf-8')
    if token.startswith('encv1:'):
        _, sig, b64 = token.split(':', 2)
        key = _derive_key_bytes()
        xored = base64.urlsafe_b64decode(b64.encode('utf-8'))
        expected = hmac.new(key, xored, hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, expected):
            raise ValueError('Integrity verification failed for encrypted ABDM field.')
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(xored)).decode('utf-8')
    return token


def hash_abha_number(abha_number: str) -> str:
    """
    Deterministic HMAC-SHA256 blind index for ABHA number uniqueness & lookup without storing plaintext.
    """
    normalized = normalize_abha_number(abha_number)
    if not normalized:
        return ''
    return hmac.new(_derive_key_bytes(), normalized.encode('utf-8'), hashlib.sha256).hexdigest()


def normalize_abha_number(abha_number: str) -> str:
    digits = re.sub(r'\D', '', abha_number or '')
    if len(digits) != 14:
        return ''
    return f"{digits[0:2]}-{digits[2:6]}-{digits[6:10]}-{digits[10:14]}"


def mask_abha_number(abha_number: str) -> str:
    normalized = normalize_abha_number(abha_number)
    if not normalized:
        return ''
    return f"XX-XXXX-XXXX-{normalized[-4:]}"


def scrub_audit_details(details: dict) -> dict:
    """
    Removes any forbidden secret keys (OTP, Aadhaar, accessToken, clientSecret, password)
    before persisting to ABDMAuditLog.
    """
    if not isinstance(details, dict):
        return {}
    forbidden = ('otp', 'aadhaar', 'aadhar', 'secret', 'token', 'password', 'private_key', 'authorization')
    cleaned = {}
    for k, v in details.items():
        if any(bad in str(k).lower() for bad in forbidden):
            cleaned[k] = '[REDACTED]'
        elif isinstance(v, dict):
            cleaned[k] = scrub_audit_details(v)
        else:
            cleaned[k] = v
    return cleaned
