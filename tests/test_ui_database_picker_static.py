"""Checks on the Run screen's database drop-down that need no browser."""

from synthgen.ui.app import STATIC

RUN_JS = (STATIC / "run.js").read_text(encoding="utf-8")


def test_the_drop_down_appears_only_when_the_owner_has_set_a_prefix():
    assert "safety.database_picker || { enabled: false }" in RUN_JS
    assert RUN_JS.count("picker.enabled ?") >= 2        # the list and its note


def test_typing_a_database_name_still_works_and_is_what_a_run_sends():
    assert "field('Database', database" in RUN_JS
    assert "database: database.value || null" in RUN_JS


def test_the_list_follows_the_server_and_the_sign_in_and_asks_the_right_endpoint():
    assert "/api/sqlserver/databases?server=" in RUN_JS
    assert "server.addEventListener('change', loadDatabases)" in RUN_JS
    assert "auth.addEventListener('change', loadDatabases)" in RUN_JS


def test_picking_a_database_fills_in_the_box():
    assert "database.value = dbSelect.value" in RUN_JS


def test_the_screen_cannot_create_a_database():
    for gone in ("Create database", "New database", "method: 'POST', json: { server"):
        assert gone not in RUN_JS


def test_nothing_in_the_picker_builds_markup_from_data():
    for banned in ("innerHTML", "insertAdjacentHTML", "document.write"):
        assert banned not in RUN_JS


def test_the_sign_in_is_above_the_list_and_starts_on_the_sql_login_when_it_is_ready():
    assert RUN_JS.index("field('Sign-in', auth") < RUN_JS.index("field('Existing databases'")
    assert "picker.enabled && safety.sql_login_allowed && safety.sql_login_variables_set" in RUN_JS
    assert "auth.value = 'sql'" in RUN_JS
