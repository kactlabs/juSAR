import juuri as jr
import pytest

import jusar as js
from jusar.ontology import as_module

PREFIXES = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix eo: <http://example.org/eo/> .
@prefix sar: <http://example.org/jusar/class/> .
@prefix rel: <http://example.org/jusar/rel/> .
"""

EO = PREFIXES + """
eo:FloodMap a owl:Class ; rdfs:subClassOf sar:Product .
eo:Flood a owl:Class .
eo:MAPS a owl:ObjectProperty ; rdfs:domain eo:FloodMap ; rdfs:range eo:Flood .
"""

SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rel: <http://example.org/jusar/rel/> .
@prefix cls: <http://example.org/jusar/class/> .
<http://example.org/shape/1> a sh:NodeShape ; sh:targetClass cls:Acquisition ;
  sh:property [ sh:path rel:HAS_POLARIZATION ; sh:maxCount 2 ] .
"""


def store():
    return jr.TripleStore(schema=jr.Schema([], {}, modules=[jr.CORE, js.SAR]))


def test_load_turtle_layers_on_sar():
    kg = store()
    result = js.load_turtle(kg, "eo", data=EO)
    assert result.skipped == ()
    assert "eo" in kg.schema.modules
    assert kg.schema.is_a("FloodMap", "Product")
    assert kg.schema.is_a("FloodMap", "Entity")
    kg.add("map1", "MAPS", "flood1", subject_type="FloodMap", object_type="Flood")
    kg.add("map1", "DERIVED_FROM", "A1", object_type="Acquisition")


def test_loaded_ontology_unloads():
    kg = store()
    js.load_turtle(kg, "eo", data=EO)
    kg.unload_module("eo")
    assert "FloodMap" not in kg.schema.classes
    assert "Product" in kg.schema.classes


def test_conflicting_parent_is_rejected():
    ttl = PREFIXES + "sar:Product a owl:Class ; rdfs:subClassOf eo:Thing .\neo:Thing a owl:Class .\n"
    with pytest.raises(jr.SchemaError, match="Product"):
        js.load_turtle(store(), "bad", data=ttl)


def test_conflicting_relation_is_rejected():
    ttl = PREFIXES + ("rel:IN_MODE a owl:ObjectProperty ; rdfs:label \"IN_MODE\" ;"
                      " rdfs:domain eo:Scene ; rdfs:range eo:Mode .\n"
                      "eo:Scene a owl:Class .\neo:Mode a owl:Class .\n")
    with pytest.raises(jr.SchemaError, match="IN_MODE"):
        js.load_turtle(store(), "bad", data=ttl)


def test_conflicting_rule_is_rejected():
    imported = jr.Schema(["Acquisition", "Platform"], {"ACQUIRED_BY": ("Acquisition", "Platform")},
                         rules={"ACQUIRED_BY": "transitive"})
    with pytest.raises(jr.SchemaError, match="rule"):
        as_module(imported, "bad", store().schema)


def test_load_shacl_adds_constraint():
    kg = store()
    result = js.load_shacl(kg, data=SHAPES)
    assert result.skipped == ()
    assert "max:2" in kg.schema.constraints["HAS_POLARIZATION"]
    for pol in ("HH", "HV", "VV"):
        kg.add("A1", "HAS_POLARIZATION", pol, subject_type="Acquisition", object_type=pol)
    assert not kg.validate().ok


def test_store_without_schema_is_rejected():
    with pytest.raises(jr.SchemaError):
        js.load_turtle(jr.TripleStore(), "eo", data=EO)
    with pytest.raises(jr.SchemaError):
        js.load_shacl(jr.TripleStore(), data=SHAPES)
