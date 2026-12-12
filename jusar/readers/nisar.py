"""NISAR granule metadata ingest (FR-B7). No LLM is called.

Reads the UMM-G JSON that NASA CMR serves for every NISAR granule
(https://cmr.earthdata.nasa.gov/search/granules.umm_json?short_name=NISAR_L1_RSLC_V1):
a CMR search response, one CMR item ({"meta", "umm"}), a bare UMM-G record,
a JSON file of any of these, a folder of such files (sorted), or a list.

  GranuleUR                                   scene ID
  Platforms / Instruments                     platform "nisar"; L-SAR gives L-band, S-SAR gives S-band
  AdditionalAttributes PRODUCT_TYPE           RSLC, GSLC or GCOV
  FREQUENCY_<A|B>_POLARIZATION                polarizations of every listed frequency
  ASCENDING_DESCENDING, TRACK_NUMBER          orbit state, track "nisar/track/<n>"
  OrbitCalculatedSpatialDomains OrbitNumber   orbit "nisar/orbit/<n>"
  TemporalExtent RangeDateTime                start and end time
  SpatialExtent GPolygons                     footprint

NISAR has no named imaging mode in this metadata, so no IN_MODE fact is made.
Pair products (RIFG, RUNW, GUNW, ROFF, GOFF) come from two acquisitions and are
rejected: the one-acquisition scene model does not describe them.
"""

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from juuri import TripleStore

from .base import Ingest, Reader, Unit, register
from .common import ReaderError, Scene
from .scene import SceneBuilder

SINGLE_PRODUCTS: Tuple[str, ...] = ("RSLC", "GSLC", "GCOV")
PAIR_PRODUCTS: Tuple[str, ...] = ("RIFG", "RUNW", "GUNW", "ROFF", "GOFF")
INSTRUMENT_BANDS: Dict[str, str] = {"L-SAR": "L", "S-SAR": "S"}


class NisarError(ReaderError):
    """NISAR granule metadata that cannot be ingested. `where` names the file or granule."""


def _attrs(umm: Dict[str, Any], where: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for a in umm.get("AdditionalAttributes") or []:
        if not isinstance(a, dict) or not isinstance(a.get("Name"), str) or not isinstance(a.get("Values"), list):
            raise NisarError(where, f"malformed AdditionalAttributes entry {a!r}")
        out[a["Name"]] = a["Values"]
    return out


def _one(attrs: Dict[str, List[str]], name: str, where: str) -> str:
    values = attrs.get(name)
    if not values or len(values) != 1 or not isinstance(values[0], str):
        raise NisarError(where, f"AdditionalAttributes {name} must have one value, got {values!r}")
    return values[0]


def _footprint(umm: Dict[str, Any], where: str) -> Optional[Dict[str, Any]]:
    geometry = ((umm.get("SpatialExtent") or {}).get("HorizontalSpatialDomain") or {}).get("Geometry") or {}
    polygons = []
    for gp in geometry.get("GPolygons") or []:
        if gp.get("ExclusiveZone"):
            raise NisarError(where, "GPolygon holes (ExclusiveZone) are not supported")
        points = (gp.get("Boundary") or {}).get("Points") or []
        try:
            ring = [[float(p["Longitude"]), float(p["Latitude"])] for p in points]
        except (KeyError, TypeError, ValueError) as exc:
            raise NisarError(where, f"GPolygon point is not {{Latitude, Longitude}}: {exc}") from exc
        if ring and ring[0] != ring[-1]:
            ring.append(list(ring[0]))
        polygons.append([ring])
    if not polygons:
        return None
    if len(polygons) == 1:
        return {"type": "Polygon", "coordinates": polygons[0]}
    return {"type": "MultiPolygon", "coordinates": polygons}


def parse_granule(record: Any, path: Optional[str] = None) -> Scene:
    """Turn one NISAR UMM-G record (or CMR item) into a scene (ID, facts), without touching any store."""
    where = path or "<dict>"
    umm = record.get("umm", record) if isinstance(record, dict) else None
    if not isinstance(umm, dict) or not isinstance(umm.get("GranuleUR"), str):
        raise NisarError(where, "not a UMM-G granule record (no GranuleUR)")
    granule = umm["GranuleUR"]
    where = f"{path}#{granule}" if path else granule
    spec = (umm.get("MetadataSpecification") or {}).get("Name")
    if spec != "UMM-G":
        raise NisarError(where, f"MetadataSpecification Name is {spec!r}, not 'UMM-G'")
    collection = (umm.get("CollectionReference") or {}).get("ShortName", "")
    if not isinstance(collection, str) or not collection.startswith("NISAR_"):
        raise NisarError(where, f"collection {collection!r} is not a NISAR collection")
    platforms = umm.get("Platforms") or []
    if len(platforms) != 1 or platforms[0].get("ShortName") != "NISAR":
        raise NisarError(where, f"Platforms must be one NISAR platform, got {[p.get('ShortName') for p in platforms]}")
    instruments = [i.get("ShortName") for i in platforms[0].get("Instruments") or []]
    if len(instruments) != 1 or instruments[0] not in INSTRUMENT_BANDS:
        raise NisarError(where, f"instrument must be one of {sorted(INSTRUMENT_BANDS)}, got {instruments}")

    attrs = _attrs(umm, where)
    ptype = _one(attrs, "PRODUCT_TYPE", where)
    if ptype in PAIR_PRODUCTS:
        raise NisarError(where, f"{ptype} is a pair product made from two acquisitions; only {list(SINGLE_PRODUCTS)} "
                                "are supported")

    chunk = f"{path}#{granule}" if path else None
    scene = SceneBuilder(granule, NisarError, where, chunk=chunk)
    scene.platform("nisar")
    scene.band(INSTRUMENT_BANDS[instruments[0]])
    scene.product_type(ptype)

    frequencies = attrs.get("FREQUENCIES")
    if not frequencies:
        raise NisarError(where, "AdditionalAttributes FREQUENCIES is missing")
    pols: List[str] = []
    for f in frequencies:
        for pol in attrs.get(f"FREQUENCY_{f}_POLARIZATION") or []:
            if pol not in pols:
                pols.append(pol)
    if not pols:
        raise NisarError(where, f"no FREQUENCY_<X>_POLARIZATION for frequencies {frequencies}")
    scene.polarizations(pols)

    scene.orbit_state(_one(attrs, "ASCENDING_DESCENDING", where))
    track = _one(attrs, "TRACK_NUMBER", where)
    if not track.isdigit():
        raise NisarError(where, f"TRACK_NUMBER must be a whole number, got {track!r}")
    scene.track("nisar", int(track))
    orbits = umm.get("OrbitCalculatedSpatialDomains") or []
    numbers = sorted({o.get("OrbitNumber") for o in orbits if isinstance(o, dict) and "OrbitNumber" in o})
    if len(numbers) > 1:
        raise NisarError(where, f"granule spans several orbits {numbers}")
    if numbers:
        scene.orbit("nisar", numbers[0])

    span = (umm.get("TemporalExtent") or {}).get("RangeDateTime") or {}
    if "BeginningDateTime" not in span:
        raise NisarError(where, "TemporalExtent RangeDateTime has no BeginningDateTime")
    scene.starts_at(span["BeginningDateTime"], field="BeginningDateTime")
    if "EndingDateTime" in span:
        scene.ends_at(span["EndingDateTime"], field="EndingDateTime")

    geometry = _footprint(umm, where)
    if geometry is not None:
        scene.footprint(geometry)
    return scene.build()


def _records(data: Any, path: Optional[str]) -> List[Unit]:
    where = path or "<dict>"
    if isinstance(data, dict) and isinstance(data.get("items"), list) and "hits" in data:
        return [Unit(item, where, path) for item in data["items"]]          # a CMR search response
    if isinstance(data, dict):
        return [Unit(data, where, path)]
    if isinstance(data, list):
        return [Unit(item, where, path) for item in data]
    raise NisarError(where, f"not a UMM-G record or CMR response, got {type(data).__name__}")


@register
class NisarReader(Reader):
    """NISAR granule metadata as UMM-G JSON from NASA CMR."""

    name = "nisar"
    error = NisarError

    def units(self, inputs: Any, ignored: List[str]) -> Iterable[Unit]:
        if isinstance(inputs, (str, Path)):
            path = Path(inputs)
            if path.is_dir():
                out: List[Unit] = []
                for f in sorted(path.rglob("*.json")):
                    out.extend(self._read(f))
                return out
            if path.is_file():
                return self._read(path)
            raise NisarError(str(path), "no such file or folder")
        if isinstance(inputs, dict):
            return _records(inputs, None)
        if isinstance(inputs, (list, tuple)):
            out = []
            for one in inputs:
                out.extend(self.units(one, ignored))
            return out
        raise TypeError(f"granules must be a dict, a path, or a list of them, got {type(inputs).__name__}")

    def parse(self, unit: Unit) -> Scene:
        return parse_granule(unit.data, unit.file)

    @staticmethod
    def _read(path: Path) -> List[Unit]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NisarError(str(path), f"cannot read JSON: {exc}") from exc
        return _records(data, str(path))


def ingest_nisar(kg: TripleStore, granules: Any, replace: bool = True, on_error: str = "raise",
                 timestamp: Optional[str] = None) -> Ingest:
    """Ingest NISAR granule metadata (UMM-G JSON from NASA CMR) into `kg`. No LLM is called.

    granules: a CMR search response, a CMR item, a UMM-G record, a JSON file of these,
        a folder of such files (sorted), or a list. Options as in Reader.ingest().
    """
    return NisarReader().ingest(kg, granules, replace=replace, on_error=on_error, timestamp=timestamp)
