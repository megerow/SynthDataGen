"""The Run screen offers "Load into a sandbox SQL Server" only when a server is permitted."""

from synthgen.ui.app import STATIC

RUN_JS = (STATIC / "run.js").read_text(encoding="utf-8")


def test_the_sql_server_action_is_left_out_when_no_server_is_permitted():
    assert ("ACTIONS.filter(([v]) => v !== 'load_sqlserver' || "
            "safety.allowed_sql_servers.length > 0)") in RUN_JS
    # the drop-down is built from the filtered list, not from the full one
    assert "offered.map(([v, l])" in RUN_JS
    assert "ACTIONS.map(" not in RUN_JS


def test_the_other_actions_are_always_offered():
    for value in ("validate", "generate", "load_sqlite"):
        assert f"['{value}'," in RUN_JS
