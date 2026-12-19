"""The guide bundled in the package, its sections, and the keyword search over them (no AI)."""

from pathlib import Path

import pytest

from synthgen.assist.corpus import GUIDE_PATH, load_sections, section_by_id, split_sections
from synthgen.assist.search import Index, search, tokens

DOCS_GUIDE = Path(__file__).parent.parent / "docs" / "guide" / "USER-GUIDE.md"


def test_the_bundled_guide_is_the_documentation_guide():
    assert GUIDE_PATH.read_bytes() == DOCS_GUIDE.read_bytes(), (
        "run: python scripts/sync_assist_guide.py")


# --- sections -------------------------------------------------------------------------------


def test_sections_have_unique_ids_and_a_body():
    sections = load_sections()
    assert len(sections) > 30
    ids = [s.id for s in sections]
    assert len(ids) == len(set(ids))
    assert all(s.title and s.plain for s in sections)
    assert "contents" not in ids


def test_headings_inside_code_blocks_are_not_sections():
    md = ("## Real\ntext\n```yaml\n# a comment, not a heading\n## also not\n```\nmore\n"
          "## Next\nbody\n")
    got = split_sections(md)
    assert [s.title for s in got] == ["Real", "Next"]
    assert "also not" in got[0].text


def test_children_know_their_parents_and_inherit_the_screen():
    md = "## 4. Tour\n### Settings\nbody\n#### Deeper\ntext\n"
    got = {s.title: s for s in split_sections(md)}
    assert got["Deeper"].path == ("4. Tour", "Settings")
    assert got["Deeper"].crumb == "4. Tour › Settings › Deeper"
    assert got["Deeper"].route == {"tab": "settings"}


def test_known_screens_are_mapped():
    by_title = {s.title: s for s in load_sections()}
    assert by_title["`load`"].route == {"tab": "settings", "section": "loading"}
    assert by_title["Skipping tables, and emptying tables first"].route == {"tab": "run"}
    assert by_title["Review changes (approvers)"].route == {"page": "review"}
    assert by_title["`validate`"].route is None      # a command-line section has no screen


def test_the_plain_text_drops_images_and_link_targets():
    md = "## S\n![shot](images/a.png)\nSee [the guide](#x) and `code`.\n"
    plain = split_sections(md)[0].plain
    assert "images" not in plain and "#x" not in plain and "the guide" in plain and "`" not in plain


def test_a_section_can_be_found_by_id():
    first = load_sections()[0]
    assert section_by_id(first.id) == first and section_by_id("nope") is None


# --- tokens ---------------------------------------------------------------------------------


def test_tokens_split_snake_case_and_stem_lightly():
    got = tokens("skip_tables, approved Approvers")
    assert "skip_tabl" in got and "skip" in got and "tabl" in got
    assert tokens("approve") == tokens("approved") or "approv" in tokens("approve")
    assert tokens("the and of how do I") == []


# --- search ---------------------------------------------------------------------------------

# Real questions and a section that must be among the top three results. The set is the test of
# the search: add to it when a question fails in use.
QUESTIONS = [
    ("how do I skip a table when loading", "Skipping tables, and emptying tables first"),
    ("empty tables before loading", "Skipping tables, and emptying tables first"),
    ("what is a preset", "`presets`"),
    ("how do I make a column a yes or no choice", "Generators"),
    ("who can approve a text pool", "Text pools"),
    ("how do I move a project to another computer", "Export and import a project"),
    ("how do I export my project to share it", "Export and import a project"),
    ("load into SQL Server with Windows sign in", "SQL Server options"),
    ("my column has no foreign key how do I link it", "`schema`"),
    ("what is the safety.yaml file", "`safety.yaml`"),
    ("how many rows are created per table", "Top-level settings"),
    ("why are some values very long or blank", "`edge_cases`"),
    ("what are edge cases", "`edge_cases`"),
    ("environment variables for the claude key", "8. Environment variables"),
    ("adopt a draft into the shared settings", "Review changes (approvers)"),
    ("what does validate-config do", "`validate-config`"),
    ("how do I use a sample file for a varbinary column", "Samples"),
    ("text pool is not approved", "Text pools"),
    ("what distributions can I use", "`distributions`"),
    ("what is a rule", "Rules tab"),
    ("how do I load into SQLite", "`load` command"),
    ("what is a draft", "My changes"),
    ("how do I add a sample file to a project", "Samples"),
    ("who is an approver", "Review changes (approvers)"),
]


def test_there_are_enough_questions():
    assert len(QUESTIONS) >= 20


@pytest.mark.parametrize("question, expected", QUESTIONS)
def test_a_question_finds_its_section_in_the_top_three(question, expected):
    titles = [h.section.title for h in search(question, 3)]
    assert expected in titles, f"{question!r} gave {titles}"


def test_results_are_the_same_every_time_and_ordered_by_score():
    a, b = search("skip tables when loading", 5), search("skip tables when loading", 5)
    assert [h.section.id for h in a] == [h.section.id for h in b]
    scores = [h.score for h in a]
    assert scores == sorted(scores, reverse=True) and len(a) == 5


def test_a_result_has_a_short_snippet_with_the_matching_words():
    hit = search("skip a table when loading", 1)[0]
    assert 0 < len(hit.snippet) <= 260
    assert "skip" in hit.snippet.lower()
    assert hit.terms


def test_nothing_to_search_for_gives_nothing():
    assert search("", 5) == [] and search("the and of", 5) == [] and search("zzzzqqqq", 5) == []


def test_title_words_count_more_than_body_words():
    md = "## Alpha\nnothing relevant\n## Beta\nthe word llama appears once here\n## Llama\nshort\n"
    index = Index(tuple(split_sections(md)))
    assert index.search("llama", 3)[0].section.title == "Llama"


def test_synonyms_bridge_the_wording_but_count_less_than_typed_words():
    md = "## Export\nexport and import a project\n## Other\nmove the sofa\n"
    index = Index(tuple(split_sections(md)))
    assert index.search("transfer", 2)[0].section.title == "Export"
    assert index.search("move", 2)[0].section.title == "Other"
