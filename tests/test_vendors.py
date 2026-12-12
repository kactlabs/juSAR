"""FR-B7: commercial and new-mission metadata (Capella, ICEYE, Umbra, NISAR).

Every fixture is real, unchanged metadata:
- Capella Open Data STAC Items (Capella Space, CC BY 4.0)
- ICEYE SAR Open Data STAC Items (ICEYE, CC BY 4.0)
- Umbra Open SAR Data STAC Items (Umbra Lab Inc, CC BY 4.0)
- NISAR granule metadata (UMM-G) from NASA CMR (NASA/JPL, ASF DAAC)
"""

import copy
import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.ontology import MODE_ALIASES, MappingError, mode_class

FIX = Path(__file__).parent / "fixtures"
VENDORS = FIX / "vendors"
NISAR = FIX / "nisar"
QPDH = "NISAR_L1_PR_RSLC_010_164_D_076_2005_QPDH_A_20260120T140558_20260120T140633_X05010_N_F_J_001"


def store():
    return jr.TripleStore(schema=js.sar_schema())


def objects(kg, s, p):
    return sorted(t[2] for t in kg.find(s, p, inferred=False))


def items(vendor):
    return {json.loads(f.read_text())["id"]: f for f in sorted((VENDORS / vendor).glob("*.json"))}


@pytest.mark.parametrize("vendor,count", [("capella", 3), ("iceye", 3), ("umbra", 2)])
def test_vendor_stac_items_ingest_with_the_stac_reader(vendor, count):
    kg = store()
    report = js.ingest_stac(kg, VENDORS / vendor)
    assert len(report.items) == count and report.skipped == ()
    for item_id in report.items:
        acq = f"{item_id}#acquisition"
        assert objects(kg, acq, "IN_BAND") == ["X-band"]
        assert len(objects(kg, acq, "IN_MODE")) == 1
        assert objects(kg, acq, "COVERS") == [f"{item_id}#footprint"]
        assert objects(kg, acq, "STARTS_AT") and objects(kg, acq, "ENDS_AT")


def test_capella_modes_and_names():
    kg = store()
    js.ingest_stac(kg, VENDORS / "capella")
    modes = {item_id.split("_")[2]: objects(kg, f"{item_id}#acquisition", "IN_MODE")[0] for item_id in items("capella")}
    assert modes == {"SM": "Stripmap", "SP": "Spotlight", "SS": "SlidingSpotlight"}
    assert kg.schema.is_a("SlidingSpotlight", "Spotlight")
    assert objects(kg, "capella-13", "PART_OF") == ["capella"]
    for item_id in items("capella"):
        assert objects(kg, item_id, "HAS_PRODUCT_TYPE") == ["SLC"]


def test_iceye_scan_is_scansar_and_names_are_lower_case():
    kg = store()
    js.ingest_stac(kg, VENDORS / "iceye")
    modes = {item_id.rsplit("_", 1)[1]: objects(kg, f"{item_id}#acquisition", "IN_MODE")[0] for item_id in items("iceye")}
    assert modes == {"SLED": "Spotlight", "SC": "ScanSAR", "SM": "Stripmap"}
    assert objects(kg, "iceye-x31", "PART_OF") == ["iceye"]      # STAC gives "ICEYE-X31" and "ICEYE"
    assert "ICEYE-X31" not in kg.entities()
    for item_id in items("iceye"):
        assert objects(kg, item_id, "HAS_PRODUCT_TYPE") == []      # ICEYE Items carry several products as assets


def test_umbra_gec_and_upper_case_mode():
    kg = store()
    js.ingest_stac(kg, VENDORS / "umbra")
    for item_id in items("umbra"):
        assert objects(kg, f"{item_id}#acquisition", "IN_MODE") == ["Spotlight"]   # STAC gives "SPOTLIGHT"
        assert objects(kg, item_id, "HAS_PRODUCT_TYPE") == ["GEC"]
    assert {t[0] for t in kg.find(predicate="PART_OF")} <= {"umbra-05", "umbra-07", "umbra-08", "umbra-09", "umbra-10"}


def test_vendor_product_types_sit_under_the_right_parents():
    s = js.sar_schema()
    assert s.is_a("SICD", "SLC") and s.is_a("RSLC", "SLC") and s.is_a("GSLC", "SLC")
    assert s.is_a("GEO", "GTC") and s.is_a("GEC", "ProductType") and s.is_a("GCOV", "ProductType")
    assert not s.is_a("GEC", "SLC")


def test_unknown_vendor_values_are_still_rejected():
    item = json.loads(next(iter(items("capella").values())).read_text())
    for field, value, match in (("sar:instrument_mode", "dwell", "dwell"), ("sar:product_type", "CSI", "CSI")):
        bad = copy.deepcopy(item)
        bad["properties"][field] = value
        with pytest.raises(js.StacError, match=match):
            js.ingest_stac(store(), bad)


def test_mode_aliases():
    assert mode_class("spotlight") == mode_class("SPOTLIGHT") == "Spotlight"
    assert mode_class("iw") == "IW" and mode_class("Stripmap") == "Stripmap"
    for alias, cls in MODE_ALIASES.items():
        assert mode_class(alias) == cls and cls in js.sar_schema().classes
    with pytest.raises(MappingError, match="dwell"):
        mode_class("dwell")


def test_nisar_granules():
    kg = store()
    report = js.ingest_nisar(kg, NISAR)
    assert len(report.scenes) == 4 and report.skipped == ()
    acq = f"{QPDH}#acquisition"
    assert objects(kg, acq, "ACQUIRED_BY") == ["nisar"]
    assert objects(kg, acq, "IN_BAND") == ["L-band"]                         # from the L-SAR instrument
    assert objects(kg, acq, "HAS_POLARIZATION") == ["HH", "HV", "VH", "VV"]  # frequencies A and B
    assert objects(kg, acq, "HAS_ORBIT_STATE") == ["descending"]
    assert objects(kg, acq, "ON_TRACK") == ["nisar/track/164"]
    assert objects(kg, acq, "ON_ORBIT") == ["nisar/orbit/2512"]
    assert objects(kg, acq, "STARTS_AT") == ["2026-01-20T14:05:58Z"]
    assert objects(kg, acq, "ENDS_AT") == ["2026-01-20T14:06:33.999342Z"]
    assert objects(kg, acq, "IN_MODE") == []                                 # NISAR metadata names no mode
    assert objects(kg, QPDH, "HAS_PRODUCT_TYPE") == ["RSLC"]
    types = sorted(objects(kg, s, "HAS_PRODUCT_TYPE")[0] for s in report.scenes)
    assert types == ["GCOV", "GSLC", "RSLC", "RSLC"]
    geom = json.loads(objects(kg, f"{QPDH}#footprint", "HAS_GEOMETRY")[0])
    assert geom["type"] == "Polygon" and geom["coordinates"][0][0] == [67.48803, 26.20593]   # lon, lat


def test_nisar_provenance_and_inputs():
    kg = store()
    js.ingest_nisar(kg, NISAR / f"{QPDH}.json")
    (rec,) = kg.provenance(f"{QPDH}#acquisition", "IN_BAND", "L-band")
    assert rec.source == QPDH and rec.confidence == 1.0
    assert js.source_file(rec) == str(NISAR / f"{QPDH}.json")
    record = json.loads((NISAR / f"{QPDH}.json").read_text())
    assert js.ingest_nisar(store(), record).scenes == (QPDH,)                  # a CMR item
    assert js.ingest_nisar(store(), record["umm"]).scenes == (QPDH,)           # a bare UMM-G record
    assert js.ingest_nisar(store(), {"hits": 1, "items": [record]}).scenes == (QPDH,)   # a CMR search response
    assert js.readers.get("nisar") is js.readers.NisarReader


def test_nisar_pair_products_are_rejected():
    with pytest.raises(js.NisarError, match="pair product"):
        js.ingest_nisar(store(), FIX / "nisar_pairs")


def bad(change):
    record = json.loads((NISAR / f"{QPDH}.json").read_text())
    change(record["umm"])
    return record


def attr(umm, name, values):
    for a in umm["AdditionalAttributes"]:
        if a["Name"] == name:
            a["Values"] = values


@pytest.mark.parametrize("change,match", [
    (lambda u: u.pop("GranuleUR"), "GranuleUR"),
    (lambda u: u["MetadataSpecification"].update(Name="ECHO10"), "UMM-G"),
    (lambda u: u["CollectionReference"].update(ShortName="ALOS2_L1"), "not a NISAR"),
    (lambda u: u["Platforms"][0].update(ShortName="ALOS-2"), "NISAR platform"),
    (lambda u: u["Platforms"][0]["Instruments"][0].update(ShortName="X-SAR"), "instrument"),
    (lambda u: attr(u, "PRODUCT_TYPE", ["RIFG"]), "pair product"),
    (lambda u: attr(u, "PRODUCT_TYPE", ["L3SM"]), "product type 'L3SM'"),
    (lambda u: attr(u, "FREQUENCY_A_POLARIZATION", ["XX"]), "polarization 'XX'"),
    (lambda u: attr(u, "ASCENDING_DESCENDING", ["SIDEWAYS"]), "orbit state"),
    (lambda u: attr(u, "TRACK_NUMBER", ["17x"]), "TRACK_NUMBER"),
    (lambda u: u["OrbitCalculatedSpatialDomains"].append({"OrbitNumber": 9}), "several orbits"),
    (lambda u: u["TemporalExtent"]["RangeDateTime"].pop("BeginningDateTime"), "BeginningDateTime"),
    (lambda u: u["TemporalExtent"]["RangeDateTime"].update(EndingDateTime="2026-01-20T14:00:00Z"), "after"),
    (lambda u: u["SpatialExtent"]["HorizontalSpatialDomain"]["Geometry"]["GPolygons"][0]["Boundary"]
     ["Points"][0].update(Longitude=200), "WGS84"),
])
def test_invalid_nisar_records_raise(change, match):
    kg = store()
    with pytest.raises(js.NisarError, match=match):
        js.ingest_nisar(kg, bad(change))
    assert len(kg) == 0


def test_text_facts_join_vendor_platforms():
    kg = store()
    js.ingest_stac(kg, VENDORS / "iceye")
    kg.add("iceye-x31", "OPERATED_BY", "ICEYE Oy", object_type="Organization", source="handbook.txt")
    assert objects(kg, "iceye-x31", "OPERATED_BY") == ["ICEYE Oy"]
    assert kg.type_of("iceye-x31") == "Platform"
