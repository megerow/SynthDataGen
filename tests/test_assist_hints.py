"""Rule-based hints: one test per rule, on small invented schemas (no AI)."""

from synthgen.assist.hints import ProjectState, build_hints
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
CREATE TABLE company_contact (
    contact_id INT NOT NULL PRIMARY KEY,
    company_id INT NOT NULL,
    label VARCHAR(40) NOT NULL
);
CREATE TABLE matter (
    matter_id INT NOT NULL PRIMARY KEY,
    company_id INT NOT NULL REFERENCES company (company_id),
    location GEOGRAPHY NOT NULL,
    notes GEOMETRY NULL
);
"""


def state(**kw):
    config = kw.pop("config", {})
    schema = kw.pop("schema", None) or parse_ddl(DDL)
    return ProjectState(schema=schema, config=config, previewed=kw.pop("previewed", True), **kw)


def ids(hints):
    return [h.id for h in hints]


def test_a_healthy_project_that_was_previewed_has_nothing_to_say():
    ddl = "CREATE TABLE t (t_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);"
    described = {"tables": {"t": {"column_docs": {"t_id": {"description": "The key."},
                                                  "name": {"description": "A fictional name."}}}}}
    assert build_hints(state(schema=parse_ddl(ddl), config=described)) == []


def test_config_problems_come_first_and_name_the_first_one():
    hints = build_hints(state(config_problems=["config.yaml:7: error: unknown setting 'x'", "b"]))
    assert hints[0].id == "config-problems" and hints[0].severity == "bad"
    assert "2 problems" in hints[0].text and "unknown setting 'x'" in hints[0].why
    assert hints[0].route == {"tab": "settings"}
    assert "1 problem." in build_hints(state(config_problems=["one"]))[0].text


def test_columns_with_no_way_to_be_filled_are_listed_and_not_null_is_blocking():
    got = {h.id: h for h in build_hints(state())}["needs-generator"]
    assert got.severity == "bad" and "matter.location" in got.why and "matter.notes" in got.why
    assert got.route == {"tab": "settings", "section": "columns"}


def test_a_column_the_config_already_sets_is_not_listed():
    config = {"tables": {"matter": {"columns": {"location": {"generator": "choice"},
                                                "notes": {"generator": "choice"}}}}}
    assert "needs-generator" not in ids(build_hints(state(config=config)))


def test_a_schema_qualified_table_and_any_letter_case_match_the_config():
    ddl = "CREATE TABLE app.thing (thing_id INT NOT NULL PRIMARY KEY, spot GEOGRAPHY NOT NULL);"
    config = {"tables": {"app.thing": {"columns": {"SPOT": {"generator": "choice"}}}}}
    assert "needs-generator" in ids(build_hints(state(schema=parse_ddl(ddl))))
    assert "needs-generator" not in ids(build_hints(state(schema=parse_ddl(ddl), config=config)))


def test_only_nullable_columns_without_a_generator_is_a_warning():
    ddl = "CREATE TABLE t (t_id INT NOT NULL PRIMARY KEY, shape GEOGRAPHY NULL);"
    got = build_hints(state(schema=parse_ddl(ddl)))[0]
    assert got.severity == "warn" and "stay empty" in got.why


def test_many_columns_are_summarised():
    cols = ",".join(f"g{i} GEOGRAPHY NULL" for i in range(7))
    got = build_hints(state(schema=parse_ddl(f"CREATE TABLE t (t_id INT PRIMARY KEY,{cols});")))[0]
    assert "7 columns have" in got.text and "and 3 more" in got.why


POOL_CONFIG = {"tables": {"company": {"columns": {"name": {
    "generator": "text", "mode": "pool", "pool": "blurbs"}}}}}


def test_a_pool_that_is_used_but_missing_or_unapproved_is_flagged():
    missing = build_hints(state(config=POOL_CONFIG, pools=[]))
    assert "pool-missing-blurbs" in ids(missing)
    unapproved = build_hints(state(config=POOL_CONFIG, pools=[
        {"name": "blurbs", "valid": True, "approved": False}]))
    assert "pool-not-approved-blurbs" in ids(unapproved)
    approved = build_hints(state(config=POOL_CONFIG, pools=[
        {"name": "blurbs", "valid": True, "approved": True}]))
    assert not [i for i in ids(approved) if i.startswith("pool-")]


def test_a_pool_nobody_uses_is_not_flagged():
    got = build_hints(state(pools=[{"name": "idle", "valid": True, "approved": False}]))
    assert not [i for i in ids(got) if i.startswith("pool-")]


def test_a_column_that_looks_like_a_link_is_suggested_until_it_is_declared():
    got = {h.id: h for h in build_hints(state())}["link-candidates"]
    assert "company_contact.company_id → company" in got.why
    assert got.route == {"tab": "settings", "section": "relationships"} and got.severity == "info"
    schema = parse_ddl(DDL)
    apply_declared_fks(schema, [{"table": "company_contact", "columns": ["company_id"],
                                 "references": {"table": "company", "columns": ["company_id"]}}])
    assert "link-candidates" not in ids(build_hints(state(schema=schema)))


def test_an_ambiguous_or_mismatched_name_is_not_suggested():
    ddl = """
    CREATE TABLE a (id_x INT NOT NULL PRIMARY KEY);
    CREATE TABLE b (id_x INT NOT NULL PRIMARY KEY);
    CREATE TABLE c (c_id INT NOT NULL PRIMARY KEY, id_x INT NOT NULL);
    CREATE TABLE p (p_id INT NOT NULL PRIMARY KEY);
    CREATE TABLE q (q_id INT NOT NULL PRIMARY KEY, p_id VARCHAR(10) NOT NULL);
    """
    assert "link-candidates" not in ids(build_hints(state(schema=parse_ddl(ddl))))


def test_a_draft_is_mentioned_and_a_changed_base_is_warned_about():
    plain = build_hints(state(has_draft=True))
    assert "draft" in ids(plain)
    changed = [h for h in build_hints(state(has_draft=True, draft_base="changed"))
               if h.id == "draft"][0]
    assert "shared settings changed" in changed.why and changed.route == {"tab": "drafts"}


def test_a_missing_preview_is_suggested():
    got = [h for h in build_hints(state(previewed=False)) if h.id == "no-preview"]
    assert got and got[0].route == {"tab": "preview"}


def test_hints_are_ordered_by_severity_and_serialise():
    hints = build_hints(state(previewed=False, has_draft=True))
    order = [h.severity for h in hints]
    assert order == sorted(order, key=["bad", "warn", "info"].index)
    assert set(hints[0].to_dict()) == {"id", "severity", "text", "why", "route"}


# --- candidate links, structured -------------------------------------------------------------


def test_a_column_ending_with_another_tables_key_name_is_a_candidate():
    from synthgen.assist.hints import link_candidates

    ddl = """
    CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY, name VARCHAR(40) NOT NULL);
    CREATE TABLE deal (deal_id INT NOT NULL PRIMARY KEY, parent_company_id INT NULL,
                       lead_company_id INT NULL, id INT NULL);
    """
    got = {(c.table, c.column): c for c in link_candidates(parse_ddl(ddl))}
    assert set(got) == {("deal", "parent_company_id"), ("deal", "lead_company_id")}
    one = got[("deal", "parent_company_id")]
    assert one.parent == "company" and one.parent_column == "company_id"
    assert "ends with the name of company_id" in one.reason and "(INT)" in one.reason
    assert str(one) == "deal.parent_company_id → company"


def test_a_short_key_name_never_matches_as_a_suffix():
    from synthgen.assist.hints import link_candidates

    ddl = """
    CREATE TABLE a (id INT NOT NULL PRIMARY KEY);
    CREATE TABLE b (b_id INT NOT NULL PRIMARY KEY, a_id INT NULL, valid INT NULL);
    """
    assert link_candidates(parse_ddl(ddl)) == []


def test_an_exact_name_is_preferred_and_a_type_mismatch_or_two_owners_is_skipped():
    from synthgen.assist.hints import link_candidates

    ddl = """
    CREATE TABLE company (company_id INT NOT NULL PRIMARY KEY);
    CREATE TABLE firm (company_id INT NOT NULL PRIMARY KEY);
    CREATE TABLE note (note_id INT NOT NULL PRIMARY KEY, company_id INT NULL);
    CREATE TABLE person (person_id INT NOT NULL PRIMARY KEY, owner_person_id VARCHAR(5) NULL);
    """
    assert link_candidates(parse_ddl(ddl)) == []      # two tables own company_id; the type differs


def test_checking_the_same_text_from_several_requests_at_once_does_not_collide(tmp_path):
    """The page asks for the settings and the hints together; both validate the same text."""
    import threading

    from synthgen.workspace import Workspace

    ddl = tmp_path / "schema.sql"
    ddl.write_text("CREATE TABLE t (t_id INT NOT NULL PRIMARY KEY);", encoding="utf-8")
    ws = Workspace(tmp_path / "ws", create=True)
    project = ws.create_project("Demo", ddl)
    text = project.config_path("config.yaml").read_text(encoding="utf-8")
    errors: list[Exception] = []

    def check():
        try:
            for _ in range(25):
                project.validate_text(text, "config.yaml")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=check) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert not list(project.path.glob(".check-*"))          # and nothing is left behind


# --- documentation: descriptions, renames and stale review marks ---------------------------------

DOCS_DDL = """
CREATE TABLE clients (client_id INT NOT NULL PRIMARY KEY, status VARCHAR(10) NOT NULL
    CHECK (status IN ('open', 'closed')), note VARCHAR(40) NULL, extra VARCHAR(40) NULL,
    other VARCHAR(40) NULL);
CREATE TABLE matters (matter_id INT NOT NULL PRIMARY KEY,
    client_id INT NOT NULL REFERENCES clients(client_id), title VARCHAR(80) NULL);
"""


def docs_hint(hints, hint_id):
    return next((h for h in hints if h.id == hint_id), None)


def test_few_descriptions_get_a_hint_that_names_keys_and_coded_columns_first():
    hint = docs_hint(build_hints(state(schema=parse_ddl(DOCS_DDL))), "descriptions")
    assert hint.text == "0 of 8 columns have a description." and hint.route == {"tab": "docs"}
    assert hint.why.endswith("columns: clients.client_id, clients.status, matters.matter_id, "
                             "matters.client_id and 4 more.")
    assert "open" not in hint.why                       # names only, never the CHECK values
    docs = {"tables": {t: {"column_docs": {c: {"description": "x."} for c in cols}}
                       for t, cols in (("clients", ["client_id", "status", "note", "extra"]),
                                       ("matters", ["matter_id", "client_id", "title"]))}}
    assert docs_hint(build_hints(state(schema=parse_ddl(DOCS_DDL), config=docs)),
                     "descriptions") is None              # 7 of 8 is enough


def exported(ddl, config=None):
    from synthgen.docs.snapshot import make_snapshot
    return make_snapshot(parse_ddl(ddl), config or {}, "legal")


def test_nothing_to_say_without_an_export_or_when_nothing_changed():
    schema = parse_ddl(DOCS_DDL)
    quiet = {"renamed-since-export", "review-stale"}
    assert not quiet & set(ids(build_hints(state(schema=schema))))
    same = build_hints(state(schema=schema, exported=exported(DOCS_DDL)))
    assert not quiet & set(ids(same))


def test_a_renamed_table_and_column_get_the_pin_that_keeps_the_old_id():
    renamed = DOCS_DDL.replace("TABLE matters", "TABLE cases").replace("note VARCHAR",
                                                                       "remark VARCHAR")
    hint = docs_hint(build_hints(state(schema=parse_ddl(renamed), exported=exported(DOCS_DDL))),
                     "renamed-since-export")
    assert hint.severity == "warn" and "2 tables or columns" in hint.text
    assert "cases looks like matters renamed: set tables.cases.id to matters" in hint.why
    assert "clients.remark looks like note renamed: set tables.clients.column_docs.remark.id to " \
           "note" in hint.why
    pinned = {"tables": {"cases": {"id": "matters"},
                         "clients": {"column_docs": {"remark": {"id": "note"}}}}}
    assert docs_hint(build_hints(state(schema=parse_ddl(renamed), config=pinned,
                                       exported=exported(DOCS_DDL))),
                     "renamed-since-export") is None


def test_a_removed_column_is_listed_as_gone():
    fewer = DOCS_DDL.replace(" other VARCHAR(40) NULL", "").replace("extra VARCHAR(40) NULL,",
                                                                   "extra VARCHAR(40) NULL")
    hint = docs_hint(build_hints(state(schema=parse_ddl(fewer), exported=exported(DOCS_DDL))),
                     "renamed-since-export")
    assert "Gone, or renamed beyond recognition: clients.other" in hint.why


def test_a_changed_table_still_marked_reviewed_is_flagged():
    marked = {"tables": {"clients": {"reviewed": True}, "matters": {"reviewed": True}}}
    changed = DOCS_DDL.replace("note VARCHAR(40)", "note VARCHAR(40), added INT")
    hints = build_hints(state(schema=parse_ddl(changed), config=marked,
                              exported=exported(DOCS_DDL, marked)))
    hint = docs_hint(hints, "review-stale")
    assert hint.text.startswith("1 table changed") and "clients" in hint.why
    assert "matters" not in hint.why
    unmarked = build_hints(state(schema=parse_ddl(changed), exported=exported(DOCS_DDL)))
    assert docs_hint(unmarked, "review-stale") is None
