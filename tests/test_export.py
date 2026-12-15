"""FR-G1: Turtle/OWL export of ontology and data, with geometry as GeoSPARQL WKT literals."""
from pathlib import Path
from urllib.parse import quote
import juuri as jr
import pytest
import rdflib
from rdflib.namespace import OWL, RDF, RDFS
import jusar as js
from jusar.export import CRS84
FIX = Path(__file__).parent / "fixtures"
GEO = rdflib.Namespace("http://www.opengis.net/ont/geosparql#")
BASE = "https://example.org/sar/"
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.9, -79.6 43.9, -79.6 43.6))"
TWO = {"type": "MultiPolygon", "coordinates": [
    [[[10.0, 50.0], [11.0, 50.0], [11.0, 51.0], [10.0, 50.0]]],
    [[[12.0, 50.0], [13.0, 50.0], [13.0, 51.0], [12.0, 50.0]]]]}
QUERY = """PREFIX geo: <http://www.opengis.net/ont/geosparql#>
SELECT ?feature ?wkt WHERE { ?feature geo:hasGeometry ?g . ?g a geo:Geometry ; geo:asWKT ?wkt }"""
def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    js.add_aoi(kg, "toronto", TORONTO)
    return kg
def graph(text):
    g = rdflib.Graph()
    g.parse(data=text, format="turtle")
    return g
def entity(name):
    return rdflib.URIRef(f"{BASE}entity/{quote(name, safe='')}")
def wkt_of(g):
    return {str(row.feature): row.wkt for row in g.query(QUERY)}
def test_every_geometry_is_a_geosparql_wkt_literal():
    kg = store()
    found = wkt_of(graph(js.to_turtle(kg, base=BASE)))
    holders = {s for s, _, _ in kg.find(predicate="HAS_GEOMETRY")}
    assert set(found) == {str(entity(h)) for h in holders}
    assert len(found) == 3                                       # two footprints and the AOI
    for literal in found.values():
        assert literal.datatype == GEO.wktLiteral
        assert str(literal).startswith(f"<{CRS84}> POLYGON ((")
def test_wkt_reads_back_as_the_stored_polygon():
    kg = store()
    found = wkt_of(graph(js.to_turtle(kg, base=BASE)))
    for holder in {s for s, _, _ in kg.find(predicate="HAS_GEOMETRY")}:
        wkt = str(found[str(entity(holder))]).split("> ", 1)[1]
        assert js.aoi(wkt) == js.geometry_of(kg, holder)
def test_wkt_is_valid_for_shapely():
    shapely_wkt = pytest.importorskip("shapely.wkt")
    kg = store()
    js.add_aoi(kg, "two-sites", TWO)
    for literal in wkt_of(graph(js.to_turtle(kg, base=BASE))).values():
        shape = shapely_wkt.loads(str(literal).split("> ", 1)[1])
        assert shape.is_valid and shape.geom_type in ("Polygon", "MultiPolygon")
def test_multipolygon():
    kg = store()
    js.add_aoi(kg, "two-sites", TWO)
    literal = wkt_of(graph(js.to_turtle(kg, base=BASE)))[str(entity("two-sites"))]
    assert str(literal).startswith(f"<{CRS84}> MULTIPOLYGON (((10.0 50.0, ")
def test_features_and_alignment():
    g = graph(js.to_turtle(store(), base=BASE))
    assert (entity("toronto"), RDF.type, GEO.Feature) in g
    assert (rdflib.URIRef(f"{BASE}class/Geometry"), RDFS.subClassOf, GEO.Geometry) in g
    assert (rdflib.URIRef(f"{BASE}rel/HAS_GEOMETRY"), RDFS.subPropertyOf, GEO.hasGeometry) in g
    assert (GEO.asWKT, RDF.type, OWL.DatatypeProperty) in g
def test_juuri_export_is_kept_whole():
    kg = store()
    plain = kg.to_turtle(None, BASE)
    text = js.to_turtle(kg, base=BASE)
    assert text.startswith(plain)
    g = graph(text)
    assert len(g) > len(graph(plain))
    acq = entity("S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C#acquisition")
    assert (acq, rdflib.URIRef(f"{BASE}rel/IN_BAND"), entity("C-band")) in g
    assert any(True for _ in g.subjects(RDF.type, RDF.Statement))  # provenance, as in Juuri's export
def test_shared_polygon_is_one_geometry():
    kg = store()
    js.add_aoi(kg, "toronto-again", TORONTO)
    g = graph(js.to_turtle(kg, base=BASE))
    shared = js.aoi(TORONTO).text
    assert set(g.subjects(GEO.hasGeometry, entity(shared))) == {entity("toronto"), entity("toronto-again")}
    assert len(list(g.objects(entity(shared), GEO.asWKT))) == 1
def test_geometry_stated_as_wkt():
    kg = store()
    kg.add("harbour", "HAS_GEOMETRY", TORONTO, subject_type="AreaOfInterest", object_type="Geometry", source="notes")
    literal = wkt_of(graph(js.to_turtle(kg, base=BASE)))[str(entity("harbour"))]
    assert js.aoi(str(literal).split("> ", 1)[1]) == js.aoi(TORONTO)
def test_unreadable_geometry_raises():
    kg = store()
    kg.add("bad", "HAS_GEOMETRY", "somewhere near Toronto", subject_type="AreaOfInterest", object_type="Geometry",
           source="llm.txt")
    with pytest.raises(js.GeometryError, match="somewhere near Toronto"):
        js.to_turtle(kg, base=BASE)
def test_options_are_juuris():
    kg = store()
    text = js.to_turtle(kg, base=BASE, include_provenance=False)
    assert not any(True for _ in graph(text).subjects(RDF.type, RDF.Statement))
    with pytest.raises(ValueError, match="base must be"):
        js.to_turtle(kg, base="not an iri")
def test_writes_the_file(tmp_path):
    out = tmp_path / "archive.ttl"
    text = js.to_turtle(store(), str(out), base=BASE)
    assert out.read_text(encoding="utf-8") == text
def test_ontology_only():
    g = graph(js.ontology_to_turtle(base=BASE))
    assert (rdflib.URIRef(f"{BASE}class/Acquisition"), RDF.type, OWL.Class) in g
    assert (rdflib.URIRef(f"{BASE}class/Geometry"), RDFS.subClassOf, GEO.Geometry) in g
    assert (rdflib.URIRef(f"{BASE}class/Flood"), RDF.type, OWL.Class) in g          # v3
    assert not list(g.subjects(RDF.type, OWL.NamedIndividual))
    assert not list(g.subjects(GEO.hasGeometry, None))
def test_ontology_of_an_older_release(tmp_path):
    out = tmp_path / "sar_v1.ttl"
    g = graph(js.ontology_to_turtle(str(out), base=BASE, version="v1"))
    assert out.exists()
    assert (rdflib.URIRef(f"{BASE}class/Flood"), RDF.type, OWL.Class) not in g
    assert (rdflib.URIRef(f"{BASE}rel/HAS_GEOMETRY"), RDFS.subPropertyOf, GEO.hasGeometry) not in g   # v2 added it
