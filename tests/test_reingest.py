"""FR-B4: re-ingesting the same scene replaces only its facts (Juuri's named-source replace)."""

import json
import shutil
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
COL = FIX / "stac" / "sentinel-1-grd"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
A1, A2 = f"{ID1}#acquisition", f"{ID2}#acquisition"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
SAFE = FIX / "safe" / f"{PID}.SAFE"


def store():
    return jr.TripleStore(schema=js.sar_schema())


def item(n=1):
    return json.loads((COL / f"{ID1 if n == 1 else ID2}.json").read_text())


def facts(kg):
    return sorted(kg.find(inferred=False))


def scene_facts(kg, source):
    return sorted(t for t in kg.find(inferred=False) if any(r.source == source for r in kg.provenance(*t)))


def objects(kg, s, p):
    return sorted(t[2] for t in kg.find(s, p, inferred=False))


def test_changed_scene_replaces_its_facts_and_leaves_others():
    kg = store()
    js.ingest_stac(kg, [item(1), item(2)])
    other = scene_facts(kg, ID2)
    changed = item(1)
    changed["properties"]["sar:polarizations"] = ["VV"]
    del changed["properties"]["sat:orbit_state"]
    js.ingest_stac(kg, changed)
    assert objects(kg, A1, "HAS_POLARIZATION") == ["VV"]
    assert objects(kg, A1, "HAS_ORBIT_STATE") == []
    assert scene_facts(kg, ID2) == other


def test_reingesting_unchanged_scene_changes_nothing():
    kg = store()
    js.ingest_stac(kg, COL, timestamp="2026-01-01T00:00:00Z")
    before = [(t, kg.provenance(*t)) for t in facts(kg)]
    js.ingest_stac(kg, COL, timestamp="2026-01-01T00:00:00Z")
    assert [(t, kg.provenance(*t)) for t in facts(kg)] == before


def test_entity_only_the_old_version_used_is_gone():
    kg = store()
    js.ingest_stac(kg, item(1))
    changed = item(1)
    changed["properties"]["sar:instrument_mode"] = "EW"
    js.ingest_stac(kg, changed)
    assert objects(kg, A1, "IN_MODE") == ["EW"]
    assert "IW" not in kg.entities() and kg.type_of("IW") is None


def test_facts_from_other_sources_stay():
    kg = store()
    js.ingest_stac(kg, item(1))
    kg.add(A1, "OBSERVES", "Toronto harbour", object_type="GroundTarget", source="report.txt")
    kg.add("sentinel-1a", "OPERATED_BY", "ESA", object_type="Organization")  # no source
    kg.add(A1, "IN_MODE", "IW", source="report.txt")                          # also stated by another source
    js.ingest_stac(kg, item(1))
    assert objects(kg, A1, "OBSERVES") == ["Toronto harbour"]
    assert objects(kg, "sentinel-1a", "OPERATED_BY") == ["ESA"]
    changed = item(1)
    changed["properties"]["sar:instrument_mode"] = "EW"
    js.ingest_stac(kg, changed)
    # The Item's own IW evidence is gone; IW stays only because report.txt states it.
    assert objects(kg, A1, "IN_MODE") == ["EW", "IW"]
    assert [r.source for r in kg.provenance(A1, "IN_MODE", "IW")] == ["report.txt"]
    assert "IN_MODE" in str(kg.conflicts())                                   # FR-A4: one mode per acquisition


def test_safe_replaces_a_stac_scene_with_the_same_id():
    stac_item = item(1)
    stac_item["id"] = PID
    kg = store()
    js.ingest_stac(kg, stac_item)
    assert objects(kg, f"{PID}#acquisition", "ACQUIRED_AT")
    js.ingest_safe(kg, SAFE)
    assert objects(kg, f"{PID}#acquisition", "ACQUIRED_AT") == []
    assert objects(kg, f"{PID}#acquisition", "ON_TRACK") == ["sentinel-1/track/168"]
    assert {r.chunk_id for t in facts(kg) for r in kg.provenance(*t)} <= {
        str(SAFE / "manifest.safe"), *(str(p) for p in (SAFE / "annotation").iterdir())}


def test_safe_reingest_after_edit(tmp_path):
    dest = tmp_path / f"{PID}.SAFE"
    shutil.copytree(SAFE, dest)
    kg = store()
    js.ingest_safe(kg, dest)
    text = (dest / "manifest.safe").read_text()
    (dest / "manifest.safe").write_text(text.replace(
        "<s1sarl1:transmitterReceiverPolarisation>VH</s1sarl1:transmitterReceiverPolarisation>", ""))
    for ann in (dest / "annotation").glob("*-vh-*.xml"):
        ann.unlink()
    manifest = (dest / "manifest.safe").read_text()
    (dest / "manifest.safe").write_text(manifest.replace(
        'repID="s1Level1ProductSchema">\n      <byteStream mimeType="text/xml" size="1671826">',
        'repID="unused">\n      <byteStream mimeType="text/xml" size="1671826">'))
    js.ingest_safe(kg, dest)
    assert objects(kg, f"{PID}#acquisition", "HAS_POLARIZATION") == ["VV"]
    assert kg.sources() == [PID]


def test_invalid_reingest_keeps_the_old_facts():
    kg = store()
    js.ingest_stac(kg, item(1))
    before = facts(kg)
    broken = item(1)
    broken["properties"]["sar:frequency_band"] = "Ku"
    with pytest.raises(js.StacError):
        js.ingest_stac(kg, broken)
    assert facts(kg) == before


def test_type_conflict_is_found_before_anything_changes():
    kg = store()
    js.ingest_stac(kg, item(1))
    other = item(2)
    other["properties"]["platform"] = "sentinel-1"      # 'sentinel-1' is item 1's constellation, a Mission
    other["properties"].pop("constellation")
    before = [(t, kg.provenance(*t)) for t in facts(kg)]
    with pytest.raises(js.StacError, match="would not fit.*sentinel-1"):
        js.ingest_stac(kg, [item(1), other])
    assert [(t, kg.provenance(*t)) for t in facts(kg)] == before


def test_skip_mode_leaves_conflicting_scene_out():
    kg = store()
    js.ingest_stac(kg, item(1))
    other = item(2)
    other["properties"]["platform"] = "sentinel-1"
    other["properties"].pop("constellation")
    report = js.ingest_stac(kg, [item(1), other], on_error="skip")
    assert report.items == (ID1,)
    assert report.skipped[0][0] == ID2 and "sentinel-1" in report.skipped[0][1]
    assert ID2 not in kg.sources()


def test_type_held_only_by_the_replaced_scene_can_change():
    first = item(1)
    first["properties"]["platform"] = "x1"
    first["properties"].pop("constellation")
    first["properties"].pop("sat:relative_orbit")
    kg = store()
    js.ingest_stac(kg, first)
    assert kg.type_of("x1") == "Platform"
    second = item(1)
    second["properties"]["platform"] = "x2"
    second["properties"]["constellation"] = "x1"        # x1 was a Platform only in this scene
    js.ingest_stac(kg, second)
    assert kg.type_of("x1") == "Mission"
    assert objects(kg, "x2", "PART_OF") == ["x1"]


def test_same_name_for_platform_and_constellation():
    one = item(1)
    one["properties"]["platform"] = one["properties"]["constellation"] = "radarsat-2"
    kg = store()
    js.ingest_stac(kg, one)
    assert kg.type_of("radarsat-2") == "Platform"
    assert objects(kg, "radarsat-2", "PART_OF") == []
    assert objects(kg, A1, "ON_TRACK") == ["radarsat-2/track/33"]


def test_without_replace_both_versions_stay():
    kg = store()
    js.ingest_stac(kg, item(1))
    changed = item(1)
    changed["properties"]["sar:polarizations"] = ["HH"]
    js.ingest_stac(kg, changed, replace=False)
    assert objects(kg, A1, "HAS_POLARIZATION") == ["HH", "VH", "VV"]
