"""FR-C3: acquisition start/stop as UTC datetimes, and time-window filters to the second."""

import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.times import TimeIndex, own_span, time_filter, time_query, times_of

FIX = Path(__file__).parent / "fixtures"
STAC = FIX / "stac"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"   # 23:12:33.12 to 23:12:58.12 UTC
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"   # datetime only: 2026-03-13T23:12:45Z
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"   # 05:26:23.794457 to 05:26:48.793373
A1, A2, AS = f"{ID1}#acquisition", f"{ID2}#acquisition", f"{PID}#acquisition"
UTC = timezone.utc


def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, STAC)
    js.ingest_safe(kg, FIX / "safe" / f"{PID}.SAFE")
    return kg


def test_spans_are_utc_datetimes():
    kg = store()
    (span,) = times_of(kg, A1)
    assert span.start == datetime(2026, 3, 1, 23, 12, 33, 120000, tzinfo=UTC)
    assert span.end == datetime(2026, 3, 1, 23, 12, 58, 120000, tzinfo=UTC)
    assert span.start.tzinfo is UTC and span.seconds == Decimal(25)
    assert (span.start_text, span.end_text) == ("2026-03-01T23:12:33.12Z", "2026-03-01T23:12:58.12Z")
    (only_datetime,) = times_of(kg, A2)                      # STAC datetime alone: a span of zero length
    assert only_datetime.start == only_datetime.end == datetime(2026, 3, 13, 23, 12, 45, tzinfo=UTC)
    (safe,) = times_of(kg, AS)
    assert safe.start == datetime(2021, 4, 1, 5, 26, 23, 794457, tzinfo=UTC)
    assert safe.seconds == Decimal("24.998916")


def test_products_and_interferograms_take_their_acquisitions_times():
    kg = store()
    assert times_of(kg, ID1) == times_of(kg, A1)
    kg.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="lineage.txt")
    kg.add("IFG", "DERIVED_FROM", ID2, source="lineage.txt")
    assert [s.acquisition for s in times_of(kg, "IFG")] == [A1, A2]
    assert times_of(kg, "sentinel-1a") == []


def test_window_to_the_second():
    kg = store()
    scenes = [A1, A2, AS]
    assert time_filter(kg, scenes, "2026-03-01T23:12:58Z", "2026-03-01T23:13:00Z") == [A1]      # last 0.12 s
    assert time_filter(kg, scenes, "2026-03-01T23:12:59Z", "2026-03-01T23:13:00Z") == []
    assert time_filter(kg, scenes, "2026-03-01T23:12:00Z", "2026-03-01T23:12:33.12Z") == [A1]   # inclusive
    assert time_filter(kg, scenes, "2026-03-01T23:12:00Z", "2026-03-01T23:12:33.119999999Z") == []
    assert time_filter(kg, scenes, "2026-03-01T23:12:33Z", "2026-03-01T23:13:00Z", "within") == [A1]
    assert time_filter(kg, scenes, "2026-03-01T23:12:34Z", "2026-03-01T23:13:00Z", "within") == []


def test_offsets_datetimes_and_dates():
    kg = store()
    scenes = [A1, A2, AS]
    assert time_filter(kg, scenes, "2026-03-02T00:12:00+01:00", "2026-03-02T00:13:00+01:00") == [A1]
    est = timezone(timedelta(hours=-5))
    assert time_filter(kg, scenes, datetime(2026, 3, 1, 18, 0, tzinfo=est), datetime(2026, 3, 1, 19, 0, tzinfo=est)) == [A1]
    assert time_filter(kg, scenes, "2026-03-01", "2026-03-01") == [A1]          # a date is its whole UTC day
    assert time_filter(kg, scenes, "2026-03-02", "2026-03-13") == [A2]
    assert time_filter(kg, scenes, date(2026, 1, 1), date(2026, 6, 30)) == [A1, A2]
    assert time_filter(kg, scenes, end="2025-12-31") == [AS]                     # open start
    assert time_filter(kg, scenes, start="2026-03-10") == [A2]                   # open end


@pytest.mark.parametrize("start,end,match", [
    ("2026-03-01T23:12:00", None, "offset"),
    (datetime(2026, 3, 1), None, "time zone"),
    ("2026-02-30", None, "valid date"),
    ("March 1", None, "RFC 3339"),
    (42, None, "expected"),
    ("2026-03-02", "2026-03-01", "after"),
])
def test_bad_windows(start, end, match):
    with pytest.raises(js.TimeError, match=match):
        time_filter(store(), [A1], start, end)


def test_bad_arguments():
    kg = store()
    with pytest.raises(ValueError, match="op"):
        time_filter(kg, [A1], "2026-01-01", op="during")
    with pytest.raises(ValueError, match="start, an end"):
        time_filter(kg, [A1])


def test_contradicting_times_are_reported():
    kg = store()
    kg.add(A1, "STARTS_AT", "2026-03-01T23:00:00Z", object_type="Instant", source="report.txt")
    with pytest.raises(js.TimeError, match="STARTS_AT is functional"):
        times_of(kg, A1)
    assert "STARTS_AT" in str(kg.conflicts())


def test_interferogram_overlaps_if_any_and_is_within_if_all():
    kg = store()
    kg.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="lineage.txt")
    kg.add("IFG", "DERIVED_FROM", ID2, source="lineage.txt")
    assert time_filter(kg, ["IFG"], "2026-03-01", "2026-03-01") == ["IFG"]
    assert time_filter(kg, ["IFG"], "2026-03-01", "2026-03-01", "within") == []
    assert time_filter(kg, ["IFG"], "2026-03-01", "2026-03-13", "within") == ["IFG"]


def test_query_results():
    kg = store()
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "ON_TRACK", "object": "?track"}]}
    kept = time_query(kg, spec, "2026-01-01", "2026-12-31", var="?scene")
    assert sorted(r.bindings["?scene"] for r in kept.rows) == [A1, A2]
    assert len(time_filter(kg, kg.query(spec), end="2021-12-31", var="scene").rows) == 1


def test_time_and_space_filters_chain():
    kg = store()
    toronto = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
    in_toronto = js.spatial_filter(kg, [A1, A2, AS], toronto)
    assert time_filter(kg, in_toronto, "2026-03-10", "2026-03-31") == [A2]


def test_index():
    kg = store()
    index = TimeIndex(kg)
    assert len(index) == 3
    assert index.acquisitions("2026-01-01", "2026-12-31") == [A1, A2]
    assert index.acquisitions(end="2021-04-01T05:26:30Z") == [AS]
    assert index.acquisitions("2021-04-01T05:26:30Z", "2021-04-01T05:26:40Z", "within") == []
    assert [s.start for s in index.spans("2026-03-13", "2026-03-13")] == [datetime(2026, 3, 13, 23, 12, 45, tzinfo=UTC)]


def test_index_matches_the_filter_on_many_acquisitions():
    rng = random.Random(5)
    base = datetime(2026, 1, 1, tzinfo=UTC)
    items = []
    for i in range(500):
        start = base + timedelta(seconds=rng.uniform(0, 86400 * 30))
        end = start + timedelta(seconds=rng.uniform(0, 3600) if rng.random() < 0.9 else rng.uniform(0, 86400 * 3))
        items.append({"type": "Feature", "id": f"S{i:04d}", "geometry": None, "properties": {
            "datetime": None, "start_datetime": start.isoformat().replace("+00:00", "Z"),
            "end_datetime": end.isoformat().replace("+00:00", "Z")}})
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, items)
    index = TimeIndex(kg)
    every = [f"S{i:04d}#acquisition" for i in range(500)]
    for _ in range(30):
        a = base + timedelta(seconds=rng.uniform(0, 86400 * 30))
        b = a + timedelta(seconds=rng.uniform(1, 86400 * 4))
        for op in ("overlaps", "within"):
            assert sorted(index.acquisitions(a, b, op)) == sorted(time_filter(kg, every, a, b, op)), op


def test_own_span_needs_times():
    assert own_span(store(), "sentinel-1a") is None
