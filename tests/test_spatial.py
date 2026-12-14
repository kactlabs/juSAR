"""FR-C2: spatial filters intersects, within, contains on any query, with a spatial index."""

import json
import random
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.spatial import OPS, SpatialIndex, contains, geometry_for, intersects, spatial_filter, spatial_query, within

FIX = Path(__file__).parent / "fixtures"
STAC = FIX / "stac"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
SAFE = FIX / "safe" / f"{PID}.SAFE"


def box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


TORONTO = box(-79.6, 43.6, -79.2, 43.85)       # inside the fixture scenes' footprint (-80.1..-78.6, 43.2..44.4)
ALPS = box(10.0, 46.5, 10.2, 46.6)             # inside the SAFE fixture footprint only


def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, STAC)
    js.ingest_safe(kg, SAFE)
    return kg


# -- predicates --

@pytest.mark.parametrize("a,b,i,w,c", [
    (box(0, 0, 2, 2), box(1, 1, 3, 3), True, False, False),     # overlap
    (box(0, 0, 4, 4), box(1, 1, 2, 2), True, False, True),      # a contains b
    (box(1, 1, 2, 2), box(0, 0, 4, 4), True, True, False),      # a within b
    (box(0, 0, 1, 1), box(2, 2, 3, 3), False, False, False),    # apart
    (box(0, 0, 1, 1), box(1, 0, 2, 1), True, False, False),     # share an edge
    (box(0, 0, 1, 1), box(1, 1, 2, 2), True, False, False),     # share a corner
    (box(0, 0, 2, 2), box(0, 0, 2, 2), True, True, True),       # equal
    (box(0, 0, 2, 2), box(0, 0, 1, 1), True, False, True),      # b inside, touching a's boundary
])
def test_predicates(a, b, i, w, c):
    assert intersects(a, b) is i and intersects(b, a) is i
    assert within(a, b) is w and contains(a, b) is c
    assert within(b, a) is c                                     # within is contains reversed


def test_shared_edges_with_decimal_coordinates():
    # Rounding the midpoint of a shared edge must not make it fall outside (a bug found in FR-D1).
    ring = [[-68.46448988, -15.48652697], [-68.38658721, -15.53784717], [-68.27992454, -15.3863516],
            [-68.35778155, -15.3350639], [-68.46448988, -15.48652697]]          # a real Capella footprint
    quad = {"type": "Polygon", "coordinates": [ring]}
    half = {"type": "Polygon", "coordinates": [[ring[0], ring[1], ring[2], ring[0]]]}
    assert contains(quad, quad) and within(quad, quad)
    assert contains(quad, half) and within(half, quad) and not contains(half, quad)


def test_holes():
    donut = {"type": "Polygon", "coordinates": [box(0, 0, 10, 10)["coordinates"][0],
                                                box(3, 3, 7, 7)["coordinates"][0]]}
    in_hole = box(4, 4, 6, 6)
    assert not intersects(donut, in_hole) and not contains(donut, in_hole)
    assert intersects(donut, box(1, 1, 2, 2)) and contains(donut, box(1, 1, 2, 2))
    assert intersects(donut, box(2, 2, 4, 4)) and not contains(donut, box(2, 2, 4, 4))   # overlaps the hole
    assert contains(box(0, 0, 10, 10), donut)                                            # the square holds the donut
    assert not within(box(1, 1, 9, 9), donut)                                            # covers the hole


def test_multipolygons():
    two = {"type": "MultiPolygon", "coordinates": [box(0, 0, 1, 1)["coordinates"], box(5, 5, 6, 6)["coordinates"]]}
    far_first = {"type": "MultiPolygon", "coordinates": [box(50, 50, 51, 51)["coordinates"],
                                                         box(0.2, 0.2, 0.4, 0.4)["coordinates"]]}
    assert intersects(two, box(5.2, 5.2, 5.4, 5.4)) and contains(two, box(5.2, 5.2, 5.4, 5.4))
    assert intersects(far_first, box(0, 0, 1, 1))                # a later part lies inside
    assert not contains(two, box(0, 0, 6, 6))                    # spans the gap between parts
    assert within(two, box(-1, -1, 7, 7)) and not within(two, box(-1, -1, 2, 2))


def test_concave():
    u = {"type": "Polygon", "coordinates": [[[0, 0], [3, 0], [3, 3], [2, 3], [2, 1], [1, 1], [1, 3], [0, 3], [0, 0]]]}
    assert not contains(u, box(0.5, 2, 2.5, 2.5))               # bridges the notch
    assert contains(u, box(0.2, 0.2, 2.8, 0.8))
    assert not intersects(u, box(1.2, 1.5, 1.8, 2.5))           # inside the notch


def test_bad_op():
    with pytest.raises(ValueError, match="op"):
        SpatialIndex(store()).search(TORONTO, "touches")


# -- geometry of any entity --

def test_geometry_for_acquisitions_products_and_aois():
    kg = store()
    js.add_aoi(kg, "toronto", TORONTO)
    fp = js.footprint_of(kg, f"{ID1}#acquisition")
    assert geometry_for(kg, f"{ID1}#acquisition") == fp
    assert geometry_for(kg, ID1) == fp                           # the product, through DERIVED_FROM
    assert geometry_for(kg, f"{ID1}#footprint") == fp
    assert geometry_for(kg, "toronto") == js.aoi(TORONTO)
    assert geometry_for(kg, "sentinel-1a") is None


def test_geometry_for_follows_derived_products():
    kg = store()
    kg.add("IFG_1", "DERIVED_FROM", ID1, subject_type="Product", source="lineage.txt")
    kg.add("IFG_1", "DERIVED_FROM", PID, source="lineage.txt")
    geom = geometry_for(kg, "IFG_1")
    assert geom.kind == "MultiPolygon" and len(geom.polygons) == 2


# -- the index --

def test_index_search_and_acquisitions():
    kg = store()
    js.add_aoi(kg, "toronto", TORONTO)
    index = SpatialIndex(kg)
    assert len(index) == 4                                       # 3 footprints and the AOI
    assert index.acquisitions(TORONTO) == [f"{ID1}#acquisition", f"{ID2}#acquisition"]
    assert index.acquisitions(TORONTO, "contains") == [f"{ID1}#acquisition", f"{ID2}#acquisition"]
    assert index.acquisitions(TORONTO, "within") == []
    assert index.acquisitions(ALPS) == [f"{PID}#acquisition"]
    assert index.acquisitions(box(-10, -10, -9, -9)) == []
    assert index.search(TORONTO, "within") == ["toronto"]
    assert set(index.search(TORONTO)) == {f"{ID1}#footprint", f"{ID2}#footprint", "toronto"}


def test_index_is_a_snapshot_until_rebuilt():
    kg = jr.TripleStore(schema=js.sar_schema())
    index = SpatialIndex(kg)
    assert index.acquisitions(TORONTO) == [] and index.candidates((-180, -90, 180, 90)) == []
    js.ingest_stac(kg, STAC)
    assert index.acquisitions(TORONTO) == []
    index.rebuild()
    assert len(index.acquisitions(TORONTO)) == 2


def test_index_matches_brute_force_on_many_footprints():
    rng = random.Random(7)
    kg = jr.TripleStore(schema=js.sar_schema())
    items = []
    for i in range(600):
        x, y = rng.uniform(-170, 160), rng.uniform(-80, 70)
        w, h = rng.uniform(0.1, 8), rng.uniform(0.1, 8)
        items.append({"type": "Feature", "id": f"S{i:04d}", "geometry": box(x, y, x + w, y + h),
                      "properties": {"datetime": "2026-01-01T00:00:00Z"}})
    js.ingest_stac(kg, items)
    index = SpatialIndex(kg, node_size=8)
    every = js.footprints(kg)
    for _ in range(25):
        x, y = rng.uniform(-170, 150), rng.uniform(-80, 60)
        area = js.aoi(box(x, y, x + rng.uniform(1, 30), y + rng.uniform(1, 20)))
        for op in OPS:
            brute = sorted(acq for acq, fp in every if {"intersects": intersects, "within": within,
                                                        "contains": contains}[op](fp, area))
            assert index.acquisitions(area, op) == brute, op


# -- filtering any query --

def test_filter_entity_lists():
    kg = store()
    scenes = [f"{ID1}#acquisition", f"{ID2}#acquisition", f"{PID}#acquisition", "sentinel-1a"]
    assert spatial_filter(kg, scenes, TORONTO) == scenes[:2]       # sentinel-1a has no geometry
    assert spatial_filter(kg, [ID1, PID], ALPS) == [PID]         # products, through DERIVED_FROM
    assert spatial_filter(kg, scenes, TORONTO, "within") == []


def test_filter_query_results():
    kg = store()
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "ON_TRACK", "object": "?track"}],
            "limit": 50}
    result = kg.query(spec)
    assert len(result.rows) == 3
    kept = spatial_filter(kg, result, TORONTO, var="?scene")
    assert isinstance(kept, type(result))
    assert sorted(r.bindings["?scene"] for r in kept.rows) == [f"{ID1}#acquisition", f"{ID2}#acquisition"]
    assert len(result.rows) == 3                                   # the original is unchanged
    kept = spatial_query(kg, spec, ALPS, "intersects", var="scene")
    assert [r.bindings["?scene"] for r in kept.rows] == [f"{PID}#acquisition"]
    with pytest.raises(ValueError, match="var"):
        spatial_filter(kg, result, TORONTO)                        # two variables bound
    with pytest.raises(ValueError, match="no variable"):
        spatial_filter(kg, result, TORONTO, var="?nope")
    with pytest.raises(TypeError):
        spatial_filter(kg, [1, 2], TORONTO)


def test_area_can_be_wkt_or_a_stored_aoi_geometry():
    kg = store()
    js.add_aoi(kg, "toronto", TORONTO)
    wkt = js.aoi(TORONTO).to_wkt()
    stored = js.geometry_of(kg, "toronto")
    scenes = [f"{ID1}#acquisition", f"{PID}#acquisition"]
    assert spatial_filter(kg, scenes, wkt) == spatial_filter(kg, scenes, stored) == [f"{ID1}#acquisition"]
