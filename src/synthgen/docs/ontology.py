"""A draft ontology (OWL in Turtle) inferred from a data dictionary by fixed rules.

A schema cannot say what the real-world concepts are, so this is a starting point for a person to
review, not a finished model. Every inferred class and property carries ``skos:note "draft: ..."``
and the header says so. Rules:

* table -> ``owl:Class``; non-key, non-link column -> ``owl:DatatypeProperty`` (range from the
  SQL type)
* link -> functional ``owl:ObjectProperty`` from the child class to the parent class
* a table with exactly two links and at most two other columns -> flagged as a *junction*, and a
  candidate relationship between the two parents is added
* a table whose whole primary key is its link -> ``rdfs:subClassOf`` the parent (a hint)

Identifiers are made from names with every character outside letters and digits dropped, so a name
cannot add Turtle syntax; text goes into escaped literals; the base IRI is checked.
"""

from __future__ import annotations

import re

from synthgen.docs.dictionary import ColumnDoc, Dictionary, LinkDoc, TableDoc

DRAFT = "draft: inferred from the schema, needs review"
_BASE_OK = re.compile(r"^https?://[^\s<>\"{}|\\^`]+[#/]$")
_PARTS = re.compile(r"[A-Za-z0-9]+")
_CAMEL_GAP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SQL_BASE = re.compile(r"^[A-Za-z0-9_ ]+")

_XSD = {
    "INT": "int", "INTEGER": "int", "BIGINT": "long", "SMALLINT": "short",
    "TINYINT": "unsignedByte", "DECIMAL": "decimal", "NUMERIC": "decimal", "MONEY": "decimal",
    "SMALLMONEY": "decimal", "FLOAT": "double", "REAL": "float", "BIT": "boolean",
    "DATE": "date", "DATETIME": "dateTime", "DATETIME2": "dateTime", "SMALLDATETIME": "dateTime",
    "DATETIMEOFFSET": "dateTime", "TIME": "time", "BINARY": "base64Binary",
    "VARBINARY": "base64Binary", "IMAGE": "base64Binary", "ROWVERSION": "base64Binary",
}
_PREFIXES = (
    ("owl", "http://www.w3.org/2002/07/owl#"),
    ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
    ("rdfs", "http://www.w3.org/2000/01/rdf-schema#"),
    ("xsd", "http://www.w3.org/2001/XMLSchema#"),
    ("skos", "http://www.w3.org/2004/02/skos/core#"),
    ("dcterms", "http://purl.org/dc/terms/"),
)


class OntologyError(ValueError):
    """An option that cannot be used (shown to the person as is)."""


def default_base_iri(project: str) -> str:
    """A namespace under example.com (reserved for documentation), from the project's name."""
    slug = re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")[:60] or "project"
    return f"https://example.com/ontology/{slug}#"


def _lit(text: str) -> str:
    """A Turtle string literal: quotes, backslashes and control characters escaped."""
    out = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _one_line(text: str) -> str:
    """Collapse all whitespace in ``text`` to single spaces."""
    return " ".join(text.split())


def _camel(text: str, fallback: str) -> str:
    """Letters and digits only, each word starting with a capital: ``deal_item`` -> ``DealItem``."""
    parts = _PARTS.findall(text)
    word = "".join(p[0].upper() + p[1:] for p in parts)
    return word if word else fallback


def _humanize(text: str) -> str:
    """Turn a name such as ``ClosedAt`` or ``deal_item`` into words (``Closed At``)."""
    words = _PARTS.findall(_CAMEL_GAP.sub(" ", text))
    return " ".join(words) if words else _one_line(text)


class _Local:
    """Hands out local names that never repeat."""

    def __init__(self) -> None:
        """Start with no names handed out."""
        self.used: set[str] = set()

    def take(self, base: str) -> str:
        """Return ``base``, or ``base`` with a number added when it was already handed out."""
        name, n = base, 1
        while name in self.used:
            n += 1
            name = f"{base}_{n}"
        self.used.add(name)
        return name


def _xsd(col: ColumnDoc) -> str:
    """Return the ``xsd:`` datatype for a column's SQL type (string when unknown)."""
    match = _SQL_BASE.match(col.data_type.upper())
    base = match.group(0).strip() if match else ""
    return "xsd:" + _XSD.get(base, "string")


def _block(subject: str, rows: list[tuple[str, str]]) -> str:
    """Format one subject and its (predicate, object) pairs as a Turtle statement."""
    head = f"{subject} {rows[0][0]} {rows[0][1]}"
    rest = [f"    {p} {o}" for p, o in rows[1:]]
    return " ;\n".join([head, *rest]) + " .\n"


def _check_base(base_iri: str) -> str:
    """Return ``base_iri`` if it is an acceptable namespace, otherwise raise OntologyError."""
    if not _BASE_OK.match(base_iri):
        raise OntologyError("the base IRI must be an http(s) address with no spaces or "
                            "<>\"{}|\\^` characters, ending in # or /")
    return base_iri


def _is_subclass_link(table: TableDoc, link: LinkDoc) -> bool:
    """Return whether the link is the whole primary key (a hint of a kind-of relation)."""
    key = tuple(c.lower() for c in table.primary_key)
    return bool(key) and key == tuple(c.lower() for c in link.columns) and link.one_to_one


def _cardinality(link: LinkDoc) -> str:
    """Return the comment text describing how many parents each child row has."""
    parent = "zero or one" if link.optional else "exactly one"
    return (f"Each {link.child} has {parent} {link.parent}. Cardinality is inferred from the "
            "schema's nullability and keys.")


def build_ontology(d: Dictionary, *, base_iri: str | None = None, project: str = "") -> str:
    """Return Turtle text for the dictionary (deterministic: tables in dictionary order).

    Args:
        d: The dictionary to describe.
        base_iri: Namespace for the identifiers; an ``example.com`` address from the project
            name when omitted. Must be http(s) and end in ``#`` or ``/``.
        project: The project's name, used in the header and the default namespace.

    Raises:
        OntologyError: If ``base_iri`` is not acceptable.
    """
    base = _check_base(base_iri or default_base_iri(project))
    names = _Local()
    bare = [t.name.rsplit(".", 1)[-1].casefold() for t in d.tables]
    cls: dict[str, str] = {}
    for table in d.tables:
        short = table.name.rsplit(".", 1)[-1]
        unique = bare.count(short.casefold()) == 1
        cls[table.name] = names.take(_camel(short if unique else table.name, "Table"))

    by_child: dict[str, list[LinkDoc]] = {}
    for link in d.links:
        by_child.setdefault(link.child, []).append(link)
    link_columns = {t.name: {c.lower() for k in by_child.get(t.name, []) for c in k.columns}
                    for t in d.tables}
    subclass = {k.child: k for t in d.tables for k in by_child.get(t.name, [])
                if _is_subclass_link(t, k)}

    blocks = []
    header_iri = base.rstrip("#/")
    blocks.append(_block(f"<{header_iri}>", [
        ("a", "owl:Ontology"),
        ("rdfs:label", _lit(f"Draft ontology: {_one_line(project)}" if project
                            else "Draft ontology") + "@en"),
        ("rdfs:comment", _lit("Draft inferred by fixed rules from a database schema. Every class "
                              "and property needs review by a person before it is relied on.")),
    ]))

    for table in d.tables:
        local = cls[table.name]
        label = _one_line(table.label) or _humanize(table.name.rsplit(".", 1)[-1])
        rows = [("a", "owl:Class"), ("rdfs:label", _lit(label) + "@en")]
        if table.description:
            rows.append(("rdfs:comment", _lit(table.description)))
        rows.append(("dcterms:source", _lit(table.name)))
        if table.name in subclass:
            rows.append(("rdfs:subClassOf", f":{cls[subclass[table.name].parent]}"))
        rows.append(("skos:note", _lit(DRAFT)))
        if table.name in subclass:
            rows.append(("skos:note", _lit("draft: subclass hint, its whole primary key is its "
                                           "link to the parent; confirm it is a kind of it")))
        others = [c for c in table.columns if not c.primary_key
                  and c.name.lower() not in link_columns[table.name]]
        links = by_child.get(table.name, [])
        junction = len(links) == 2 and len(others) <= 2 and links[0].parent != links[1].parent
        if junction:
            rows.append(("skos:note", _lit("draft: junction table, it may stand for a relationship "
                                           "between its two parents rather than a concept")))
        blocks.append(_block(f":{local}", rows))

        for col in others:
            prop = names.take(f"{local}_{_camel(col.name, 'Column')}")
            rows = [("a", "owl:DatatypeProperty"),
                    ("rdfs:label", _lit(_one_line(col.label) or _humanize(col.name)) + "@en")]
            if col.description:
                rows.append(("rdfs:comment", _lit(col.description)))
            rows += [("rdfs:domain", f":{local}"), ("rdfs:range", _xsd(col)),
                     ("dcterms:source", _lit(f"{table.name}.{col.name}")),
                     ("skos:note", _lit(DRAFT))]
            blocks.append(_block(f":{prop}", rows))

        pairs = {}
        for link in links:
            pairs[link.parent] = pairs.get(link.parent, 0) + 1
        for link in links:
            if table.name in subclass and link is subclass[table.name]:
                continue
            parent = cls[link.parent]
            stem = f"{local}_has{parent}"
            if pairs[link.parent] > 1:
                stem += "_" + _camel("_".join(link.columns), "Link")
            prop = names.take(stem)
            blocks.append(_block(f":{prop}", [
                ("a", "owl:ObjectProperty, owl:FunctionalProperty"),
                ("rdfs:label", _lit(f"has {_humanize(link.parent.rsplit('.', 1)[-1])}") + "@en"),
                ("rdfs:comment", _lit(_cardinality(link))),
                ("rdfs:domain", f":{local}"), ("rdfs:range", f":{parent}"),
                ("dcterms:source", _lit(f"{table.name}.{', '.join(link.columns)}")),
                ("skos:note", _lit(DRAFT)),
            ]))
        if junction:
            a, b = links[0].parent, links[1].parent
            prop = names.take(f"{cls[a]}_{cls[b]}")
            blocks.append(_block(f":{prop}", [
                ("a", "owl:ObjectProperty"),
                ("rdfs:label", _lit(f"{_humanize(a.rsplit('.', 1)[-1])} to "
                                    f"{_humanize(b.rsplit('.', 1)[-1])}") + "@en"),
                ("rdfs:domain", f":{cls[a]}"), ("rdfs:range", f":{cls[b]}"),
                ("dcterms:source", _lit(table.name)),
                ("skos:note", _lit(f"draft: candidate relationship through the junction table "
                                   f"{table.name}; its name and direction need review")),
            ]))

    head = "\n".join(f"@prefix {p}: <{iri}> ." for p, iri in _PREFIXES)
    head += f"\n@prefix : <{base}> .\n"
    return head + "\n" + "\n".join(blocks)
