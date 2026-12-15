"""Acquisition start and stop as UTC datetimes, and time-window filters to the second (FR-C3).

Readers store times as Instant entities named by their exact UTC time
("2026-03-01T23:12:33.12Z") via STARTS_AT, ENDS_AT and ACQUIRED_AT. An
acquisition's span runs from STARTS_AT (else ACQUIRED_AT) to ENDS_AT (else
ACQUIRED_AT); a product's spans are those of the acquisitions it is
DERIVED_FROM.

Comparisons are exact to any number of fractional-second digits. Window
bounds are inclusive:
  overlaps   some part of the span is in the window
  within     the whole span is in the window
An entity with several spans (an interferogram from two acquisitions)
overlaps if any span does, and is within if all are.

Juuri's own valid_from / valid_to are dates only (gap 3), so these times
live in juSAR until Juuri has datetimes.
"""

import calendar
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from juuri import QueryResult, TripleStore

from .readers.values import instant_key
from .results import Results, filter_results

OPS: Tuple[str, ...] = ("overlaps", "within")
TIME_RELATIONS: Tuple[str, ...] = ("STARTS_AT", "ENDS_AT", "ACQUIRED_AT")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INF = Decimal("Infinity")

Moment = Union[str, datetime, date]


class TimeError(ValueError):
    """A time that cannot be read, or contradicting times on one acquisition."""

    def __init__(self, where: str, reason: str) -> None:
        self.where, self.reason = where, reason
        super().__init__(f"{where}: {reason}")


def _seconds(value: str, where: str, field: str) -> Decimal:
    """Exact seconds since 1970-01-01T00:00:00Z of an RFC 3339 time with an offset."""
    base, fraction = instant_key(value, where, field, TimeError)
    return Decimal(calendar.timegm(base.utctimetuple())) + fraction


def _datetime(seconds: Decimal) -> datetime:
    """An aware UTC datetime; digits beyond microseconds are cut off (Python's datetime precision)."""
    whole = int(seconds.to_integral_value(rounding="ROUND_FLOOR"))
    micro = int(((seconds - whole) * 1_000_000).to_integral_value(rounding="ROUND_FLOOR"))
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=whole, microseconds=micro)


def _bound(value: Optional[Moment], end: bool, field: str) -> Tuple[Decimal, bool]:
    """(seconds, inclusive). A date is its whole UTC day: as an end bound, up to but not including the next midnight."""
    if value is None:
        return (_INF if end else -_INF), True
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise TimeError(field, f"datetime {value!r} has no time zone; give an aware datetime (e.g. UTC)")
        utc = value.astimezone(timezone.utc)
        return Decimal(calendar.timegm(utc.utctimetuple())) + Decimal(utc.microsecond) / 1_000_000, True
    if isinstance(value, date):
        day = value
    elif isinstance(value, str) and _DATE.match(value.strip()):
        try:
            day = date.fromisoformat(value.strip())
        except ValueError as exc:
            raise TimeError(field, f"{value!r} is not a valid date ({exc})") from exc
    elif isinstance(value, str):
        return _seconds(value.strip(), field, field), True
    else:
        raise TimeError(field, f"expected an RFC 3339 time, a date or a datetime, got {value!r}")
    midnight = Decimal(calendar.timegm(day.timetuple()))
    return (midnight + 86400, False) if end else (midnight, True)


@dataclass(frozen=True)
class Span:
    """When one acquisition took place. Make one with Span.of().

    acquisition: the entity the times belong to.
    start_text / end_text: the exact UTC times as stored (Instant entity names).
    start_seconds / end_seconds: the same as exact seconds since 1970-01-01T00:00:00Z.
    start / end: the same as aware UTC datetimes (cut to microseconds).
    """

    acquisition: str
    start_text: str
    end_text: str
    start_seconds: Decimal
    end_seconds: Decimal

    @classmethod
    def of(cls, acquisition: str, start_text: str, end_text: str) -> "Span":
        return cls(acquisition, start_text, end_text, _seconds(start_text, acquisition, "start"),
                   _seconds(end_text, acquisition, "end"))

    @property
    def start(self) -> datetime:
        return _datetime(self.start_seconds)

    @property
    def end(self) -> datetime:
        return _datetime(self.end_seconds)

    @property
    def seconds(self) -> Decimal:
        """The duration in seconds, exact."""
        return self.end_seconds - self.start_seconds


def _one(kg: TripleStore, entity: str, relation: str) -> Optional[str]:
    values = sorted({t[2] for t in kg.find(entity, relation, inferred=False)})
    instants = {instant_key(v, entity, relation, TimeError): v for v in values}   # one instant in two time zones
    if len(instants) > 1:
        raise TimeError(entity, f"has {len(instants)} {relation} times {values}; {relation} is functional, "
                                "see jusar.conflicts()")
    return min(instants.values()) if instants else None


def own_span(kg: TripleStore, acquisition: str) -> Optional[Span]:
    """The span of an entity from its own STARTS_AT / ENDS_AT / ACQUIRED_AT, or None if it has none."""
    starts, ends, at = (_one(kg, acquisition, r) for r in ("STARTS_AT", "ENDS_AT", "ACQUIRED_AT"))
    start = starts or at or ends
    end = ends or at or starts
    if start is None:
        return None
    span = Span.of(acquisition, start, end)
    if span.start_seconds > span.end_seconds:
        raise TimeError(acquisition, f"starts at {start}, after it ends at {end}")
    return span


def times_of(kg: TripleStore, entity: str, max_hops: int = 10) -> List[Span]:
    """The spans of any entity: its own times (an acquisition), else those of the acquisitions it is
    DERIVED_FROM (a product), followed up to max_hops. Sorted by start; empty if none."""
    own = own_span(kg, entity)
    if own is not None:
        return [own]
    spans: Dict[str, Span] = {}
    seen: Set[str] = {entity}
    frontier = [entity]
    for _ in range(max_hops):
        nxt: List[str] = []
        for node in frontier:
            for _, _, source in sorted(kg.find(node, "DERIVED_FROM")):
                if source in seen:
                    continue
                seen.add(source)
                span = own_span(kg, source)
                if span is not None:
                    spans[source] = span
                else:
                    nxt.append(source)
        if not nxt:
            break
        frontier = nxt
    return sorted(spans.values(), key=lambda s: (s.start_seconds, s.acquisition))


def _matches(spans: Sequence[Span], window: Tuple[Tuple[Decimal, bool], Tuple[Decimal, bool]], op: str) -> bool:
    (ws, _), (we, we_inclusive) = window

    def before_end(t: Decimal) -> bool:
        return t <= we if we_inclusive else t < we

    if not spans:
        return False
    if op == "overlaps":
        return any(before_end(s.start_seconds) and s.end_seconds >= ws for s in spans)
    return all(s.start_seconds >= ws and before_end(s.end_seconds) for s in spans)


def _window(start: Optional[Moment], end: Optional[Moment], op: str):
    if op not in OPS:
        raise ValueError(f"op must be one of {list(OPS)}, got {op!r}")
    if start is None and end is None:
        raise ValueError("give a start, an end, or both")
    window = (_bound(start, False, "start"), _bound(end, True, "end"))
    (ws, _), (we, inclusive) = window
    if ws > we or (ws == we and not inclusive):
        raise TimeError("window", f"start {start!r} is after end {end!r}")
    return window


def time_filter(kg: TripleStore, results: Results, start: Optional[Moment] = None, end: Optional[Moment] = None,
                op: str = "overlaps", var: Optional[str] = None) -> Any:
    """Keep the results whose entity's time span `op`s the window [start, end]. Entities with no times are dropped.

    start / end: RFC 3339 times with an offset, aware datetimes, or dates (a date is its whole UTC day).
        Either may be None for an open-ended window.
    results / var: as in jusar.spatial_filter: entity names, query rows or a QueryResult.
    """
    window = _window(start, end, op)
    cache: Dict[str, List[Span]] = {}

    def keep(entity: str) -> bool:
        if entity not in cache:
            cache[entity] = times_of(kg, entity)
        return _matches(cache[entity], window, op)

    return filter_results(results, keep, var)


def time_query(kg: TripleStore, spec: Any, start: Optional[Moment] = None, end: Optional[Moment] = None,
               op: str = "overlaps", var: Optional[str] = None) -> QueryResult:
    """Run a Juuri query (kg.query(spec)) and keep the rows whose `var` is in the time window.

    The query's own `limit` applies before the time filter, so raise it when the window is selective.
    """
    return time_filter(kg, kg.query(spec), start, end, op, var)


class TimeIndex:
    """Every acquisition's span, sorted by start, for fast window queries. A snapshot: rebuild() after ingesting.

    skipped: {acquisition: reason} for acquisitions left out because their times contradict each other
        (for example two STARTS_AT values; see jusar.conflicts()).
    """

    def __init__(self, kg: TripleStore) -> None:
        self.kg = kg
        self.rebuild()

    def __len__(self) -> int:
        return len(self._spans)

    def rebuild(self) -> None:
        """Read every acquisition's times from the store again."""
        holders = sorted({t[0] for r in TIME_RELATIONS for t in self.kg.find(predicate=r, inferred=False)})
        self.skipped: Dict[str, str] = {}
        spans = []
        for holder in holders:
            try:
                span = own_span(self.kg, holder)
            except TimeError as exc:          # e.g. two start times: left out, not guessed
                self.skipped[holder] = exc.reason
                continue
            if span is not None:
                spans.append(span)
        keyed = sorted(((s.start_seconds, s.end_seconds, s) for s in spans), key=lambda k: (k[0], k[2].acquisition))
        self._starts = [k[0] for k in keyed]
        self._spans = [(k[0], k[1], k[2]) for k in keyed]
        self._longest = max((e - s for s, e, _ in self._spans), default=Decimal(0))

    def spans(self, start: Optional[Moment] = None, end: Optional[Moment] = None, op: str = "overlaps") -> List[Span]:
        """The spans that `op` the window, sorted by start time."""
        window = _window(start, end, op)
        (ws, _), (we, inclusive) = window
        lo = 0 if ws == -_INF else bisect_left(self._starts, ws - self._longest)
        hi = len(self._starts) if we == _INF else (bisect_right if inclusive else bisect_left)(self._starts, we)
        return [span for _, _, span in self._spans[lo:hi] if _matches([span], window, op)]

    def acquisitions(self, start: Optional[Moment] = None, end: Optional[Moment] = None,
                     op: str = "overlaps") -> List[str]:
        """The acquisitions whose span `op`s the window, sorted by start time."""
        return [s.acquisition for s in self.spans(start, end, op)]
