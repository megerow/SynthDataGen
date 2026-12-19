import re
import struct
from pathlib import Path

import pytest

from fakes_sqlserver import TOKEN, Connector, FakeConnection, FakeCredential, FakeCursor, FakeDb
from synthgen.config import load_config
from synthgen.engine import generate_dataset
from synthgen.loaders import LoadError
from synthgen.loaders.auth import (
    AUTH_MODES,
    SCOPE,
    AuthError,
    default_auth_mode,
    make_credential,
    token_struct,
)
from synthgen.loaders.sqlserver import (
    CREATED_PROPERTY,
    CheckResult,
    SqlServerLoader,
    SqlServerTarget,
    check_target,
    connection_string,
)
from synthgen.safety import SafetyError, host_allowed, load_safety, normalize_host

EXAMPLE = Path(__file__).parent.parent / "examples" / "legal_schema" / "config.yaml"
SERVER = "sandbox-sql.database.windows.net"


@pytest.fixture()
def safety(tmp_path, monkeypatch):
    base = tmp_path / "safety"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(f"sql_server_allowlist: [{SERVER}]\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


@pytest.fixture(scope="module")
def legal():
    return generate_dataset(load_config(EXAMPLE))


def target():
    return SqlServerTarget(SERVER, "devdb")


def loader(safety, db, **kw):
    connect = Connector(db)
    return SqlServerLoader(target(), safety, FakeCredential(), connect=connect, **kw), connect


ALL_TABLES = [("dbo", n) for n in (
    "practice_groups offices clients client_contacts timekeepers rate_cards matters "
    "matter_timekeepers invoices invoice_lines time_entries conflict_checks").split()]


# --- allowlist and connection policy --------------------------------------------------


def test_normalize_and_exact_allowlist_matching(safety):
    assert normalize_host("tcp:Sandbox-SQL.database.windows.net,1433") == SERVER
    assert host_allowed(SERVER, safety) and host_allowed(f"tcp:{SERVER},1433", safety)
    assert not host_allowed("other.database.windows.net", safety)
    assert not host_allowed("evil." + SERVER, safety)
    assert not host_allowed(SERVER + ".evil.io", safety)


def test_default_allowlist_is_empty_so_nothing_is_permitted():
    assert not host_allowed(SERVER, load_safety())


def test_wildcards_in_the_allowlist_are_rejected_when_loading_settings(tmp_path, monkeypatch):
    base = tmp_path / "s"
    base.mkdir()
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text("sql_server_allowlist: ['*.database.windows.net']\n",
                                      encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    with pytest.raises(SafetyError, match="wildcard"):
        load_safety()


def test_unlisted_server_is_refused_before_any_connection(legal):
    connect = Connector(FakeDb())
    ldr = SqlServerLoader(SqlServerTarget("rogue.database.windows.net", "db"), load_safety(),
                          FakeCredential(), connect=connect)
    with pytest.raises(LoadError, match="not on the allowlist"):
        ldr.load(legal)
    assert connect.calls == []


@pytest.mark.parametrize(("server", "database"), [
    ("srv;Database=x", "db"), ("srv{x}", "db"), ("srv name", "db"), ("", "db"),
    ("srv.example.test", "db;Encrypt=no"), ("srv.example.test", ""),
])
def test_names_that_could_inject_connection_string_options_are_rejected(server, database):
    with pytest.raises(LoadError):
        SqlServerTarget(server, database)


def test_connection_string_forces_encryption_and_uses_no_password(safety):
    text = connection_string(target())
    assert "Encrypt=yes" in text and "TrustServerCertificate=no" in text
    assert "ODBC Driver 18" in text and SERVER in text
    for word in ("PWD", "Password", "UID", "Authentication"):
        assert word.lower() not in text.lower()


def test_unencrypted_session_is_refused_and_closed(safety, legal):
    db = FakeDb(encrypt="FALSE")
    ldr, _ = loader(safety, db)
    with pytest.raises(LoadError, match="not encrypted"):
        ldr.load(legal)
    assert db.closed and not db.rows


def test_unverifiable_encryption_does_not_block(safety, legal):
    db = FakeDb(encrypt=None)
    ldr, _ = loader(safety, db)
    assert ldr.load(legal).rows["clients"] == 200


def test_token_is_passed_as_attribute_and_never_in_messages(safety, legal):
    db = FakeDb()
    connect = Connector(db)
    cred = FakeCredential()
    SqlServerLoader(target(), safety, cred, connect=connect).load(legal)
    conn_str, attrs = connect.calls[0]
    assert TOKEN not in conn_str and 1256 in attrs
    assert cred.scopes == [(SCOPE,)]
    failing = Connector(FakeDb(), error=RuntimeError("login failed"))
    with pytest.raises(LoadError) as exc:
        SqlServerLoader(target(), safety, FakeCredential(), connect=failing).load(legal)
    assert TOKEN not in str(exc.value) and "cannot connect" in str(exc.value)


# --- loading -------------------------------------------------------------------------------


def test_successful_load_creates_marks_inserts_and_commits(safety, legal):
    db = FakeDb()
    ldr, _ = loader(safety, db)
    result = ldr.load(legal)
    assert result.rows == legal.row_counts() and result.target_type == "sqlserver"
    assert result.details == {"server": SERVER, "database": "devdb"}
    assert len(result.created_tables) == 12
    assert any("CREATE TABLE" in s for s in db.statements)
    assert sum(CREATED_PROPERTY in s for s in db.statements) == 12
    assert db.commits == 1 and db.rollbacks == 0 and db.closed
    inserts = [s for s in db.statements if s.startswith("INSERT INTO [dbo].[clients]")]
    assert inserts and "?" in inserts[0] and "'" not in inserts[0].split("VALUES")[1]


def test_tables_are_created_before_rows_and_parents_first(safety, legal):
    db = FakeDb()
    loader(safety, db)[0].load(legal)
    order = [s for s in db.statements if s.startswith("INSERT INTO")]
    first = {}
    for i, statement in enumerate(order):  # position of each table's first INSERT
        first.setdefault(re.search(r"\[dbo\]\.\[(\w+)\]", statement).group(1), i)
    assert first["clients"] < first["matters"] < first["time_entries"]
    create_index = next(i for i, s in enumerate(db.statements) if "CREATE TABLE" in s)
    insert_index = next(i for i, s in enumerate(db.statements) if s.startswith("INSERT INTO"))
    assert create_index < insert_index


def test_existing_tables_block_the_load_even_with_nothing_else_changed(safety, legal):
    db = FakeDb(tables=[("dbo", "clients")])
    ldr, _ = loader(safety, db)
    with pytest.raises(LoadError, match="already has table"):
        ldr.load(legal)
    assert db.rows == {} and db.rollbacks == 1
    assert not any(s.startswith("DROP") for s in db.statements)


def test_replace_refuses_tables_not_created_by_this_tool(safety, legal):
    db = FakeDb(tables=[("dbo", "clients"), ("dbo", "matters")], created=[("dbo", "clients")])
    ldr, _ = loader(safety, db, replace=True)
    with pytest.raises(LoadError, match="not.*\\(no synthgen.created marker\\)|were not"):
        ldr.load(legal)
    assert not any(s.startswith("DROP") for s in db.statements)


def test_replace_drops_only_tool_created_tables_then_reloads(safety, legal):
    db = FakeDb(tables=ALL_TABLES, created=ALL_TABLES,
                fks=[("fk_matters_client", "dbo", "matters", "dbo", "clients")])
    ldr, _ = loader(safety, db, replace=True)
    ldr.load(legal)
    drops = [s for s in db.statements if s.startswith("DROP TABLE")]
    assert len(drops) == 12
    assert any("DROP CONSTRAINT [fk_matters_client]" in s for s in db.statements)
    first_drop = next(i for i, s in enumerate(db.statements) if s.startswith("DROP TABLE"))
    first_create = next(i for i, s in enumerate(db.statements) if "CREATE TABLE" in s)
    assert first_drop < first_create and db.commits == 1


def test_replace_refuses_when_an_outside_table_references_ours(safety, legal):
    db = FakeDb(tables=[*ALL_TABLES, ("dbo", "audit_log")], created=ALL_TABLES,
                fks=[("fk_audit_client", "dbo", "audit_log", "dbo", "clients")])
    ldr, _ = loader(safety, db, replace=True)
    with pytest.raises(LoadError, match="outside this dataset references"):
        ldr.load(legal)
    assert not any(s.startswith("DROP") for s in db.statements)


def test_failure_mid_load_rolls_back(safety, legal):
    db = FakeDb(fail_on="INSERT INTO [dbo].[matters]")
    ldr, _ = loader(safety, db)
    with pytest.raises(LoadError, match="rolled back"):
        ldr.load(legal)
    assert db.rollbacks == 1 and db.commits == 0 and db.closed


def test_row_count_mismatch_fails_the_load(safety, legal):
    class ShortCursor(FakeCursor):
        def executemany(self, sql, rows):
            super().executemany(sql, rows[:-1] if "[offices]" in sql else rows)

    class ShortConn(FakeConnection):
        def cursor(self):
            return ShortCursor(self.db)

    db = FakeDb()
    ldr = SqlServerLoader(target(), safety, FakeCredential(),
                          connect=lambda c, a: ShortConn(db))
    with pytest.raises(LoadError, match="found 5 rows after loading, expected 6"):
        ldr.load(legal)
    assert db.rollbacks == 1


def test_existing_schema_mode_needs_empty_existing_tables(safety, legal):
    db = FakeDb(tables=ALL_TABLES)
    ldr, _ = loader(safety, db, create_schema=False)
    assert ldr.load(legal).rows["clients"] == 200
    assert not any("CREATE TABLE" in s for s in db.statements)

    missing = FakeDb(tables=ALL_TABLES[:-1])
    with pytest.raises(LoadError, match="does not exist"):
        loader(safety, missing, create_schema=False)[0].load(legal)

    full = FakeDb(tables=ALL_TABLES, nonempty=[("dbo", "clients")])
    with pytest.raises(LoadError, match="not empty"):
        loader(safety, full, create_schema=False)[0].load(legal)


# --- check-target ---------------------------------------------------------------------------


def names(results):
    return {r.name: r for r in results}


def test_check_target_reports_each_prerequisite_without_writing(safety):
    db = FakeDb()
    results = check_target(target(), safety, FakeCredential(), connect=Connector(db))
    got = names(results)
    assert all(r.ok for r in results), [r for r in results if not r.ok]
    assert {"allowlist", "tls-policy", "sign-in", "connect", "encrypted-session",
            "permission:CREATE TABLE", "permission:INSERT"} <= set(got)
    assert db.rows == {} and db.commits == 0
    assert not any(s.startswith(("INSERT", "CREATE", "DROP", "ALTER")) for s in db.statements)


def test_check_target_stops_at_allowlist_without_connecting():
    connect = Connector(FakeDb())
    results = check_target(target(), load_safety(), FakeCredential(), connect=connect)
    assert [r.name for r in results] == ["allowlist"] and not results[0].ok
    assert connect.calls == []


def test_check_target_reports_sign_in_connect_and_permission_failures(safety):
    bad_login = check_target(target(), safety, FakeCredential(error=RuntimeError("x")),
                             connect=Connector(FakeDb()))
    assert not names(bad_login)["sign-in"].ok and "connect" not in names(bad_login)

    unreachable = check_target(target(), safety, FakeCredential(),
                               connect=Connector(FakeDb(), error=OSError("timed out")))
    assert not names(unreachable)["connect"].ok

    limited = check_target(target(), safety, FakeCredential(), connect=Connector(
        FakeDb(perms={"CREATE TABLE": 0, "INSERT": 1, "SELECT": 1, "ALTER": 0})))
    got = names(limited)
    assert not got["permission:CREATE TABLE"].ok and got["permission:INSERT"].ok

    no_create_needed = check_target(target(), safety, FakeCredential(), needs_create=False,
                                    connect=Connector(FakeDb()))
    assert "permission:CREATE TABLE" not in names(no_create_needed)


def test_check_target_flags_unencrypted_and_unverifiable_sessions(safety):
    plain = check_target(target(), safety, FakeCredential(),
                         connect=Connector(FakeDb(encrypt="FALSE")))
    assert not names(plain)["encrypted-session"].ok
    unknown = check_target(target(), safety, FakeCredential(),
                           connect=Connector(FakeDb(encrypt=None)))
    assert names(unknown)["encrypted-session"].ok
    assert "could not be verified" in names(unknown)["encrypted-session"].detail
    assert isinstance(unknown[0], CheckResult)


# --- authentication ---------------------------------------------------------------------------


def test_token_struct_layout_and_failure_never_leaks():
    raw = token_struct(FakeCredential(token="abc"))
    length = struct.unpack("<I", raw[:4])[0]
    assert length == len("abc".encode("utf-16-le")) and raw[4:].decode("utf-16-le") == "abc"
    with pytest.raises(AuthError) as exc:
        token_struct(FakeCredential(error=RuntimeError(f"bad {TOKEN}")))
    assert TOKEN not in str(exc.value)


def test_default_auth_mode_depends_on_container():
    assert default_auth_mode({}) == "interactive"
    assert default_auth_mode({"SYNTHGEN_IN_DOCKER": "1"}) == "devicecode"


def test_make_credential_validates_mode_and_service_principal_variables():
    with pytest.raises(AuthError, match="unknown auth mode"):
        make_credential("password", {})
    with pytest.raises(AuthError, match="AZURE_CLIENT_SECRET"):
        make_credential("serviceprincipal", {"AZURE_TENANT_ID": "t", "AZURE_CLIENT_ID": "c"})
    assert set(AUTH_MODES) == {"interactive", "devicecode", "serviceprincipal", "managedidentity",
                           "sql", "windows"}


def test_device_code_prompt_is_shown_through_the_callback(monkeypatch):
    import azure.identity as identity

    captured = {}

    class FakeDevice:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(identity, "DeviceCodeCredential", FakeDevice)
    shown = []
    make_credential("devicecode", {"AZURE_TENANT_ID": "tenant-1"}, prompt=shown.append)
    assert captured["tenant_id"] == "tenant-1"
    captured["prompt_callback"]("https://login.example.test/devicelogin", "ABC123", None)
    assert shown == ["To sign in, open https://login.example.test/devicelogin and enter the "
                     "code ABC123"]


def test_other_modes_build_the_expected_credentials(monkeypatch):
    import azure.identity as identity

    built = {}
    for name in ("InteractiveBrowserCredential", "ClientSecretCredential",
                 "ManagedIdentityCredential"):
        monkeypatch.setattr(identity, name,
                            lambda *a, _n=name, **k: built.setdefault(_n, (a, k)) and None)
    make_credential("interactive", {}, prompt=lambda m: None)
    make_credential("serviceprincipal", {"AZURE_TENANT_ID": "t", "AZURE_CLIENT_ID": "c",
                                         "AZURE_CLIENT_SECRET": "s"})
    make_credential("managedidentity", {"AZURE_CLIENT_ID": "mi"})
    assert built["ClientSecretCredential"][0] == ("t", "c", "s")
    assert built["ManagedIdentityCredential"][1] == {"client_id": "mi"}
    assert "InteractiveBrowserCredential" in built
