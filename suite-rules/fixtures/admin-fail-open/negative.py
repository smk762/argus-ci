# admin-fail-open: shapes that stay closed, or only look like the flagged ones. None of these may fire.
import hashlib
import hmac
import os

from argus_cortex import auth
from argus_cortex.auth import admin_bearer, bearer, check_bearer
from argus_cortex.server import api_token, api_token_required, is_loopback_host
from argus_cortex.settings import Setting

# The paved road: closed by default, and the one opt-out through cortex.
require_admin = bearer("ARGUS_ADMIN_TOKEN")
explicitly_closed = auth.bearer("ARGUS_ADMIN_TOKEN", open_when_unset=False)
dev_admin = admin_bearer(listen_host=lambda: os.environ.get("UVICORN_HOST", "0.0.0.0"))  # noqa: S104
HOST = "127.0.0.1"
service = api_token("ARGUS_X_API_TOKEN", open_without_token=is_loopback_host(HOST))
needs_token = api_token_required("ARGUS_X_API_TOKEN", open_without_token=True)  # reports the state, gates nothing

# Declaring the variable for .env.example is not reading it.
DECLARED = (Setting("ARGUS_ADMIN_INSECURE", "Local development only."),)
WARNING = "ARGUS_ADMIN_OPEN is deprecated: rename it ARGUS_ADMIN_INSECURE"


# Closed when unset: refuse, or a verify function's "nothing verifies".
def require_token(authorization: str | None) -> None:
    token = os.environ.get("ADMIN_TOKEN", "").strip()
    if not token:
        raise PermissionError("ADMIN_TOKEN is not configured, so this route is closed")
    if not check_bearer(authorization, token):
        raise PermissionError("bad token")


# Closed when unset unless a named opt-out says otherwise (argus-echo's clone routes).
def clone_caller(authorization: str | None, tokens: list[tuple[str, str]]) -> str | None:
    if not tokens:
        if _clone_insecure():  # noqa: F821 - shape only
            print("insecure clone call")
            return None
        raise PermissionError("CLONE_TOKENS is not configured, so this route is closed")
    for name, token in tokens:
        if check_bearer(authorization, token):
            return name
    raise PermissionError("bad token")


def clone_gate(authorization: str | None, token: str) -> None:
    if not token:
        if _clone_insecure():  # noqa: F821 - shape only
            return
        raise PermissionError("CLONE_TOKEN is not configured, so this route is closed")
    if not check_bearer(authorization, token):
        raise PermissionError("bad token")


def settings_gate(authorization: str | None, token: str, settings) -> None:
    if not token:
        if settings.admin_opt_out():
            return
        raise PermissionError("closed")
    if not check_bearer(authorization, token):
        raise PermissionError("bad token")


def verify_signature(body: bytes, header: str | None, secret: str) -> bool:
    if not secret:
        return False
    digest = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest.encode(), (header or "").encode())


# A presented token checked when present; the request is refused after the branch, so absence is no pass.
def mutating(authorization: str | None) -> None:
    token = (authorization or "")[7:].strip()
    if token:
        enforce_role(token, "admin", "api:mutating")  # noqa: F821 - shape only
        return
    raise PermissionError("credentials required")


# A configured token checked, and an else that refuses.
class Server:
    def __init__(self, token: str) -> None:
        self.token = token

    def gate(self, authorization: str) -> str | None:
        if self.token:
            if not hmac.compare_digest(authorization.encode(), f"Bearer {self.token}".encode()):
                return "401"
        else:
            return "503"
        return None


# A client: no token, no header. Nothing is compared here.
def auth_headers(token: str | None) -> dict[str, str]:
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}
