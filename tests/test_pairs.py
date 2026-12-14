"""FR-D2: insar_pairs(aoi, max_temporal_days, max_perp_baseline_m=None): candidate pairs sharing track and mode;
perpendicular baseline used when present in metadata."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
A1, A2 = f"{ID1}#acquisition", f"{ID2}#acquisition"
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
T0 = datetime(2026, 1, 1, 5, 30, 0, tzinfo=timezone.utc)


def box(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def item(scene, when, track=33, mode="IW", platform="sentinel-1a", geometry=None, pols=("VV", "VH")):
    return {"type": "Feature", "id": scene, "geometry": geometry or box(-80, 43, -79, 44), "properties": {
        "datetime": when.isoformat().replace("+00:00", "Z"), "platform": platform, "constellation": "sentinel-1",
        "sar:instrument_mode": mode, "sar:polarizations": list(pols), "sat:relative_orbit": track,
        "sat:orbit_state": "ascending"}}


def store(*items):
    kg = jr.TripleStore(schema=js.sar_schema())
    if items:
        js.ingest_stac(kg, list(items))
    return kg


def names(pairs):
    return [(p.reference.acquisition.split("#")[0], p.secondary.acquisition.split("#")[0]) for p in pairs]


def test_the_fixture_repeat_pair():
    kg = store()
    js.ingest_stac(kg, FIX / "stac")
    pairs = js.insar_pairs(kg, TORONTO, max_temporal_days=12)
    assert len(pairs) == 1
    (pair,) = pairs
    assert (pair.reference.acquisition, pair.secondary.acquisition) == (A1, A2)
    assert pair.track == "sentinel-1/track/33" and pair.mode == "IW"
    assert pair.temporal_days == 12                                          # by UTC date, as InSAR tools count
    assert pair.temporal_seconds == Decimal(12 * 86400) + Decimal("11.88")  # the exact gap
    assert pair.baselines == ()
    assert js.insar_pair_problems(kg, A1, A2) == []                          # the FR-A4 rule holds
    assert len(js.insar_pairs(kg, TORONTO, max_temporal_days=11)) == 0


def test_stack_pairs_within_the_temporal_baseline():
    kg = store(*[item(f"S{i}", T0 + timedelta(days=12 * i)) for i in range(5)])
    aoi = box(-79.6, 43.6, -79.4, 43.8)
    assert names(js.insar_pairs(kg, aoi, 12)) == [("S0", "S1"), ("S1", "S2"), ("S2", "S3"), ("S3", "S4")]
    assert len(js.insar_pairs(kg, aoi, 24)) == 4 + 3
    assert len(js.insar_pairs(kg, aoi, 36)) == 4 + 3 + 2
    assert len(js.insar_pairs(kg, aoi, 0)) == 0


def test_only_same_track_and_mode():
    kg = store(item("A", T0), item("B", T0 + timedelta(days=12)),
               item("C", T0 + timedelta(days=6), track=40),                 # another track
               item("D", T0 + timedelta(days=6), mode="EW"))                # another mode
    assert names(js.insar_pairs(kg, box(-79.6, 43.6, -79.4, 43.8), 30)) == [("A", "B")]


def test_cross_platform_on_one_track():
    kg = store(item("A", T0), item("C", T0 + timedelta(days=6), platform="sentinel-1c"))
    assert names(js.insar_pairs(kg, box(-79.6, 43.6, -79.4, 43.8), 6)) == [("A", "C")]


def test_same_pass_slices_and_disjoint_footprints_are_not_pairs():
    kg = store(item("SLICE1", T0, geometry=box(-80, 43, -79, 44)),
               item("SLICE2", T0 + timedelta(seconds=25), geometry=box(-80, 43.9, -79, 45)),   # same date, overlap
               item("FAR", T0 + timedelta(days=12), geometry=box(-80, 44.5, -79, 45.5)))       # misses SLICE1
    pairs = js.insar_pairs(kg, box(-79.6, 43.5, -79.4, 45.2), 30)
    assert names(pairs) == [("SLICE2", "FAR")]


def interferogram(kg, name, a, b, bperp):
    kg.add(name, "DERIVED_FROM", f"{a}#acquisition", subject_type="Product", source="ifg.txt")
    kg.add(name, "HAS_PRODUCT_TYPE", "Interferogram", object_type="Interferogram", source="ifg.txt")
    kg.add(name, "DERIVED_FROM", f"{b}#acquisition", source="ifg.txt")
    if bperp is not None:
        js.add_value(kg, name, "perpendicular_baseline", bperp, "m", source="ifg.txt")


def test_perpendicular_baseline_from_metadata():
    kg = store(*[item(f"S{i}", T0 + timedelta(days=12 * i)) for i in range(4)])
    interferogram(kg, "IFG_01", "S0", "S1", 85.3)
    interferogram(kg, "IFG_12", "S1", "S2", -180.0)                          # sign is the side, not the size
    aoi = box(-79.6, 43.6, -79.4, 43.8)
    pairs = js.insar_pairs(kg, aoi, 12, max_perp_baseline_m=150)
    assert names(pairs) == [("S0", "S1"), ("S2", "S3")]                      # S2-S3 has no stated baseline: kept
    assert [(p, q.text) for p, q in pairs[0].baselines] == [("IFG_01", "85.3 m")]
    assert pairs[1].baselines == ()
    assert len(js.insar_pairs(kg, aoi, 12, max_perp_baseline_m=200)) == 3
    assert names(js.insar_pairs(kg, aoi, 12, max_perp_baseline_m=50)) == [("S2", "S3")]
    assert len(js.insar_pairs(kg, aoi, 12)) == 3                             # no limit: baselines only reported


def test_contradicting_baselines_must_all_pass():
    kg = store(item("S0", T0), item("S1", T0 + timedelta(days=12)))
    interferogram(kg, "IFG_A", "S0", "S1", 85.3)
    interferogram(kg, "IFG_B", "S0", "S1", 160.0)
    aoi = box(-79.6, 43.6, -79.4, 43.8)
    assert len(js.insar_pairs(kg, aoi, 12, max_perp_baseline_m=150)) == 0
    (pair,) = js.insar_pairs(kg, aoi, 12, max_perp_baseline_m=200)
    assert [p for p, _ in pair.baselines] == ["IFG_A", "IFG_B"]


def test_unpaired_scenes_say_why():
    kg = store()
    js.ingest_nisar(kg, FIX / "nisar")
    granule = "NISAR_L1_PR_RSLC_010_164_D_076_2005_QPDH_A_20260120T140558_20260120T140633_X05010_N_F_J_001"
    area = js.footprint_of(kg, f"{granule}#acquisition")
    result = js.insar_pairs(kg, area, 365)
    assert len(result) == 0
    assert result.unpaired[f"{granule}#acquisition"] == "no mode recorded"   # NISAR metadata names no mode
    no_track = {"type": "Feature", "id": "NT", "geometry": box(-80, 43, -79, 44),
                "properties": {"datetime": "2026-01-01T00:00:00Z", "sar:instrument_mode": "IW"}}
    kg2 = store(no_track, item("S0", T0))
    assert js.insar_pairs(kg2, box(-79.6, 43.6, -79.4, 43.8), 12).unpaired == {"NT#acquisition": "no track recorded"}


def test_filters_pass_through_to_coverage():
    kg = store(item("S0", T0), item("S1", T0 + timedelta(days=12)), item("S2", T0 + timedelta(days=24), pols=("HH",)))
    aoi = box(-79.6, 43.6, -79.4, 43.8)
    assert names(js.insar_pairs(kg, aoi, 30, polarization="VV")) == [("S0", "S1")]
    assert names(js.insar_pairs(kg, aoi, 30, start="2026-01-10")) == [("S1", "S2")]
    index = js.CoverageIndex(kg)
    assert len(js.insar_pairs(kg, aoi, 30, index=index)) == 3


def test_every_pair_obeys_the_fr_a4_rule():
    kg = store(*[item(f"S{i}", T0 + timedelta(days=6 * i), track=33 + i % 2, mode=["IW", "EW"][i % 3 == 0])
                 for i in range(12)])
    pairs = js.insar_pairs(kg, box(-79.6, 43.6, -79.4, 43.8), 60)
    assert len(pairs) > 0
    for p in pairs:
        assert js.insar_pair_problems(kg, p.reference.acquisition, p.secondary.acquisition) == []
        assert 1 <= p.temporal_days <= 60 and p.reference.span.start_seconds < p.secondary.span.start_seconds


@pytest.mark.parametrize("kwargs,match", [
    ({"max_temporal_days": -1}, "max_temporal_days"),
    ({"max_temporal_days": "soon"}, "max_temporal_days"),
    ({"max_temporal_days": True}, "max_temporal_days"),
    ({"max_temporal_days": 12, "max_perp_baseline_m": float("nan")}, "max_perp_baseline_m"),
])
def test_bad_arguments(kwargs, match):
    with pytest.raises(js.PairError, match=match):
        js.insar_pairs(store(), TORONTO, **kwargs)


def test_result_is_list_like():
    kg = store()
    js.ingest_stac(kg, FIX / "stac")
    pairs = js.insar_pairs(kg, TORONTO, 12)
    assert len(pairs) == 1 and pairs[0] is list(pairs)[0] and pairs.unpaired == {}
