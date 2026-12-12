"""Deterministic STAC Item ingest (FR-B1). No LLM is called.

Reads, per Item: sar:instrument_mode (and its replacement instrument:modes),
sar:frequency_band, sar:polarizations, sar:product_type (and product:type),
sat:orbit_state, sat:relative_orbit, sat:absolute_orbit, datetime (and
start_datetime / end_datetime), geometry, and the platform / constellation
common fields. Each Item becomes one scene (see jusar.readers.scene).

Provenance on every fact (FR-B3): source = the Item ID, chunk_id =
"<file>#<Item ID>" (None for a dict), confidence 1.0. The Item ID is in the
chunk_id because one ItemCollection file holds many Items, and Juuri cites a
fact by its chunk_id.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from juuri import TripleStore

from . import values
from .base import Reader, Unit, register
from .common import ReaderError, Scene
from .scene import SceneBuilder

PathLike = Union[str, Path]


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


def utc_instant(value: Any, where: str, field: str, error: type = StacError) -> str:
    """An RFC 3339 time as UTC; see jusar.readers.values.utc_instant."""
    return values.utc_instant(value, where, field, error)


def instant_key(value: Any, where: str, field: str, error: type = StacError) -> Tuple[datetime, Decimal]:
    """A sort key for an RFC 3339 time; see jusar.readers.values.instant_key."""
    return values.instant_key(value, where, field, error)


def canonical_geometry(geometry: Any, where: str, error: type = StacError) -> str:
    """A Polygon or MultiPolygon as canonical GeoJSON text; see jusar.readers.values.canonical_geometry."""
    return values.canonical_geometry(geometry, where, error)


# STAC numeric fields (FR-C4): field -> (parameter, unit the STAC extension defines, on "acquisition" or "product").
# Resolution, pixel spacing and looks describe the processed product; frequency, bandwidth and incidence the take.
NUMERIC_FIELDS: Dict[str, Tuple[str, str, str]] = {
    "sar:center_frequency": ("CENTER_FREQUENCY", "GHz", "acquisition"),
    "sar:bandwidth": ("BANDWIDTH", "GHz", "acquisition"),
    "view:incidence_angle": ("INCIDENCE_ANGLE", "deg", "acquisition"),
    "sar:resolution_range": ("RESOLUTION_RANGE", "m", "product"),
    "sar:resolution_azimuth": ("RESOLUTION_AZIMUTH", "m", "product"),
    "sar:pixel_spacing_range": ("PIXEL_SPACING_RANGE", "m", "product"),
    "sar:pixel_spacing_azimuth": ("PIXEL_SPACING_AZIMUTH", "m", "product"),
    "sar:looks_range": ("LOOKS_RANGE", "", "product"),
    "sar:looks_azimuth": ("LOOKS_AZIMUTH", "", "product"),
    "sar:looks_equivalent_number": ("LOOKS_EQUIVALENT_NUMBER", "", "product"),
}


def chunk_id(path: Optional[str], item_id: str) -> Optional[str]:
    """The provenance chunk_id of a fact from Item `item_id` read from `path`: "<path>#<item_id>"."""
    return None if path is None else f"{path}#{item_id}"


def _one_value(props: Mapping[str, Any], fields: Sequence[str], where: str, as_list: Sequence[str] = ()) -> Optional[str]:
    """The single value of a property that STAC may give under several field names. Disagreeing values raise."""
    found: Dict[str, str] = {}
    for f in fields:
        if f not in props or props[f] is None:
            continue
        raw = props[f]
        vals = raw if f in as_list else [raw]
        if not isinstance(vals, list):
            raise StacError(where, f"{f} must be a list, got {raw!r}")
        for v in vals:
            if v is None:
                continue
            if not isinstance(v, str) or not v:
                raise StacError(where, f"{f} values must be non-empty strings, got {v!r}")
            found.setdefault(v, f)
    if len(found) > 1:
        raise StacError(where, "conflicting values " + ", ".join(f"{f}={v!r}" for v, f in found.items()))
    return next(iter(found), None)


def _whole(props: Mapping[str, Any], field: str, where: str) -> Optional[int]:
    value = props.get(field)
    if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
        raise StacError(where, f"{field} must be a whole number >= 0, got {value!r}")
    return value


def parse_item(item: Any, path: Optional[str] = None) -> Scene:
    """Turn one STAC Item into a scene (ID, facts), without touching any store. Raises StacError."""
    where = path or "<dict>"
    if not isinstance(item, dict) or item.get("type") != "Feature":
        raise StacError(where, "not a STAC Item (a GeoJSON Feature)")
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise StacError(where, "Item has no id")
    where = f"{path}#{item_id}" if path else item_id
    props = item.get("properties")
    if not isinstance(props, dict):
        raise StacError(where, "Item has no properties object")
    scene = SceneBuilder(item_id, StacError, where, chunk=chunk_id(path, item_id))

    platform, constellation = props.get("platform"), props.get("constellation")
    if constellation is not None and (not isinstance(constellation, str) or not constellation):
        raise StacError(where, f"constellation must be a non-empty string, got {constellation!r}")
    if platform is not None:
        scene.platform(platform, mission=constellation)

    mode = _one_value(props, ("instrument:modes", "sar:instrument_mode"), where, as_list=("instrument:modes",))
    if mode is not None:
        scene.mode(mode)
    if props.get("sar:frequency_band") is not None:
        scene.band(props["sar:frequency_band"])
    if props.get("sar:polarizations") is not None:
        scene.polarizations(props["sar:polarizations"])
    ptype = _one_value(props, ("product:type", "sar:product_type"), where)
    if ptype is not None:
        scene.product_type(ptype)
    if props.get("sat:orbit_state") is not None:
        scene.orbit_state(props["sat:orbit_state"])

    rel_orbit = _whole(props, "sat:relative_orbit", where)
    if rel_orbit is not None:
        if not (constellation or platform):
            raise StacError(where, "sat:relative_orbit needs a constellation or platform to name the track")
        scene.track(constellation or platform, rel_orbit)
    abs_orbit = _whole(props, "sat:absolute_orbit", where)
    if abs_orbit is not None:
        if platform is None:
            raise StacError(where, "sat:absolute_orbit needs a platform to name the orbit")
        scene.orbit(platform, abs_orbit)

    for field, (parameter, unit, on) in NUMERIC_FIELDS.items():
        if props.get(field) is not None:
            scene.value(parameter, props[field], unit, field=field, on=on)

    if props.get("datetime") is None and (props.get("start_datetime") is None or props.get("end_datetime") is None):
        raise StacError(where, "Item needs datetime, or both start_datetime and end_datetime")
    if props.get("datetime") is not None:
        scene.acquired_at(props["datetime"])
    if props.get("start_datetime") is not None:
        scene.starts_at(props["start_datetime"])
    if props.get("end_datetime") is not None:
        scene.ends_at(props["end_datetime"])

    if "geometry" not in item:
        raise StacError(where, "Item has no geometry member (it may be null)")
    if item["geometry"] is not None:
        scene.footprint(item["geometry"])
    return scene.build()


@register
class StacReader(Reader):
    """STAC Items: an Item or ItemCollection dict, a JSON file, a folder (every *.json under it,
    sorted; catalog and collection files are ignored), or a list of these."""

    name = "stac"
    error = StacError

    def units(self, inputs: Any, ignored: List[str]) -> Iterable[Unit]:
        if isinstance(inputs, dict):
            return self._from_json(inputs, None, ignored)
        if isinstance(inputs, (str, Path)):
            path = Path(inputs)
            if path.is_dir():
                out: List[Unit] = []
                for f in sorted(path.rglob("*.json")):
                    out.extend(self._read(f, ignored))
                return out
            if path.is_file():
                return self._read(path, ignored)
            raise StacError(str(path), "no such file or folder")
        if isinstance(inputs, Iterable):
            out = []
            for one in inputs:
                out.extend(self.units(one, ignored))
            return out
        raise TypeError(f"items must be a dict, a path, or a list of them, got {type(inputs).__name__}")

    def parse(self, unit: Unit) -> Scene:
        return parse_item(unit.data, unit.file)

    @staticmethod
    def _from_json(data: Any, path: Optional[str], ignored: List[str]) -> List[Unit]:
        kind = data.get("type") if isinstance(data, dict) else None
        where = path or "<dict>"
        if kind == "Feature":
            return [Unit(data, where, path)]
        if kind == "FeatureCollection":
            features = data.get("features")
            if not isinstance(features, list):
                raise StacError(where, "FeatureCollection has no features list")
            return [Unit(f, where, path) for f in features]
        if kind in ("Catalog", "Collection") and path is not None:
            ignored.append(path)
            return []
        raise StacError(where, f"not a STAC Item or ItemCollection (type {kind!r})")

    def _read(self, path: Path, ignored: List[str]) -> List[Unit]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StacError(str(path), f"cannot read JSON: {exc}") from exc
        return self._from_json(data, str(path), ignored)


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
    r = StacReader().ingest(kg, items, replace=replace, on_error=on_error, timestamp=timestamp)
    return StacIngest(r.scenes, r.facts, r.skipped, r.ignored)
