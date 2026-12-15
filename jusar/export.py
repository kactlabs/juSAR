"""Turtle/OWL export with GeoSPARQL geometry (FR-G1).

    js.to_turtle(kg, "archive.ttl", base="https://example.org/sar/")
    js.ontology_to_turtle("sar.ttl")

to_turtle() is Juuri's kg.to_turtle(), which exports the ontology as OWL 2 and
the facts and their provenance, plus a GeoSPARQL layer. juSAR stores a polygon
as a Geometry entity named by its GeoJSON text, which Juuri exports as an
opaque IRI. The layer makes it readable by GeoSPARQL tools:

    <class/Geometry>  rdfs:subClassOf     geo:Geometry .
    <rel/HAS_GEOMETRY> rdfs:subPropertyOf geo:hasGeometry .
    <entity/footprint> a geo:Feature ; geo:hasGeometry <entity/{...GeoJSON...}> .
    <entity/{...GeoJSON...}> a geo:Geometry ;
        geo:asWKT "<http://www.opengis.net/def/crs/OGC/1.3/CRS84> POLYGON ((...))"^^geo:wktLiteral .

The geo: facts are written out, not left to RDFS reasoning, so GeoSPARQL stores
(GraphDB, Jena, Stardog) index the geometry as loaded. Coordinates are WGS84
longitude, latitude, which is CRS84 order. A geometry that cannot be read
raises GeometryError; nothing is left out.

Juuri's own import_turtle() cannot read this output back: it names classes by
local name, so geo:Geometry clashes with juSAR's Geometry. Use kg.save() and
TripleStore.load() to move a store between juSAR sessions, and kg.to_turtle()
for Turtle that Juuri imports again.
"""

from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

import juuri as jr
from juuri import TripleStore
from juuri.temporal import DateLike

from .geo import Area, GeometryError
from .ontology.releases import VERSION, sar_schema

GEO = "http://www.opengis.net/ont/geosparql#"
CRS84 = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
DEFAULT_BASE = "http://example.org/juuri/"          # Juuri's default, so both exports name things alike


def _string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def wkt_literal(area: Area) -> str:
    """A GeoSPARQL WKT literal with the CRS84 IRI, in Turtle."""
    return f"{_string(f'<{CRS84}> {area.to_wkt()}')}^^geo:wktLiteral"


def _read(text: str) -> Area:
    """A stored geometry entity's polygon. Its name is GeoJSON or WKT text, never a file path."""
    return Area.from_geojson(text) if text.lstrip().startswith("{") else Area.from_wkt(text)


def _geosparql(kg: TripleStore, base: str, as_of: DateLike, include_undated: bool, inferred: bool,
               data: bool) -> str:
    def iri(kind: str, name: str) -> str:
        return f"<{base}{kind}/{quote(name, safe='')}>"

    blocks: List[str] = [
        f"@prefix geo: <{GEO}> .",
        "geo:Feature a owl:Class .\ngeo:Geometry a owl:Class .\ngeo:hasGeometry a owl:ObjectProperty .\n"
        "geo:asWKT a owl:DatatypeProperty .",
    ]
    schema = kg.schema
    if schema is not None and "Geometry" in schema.classes:
        blocks.append(f"{iri('class', 'Geometry')} rdfs:subClassOf geo:Geometry .")
    if schema is not None and "HAS_GEOMETRY" in schema.relations:
        blocks.append(f"{iri('rel', 'HAS_GEOMETRY')} rdfs:subPropertyOf geo:hasGeometry .")
    if data:
        facts = sorted(kg.find(predicate="HAS_GEOMETRY", as_of=as_of, include_undated=include_undated,
                               inferred=inferred))
        for holder in sorted({s for s, _, _ in facts}):
            geometries = ", ".join(iri("entity", g) for s, _, g in facts if s == holder)
            blocks.append(f"{iri('entity', holder)} a geo:Feature ;\n    geo:hasGeometry {geometries} .")
        for text in sorted({g for _, _, g in facts}):
            try:
                area = _read(text)
            except GeometryError as exc:
                raise GeometryError(f"cannot export geometry {text[:80]!r}: {exc}") from exc
            blocks.append(f"{iri('entity', text)} a geo:Geometry ;\n    geo:asWKT {wkt_literal(area)} .")
    return "# GeoSPARQL (juSAR)\n" + "\n\n".join(blocks) + "\n"


def to_turtle(kg: TripleStore, path: Optional[str] = None, base: str = DEFAULT_BASE, include_provenance: bool = True,
              as_of: DateLike = None, include_undated: bool = True, include_inferred: bool = False) -> str:
    """The store as Turtle/OWL with GeoSPARQL geometry. Arguments are those of Juuri's kg.to_turtle().

    path: also write the text there (UTF-8). Returns the text.
    """
    text = kg.to_turtle(None, base, include_provenance, as_of, include_undated, include_inferred)
    text += "\n" + _geosparql(kg, base, as_of, include_undated, include_inferred, data=True)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text


def ontology_to_turtle(path: Optional[str] = None, base: str = DEFAULT_BASE, version: str = VERSION) -> str:
    """The SAR ontology of release `version` (default: the current one) as OWL/Turtle with its GeoSPARQL
    alignment, and no data. path: also write the text there. Returns the text."""
    kg = jr.TripleStore(schema=sar_schema(version=version))
    text = kg.to_turtle(None, base, include_provenance=False)
    text += "\n" + _geosparql(kg, base, None, True, False, data=False)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text


__all__ = ["CRS84", "GEO", "ontology_to_turtle", "to_turtle", "wkt_literal"]
