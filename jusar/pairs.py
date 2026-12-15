"""InSAR pair candidates (FR-D2).

    pairs = js.insar_pairs(kg, aoi, max_temporal_days=24, max_perp_baseline_m=150)

A candidate pair is two acquisitions over the AOI (found by coverage()) that:

- share track and mode, the FR-A4 rule (insar_pair_problems() returns [] for every pair);
- have footprints that intersect each other;
- are at least 1 and at most max_temporal_days days apart.

Temporal baseline. temporal_days is the number of days between the two UTC
acquisition dates, as InSAR tools count it: a Sentinel-1 12-day repeat is 12
even though the passes are a few seconds more than 12 days apart. The exact
gap is in temporal_seconds. Same-date scenes on one track are neighbouring
slices of one pass, not a repeat, so a pair needs at least 1 day.

Perpendicular baseline. It belongs to a pair, so it is read from the products
DERIVED_FROM both acquisitions (an interferogram, say) that state
PERPENDICULAR_BASELINE. With max_perp_baseline_m, a stated baseline must not
exceed it in magnitude (the sign is the side, not the size); a pair with no
stated baseline is kept, with baselines == (). Nothing is estimated from orbits.
"""

from dataclasses import dataclass
from datetime import timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple, Union

from juuri import TripleStore

from .coverage import Choice, CoverageIndex, Scene, coverage
from .geo import Area, AreaLike, footprint_of
from .quantities import Quantity, value_of
from .spatial import intersects
from .times import Moment

SECONDS_PER_DAY = Decimal(86400)


class PairError(ValueError):
    """A pair search that cannot run as asked."""


@dataclass(frozen=True)
class Pair:
    """One InSAR pair candidate.

    reference / secondary: the earlier and the later acquisition, as coverage() Scenes.
    track, mode: what they share.
    temporal_days: days between their UTC acquisition dates. temporal_seconds: the exact gap.
    baselines: (product, perpendicular baseline) for each product made from both that states one, sorted;
        empty if none does.
    """

    reference: Scene
    secondary: Scene
    track: str
    mode: str
    temporal_days: int
    temporal_seconds: Decimal
    baselines: Tuple[Tuple[str, Quantity], ...]


@dataclass(frozen=True)
class Pairs:
    """The result of insar_pairs(): the pairs, sorted by reference then secondary start time,
    and the scenes over the AOI that could not be paired at all, with the reason."""

    pairs: Tuple[Pair, ...]
    unpaired: Dict[str, str]

    def __iter__(self) -> Iterator[Pair]:
        return iter(self.pairs)

    def __len__(self) -> int:
        return len(self.pairs)

    def __getitem__(self, i: int) -> Pair:
        return self.pairs[i]


def _number(value: Any, what: str) -> Decimal:
    if isinstance(value, bool):
        raise PairError(f"{what} must be a number, got {value!r}")
    try:
        number = value if isinstance(value, Decimal) else Decimal(repr(value) if isinstance(value, float) else value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise PairError(f"{what} must be a number, got {value!r}") from exc
    if not number.is_finite() or number < 0:
        raise PairError(f"{what} must be a number >= 0, got {value!r}")
    return number


def _magnitude(q: Quantity) -> Decimal:
    return max(abs(q.low), abs(q.high))


def insar_pairs(kg: TripleStore, aoi: Union[AreaLike, str], max_temporal_days: Any,
                max_perp_baseline_m: Any = None, start: Optional[Moment] = None, end: Optional[Moment] = None,
                mode: Choice = None, band: Choice = None, polarization: Choice = None, orbit: Choice = None,
                index: Optional[CoverageIndex] = None) -> Pairs:
    """InSAR pair candidates over `aoi`: same track and mode, overlapping footprints, 1 to max_temporal_days apart.

    start / end / mode / band / polarization / orbit narrow the scenes first, as in coverage(); for example
    polarization="VV" keeps pairs that can be formed in VV. index: a CoverageIndex of `kg` to reuse.
    """
    max_days = _number(max_temporal_days, "max_temporal_days")
    max_bperp = None if max_perp_baseline_m is None else _number(max_perp_baseline_m, "max_perp_baseline_m")
    scenes = coverage(kg, aoi, start, end, mode, band, polarization, orbit, index=index)

    unpaired: Dict[str, str] = {}
    groups: Dict[Tuple[Tuple[str, ...], Tuple[str, ...]], List[Scene]] = {}
    for scene in scenes:
        if not scene.tracks:
            unpaired[scene.acquisition] = "no track recorded"
        elif not scene.modes:
            unpaired[scene.acquisition] = "no mode recorded"
        elif scene.span is None:
            unpaired[scene.acquisition] = "no acquisition time (or contradicting times)"
        else:
            groups.setdefault((scene.tracks, scene.modes), []).append(scene)

    footprints: Dict[str, Optional[Area]] = {}
    derived: Dict[str, Set[str]] = {}

    def footprint(acq: str) -> Optional[Area]:
        if acq not in footprints:
            footprints[acq] = footprint_of(kg, acq)
        return footprints[acq]

    def products(acq: str) -> Set[str]:
        if acq not in derived:
            derived[acq] = {s for s, _, _ in kg.find(predicate="DERIVED_FROM", obj=acq, inferred=False)}
        return derived[acq]

    pairs: List[Pair] = []
    for (tracks, modes), members in groups.items():
        if len(tracks) > 1 or len(modes) > 1:
            for s in members:
                unpaired[s.acquisition] = f"contradicting tracks {list(tracks)} or modes {list(modes)}; " \
                                          "see jusar.conflicts()"
            continue
        members.sort(key=lambda s: (s.span.start_seconds, s.acquisition))
        for i, ref in enumerate(members):
            ref_date = ref.span.start.astimezone(timezone.utc).date()
            for sec in members[i + 1:]:
                days = (sec.span.start.astimezone(timezone.utc).date() - ref_date).days
                if days > max_days:
                    break                      # sorted by time: every later scene is further away
                if days < 1:
                    continue
                a, b = footprint(ref.acquisition), footprint(sec.acquisition)
                if a is None or b is None or not intersects(a, b):
                    continue
                baselines = []
                for product in sorted(products(ref.acquisition) & products(sec.acquisition)):
                    q = value_of(kg, product, "PERPENDICULAR_BASELINE")
                    if q is not None:
                        baselines.append((product, q))
                if max_bperp is not None and any(_magnitude(q) > max_bperp for _, q in baselines):
                    continue
                pairs.append(Pair(ref, sec, tracks[0], modes[0], days,
                                  sec.span.start_seconds - ref.span.start_seconds, tuple(baselines)))
    pairs.sort(key=lambda p: (p.reference.span.start_seconds, p.secondary.span.start_seconds,
                              p.reference.acquisition, p.secondary.acquisition))
    return Pairs(tuple(pairs), unpaired)
