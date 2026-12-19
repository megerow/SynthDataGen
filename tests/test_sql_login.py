"""SQL login (user name + password) for the SQL Server loader: locked, from the environment only."""

import json

import pytest

from fakes_sqlserver import Connector, FakeDb
from synthgen.loaders import LoadError
from synthgen.loaders.auth import AuthError, SqlLogin, make_credential, sql_login_status
from synthgen.loaders.sqlserver import (
    SqlServerLoader,
    SqlServerTarget,
    check_target,
    connection_string,
    open_connection,
)
from synthgen.safety import SafetyError, load_safety

SERVER = "sandbox-sql.contoso.example.net"
PASSWORD = "p;w}d=Sec{ret"          # awkward on purpose: ; } = {
USER = "svc_synth"


def safety_dir(tmp_path, monkeypatch, *, sql_auth):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    lines = [f"sql_server_allowlist: [{SERVER}]"]
    if sql_auth is not None:
        lines.append(f"sql_authentication: {sql_auth}")
    (base / "safety.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def login():
    return SqlLogin(USER, PASSWORD)


def target():
    return SqlServerTarget(SERVER, "devdb")


# --- the locked setting ---------------------------------------------------------------


def test_sql_login_is_off_unless_the_locked_settings_turn_it_on(tmp_path, monkeypatch):
    assert safety_dir(tmp_path, monkeypatch, sql_auth=None).sql_authentication is False
    assert safety_dir(tmp_path, monkeypatch, sql_auth="true").sql_authentication is True


def test_the_setting_must_be_true_or_false(tmp_path, monkeypatch):
    with pytest.raises(SafetyError, match="true or false"):
        safety_dir(tmp_path, monkeypatch, sql_auth="'yes please'")


# --- credentials from the environment -------------------------------------------------


def test_credentials_come_from_the_environment_and_hide_the_password():
    credential = make_credential("sql", {"SYNTHGEN_SQL_UID": USER, "SYNTHGEN_SQL_PWD": PASSWORD})
    assert isinstance(credential, SqlLogin) and credential.pwd == PASSWORD
    assert PASSWORD not in repr(credential) and PASSWORD not in str(credential)
    assert USER not in repr(credential)


def test_missing_variables_are_named_without_values():
    with pytest.raises(AuthError, match="SYNTHGEN_SQL_PWD"):
        make_credential("sql", {"SYNTHGEN_SQL_UID": USER})
    with pytest.raises(AuthError, match="SYNTHGEN_SQL_UID"):
        make_credential("sql", {})
    assert sql_login_status({"SYNTHGEN_SQL_UID": USER, "SYNTHGEN_SQL_PWD": PASSWORD}) is True
    assert sql_login_status({"SYNTHGEN_SQL_UID": USER}) is False


# --- the connection string ------------------------------------------------------------


def test_connection_string_escapes_the_login_and_keeps_encryption():
    text = connection_string(target(), login())
    assert "UID={svc_synth};" in text
    assert "PWD={p;w}}d=Sec{ret};" in text                  # '}' doubled, ';' and '=' inside braces
    assert "Encrypt=yes;TrustServerCertificate=no;" in text
    assert "UID=" not in connection_string(target())        # the Entra path is unchanged


def test_a_login_with_a_line_break_is_refused():
    with pytest.raises(LoadError, match="cannot be used"):
        connection_string(target(), SqlLogin("a\nb", "x"))


# --- refusing and using it ------------------------------------------------------------


def test_a_sql_login_is_refused_when_the_safety_settings_do_not_allow_it(tmp_path, monkeypatch):
    safety = safety_dir(tmp_path, monkeypatch, sql_auth="false")
    connect = Connector(FakeDb())
    with pytest.raises(LoadError, match="not enabled"):
        open_connection(target(), safety, login(), connect)
    assert connect.calls == []                              # never even tried to connect


def test_an_allowed_login_connects_with_no_token_and_the_host_must_still_be_listed(
        tmp_path, monkeypatch):
    safety = safety_dir(tmp_path, monkeypatch, sql_auth="true")
    connect = Connector(FakeDb())
    open_connection(target(), safety, login(), connect)
    conn_str, attrs = connect.calls[0]
    assert "UID={svc_synth}" in conn_str and attrs == {}
    other = SqlServerTarget("unlisted.contoso.example.net", "devdb")
    with pytest.raises(LoadError, match="allowlist"):
        open_connection(other, safety, login(), Connector(FakeDb()))


def test_check_target_works_with_a_login_and_reports_the_refusal(tmp_path, monkeypatch):
    allowed = safety_dir(tmp_path, monkeypatch, sql_auth="true")
    results = check_target(target(), allowed, login(), connect=Connector(FakeDb()))
    sign_in = next(r for r in results if r.name == "sign-in")
    assert sign_in.ok and "SQL login" in sign_in.detail
    denied = safety_dir(tmp_path, monkeypatch, sql_auth="false")
    refused = check_target(target(), denied, login(), connect=Connector(FakeDb()))
    assert next(r for r in refused if r.name == "sign-in").ok is False


def test_the_password_never_appears_in_errors_or_results(tmp_path, monkeypatch):
    safety = safety_dir(tmp_path, monkeypatch, sql_auth="true")
    failing = Connector(FakeDb(), error=RuntimeError(f"Login failed for {USER} / {PASSWORD}"))
    with pytest.raises(LoadError) as caught:
        open_connection(target(), safety, login(), failing)
    results = check_target(target(), safety, login(), connect=failing)
    assert PASSWORD not in str(caught.value)
    assert PASSWORD not in json.dumps([r.detail for r in results])


def test_a_load_does_not_put_the_password_in_the_manifest(tmp_path, monkeypatch):
    safety = safety_dir(tmp_path, monkeypatch, sql_auth="true")
    loader = SqlServerLoader(target(), safety, login(), connect=Connector(FakeDb()))
    assert PASSWORD not in repr(loader.credential)
