"""Footprints and areas of interest as WGS84 polygons (FR-C1).

An Area is a Polygon or MultiPolygon in WGS84 longitude/latitude, read from
GeoJSON or WKT. In the graph it is a Geometry entity named by its canonical
GeoJSON text, linked with HAS_GEOMETRY from a Footprint or an AreaOfInterest.
The same polygon gives the same text whether it came as GeoJSON or WKT, with
integer or decimal coordinates.

Checked: every ring is closed, has at least 4 positions and 3 distinct ones,
encloses an area, and every coordinate is a finite longitude in [-180, 180]
and latitude in [-90, 90]. Heights (a third coordinate) are dropped:
footprints are 2D. Not checked: self-intersection, and polygons that cross
the antimeridian (split them, as RFC 7946 asks).

Juuri has no geometry literal yet (gap 2), so this lives in juSAR until it does.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple, Union

from juuri import TripleStore

Position = Tuple[float, float]
Ring = Tuple[Position, ...]
PolygonCoords = Tuple[Ring, ...]


class GeometryError(ValueError):
    """A geometry that is not a valid WGS84 Polygon or MultiPolygon."""


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GeometryError(f"coordinate {value!r} is not a number")
    number = float(value)
    if not math.isfinite(number):
        raise GeometryError(f"coordinate {value!r} is not finite")
    return number


def _position(p: Any) -> Position:
    if not isinstance(p, (list, tuple)) or len(p) not in (2, 3):
        raise GeometryError(f"geometry position must be [lon, lat] or [lon, lat, height], got {p!r}")
    lon, lat = _number(p[0]), _number(p[1])
    if len(p) == 3:
        _number(p[2])
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise GeometryError(f"geometry position {list(p)!r} is outside WGS84 lon/lat ranges")
    return lon, lat


def _ring(raw: Any) -> Ring:
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        raise GeometryError("a linear ring needs at least 4 positions")
    ring = tuple(_position(p) for p in raw)
    if ring[0] != ring[-1]:
        raise GeometryError("a linear ring must end at its first position")
    if len(set(ring)) < 3:
        raise GeometryError("a linear ring needs at least 3 distinct positions")
    twice_area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:]))
    if twice_area == 0:
        raise GeometryError("a linear ring must enclose an area (its positions are on one line)")
    return ring


def _polygon(raw: Any) -> PolygonCoords:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise GeometryError("a Polygon needs at least one linear ring")
    return tuple(_ring(r) for r in raw)


@dataclass(frozen=True)
class Area:
    """A WGS84 Polygon or MultiPolygon. polygons: each polygon is its rings, the first one the outer ring.

    multi: the source declared a MultiPolygon. A one-part MultiPolygon stays a MultiPolygon.
    """

    polygons: Tuple[PolygonCoords, ...]
    multi: bool = False

    def __post_init__(self) -> None:
        if not self.polygons:
            raise GeometryError("an Area needs at least one polygon")

    @property
    def kind(self) -> str:
        """ "MultiPolygon" if declared so or with several polygons, else "Polygon"."""
        return "MultiPolygon" if self.multi or len(self.polygons) > 1 else "Polygon"

    # -- reading --

    @classmethod
    def from_geojson(cls, value: Any) -> "Area":
        """From a GeoJSON Polygon or MultiPolygon, a Feature holding one, or a FeatureCollection of them
        (its polygons together, as one MultiPolygon). value: a dict or JSON text."""
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise GeometryError(f"not GeoJSON text: {exc}") from exc
        if not isinstance(value, dict):
            raise GeometryError(f"geometry must be a GeoJSON object, got {value!r}")
        kind = value.get("type")
        if kind == "Feature":
            if value.get("geometry") is None:
                raise GeometryError("the Feature has no geometry")
            return cls.from_geojson(value["geometry"])
        if kind == "FeatureCollection":
            features = value.get("features")
            if not isinstance(features, list) or not features:
                raise GeometryError("the FeatureCollection has no features")
            parts = [cls.from_geojson(f) for f in features]
            return cls(tuple(p for a in parts for p in a.polygons), multi=len(parts) > 1 or parts[0].multi)
        coords = value.get("coordinates")
        if kind == "Polygon":
            return cls((_polygon(coords),))
        if kind == "MultiPolygon":
            if not isinstance(coords, (list, tuple)) or not coords:
                raise GeometryError("a MultiPolygon needs at least one polygon")
            return cls(tuple(_polygon(p) for p in coords), multi=True)
        raise GeometryError(f"geometry type {kind!r} is not supported: footprints must be Polygon or MultiPolygon")

    @classmethod
    def from_wkt(cls, text: str) -> "Area":
        """From WKT POLYGON or MULTIPOLYGON ("x y" is "lon lat"). An EWKT "SRID=4326;" prefix is allowed."""
        if not isinstance(text, str):
            raise GeometryError(f"WKT must be a string, got {text!r}")
        body = text.strip()
        srid = re.match(r"(?i)^SRID=(\d+);", body)
        if srid:
            if srid.group(1) != "4326":
                raise GeometryError(f"WKT SRID={srid.group(1)} is not WGS84 (4326)")
            body = body[srid.end():].strip()
        head = re.match(r"(?i)^(MULTIPOLYGON|POLYGON)\s*(Z|M|ZM)?\s*", body)
        if not head:
            word = body.split("(")[0].strip() or body[:20]
            raise GeometryError(f"WKT type {word!r} is not supported: use POLYGON or MULTIPOLYGON")
        if head.group(2):
            raise GeometryError(f"WKT {head.group(0).strip()} is not supported: give 2D lon/lat")
        rest = body[head.end():]
        if rest.strip().upper() == "EMPTY":
            raise GeometryError("WKT geometry is EMPTY")
        nested, end = _wkt_list(rest, 0)
        if rest[end:].strip():
            raise GeometryError(f"unexpected text after WKT geometry: {rest[end:].strip()[:30]!r}")
        if head.group(1).upper() == "POLYGON":
            return cls((_polygon(nested),))
        if not nested:
            raise GeometryError("a MultiPolygon needs at least one polygon")
        return cls(tuple(_polygon(p) for p in nested), multi=True)

    @classmethod
    def parse(cls, value: Any) -> "Area":
        """From an Area, a GeoJSON dict, GeoJSON or WKT text, or a path to a .geojson, .json or .wkt file."""
        if isinstance(value, Area):
            return value
        if isinstance(value, dict):
            return cls.from_geojson(value)
        if isinstance(value, Path) or (isinstance(value, str) and value.strip().lower().endswith(
                (".geojson", ".json", ".wkt"))):
            path = Path(value)
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise GeometryError(f"cannot read {path}: {exc}") from exc
            return cls.from_wkt(text) if path.suffix.lower() == ".wkt" else cls.from_geojson(text)
        if isinstance(value, str):
            return cls.from_geojson(value) if value.lstrip().startswith("{") else cls.from_wkt(value)
        raise GeometryError(f"cannot read an area from {type(value).__name__}: pass GeoJSON, WKT or a file path")

    # -- writing --

    def to_geojson(self) -> dict:
        """The GeoJSON geometry, coordinates as [lon, lat] lists of floats."""
        polys = [[[list(p) for p in ring] for ring in poly] for poly in self.polygons]
        if self.kind == "Polygon":
            return {"type": "Polygon", "coordinates": polys[0]}
        return {"type": "MultiPolygon", "coordinates": polys}

    def to_wkt(self) -> str:
        """WKT, e.g. "POLYGON ((-80.1 43.2, -78.6 43.4, ...))". Coordinates are written as Python floats."""
        def ring(r: Ring) -> str:
            return "(" + ", ".join(f"{x!r} {y!r}" for x, y in r) + ")"

        def poly(p: PolygonCoords) -> str:
            return "(" + ", ".join(ring(r) for r in p) + ")"

        if self.kind == "Polygon":
            return "POLYGON " + poly(self.polygons[0])
        return "MULTIPOLYGON (" + ", ".join(poly(p) for p in self.polygons) + ")"

    @property
    def text(self) -> str:
        """The canonical text, used as the name of the Geometry entity."""
        return json.dumps(self.to_geojson(), separators=(",", ":"), sort_keys=True)

    @property
    def bbox(self) -> Tuple[float, float, float, float]:
        """(min lon, min lat, max lon, max lat) of the outer rings."""
        xs = [x for poly in self.polygons for x, _ in poly[0]]
        ys = [y for poly in self.polygons for _, y in poly[0]]
        return min(xs), min(ys), max(xs), max(ys)


def _wkt_list(text: str, i: int) -> Tuple[list, int]:
    """Parse "( ... )" starting at text[i]: nested lists of lists, or of positions. Returns (value, index after)."""
    i = _skip(text, i)
    if i >= len(text) or text[i] != "(":
        raise GeometryError(f"expected '(' in WKT at {text[i:i + 20]!r}")
    i += 1
    items: list = []
    while True:
        i = _skip(text, i)
        if i < len(text) and text[i] == "(":
            item, i = _wkt_list(text, i)
        else:
            m = re.compile(r"([^,()]+)").match(text, i)
            if not m:
                raise GeometryError(f"expected a position in WKT at {text[i:i + 20]!r}")
            parts = m.group(1).split()
            try:
                item = [float(x) for x in parts]
            except ValueError as exc:
                raise GeometryError(f"WKT position {m.group(1).strip()!r} is not 'lon lat'") from exc
            if len(item) != 2:
                raise GeometryError(f"WKT position {m.group(1).strip()!r} is not 'lon lat'")
            i = m.end()
        items.append(item)
        i = _skip(text, i)
        if i < len(text) and text[i] == ",":
            i += 1
            continue
        if i < len(text) and text[i] == ")":
            return items, i + 1
        raise GeometryError(f"expected ',' or ')' in WKT at {text[i:i + 20]!r}")


def _skip(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


AreaLike = Union[Area, dict, str, Path]


def aoi(value: AreaLike) -> Area:
    """An area of interest from GeoJSON (dict, text or .geojson/.json file) or WKT (text or .wkt file)."""
    return Area.parse(value)


def add_aoi(kg: TripleStore, name: str, area: AreaLike, source: Optional[str] = None) -> Area:
    """Store an area of interest: `name` (an AreaOfInterest) HAS_GEOMETRY its canonical polygon.

    source: the provenance source (default: "aoi:<name>"). Adding the same name again replaces its polygon.
    Returns the Area.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("an AOI needs a non-empty name")
    shape = Area.parse(area)
    if kg.schema is None or "HAS_GEOMETRY" not in kg.schema.relations:
        raise ValueError("the store has no SAR v2 schema; create it with jusar.sar_schema() or run jusar.upgrade(kg)")
    known = kg.type_of(name)
    if known is not None and known != "AreaOfInterest":
        raise ValueError(f"'{name}' is already a {known}, not an AreaOfInterest")
    source = source or f"aoi:{name}"
    if source in kg.sources():
        kg.remove_source(source)
    kg.add(name, "HAS_GEOMETRY", shape.text, subject_type="AreaOfInterest", object_type="Geometry",
           source=source, confidence=1.0)
    return shape


def geometry_of(kg: TripleStore, entity: str) -> Optional[Area]:
    """The polygon of an entity with HAS_GEOMETRY (an AOI or a footprint), or None if it has none."""
    texts = sorted({t[2] for t in kg.find(entity, "HAS_GEOMETRY", inferred=False)})
    areas = {Area.parse(t) for t in texts}            # one polygon stated as GeoJSON and as WKT is one geometry
    if len(areas) > 1:
        raise GeometryError(f"'{entity}' has {len(areas)} geometries; HAS_GEOMETRY is functional, "
                            "see jusar.conflicts()")
    return next(iter(areas)) if areas else None


def footprint_of(kg: TripleStore, acquisition: str) -> Optional[Area]:
    """The footprint polygon of an acquisition (through COVERS), or None. Several footprints are combined."""
    polygons: List[PolygonCoords] = []
    for _, _, footprint in sorted(kg.find(acquisition, "COVERS", inferred=False)):
        area = geometry_of(kg, footprint)
        if area is not None:
            polygons.extend(area.polygons)
    if not polygons:
        return None
    return Area(tuple(polygons), multi=len(polygons) > 1)


def footprints(kg: TripleStore) -> Sequence[Tuple[str, Area]]:
    """Every acquisition with a footprint, as (acquisition, Area), sorted by acquisition."""
    acquisitions = sorted({t[0] for t in kg.find(predicate="COVERS", inferred=False)})
    out = []
    for acq in acquisitions:
        area = footprint_of(kg, acq)
        if area is not None:
            out.append((acq, area))
    return out
