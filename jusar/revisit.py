"""Revisit: time gaps between acquisitions over an AOI, per track (FR-D4).

    result = js.revisit(kg, aoi, "2026-01-01", "2026-12-31", mode="IW")
    result.tracks["sentinel-1/track/33"].median_days     # 12
    result.overall.max_days                             # longest wait for any pass

A visit is one pass over the AOI: the acquisitions on one track with the same
UTC start date. A pass stored as several slices, seconds apart, is one visit,
not several with gaps of a few seconds between them. Gaps are between
consecutive visits:
  days      the days between the visits' UTC dates, as insar_pairs() counts them,
            so a Sentinel-1 12-day repeat is 12
  seconds   the exact time between the visits' first start times

tracks holds one series per track. overall merges every track, so it is the
revisit of the AOI by any pass. Acquisitions with no track recorded (ICEYE and
Umbra STAC give none) are only in overall, each as its own visit; they are
also listed in `untracked`. Acquisitions with no time are left out and listed
in `untimed`.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple, Union

from juuri import TripleStore

from .coverage import Choice, CoverageIndex, Scene, coverage
from .geo import AreaLike
from .times import Moment


@dataclass(frozen=True)
class Visit:
    """One pass over the AOI. track: None for an acquisition with no track recorded."""

    track: Optional[str]
    date: date
    scenes: Tuple[Scene, ...]

    @property
    def start_seconds(self) -> Decimal:
        return self.scenes[0].span.start_seconds

    @property
    def acquisitions(self) -> Tuple[str, ...]:
        return tuple(s.acquisition for s in self.scenes)


@dataclass(frozen=True)
class Gap:
    """The time between two consecutive visits."""

    before: Visit
    after: Visit
    days: int
    seconds: Decimal


@dataclass(frozen=True)
class Series:
    """The visits of one track (or of every track, for `overall`), sorted by time, and the gaps between them.

    The *_days statistics are over gap.days, the *_seconds ones over the exact gap.seconds (use them when an
    AOI is seen several times a day). All are None when there is no gap (fewer than two visits). Medians
    and means are exact Decimals.
    """

    track: Optional[str]
    visits: Tuple[Visit, ...]
    gaps: Tuple[Gap, ...]

    def _days(self) -> List[Decimal]:
        return [Decimal(g.days) for g in self.gaps]

    def _seconds(self) -> List[Decimal]:
        return [g.seconds for g in self.gaps]

    @property
    def min_days(self) -> Optional[int]:
        return min(g.days for g in self.gaps) if self.gaps else None

    @property
    def max_days(self) -> Optional[int]:
        return max(g.days for g in self.gaps) if self.gaps else None

    @property
    def median_days(self) -> Optional[Decimal]:
        return _median(self._days())

    @property
    def mean_days(self) -> Optional[Decimal]:
        return _mean(self._days())

    @property
    def min_seconds(self) -> Optional[Decimal]:
        return min(self._seconds()) if self.gaps else None

    @property
    def max_seconds(self) -> Optional[Decimal]:
        return max(self._seconds()) if self.gaps else None

    @property
    def median_seconds(self) -> Optional[Decimal]:
        return _median(self._seconds())

    @property
    def mean_seconds(self) -> Optional[Decimal]:
        return _mean(self._seconds())


def _median(values: List[Decimal]) -> Optional[Decimal]:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _mean(values: List[Decimal]) -> Optional[Decimal]:
    return sum(values) / len(values) if values else None


@dataclass(frozen=True)
class Revisit:
    """The result of revisit()."""

    tracks: Dict[str, Series]
    overall: Series
    untracked: Tuple[str, ...]
    untimed: Tuple[str, ...]


def _series(track: Optional[str], visits: List[Visit]) -> Series:
    visits = sorted(visits, key=lambda v: (v.start_seconds, v.track or "", v.acquisitions))
    gaps = tuple(Gap(a, b, (b.date - a.date).days, b.start_seconds - a.start_seconds)
                 for a, b in zip(visits, visits[1:]))
    return Series(track, tuple(visits), gaps)


def revisit(kg: TripleStore, aoi: Union[AreaLike, str], start: Optional[Moment] = None,
            end: Optional[Moment] = None, mode: Choice = None, band: Choice = None, polarization: Choice = None,
            orbit: Choice = None, index: Optional[CoverageIndex] = None) -> Revisit:
    """Revisit of `aoi`: the visits per track and the gaps between them, over the acquisitions coverage() finds.

    start / end / mode / band / polarization / orbit narrow the acquisitions, as in coverage().
    index: a CoverageIndex of `kg` to reuse.
    """
    scenes = coverage(kg, aoi, start, end, mode, band, polarization, orbit, index=index)
    untimed = tuple(s.acquisition for s in scenes if s.span is None)
    timed = [s for s in scenes if s.span is not None]

    passes: Dict[Tuple[str, date], List[Scene]] = {}
    loose: List[Visit] = []
    for scene in timed:
        day = scene.span.start.date()
        if not scene.tracks:
            loose.append(Visit(None, day, (scene,)))
            continue
        # A scene that states several tracks (a conflict, see jusar.conflicts()) counts on each of them.
        for track in scene.tracks:
            passes.setdefault((track, day), []).append(scene)

    by_track: Dict[str, List[Visit]] = {}
    for (track, day), members in passes.items():
        members.sort(key=lambda s: (s.span.start_seconds, s.acquisition))
        by_track.setdefault(track, []).append(Visit(track, day, tuple(members)))
    tracks = {track: _series(track, visits) for track, visits in sorted(by_track.items())}
    overall = _series(None, [v for visits in by_track.values() for v in visits] + loose)
    return Revisit(tracks, overall, tuple(v.scenes[0].acquisition for v in loose), untimed)
