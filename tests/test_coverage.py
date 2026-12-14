"""FR-D1: coverage(aoi, start, end, **filters): acquisitions over an AOI in a window, filtered by mode, band,
polarization and orbit direction."""

from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.coverage import CoverageIndex

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
A1, A2, AS = f"{ID1}#acquisition", f"{ID2}#acquisition", f"{PID}#acquisition"
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
ALPS = "POLYGON ((10 46.5, 10.2 46.5, 10.2 46.6, 10 46.6, 10 46.5))"


@pytest.fixture(scope="module")
def kg():
    store = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(store, FIX / "stac")
    js.ingest_stac(store, FIX / "vendors")
    js.ingest_safe(store, FIX / "safe")
    js.ingest_nisar(store, FIX / "nisar")
    return store


def ids(scenes):
    return [s.acquisition for s in scenes]


def test_aoi_and_window(kg):
    assert ids(js.coverage(kg, TORONTO, "2026-01-01", "2026-06-30")) == [A1, A2]      # sorted by start time
    assert ids(js.coverage(kg, TORONTO, "2026-03-10", "2026-03-31")) == [A2]
    assert ids(js.coverage(kg, TORONTO, "2025-01-01", "2025-12-31")) == []
    assert ids(js.coverage(kg, TORONTO)) == [A1, A2]                                   # no window
    assert ids(js.coverage(kg, ALPS, end="2021-12-31")) == [AS]


def test_window_to_the_second(kg):
    assert ids(js.coverage(kg, TORONTO, "2026-03-01T23:12:58Z", "2026-03-01T23:13:00Z")) == [A1]
    assert ids(js.coverage(kg, TORONTO, "2026-03-01T23:12:59Z", "2026-03-01T23:13:00Z")) == []
    assert ids(js.coverage(kg, TORONTO, "2026-03-01T23:12:59Z", "2026-03-01T23:13:00Z", timing="within")) == []


def test_the_four_filters(kg):
    both = [A1, A2]
    assert ids(js.coverage(kg, TORONTO, mode="IW", band="C", polarization="VV", orbit="ascending")) == both
    assert ids(js.coverage(kg, TORONTO, mode="EW")) == []
    assert ids(js.coverage(kg, TORONTO, band="L")) == []
    assert ids(js.coverage(kg, TORONTO, polarization="HH")) == []
    assert ids(js.coverage(kg, TORONTO, orbit="descending")) == []
    assert ids(js.coverage(kg, ALPS, orbit="descending", mode="IW", band="C")) == [AS]


def test_lists_and_spellings(kg):
    both = [A1, A2]
    assert ids(js.coverage(kg, TORONTO, mode=["EW", "IW"])) == both                   # any of the modes
    assert ids(js.coverage(kg, TORONTO, polarization=["VV", "VH"])) == both           # all of the polarizations
    assert ids(js.coverage(kg, TORONTO, polarization=["VV", "HH"])) == []
    assert ids(js.coverage(kg, TORONTO, band="C-band")) == ids(js.coverage(kg, TORONTO, band="CBand")) == both
    assert ids(js.coverage(kg, TORONTO, band="c", orbit="ASCENDING", polarization="vv", mode="iw")) == both
    assert ids(js.coverage(kg, TORONTO, orbit=["ascending", "descending"])) == both


def test_mode_subclasses_and_vendor_names(kg):
    ss = "CAPELLA_C13_SS_SLC_HH_20260819153732_20260819153747#acquisition"
    area = js.footprint_of(kg, ss)
    assert ss in ids(js.coverage(kg, area, mode="Spotlight"))                          # SlidingSpotlight is a Spotlight
    assert ss in ids(js.coverage(kg, area, mode="sliding_spotlight"))
    assert ss not in ids(js.coverage(kg, area, mode="Stripmap"))
    assert ss in ids(js.coverage(kg, area, band="X", polarization="HH"))
    assert ss in ids(js.coverage(kg, area, spatial="within")) and ss in ids(js.coverage(kg, area, spatial="contains"))


def test_unstated_values_never_match(kg):
    granule = "NISAR_L1_PR_RSLC_010_164_D_076_2005_QPDH_A_20260120T140558_20260120T140633_X05010_N_F_J_001"
    acq = f"{granule}#acquisition"
    area = js.footprint_of(kg, acq)
    assert acq in ids(js.coverage(kg, area, band="L", polarization=["HH", "HV", "VH", "VV"], orbit="descending"))
    assert acq not in ids(js.coverage(kg, area, mode="Stripmap"))                      # NISAR metadata has no mode


def test_spatial_ops(kg):
    big = "POLYGON ((-81 42, -77 42, -77 45, -81 45, -81 42))"
    assert ids(js.coverage(kg, TORONTO, spatial="contains")) == [A1, A2]              # each scene covers all of Toronto
    assert ids(js.coverage(kg, big, spatial="contains")) == []
    assert ids(js.coverage(kg, big, spatial="within")) == [A1, A2]
    assert ids(js.coverage(kg, TORONTO, spatial="within")) == []


def test_named_aoi():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    js.add_aoi(kg, "toronto", TORONTO)
    assert ids(js.coverage(kg, "toronto", "2026-03-01", "2026-03-01")) == [A1]
    kg.add("nowhere", "OBSERVES", "x", subject_type="Acquisition", object_type="GroundTarget")
    with pytest.raises(js.CoverageError, match="no geometry"):
        js.coverage(kg, "nowhere")
    footprint = js.footprint_of(kg, A1)
    assert A1 in ids(js.coverage(kg, footprint.text))                                  # a Geometry's own text


def test_scene_records(kg):
    (scene,) = js.coverage(kg, TORONTO, "2026-03-01", "2026-03-01")
    assert scene.acquisition == A1 and scene.products == (ID1,)
    assert scene.platforms == ("sentinel-1a",) and scene.modes == ("IW",) and scene.bands == ("C-band",)
    assert scene.polarizations == ("VH", "VV") and scene.orbit_states == ("ascending",)
    assert scene.tracks == ("sentinel-1/track/33",)
    assert scene.span.start_text == "2026-03-01T23:12:33.12Z"


@pytest.mark.parametrize("kwargs,match", [
    ({"band": "Ku"}, "band 'Ku'"),
    ({"mode": "dwell"}, "dwell"),
    ({"polarization": "XY"}, "polarization 'XY'"),
    ({"orbit": "polar"}, "orbit 'polar'"),
    ({"mode": []}, "non-empty list"),
    ({"spatial": "touches"}, "spatial"),
    ({"timing": "during"}, "timing"),
])
def test_bad_filters(kg, kwargs, match):
    with pytest.raises(js.CoverageError, match=match):
        js.coverage(kg, TORONTO, **kwargs)


def test_bad_aoi_and_window(kg):
    with pytest.raises(js.GeometryError):
        js.coverage(kg, "POINT (0 0)")
    with pytest.raises(js.TimeError, match="offset"):
        js.coverage(kg, TORONTO, "2026-03-01T00:00:00")


def test_index_reuse_and_snapshot():
    kg = jr.TripleStore(schema=js.sar_schema())
    index = CoverageIndex(kg)
    assert index.coverage(TORONTO) == []
    js.ingest_stac(kg, FIX / "stac")
    assert js.coverage(kg, TORONTO, index=index) == []                                 # a snapshot
    index.rebuild()
    assert ids(js.coverage(kg, TORONTO, "2026-01-01", "2026-12-31", index=index)) == [A1, A2]
    with pytest.raises(js.CoverageError, match="another store"):
        js.coverage(jr.TripleStore(schema=js.sar_schema()), TORONTO, index=index)


def test_contradicting_facts_skip_one_scene_not_the_index():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add(A1, "STARTS_AT", "2026-03-01T23:00:00Z", object_type="Instant", source="report.txt")   # a second start
    index = CoverageIndex(kg)
    assert ids(index.coverage(TORONTO, "2026-01-01", "2026-12-31")) == [A2]           # A1 cannot be placed in time
    assert A1 in index.skipped and "STARTS_AT" in index.skipped[A1]
    no_window = index.coverage(TORONTO)
    assert ids(no_window) == [A2, A1] and no_window[1].span is None                   # still found by place, last


def test_spatial_index_skips_contradicting_geometry():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add(f"{ID1}#footprint", "HAS_GEOMETRY", js.aoi(ALPS).text, object_type="Geometry", source="report.txt")
    index = js.SpatialIndex(kg)
    assert f"{ID1}#footprint" in index.skipped
    assert index.acquisitions(TORONTO) == [A2]
