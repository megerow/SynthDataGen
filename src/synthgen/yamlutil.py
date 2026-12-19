"""Round-trip YAML writing that reads back the same way the tool reads configs.

The tool reads configs with PyYAML, which follows YAML 1.1: an unquoted ``Yes``, ``No``, ``On`` or
``Off`` is a boolean there. The round-trip writer (ruamel) follows YAML 1.2 and leaves such text
unquoted, so a choice list ``["Yes", "No"]`` saved from the UI came back as ``[true, false]``.
This writer quotes any text string that PyYAML would not read back as the same string.
"""

from __future__ import annotations

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.representer import RoundTripRepresenter


def reads_back_as_text(value: str) -> bool:
    """Whether PyYAML reads ``value`` back, written plain, as exactly this string."""
    try:
        return yaml.safe_load(value) == value
    except yaml.YAMLError:
        return False


class _Representer(RoundTripRepresenter):
    pass


def _represent_str(representer: RoundTripRepresenter, data: str):
    quoted = '"' if "\n" not in data and not reads_back_as_text(data) else None
    return representer.represent_scalar("tag:yaml.org,2002:str", data, style=quoted)


_Representer.add_representer(str, _represent_str)


def round_trip_yaml() -> YAML:
    """A ruamel round-trip YAML object that keeps comments and layout and quotes ambiguous text."""
    y = YAML()
    y.Representer = _Representer
    y.preserve_quotes = True
    y.width = 100000  # never re-wrap long lines
    y.indent(mapping=2, sequence=4, offset=2)
    return y
