"""Coverage: the acquisitions over an area of interest in a time window, with filters (FR-D1).

    hits = js.coverage(kg, aoi, "2026-01-01", "2026-06-30", mode="IW", polarization="VV", orbit="ascending")

The area is a polygon (GeoJSON, WKT, a file, an Area) or the name of an AOI
stored with add_aoi(). Filters, each optional:

  mode          an imaging mode or a list (any of them); subclasses count, so
                "Spotlight" also finds SlidingSpotlight. Vendor names and any
                letter case work ("spotlight", "sliding_spotlight").
  band          a band letter or a list (any of them): "C", "C-band" or "CBand".
  polarization  a polarization or a list; the acquisition must have all of them,
                so ["VV", "VH"] finds dual-pol scenes.
  orbit         "ascending" or "descending" (or another orbit state), or a list.

An acquisition that does not state a filtered value is left out; nothing is
assumed. spatial: "intersects" (default), "within" or "contains" (the scene
covers the whole AOI). timing: "overlaps" (default) or "within".

Each call builds a CoverageIndex (a spatial index of every footprint) unless
one is passed. For repeated queries build it once and call index.coverage(...);
rebuild() it after ingesting. Times are read only for the acquisitions the
spatial index finds, so no time index is needed.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from juuri import TripleStore

from .geo import Area, AreaLike, geometry_of
from .ontology.mapping import mode_class
from .ontology.sar import BANDS, ORBIT_STATES, POLARIZATIONS, band_class
from .spatial import OPS as SPATIAL_OPS
from .spatial import SpatialIndex
from .times import OPS as TIME_OPS
from .times import Moment, Span, TimeError, _matches, _window, own_span

Choice = Union[str, Sequence[str], None]
_ORBITS = {s.lower(): s for s in ORBIT_STATES}


class CoverageError(ValueError):
    """A coverage query that cannot run as asked (an unknown filter value, an AOI with no geometry, ...)."""


@dataclass(frozen=True)
class Scene:
    """One acquisition found by coverage().

    acquisition: the Acquisition entity. products: the products DERIVED_FROM it.
    span: its time span, or None if it has no times (or contradicting ones).
    The other fields are the values the store states, as entity names, sorted.
    A field holds several values only when sources contradict each other (see jusar.conflicts()).
    """

    acquisition: str
    products: Tuple[str, ...]
    span: Optional[Span]
    platforms: Tuple[str, ...]
    modes: Tuple[str, ...]
    bands: Tuple[str, ...]
    polarizations: Tuple[str, ...]
    orbit_states: Tuple[str, ...]
    tracks: Tuple[str, ...]


def _choices(value: Choice, what: str) -> Optional[List[str]]:
    if value is None:
        return None
    values = [value] if isinstance(value, str) else list(value)
    if not values or not all(isinstance(v, str) and v.strip() for v in values):
        raise CoverageError(f"{what} must be a name or a non-empty list of names, got {value!r}")
    return values


def _band_letter(value: str) -> str:
    text = value.strip()
    for suffix in ("-band", "band"):
        if text.lower().endswith(suffix):
            text = text[:-len(suffix)]
            break
    letter = text.strip().upper()
    if letter not in BANDS:
        raise CoverageError(f"band {value!r} has no juSAR class; known: {list(BANDS)}")
    return letter


def _wanted(mode: Choice, band: Choice, polarization: Choice, orbit: Choice) -> Dict[str, Tuple[str, List[str]]]:
    """{relation: ("any" | "all", [classes])}, checked before any index work."""
    out: Dict[str, Tuple[str, List[str]]] = {}
    modes = _choices(mode, "mode")
    if modes is not None:
        try:
            out["IN_MODE"] = ("any", sorted({mode_class(m) for m in modes}))
        except ValueError as exc:
            raise CoverageError(str(exc)) from exc
    bands = _choices(band, "band")
    if bands is not None:
        out["IN_BAND"] = ("any", sorted({band_class(_band_letter(b)) for b in bands}))
    pols = _choices(polarization, "polarization")
    if pols is not None:
        bad = [p for p in pols if p.strip().upper() not in POLARIZATIONS]
        if bad:
            raise CoverageError(f"polarization {bad[0]!r} has no juSAR class; known: {list(POLARIZATIONS)}")
        out["HAS_POLARIZATION"] = ("all", sorted({p.strip().upper() for p in pols}))
    orbits = _choices(orbit, "orbit")
    if orbits is not None:
        bad = [o for o in orbits if o.strip().lower() not in _ORBITS]
        if bad:
            raise CoverageError(f"orbit {bad[0]!r} is not an orbit state; known: {sorted(_ORBITS)}")
        out["HAS_ORBIT_STATE"] = ("any", sorted({_ORBITS[o.strip().lower()] for o in orbits}))
    return out


class CoverageIndex:
    """What coverage() needs from a store, built once: a spatial index of every footprint.

    A snapshot: call rebuild() after ingesting. skipped: {entity: reason} for
    footprints left out when the index was built, and acquisitions left out of a
    time window by a query, because their facts contradict each other (see jusar.conflicts()).
    """

    def __init__(self, kg: TripleStore) -> None:
        self.kg = kg
        self.rebuild()

    def rebuild(self) -> None:
        """Read every footprint again."""
        self.spatial = SpatialIndex(self.kg)
        self._time_skipped: Dict[str, str] = {}

    @property
    def skipped(self) -> Dict[str, str]:
        out = dict(self.spatial.skipped)
        out.update(self._time_skipped)
        return out

    def _area(self, aoi: Any) -> Area:
        if isinstance(aoi, str):
            kind = self.kg.type_of(aoi)
            if kind is not None and kind != "Geometry":           # the name of a stored AOI or footprint
                area = geometry_of(self.kg, aoi)
                if area is None:
                    raise CoverageError(f"'{aoi}' is a {kind} with no geometry; store one with jusar.add_aoi()")
                return area
        return Area.parse(aoi)

    def _matches(self, acquisition: str, wanted: Dict[str, Tuple[str, List[str]]]) -> bool:
        schema = self.kg.schema
        for relation, (how, classes) in wanted.items():
            stated = [self.kg.type_of(o) for _, _, o in self.kg.find(acquisition, relation)]
            hit = [any(t is not None and schema.is_a(t, c) for t in stated) for c in classes]
            if not (any(hit) if how == "any" else all(hit)):
                return False
        return True

    def _scene(self, acquisition: str, span: Optional[Span]) -> Scene:
        def values(relation: str) -> Tuple[str, ...]:
            return tuple(sorted({o for _, _, o in self.kg.find(acquisition, relation)}))

        products = tuple(sorted({s for s, _, _ in self.kg.find(predicate="DERIVED_FROM", obj=acquisition,
                                                                  inferred=False)}))
        return Scene(acquisition, products, span, values("ACQUIRED_BY"), values("IN_MODE"), values("IN_BAND"),
                     values("HAS_POLARIZATION"), values("HAS_ORBIT_STATE"), values("ON_TRACK"))

    def coverage(self, aoi: Union[AreaLike, str], start: Optional[Moment] = None, end: Optional[Moment] = None,
                 mode: Choice = None, band: Choice = None, polarization: Choice = None, orbit: Choice = None,
                 spatial: str = "intersects", timing: str = "overlaps") -> List[Scene]:
        """The acquisitions over `aoi` in [start, end] that pass the filters, sorted by start time.

        Acquisitions with no times sort last. See the module docs for the filters.
        """
        if spatial not in SPATIAL_OPS:
            raise CoverageError(f"spatial must be one of {list(SPATIAL_OPS)}, got {spatial!r}")
        if timing not in TIME_OPS:
            raise CoverageError(f"timing must be one of {list(TIME_OPS)}, got {timing!r}")
        wanted = _wanted(mode, band, polarization, orbit)
        window = _window(start, end, timing) if start is not None or end is not None else None
        shape = self._area(aoi)
        scenes: List[Scene] = []
        for acquisition in self.spatial.acquisitions(shape, spatial):
            try:
                span = own_span(self.kg, acquisition)
            except TimeError as exc:          # contradicting times: cannot be placed in a window
                self._time_skipped[acquisition] = exc.reason
                span = None
                if window is not None:
                    continue
            if window is not None and (span is None or not _matches([span], window, timing)):
                continue
            if self._matches(acquisition, wanted):
                scenes.append(self._scene(acquisition, span))
        never = Decimal("Infinity")
        return sorted(scenes, key=lambda s: (s.span.start_seconds if s.span else never, s.acquisition))


def coverage(kg: TripleStore, aoi: Union[AreaLike, str], start: Optional[Moment] = None,
             end: Optional[Moment] = None, mode: Choice = None, band: Choice = None, polarization: Choice = None,
             orbit: Choice = None, spatial: str = "intersects", timing: str = "overlaps",
             index: Optional[CoverageIndex] = None) -> List[Scene]:
    """The acquisitions over `aoi` in [start, end], filtered by mode, band, polarization and orbit direction.

    index: a CoverageIndex of `kg` to reuse; without one, the indexes are built for this call.
    See the module docs for the arguments.
    """
    if index is None:
        index = CoverageIndex(kg)
    elif index.kg is not kg:
        raise CoverageError("the index belongs to another store")
    return index.coverage(aoi, start, end, mode, band, polarization, orbit, spatial, timing)
