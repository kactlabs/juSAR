"""FR-C1: footprints and AOIs stored as WGS84 polygons, from GeoJSON or WKT."""

import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.geo import Area, GeometryError

FIX = Path(__file__).parent / "fixtures"
STAC = FIX / "stac"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"

TORONTO = {"type": "Polygon", "coordinates": [[[-79.6, 43.6], [-79.2, 43.6], [-79.2, 43.85], [-79.6, 43.85],
                                                [-79.6, 43.6]]]}
TORONTO_WKT = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
SQUARE = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]


def store():
    return jr.TripleStore(schema=js.sar_schema())


def test_geojson_and_wkt_give_the_same_polygon():
    a, b = js.aoi(TORONTO), js.aoi(TORONTO_WKT)
    assert a == b and a.text == b.text
    assert js.aoi(a.to_wkt()) == a and js.aoi(a.to_geojson()) == a
    assert js.aoi("SRID=4326;" + TORONTO_WKT) == a
    assert js.aoi(json.dumps(TORONTO)) == a                                         # GeoJSON text


def test_integer_and_decimal_coordinates_give_the_same_text():
    ints = {"type": "Polygon", "coordinates": [SQUARE]}
    floats = {"type": "Polygon", "coordinates": [[[float(x), float(y)] for x, y in SQUARE]]}
    assert js.aoi(ints).text == js.aoi(floats).text == js.aoi("POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))").text


def test_multipolygon_holes_features_and_heights():
    hole = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.2]]
    with_hole = js.aoi({"type": "Polygon", "coordinates": [SQUARE, hole]})
    assert len(with_hole.polygons[0]) == 2
    multi = js.aoi("MULTIPOLYGON (((0 0, 1 0, 1 1, 0 0)), ((5 5, 6 5, 6 6, 5 5)))")
    assert multi.kind == "MultiPolygon" and len(multi.polygons) == 2
    assert js.aoi(multi.to_geojson()) == multi
    one_part = js.aoi({"type": "MultiPolygon", "coordinates": [[SQUARE]]})
    assert one_part.kind == "MultiPolygon"                                         # the declared type is kept
    feature = {"type": "Feature", "properties": {"name": "x"}, "geometry": TORONTO}
    assert js.aoi(feature) == js.aoi(TORONTO)
    collection = {"type": "FeatureCollection", "features": [feature, {"type": "Feature", "properties": {},
                                                                         "geometry": {"type": "Polygon", "coordinates": [SQUARE]}}]}
    assert js.aoi(collection).kind == "MultiPolygon" and len(js.aoi(collection).polygons) == 2
    z = js.aoi({"type": "Polygon", "coordinates": [[[x, y, 100.0] for x, y in SQUARE]]})
    assert z == js.aoi({"type": "Polygon", "coordinates": [SQUARE]})               # heights are dropped


def test_files(tmp_path):
    (tmp_path / "toronto.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": TORONTO}]}))
    (tmp_path / "toronto.wkt").write_text(TORONTO_WKT + "\n")
    assert js.aoi(tmp_path / "toronto.geojson") == js.aoi(str(tmp_path / "toronto.wkt")) == js.aoi(TORONTO)
    with pytest.raises(GeometryError, match="cannot read"):
        js.aoi(tmp_path / "missing.geojson")


def test_bbox():
    assert js.aoi(TORONTO).bbox == (-79.6, 43.6, -79.2, 43.85)


@pytest.mark.parametrize("value,match", [
    ({"type": "Point", "coordinates": [0, 0]}, "Point"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]}, "at least 4"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}, "first position"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [2, 2], [0, 0]]]}, "area"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [0, 0], [1, 1], [0, 0]]]}, "3 distinct"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [181, 0], [1, 1], [0, 0]]]}, "WGS84"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 95], [1, 1], [0, 0]]]}, "WGS84"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [float("nan"), 0], [1, 1], [0, 0]]]}, "finite"),
    ({"type": "Polygon", "coordinates": [[[0, 0], ["1", 0], [1, 1], [0, 0]]]}, "number"),
    ({"type": "Polygon", "coordinates": []}, "at least one linear ring"),
    ({"type": "Feature", "geometry": None}, "no geometry"),
    ({"type": "FeatureCollection", "features": []}, "no features"),
    ("POINT (0 0)", "POINT"),
    ("POLYGON Z ((0 0 1, 1 0 1, 1 1 1, 0 0 1))", "2D"),
    ("POLYGON EMPTY", "EMPTY"),
    ("SRID=32632;POLYGON ((0 0, 1 0, 1 1, 0 0))", "4326"),
    ("POLYGON ((0 0, 1 0, 1 1, 0 0)", "expected"),
    ("POLYGON ((0 0, 1 0, 1 1, 0 0)) junk", "unexpected text"),
    ("POLYGON ((0 0, 1 x, 1 1, 0 0))", "lon lat"),
    ("POLYGON ((0 0 0, 1 0 0, 1 1 0, 0 0 0))", "lon lat"),
    ("{not json", "GeoJSON"),
    (42, "cannot read"),
])
def test_invalid_geometries(value, match):
    with pytest.raises(GeometryError, match=match):
        js.aoi(value)


def test_add_aoi_and_read_it_back():
    kg = store()
    shape = js.add_aoi(kg, "toronto", TORONTO_WKT)
    assert kg.type_of("toronto") == "AreaOfInterest"
    assert js.geometry_of(kg, "toronto") == shape == js.aoi(TORONTO)
    (rec,) = kg.provenance("toronto", "HAS_GEOMETRY", shape.text)
    assert rec.source == "aoi:toronto" and rec.confidence == 1.0
    js.add_aoi(kg, "toronto", {"type": "Polygon", "coordinates": [SQUARE]})          # replaces the polygon
    assert js.geometry_of(kg, "toronto") == js.aoi({"type": "Polygon", "coordinates": [SQUARE]})
    assert js.geometry_of(kg, "nowhere") is None


def test_add_aoi_checks():
    kg = store()
    js.ingest_stac(kg, STAC)
    with pytest.raises(ValueError, match="already a Platform"):
        js.add_aoi(kg, "sentinel-1a", TORONTO)
    with pytest.raises(ValueError, match="name"):
        js.add_aoi(kg, " ", TORONTO)
    with pytest.raises(ValueError, match="upgrade"):
        js.add_aoi(jr.TripleStore(schema=js.sar_schema(version="v1")), "toronto", TORONTO)
    with pytest.raises(GeometryError):
        js.add_aoi(kg, "bad", "POINT (0 0)")
    assert "bad" not in kg.entities()


def test_footprints_from_stac_and_safe_are_areas():
    kg = store()
    js.ingest_stac(kg, STAC)
    js.ingest_safe(kg, FIX / "safe" / f"{PID}.SAFE")
    stac_item = json.loads((STAC / "sentinel-1-grd" / f"{ID1}.json").read_text())
    assert js.footprint_of(kg, f"{ID1}#acquisition") == js.aoi(stac_item["geometry"])
    safe_fp = js.footprint_of(kg, f"{PID}#acquisition")
    assert safe_fp.bbox == (8.772268, 45.614502, 12.446052, 47.512238)
    found = dict(js.footprints(kg))
    assert set(found) == {f"{ID1}#acquisition", f"{PID}#acquisition",
                          "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D#acquisition"}
    assert js.footprint_of(kg, "nothing#acquisition") is None


def test_footprints_and_aois_share_geometry_entities():
    # An AOI drawn exactly on a scene's footprint is the same Geometry entity, whatever format it came in.
    kg = store()
    js.ingest_stac(kg, STAC)
    fp = js.footprint_of(kg, f"{ID1}#acquisition")
    js.add_aoi(kg, "scene-area", fp.to_wkt())
    assert js.geometry_of(kg, "scene-area").text == fp.text
    assert kg.type_of(fp.text) == "Geometry"


def test_scene_builder_accepts_wkt():
    from jusar.readers import ReaderError, SceneBuilder
    _, facts = SceneBuilder("S", ReaderError).footprint(TORONTO_WKT).build()
    assert ("S#footprint", "HAS_GEOMETRY", js.aoi(TORONTO).text) in {f[:3] for f in facts}


def test_area_needs_polygons():
    with pytest.raises(GeometryError):
        Area(())
