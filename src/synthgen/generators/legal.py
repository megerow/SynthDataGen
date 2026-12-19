"""Legal-flavored generators for fictional entities. All output is invented."""

from __future__ import annotations

import random
import re
import unicodedata

from synthgen import safety
from synthgen import wordlists as data
from synthgen.generators.base import Generator, GeneratorError, fit, register


def _surname(rng: random.Random) -> str:
    return rng.choice(data.SURNAME_PREFIXES) + rng.choice(data.SURNAME_SUFFIXES)


def _person(rng: random.Random) -> tuple[str, str]:
    return rng.choice(data.FIRST_NAMES), _surname(rng).capitalize()


def _short_company(rng: random.Random) -> str:
    return f"{rng.choice(data.COMPANY_PREFIXES)} {rng.choice(data.COMPANY_KINDS)}"


def _city(rng: random.Random) -> str:
    root = rng.choice(data.CITY_ROOTS)
    if rng.random() < 0.4:
        return f"{rng.choice(data.CITY_PREFIXES)} {root}"
    return root


@register("person_name")
class PersonName(Generator):
    def generate(self, rng, index, row):
        first, last = _person(rng)
        return fit(f"{first} {last}", self.column)


DEFAULT_GENDER_LABELS = ("Male", "Female")


def gender_labels(params) -> tuple[str, str]:
    """The (male, female) labels a ``gender`` column uses, with the defaults filled in."""
    return str(params.get("male", DEFAULT_GENDER_LABELS[0])), \
        str(params.get("female", DEFAULT_GENDER_LABELS[1]))


@register("gender")
class Gender(Generator):
    """Male or Female (labels settable). A ``given_name`` column can follow it."""

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.male, self.female = gender_labels(params)
        if self.male == self.female:
            raise GeneratorError("gender `male` and `female` labels must differ")
        share = params.get("male_share", 0.5)
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 1:
            raise GeneratorError(f"gender `male_share` must be a number from 0 to 1; got {share!r}")
        self.male_share = float(share)

    def generate(self, rng, index, row):
        return fit(self.male if rng.random() < self.male_share else self.female, self.column)


@register("given_name")
class GivenName(Generator):
    """One given name, for a first-name or middle-name column.

    With ``initial: true`` it returns only the first letter, for a middle-initial column. With
    ``gender: <column>`` the name matches that column's value in the same row. The engine passes
    the linked column's labels in as ``_gender_labels``, so they always agree with it.
    """

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.initial = params.get("initial", False)
        if not isinstance(self.initial, bool):
            raise GeneratorError(
                f"given_name `initial` must be true or false; got {self.initial!r}")
        self.gender = params.get("gender")
        if self.gender is not None and not isinstance(self.gender, str):
            raise GeneratorError(f"given_name `gender` must be a column name; got {self.gender!r}")
        self.labels = tuple(params.get("_gender_labels", DEFAULT_GENDER_LABELS))

    def _pool(self, row):
        if not self.gender:
            return data.FIRST_NAMES
        wanted = self.gender.lower()
        value = next((v for k, v in row.items() if k.lower() == wanted), None)
        if value == self.labels[0]:
            return data.MALE_NAMES
        if value == self.labels[1]:
            return data.FEMALE_NAMES
        return data.FIRST_NAMES            # NULL or an unknown value: any name will do

    def generate(self, rng, index, row):
        name = rng.choice(self._pool(row))
        return name[0].upper() if self.initial else fit(name, self.column)


@register("last_name")
class LastName(Generator):
    """One invented surname."""

    def generate(self, rng, index, row):
        return fit(_surname(rng).capitalize(), self.column)


@register("company_name")
class CompanyName(Generator):
    def generate(self, rng, index, row):
        return fit(f"{_short_company(rng)} {rng.choice(data.COMPANY_SUFFIXES)}", self.column)


_DOCUMENT_KINDS = ["Engagement-Letter", "Agreement", "Invoice", "Memo", "Summary", "Schedule",
                   "Notice", "Report", "Draft", "Exhibit", "Minutes", "Statement"]
_EXTENSION = re.compile(r"^[A-Za-z0-9]{1,8}$")


@register("filename")
class Filename(Generator):
    """A fictional file name such as ``Corvan-Biologics_Agreement_000012.pdf``.

    The row counter makes every name different, and a name that has to be shortened keeps its
    extension.
    """

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        if "extension" in params and "extensions" in params:
            raise GeneratorError("filename takes `extension` (one type) or `extensions` (a list), "
                                 "not both")
        chosen = ([params["extension"]] if "extension" in params
                  else params.get("extensions", ["pdf", "docx", "xlsx", "txt"]))
        self.extensions = [str(e).lstrip(".") for e in chosen]
        bad = [e for e in self.extensions if not _EXTENSION.match(e)]
        if not self.extensions or bad:
            raise GeneratorError(
                f"filename extensions must be short words like pdf or docx; got {bad or 'none'}")

    def generate(self, rng, index, row):
        extension = rng.choice(self.extensions)
        stem = (f"{rng.choice(data.COMPANY_PREFIXES)}_{rng.choice(_DOCUMENT_KINDS)}_"
                f"{index + 1:06d}")
        stem = re.sub(r"[^A-Za-z0-9_-]", "-", stem)
        room = self.column.length - len(extension) - 1 if self.column.length else None
        if room is not None and room > 0 and len(stem) > room:
            stem = stem[:room]
        return f"{stem}.{extension}"


# How the first and last parts of a name-based address are ordered and joined.
EMAIL_FORMATS = {
    "first.last": (("first", "last"), "."), "first_last": (("first", "last"), "_"),
    "first-last": (("first", "last"), "-"), "firstlast": (("first", "last"), ""),
    "last.first": (("last", "first"), "."), "last_first": (("last", "first"), "_"),
    "lastfirst": (("last", "first"), ""),
}
MIN_LOCAL_ROOM = 6      # a name-based address needs room for a short name and a repeat number


def _address_part(value: object) -> str:
    """A name as it appears in an address: accents folded, lower case, only a-z and 0-9."""
    text = unicodedata.normalize("NFKD", str(value))
    plain = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]", "", plain)


@register("email")
class Email(Generator):
    """An address in a reserved domain.

    On its own it invents a name and adds a number. With ``first_name`` and ``last_name`` (columns
    of the same table) it is built from the row's own names: ``first_chars`` and ``last_chars`` keep
    only the first N characters of a part, ``format`` sets the order and separator, and a repeated
    address gets 2, 3, ... on the repeats only, so a UNIQUE column works.
    """

    def __init__(self, params, column, env):
        super().__init__(params, column, env)
        self.domain = params.get("domain", "example.com")
        if not safety.is_reserved_domain(self.domain):
            raise GeneratorError(
                f"email domain {self.domain!r} is not a reserved example domain "
                "(use example.com, example.net, example.org, or a .test/.invalid/.example name)"
            )
        self.first_col = params.get("first_name")
        self.last_col = params.get("last_name")
        self.linked = self.first_col is not None or self.last_col is not None
        if not self.linked:
            for name in ("first_chars", "last_chars", "format"):
                if name in params:
                    raise GeneratorError(f"email `{name}` needs `first_name` and `last_name`")
            return
        if self.first_col is None or self.last_col is None:
            raise GeneratorError("email needs both `first_name` and `last_name`, or neither")
        for name in ("first_name", "last_name"):
            if not isinstance(params[name], str) or not params[name]:
                raise GeneratorError(f"email `{name}` must be a column name")
        self.chars = {}
        for part in ("first", "last"):
            value = params.get(f"{part}_chars")
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)
                                      or value < 1):
                raise GeneratorError(f"email `{part}_chars` must be a whole number, 1 or more")
            self.chars[part] = value
        fmt = params.get("format", "first.last")
        if fmt not in EMAIL_FORMATS:
            raise GeneratorError(f"email `format` must be one of {', '.join(EMAIL_FORMATS)}")
        self.order, self.separator = EMAIL_FORMATS[fmt]
        self.room = None
        if column.length and column.length > 0:
            self.room = column.length - len(self.domain) - 1       # characters left before the @
            if self.room < MIN_LOCAL_ROOM:
                raise GeneratorError(
                    f"column {column.name!r} ({column.length} characters) is too short for "
                    f"addresses at {self.domain}; it needs at least "
                    f"{len(self.domain) + 1 + MIN_LOCAL_ROOM}")
        self._used: set[str] = set()                # local parts already given out
        self._next: dict[str, int] = {}             # base -> the next repeat number to try
        self._last: tuple[int, str, str, int] | None = None   # (row, base, local, number)

    def generate(self, rng, index, row):
        if not self.linked:
            first, last = _person(rng)
            local = re.sub(r"[^a-z0-9.]", "", f"{first}.{last}".lower())
            return fit(f"{local}{rng.randint(1, 999)}@{self.domain}", self.column)
        parts = {"first": self._part(row, self.first_col, "first", rng),
                 "last": self._part(row, self.last_col, "last", rng)}
        base = self.separator.join(parts[k] for k in self.order)
        return f"{self._unique(base, index)}@{self.domain}"

    def _part(self, row, column, kind, rng) -> str:
        wanted = column.lower()
        value = next((v for k, v in row.items() if k.lower() == wanted), None)
        text = _address_part(value) if value is not None else ""
        if not text:       # NULL, or nothing usable (for example a non-Latin name): invent one
            text = _address_part(rng.choice(data.FIRST_NAMES) if kind == "first"
                                 else _surname(rng))
        limit = self.chars[kind]
        return text[:limit] if limit else text

    def _unique(self, base: str, index: int) -> str:
        if self.room is not None:
            base = base[: self.room]
        if self._last is not None and self._last[0] == index:
            # The same row drawn again (a rule rejected the first try): release what it took.
            _, old_base, old_local, old_number = self._last
            self._used.discard(old_local)
            self._next[old_base] = min(self._next.get(old_base, old_number), old_number)
        number = self._next.get(base, 1)
        while True:
            suffix = "" if number == 1 else str(number)
            keep = len(base) if self.room is None else min(len(base), self.room - len(suffix))
            local = base[:keep] + suffix
            if local not in self._used:
                break
            number += 1
        self._used.add(local)
        self._next[base] = number + 1
        self._last = (index, base, local, number)
        return local


@register("phone")
class Phone(Generator):
    def generate(self, rng, index, row):
        line = safety.PHONE_LINE_BASE + rng.randrange(safety.PHONE_LINE_COUNT)
        return fit(f"({rng.choice(data.AREA_CODES)}) {safety.PHONE_EXCHANGE}-{line:04d}",
                   self.column)


@register("matter_title")
class MatterTitle(Generator):
    def generate(self, rng, index, row):
        action, subject = rng.choice(data.MATTER_ACTIONS)
        title = f"{action} " + subject.format(co=_short_company(rng), co2=_short_company(rng))
        return fit(title, self.column)


@register("billing_code")
class BillingCode(Generator):
    def generate(self, rng, index, row):
        return fit(f"{rng.choice(data.PHASE_CODES)}-{rng.choice(data.ACTIVITY_CODES)}",
                   self.column)


@register("city_name")
class CityName(Generator):
    def generate(self, rng, index, row):
        return fit(_city(rng), self.column)


@register("office_name")
class OfficeName(Generator):
    def generate(self, rng, index, row):
        return fit(f"{_city(rng)} Office", self.column)


@register("country_code")
class CountryCode(Generator):
    def generate(self, rng, index, row):
        return rng.choice(data.COUNTRY_CODES)


@register("practice_area")
class PracticeArea(Generator):
    def generate(self, rng, index, row):
        return fit(rng.choice(data.PRACTICE_AREAS), self.column)
