"""FR-D4: revisit(aoi): time gaps between acquisitions per track."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import juuri as jr

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"
AOI = {"type": "Polygon", "coordinates": [[[-79.6, 43.6], [-79.4, 43.6], [-79.4, 43.8], [-79.6, 43.8], [-79.6, 43.6]]]}
T0 = datetime(2026, 1, 1, 5, 30, 0, tzinfo=timezone.utc)


def item(scene, when, track=33, mode="IW", orbit="ascending", platform="sentinel-1a"):
    props = {"datetime": when.isoformat().replace("+00:00", "Z"), "sar:instrument_mode": mode,
             "sat:orbit_state": orbit}
    if track is not None:
        props.update({"platform": platform, "constellation": "sentinel-1", "sat:relative_orbit": track})
    return {"type": "Feature", "id": scene, "properties": props,
            "geometry": {"type": "Polygon", "coordinates": [[[-80, 43], [-79, 43], [-79, 44], [-80, 44], [-80, 43]]]}}


def store(*items):
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, list(items))
    return kg


def test_fixture_track():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    result = js.revisit(kg, TORONTO)
    assert list(result.tracks) == ["sentinel-1/track/33"]
    series = result.tracks["sentinel-1/track/33"]
    assert [v.acquisitions for v in series.visits] == [(f"{ID1}#acquisition",), (f"{ID2}#acquisition",)]
    (gap,) = series.gaps
    assert gap.days == 12 and gap.seconds == Decimal(12 * 86400) + Decimal("11.88")
    assert series.min_days == series.max_days == 12 and series.median_days == series.mean_days == 12
    assert result.overall.gaps[0].days == 12 and result.untracked == () and result.untimed == ()


def test_irregular_gaps_and_statistics():
    days = [0, 12, 36, 48, 84]                                    # gaps 12, 24, 12, 36
    kg = store(*[item(f"S{d}", T0 + timedelta(days=d)) for d in days])
    series = js.revisit(kg, AOI).tracks["sentinel-1/track/33"]
    assert [g.days for g in series.gaps] == [12, 24, 12, 36]
    assert series.min_days == 12 and series.max_days == 36
    assert series.median_days == 18 and series.mean_days == 21


def test_slices_of_one_pass_are_one_visit():
    kg = store(item("A1", T0), item("A2", T0 + timedelta(seconds=25)),        # two slices of one pass
               item("B1", T0 + timedelta(days=12)))
    series = js.revisit(kg, AOI).tracks["sentinel-1/track/33"]
    assert [v.acquisitions for v in series.visits] == [("A1#acquisition", "A2#acquisition"), ("B1#acquisition",)]
    assert [g.days for g in series.gaps] == [12]
    assert series.visits[0].date == date(2026, 1, 1)


def test_tracks_and_overall():
    kg = store(*[item(f"A{i}", T0 + timedelta(days=12 * i)) for i in range(4)],
               *[item(f"D{i}", T0 + timedelta(days=12 * i + 6, hours=12), track=40, orbit="descending")
                 for i in range(3)])
    result = js.revisit(kg, AOI)
    assert sorted(result.tracks) == ["sentinel-1/track/33", "sentinel-1/track/40"]
    assert [g.days for g in result.tracks["sentinel-1/track/40"].gaps] == [12, 12]
    assert [g.days for g in result.overall.gaps] == [6, 6, 6, 6, 6, 6]       # any pass: every 6 days
    assert result.overall.max_days == 6 and result.overall.track is None
    assert len(result.overall.visits) == 7
    assert list(js.revisit(kg, AOI, orbit="descending").tracks) == ["sentinel-1/track/40"]


def test_untracked_scenes_count_only_overall():
    kg = store(item("I0", T0, track=None), item("I1", T0 + timedelta(days=1, hours=2), track=None),
               item("A0", T0 + timedelta(days=3)))
    result = js.revisit(kg, AOI)
    assert result.untracked == ("I0#acquisition", "I1#acquisition")
    assert list(result.tracks) == ["sentinel-1/track/33"] and result.tracks["sentinel-1/track/33"].gaps == ()
    assert [g.days for g in result.overall.gaps] == [1, 2]
    assert result.overall.gaps[0].seconds == Decimal(86400 + 7200)
    assert result.overall.min_seconds == Decimal(86400 + 7200)
    assert result.overall.median_seconds == Decimal(93600 + 165600) / 2      # gaps of 26 h and 1 d 22 h
    assert str(result.overall.median_days) == "1.5"


def test_several_visits_a_day():
    kg = store(*[item(f"I{h}", T0 + timedelta(hours=h), track=None) for h in (0, 3, 9, 21)])
    overall = js.revisit(kg, AOI).overall
    assert [g.days for g in overall.gaps] == [0, 0, 1]                      # 21 h after 05:30 is the next date
    assert [g.seconds for g in overall.gaps] == [Decimal(3 * 3600), Decimal(6 * 3600), Decimal(12 * 3600)]
    assert overall.median_seconds == 6 * 3600 and overall.mean_seconds == 7 * 3600
    assert overall.min_seconds == 3 * 3600 and overall.max_seconds == 12 * 3600


def test_window_and_filters_pass_through():
    kg = store(*[item(f"S{i}", T0 + timedelta(days=12 * i)) for i in range(6)],
               item("EW0", T0 + timedelta(days=3), mode="EW"))
    series = js.revisit(kg, AOI, "2026-01-13", "2026-02-28", mode="IW").tracks["sentinel-1/track/33"]
    assert [v.acquisitions[0] for v in series.visits] == ["S1#acquisition", "S2#acquisition", "S3#acquisition",
                                                          "S4#acquisition"]
    assert len(js.revisit(kg, AOI, index=js.CoverageIndex(kg)).overall.visits) == 7


def test_one_visit_and_nothing():
    kg = store(item("S0", T0))
    series = js.revisit(kg, AOI).tracks["sentinel-1/track/33"]
    assert len(series.visits) == 1 and series.gaps == ()
    assert series.min_days is None and series.median_days is None and series.mean_days is None
    far = "POLYGON ((10 10, 11 10, 11 11, 10 11, 10 10))"
    empty = js.revisit(kg, far)
    assert empty.tracks == {} and empty.overall.visits == () and empty.overall.gaps == ()


def test_scenes_without_time_are_listed():
    kg = store(item("S0", T0), item("S1", T0 + timedelta(days=12)))
    kg.add("S1#acquisition", "STARTS_AT", "2026-01-13T06:00:00Z", object_type="Instant", source="bad.txt")
    result = js.revisit(kg, AOI)
    assert result.untimed == ("S1#acquisition",)                           # its start is after its ACQUIRED_AT
    assert [v.acquisitions for v in result.tracks["sentinel-1/track/33"].visits] == [("S0#acquisition",)]
