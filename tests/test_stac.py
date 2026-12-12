import copy
import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.readers import canonical_geometry, parse_item, utc_instant

FIX = Path(__file__).parent / "fixtures" / "stac"
COL = FIX / "sentinel-1-grd"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
TS = "2026-12-11T00:00:00Z"


def item1():
    return json.loads((COL / f"{ID1}.json").read_text())


def store():
    return jr.TripleStore(schema=js.sar_schema())


def objects(kg, s, p):
    return sorted(t[2] for t in kg.find(s, p, inferred=False))


def test_dict_item_reads_every_fr_b1_field():
    kg = store()
    report = js.ingest_stac(kg, item1())
    acq = f"{ID1}#acquisition"
    assert report.items == (ID1,)
    assert objects(kg, acq, "IN_MODE") == ["IW"]
    assert objects(kg, acq, "IN_BAND") == ["C-band"]
    assert objects(kg, acq, "HAS_POLARIZATION") == ["VH", "VV"]
    assert objects(kg, ID1, "HAS_PRODUCT_TYPE") == ["GRD"]
    assert objects(kg, acq, "HAS_ORBIT_STATE") == ["ascending"]
    assert objects(kg, acq, "ON_TRACK") == ["sentinel-1/track/33"]
    assert objects(kg, acq, "ACQUIRED_AT") == ["2026-03-01T23:12:45.5Z"]
    assert objects(kg, acq, "STARTS_AT") == ["2026-03-01T23:12:33.12Z"]
    assert objects(kg, acq, "ENDS_AT") == ["2026-03-01T23:12:58.12Z"]
    assert objects(kg, acq, "ACQUIRED_BY") == ["sentinel-1a"]
    assert objects(kg, acq, "ON_ORBIT") == ["sentinel-1a/orbit/63012"]
    assert objects(kg, "sentinel-1a", "PART_OF") == ["sentinel-1"]
    assert kg.is_member("sentinel-1", "Mission")
    assert objects(kg, ID1, "DERIVED_FROM") == [acq]
    assert objects(kg, acq, "COVERS") == [f"{ID1}#footprint"]
    geom = json.loads(objects(kg, f"{ID1}#footprint", "HAS_GEOMETRY")[0])
    assert geom == item1()["geometry"]


def test_entity_types():
    kg = store()
    js.ingest_stac(kg, item1())
    acq = f"{ID1}#acquisition"
    assert kg.is_member(acq, "Acquisition") and kg.is_member(ID1, "Product")
    assert kg.is_member("IW", "IW") and kg.is_member("C-band", "CBand")
    assert kg.is_member("ascending", "Ascending")
    assert kg.is_member(f"{ID1}#footprint", "Footprint")
    assert kg.is_member("sentinel-1/track/33", "Track")


def test_provenance():
    kg = store()
    js.ingest_stac(kg, COL / f"{ID1}.json", timestamp=TS)
    acq = f"{ID1}#acquisition"
    (prov,) = kg.provenance(acq, "IN_MODE", "IW")
    assert prov.source == ID1
    assert prov.chunk_id == f"{COL / f'{ID1}.json'}#{ID1}"
    assert prov.confidence == 1.0
    assert prov.schema_version == "sar-" + js.ontology.VERSION


def test_dict_has_no_file():
    kg = store()
    js.ingest_stac(kg, item1())
    (prov,) = kg.provenance(f"{ID1}#acquisition", "IN_MODE", "IW")
    assert prov.chunk_id is None


def test_folder_ingest_ignores_catalog_and_collection():
    kg = store()
    report = js.ingest_stac(kg, FIX)
    assert report.items == (ID1, ID2)
    assert report.ignored == (str(FIX / "catalog.json"), str(COL / "collection.json"))
    assert report.skipped == ()


def test_new_field_names_and_offsets():
    kg = store()
    js.ingest_stac(kg, COL / f"{ID2}.json")
    acq = f"{ID2}#acquisition"
    assert objects(kg, acq, "IN_MODE") == ["IW"]                    # from instrument:modes
    assert objects(kg, ID2, "HAS_PRODUCT_TYPE") == ["GRD"]          # from product:type
    assert objects(kg, acq, "ACQUIRED_AT") == ["2026-03-13T23:12:45Z"]  # +01:00 moved to UTC


def test_two_scenes_on_one_track_are_an_insar_pair():
    kg = store()
    js.ingest_stac(kg, FIX)
    assert js.is_insar_pair(kg, f"{ID1}#acquisition", f"{ID2}#acquisition")


def test_feature_collection_and_list():
    one, two = item1(), json.loads((COL / f"{ID2}.json").read_text())
    assert js.ingest_stac(store(), {"type": "FeatureCollection", "features": [one, two]}).items == (ID1, ID2)
    assert js.ingest_stac(store(), [one, COL / f"{ID2}.json"]).items == (ID1, ID2)


def test_deterministic():
    a, b = store(), store()
    js.ingest_stac(a, FIX, timestamp=TS)
    js.ingest_stac(b, FIX, timestamp=TS)
    facts_a = [(t, a.provenance(*t)) for t in a.find(inferred=False)]
    facts_b = [(t, b.provenance(*t)) for t in b.find(inferred=False)]
    assert facts_a == facts_b


def test_no_llm_needed():
    # ingest_stac takes no llm argument; it never needs a model.
    import inspect
    assert "llm" not in inspect.signature(js.ingest_stac).parameters


def test_reingest_replaces_only_that_scene():
    kg = store()
    js.ingest_stac(kg, FIX)
    changed = item1()
    changed["properties"]["sar:polarizations"] = ["VV"]
    js.ingest_stac(kg, changed)
    assert objects(kg, f"{ID1}#acquisition", "HAS_POLARIZATION") == ["VV"]
    assert objects(kg, f"{ID2}#acquisition", "HAS_POLARIZATION") == ["VH", "VV"]


def test_without_replace_facts_accumulate():
    kg = store()
    js.ingest_stac(kg, item1())
    changed = item1()
    changed["properties"]["sar:polarizations"] = ["HH"]
    js.ingest_stac(kg, changed, replace=False)
    assert objects(kg, f"{ID1}#acquisition", "HAS_POLARIZATION") == ["HH", "VH", "VV"]


def test_optional_fields_may_be_missing():
    item = item1()
    for f in ("sar:instrument_mode", "sar:frequency_band", "sar:polarizations", "sar:product_type",
              "sat:orbit_state", "sat:relative_orbit", "sat:absolute_orbit", "platform", "constellation",
              "start_datetime", "end_datetime"):
        del item["properties"][f]
    item["geometry"] = None
    kg = store()
    js.ingest_stac(kg, item)
    acq = f"{ID1}#acquisition"
    assert objects(kg, acq, "ACQUIRED_AT") == ["2026-03-01T23:12:45.5Z"]
    assert objects(kg, acq, "COVERS") == []


def bad(change):
    item = item1()
    change(item)
    return item


@pytest.mark.parametrize("change,match", [
    (lambda i: i["properties"].update({"sar:frequency_band": "Ku"}), "Ku"),
    (lambda i: i["properties"].update({"sar:product_type": "RTC"}), "RTC"),
    (lambda i: i["properties"].update({"sar:polarizations": ["VV", "VV"]}), "repeat"),
    (lambda i: i["properties"].update({"sat:orbit_state": "polar"}), "polar"),
    (lambda i: i["properties"].update({"instrument:modes": ["EW"]}), "conflicting"),
    (lambda i: i["properties"].update({"product:type": "SLC"}), "conflicting"),
    (lambda i: i["properties"].update({"sat:relative_orbit": "33"}), "relative_orbit"),
    (lambda i: [i["properties"].pop(k) for k in ("platform", "constellation")], "track"),
    (lambda i: i["properties"].update({"datetime": "2026-03-01T23:12:45"}), "offset"),
    (lambda i: i["properties"].update({"datetime": None, "end_datetime": None}), "datetime"),
    (lambda i: i["properties"].update({"start_datetime": "2026-03-02T00:00:00Z"}), "after"),
    (lambda i: i.update({"geometry": {"type": "Point", "coordinates": [-79, 43]}}), "Point"),
    (lambda i: i["geometry"]["coordinates"][0].pop(), "first position"),
    (lambda i: i["geometry"]["coordinates"][0].__setitem__(1, [200, 43.4]), "WGS84"),
    (lambda i: i.pop("geometry"), "geometry"),
    (lambda i: i.pop("id"), "no id"),
    (lambda i: i.update({"type": "Collection"}), "not a STAC Item"),
])
def test_invalid_items_raise_and_add_nothing(change, match):
    kg = store()
    with pytest.raises(js.StacError, match=match):
        js.ingest_stac(kg, [json.loads((COL / f"{ID2}.json").read_text()), bad(change)])
    assert len(kg) == 0


def test_skip_mode_reports_bad_items():
    kg = store()
    broken = bad(lambda i: i["properties"].update({"sar:frequency_band": "Ku"}))
    broken["id"] = "BROKEN"
    report = js.ingest_stac(kg, [broken, COL / f"{ID2}.json"], on_error="skip")
    assert report.items == (ID2,)
    assert report.skipped[0][0] == "BROKEN" and "Ku" in report.skipped[0][1]


def test_duplicate_item_ids_raise():
    with pytest.raises(js.StacError, match="twice"):
        js.ingest_stac(store(), [item1(), item1()])


def test_bad_json_file(tmp_path):
    (tmp_path / "x.json").write_text("{not json")
    with pytest.raises(js.StacError, match="cannot read JSON"):
        js.ingest_stac(store(), tmp_path)


def test_missing_path():
    with pytest.raises(js.StacError, match="no such file"):
        js.ingest_stac(store(), FIX / "nope.json")


def test_v1_store_must_upgrade_first():
    kg = jr.TripleStore(schema=js.sar_schema(version="v1"))
    with pytest.raises(js.StacError, match="upgrade"):
        js.ingest_stac(kg, item1())
    js.upgrade(kg)
    assert js.ingest_stac(kg, item1()).items == (ID1,)


def test_store_without_sar_schema():
    with pytest.raises(js.StacError, match="sar_schema"):
        js.ingest_stac(jr.TripleStore(), item1())


def test_bad_on_error():
    with pytest.raises(ValueError):
        js.ingest_stac(store(), item1(), on_error="ignore")


@pytest.mark.parametrize("value,expected", [
    ("2026-03-01T23:12:45Z", "2026-03-01T23:12:45Z"),
    ("2026-03-01T23:12:45.000Z", "2026-03-01T23:12:45Z"),
    ("2026-03-01t23:12:45.123456789z", "2026-03-01T23:12:45.123456789Z"),
    ("2026-03-01T00:30:00+05:30", "2026-02-28T19:00:00Z"),
    ("2026-12-31T23:00:00-02:00", "2027-01-01T01:00:00Z"),
])
def test_utc_instant(value, expected):
    assert utc_instant(value, "x", "datetime") == expected


def test_utc_instant_rejects_bad_dates():
    with pytest.raises(js.StacError):
        utc_instant("2026-02-30T00:00:00Z", "x", "datetime")


def test_canonical_geometry_is_key_order_independent():
    g1 = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    g2 = {"coordinates": copy.deepcopy(g1["coordinates"]), "type": "Polygon", "bbox": [0, 0, 1, 1]}
    assert canonical_geometry(g1, "x") == canonical_geometry(g2, "x")
    multi = {"type": "MultiPolygon", "coordinates": [g1["coordinates"]]}
    assert json.loads(canonical_geometry(multi, "x"))["type"] == "MultiPolygon"


def test_parse_item_touches_no_store():
    scene_id, facts = parse_item(item1())
    assert scene_id == ID1 and facts and all(f[5] is None for f in facts)  # a dict has no file
