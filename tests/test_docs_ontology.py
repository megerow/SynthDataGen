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
EX = Namespace("https://example.com/ontology/pitch#")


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
    assert (EX.Company, RDF.type, OWL.Class) in g
    assert "@prefix : <https://example.com/ontology/pitch#>" in text


def test_tables_become_classes_with_source_label_and_comment():
    g = graph()
    for name in ("Company", "Deal", "Investor", "DealInvestorRelation", "CompanyProfile"):
        assert (EX[name], RDF.type, OWL.Class) in g
    assert (EX.Company, RDFS.label, Literal("Company", lang="en")) in g
    assert (EX.Company, RDFS.comment, Literal("A fictional company.")) in g
    assert (EX.Deal, RDFS.label, Literal("Deal", lang="en")) in g            # made from the name
    assert (EX.DealInvestorRelation, RDFS.label, Literal("Deal Investor Relation", lang="en")) in g


def test_columns_become_datatype_properties_with_xsd_ranges():
    g = graph()
    expect = {"Company_Name": XSD.string, "Company_Founded": XSD.date,
              "Company_Revenue": XSD.decimal, "Company_Active": XSD.boolean,
              "Company_Handle": XSD.string, "Deal_Amount": XSD.decimal,
              "Deal_ClosedAt": XSD.dateTime, "DealInvestorRelation_Share": XSD.double,
              "CompanyProfile_Bio": XSD.string}
    for local, rng in expect.items():
        assert (EX[local], RDF.type, OWL.DatatypeProperty) in g, local
        assert (EX[local], RDFS.range, rng) in g, local
    assert (EX.Company_Name, RDFS.domain, EX.Company) in g
    assert (EX.Company_Name, RDFS.label, Literal("Trading name", lang="en")) in g
    assert (EX.Company_Name, RDFS.comment, Literal("What it is called.")) in g
    assert (EX.Company_CompanyID, RDF.type, OWL.DatatypeProperty) not in g   # key columns
    assert (EX.Deal_CompanyID, RDF.type, OWL.DatatypeProperty) not in g      # link columns


def test_links_become_functional_object_properties_with_cardinality():
    g = graph()
    prop = EX.Deal_hasCompany
    assert (prop, RDF.type, OWL.ObjectProperty) in g
    assert (prop, RDF.type, OWL.FunctionalProperty) in g
    assert (prop, RDFS.domain, EX.Deal) in g and (prop, RDFS.range, EX.Company) in g
    assert "exactly one" in str(g.value(prop, RDFS.comment))
    optional = EX.DealInvestorRelation_hasInvestor
    assert "zero or one" in str(g.value(optional, RDFS.comment))


def test_junction_table_is_flagged_as_a_candidate_relationship():
    g = graph()
    junction = EX.DealInvestorRelation
    assert any("junction" in str(o).lower() for o in g.objects(junction, SKOS.note))
    candidate = EX.Deal_Investor
    assert (candidate, RDF.type, OWL.ObjectProperty) in g
    assert (candidate, RDFS.domain, EX.Deal) in g and (candidate, RDFS.range, EX.Investor) in g
    assert "candidate" in str(g.value(candidate, SKOS.note)).lower()
    assert not any("junction" in str(o).lower() for o in g.objects(EX.Deal, SKOS.note))


def test_subclass_hint_only_when_the_whole_key_is_the_link():
    g = graph()
    assert (EX.CompanyProfile, RDFS.subClassOf, EX.Company) in g
    assert (EX.Deal, RDFS.subClassOf, EX.Company) not in g
    assert (EX.CompanyProfile_hasCompany, RDF.type, OWL.ObjectProperty) not in g
    assert any("subclass" in str(o).lower() for o in g.objects(EX.CompanyProfile, SKOS.note))


def test_every_inferred_item_is_flagged_as_draft():
    g = graph()
    items = [s for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty)
             for s in g.subjects(RDF.type, kind)]
    assert len(items) > 15
    for item in items:
        assert any(str(o).lower().startswith("draft") for o in g.objects(item, SKOS.note)), item
    ontology = next(g.subjects(RDF.type, OWL.Ontology))
    assert "draft" in str(g.value(ontology, RDFS.comment)).lower()


def test_source_names_are_kept_for_traceability():
    g = graph()
    dc = Namespace("http://purl.org/dc/terms/")
    assert (EX.Company, dc.source, Literal("PB.Company")) in g
    assert (EX.Company_Name, dc.source, Literal("PB.Company.Name")) in g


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
    assert (URIRef("https://example.org/onto/Company"), RDF.type, OWL.Class) in g
    for bad in ("ftp://x/#", "https://x/ y#", "https://x/<>#", "not a url", "https://x/path"):
        with pytest.raises(OntologyError):
            graph_for(base_iri=bad)


def test_output_is_deterministic():
    assert graph_for(project="p")[0] == graph_for(project="p")[0]
