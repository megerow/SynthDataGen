"""Microsoft Entra ID authentication for the SQL Server loader.

A token is requested with ``azure-identity`` and handed to the ODBC driver as an access token,
so no password is ever used. Tokens live in memory for the duration of one load: nothing is
cached on disk (azure-identity's persistent cache is not enabled) and nothing is logged.

Modes:
  interactive       browser sign-in (a local Python install)
  devicecode        sign in on any browser with a short code (works inside Docker)
  serviceprincipal  AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET from the environment
  managedidentity   the machine's managed identity (optional AZURE_CLIENT_ID)
  sql               a SQL login: SYNTHGEN_SQL_UID and SYNTHGEN_SQL_PWD from the environment.
                    Refused unless the locked safety settings set sql_authentication: true.
  windows           the logged-on Windows user (Trusted_Connection); no password is handled.
                    Refused unless the locked safety settings set windows_authentication: true.
"""

from __future__ import annotations

import datetime as dt
import struct
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

SCOPE = "https://database.windows.net/.default"
AUTH_MODES = ("interactive", "devicecode", "serviceprincipal", "managedidentity", "sql",
              "windows")
ENV_SQL_UID = "SYNTHGEN_SQL_UID"
ENV_SQL_PWD = "SYNTHGEN_SQL_PWD"
SQL_COPT_SS_ACCESS_TOKEN = 1256  # ODBC connection attribute for an access token


class AuthError(RuntimeError):
    """Sign-in is misconfigured or failed. Messages never contain tokens or secrets."""


@dataclass(frozen=True)
class SqlLogin:
    """A SQL login. The password is kept out of repr(), so it cannot leak into a log by accident."""

    uid: str = field(repr=False)
    pwd: str = field(repr=False)

    def __repr__(self) -> str:
        return "SqlLogin(<hidden>)"


@dataclass(frozen=True)
class WindowsLogin:
    """Sign in as the logged-on Windows user. Holds no secret."""


def sql_login_status(env: Mapping[str, str]) -> bool:
    """True when both variables are set. Never returns or logs a value."""
    return bool(env.get(ENV_SQL_UID)) and bool(env.get(ENV_SQL_PWD))


def default_auth_mode(env: Mapping[str, str]) -> str:
    """Device code in a container (no browser available), browser sign-in otherwise."""
    return "devicecode" if env.get("SYNTHGEN_IN_DOCKER") else "interactive"


def print_prompt(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def make_credential(mode: str, env: Mapping[str, str],
                    prompt: Callable[[str], None] = print_prompt) -> Any:
    if mode not in AUTH_MODES:
        raise AuthError(f"unknown auth mode {mode!r}; choose from {', '.join(AUTH_MODES)}")
    if mode == "windows":
        if env.get("SYNTHGEN_IN_DOCKER"):
            raise AuthError("Windows sign-in is not available in the Docker image; run the tool "
                            "from a Windows machine joined to the domain")
        return WindowsLogin()
    if mode == "sql":
        missing = [n for n in (ENV_SQL_UID, ENV_SQL_PWD) if not env.get(n)]
        if missing:
            raise AuthError(f"SQL login needs {' and '.join(missing)} in the environment")
        return SqlLogin(env[ENV_SQL_UID], env[ENV_SQL_PWD])
    try:
        import azure.identity as identity
    except ImportError:
        raise AuthError("the azure-identity package is not installed "
                        "(pip install 'synthgen[sqlserver]')") from None

    tenant = env.get("AZURE_TENANT_ID") or None
    if mode == "interactive":
        prompt("Signing in with your browser...")
        return identity.InteractiveBrowserCredential(**({"tenant_id": tenant} if tenant else {}))
    if mode == "devicecode":
        def show(uri: str, code: str, expires_on: dt.datetime) -> None:
            prompt(f"To sign in, open {uri} and enter the code {code}")

        return identity.DeviceCodeCredential(prompt_callback=show,
                                             **({"tenant_id": tenant} if tenant else {}))
    if mode == "serviceprincipal":
        missing = [n for n in ("AZURE_TENANT_ID", "AZURE_CLIENT_ID", "AZURE_CLIENT_SECRET")
                   if not env.get(n)]
        if missing:
            raise AuthError(f"service principal sign-in needs {', '.join(missing)} in the "
                            "environment")
        return identity.ClientSecretCredential(env["AZURE_TENANT_ID"], env["AZURE_CLIENT_ID"],
                                               env["AZURE_CLIENT_SECRET"])
    client = env.get("AZURE_CLIENT_ID") or None
    return identity.ManagedIdentityCredential(**({"client_id": client} if client else {}))


def token_struct(credential: Any) -> bytes:
    """The access token in the byte layout the ODBC driver expects."""
    try:
        token = credential.get_token(SCOPE).token
    except Exception as exc:  # noqa: BLE001  (azure-identity raises many distinct types)
        raise AuthError(f"sign-in failed: {type(exc).__name__}") from None
    raw = token.encode("utf-16-le")
    return struct.pack(f"<I{len(raw)}s", len(raw), raw)
