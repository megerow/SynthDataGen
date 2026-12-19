"""Protect a local web app from other web pages and other machines.

A page on any website can make your browser send requests to ``localhost``. So:

* the ``Host`` header must be one of this server's own addresses (also defeats DNS rebinding);
* every request that changes something must carry the per-session token, which is only placed
  in the page this server itself serves, and any ``Origin`` header must be this server's own;
* responses forbid caching and framing, and limit scripts to this server's own files.
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import re
import secrets
import urllib.parse
from dataclasses import dataclass, field

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

TOKEN_HEADER = "x-synthgen-token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

# The diagram viewer (a page shown in a sandboxed frame) is the one page that gets its own headers.
# Mermaid colours its drawing with inline style *attributes*, so only this page allows those
# (``style-src-attr``); scripts and <style> elements stay limited to this server's own files, and
# the page may be framed only by this server's own pages.
VIEWER_PATH = "/erd-view"
VIEWER_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
              "style-src-attr 'unsafe-inline'; img-src 'self' data:; "
              "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")


# The signed-in user of the request being handled. Set only in hosted mode, by the middleware.
REQUEST_USER: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "synthgen_request_user", default=None)

# The groups of the signed-in user of the request being handled (hosted mode with a groups header).
# Held for this request only: never stored, logged, or put in a token.
REQUEST_GROUPS: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "synthgen_request_groups", default=())
MAX_GROUPS = 50
MAX_GROUP_LENGTH = 256

# The preferred name of the signed-in user of the request being handled (hosted mode with a display
# name header). Display only: held for this request only, never stored, logged, or put in a token,
# and never used as an identity.
REQUEST_DISPLAY_NAME: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "synthgen_request_display_name", default=None)
MAX_DISPLAY_NAME = 100

_UNSAFE_NAME = re.compile(r"[^a-z0-9_.-]+")
_HEADER_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
USER_RULES = ("local-part", "full")


@dataclass(frozen=True)
class HostedSettings:
    """Run behind a platform that signs users in and passes their identity in a header.

    The platform (for example Azure Container Apps authentication) must be the only way in: it
    drops any copy of the identity header that a client sends, so the header can be trusted.
    """
    public_host: str
    user_header: str = "x-ms-client-principal-name"
    # "local-part": mgerow@example.com -> mgerow; "full": the whole address
    user_rule: str = "local-part"
    # request header that carries the user's groups (comma-separated), or None to ignore groups
    groups_header: str | None = None
    # request header that carries the user's preferred name (percent-encoded UTF-8), or None
    display_name_header: str | None = None
    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)

    def __post_init__(self) -> None:
        if not self.public_host.strip() or "/" in self.public_host:
            raise ValueError("the public host must be a host name such as synthgen.example.com")
        if self.user_rule not in USER_RULES:
            raise ValueError(f"the user rule must be one of: {', '.join(USER_RULES)}")
        if self.display_name_header is not None:
            name = self.display_name_header.lower()
            if not _HEADER_NAME.match(name):
                raise ValueError("the display name header must be a header name such as "
                                 "x-remote-display-name")
            if name in (self.user_header.lower(), (self.groups_header or "").lower()):
                raise ValueError("the display name header must differ from the user and "
                                 "groups headers")


_BASE_PATH = re.compile(r"^(/[A-Za-z0-9._~-]+)+$")


def validate_base_path(value: str | None) -> str:
    """The public path prefix this copy is served under, or "" for the root.

    A proxy that serves the app under a prefix removes it before the request arrives; the prefix is
    only needed so the links in the page point back through the proxy. Only plain path segments are
    accepted, because the value is placed into the page.
    """
    text = (value or "").strip()
    if not text:
        return ""
    if not _BASE_PATH.match(text) or any(part in (".", "..") for part in text.split("/")):
        raise ValueError("the base path must look like /apps/synthgen: plain path segments "
                         "(letters, digits, . _ ~ -), a leading slash, and no trailing slash")
    return text


def normalise_identity(raw: str | None, rule: str = "local-part") -> str:
    """The user name for a sign-in identity, or "" when there is none that is usable.

    Lower-case, no path characters, no leading dots (the name becomes a folder name).
    """
    name = (raw or "").strip().lower().replace("#ext#", "")
    if rule == "local-part":
        name = name.split("@", 1)[0]
    return _UNSAFE_NAME.sub("_", name).lstrip(".")[:64]


def parse_groups(raw: str | None) -> tuple[str, ...]:
    """The group names in a groups header: comma-separated, trimmed, lower-case, no empties or
    repeats. At most MAX_GROUPS are kept; a name longer than MAX_GROUP_LENGTH is dropped (cutting
    it short could make it match a different group)."""
    seen: dict[str, None] = {}
    for part in (raw or "").split(","):
        name = part.strip().lower()
        if name and len(name) <= MAX_GROUP_LENGTH:
            seen.setdefault(name)
    return tuple(seen)[:MAX_GROUPS]


def parse_display_name(raw: str | None) -> str | None:
    """The preferred name in a display name header, or None when there is no usable one.

    The proxy sends it as percent-encoded UTF-8 (so it survives a server that reads headers as
    Latin-1). Control characters are dropped, runs of spaces collapse, and a name longer than
    MAX_DISPLAY_NAME characters is cut. A value that is not valid UTF-8 counts as no name.
    """
    if not raw:
        return None
    try:
        text = urllib.parse.unquote(raw, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        return None
    text = "".join(ch for ch in text if ch.isprintable() or ch.isspace())
    text = " ".join(text.split())[:MAX_DISPLAY_NAME].strip()
    return text or None


def user_token(secret: bytes, user: str) -> str:
    """The session token of one signed-in user: another user's token does not work for this one."""
    return hmac.new(secret, user.encode("utf-8"), hashlib.sha256).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def local_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, allowed_hosts: set[str], token: str,
                 hosted: HostedSettings | None = None):
        self.app = app
        self.hosted = hosted
        self.allowed_hosts = {h.lower() for h in allowed_hosts}
        self.origins = {f"http://{h}" for h in self.allowed_hosts}
        if hosted:
            host = hosted.public_host.strip().lower()
            self.allowed_hosts.add(host)
            self.origins.add(f"https://{host}")
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope["headers"]}
        user = None
        if self.hosted:
            if headers.get("host", "").lower() not in self.allowed_hosts:
                await self._refuse(scope, receive, send,
                                   "this server only answers requests addressed to itself", 403)
                return
            user = normalise_identity(headers.get(self.hosted.user_header.lower()),
                                      self.hosted.user_rule)
            if not user:
                await self._refuse(scope, receive, send, "sign in required", 401)
                return
        problem = self._problem(scope["method"], headers, user)
        if problem:
            await self._refuse(scope, receive, send, problem, 403)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                viewer = scope["method"] == "GET" and scope["path"] == VIEWER_PATH
                extra = [(b"content-security-policy", (VIEWER_CSP if viewer else CSP).encode()),
                         (b"x-content-type-options", b"nosniff"),
                         (b"x-frame-options", b"SAMEORIGIN" if viewer else b"DENY"),
                         (b"referrer-policy", b"no-referrer"),
                         (b"cache-control", b"no-store")]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        marker = REQUEST_USER.set(user) if user else None
        groups_marker = None
        if self.hosted and self.hosted.groups_header:
            groups_marker = REQUEST_GROUPS.set(
                parse_groups(headers.get(self.hosted.groups_header.lower())))
        name_marker = None
        if self.hosted and self.hosted.display_name_header:
            name_marker = REQUEST_DISPLAY_NAME.set(
                parse_display_name(headers.get(self.hosted.display_name_header.lower())))
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            if marker is not None:
                REQUEST_USER.reset(marker)
            if groups_marker is not None:
                REQUEST_GROUPS.reset(groups_marker)
            if name_marker is not None:
                REQUEST_DISPLAY_NAME.reset(name_marker)

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, message: str,
                      status: int) -> None:
        await JSONResponse({"error": message}, status_code=status)(scope, receive, send)

    def _problem(self, method: str, headers: dict[str, str], user: str | None = None) -> str | None:
        host = headers.get("host", "").lower()
        if host not in self.allowed_hosts:
            return "this server only answers requests addressed to itself"
        if method in UNSAFE_METHODS:
            sent = headers.get(TOKEN_HEADER, "")
            expected = user_token(self.hosted.secret, user) if self.hosted and user else self.token
            if not hmac.compare_digest(sent.encode(), expected.encode()):
                return "missing or wrong session token; reload the page"
            origin = headers.get("origin")
            if origin is not None and origin.lower() not in self.origins:
                return "requests must come from this tool's own page"
        return None
