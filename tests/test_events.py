"""FR-D5: event chains: Event facts linked to the products that detected them, with time order
(flood, oil spill, subsidence, ship)."""

import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"     # 2026-03-01, Toronto
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"     # 2026-03-13, Toronto
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"     # 2021-04-01, the Alps
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
ALPS = "POLYGON ((10 46.5, 10.2 46.5, 10.2 46.6, 10 46.6, 10 46.5))"
FLOOD = "Toronto flood March 2026"


def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    js.ingest_safe(kg, FIX / "safe")
    # A first flood map from the 1 March scene, then a change-detection map from the pair (seen 13 March).
    kg.add("FLOODMAP_0301", "DERIVED_FROM", ID1, subject_type="Product", source="flood.log")
    kg.add("FLOODMAP_0313", "DERIVED_FROM", ID1, subject_type="Product", source="flood.log")
    kg.add("FLOODMAP_0313", "DERIVED_FROM", ID2, source="flood.log")
    kg.add("FLOODMAP_0313", "DETECTED", FLOOD, object_type="Flood", source="flood.log")
    kg.add("FLOODMAP_0301", "DETECTED", FLOOD, source="report.txt", chunk_id="report.txt#0",
           valid_from="2026-02-27", valid_to="2026-03-20")
    kg.add(PID, "DETECTED", "Adriatic slick", object_type="OilSpill", source="oil.txt")
    kg.add(ID2, "DETECTED", "Vessel 17", object_type="ShipDetection", source="ships.csv")
    return kg


def test_detections_in_time_order():
    (chain,) = js.event_chains(store(), kind="flood")
    assert chain.event == FLOOD and chain.kind == "Flood"
    assert [d.product for d in chain.detections] == ["FLOODMAP_0301", "FLOODMAP_0313"]
    assert chain.detections[0].seen.start_text == "2026-03-01T23:12:33.12Z"
    assert chain.detections[1].seen.start_text == "2026-03-13T23:12:45Z"         # dated by its newest input
    assert [s.acquisition for s in chain.detections[1].spans] == [f"{ID1}#acquisition", f"{ID2}#acquisition"]
    assert chain.first_seen.isoformat() == "2026-03-01T23:12:33.120000+00:00"
    assert chain.last_seen.isoformat() == "2026-03-13T23:12:45+00:00"


def test_events_ordered_by_first_detection():
    chains = js.event_chains(store())
    assert [c.event for c in chains] == ["Adriatic slick", FLOOD, "Vessel 17"]
    assert [c.kind for c in chains] == ["OilSpill", "Flood", "ShipDetection"]


@pytest.mark.parametrize("kind,event", [
    ("flood", FLOOD), ("Flood", FLOOD), ("oil spill", "Adriatic slick"), ("oil_spill", "Adriatic slick"),
    ("OilSpill", "Adriatic slick"), ("ship", "Vessel 17"), ("ShipDetection", "Vessel 17"),
])
def test_kinds(kind, event):
    assert [c.event for c in js.event_chains(store(), kind=kind)] == [event]


def test_subsidence_and_user_kinds():
    kg = store()
    assert js.event_chains(kg, kind="subsidence") == []
    kg.load_module(jr.SchemaBuilder().cls("Landslide", parent="Event").module("hazards", requires=["sar"]))
    kg.add("FLOODMAP_0313", "DETECTED", "Don Valley slide", object_type="Landslide", source="geo.txt")
    assert [c.event for c in js.event_chains(kg, kind="Landslide")] == ["Don Valley slide"]
    assert len(js.event_chains(kg, kind="Event")) == 4                          # every event kind is an Event
    with pytest.raises(js.EventError, match="not an event kind"):
        js.event_chains(kg, kind="earthquake")
    with pytest.raises(js.EventError, match="not an event kind"):
        js.event_chains(kg, kind="Platform")


def test_aoi_and_window():
    kg = store()
    assert [c.event for c in js.event_chains(kg, aoi=TORONTO)] == [FLOOD, "Vessel 17"]
    assert [c.event for c in js.event_chains(kg, aoi=ALPS)] == ["Adriatic slick"]
    (chain,) = js.event_chains(kg, kind="flood", start="2026-03-10", end="2026-03-31")
    assert [d.product for d in chain.detections] == ["FLOODMAP_0313"]          # the 1 March detection is outside
    assert js.event_chains(kg, kind="flood", end="2026-02-28") == []
    js.add_aoi(kg, "toronto", TORONTO)
    assert [c.event for c in js.event_chains(kg, aoi="toronto", kind="ship")] == ["Vessel 17"]


def test_event_geometry_is_the_fallback_place():
    kg = store()
    kg.add("REPORT_MAP", "DETECTED", "Lake Ontario slick", subject_type="Product", object_type="OilSpill",
           source="oil.txt")                                                    # a product with no footprint
    js.add_aoi(kg, "lake-ontario-slick-area", TORONTO)
    assert "Lake Ontario slick" not in [c.event for c in js.event_chains(kg, aoi=TORONTO)]
    kg.add("Lake Ontario slick", "HAS_GEOMETRY", js.aoi(TORONTO).text, object_type="Geometry", source="oil.txt")
    chain = next(c for c in js.event_chains(kg, aoi=TORONTO) if c.event == "Lake Ontario slick")
    assert chain.detections[0].seen is None and chain.first_seen is None


def test_detections_without_time_sort_last():
    kg = store()
    kg.add("SKETCH", "DETECTED", FLOOD, subject_type="Product", source="volunteer.txt")
    (chain,) = js.event_chains(kg, kind="flood")
    assert [d.product for d in chain.detections] == ["FLOODMAP_0301", "FLOODMAP_0313", "SKETCH"]
    assert chain.detections[-1].spans == () and chain.last_seen.day == 13
    assert js.event_chains(kg, kind="flood", start="2026-01-01")[0].detections[-1].product == "FLOODMAP_0313"


def test_stated_dates_and_citations():
    (chain,) = js.event_chains(store(), kind="flood")
    assert (chain.stated_from, chain.stated_to) == ("2026-02-27", "2026-03-20")
    text = chain.to_context()
    assert text.splitlines()[0] == f"EVENT {FLOOD} (Flood), stated 2026-02-27 to 2026-03-20:"
    assert f"1. 2026-03-01T23:12:33.12Z: FLOODMAP_0301 DETECTED {FLOOD} [report.txt#0]" in text
    assert f"2. 2026-03-13T23:12:45Z: FLOODMAP_0313 DETECTED {FLOOD} [flood.log]" in text


def test_events_nobody_detected_are_not_chains():
    kg = store()
    kg.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="x")
    kg.add("Ice jam", "DESCRIBED_IN", "News", subject_type="Flood", object_type="Publication", source="news.txt")
    assert "Ice jam" not in [c.event for c in js.event_chains(kg)]


def test_from_text_extraction():
    class FakeLLM:
        def complete(self, prompt):
            return json.dumps({"triples": [{"subject": "FLOODMAP_0301", "subject_type": "Product",
                                            "predicate": "DETECTED", "object": "Toronto flood March 2026",
                                            "object_type": "Flood", "confidence": 0.9,
                                            "valid_from": "2026-02-28"}]})

    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add("FLOODMAP_0301", "DERIVED_FROM", ID1, subject_type="Product", source="flood.log")
    js.ingest_text(kg, {"report.txt": "..."}, FakeLLM(), kind="report")
    (chain,) = js.event_chains(kg, kind="flood")
    assert chain.stated_from == "2026-02-28" and chain.detections[0].seen is not None


def test_bad_arguments():
    kg = store()
    with pytest.raises(js.EventError, match="spatial"):
        js.event_chains(kg, spatial="near")
    with pytest.raises(js.EventError, match="timing"):
        js.event_chains(kg, timing="during")
    with pytest.raises(js.EventError, match="no geometry"):
        js.event_chains(kg, aoi="sentinel-1a")
    with pytest.raises(js.TimeError):
        js.event_chains(kg, start="2026-03-01T00:00:00")
    with pytest.raises(js.EventError, match="sar_schema"):
        js.event_chains(jr.TripleStore())
