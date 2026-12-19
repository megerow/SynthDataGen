"""A draft ontology (OWL in Turtle) inferred from a data dictionary by fixed rules.

A schema cannot say what the real-world concepts are, so this is a starting point for a person to
review, not a finished model. Every inferred item carries ``sdg:status "draft"`` and
``skos:note "draft: ..."``; a table a person marked reviewed (in adopted settings) gets
``sdg:status "reviewed"`` for its class and properties instead. Rules:

* table -> ``owl:Class``; non-key, non-link column -> ``owl:DatatypeProperty`` (range from the
  SQL type, or the values its DDL CHECK allows as an ``owl:oneOf`` datatype, which also become a
  ``skos:ConceptScheme``)
* link -> functional ``owl:ObjectProperty`` from the child class to the parent class
* a table with exactly two links and at most two other columns -> flagged as a *junction*, and a
  candidate relationship between the two parents is added
* a table whose whole primary key is its link -> ``rdfs:subClassOf`` the parent (a hint)

Every IRI is made from a stable ID (``synthgen.docs.ids``) with a kind in front
(``table:``, ``column:``, ``link:``, ``relationship:``, ``values:``, ``value:``), so an ID pinned
across a rename keeps its IRI, and a table and a column can never share one. Each item also
states its ID (``dcterms:identifier``) and its physical name (``dcterms:source``). Labels and
definitions say who wrote them (``sdg:labelOrigin``, ``sdg:definitionOrigin``). Text goes into
escaped literals; IRIs are percent-encoded; the base IRI is checked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from synthgen.docs.dictionary import ColumnDoc, Dictionary, LinkDoc, TableDoc
from synthgen.docs.ids import words

DRAFT = "draft: inferred from the schema, needs review"
VOCAB = "https://synthdatagen.invalid/vocab#"
_BASE_OK = re.compile(r"^https?://[^\s<>\"{}|\\^`]+[#/]$")
_SQL_BASE = re.compile(r"^[A-Za-z0-9_ ]+")
_IRI_SAFE = "._~:-,=/"           # kept as is in the ID part of an IRI; the rest is percent-encoded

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
    ("sdg", VOCAB),
)
# The small vocabulary every file declares (described in docs/export-contract.md).
_VOCAB_TERMS = (
    ("status", '"reviewed" when a person marked the table reviewed and an owner adopted that; '
               'otherwise "draft".'),
    ("labelOrigin", '"person" when a person wrote the label, "inferred" when it was made from '
                    "the name."),
    ("definitionOrigin", '"person" when a person wrote the definition (rdfs:comment).'),
    ("allowedValues", "The concept scheme of the values a column's DDL CHECK constraint allows."),
)


class OntologyError(ValueError):
    """An option that cannot be used (shown to the person as is)."""


def default_base_iri(project: str) -> str:
    """A namespace under example.com (reserved for documentation), from a source ID or a project
    name."""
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


def _xsd(col: ColumnDoc) -> str:
    """Return the ``xsd:`` datatype for a column's SQL type (string when unknown)."""
    match = _SQL_BASE.match(col.data_type.upper())
    base = match.group(0).strip() if match else ""
    return "xsd:" + _XSD.get(base, "string")


def _typed(value, col: ColumnDoc) -> str:
    """A CHECK value as a Turtle literal of the column's datatype."""
    return f"{_lit(str(value))}^^{_xsd(col)}"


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


# --- structure and concept IRIs ------------------------------------------------------------------


@dataclass
class _Shape:
    """What the rules make of a dictionary: which columns are properties, which links are kinds."""
    by_child: dict[str, list[LinkDoc]]
    properties: dict[str, list[ColumnDoc]]       # table -> its non-key, non-link columns
    subclass: dict[str, LinkDoc]                 # child table -> its kind-of link
    junction: dict[str, tuple[str, str]]         # junction table -> its two parents


def _shape(d: Dictionary) -> _Shape:
    """Apply the rules once, for both the Turtle and the concept IRIs."""
    by_child: dict[str, list[LinkDoc]] = {}
    for link in d.links:
        by_child.setdefault(link.child, []).append(link)
    properties, subclass, junction = {}, {}, {}
    for t in d.tables:
        links = by_child.get(t.name, [])
        link_columns = {c.lower() for k in links for c in k.columns}
        properties[t.name] = [c for c in t.columns if not c.primary_key
                              and c.name.lower() not in link_columns]
        for k in links:
            if _is_subclass_link(t, k):
                subclass[t.name] = k
        if len(links) == 2 and len(properties[t.name]) <= 2 \
                and links[0].parent != links[1].parent:
            junction[t.name] = (links[0].parent, links[1].parent)
    return _Shape(by_child, properties, subclass, junction)


def _iri(base: str, kind: str, ident: str) -> str:
    """The full IRI of one concept: the base, its kind, then its ID, percent-encoded."""
    return f"{base}{kind}:{quote(ident, safe=_IRI_SAFE)}"


def concept_ids(d: Dictionary, base_iri: str) -> dict[str, dict]:
    """The IRI of every table and column concept, as the Turtle names them.

    Returns ``{"tables": {table: iri}, "columns": {(table, column): iri}}``. A column that is a
    datatype property names its property; a link column names its link's object property; a
    key column, or the link of a kind-of (subclass) table, names nothing (``""``)."""
    base = _check_base(base_iri)
    shape = _shape(d)
    tables = {t.name: _iri(base, "table", t.id) for t in d.tables}
    columns: dict[tuple[str, str], str] = {}
    for t in d.tables:
        props = {c.name for c in shape.properties[t.name]}
        for c in t.columns:
            columns[(t.name, c.name)] = _iri(base, "column", c.id) if c.name in props else ""
        for k in shape.by_child.get(t.name, []):
            if shape.subclass.get(t.name) is k:
                continue
            for name in k.columns:
                if not columns.get((t.name, name)):
                    columns[(t.name, name)] = _iri(base, "link", k.id)
    return {"tables": tables, "columns": columns}


# --- Turtle ----------------------------------------------------------------------------------


def _status_rows(reviewed: bool, notes: list[str] = ()) -> list[tuple[str, str]]:
    """The status of an item, and its draft notes when it is not reviewed."""
    if reviewed:
        return [("sdg:status", _lit("reviewed"))]
    return [("sdg:status", _lit("draft")), ("skos:note", _lit(DRAFT)),
            *(("skos:note", _lit(n)) for n in notes)]


def _label_rows(label: str, name: str, description: str) -> list[tuple[str, str]]:
    """The label, the definition when there is one, and who wrote each."""
    rows = [("rdfs:label", _lit(_one_line(label) or words(name)) + "@en"),
            ("sdg:labelOrigin", _lit("person" if label else "inferred"))]
    if description:
        rows += [("rdfs:comment", _lit(description)), ("sdg:definitionOrigin", _lit("person"))]
    return rows


def _values_blocks(base: str, table: TableDoc, col: ColumnDoc) -> list[str]:
    """The concept scheme for a column's allowed values, and one concept per value."""
    scheme = f"<{_iri(base, 'values', col.id)}>"
    rows = [("a", "skos:ConceptScheme"),
            ("rdfs:label", _lit(f"Allowed values of {table.name}.{col.name}") + "@en"),
            ("dcterms:identifier", _lit(col.id)),
            ("dcterms:source", _lit(f"{table.name}.{col.name}"))]
    if col.values_truncated:
        rows.append(("skos:note", _lit("more values are allowed in the DDL than are listed")))
    rows += _status_rows(table.reviewed, ["draft: taken from the column's CHECK constraint"])
    out = [_block(scheme, rows)]
    for value in col.allowed_values:
        concept = f"<{_iri(base, 'value', f'{col.id}=' + str(value))}>"
        out.append(_block(concept, [
            ("a", "skos:Concept"), ("skos:inScheme", scheme),
            ("skos:prefLabel", _lit(str(value))), ("skos:notation", _typed(value, col))]))
    return out


def build_ontology(d: Dictionary, *, base_iri: str | None = None, project: str = "",
                   source_id: str = "") -> str:
    """Return Turtle text for the dictionary (deterministic: tables in dictionary order).

    Args:
        d: The dictionary to describe.
        base_iri: Namespace for the identifiers; an ``example.com`` address from the source ID
            (or the project name) when omitted. Must be http(s) and end in ``#`` or ``/``.
        project: The project's name, used in the header.
        source_id: The project's source ID, used for the default namespace.

    Raises:
        OntologyError: If ``base_iri`` is not acceptable.
    """
    base = _check_base(base_iri or default_base_iri(source_id or project))
    shape = _shape(d)
    concepts = concept_ids(d, base)
    cls = {name: f"<{iri}>" for name, iri in concepts["tables"].items()}

    blocks = []
    header_iri = base.rstrip("#/")
    blocks.append(_block(f"<{header_iri}>", [
        ("a", "owl:Ontology"),
        ("rdfs:label", _lit(f"Draft ontology: {_one_line(project)}" if project
                            else "Draft ontology") + "@en"),
        ("rdfs:comment", _lit("Inferred by fixed rules from a database schema. Items with "
                              'sdg:status "draft" need review by a person before they are relied '
                              'on; "reviewed" items were checked by a person in SynthDataGen.')),
    ]))
    for term, comment in _VOCAB_TERMS:
        blocks.append(_block(f"sdg:{term}", [("a", "owl:AnnotationProperty"),
                                             ("rdfs:comment", _lit(comment))]))

    for table in d.tables:
        me = cls[table.name]
        rows = [("a", "owl:Class"),
                *_label_rows(table.label, table.name.rsplit(".", 1)[-1], table.description),
                ("dcterms:identifier", _lit(table.id)), ("dcterms:source", _lit(table.name))]
        notes = []
        if table.name in shape.subclass:
            rows.append(("rdfs:subClassOf", cls[shape.subclass[table.name].parent]))
            notes.append("draft: subclass hint, its whole primary key is its link to the "
                         "parent; confirm it is a kind of it")
        if table.name in shape.junction:
            notes.append("draft: junction table, it may stand for a relationship between its "
                         "two parents rather than a concept")
        rows += _status_rows(table.reviewed, notes)
        blocks.append(_block(me, rows))

        for col in shape.properties[table.name]:
            prop = f"<{concepts['columns'][(table.name, col.name)]}>"
            rows = [("a", "owl:DatatypeProperty"),
                    *_label_rows(col.label, col.name, col.description),
                    ("rdfs:domain", me)]
            if col.allowed_values:
                one_of = " ".join(_typed(v, col) for v in col.allowed_values)
                rows += [("rdfs:range", f"[ a rdfs:Datatype ; owl:oneOf ( {one_of} ) ]"),
                         ("sdg:allowedValues", f"<{_iri(base, 'values', col.id)}>")]
            else:
                rows.append(("rdfs:range", _xsd(col)))
            rows += [("dcterms:identifier", _lit(col.id)),
                     ("dcterms:source", _lit(f"{table.name}.{col.name}")),
                     *_status_rows(table.reviewed)]
            blocks.append(_block(prop, rows))
            if col.allowed_values:
                blocks += _values_blocks(base, table, col)

        for link in shape.by_child.get(table.name, []):
            if shape.subclass.get(table.name) is link:
                continue
            blocks.append(_block(f"<{_iri(base, 'link', link.id)}>", [
                ("a", "owl:ObjectProperty, owl:FunctionalProperty"),
                ("rdfs:label", _lit(f"has {words(link.parent.rsplit('.', 1)[-1])}") + "@en"),
                ("sdg:labelOrigin", _lit("inferred")),
                ("rdfs:comment", _lit(_cardinality(link))),
                ("rdfs:domain", me), ("rdfs:range", cls[link.parent]),
                ("dcterms:identifier", _lit(link.id)),
                ("dcterms:source", _lit(f"{table.name}.{', '.join(link.columns)}")),
                *_status_rows(table.reviewed),
            ]))
        if table.name in shape.junction:
            a, b = shape.junction[table.name]
            blocks.append(_block(f"<{_iri(base, 'relationship', table.id)}>", [
                ("a", "owl:ObjectProperty"),
                ("rdfs:label", _lit(f"{words(a.rsplit('.', 1)[-1])} to "
                                    f"{words(b.rsplit('.', 1)[-1])}") + "@en"),
                ("sdg:labelOrigin", _lit("inferred")),
                ("rdfs:domain", cls[a]), ("rdfs:range", cls[b]),
                ("dcterms:identifier", _lit(table.id)), ("dcterms:source", _lit(table.name)),
                *_status_rows(table.reviewed, [
                    f"draft: candidate relationship through the junction table {table.name}; "
                    "its name and direction need review"]),
            ]))

    head = "\n".join(f"@prefix {p}: <{iri}> ." for p, iri in _PREFIXES)
    head += f"\n@prefix : <{base}> .\n"
    return head + "\n" + "\n".join(blocks)
