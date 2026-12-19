"""The assistant's locked settings: off by default, validated, and shown on the Safety page."""

import pytest
from fastapi.testclient import TestClient

from synthgen.safety import SafetyError, load_safety
from synthgen.ui.app import create_app


def write_safety(tmp_path, monkeypatch, text):
    base = tmp_path / "safety"
    base.mkdir(exist_ok=True)
    (base / "denylist.txt").write_text("", encoding="utf-8")
    (base / "safety.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setenv("SYNTHGEN_SAFETY_DIR", str(base))


def test_it_is_off_with_safe_limits_when_nothing_is_said(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, "{}\n")
    a = load_safety().assistant
    assert a.enabled is False and a.model == "" and a.provider == "anthropic"
    assert a.tasks == ("ask",)
    assert a.data_classes == ("help", "names", "settings", "messages")
    assert (a.max_output_tokens, a.max_messages, a.history_messages, a.max_calls_per_day) == (
        1024, 30, 12, 200)


def test_the_shipped_file_turns_it_on_with_a_model_and_an_empty_file_leaves_it_off(
        tmp_path, monkeypatch):
    monkeypatch.delenv("SYNTHGEN_SAFETY_DIR", raising=False)
    shipped = load_safety().assistant
    assert shipped.enabled is True and shipped.model       # a model is required when enabled
    write_safety(tmp_path, monkeypatch, "")
    assert load_safety().assistant.enabled is False         # no setting at all: off


def test_a_full_valid_setting_is_read(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch, """
assistant_enabled: true
assistant_model: claude-haiku-5-5
assistant_tasks: [ask, explain_failure, ask]
assistant_data_classes: [help, names]
assistant_max_output_tokens: 512
assistant_max_messages: 10
assistant_history_messages: 6
assistant_max_calls_per_day: 50
""")
    a = load_safety().assistant
    assert a.enabled and a.model == "claude-haiku-5-5"
    assert a.tasks == ("ask", "explain_failure")            # repeats are dropped
    assert a.data_classes == ("help", "names")
    assert (a.max_output_tokens, a.max_messages, a.history_messages, a.max_calls_per_day) == (
        512, 10, 6, 50)


@pytest.mark.parametrize("text, message", [
    ("assistant_enabled: yes please\n", "assistant_enabled"),
    ("assistant_enabled: true\n", "assistant_model is not set"),
    ("assistant_enabled: true\nassistant_model: ''\n", "assistant_model is not set"),
    ("assistant_model: 'bad model!'\n", "assistant_model"),
    ("assistant_model: 12\n", "assistant_model"),
    ("assistant_provider: openai\n", "assistant_provider"),
    ("assistant_tasks: [ask, run_everything]\n", "assistant_tasks"),
    ("assistant_tasks: ask\n", "assistant_tasks"),
    ("assistant_data_classes: [rows]\n", "assistant_data_classes"),
    ("assistant_max_output_tokens: 0\n", "assistant_max_output_tokens"),
    ("assistant_max_output_tokens: 99999\n", "assistant_max_output_tokens"),
    ("assistant_max_messages: true\n", "assistant_max_messages"),
    ("assistant_history_messages: 1\n", "assistant_history_messages"),
    ("assistant_max_calls_per_day: -5\n", "assistant_max_calls_per_day"),
])
def test_bad_values_are_refused_with_the_setting_named(tmp_path, monkeypatch, text, message):
    write_safety(tmp_path, monkeypatch, text)
    with pytest.raises(SafetyError, match=message):
        load_safety()


def test_the_safety_page_reports_the_state_and_never_the_key(tmp_path, monkeypatch):
    write_safety(tmp_path, monkeypatch,
                 "assistant_enabled: true\nassistant_model: claude-haiku-5-5\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-THIS-MUST-NEVER-APPEAR")
    app = create_app(tmp_path / "workspace", port=8765, token="t", user="alice")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        reply = client.get("/api/safety")
    body = reply.json()
    assert body["assistant"]["enabled"] is True and body["assistant"]["key_set"] is True
    assert body["assistant"]["model"] == "claude-haiku-5-5"
    assert body["assistant"]["tasks"] == ["ask"]
    assert "THIS-MUST-NEVER-APPEAR" not in reply.text
