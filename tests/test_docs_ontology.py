"""The draft ontology (OWL in Turtle): rules, draft flags, name safety, and that it parses."""

import pytest
from rdflib import OWL, RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef
from rdflib.namespace import SKOS

from synthgen.docs.dictionary import build_dictionary
from synthgen.docs.ontology import OntologyError, build_ontology, default_base_iri
from synthgen.schema import parse_ddl
from synthgen.schema.declared import apply_declared_fks

DDL = """
CREATE TABLE PB.Company (
    CompanyID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL, Founded DATE NULL,
    Revenue DECIMAL(12,2) NULL, Active BIT NOT NULL, Handle UNIQUEIDENTIFIER NULL);
CREATE TABLE PB.Deal (
    DealID BIGINT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL, Amount MONEY NULL,
    ClosedAt DATETIME2 NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Investor (InvestorID INT NOT NULL PRIMARY KEY, Name NVARCHAR(80) NOT NULL);
CREATE TABLE PB.DealInvestorRelation (
    RelationID INT NOT NULL PRIMARY KEY, DealID BIGINT NOT NULL, InvestorID INT NULL,
    Share FLOAT NULL);
CREATE TABLE PB.CompanyProfile (
    CompanyID INT NOT NULL PRIMARY KEY, Bio NVARCHAR(MAX) NULL,
    CONSTRAINT FK_Profile_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
"""
DECLARED = [
    {"table": "PB.DealInvestorRelation", "columns": ["DealID"],
     "references": {"table": "PB.Deal", "columns": ["DealID"]}},
    {"table": "PB.DealInvestorRelation", "columns": ["InvestorID"],
     "references": {"table": "PB.Investor", "columns": ["InvestorID"]}},
]
DATA = {"tables": {"PB.Company": {
    "label": "Company", "description": "A fictional company.",
    "column_docs": {"Name": {"label": "Trading name", "description": "What it is called."}}}}}
BASE = "https://example.com/ontology/pitch#"
EX = Namespace(BASE)
SDG = Namespace("https://synthdatagen.invalid/vocab#")
DC = Namespace("http://purl.org/dc/terms/")


def T(ident, base=BASE):                                     # a table's class
    return URIRef(f"{base}table:{ident}")


def C(ident, base=BASE):                                     # a column's datatype property
    return URIRef(f"{base}column:{ident}")


def L(ident, base=BASE):                                     # a link's object property
    return URIRef(base + "link:" + ident.replace(">", "%3E"))


def graph_for(ddl=DDL, data=None, declared=DECLARED, **kw):
    schema = parse_ddl(ddl)
    apply_declared_fks(schema, list(declared))
    text = build_ontology(build_dictionary(schema, DATA if data is None else data), **kw)
    g = Graph()
    g.parse(data=text, format="turtle")
    return text, g


def graph(**kw):
    return graph_for(project="Pitch", **kw)[1]


def test_default_base_iri_is_a_reserved_example_namespace():
    assert default_base_iri("Pitch Book!") == "https://example.com/ontology/pitch-book#"
    assert default_base_iri("") == "https://example.com/ontology/project#"
    text, g = graph_for(project="Pitch")
    assert (T("pb.company"), RDF.type, OWL.Class) in g
    assert "@prefix : <https://example.com/ontology/pitch#>" in text


def test_the_default_namespace_comes_from_the_source_id():
    _, g = graph_for(project="Pitch", source_id="deal-flow")
    assert (T("pb.company", "https://example.com/ontology/deal-flow#"), RDF.type, OWL.Class) in g


def test_tables_become_classes_with_source_label_and_comment():
    g = graph()
    for ident in ("pb.company", "pb.deal", "pb.investor", "pb.dealinvestorrelation",
                  "pb.companyprofile"):
        assert (T(ident), RDF.type, OWL.Class) in g
    assert (T("pb.company"), RDFS.label, Literal("Company", lang="en")) in g
    assert (T("pb.company"), RDFS.comment, Literal("A fictional company.")) in g
    assert (T("pb.deal"), RDFS.label, Literal("Deal", lang="en")) in g       # made from the name
    assert (T("pb.dealinvestorrelation"), RDFS.label,
            Literal("Deal Investor Relation", lang="en")) in g


def test_columns_become_datatype_properties_with_xsd_ranges():
    g = graph()
    expect = {"pb.company.name": XSD.string, "pb.company.founded": XSD.date,
              "pb.company.revenue": XSD.decimal, "pb.company.active": XSD.boolean,
              "pb.company.handle": XSD.string, "pb.deal.amount": XSD.decimal,
              "pb.deal.closedat": XSD.dateTime, "pb.dealinvestorrelation.share": XSD.double,
              "pb.companyprofile.bio": XSD.string}
    for ident, rng in expect.items():
        assert (C(ident), RDF.type, OWL.DatatypeProperty) in g, ident
        assert (C(ident), RDFS.range, rng) in g, ident
    assert (C("pb.company.name"), RDFS.domain, T("pb.company")) in g
    assert (C("pb.company.name"), RDFS.label, Literal("Trading name", lang="en")) in g
    assert (C("pb.company.name"), RDFS.comment, Literal("What it is called.")) in g
    assert (C("pb.company.companyid"), RDF.type, OWL.DatatypeProperty) not in g   # key columns
    assert (C("pb.deal.companyid"), RDF.type, OWL.DatatypeProperty) not in g      # link columns


def test_links_become_functional_object_properties_with_cardinality():
    g = graph()
    prop = L("pb.deal>pb.company:companyid")
    assert (prop, RDF.type, OWL.ObjectProperty) in g
    assert (prop, RDF.type, OWL.FunctionalProperty) in g
    assert (prop, RDFS.domain, T("pb.deal")) in g and (prop, RDFS.range, T("pb.company")) in g
    assert "exactly one" in str(g.value(prop, RDFS.comment))
    optional = L("pb.dealinvestorrelation>pb.investor:investorid")
    assert "zero or one" in str(g.value(optional, RDFS.comment))


def test_junction_table_is_flagged_as_a_candidate_relationship():
    g = graph()
    junction = T("pb.dealinvestorrelation")
    assert any("junction" in str(o).lower() for o in g.objects(junction, SKOS.note))
    candidate = URIRef(BASE + "relationship:pb.dealinvestorrelation")
    assert (candidate, RDF.type, OWL.ObjectProperty) in g
    assert (candidate, RDFS.domain, T("pb.deal")) in g
    assert (candidate, RDFS.range, T("pb.investor")) in g
    assert any("candidate" in str(o).lower() for o in g.objects(candidate, SKOS.note))
    assert not any("junction" in str(o).lower() for o in g.objects(T("pb.deal"), SKOS.note))


def test_subclass_hint_only_when_the_whole_key_is_the_link():
    g = graph()
    assert (T("pb.companyprofile"), RDFS.subClassOf, T("pb.company")) in g
    assert (T("pb.deal"), RDFS.subClassOf, T("pb.company")) not in g
    assert (L("pb.companyprofile>pb.company:companyid"), RDF.type, OWL.ObjectProperty) not in g
    assert any("subclass" in str(o).lower()
               for o in g.objects(T("pb.companyprofile"), SKOS.note))


def test_every_inferred_item_is_flagged_as_draft():
    g = graph()
    items = [s for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty)
             for s in g.subjects(RDF.type, kind)]
    assert len(items) > 15
    for item in items:
        assert any(str(o).lower().startswith("draft") for o in g.objects(item, SKOS.note)), item
        assert (item, SDG.status, Literal("draft")) in g, item
    ontology = next(g.subjects(RDF.type, OWL.Ontology))
    assert "draft" in str(g.value(ontology, RDFS.comment)).lower()


def test_source_names_and_ids_are_kept_for_traceability():
    g = graph()
    assert (T("pb.company"), DC.source, Literal("PB.Company")) in g
    assert (C("pb.company.name"), DC.source, Literal("PB.Company.Name")) in g
    assert (T("pb.company"), DC.identifier, Literal("pb.company")) in g
    assert (C("pb.company.name"), DC.identifier, Literal("pb.company.name")) in g


def test_hostile_names_and_text_give_valid_turtle():
    ddl = ('CREATE TABLE [VC Name] (ID INT NOT NULL PRIMARY KEY, [Contact(s) Email Address] '
           'NVARCHAR(50) NULL, [Quote"Col] INT NULL, [Ünï] INT NULL);'
           'CREATE TABLE [a b] (ID INT NOT NULL PRIMARY KEY, [VC Name ID] INT NULL);'
           'CREATE TABLE [a_b] (ID INT NOT NULL PRIMARY KEY);')
    data = {"tables": {"VC Name": {
        "description": 'He said "hi"\\ <http://x> .\n@prefix x: <y> .\t\x01 end',
        "label": 'L"abel\n'}}}
    text, g = graph_for(ddl, data, declared=[], project='x"> a owl:Class ; #')
    assert "\n@prefix x:" not in text
    classes = list(g.subjects(RDF.type, OWL.Class))
    assert len(classes) == 3 and len({str(c) for c in classes}) == 3   # a b / a_b never collide
    assert all(str(c).startswith("https://example.com/ontology/") for c in classes)
    desc = [str(o) for o in g.objects(None, RDFS.comment) if "He said" in str(o)][0]
    assert "@prefix x: <y> ." in desc and "\x01" in desc          # kept as text, not syntax


def test_base_iri_override_and_validation():
    text, g = graph_for(base_iri="https://example.org/onto/")
    assert (T("pb.company", "https://example.org/onto/"), RDF.type, OWL.Class) in g
    for bad in ("ftp://x/#", "https://x/ y#", "https://x/<>#", "not a url", "https://x/path"):
        with pytest.raises(OntologyError):
            graph_for(base_iri=bad)


def test_output_is_deterministic():
    assert graph_for(project="p")[0] == graph_for(project="p")[0]


# --- schema-context-accuracy: IDs, reviewed marks, origins, allowed values ----------------------


def test_a_pinned_id_keeps_the_iri_across_a_rename():
    renamed = DDL.replace("PB.Company (", "PB.Firm (").replace("PB.Company (CompanyID)",
                                                                 "PB.Firm (CompanyID)")
    data = {"tables": {"PB.Firm": {"id": "pb.company"}}}
    _, g = graph_for(renamed, data, project="Pitch")
    assert (T("pb.company"), RDF.type, OWL.Class) in g
    assert (T("pb.company"), DC.source, Literal("PB.Firm")) in g


def test_a_reviewed_table_is_stated_as_reviewed_and_the_rest_stay_draft():
    data = {"tables": {"PB.Company": {**DATA["tables"]["PB.Company"], "reviewed": True}}}
    _, g = graph_for(data=data, project="Pitch")
    for item in (T("pb.company"), C("pb.company.name")):
        assert (item, SDG.status, Literal("reviewed")) in g
        assert not list(g.objects(item, SKOS.note))
    assert (T("pb.deal"), SDG.status, Literal("draft")) in g
    assert (L("pb.deal>pb.company:companyid"), SDG.status, Literal("draft")) in g


def test_labels_and_definitions_say_who_wrote_them():
    g = graph()
    assert (T("pb.company"), SDG.labelOrigin, Literal("person")) in g
    assert (T("pb.company"), SDG.definitionOrigin, Literal("person")) in g
    assert (T("pb.deal"), SDG.labelOrigin, Literal("inferred")) in g
    assert (T("pb.deal"), SDG.definitionOrigin, None) not in g
    for term in ("status", "labelOrigin", "definitionOrigin", "allowedValues"):
        assert (SDG[term], RDF.type, OWL.AnnotationProperty) in g


CHECKED = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY,
    Stage VARCHAR(20) NOT NULL CHECK (Stage IN ('seed', 'growth stage')),
    Tier INT NULL CHECK (Tier IN (1, 2)));
"""


def test_check_values_become_an_enumeration_and_a_concept_scheme():
    text, g = graph_for(CHECKED, {}, declared=[], project="Pitch")
    prop = C("pb.company.stage")
    rng = g.value(prop, RDFS.range)
    assert (rng, RDF.type, RDFS.Datatype) in g
    members = list(g.items(g.value(rng, OWL.oneOf)))
    assert members == [Literal("seed", datatype=XSD.string),
                       Literal("growth stage", datatype=XSD.string)]
    scheme = g.value(prop, SDG.allowedValues)
    assert (scheme, RDF.type, SKOS.ConceptScheme) in g
    labels = {str(g.value(c, SKOS.prefLabel)) for c in g.subjects(SKOS.inScheme, scheme)}
    assert labels == {"seed", "growth stage"}
    tier = list(g.items(g.value(g.value(C("pb.company.tier"), RDFS.range), OWL.oneOf)))
    assert tier == [Literal("1", datatype=XSD.int), Literal("2", datatype=XSD.int)]


def test_every_concept_in_the_pack_is_in_the_turtle():
    import json

    from synthgen.docs.llm_context import to_llm_json

    schema = parse_ddl(DDL)
    apply_declared_fks(schema, list(DECLARED))
    d = build_dictionary(schema, DATA)
    g = Graph().parse(data=build_ontology(d, project="Pitch"), format="turtle")
    subjects = {str(s) for s in g.subjects()}
    pack = json.loads(to_llm_json(d, project="Pitch"))
    concepts = [t["concept"] for t in pack["tables"]] + [
        c["concept"] for t in pack["tables"] for c in t["columns"] if c["concept"]]
    assert len(concepts) >= 18
    assert set(concepts) <= subjects
    deal = next(t for t in pack["tables"] if t["name"] == "PB.Deal")
    link_col = next(c for c in deal["columns"] if c["name"] == "CompanyID")
    assert link_col["concept"] == str(L("pb.deal>pb.company:companyid"))
    key_col = next(c for c in deal["columns"] if c["name"] == "DealID")
    assert key_col["concept"] == ""
