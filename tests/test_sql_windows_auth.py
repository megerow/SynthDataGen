"""Windows sign-in and the locked certificate exception for the SQL Server loader."""

import pytest

from fakes_sqlserver import Connector, FakeDb
from synthgen.loaders import LoadError
from synthgen.loaders.auth import AuthError, WindowsLogin, make_credential
from synthgen.loaders.sqlserver import (
    SqlServerTarget,
    check_target,
    connection_string,
    open_connection,
)
from synthgen.safety import SafetyError, certificate_unverified, load_safety

SERVER = "sandbox-sql.contoso.example.net"
OTHER = "other-sql.contoso.example.net"


def safety_dir(tmp_path, monkeypatch, *, windows=None, trust=None):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    lines = [f"sql_server_allowlist: [{SERVER}, {OTHER}]"]
    if windows is not None:
        lines.append(f"windows_authentication: {windows}")
    if trust is not None:
        lines.append(f"trust_server_certificate_hosts: {trust}")
    (base / "safety.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))
    return load_safety()


def target(server=SERVER):
    return SqlServerTarget(server, "devdb")


# --- locked settings ------------------------------------------------------------------


def test_both_are_off_by_default(tmp_path, monkeypatch):
    settings = safety_dir(tmp_path, monkeypatch)
    assert settings.windows_authentication is False and settings.trust_cert_hosts == ()
    assert not certificate_unverified(SERVER, settings)


def test_settings_are_validated(tmp_path, monkeypatch):
    with pytest.raises(SafetyError, match="windows_authentication"):
        safety_dir(tmp_path, monkeypatch, windows="'sure'")
    with pytest.raises(SafetyError, match="wildcard"):
        safety_dir(tmp_path, monkeypatch, trust="['*.contoso.example.net']")


def test_the_certificate_exception_matches_exact_names_only(tmp_path, monkeypatch):
    settings = safety_dir(tmp_path, monkeypatch, trust=f"[{SERVER}]")
    assert certificate_unverified(SERVER, settings)
    assert certificate_unverified(f"tcp:{SERVER.upper()},1433", settings)
    assert not certificate_unverified(OTHER, settings)
    assert not certificate_unverified("evil." + SERVER, settings)


# --- connection string ----------------------------------------------------------------


def test_encryption_is_always_required_and_trust_is_off_unless_asked():
    plain = connection_string(target())
    assert "Encrypt=yes;TrustServerCertificate=no;" in plain
    trusted = connection_string(target(), trust_certificate=True)
    assert "Encrypt=yes;TrustServerCertificate=yes;" in trusted
    assert "Encrypt=no" not in trusted


def test_windows_sign_in_has_no_user_name_or_password():
    text = connection_string(target(), windows=True)
    assert "Trusted_Connection=yes;" in text
    assert "UID=" not in text and "PWD=" not in text


# --- using them -----------------------------------------------------------------------


def test_windows_sign_in_is_refused_unless_allowed(tmp_path, monkeypatch):
    settings = safety_dir(tmp_path, monkeypatch, windows="false")
    connect = Connector(FakeDb())
    with pytest.raises(LoadError, match="not enabled"):
        open_connection(target(), settings, WindowsLogin(), connect)
    assert connect.calls == []


def test_an_allowed_windows_sign_in_connects_without_a_token(tmp_path, monkeypatch):
    settings = safety_dir(tmp_path, monkeypatch, windows="true")
    connect = Connector(FakeDb())
    open_connection(target(), settings, WindowsLogin(), connect)
    conn_str, attrs = connect.calls[0]
    assert "Trusted_Connection=yes" in conn_str and attrs == {}
    assert "TrustServerCertificate=no" in conn_str          # not on the exception list


def test_only_listed_servers_skip_certificate_verification(tmp_path, monkeypatch, capsys):
    settings = safety_dir(tmp_path, monkeypatch, windows="true", trust=f"[{SERVER}]")
    listed, unlisted = Connector(FakeDb()), Connector(FakeDb())
    open_connection(target(), settings, WindowsLogin(), listed)
    open_connection(target(OTHER), settings, WindowsLogin(), unlisted)
    assert "TrustServerCertificate=yes" in listed.calls[0][0]
    assert "TrustServerCertificate=no" in unlisted.calls[0][0]
    err = capsys.readouterr().err
    assert err.count("is not verified") == 1 and SERVER in err      # said once, for the listed one


def test_check_target_says_when_the_certificate_is_not_verified(tmp_path, monkeypatch):
    settings = safety_dir(tmp_path, monkeypatch, windows="true", trust=f"[{SERVER}]")
    results = check_target(target(), settings, WindowsLogin(), connect=Connector(FakeDb()))
    certificate = next(r for r in results if r.name == "certificate")
    assert certificate.ok and "not verified" in certificate.detail
    assert next(r for r in results if r.name == "sign-in").ok


def test_the_credential_for_windows_holds_no_secret_and_is_not_offered_in_docker():
    assert isinstance(make_credential("windows", {}), WindowsLogin)
    with pytest.raises(AuthError, match="Docker"):
        make_credential("windows", {"SYNTHGEN_IN_DOCKER": "1"})
