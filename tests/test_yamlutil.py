"""Text that YAML 1.1 reads as another type must be quoted when the UI saves it."""

import pytest

from synthgen.ui.configedit import apply_ops, to_plain

BASE = "# keep this comment\nversion: 1\ntables:\n  t:\n    columns: {}\n"


def save(values):
    ops = [{"op": "set", "path": ["tables", "t", "columns", "IsLeadInvestor"],
            "value": {"generator": "choice", "values": values}}]
    return apply_ops(BASE, ops)


def read(text):
    return to_plain(text)["tables"]["t"]["columns"]["IsLeadInvestor"]["values"]


def test_yes_and_no_stay_text():
    text = save(["Yes", "No"])
    assert read(text) == ["Yes", "No"]
    assert '"Yes"' in text and '"No"' in text


@pytest.mark.parametrize("values", [
    ["on", "OFF", "y", "n", "True", "false"],
    ["null", "~", "Null"],
    ["1", "1.5", "0x1F", "1e3", "2026-01-01", "12:30"],
    ["a: b", "- x", "# not a comment", "", " padded "],
    ["plain", "Mr Smith", "Acme Ltd", "é", "naïve"],
])
def test_values_read_back_exactly_as_saved(values):
    assert read(save(values)) == values


def test_ordinary_text_is_left_unquoted_and_comments_survive():
    text = save(["plain", "Mr Smith"])
    assert "- plain\n" in text and "- Mr Smith\n" in text
    assert "# keep this comment" in text


def test_a_real_boolean_is_still_a_boolean():
    assert read(save([True, False])) == [True, False]


def test_multiline_text_round_trips():
    assert read(save(["line one\nline two"])) == ["line one\nline two"]
