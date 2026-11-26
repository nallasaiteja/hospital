import contextvars
from contextlib import contextmanager
from django.db import connection

_current_hospital_id = contextvars.ContextVar('current_hospital_id', default=None)
_current_user_id = contextvars.ContextVar('current_user_id', default=None)
_current_membership = contextvars.ContextVar('current_membership', default=None)
_is_platform_admin = contextvars.ContextVar('is_platform_admin', default=False)


def get_current_hospital_id():
    return _current_hospital_id.get()


def get_current_user_id():
    return _current_user_id.get()


def get_current_membership():
    return _current_membership.get()


def is_platform_admin_context():
    return bool(_is_platform_admin.get())


def set_tenant_context(hospital_id=None, user_id=None, membership=None, is_platform_admin=False):
    tokens = (
        _current_hospital_id.set(str(hospital_id) if hospital_id else None),
        _current_user_id.set(str(user_id) if user_id else None),
        _current_membership.set(membership),
        _is_platform_admin.set(bool(is_platform_admin)),
    )
    apply_postgres_rls_session_vars(
        hospital_id=str(hospital_id) if hospital_id else '',
        user_id=str(user_id) if user_id else '',
        is_platform_admin=bool(is_platform_admin),
    )
    return tokens


def reset_tenant_context(tokens):
    if not tokens:
        return
    _current_hospital_id.reset(tokens[0])
    _current_user_id.reset(tokens[1])
    _current_membership.reset(tokens[2])
    _is_platform_admin.reset(tokens[3])


@contextmanager
def tenant_context(hospital_id=None, user_id=None, membership=None, is_platform_admin=False):
    """
    Context manager for scoped background jobs, management commands, and tests.
    """
    tokens = set_tenant_context(
        hospital_id=hospital_id,
        user_id=user_id,
        membership=membership,
        is_platform_admin=is_platform_admin,
    )
    try:
        yield
    finally:
        reset_tenant_context(tokens)


def apply_postgres_rls_session_vars(hospital_id='', user_id='', is_platform_admin=False):
    """
    Sets PostgreSQL session-local variables used by Supabase / PostgreSQL RLS policies.
    No-op on SQLite (local unit tests).
    """
    if connection.vendor != 'postgresql':
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('app.current_hospital_id', %s, true), "
                "set_config('app.current_user_id', %s, true), "
                "set_config('app.is_platform_admin', %s, true);",
                [hospital_id or '', user_id or '', 'true' if is_platform_admin else 'false'],
            )
    except Exception:
        # Avoid breaking non-transactional or uninitialized connections
        pass
