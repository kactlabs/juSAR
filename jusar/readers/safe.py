"""Deterministic Sentinel-1 SAFE ingest (FR-B2). No LLM is called.

Reads manifest.safe and every product annotation it lists (annotation/*.xml):

  manifest.safe   mission and platform (safe:platform), mode (s1sarl1:mode),
                  polarisations, product type, absolute and relative orbit,
                  pass, start and stop time, footprint (gml:coordinates)
  annotation XML  adsHeader (checked against the manifest), pass, and
                  radarFrequency, which gives the band

Each product becomes the same entities as a STAC Item, so a scene read from
STAC and from SAFE has one shape:
  <id>               Product      HAS_PRODUCT_TYPE, DERIVED_FROM <id>#acquisition
  <id>#acquisition   Acquisition  IN_MODE, IN_BAND, HAS_POLARIZATION, HAS_ORBIT_STATE, ON_TRACK,
                                  ON_ORBIT, ACQUIRED_BY, STARTS_AT, ENDS_AT, COVERS
  <id>#footprint     Footprint    HAS_GEOMETRY <canonical GeoJSON>
  <platform>         Platform     PART_OF <mission>
<id> is the product name: the .SAFE folder name without ".SAFE".

SAFE times carry no offset; the Sentinel-1 product specification defines them
as UTC, so they are read as UTC.

XML is parsed with the standard library, which does not resolve external
entities. Only read SAFE products from sources you trust.

Provenance on every fact: source = the product ID, chunk_id = the file the
fact was read from, confidence 1.0.
"""

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from juuri import TripleStore

from ..ontology.mapping import MappingError, band_for_frequency, stac_class
from ..ontology.sar import MODES, POLARIZATIONS, PRODUCT_TYPES, band_class
from .common import Fact, ReaderError, Scene, add_scenes, check_on_error, check_schema, plan
from .stac import canonical_geometry, instant_key, utc_instant

PathLike = Union[str, Path]

NS = {
    "xfdu": "urn:ccsds:schema:xfdu:1",
    "safe": "http://www.esa.int/safe/sentinel-1.0",
    "s1": "http://www.esa.int/safe/sentinel-1.0/sentinel-1",
    "s1sarl1": "http://www.esa.int/safe/sentinel-1.0/sentinel-1/sar/level-1",
    "gml": "http://www.opengis.net/gml",
}
WGS84 = ("http://www.opengis.net/gml/srs/epsg.xml#4326", "EPSG:4326", "urn:ogc:def:crs:EPSG::4326")
_NO_OFFSET = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$")


class SafeError(ReaderError):
    """A SAFE product that cannot be ingested. `where` names the file or product."""


@dataclass(frozen=True)
class SafeIngest:
    """What ingest_safe() did.

    products: IDs of the products ingested, in ingest order.
    facts: facts added.
    skipped: (where, reason) for each product left out with on_error="skip".
    """

    products: Tuple[str, ...]
    facts: int
    skipped: Tuple[Tuple[str, str], ...]


class _Product:
    """A .SAFE folder or a zip holding one. read() takes a path relative to the product root."""

    def __init__(self, label: str, product_id: str, root: Optional[Path] = None,
                 zf: Optional[zipfile.ZipFile] = None, prefix: str = "") -> None:
        self.label, self.product_id, self.root, self.zf, self.prefix = label, product_id, root, zf, prefix

    def where(self, rel: str) -> str:
        if self.zf is not None:
            return f"{self.label}!/{self.prefix}{rel}"
        return str(self.root / rel)

    def read(self, rel: str) -> bytes:
        try:
            if self.zf is not None:
                return self.zf.read(self.prefix + rel)
            return (self.root / rel).read_bytes()
        except (OSError, KeyError) as exc:
            raise SafeError(self.where(rel), f"cannot read file: {exc}") from exc


def _product_id(name: str, where: str) -> str:
    if not name.endswith(".SAFE") or len(name) == len(".SAFE"):
        raise SafeError(where, f"a SAFE product folder name must end in .SAFE, got {name!r}")
    return name[:-len(".SAFE")]


def _open_zip(path: Path) -> _Product:
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SafeError(str(path), f"cannot open zip: {exc}") from exc
    manifests = sorted(n for n in zf.namelist()
                       if PurePosixPath(n).name == "manifest.safe" and len(PurePosixPath(n).parts) == 2)
    if len(manifests) != 1:
        zf.close()
        raise SafeError(str(path), f"a SAFE zip must hold exactly one <name>.SAFE/manifest.safe, found {manifests}")
    folder = PurePosixPath(manifests[0]).parts[0]
    return _Product(str(path), _product_id(folder, str(path)), zf=zf, prefix=folder + "/")


def _find(path: Path) -> List[_Product]:
    if path.is_file() and path.name == "manifest.safe":
        return [_Product(str(path.parent), _product_id(path.parent.name, str(path)), root=path.parent)]
    if path.is_file() and path.suffix.lower() == ".zip":
        return [_open_zip(path)]
    if path.is_dir() and (path / "manifest.safe").is_file():
        return [_Product(str(path), _product_id(path.name, str(path)), root=path)]
    if path.is_dir():
        found: List[_Product] = []
        for child in sorted(path.iterdir()):
            if (child.is_dir() and child.name.endswith(".SAFE")) or \
                    (child.is_file() and child.suffix.lower() == ".zip"):
                found.extend(_find(child))
        return found
    if path.exists():
        raise SafeError(str(path), "not a .SAFE folder, a manifest.safe, a SAFE zip, or a folder of them")
    raise SafeError(str(path), "no such file or folder")


def _collect(products: Any) -> List[_Product]:
    if isinstance(products, (str, Path)):
        return _find(Path(products))
    if isinstance(products, (list, tuple)):
        out: List[_Product] = []
        for one in products:
            out.extend(_collect(one))
        return out
    raise TypeError(f"products must be a path or a list of paths, got {type(products).__name__}")


def _parse_xml(data: bytes, where: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise SafeError(where, f"invalid XML: {exc}") from exc


def _text(root: ET.Element, path: str, where: str, required: bool = True) -> Optional[str]:
    node = root.find(path, NS)
    value = node.text.strip() if node is not None and node.text is not None else ""
    if not value:
        if required:
            raise SafeError(where, f"missing {path}")
        return None
    return value


def _int(root: ET.Element, path: str, where: str) -> int:
    value = _text(root, path, where)
    if not value.isdigit():
        raise SafeError(where, f"{path} must be a whole number >= 0, got {value!r}")
    return int(value)


def _metadata(manifest: ET.Element, object_id: str) -> Optional[ET.Element]:
    return manifest.find(f"metadataSection/metadataObject[@ID='{object_id}']/metadataWrap/xmlData")


def _utc(value: str, where: str, field: str) -> str:
    # SAFE times have no offset and are UTC by the product specification.
    if _NO_OFFSET.match(value):
        value += "Z"
    return utc_instant(value, where, field, SafeError)


def _footprint(xml: ET.Element, where: str) -> Optional[str]:
    polygons = []
    for fp in xml.findall("safe:frameSet/safe:frame/safe:footPrint", NS):
        srs = fp.get("srsName")
        if srs not in WGS84:
            raise SafeError(where, f"footprint srsName {srs!r} is not WGS84 (EPSG:4326)")
        coords = _text(fp, "gml:coordinates", where)
        ring = []
        for pair in coords.split():
            parts = pair.split(",")
            try:
                lat, lon = (float(x) for x in parts)
            except ValueError as exc:
                raise SafeError(where, f"footprint coordinate {pair!r} is not 'lat,lon'") from exc
            ring.append([lon, lat])
        if len({tuple(p) for p in ring}) < 3:
            raise SafeError(where, f"footprint needs at least 3 distinct points, got {coords!r}")
        if ring[0] != ring[-1]:
            ring.append(list(ring[0]))
        polygons.append([ring])
    if not polygons:
        return None
    geometry = ({"type": "Polygon", "coordinates": polygons[0]} if len(polygons) == 1
                else {"type": "MultiPolygon", "coordinates": polygons})
    return canonical_geometry(geometry, where, SafeError)


def _vocab(value: str, allowed: Sequence[str], what: str, where: str) -> str:
    if value not in allowed:
        raise SafeError(where, f"{what} {value!r} has no juSAR class; known: {sorted(allowed)}")
    return value


def _annotations(manifest: ET.Element) -> List[str]:
    hrefs = []
    for obj in manifest.findall("dataObjectSection/dataObject[@repID='s1Level1ProductSchema']"):
        loc = obj.find("byteStream/fileLocation")
        href = loc.get("href") if loc is not None else None
        if href:
            hrefs.append(str(PurePosixPath(href)))
    return sorted(hrefs)


def parse_product(product: _Product, annotations: bool = True) -> Scene:
    """Turn one SAFE product into facts, without touching any store. Raises SafeError."""
    pid = product.product_id
    mwhere = product.where("manifest.safe")
    manifest = _parse_xml(product.read("manifest.safe"), mwhere)
    if manifest.tag != f"{{{NS['xfdu']}}}XFDU":
        raise SafeError(mwhere, "not a SAFE manifest (no xfdu:XFDU root)")

    platform_xml = _metadata(manifest, "platform")
    info = _metadata(manifest, "generalProductInformation")
    period = _metadata(manifest, "acquisitionPeriod")
    orbit = _metadata(manifest, "measurementOrbitReference")
    frames = _metadata(manifest, "measurementFrameSet")
    for name, node in (("platform", platform_xml), ("generalProductInformation", info),
                       ("acquisitionPeriod", period), ("measurementOrbitReference", orbit)):
        if node is None:
            raise SafeError(mwhere, f"manifest has no '{name}' metadata object")

    family = _text(platform_xml, "safe:platform/safe:familyName", mwhere)
    if family != "SENTINEL-1":
        raise SafeError(mwhere, f"platform family {family!r} is not SENTINEL-1; only Sentinel-1 SAFE is supported")
    number = _text(platform_xml, "safe:platform/safe:number", mwhere)
    mission, platform = family.lower(), f"{family.lower()}{number.lower()}"
    mode = _vocab(_text(platform_xml, "safe:platform/safe:instrument/safe:extension/s1sarl1:instrumentMode/"
                                      "s1sarl1:mode", mwhere), MODES, "mode", mwhere)

    product_info = info.find("s1sarl1:standAloneProductInformation", NS)
    if product_info is None:
        raise SafeError(mwhere, "manifest has no s1sarl1:standAloneProductInformation")
    ptype = _vocab(_text(product_info, "s1sarl1:productType", mwhere), PRODUCT_TYPES, "product type", mwhere)
    pols = [p.text.strip() for p in product_info.findall("s1sarl1:transmitterReceiverPolarisation", NS)
            if p.text and p.text.strip()]
    if len(set(pols)) != len(pols):
        raise SafeError(mwhere, f"polarisations repeat: {pols}")
    for p in pols:
        _vocab(p, POLARIZATIONS, "polarisation", mwhere)

    start = _utc(_text(period, "safe:acquisitionPeriod/safe:startTime", mwhere), mwhere, "startTime")
    stop = _utc(_text(period, "safe:acquisitionPeriod/safe:stopTime", mwhere), mwhere, "stopTime")
    if instant_key(start, mwhere, "startTime", SafeError) > instant_key(stop, mwhere, "stopTime", SafeError):
        raise SafeError(mwhere, "startTime is after stopTime")

    ref = orbit.find("safe:orbitReference", NS)
    if ref is None:
        raise SafeError(mwhere, "manifest has no safe:orbitReference")
    abs_orbit = _int(ref, "safe:orbitNumber[@type='start']", mwhere)
    rel_orbit = _int(ref, "safe:relativeOrbitNumber[@type='start']", mwhere)
    pass_raw = _text(ref, "safe:extension/s1:orbitProperties/s1:pass", mwhere)
    try:
        state = stac_class("sat:orbit_state", pass_raw.lower())
    except MappingError as exc:
        raise SafeError(mwhere, f"pass {pass_raw!r} is not an orbit state") from exc

    acq, footprint = f"{pid}#acquisition", f"{pid}#footprint"
    facts: List[Fact] = [
        (pid, "DERIVED_FROM", acq, "Product", "Acquisition", mwhere),
        (pid, "HAS_PRODUCT_TYPE", ptype, None, ptype, mwhere),
        (acq, "ACQUIRED_BY", platform, None, "Platform", mwhere),
        (platform, "PART_OF", mission, None, "Mission", mwhere),
        (acq, "IN_MODE", mode, None, mode, mwhere),
    ]
    facts += [(acq, "HAS_POLARIZATION", p, None, p, mwhere) for p in pols]
    facts += [
        (acq, "HAS_ORBIT_STATE", pass_raw.lower(), None, state, mwhere),
        (acq, "ON_TRACK", f"{mission}/track/{rel_orbit}", None, "Track", mwhere),
        (acq, "ON_ORBIT", f"{platform}/orbit/{abs_orbit}", None, "Orbit", mwhere),
        (acq, "STARTS_AT", start, None, "Instant", mwhere),
        (acq, "ENDS_AT", stop, None, "Instant", mwhere),
    ]
    geometry = _footprint(frames, mwhere) if frames is not None else None
    if geometry is not None:
        facts.append((acq, "COVERS", footprint, None, "Footprint", mwhere))
        facts.append((footprint, "HAS_GEOMETRY", geometry, None, "Geometry", mwhere))

    if annotations:
        hrefs = _annotations(manifest)
        if not hrefs:
            raise SafeError(mwhere, "manifest lists no product annotation; pass annotations=False to read "
                                    "the manifest only")
        bands: Dict[str, str] = {}
        for href in hrefs:
            awhere = product.where(href)
            ann = _parse_xml(product.read(href), awhere)
            header = ann.find("adsHeader")
            if ann.tag != "product" or header is None:
                raise SafeError(awhere, "not a Sentinel-1 product annotation (no product/adsHeader)")
            checks = (("missionId", f"S1{number}"), ("productType", ptype), ("mode", mode))
            for tag, expected in checks:
                got = _text(header, tag, awhere)
                if got != expected:
                    raise SafeError(awhere, f"adsHeader {tag} {got!r} disagrees with the manifest ({expected!r})")
            pol = _text(header, "polarisation", awhere)
            if pol not in pols:
                raise SafeError(awhere, f"adsHeader polarisation {pol!r} is not in the manifest's {pols}")
            ann_pass = _text(ann, "generalAnnotation/productInformation/pass", awhere)
            if ann_pass.lower() != pass_raw.lower():
                raise SafeError(awhere, f"pass {ann_pass!r} disagrees with the manifest ({pass_raw!r})")
            freq = _text(ann, "generalAnnotation/productInformation/radarFrequency", awhere)
            try:
                ghz = float(freq) / 1e9
                bands[awhere] = band_for_frequency(ghz)
            except ValueError as exc:
                raise SafeError(awhere, f"radarFrequency {freq!r}: {exc}") from exc
        if len(set(bands.values())) != 1:
            raise SafeError(mwhere, f"annotations give different bands: {bands}")
        first_where, band = next(iter(bands.items()))
        facts.append((acq, "IN_BAND", f"{band}-band", None, band_class(band), first_where))
    return pid, facts


def ingest_safe(kg: TripleStore, products: Any, annotations: bool = True, replace: bool = True,
                on_error: str = "raise", timestamp: Optional[str] = None) -> SafeIngest:
    """Ingest Sentinel-1 SAFE products into `kg`. No LLM is called.

    products: a .SAFE folder, its manifest.safe, a zip holding one .SAFE
        folder, a folder of .SAFE folders and zips (in sorted order), or a list of these.
    annotations: read the product annotations listed in the manifest, which
        give the band and are checked against the manifest. False reads the
        manifest only, and no IN_BAND fact is added.
    replace: re-ingesting a product first removes the facts of its earlier
        ingest (its source is the product ID, the same as a STAC Item of that product).
    on_error: "raise" (default) stops before anything is added if any product
        is invalid; "skip" leaves invalid products out and lists them in `skipped`.
    timestamp: the provenance timestamp for every fact (default: now, UTC).
    """
    check_on_error(on_error)
    found = _collect(products)
    scenes: List[Scene] = []
    skipped: List[Tuple[str, str]] = []
    seen: Dict[str, str] = {}
    try:
        for product in found:
            try:
                if product.product_id in seen:
                    raise SafeError(product.label, f"product '{product.product_id}' appears twice "
                                                   f"(first in {seen[product.product_id]})")
                scene = parse_product(product, annotations)
            except SafeError as exc:
                if on_error == "raise":
                    raise
                skipped.append((exc.where, exc.reason))
                continue
            seen[product.product_id] = product.label
            scenes.append(scene)
    finally:
        for product in found:
            if product.zf is not None:
                product.zf.close()
    check_schema(kg, scenes, SafeError)
    scenes, rejected = plan(kg, scenes, replace, on_error, SafeError)
    skipped.extend(rejected)
    facts = add_scenes(kg, scenes, replace, timestamp)
    return SafeIngest(tuple(pid for pid, _ in scenes), facts, tuple(skipped))
