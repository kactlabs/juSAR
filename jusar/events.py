"""Event chains: events, the products that detected them, in time order (FR-D5).

    chains = js.event_chains(kg, kind="flood", aoi="chennai", start="2015-11-01", end="2016-01-31")
    for chain in chains:                      # sorted by first detection
        chain.event, chain.first_seen, [d.product for d in chain.detections]

An event is an Event entity (Flood, OilSpill, Subsidence, ShipDetection, or a
subclass a user module adds) that some product DETECTED. Each detection is
dated by the acquisitions the product was made from (jusar.times.times_of):
a product can only show the event as of its newest input, so a change-detection
map from a pre/post pair is dated by its post image. All its input spans are kept.

Detections with no time sort last. Dates a source states for the event (the
valid_from / valid_to of the DETECTED facts, e.g. from an event report) are
given as stated_from / stated_to.

Filters, each optional, keep detections; an event is returned if it keeps at least one:
  kind       "flood", "oil spill", "subsidence", "ship", or an Event class name; subclasses count.
  aoi        the detecting product's footprint (jusar.geometry_for) must meet it (`spatial` op);
             a product without one falls back to the event's own HAS_GEOMETRY.
  start/end  the detection's time must fall in the window (`timing` op).
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple, Union

from juuri import Provenance, TripleStore

from .geo import Area, AreaLike, geometry_of
from .ontology.sar import EVENT_KINDS
from .spatial import OPS as SPATIAL_OPS
from .spatial import PREDICATES, geometry_for
from .times import OPS as TIME_OPS
from .times import Moment, Span, TimeError, _matches, _window, times_of


class EventError(ValueError):
    """An event-chain query that cannot run as asked."""


@dataclass(frozen=True)
class Detection:
    """One product that DETECTED the event.

    spans: the time spans of the acquisitions the product was made from, sorted; empty if none is known.
    seen: the latest of them (when the product shows the event), or None.
    provenance: the records of the DETECTED fact.
    """

    product: str
    spans: Tuple[Span, ...]
    provenance: Tuple[Provenance, ...]

    @property
    def seen(self) -> Optional[Span]:
        return max(self.spans, key=lambda s: (s.start_seconds, s.acquisition)) if self.spans else None


@dataclass(frozen=True)
class EventChain:
    """An event and its detections in time order.

    kind: the event's class. stated_from / stated_to: the earliest and latest dates sources state for
    the event, as "YYYY-MM-DD", or None.
    """

    event: str
    kind: Optional[str]
    detections: Tuple[Detection, ...]
    stated_from: Optional[str]
    stated_to: Optional[str]

    @property
    def first_seen(self) -> Optional[datetime]:
        seen = [d.seen for d in self.detections if d.seen is not None]
        return seen[0].start if seen else None

    @property
    def last_seen(self) -> Optional[datetime]:
        seen = [d.seen for d in self.detections if d.seen is not None]
        return seen[-1].start if seen else None

    def to_context(self) -> str:
        """Cited text for a prompt: the event, then one numbered line per detection in time order."""
        lines = [f"EVENT {self.event} ({self.kind or 'Event'})"
                 + (f", stated {self.stated_from or '?'} to {self.stated_to or '?'}"
                    if self.stated_from or self.stated_to else "") + ":"]
        for i, d in enumerate(self.detections, 1):
            when = d.seen.start_text if d.seen else "time unknown"
            refs = sorted({r.chunk_id or r.source for r in d.provenance if r.chunk_id or r.source}) or ["no source"]
            lines.append(f"{i}. {when}: {d.product} DETECTED {self.event} [{', '.join(refs)}]")
        return "\n".join(lines)


def _kind(kg: TripleStore, kind: Optional[str]) -> Optional[str]:
    if kind is None:
        return None
    if not isinstance(kind, str) or not kind.strip():
        raise EventError(f"kind must be a non-empty string, got {kind!r}")
    key = " ".join(kind.replace("_", " ").split()).lower()
    if key in EVENT_KINDS:
        return EVENT_KINDS[key]
    if kind in kg.schema.classes and kg.schema.is_a(kind, "Event"):
        return kind
    known = sorted(EVENT_KINDS) + sorted(c for c in kg.schema.classes if kg.schema.is_a(c, "Event") and c != "Event")
    raise EventError(f"kind {kind!r} is not an event kind; known: {known}")


def _area(kg: TripleStore, aoi: Any) -> Area:
    if isinstance(aoi, str):
        held = kg.type_of(aoi)
        if held is not None and held != "Geometry":
            area = geometry_of(kg, aoi)
            if area is None:
                raise EventError(f"'{aoi}' is a {held} with no geometry; store one with jusar.add_aoi()")
            return area
    return Area.parse(aoi)


def _spans(kg: TripleStore, product: str) -> Tuple[Span, ...]:
    try:
        return tuple(times_of(kg, product))
    except TimeError:                    # contradicting times somewhere upstream: the detection has no time
        return ()


def event_chains(kg: TripleStore, kind: Optional[str] = None, aoi: Union[AreaLike, str, None] = None,
                 start: Optional[Moment] = None, end: Optional[Moment] = None, spatial: str = "intersects",
                 timing: str = "overlaps") -> List[EventChain]:
    """Events with the products that DETECTED them, detections in time order, events by first detection.

    See the module docs for the filters. Events no product DETECTED are not chains and are not returned.
    """
    if kg.schema is None or "Event" not in kg.schema.classes:
        raise EventError("the store has no SAR schema; create it with jusar.sar_schema()")
    if spatial not in SPATIAL_OPS:
        raise EventError(f"spatial must be one of {list(SPATIAL_OPS)}, got {spatial!r}")
    if timing not in TIME_OPS:
        raise EventError(f"timing must be one of {list(TIME_OPS)}, got {timing!r}")
    wanted = _kind(kg, kind)
    shape = None if aoi is None else _area(kg, aoi)
    window = _window(start, end, timing) if start is not None or end is not None else None

    by_event: Dict[str, List[str]] = {}
    for product, _, event in kg.find(predicate="DETECTED", inferred=False):
        by_event.setdefault(event, []).append(product)

    chains: List[EventChain] = []
    for event, products in sorted(by_event.items()):
        event_type = kg.type_of(event)
        if wanted is not None and (event_type is None or not kg.schema.is_a(event_type, wanted)):
            continue
        detections = []
        for product in sorted(set(products)):
            detection = Detection(product, _spans(kg, product), tuple(kg.provenance(product, "DETECTED", event)))
            if window is not None and (detection.seen is None or not _matches([detection.seen], window, timing)):
                continue
            if shape is not None:
                place = geometry_for(kg, product) or geometry_of(kg, event)
                if place is None or not PREDICATES[spatial](place, shape):
                    continue
            detections.append(detection)
        if not detections:
            continue
        never = Decimal("Infinity")
        detections.sort(key=lambda d: (d.seen.start_seconds if d.seen else never, d.product))
        stated = [r for d in detections for r in d.provenance]
        froms = sorted(r.valid_from for r in stated if r.valid_from)
        tos = sorted(r.valid_to for r in stated if r.valid_to)
        chains.append(EventChain(event, event_type, tuple(detections), froms[0] if froms else None,
                                 tos[-1] if tos else None))
    never = Decimal("Infinity")

    def first(chain: EventChain) -> Decimal:
        seen = chain.detections[0].seen
        return seen.start_seconds if seen else never

    return sorted(chains, key=lambda c: (first(c), c.event))
