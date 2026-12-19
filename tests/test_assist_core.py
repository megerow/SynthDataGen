"""The assistant core with a fake AI service: the owner's rules, what is sent and returned."""

import datetime as dt
import json

import pytest

from synthgen.assist import context as ctx
from synthgen.assist.audit import AuditLog
from synthgen.assist.claude import ClaudeProvider
from synthgen.assist.corpus import load_sections
from synthgen.assist.inputs import ChatInputs
from synthgen.assist.providers import AssistError, Reply, ToolCall, ToolSpec
from synthgen.assist.registry import (
    TASKS,
    TOOLS,
    ContextProvider,
    PolicyError,
    Task,
    Tool,
    load_prompt,
    register_context,
    register_task,
    register_tool,
)
from synthgen.assist.service import AssistRefused, provider_ready, run_chat
from synthgen.pools.providers import ProviderError
from synthgen.safety import AssistantSettings, SafetySettings
from synthgen.schema import parse_ddl

SECRET = "sk-ant-THIS-MUST-NEVER-APPEAR-123"
DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (contact_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL);
"""


def settings(**kw):
    base = {"enabled": True, "model": "claude-test-1"}
    terms = kw.pop("terms", {})
    return SafetySettings(terms=terms, max_tokens=max((len(k) for k in terms), default=1),
                          assistant=AssistantSettings(**{**base, **kw}))


def inputs(**kw):
    base = {"question": "x", "project": "Demo", "user": "demo.analyst", "tab": "settings",
            "schema": parse_ddl(DDL), "config": {"volumes": {"company": 5}}}
    return ChatInputs(**{**base, **kw})


class FakeAI:
    name = "fake"

    def __init__(self, reply=None, fail=None):
        self.reply = reply or Reply("Hello.", (), 120, 30)
        self.fail = fail
        self.calls = []

    def chat(self, system, messages, tools, max_tokens):
        self.calls.append({"system": system, "messages": list(messages), "tools": list(tools),
                           "max_tokens": max_tokens})
        if self.fail:
            raise self.fail
        return self.reply


@pytest.fixture()
def audit(tmp_path):
    return AuditLog(tmp_path / "assist.log")


def ask(text, **kw):
    return [{"role": "user", "content": text}], kw


def run(messages, *, safety=None, ai=None, audit_log=None, inp=None):
    return run_chat("ask", messages, inp or inputs(), safety or settings(), ai or FakeAI(),
                    audit_log)


# --- the Claude connection -----------------------------------------------------------------


class FakeTransport:
    def __init__(self, reply=None, fail=None):
        self.reply, self.fail, self.posts = reply, fail, []

    def post_json(self, url, headers, payload, timeout):
        self.posts.append((url, dict(headers), payload))
        if self.fail:
            raise self.fail
        return self.reply

    def get_json(self, *a, **k):
        raise AssertionError("the assistant never GETs")


def test_claude_sends_the_documented_shape_and_parses_text_tools_and_usage():
    transport = FakeTransport({
        "content": [{"type": "text", "text": "Open "}, {"type": "text", "text": "it."},
                    {"type": "tool_use", "id": "t1", "name": "open_tab",
                     "input": {"tab": "run"}}],
        "usage": {"input_tokens": 11, "output_tokens": 7}, "stop_reason": "tool_use"})
    spec = ToolSpec("open_tab", "d", {"type": "object", "properties": {}})
    ai = ClaudeProvider("claude-test-1", env={"ANTHROPIC_API_KEY": SECRET}, transport=transport)
    got = ai.chat("SYSTEM", [{"role": "user", "content": "hi"}], [spec], 256)
    url, headers, payload = transport.posts[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == SECRET and "anthropic-version" in headers
    assert payload["model"] == "claude-test-1" and payload["max_tokens"] == 256
    assert payload["system"] == "SYSTEM" and payload["messages"] == [{"role": "user",
                                                                       "content": "hi"}]
    assert payload["tools"] == [{"name": "open_tab", "description": "d",
                                 "input_schema": {"type": "object", "properties": {}}}]
    assert got.text == "Open it." and got.input_tokens == 11 and got.output_tokens == 7
    assert got.tool_calls == (ToolCall("t1", "open_tab", {"tab": "run"}),)
    assert SECRET not in json.dumps(payload)


def test_no_tools_means_no_tools_field():
    transport = FakeTransport({"content": [{"type": "text", "text": "ok"}]})
    ClaudeProvider("m", env={"ANTHROPIC_API_KEY": "k"}, transport=transport).chat("s", [], [], 10)
    assert "tools" not in transport.posts[0][2]


def test_a_missing_key_or_model_is_a_clear_error():
    with pytest.raises(AssistError, match="ANTHROPIC_API_KEY"):
        ClaudeProvider("m", env={})
    with pytest.raises(AssistError, match="model"):
        ClaudeProvider("", env={"ANTHROPIC_API_KEY": "k"})


@pytest.mark.parametrize("error, shown", [
    ("HTTP 401 from api.anthropic.com: bad key sk-ant-x", "the key was refused"),
    ("HTTP 404 from api.anthropic.com: model: nope", "model was not found"),
    ("HTTP 429 from api.anthropic.com: slow", "try again shortly"),
    ("HTTP 500 from api.anthropic.com: boom", "HTTP 500 from api.anthropic.com"),
    ("cannot reach api.anthropic.com: refused", "Check the network"),
])
def test_errors_are_friendly_and_carry_no_server_text_or_key(error, shown):
    ai = ClaudeProvider("m", env={"ANTHROPIC_API_KEY": SECRET},
                        transport=FakeTransport(fail=ProviderError(error)))
    with pytest.raises(AssistError) as caught:
        ai.chat("s", [{"role": "user", "content": "q"}], [], 10)
    message = str(caught.value)
    assert shown in message
    assert SECRET not in message and "bad key" not in message and "boom" not in message


def test_an_unexpected_reply_is_an_error():
    ai = ClaudeProvider("m", env={"ANTHROPIC_API_KEY": "k"}, transport=FakeTransport({"x": 1}))
    with pytest.raises(AssistError, match="unexpected"):
        ai.chat("s", [], [], 10)


# --- the registry's rules --------------------------------------------------------------------


def test_a_tool_that_writes_is_refused():
    bad = Tool(ToolSpec("save_everything", "d", {"type": "object"}, writes=True),
               lambda a, i: None)
    with pytest.raises(PolicyError, match="proposal the user applies"):
        register_tool(bad)
    assert "save_everything" not in TOOLS


def test_an_unknown_data_class_or_task_or_part_is_refused():
    with pytest.raises(PolicyError):
        register_context(ContextProvider("rows", "rows", lambda i, s: ""))
    with pytest.raises(PolicyError):
        register_task(Task("do_anything", "ask", ("guide",)))
    with pytest.raises(PolicyError):
        register_task(Task("explain_failure", "ask", ("nope",)))


def test_prompts_are_versioned_files():
    prompt = load_prompt("ask")
    assert prompt.version >= 1 and "GUIDE SECTIONS" in prompt.text
    assert TASKS["ask"].tools == ("open_tab",)


# --- masking -----------------------------------------------------------------------------------


def test_the_masker_hides_places_and_people():
    text = (r"failed at C:\Users\m020682\proj\a.sql on azwd-sb4.example.net (10.1.2.3) by m020682, "
            "mail jo@firm.example.com see /workspace/Proj/config.yaml and config.schema.json "
            r"or \\fileserver\share\x")
    out = ctx.mask(text, user="WSGR\\m020682", hosts=("azwd-sb4.example.net",))
    for gone in ("m020682", "azwd-sb4", "10.1.2.3", "jo@firm", "/workspace", "fileserver", "C:\\"):
        assert gone not in out, gone
    for kept in ("<path>", "<server>", "<ip>", "<email>", "<user>", "config.schema.json"):
        assert kept in out, kept


def test_the_masker_leaves_ordinary_text_alone():
    assert ctx.mask("Settings > Loading lists tables such as company.", user="ab") == \
        "Settings > Loading lists tables such as company."


# --- what is built -------------------------------------------------------------------------


def test_the_context_has_the_guide_names_settings_and_messages():
    inp = inputs(question="how do I skip a table when loading",
                 config_problems=["config.yaml:3: error: bad"])
    parts = {p.id: p for p in ctx.build_context(TASKS["ask"], inp, settings())}
    assert set(parts) == {"guide", "names", "suggestions", "settings", "messages"}
    assert "[skipping-tables-and-emptying-tables-first]" in parts["guide"].text
    assert "company_contact(contact_id INT PK NOT NULL, company_id INT NOT NULL)" in \
        parts["names"].text
    assert "volumes" in parts["settings"].text and "settings tab of project Demo" in \
        parts["settings"].text
    assert "config.yaml:3: error: bad" in parts["messages"].text


def test_safety_and_packs_never_go_into_the_settings_part():
    cfg = {"volumes": {"company": 5}, "safety": {"extra_denylist_files": ["secret.txt"]},
           "packs": ["private-pack.yaml"]}
    text = {p.id: p for p in ctx.build_context(TASKS["ask"], inputs(config=cfg), settings())}[
        "settings"].text
    assert "secret.txt" not in text and "private-pack" not in text and "volumes" in text


def test_a_project_list_is_named_but_its_contents_never_reach_the_assistant(tmp_path):
    (tmp_path / "lists").mkdir()
    (tmp_path / "lists" / "job_titles.txt").write_text("Sentinel Title One\nSentinel Title Two\n",
                                                       encoding="utf-8")
    cfg = {"volumes": {"company": 5}, "tables": {"company": {"columns": {
        "name": {"generator": "choice", "values_file": "lists/job_titles.txt"}}}}}
    parts = ctx.build_context(TASKS["ask"], inputs(config=cfg), settings())
    text = "\n".join(p.text for p in parts if p.id != "guide")
    assert "lists/job_titles.txt" in text and "Sentinel" not in text


def test_no_assistant_code_reads_project_lists():
    from pathlib import Path

    import synthgen.assist as assist

    for path in Path(assist.__file__).parent.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "synthgen.lists" not in source and "from synthgen import lists" not in source, path
        assert "LIST_DIR" not in source, path


def test_a_data_class_the_owner_has_not_allowed_is_left_out():
    safety = settings(data_classes=("help", "names"))
    parts = {p.id for p in ctx.build_context(TASKS["ask"], inputs(), safety)}
    assert parts == {"guide", "names", "suggestions"}


def test_a_denylisted_term_in_the_names_refuses_the_assistant_without_saying_which():
    ddl = "CREATE TABLE zzclient (zzclient_id INT NOT NULL PRIMARY KEY);"
    safety = settings(terms={("zzclient",): ("denylist.txt:1",)})
    with pytest.raises(ctx.ContextRefused) as caught:
        ctx.build_context(TASKS["ask"], inputs(schema=parse_ddl(ddl)), safety)
    assert "zzclient" not in str(caught.value) and "denylist" in str(caught.value)


def test_masked_parts_do_not_carry_the_user_name_or_host():
    inp = inputs(user="m020682", hosts=("azwd-sb4.example.net",),
                 config_problems=["cannot reach azwd-sb4.example.net as m020682"])
    text = "\n".join(p.text for p in ctx.build_context(TASKS["ask"], inp, settings())
                     if p.id != "guide")
    assert "m020682" not in text and "azwd-sb4" not in text


# --- what the tool noticed -----------------------------------------------------------------

LINK_DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE deal (deal_id INT NOT NULL PRIMARY KEY, parent_company_id INT NULL, label VARCHAR(5));
CREATE TABLE note (note_id INT NOT NULL PRIMARY KEY, company_id INT NOT NULL);
"""
FINDINGS = [
    {"id": "needs-generator", "severity": "bad", "text": "1 column has no way to be filled.",
     "why": "deal.shape needs a generator."},
    {"id": "link-candidates", "severity": "info", "text": "Two columns look like links.",
     "why": "x"},
    {"id": "draft", "severity": "info", "text": "You have a draft.", "why": ""},
]


def noticed(safety, **kw):
    inp = inputs(schema=parse_ddl(LINK_DDL), findings=FINDINGS, **kw)
    parts = {p.id: p.text for p in ctx.build_context(TASKS["ask"], inp, safety)}
    return parts.get("suggestions", "")


def test_the_model_is_given_the_candidate_links_and_why_they_are_guesses():
    text = noticed(settings())
    assert "note.company_id -> company.company_id" in text
    assert "deal.parent_company_id -> company.company_id" in text
    assert "ends with the name of company_id" in text and "the person must confirm" in text


def test_other_findings_need_the_settings_class_and_repeats_are_left_out():
    text = noticed(settings())
    assert "1 column has no way to be filled." in text and "deal.shape needs a generator." in text
    assert "You have a draft." not in text and "Two columns look like links" not in text


def test_without_the_settings_class_only_the_links_from_names_remain():
    text = noticed(settings(data_classes=("help", "names")))
    assert "note.company_id -> company.company_id" in text
    assert "needs a generator" not in text


def test_without_the_names_class_nothing_about_tables_is_sent():
    safety = settings(data_classes=("help", "settings", "messages"))
    inp = inputs(schema=parse_ddl(LINK_DDL), findings=FINDINGS)
    parts = {p.id for p in ctx.build_context(TASKS["ask"], inp, safety)}
    assert "suggestions" not in parts and "names" not in parts


def test_the_suggestions_reach_the_model_under_their_own_heading(audit):
    ai = FakeAI()
    run(ask("which links should I declare?")[0], ai=ai, audit_log=audit,
        inp=inputs(schema=parse_ddl(LINK_DDL), findings=FINDINGS))
    system = ai.calls[0]["system"]
    assert "WHAT THE TOOL NOTICED" in system and "note.company_id -> company.company_id" in system


def test_the_prompts_tell_the_model_how_to_use_them_and_how_to_declare_a_link():
    assert "WHAT THE TOOL NOTICED" in load_prompt("ask").text
    proposing = load_prompt("propose_edit").text
    assert "WHAT THE TOOL NOTICED" in proposing and "WHOLE list" in proposing
    assert "schema.declared_fks" in proposing


# --- audit -----------------------------------------------------------------------------------


def test_the_audit_line_has_counts_and_no_text(audit):
    audit.append(user="u", project="p", model="m", task="ask", prompt_version=1, input_tokens=5,
                 output_tokens=2, outcome="ok", message="SECRET WORDS", reply="MORE")
    raw = audit.path.read_text(encoding="utf-8")
    assert "SECRET" not in raw and "MORE" not in raw
    line = json.loads(raw)
    assert set(line) == {"utc", "user", "project", "model", "task", "prompt_version",
                         "input_tokens", "output_tokens", "outcome"}


def test_the_daily_count_is_per_user_per_day_and_ignores_refusals(audit):
    audit.append(user="a", outcome="ok")
    audit.append(user="a", outcome="error")
    audit.append(user="a", outcome="refused")
    audit.append(user="b", outcome="ok")
    assert audit.count_today("a") == 2 and audit.count_today("b") == 1
    assert audit.count_today("c") == 0
    tomorrow = dt.datetime.now(dt.UTC) + dt.timedelta(days=1)
    assert audit.count_today("a", now=tomorrow) == 0


# --- a whole call --------------------------------------------------------------------------


def test_readiness_reports_the_reason_and_never_the_key():
    assert provider_ready(settings(enabled=False, model=""), {})[0] is False
    assert "model" in provider_ready(settings(model=""), {})[1]
    ready, reason = provider_ready(settings(), {})
    assert not ready and "ANTHROPIC_API_KEY" in reason and "-e ANTHROPIC_API_KEY" in reason
    assert provider_ready(settings(), {"ANTHROPIC_API_KEY": SECRET}) == (True, "")


def test_off_means_no_call_at_all(audit):
    ai = FakeAI()
    with pytest.raises(AssistRefused) as caught:
        run(*ask("hi")[:1], safety=settings(enabled=False, model=""), ai=ai, audit_log=audit)
    assert caught.value.status == 403 and ai.calls == [] and not audit.path.exists()


def test_a_task_the_owner_has_not_allowed_is_refused(audit):
    ai = FakeAI()
    with pytest.raises(AssistRefused) as caught:
        run_chat("propose_edit", ask("hi")[0], inputs(), settings(), ai, audit)
    assert caught.value.status == 403 and ai.calls == []
    with pytest.raises(AssistRefused):
        run_chat("nonsense", ask("hi")[0], inputs(), settings(), ai, audit)


def test_a_good_question_sends_the_system_prompt_context_and_the_conversation(audit):
    ai = FakeAI()
    messages = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "answer"},
                {"role": "user", "content": "how do I skip a table when loading"}]
    result = run(messages, ai=ai, audit_log=audit, safety=settings(max_output_tokens=300))
    call = ai.calls[0]
    assert call["max_tokens"] == 300 and call["messages"] == messages
    assert [t.name for t in call["tools"]] == ["open_tab"]
    assert call["system"].startswith("You are the help assistant")
    assert "GUIDE SECTIONS" in call["system"] and "PROJECT FACTS (names)" in call["system"]
    assert result.reply == "Hello." and result.usage == {"input_tokens": 120, "output_tokens": 30}
    line = json.loads(audit.path.read_text(encoding="utf-8"))
    assert line["task"] == "ask" and line["outcome"] == "ok" and line["input_tokens"] == 120
    assert line["prompt_version"] == load_prompt("ask").version


def test_only_the_most_recent_messages_are_sent_and_it_starts_with_the_person(audit):
    ai = FakeAI()
    messages = []
    for i in range(10):
        messages += [{"role": "user", "content": f"q{i}"},
                     {"role": "assistant", "content": f"a{i}"}]
    messages.append({"role": "user", "content": "last"})
    run(messages, ai=ai, audit_log=audit, safety=settings(history_messages=4))
    sent = ai.calls[0]["messages"]
    assert sent[-1]["content"] == "last" and sent[0]["role"] == "user" and len(sent) <= 4


@pytest.mark.parametrize("messages, text", [
    ([], "nothing to ask"),
    ([{"role": "assistant", "content": "x"}], "must be a question"),
    ([{"role": "user", "content": "   "}], "must be a question"),
    ([{"role": "system", "content": "x"}], "expected form"),
    ([{"role": "user", "content": "x" * 4001}], "longer than"),
])
def test_a_malformed_conversation_is_refused_before_any_call(audit, messages, text):
    ai = FakeAI()
    with pytest.raises(AssistRefused, match=text):
        run(messages, ai=ai, audit_log=audit)
    assert ai.calls == []


def test_a_conversation_that_is_too_long_is_refused_with_advice(audit):
    ai = FakeAI()
    messages = [{"role": "user", "content": "q"}] * 4
    with pytest.raises(AssistRefused, match="Clear") as caught:
        run(messages, ai=ai, audit_log=audit, safety=settings(max_messages=3))
    assert caught.value.status == 429 and ai.calls == []


def test_a_denylisted_word_in_the_question_is_refused_and_not_echoed(audit):
    ai = FakeAI()
    safety = settings(terms={("zzclient",): ("denylist.txt:1",)})
    with pytest.raises(AssistRefused) as caught:
        run(ask("what about zzclient")[0], safety=safety, ai=ai, audit_log=audit)
    assert "zzclient" not in str(caught.value) and ai.calls == [] and not audit.path.exists()


def test_the_daily_limit_stops_the_call(audit):
    ai = FakeAI()
    audit.append(user="demo.analyst", outcome="ok")
    audit.append(user="demo.analyst", outcome="ok")
    with pytest.raises(AssistRefused, match="today's limit") as caught:
        run(ask("hi")[0], safety=settings(max_calls_per_day=2), ai=ai, audit_log=audit)
    assert caught.value.status == 429 and ai.calls == []


def test_a_failing_service_is_a_502_with_a_safe_message_and_an_audit_line(audit):
    ai = FakeAI(fail=AssistError("The assistant could not be reached: HTTP 500 from api."))
    with pytest.raises(AssistRefused) as caught:
        run(ask("hi")[0], ai=ai, audit_log=audit)
    assert caught.value.status == 502
    assert json.loads(audit.path.read_text(encoding="utf-8"))["outcome"] == "error"


def test_tool_calls_become_actions_and_unknown_or_bad_ones_are_dropped(audit):
    reply = Reply("See the settings.", (
        ToolCall("1", "open_tab", {"tab": "settings", "section": "relationships"}),
        ToolCall("2", "open_tab", {"tab": "settings", "section": "relationships"}),   # repeat
        ToolCall("3", "open_tab", {"tab": "../../etc"}),                              # not a tab
        ToolCall("4", "run_everything", {}),                                          # no such tool
        ToolCall("5", "open_tab", {"tab": "run", "section": "loading"}),   # section: settings only
    ))
    result = run(ask("hi")[0], ai=FakeAI(reply), audit_log=audit)
    assert result.actions == [
        {"type": "open_tab", "route": {"tab": "settings", "section": "relationships"}},
        {"type": "open_tab", "route": {"tab": "run"}}]


def test_citations_are_taken_out_of_the_text_and_returned_as_links(audit):
    ids = [s.id for s in load_sections()]
    real = next(i for i in ids if i.startswith("skipping-tables"))
    reply = Reply(f"Tick the table under Tables to skip.\n\nSources: [{real}], [not-a-section]")
    result = run(ask("hi")[0], ai=FakeAI(reply), audit_log=audit)
    assert result.reply == "Tick the table under Tables to skip."
    assert [c["id"] for c in result.citations] == [real]
    assert result.citations[0]["route"] == {"tab": "run"}


def test_an_empty_reply_gets_a_plain_fallback(audit):
    result = run(ask("hi")[0], ai=FakeAI(Reply("", ())), audit_log=audit)
    assert "could not produce an answer" in result.reply


def test_the_key_never_reaches_the_service_through_our_own_text(audit):
    ai = FakeAI()
    run(ask("hi")[0], ai=ai, audit_log=audit,
        inp=inputs(config={"volumes": {"company": 5}}))
    assert SECRET not in json.dumps(ai.calls, default=str)
