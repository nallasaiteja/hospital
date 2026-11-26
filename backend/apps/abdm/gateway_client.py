import json
import uuid
import urllib.request
import urllib.error
from datetime import datetime, timezone
from apps.abdm.models import ABDMEnvironment
from apps.abdm.crypto import normalize_abha_number, mask_abha_number


class ABDMGatewayError(Exception):
    def __init__(self, message, status_code=502, code='ABDM_GATEWAY_ERROR'):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class ABDMGatewayClient:
    """
    Official Government of India ABDM v3 Gateway & ABHA API Client.
    Supports Sandbox (dev.abdm.gov.in / abhasbx.abdm.gov.in) and Production environments.
    Never logs client secrets, OTPs, Aadhaar numbers, or bearer tokens.
    """
    SANDBOX_GATEWAY_BASE = 'https://dev.abdm.gov.in'
    SANDBOX_ABHA_BASE = 'https://abhasbx.abdm.gov.in/abha/api'
    PROD_GATEWAY_BASE = 'https://live.abdm.gov.in'
    PROD_ABHA_BASE = 'https://abha.abdm.gov.in/abha/api'

    def __init__(self, config):
        self.config = config
        self.is_prod = (config.environment == ABDMEnvironment.PRODUCTION) if config else False
        self.gateway_base = self.PROD_GATEWAY_BASE if self.is_prod else self.SANDBOX_GATEWAY_BASE
        self.abha_base = self.PROD_ABHA_BASE if self.is_prod else self.SANDBOX_ABHA_BASE
        self.cm_id = 'abdm' if self.is_prod else 'sbx'

    def _build_headers(self, access_token=None):
        headers = {
            'Content-Type': 'application/json',
            'REQUEST-ID': str(uuid.uuid4()),
            'TIMESTAMP': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z',
            'X-CM-ID': self.cm_id,
        }
        if access_token:
            headers['Authorization'] = f'Bearer {access_token}'
        return headers

    def _post_json(self, url: str, payload: dict, access_token=None, timeout=15):
        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(url, data=body, headers=self._build_headers(access_token), method='POST')
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8')
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', errors='replace')
            raise ABDMGatewayError(f"ABDM Gateway HTTP {e.code}: {err_body[:250]}", status_code=e.code)
        except Exception as e:
            raise ABDMGatewayError(f"ABDM Gateway network error: {str(e)}", status_code=503)

    def ensure_configured(self):
        if not self.config or not self.config.has_credentials:
            raise ABDMGatewayError(
                "ABDM Sandbox/Production client credentials are not configured for this hospital. "
                "Configure official Client ID and Client Secret in ABDM Integration Settings.",
                status_code=400,
                code='ABDM_NOT_CONFIGURED',
            )

    def generate_session_token(self) -> dict:
        """
        Official ABDM v3 Gateway Session API:
        POST /api/hiecm/gateway/v3/sessions
        """
        self.ensure_configured()
        url = f"{self.gateway_base}/api/hiecm/gateway/v3/sessions"
        payload = {
            'clientId': self.config.client_identifier,
            'clientSecret': self.config.get_client_secret(),
            'grantType': 'client_credentials',
        }
        _, data = self._post_json(url, payload)
        return data

    def request_enrollment_otp(self, encrypted_login_id: str, login_hint: str = 'aadhaar', otp_system: str = 'aadhaar') -> dict:
        """
        Official ABDM v3 ABHA Enrollment OTP Request:
        POST /abha/api/v3/enrollment/request/otp
        Sensitive loginId must be RSA-encrypted with ABDM's public cert before transmission.
        """
        token_data = self.generate_session_token()
        url = f"{self.abha_base}/v3/enrollment/request/otp"
        payload = {
            'scope': ['abha-enrol'],
            'loginHint': login_hint,
            'loginId': encrypted_login_id,
            'otpSystem': otp_system,
        }
        _, data = self._post_json(url, payload, access_token=token_data.get('accessToken'))
        return data

    def verify_enrollment_otp(self, txn_id: str, encrypted_otp: str) -> dict:
        """
        Official ABDM v3 ABHA Enrollment OTP Verification:
        POST /abha/api/v3/phr/app/enrollment/verify
        """
        token_data = self.generate_session_token()
        url = f"{self.abha_base}/v3/phr/app/enrollment/verify"
        payload = {
            'txnId': txn_id,
            'otp': encrypted_otp,
        }
        _, data = self._post_json(url, payload, access_token=token_data.get('accessToken'))
        return data

    def initiate_consent_request(self, consent_payload: dict) -> dict:
        """
        Official ABDM M3 HIU Consent Request Init:
        POST /api/hiecm/consent/v3/request/init
        """
        token_data = self.generate_session_token()
        url = f"{self.gateway_base}/api/hiecm/consent/v3/request/init"
        _, data = self._post_json(url, consent_payload, access_token=token_data.get('accessToken'))
        return data

    def acknowledge_consent_notify(self, ack_payload: dict) -> dict:
        """
        Official ABDM M3 HIU Consent Notification Ack:
        POST /api/hiecm/consent/v3/request/hiu/on-notify
        """
        token_data = self.generate_session_token()
        url = f"{self.gateway_base}/api/hiecm/consent/v3/request/hiu/on-notify"
        _, data = self._post_json(url, ack_payload, access_token=token_data.get('accessToken'))
        return data

    def request_health_information(self, hi_request_payload: dict) -> dict:
        """
        Official ABDM M3 HIU Health Information Request:
        POST /api/hiecm/data-flow/v3/health-information/request
        """
        token_data = self.generate_session_token()
        url = f"{self.gateway_base}/api/hiecm/data-flow/v3/health-information/request"
        _, data = self._post_json(url, hi_request_payload, access_token=token_data.get('accessToken'))
        return data

    def notify_data_transfer(self, notify_payload: dict) -> dict:
        """
        Official ABDM M2/M3 Data Transfer Status Notification:
        POST /api/hiecm/data-flow/v3/health-information/notify
        """
        token_data = self.generate_session_token()
        url = f"{self.gateway_base}/api/hiecm/data-flow/v3/health-information/notify"
        _, data = self._post_json(url, notify_payload, access_token=token_data.get('accessToken'))
        return data


def parse_and_validate_abha_qr(raw_qr_text: str) -> dict:
    """
    Parses and validates official ABHA QR code JSON payloads (e.g. from ABHA card / PHR app).
    Does NOT mark the ABHA as verified solely from QR contents; requires backend verification/confirmation.
    Expected ABHA QR JSON keys: hidn / healthIdNumber, hid / phrAddress, name, gender, dob, mobile.
    """
    if not raw_qr_text or not isinstance(raw_qr_text, str):
        raise ValueError("Empty or invalid QR code payload.")

    raw_qr_text = raw_qr_text.strip()
    try:
        parsed = json.loads(raw_qr_text)
    except json.JSONDecodeError:
        raise ValueError("ABHA QR payload must be valid official JSON format.")

    if not isinstance(parsed, dict):
        raise ValueError("ABHA QR payload must be a JSON object.")

    raw_abha = parsed.get('hidn') or parsed.get('healthIdNumber') or parsed.get('abhaNumber') or ''
    abha_address = (parsed.get('hid') or parsed.get('phrAddress') or parsed.get('abhaAddress') or '').strip()
    name = (parsed.get('name') or '').strip()
    gender = (parsed.get('gender') or '').strip()
    dob = (parsed.get('dob') or '').strip()
    mobile = (parsed.get('mobile') or '').strip()

    normalized_abha = normalize_abha_number(raw_abha) if raw_abha else ''
    if not normalized_abha and not abha_address:
        raise ValueError("QR payload does not contain a valid 14-digit ABHA number or ABHA address.")

    if abha_address and '@' not in abha_address:
        raise ValueError("ABHA address in QR payload must include a valid domain suffix (e.g., @sbx or @abdm).")

    return {
        'abha_number_normalized': normalized_abha,
        'abha_number_masked': mask_abha_number(normalized_abha) if normalized_abha else '',
        'abha_address': abha_address,
        'name': name,
        'gender': gender,
        'dob': dob,
        'mobile_masked': f"XXXXXX{mobile[-4:]}" if len(mobile) >= 4 else '',
        'qr_validated': True,
        'abdm_verified': False,  # Explicit: QR parsing alone does NOT constitute official ABDM verification
    }
