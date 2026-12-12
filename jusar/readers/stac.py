"""Deterministic STAC Item ingest (FR-B1). No LLM is called.

Reads, per Item: sar:instrument_mode (and its replacement instrument:modes),
sar:frequency_band, sar:polarizations, sar:product_type (and product:type),
sat:orbit_state, sat:relative_orbit, sat:absolute_orbit, datetime (and
start_datetime / end_datetime), geometry, and the platform / constellation
common fields.

Each Item becomes:
  <id>               Product      HAS_PRODUCT_TYPE, DERIVED_FROM <id>#acquisition
  <id>#acquisition   Acquisition  IN_MODE, IN_BAND, HAS_POLARIZATION, HAS_ORBIT_STATE, ON_TRACK,
                                  ON_ORBIT, ACQUIRED_BY, ACQUIRED_AT, STARTS_AT, ENDS_AT, COVERS
  <id>#footprint     Footprint    HAS_GEOMETRY <canonical GeoJSON>
  <platform>         Platform     PART_OF <constellation> (a Mission)

Provenance on every fact (FR-B3): source = the Item ID, chunk_id =
"<file>#<Item ID>" (None for a dict), confidence 1.0. The Item ID is in the
chunk_id because one ItemCollection file holds many Items, and Juuri cites a
fact by its chunk_id.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from juuri import TripleStore

from ..ontology.mapping import MappingError, stac_class
from .common import ReaderError, add_scenes, check_on_error, check_schema, plan

PathLike = Union[str, Path]
Fact = Tuple[str, str, str, Optional[str], Optional[str]]  # subject, predicate, object, subject_type, object_type


class StacError(ReaderError):
    """A STAC Item that cannot be ingested. `where` names the file or Item."""


@dataclass(frozen=True)
class StacIngest:
    """What ingest_stac() did.

    items: IDs of the Items ingested, in ingest order.
    facts: facts added (a fact repeated across Items counts once per Item).
    skipped: (where, reason) for each Item left out with on_error="skip".
    ignored: files that hold JSON but no Item (catalogs, collections).
    """

    items: Tuple[str, ...]
    facts: int
    skipped: Tuple[Tuple[str, str], ...]
    ignored: Tuple[str, ...]


@dataclass(frozen=True)
class _Parsed:
    item_id: str
    chunk_id: Optional[str]
    facts: Tuple[Fact, ...]


_RFC3339 = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})$")


def utc_instant(value: Any, where: str, field: str, error: type = StacError) -> str:
    """An RFC 3339 time as UTC, e.g. "2026-03-01T06:12:33.5+01:00" -> "2026-03-01T05:12:33.5Z".

    A time without an offset is rejected: STAC times are RFC 3339, and a local time cannot be placed in UTC.
    """
    base, digits = _instant(value, where, field, error)
    return base.strftime("%Y-%m-%dT%H:%M:%S") + (f".{digits}" if digits else "") + "Z"


def instant_key(value: Any, where: str, field: str, error: type = StacError) -> Tuple[datetime, Decimal]:
    """A sort key for an RFC 3339 time, exact to any number of fractional-second digits."""
    base, digits = _instant(value, where, field, error)
    return base, Decimal("0." + (digits or "0"))


def _instant(value: Any, where: str, field: str, error: type = StacError) -> Tuple[datetime, str]:
    """(UTC time to the second, fractional-second digits without trailing zeros)."""
    if not isinstance(value, str):
        raise error(where, f"{field} must be an RFC 3339 string, got {value!r}")
    m = _RFC3339.match(value)
    if m is None:
        raise error(where, f"{field} is not an RFC 3339 time with an offset: {value!r}")
    year, month, day, hour, minute, second, fraction, offset = m.groups()
    try:
        base = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=timezone.utc)
    except ValueError as exc:
        raise error(where, f"{field} is not a valid time: {value!r} ({exc})") from exc
    if offset not in ("Z", "z"):
        sign = 1 if offset[0] == "+" else -1
        base -= sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6]))
    return base, (fraction or "").rstrip("0")


def _position(p: Any, where: str, error: type) -> List[float]:
    if not isinstance(p, list) or len(p) not in (2, 3) or \
            not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in p):
        raise error(where, f"geometry position must be [lon, lat] or [lon, lat, height], got {p!r}")
    lon, lat = p[0], p[1]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise error(where, f"geometry position {p!r} is outside WGS84 lon/lat ranges")
    return p


def _polygon(rings: Any, where: str, error: type) -> None:
    if not isinstance(rings, list) or not rings:
        raise error(where, "a Polygon needs at least one linear ring")
    for ring in rings:
        if not isinstance(ring, list) or len(ring) < 4:
            raise error(where, "a linear ring needs at least 4 positions")
        for p in ring:
            _position(p, where, error)
        if ring[0] != ring[-1]:
            raise error(where, "a linear ring must end at its first position")


def canonical_geometry(geometry: Any, where: str, error: type = StacError) -> str:
    """A Polygon or MultiPolygon GeoJSON geometry as canonical, compact JSON text."""
    if not isinstance(geometry, dict):
        raise error(where, f"geometry must be a GeoJSON object, got {geometry!r}")
    kind, coords = geometry.get("type"), geometry.get("coordinates")
    if kind == "Polygon":
        _polygon(coords, where, error)
    elif kind == "MultiPolygon":
        if not isinstance(coords, list) or not coords:
            raise error(where, "a MultiPolygon needs at least one polygon")
        for poly in coords:
            _polygon(poly, where, error)
    else:
        raise error(where, f"geometry type {kind!r} is not supported: footprints must be Polygon or MultiPolygon")
    return json.dumps({"type": kind, "coordinates": coords}, separators=(",", ":"), sort_keys=True)


def _one_value(props: Mapping[str, Any], fields: Sequence[str], where: str, as_list: Sequence[str] = ()) -> Optional[str]:
    """The single value of a property that STAC may give under several field names. Disagreeing values raise."""
    found: Dict[str, str] = {}
    for f in fields:
        if f not in props or props[f] is None:
            continue
        raw = props[f]
        values = raw if f in as_list else [raw]
        if not isinstance(values, list):
            raise StacError(where, f"{f} must be a list, got {raw!r}")
        for v in values:
            if v is None:
                continue
            if not isinstance(v, str) or not v:
                raise StacError(where, f"{f} values must be non-empty strings, got {v!r}")
            found.setdefault(v, f)
    if len(found) > 1:
        raise StacError(where, "conflicting values " + ", ".join(f"{f}={v!r}" for v, f in found.items()))
    return next(iter(found), None)


def _cls(field: str, value: str, where: str) -> str:
    try:
        return stac_class(field, value)
    except MappingError as exc:
        raise StacError(where, str(exc)) from exc


def parse_item(item: Any, chunk_id: Optional[str] = None) -> _Parsed:
    """Turn one STAC Item into facts, without touching any store. Raises StacError."""
    where = chunk_id or "<dict>"
    if not isinstance(item, dict) or item.get("type") != "Feature":
        raise StacError(where, "not a STAC Item (a GeoJSON Feature)")
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise StacError(where, "Item has no id")
    where = f"{chunk_id}#{item_id}" if chunk_id else item_id
    props = item.get("properties")
    if not isinstance(props, dict):
        raise StacError(where, "Item has no properties object")

    acq, prod = f"{item_id}#acquisition", item_id
    facts: List[Fact] = [(prod, "DERIVED_FROM", acq, "Product", "Acquisition")]

    platform = props.get("platform")
    if platform is not None:
        if not isinstance(platform, str) or not platform:
            raise StacError(where, f"platform must be a non-empty string, got {platform!r}")
        facts.append((acq, "ACQUIRED_BY", platform, None, "Platform"))
    constellation = props.get("constellation")
    if constellation is not None:
        if not isinstance(constellation, str) or not constellation:
            raise StacError(where, f"constellation must be a non-empty string, got {constellation!r}")
        # A single-satellite mission may give the same name for both; that is one entity, a Platform.
        if platform is not None and constellation != platform:
            facts.append((platform, "PART_OF", constellation, None, "Mission"))

    mode = _one_value(props, ("instrument:modes", "sar:instrument_mode"), where, as_list=("instrument:modes",))
    if mode is not None:
        facts.append((acq, "IN_MODE", mode, None, _cls("sar:instrument_mode", mode, where)))

    band = props.get("sar:frequency_band")
    if band is not None:
        if not isinstance(band, str):
            raise StacError(where, f"sar:frequency_band must be a string, got {band!r}")
        facts.append((acq, "IN_BAND", f"{band}-band", None, _cls("sar:frequency_band", band, where)))

    pols = props.get("sar:polarizations")
    if pols is not None:
        if not isinstance(pols, list) or not all(isinstance(p, str) for p in pols):
            raise StacError(where, f"sar:polarizations must be a list of strings, got {pols!r}")
        if len(set(pols)) != len(pols):
            raise StacError(where, f"sar:polarizations must not repeat values, got {pols!r}")
        for p in pols:
            facts.append((acq, "HAS_POLARIZATION", p, None, _cls("sar:polarizations", p, where)))

    ptype = _one_value(props, ("product:type", "sar:product_type"), where)
    if ptype is not None:
        facts.append((prod, "HAS_PRODUCT_TYPE", ptype, None, _cls("product:type", ptype, where)))

    state = props.get("sat:orbit_state")
    if state is not None:
        if not isinstance(state, str):
            raise StacError(where, f"sat:orbit_state must be a string, got {state!r}")
        facts.append((acq, "HAS_ORBIT_STATE", state, None, _cls("sat:orbit_state", state, where)))

    rel_orbit = props.get("sat:relative_orbit")
    if rel_orbit is not None:
        if not isinstance(rel_orbit, int) or isinstance(rel_orbit, bool) or rel_orbit < 0:
            raise StacError(where, f"sat:relative_orbit must be a whole number >= 0, got {rel_orbit!r}")
        owner = constellation or platform
        if not isinstance(owner, str) or not owner:
            raise StacError(where, "sat:relative_orbit needs a constellation or platform to name the track")
        facts.append((acq, "ON_TRACK", f"{owner}/track/{rel_orbit}", None, "Track"))

    abs_orbit = props.get("sat:absolute_orbit")
    if abs_orbit is not None:
        if not isinstance(abs_orbit, int) or isinstance(abs_orbit, bool) or abs_orbit < 0:
            raise StacError(where, f"sat:absolute_orbit must be a whole number >= 0, got {abs_orbit!r}")
        if platform is None:
            raise StacError(where, "sat:absolute_orbit needs a platform to name the orbit")
        facts.append((acq, "ON_ORBIT", f"{platform}/orbit/{abs_orbit}", None, "Orbit"))

    times = {f: props.get(f) for f in ("datetime", "start_datetime", "end_datetime")}
    if times["datetime"] is None and (times["start_datetime"] is None or times["end_datetime"] is None):
        raise StacError(where, "Item needs datetime, or both start_datetime and end_datetime")
    for f, rel in (("datetime", "ACQUIRED_AT"), ("start_datetime", "STARTS_AT"), ("end_datetime", "ENDS_AT")):
        if times[f] is not None:
            facts.append((acq, rel, utc_instant(times[f], where, f), None, "Instant"))
    if times["start_datetime"] is not None and times["end_datetime"] is not None:
        if instant_key(times["start_datetime"], where, "start_datetime") > \
                instant_key(times["end_datetime"], where, "end_datetime"):
            raise StacError(where, "start_datetime is after end_datetime")

    if "geometry" not in item:
        raise StacError(where, "Item has no geometry member (it may be null)")
    if item["geometry"] is not None:
        footprint = f"{item_id}#footprint"
        facts.append((acq, "COVERS", footprint, None, "Footprint"))
        facts.append((footprint, "HAS_GEOMETRY", canonical_geometry(item["geometry"], where), None, "Geometry"))

    return _Parsed(item_id, chunk_id, tuple(facts))


def _from_json(data: Any, path: Optional[str], ignored: List[str]) -> List[Tuple[Any, Optional[str]]]:
    kind = data.get("type") if isinstance(data, dict) else None
    if kind == "Feature":
        return [(data, path)]
    if kind == "FeatureCollection":
        features = data.get("features")
        if not isinstance(features, list):
            raise StacError(path or "<dict>", "FeatureCollection has no features list")
        return [(f, path) for f in features]
    if kind in ("Catalog", "Collection") and path is not None:
        ignored.append(path)
        return []
    raise StacError(path or "<dict>", f"not a STAC Item or ItemCollection (type {kind!r})")


def _read(path: Path, ignored: List[str]) -> List[Tuple[Any, Optional[str]]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StacError(str(path), f"cannot read JSON: {exc}") from exc
    return _from_json(data, str(path), ignored)


def _collect(items: Any, ignored: List[str]) -> List[Tuple[Any, Optional[str]]]:
    if isinstance(items, dict):
        return _from_json(items, None, ignored)
    if isinstance(items, (str, Path)):
        path = Path(items)
        if path.is_dir():
            out: List[Tuple[Any, Optional[str]]] = []
            for f in sorted(path.rglob("*.json")):
                out.extend(_read(f, ignored))
            return out
        if path.is_file():
            return _read(path, ignored)
        raise StacError(str(path), "no such file or folder")
    if isinstance(items, Iterable):
        out = []
        for one in items:
            out.extend(_collect(one, ignored))
        return out
    raise TypeError(f"items must be a dict, a path, or a list of them, got {type(items).__name__}")


def chunk_id(path: Optional[str], item_id: str) -> Optional[str]:
    """The provenance chunk_id of a fact from Item `item_id` read from `path`: "<path>#<item_id>"."""
    return None if path is None else f"{path}#{item_id}"


def ingest_stac(kg: TripleStore, items: Any, replace: bool = True, on_error: str = "raise",
                timestamp: Optional[str] = None) -> StacIngest:
    """Ingest STAC Items into `kg`. No LLM is called.

    items: an Item or ItemCollection dict, a JSON file, a folder (every *.json
        under it, in sorted order; catalog and collection files are ignored),
        or a list of these.
    replace: re-ingesting an Item first removes the facts of its earlier
        ingest (its source is the Item ID).
    on_error: "raise" (default) stops before anything is added if any Item is
        invalid; "skip" leaves invalid Items out and lists them in `skipped`.
    timestamp: the provenance timestamp for every fact (default: now, UTC).
    """
    check_on_error(on_error)
    ignored: List[str] = []
    skipped: List[Tuple[str, str]] = []
    parsed: List[_Parsed] = []
    seen: Dict[str, str] = {}
    for item, path in _collect(items, ignored):
        try:
            one = parse_item(item, path)
            if one.item_id in seen:
                raise StacError(path or one.item_id,
                                f"Item '{one.item_id}' appears twice (first in {seen[one.item_id]})")
        except StacError as exc:
            if on_error == "raise":
                raise
            skipped.append((exc.where, exc.reason))
            continue
        seen[one.item_id] = path or "<dict>"
        parsed.append(one)
    scenes = [(one.item_id, [f + (chunk_id(one.chunk_id, one.item_id),) for f in one.facts]) for one in parsed]
    check_schema(kg, scenes, StacError)
    scenes, rejected = plan(kg, scenes, replace, on_error, StacError)
    skipped.extend(rejected)
    facts = add_scenes(kg, scenes, replace, timestamp)
    return StacIngest(tuple(source for source, _ in scenes), facts, tuple(skipped), tuple(ignored))
