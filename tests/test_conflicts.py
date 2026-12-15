"""FR-E3: conflicts() flags contradicting specs across sources (two different incidence ranges for one mode)."""

from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
A1 = f"{ID1}#acquisition"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"


def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    js.add_value(kg, "IW", "incidence_angle", "29.1..46 deg", source="s1_handbook.txt", subject_type="IW")
    return kg


def triples(report):
    return [(c.conflict.a.triple, c.conflict.b.triple) for c in report]


def test_two_incidence_ranges_for_one_mode():
    # The FR-E3 example.
    kg = store()
    kg.add("IW", "INCIDENCE_ANGLE", "30..45 deg", object_type="Angle", source="paper.txt", chunk_id="paper.txt#4")
    (c,) = js.conflicts(kg)
    assert {c.conflict.a.triple[2], c.conflict.b.triple[2]} == {"29.1..46 deg", "30..45 deg"}
    assert c.cross_source and not c.sar_rule and c.conflict.undated
    text = c.to_context()
    assert text.startswith("CONFLICT (functional): INCIDENCE_ANGLE allows one object per subject")
    assert "- IW INCIDENCE_ANGLE 29.1..46 deg [s1_handbook.txt]" in text
    assert "- IW INCIDENCE_ANGLE 30..45 deg [paper.txt#4]" in text


def test_one_value_written_two_ways_is_not_a_conflict():
    kg = store()
    kg.add("IW", "INCIDENCE_ANGLE", "29.1–46.0°", object_type="Angle", source="paper.txt")    # as an LLM may write it
    kg.add("C-SAR", "WAVELENGTH", "5.55 cm", subject_type="Sensor", object_type="Length", source="a.txt")
    kg.add("C-SAR", "WAVELENGTH", "0.0555 m", object_type="Length", source="b.txt")
    assert len(kg.conflicts()) == 2                                       # Juuri compares text
    report = js.conflicts(kg)
    assert len(report) == 0
    assert sorted(d.reason for d in report.dismissed) == ["the same value, 0.0555 m", "the same value, 29.1..46 deg"]


def test_one_disagreement_is_one_conflict_whatever_the_spellings():
    kg = store()                                                          # handbook: 29.1..46 deg
    kg.add("IW", "INCIDENCE_ANGLE", "29.1–46.0°", object_type="Angle", source="llm.txt")
    kg.add("IW", "INCIDENCE_ANGLE", "30..45 deg", object_type="Angle", source="paper.txt", chunk_id="paper.txt#4")
    kg.add("IW", "INCIDENCE_ANGLE", "30.0-45.0 deg", object_type="Angle", source="talk.txt")
    assert len(kg.conflicts()) == 6                                       # Juuri: every pair of the 4 texts
    (c,) = js.conflicts(kg)
    sides = {c.conflict.a.triple[2], *(f.triple[2] for f in c.also_a)}, \
        {c.conflict.b.triple[2], *(f.triple[2] for f in c.also_b)}
    assert sorted(map(sorted, sides)) == [["29.1..46 deg", "29.1–46.0°"], ["30..45 deg", "30.0-45.0 deg"]]
    text = c.to_context()
    assert "also stated as" in text and text.count("\n- ") == 2 and c.cross_source
    assert sorted(d.reason for d in js.conflicts(kg).dismissed) == ["the same value, 29.1..46 deg",
                                                                    "the same value, 30..45 deg"]


def test_instants_polygons_and_platforms_that_agree():
    kg = store()
    kg.add(A1, "ACQUIRED_AT", "2026-03-02T00:12:45.5+01:00", object_type="Instant", source="report.txt")
    fp = js.footprint_of(kg, A1)
    kg.add(f"{ID1}#footprint", "HAS_GEOMETRY", fp.to_wkt(), object_type="Geometry", source="report.txt")
    kg.add(A1, "ACQUIRED_BY", "Sentinel-1A", object_type="Platform", source="report.txt")
    report = js.conflicts(kg)
    assert len(report) == 0
    assert sorted(d.reason for d in report.dismissed) == [
        "the same instant", "the same platform, sentinel-1a", "the same polygon"]
    assert js.times_of(kg, A1)[0].start_text == "2026-03-01T23:12:33.12Z"   # the readers accept the agreement too
    assert js.geometry_of(kg, f"{ID1}#footprint") == fp


def test_broader_and_narrower_vocabulary_values_agree():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "vendors" / "capella")
    ss = "CAPELLA_C13_SS_SLC_HH_20260819153732_20260819153747#acquisition"
    kg.add(ss, "IN_MODE", "Spotlight", object_type="Spotlight", source="paper.txt")
    kg.add(ss, "IN_MODE", "iw", object_type="IW", source="typo.txt")
    report = js.conflicts(kg, relations=["IN_MODE"])
    assert [d.reason for d in report.dismissed] == ["SlidingSpotlight is a kind of Spotlight"]
    (c,) = report                                                         # IW is not a Spotlight: one disagreement
    sides = sorted(sorted({x.triple[2] for x in (side, *also)})
                   for side, also in ((c.conflict.a, c.also_a), (c.conflict.b, c.also_b)))
    assert sides == [["SlidingSpotlight", "Spotlight"], ["iw"]]


def test_single_valued_relations_juuri_misses():
    kg = store()
    kg.add(A1, "IN_BAND", "L-band", object_type="LBand", source="paper.txt")
    kg.add(A1, "ON_TRACK", "sentinel-1/track/40", object_type="Track", source="paper.txt")
    kg.add(ID1, "HAS_PRODUCT_TYPE", "SLC", object_type="SLC", source="paper.txt")
    assert len(kg.conflicts()) == 0                                       # not functional in the ontology
    report = js.conflicts(kg)
    assert sorted(c.conflict.a.triple[1] for c in report) == ["HAS_PRODUCT_TYPE", "IN_BAND", "ON_TRACK"]
    assert all(c.sar_rule for c in report)
    assert "CONFLICT (single-valued in SAR)" in report.to_context()
    assert "IN_BAND" not in kg.schema.constraints                         # the ontology is unchanged


def test_product_type_kinds_agree():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_nisar(kg, FIX / "nisar")
    granule = "NISAR_L1_PR_RSLC_010_164_D_076_2005_QPDH_A_20260120T140558_20260120T140633_X05010_N_F_J_001"
    kg.add(granule, "HAS_PRODUCT_TYPE", "SLC", object_type="SLC", source="paper.txt")
    report = js.conflicts(kg)
    assert len(report) == 0 and [d.reason for d in report.dismissed] == ["RSLC is a kind of SLC"]


def test_citations_are_sar_citations():
    kg = store()
    kg.add(A1, "IN_MODE", "EW", object_type="EW", source="report.txt", chunk_id="report.txt#1")
    (c,) = js.conflicts(kg)
    text = c.to_context()
    assert f"- {A1} IN_MODE IW [{ID1} (2026-03-01T23:12:33.12Z)]" in text
    assert f"- {A1} IN_MODE EW [report.txt#1]" in text
    assert str(FIX) not in text


def test_juuri_options_pass_through():
    kg = store()
    kg.add("IW", "INCIDENCE_ANGLE", "30..45 deg", object_type="Angle", source="paper.txt")
    kg.add(A1, "IN_MODE", "EW", object_type="EW", source=ID1)               # the same source as the Item
    assert len(js.conflicts(kg)) == 2
    assert [c.conflict.a.triple[1] for c in js.conflicts(kg, cross_source_only=True)] == ["INCIDENCE_ANGLE"]
    assert [c.conflict.a.triple[1] for c in js.conflicts(kg, relations=["IN_MODE"])] == ["IN_MODE"]
    limited = js.conflicts(kg, limit=1)
    assert len(limited) == 1 and limited.truncated


def test_dated_specs_that_do_not_overlap_are_not_conflicts():
    kg = store()
    kg.add("EW", "INCIDENCE_ANGLE", "18.9..47 deg", subject_type="EW", object_type="Angle", source="v1.txt",
           valid_to="2020-12-31")
    kg.add("EW", "INCIDENCE_ANGLE", "19..47 deg", object_type="Angle", source="v2.txt", valid_from="2021-01-01")
    assert len(js.conflicts(kg)) == 0                                     # Juuri's period logic, unchanged


def test_dismissal_never_hides_a_real_difference():
    kg = store()
    kg.add("IW", "INCIDENCE_ANGLE", "29.1..46.1 deg", object_type="Angle", source="paper.txt")
    kg.add(A1, "STARTS_AT", "2026-03-01T23:12:33Z", object_type="Instant", source="report.txt")   # 0.12 s apart
    report = js.conflicts(kg)
    assert sorted(c.conflict.a.triple[1] for c in report) == ["INCIDENCE_ANGLE", "STARTS_AT"]
    assert report.dismissed == []


def test_safe_and_stac_of_one_scene_agree():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_safe(kg, FIX / "safe")
    item = {"type": "Feature", "id": PID, "geometry": None, "properties": {
        "datetime": None, "start_datetime": "2021-04-01T05:26:23.794457Z", "end_datetime": "2021-04-01T05:26:48.793373Z",
        "platform": "Sentinel-1B", "constellation": "sentinel-1", "sar:instrument_mode": "IW",
        "sar:frequency_band": "C", "sar:polarizations": ["VV", "VH"], "sar:product_type": "GRD",
        "sat:orbit_state": "descending", "sat:relative_orbit": 168, "view:incidence_angle": 38.92921583041158}}
    js.ingest_stac(kg, item, replace=False)                               # both versions kept
    assert len(js.conflicts(kg)) == 0


def test_bad_arguments():
    with pytest.raises(ValueError, match="sar_schema"):
        js.conflicts(jr.TripleStore())
    with pytest.raises(ValueError, match="limit"):
        js.conflicts(store(), limit=0)
    with pytest.raises(ValueError, match="tokens"):
        js.conflicts(store()).to_context(tokens=0)
