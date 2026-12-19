"""Safety settings and the leak check.

Safety settings are *locked*: they come from a fixed location (the directory bundled with the
package, or an organization-controlled directory named by ``SYNTHGEN_SAFETY_DIR`` for the
Docker image), never from a CLI flag or the user's config. A user config may only **add**
denylist files. If the safety directory is missing or unreadable the run fails (fail closed).

The denylist holds real client, matter, and personnel names and identifier patterns, so reports
never print a matched term or the cell that matched; they give the table, column, row, and the
denylist entry's file and line.

Denylist file format: one entry per line; ``#`` starts a comment; ``re:<regex>`` is a
case-insensitive regular expression; anything else is a term matched on whole words, ignoring
case, accents, and punctuation (``O'Neil & Sons`` matches ``o neil sons``).
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from synthgen.config import Config

ENV_SAFETY_DIR = "SYNTHGEN_SAFETY_DIR"
BUNDLED_DIR = Path(__file__).parent / "safety_defaults"

# Domains reserved for documentation and testing (RFC 2606 / RFC 6761).
_RESERVED_DOMAINS = {"example.com", "example.net", "example.org"}
_RESERVED_TLDS = (".example", ".test", ".invalid", ".localhost")

# North American fictional numbers: 555-0100 through 555-0199.
PHONE_EXCHANGE = "555"
PHONE_LINE_BASE = 100
PHONE_LINE_COUNT = 100


def is_reserved_domain(domain: str) -> bool:
    d = domain.strip().lower().rstrip(".")
    if d in _RESERVED_DOMAINS or any(d.endswith("." + r) for r in _RESERVED_DOMAINS):
        return True
    return d.endswith(_RESERVED_TLDS) or ("." + d).endswith(_RESERVED_TLDS)


class SafetyError(RuntimeError):
    """Safety settings are missing, unreadable, or invalid. The run must not continue."""


# --- text normalization ---------------------------------------------------

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def tokens(text: str) -> tuple[str, ...]:
    """Lower-cased word tokens with accents removed."""
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return tuple(t.casefold() for t in _TOKEN.findall(folded))


# --- built-in identifier checks ------------------------------------------

_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
_PHONE = re.compile(r"(?<!\d)\(?(\d{3})\)?[ .-](\d{3})[ .-](\d{4})(?!\d)")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")


def _builtin_hits(text: str) -> list[str]:
    hits: list[str] = []
    if any(not is_reserved_domain(m.group(1)) for m in _EMAIL.finditer(text)):
        hits.append("builtin:email-domain")
    for m in _PHONE.finditer(text):
        line = int(m.group(3))
        fictional = (m.group(2) == PHONE_EXCHANGE
                     and PHONE_LINE_BASE <= line < PHONE_LINE_BASE + PHONE_LINE_COUNT)
        if not fictional:
            hits.append("builtin:phone-number")
            break
    if _SSN.search(text):
        hits.append("builtin:ssn-like")
    return hits


# --- denylist -------------------------------------------------------------


DEPLOYMENT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
ASSISTANT_PROVIDERS = ("anthropic",)            # more can be added behind the same setting
ASSISTANT_TASKS = ("ask", "propose_edit", "explain_failure", "ontology_labels")
ASSISTANT_DATA_CLASSES = ("help", "names", "settings", "messages", "descriptions")
# Shown when the owner says nothing: "descriptions" (text people wrote) is only sent if listed.
ASSISTANT_DEFAULT_CLASSES = ("help", "names", "settings", "messages")


@dataclass(frozen=True)
class AssistantSettings:
    """The AI assistant's locked limits. Off unless the owner turns it on."""

    enabled: bool = False
    provider: str = "anthropic"
    model: str = ""                        # an exact model ID; required when enabled
    tasks: tuple[str, ...] = ("ask",)      # what it may do
    data_classes: tuple[str, ...] = ASSISTANT_DEFAULT_CLASSES   # what it may be shown
    max_output_tokens: int = 1024
    max_messages: int = 30                 # user messages in one conversation
    history_messages: int = 12             # most recent messages sent with each question
    max_calls_per_day: int = 200           # per user


def _assistant(rules: dict) -> AssistantSettings:
    def whole(key: str, default: int, low: int, high: int) -> int:
        value = rules.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise SafetyError(f"{key} in safety.yaml must be a whole number from {low} to {high}")
        return value

    def choose(key: str, default: tuple[str, ...], allowed: tuple[str, ...]) -> tuple[str, ...]:
        value = rules.get(key, list(default))
        if not isinstance(value, list) or any(v not in allowed for v in value):
            raise SafetyError(f"{key} in safety.yaml must be a list chosen from: "
                              f"{', '.join(allowed)}")
        return tuple(dict.fromkeys(value))

    enabled = rules.get("assistant_enabled", False)
    if not isinstance(enabled, bool):
        raise SafetyError("assistant_enabled in safety.yaml must be true or false")
    provider = rules.get("assistant_provider", "anthropic")
    if provider not in ASSISTANT_PROVIDERS:
        raise SafetyError("assistant_provider in safety.yaml must be one of: "
                          + ", ".join(ASSISTANT_PROVIDERS))
    model = rules.get("assistant_model", "") or ""
    if not isinstance(model, str) or (model and not MODEL_ID.match(model)):
        raise SafetyError("assistant_model in safety.yaml must be an exact model ID "
                          "(letters, digits, '.', '_', '-' and ':')")
    if enabled and not model:
        raise SafetyError("assistant_enabled is true but assistant_model is not set in safety.yaml")
    return AssistantSettings(
        enabled=enabled, provider=provider, model=model,
        tasks=choose("assistant_tasks", ("ask",), ASSISTANT_TASKS),
        data_classes=choose("assistant_data_classes", ASSISTANT_DEFAULT_CLASSES,
                            ASSISTANT_DATA_CLASSES),
        max_output_tokens=whole("assistant_max_output_tokens", 1024, 64, 8192),
        max_messages=whole("assistant_max_messages", 30, 1, 200),
        history_messages=whole("assistant_history_messages", 12, 2, 50),
        max_calls_per_day=whole("assistant_max_calls_per_day", 200, 1, 10000))


DATABASE_PREFIX = re.compile(r"^[A-Za-z0-9_\-]{2,40}$")
RESERVED_DATABASES = {"master", "tempdb", "model", "msdb"}


@dataclass(frozen=True)
class DatabasePickerSettings:
    """The locked limit of the database drop-down. Off unless the owner sets a name prefix."""

    prefix: str = ""                    # only databases named like this are listed or loaded into

    @property
    def enabled(self) -> bool:
        return bool(self.prefix)


def _database_picker(rules: dict) -> DatabasePickerSettings:
    prefix = rules.get("sql_database_prefix", "") or ""
    if not isinstance(prefix, str) or (prefix and not DATABASE_PREFIX.match(prefix)) \
            or prefix.lower() in RESERVED_DATABASES:
        raise SafetyError("sql_database_prefix in safety.yaml must be 2 to 40 letters, digits, "
                          "'_' or '-', and not the name of a system database")
    return DatabasePickerSettings(prefix=prefix)


@dataclass(frozen=True)
class Hit:
    ref: str  # "<file>:<line>" of the denylist entry, or "builtin:<rule>"; never the term


@dataclass(frozen=True)
class SafetySettings:
    terms: dict[tuple[str, ...], tuple[str, ...]] = field(default_factory=dict)  # tokens -> refs
    patterns: tuple[tuple[re.Pattern[str], str], ...] = ()
    max_tokens: int = 1
    sources: tuple[str, ...] = ()
    fingerprint: str = ""
    is_default_source: bool = True
    sql_hosts: tuple[str, ...] = ()
    ollama_model_patterns: tuple[str, ...] = ()
    ollama_extra_hosts: tuple[str, ...] = ()
    azure_deployments: tuple[str, ...] = ()   # Azure deployment names for the pool model list
    assistant: AssistantSettings = field(default_factory=AssistantSettings)
    db_picker: DatabasePickerSettings = field(default_factory=DatabasePickerSettings)
    sql_authentication: bool = False   # may a SQL login (user name + password) be used?
    windows_authentication: bool = False   # may the loader sign in as the Windows user?
    trust_cert_hosts: tuple[str, ...] = ()   # servers whose certificate is not verified
    pool_ui_max_items: int = 500        # most items one pool build from the web app may request
    pool_ui_max_requests: int = 100     # most provider calls one pool build from the app may make
    approvers: tuple[str, ...] = ()     # who may adopt drafts and manage the sample library
    approver_groups: tuple[str, ...] = ()   # groups whose members count as approvers (hosted only)
    allow_empty_tables: bool = False    # may a load delete the rows of the tables it fills first?
    protected_tables: tuple[str, ...] = ()   # tables a load never empties (plus the built-in list)

    @property
    def entry_count(self) -> int:
        return sum(len(refs) for refs in self.terms.values()) + len(self.patterns)

    def find(self, text: str) -> list[Hit]:
        """Denylist and built-in hits in ``text`` (deduplicated, in a stable order)."""
        refs: list[str] = []
        words = tokens(text)
        for n in range(1, self.max_tokens + 1):
            for i in range(len(words) - n + 1):
                refs.extend(self.terms.get(words[i:i + n], ()))
        refs.extend(ref for pattern, ref in self.patterns if pattern.search(text))
        refs.extend(_builtin_hits(text))
        return [Hit(r) for r in dict.fromkeys(refs)]


def normalize_host(server: str) -> str:
    """Bare lower-case host name from ``tcp:host,1433``-style server strings."""
    host = server.strip().lower()
    if host.startswith("tcp:"):
        host = host[4:]
    return host.split(",")[0].strip().rstrip(".")


def host_allowed(server: str, settings: SafetySettings) -> bool:
    """True only if the host exactly matches an entry in the locked allowlist (no wildcards)."""
    host = normalize_host(server)
    return bool(host) and host in {normalize_host(h) for h in settings.sql_hosts}


def is_approver(user: str, settings: SafetySettings, groups: tuple[str, ...] = ()) -> bool:
    """True only if the user name exactly matches a locked approver, or one of the request's groups
    exactly matches a locked approver group (both case-insensitive, no wildcards).
    The name is the operating-system user (or the signed-in user when hosted), a guardrail and an
    audit record, not authentication. Groups come only from a trusted front end (hosted mode)."""
    name = user.strip().lower()
    if not name:
        return False
    if name in {a.strip().lower() for a in settings.approvers}:
        return True
    wanted = {g.strip().lower() for g in settings.approver_groups}
    return bool(wanted) and any(g.strip().lower() in wanted for g in groups)


# Tables a load never empties, whatever the locked list says (the Entity Framework record of
# applied migrations: deleting it makes the application think the database is unmigrated).
ALWAYS_PROTECTED_TABLES = ("__EFMigrationsHistory",)


def protected_table_names(settings: SafetySettings) -> frozenset[str]:
    """Lower-case names of tables that are never emptied (bare names and ``schema.name``)."""
    return frozenset(n.strip().lower() for n in (*ALWAYS_PROTECTED_TABLES,
                                                 *settings.protected_tables))


def certificate_unverified(server: str, settings: SafetySettings) -> bool:
    """True only if the host exactly matches the locked list of servers whose certificate is
    not verified (the connection is still encrypted)."""
    host = normalize_host(server)
    return bool(host) and host in {normalize_host(h) for h in settings.trust_cert_hosts}


def load_safety(extra_denylist_files: Iterable[str | Path] = ()) -> SafetySettings:
    """Load the locked safety settings plus any additional denylist files."""
    override = os.environ.get(ENV_SAFETY_DIR)
    base = Path(override) if override else BUNDLED_DIR
    denylist = base / "denylist.txt"
    if not base.is_dir() or not denylist.is_file():
        raise SafetyError(
            f"safety directory {str(base)!r} is missing or has no denylist.txt; refusing to run"
        )

    files = [denylist, *(Path(p) for p in extra_denylist_files)]
    terms: dict[tuple[str, ...], list[str]] = {}
    patterns: list[tuple[re.Pattern[str], str]] = []
    digest = hashlib.sha256()
    for path in files:
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise SafetyError(f"cannot read denylist {str(path)!r}: {exc.strerror}") from None
        digest.update(path.name.encode() + b"\0" + data + b"\0")
        _parse_denylist(path, data.decode("utf-8-sig"), terms, patterns)

    rules = _load_rules(base)
    for host in rules.get("sql_server_allowlist", []):
        if any(ch in str(host) for ch in "*?%"):
            raise SafetyError(f"sql_server_allowlist entry {host!r} contains a wildcard; "
                              "list exact server names")
    approvers = rules.get("approvers", []) or []
    if not isinstance(approvers, list) or any(
            not isinstance(a, str) or not a.strip() for a in approvers):
        raise SafetyError("approvers in safety.yaml must be a list of user names")
    if any(ch in a for a in approvers for ch in "*?%"):
        raise SafetyError("approvers must be exact user names (no wildcards)")
    approver_groups = rules.get("approver_groups", []) or []
    if not isinstance(approver_groups, list) or any(
            not isinstance(g, str) or not g.strip() for g in approver_groups):
        raise SafetyError("approver_groups in safety.yaml must be a list of group names")
    if any(ch in g for g in approver_groups for ch in "*?%"):
        raise SafetyError("approver_groups must be exact group names (no wildcards)")
    allow_empty = rules.get("allow_empty_tables", False)
    if not isinstance(allow_empty, bool):
        raise SafetyError("allow_empty_tables in safety.yaml must be true or false")
    protected = rules.get("protected_tables", []) or []
    if not isinstance(protected, list) or any(
            not isinstance(t, str) or not t.strip() for t in protected):
        raise SafetyError("protected_tables in safety.yaml must be a list of table names")
    if any(ch in t for t in protected for ch in "*?%"):
        raise SafetyError("protected_tables must be exact table names (no wildcards)")
    caps: dict[str, int] = {}
    for key, default in (("pool_ui_max_items", 500), ("pool_ui_max_requests", 100)):
        value = rules.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SafetyError(f"{key} in safety.yaml must be a whole number of at least 1")
        caps[key] = value
    deployments = rules.get("azure_openai_deployments", []) or []
    if not isinstance(deployments, list) or not all(
            isinstance(d, str) and DEPLOYMENT_NAME.match(d) for d in deployments):
        raise SafetyError("azure_openai_deployments in safety.yaml must be a list of Azure "
                          "deployment names (letters, digits, '.', '_' and '-')")
    sql_auth = rules.get("sql_authentication", False)
    if not isinstance(sql_auth, bool):
        raise SafetyError("sql_authentication in safety.yaml must be true or false")
    windows_auth = rules.get("windows_authentication", False)
    if not isinstance(windows_auth, bool):
        raise SafetyError("windows_authentication in safety.yaml must be true or false")
    trust_hosts = rules.get("trust_server_certificate_hosts", []) or []
    for host in trust_hosts:
        if any(ch in str(host) for ch in "*?%"):
            raise SafetyError(f"trust_server_certificate_hosts entry {host!r} contains a "
                              "wildcard; list exact server names")
    return SafetySettings(
        terms={k: tuple(v) for k, v in terms.items()},
        patterns=tuple(patterns),
        max_tokens=max((len(k) for k in terms), default=1),
        sources=tuple(str(f) for f in files),
        fingerprint=digest.hexdigest(),
        is_default_source=override is None,
        sql_hosts=tuple(str(h) for h in rules.get("sql_server_allowlist", [])),
        ollama_model_patterns=tuple(str(m) for m in rules.get("ollama_model_patterns", [])),
        ollama_extra_hosts=tuple(str(h) for h in rules.get("ollama_extra_hosts", [])),
        azure_deployments=tuple(deployments),
        assistant=_assistant(rules),
        db_picker=_database_picker(rules),
        sql_authentication=sql_auth,
        windows_authentication=windows_auth,
        trust_cert_hosts=tuple(str(h) for h in trust_hosts),
        pool_ui_max_items=caps["pool_ui_max_items"],
        pool_ui_max_requests=caps["pool_ui_max_requests"],
        approvers=tuple(a.strip() for a in approvers),
        approver_groups=tuple(g.strip() for g in approver_groups),
        allow_empty_tables=allow_empty,
        protected_tables=tuple(t.strip() for t in protected),
    )


def safety_for(config: Config) -> SafetySettings:
    """Locked safety settings plus any denylist files the config *adds* (never removes)."""
    extras = [config.path.parent / p for p in config.safety.get("extra_denylist_files", [])]
    return load_safety(extras)


def _parse_denylist(path: Path, text: str, terms: dict[tuple[str, ...], list[str]],
                    patterns: list[tuple[re.Pattern[str], str]]) -> None:
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ref = f"{path.name}:{number}"
        if line.lower().startswith("re:"):
            try:
                patterns.append((re.compile(line[3:].strip(), re.IGNORECASE), ref))
            except re.error as exc:
                raise SafetyError(f"{ref}: invalid regular expression ({exc})") from None
            continue
        key = tokens(line)
        if not key:
            raise SafetyError(f"{ref}: entry has no letters or digits")
        terms.setdefault(key, []).append(ref)


def _load_rules(base: Path) -> dict:
    path = base / "safety.yaml"
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise SafetyError(f"cannot read {str(path)!r}: {exc}") from None
    if not isinstance(data, dict):
        raise SafetyError(f"{str(path)!r} must be a mapping")
    return data
