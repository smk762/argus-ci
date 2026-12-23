# admin-fail-open: each shape the rule flags. Every function here lets a request through with no token configured.
import hmac
import os

from argus_cortex import auth
from argus_cortex.auth import bearer
from argus_cortex.server import api_token

# The open-when-unset switch, literal or computed by hand, outside cortex.
admin_open = bearer("ARGUS_ADMIN_TOKEN", open_when_unset=True)
clone_writer = auth.bearer("CLONE_TOKEN", open_when_unset=os.environ.get("CLONE_OPEN") == "1")
app_dependency = api_token("ARGUS_X_API_TOKEN", open_without_token=True)


# The dev opt-out read by hand, under its deprecated name and under the suite's name.
def _admin_open() -> bool:
    return os.environ.get("ARGUS_ADMIN_OPEN", "0").strip().lower() in {"1", "true", "yes", "on"}


def _admin_insecure() -> bool:
    return os.environ.get("ARGUS_ADMIN_INSECURE", "").strip() == "1"


# "No token configured, let it through", then the credential is compared.
def check_caller(authorization: str | None, *, required: bool) -> None:
    token = os.environ.get("CALLER_TOKEN", "")
    if not token:
        if required:
            raise PermissionError("caller token not set")
        return
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")


# An opt-out that a raise follows is left alone, but only when it is the whole way through.
def open_before_the_opt_out(authorization: str | None, token: str, path: str) -> None:
    if not token:
        if path.startswith("/public"):
            return
        if _insecure():  # noqa: F821 - shape only
            return
        raise PermissionError("closed")
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")


def open_after_the_opt_out(authorization: str | None, token: str) -> None:
    if not token:
        if _insecure():  # noqa: F821 - shape only
            print("insecure")
        return
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")


def open_on_a_call_that_is_no_opt_out(authorization: str | None, token: str, path: str) -> None:
    if not token:
        if path.isalpha():
            return
        raise PermissionError("closed")
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")


def open_on_a_method_of_an_opt_out_object(authorization: str | None, token: str, insecure_paths: str) -> str | None:
    if not token:
        if insecure_paths.strip():
            return None
        raise PermissionError("closed")
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")
    return "ok"


def open_in_the_else(authorization: str | None, token: str) -> None:
    if not token:
        if _insecure():  # noqa: F821 - shape only
            return
        else:
            return
        raise PermissionError("never reached")
    if not hmac.compare_digest((authorization or "").encode(), token.encode()):
        raise PermissionError("bad token")


# The credential is checked only when a token is configured; with none, the request passes.
class Server:
    def __init__(self, token: str) -> None:
        self.token = token

    def gate(self, authorization: str) -> str | None:
        if self.token:
            if not hmac.compare_digest(authorization.encode(), f"Bearer {self.token}".encode()):
                return "401"
        return None


def run(auth_token: str) -> None:
    if auth_token:
        enforce_role(auth_token, "admin", "pipeline:run")  # noqa: F821 - shape only
