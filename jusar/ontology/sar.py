"""The SAR ontology (FR-A1 to FR-A4), declared once and exposed as a Juuri Module named "sar"."""

from typing import Dict, List, Tuple

from juuri import Module, SchemaBuilder

VERSION = "v1"

BANDS: Tuple[str, ...] = ("X", "C", "S", "L", "P")
POLARIZATIONS: Tuple[str, ...] = ("HH", "HV", "VH", "VV")
MODES: Tuple[str, ...] = ("Stripmap", "ScanSAR", "Spotlight", "IW", "EW", "SM", "WV")
PRODUCT_TYPES: Tuple[str, ...] = ("RAW", "SLC", "GRD")
DERIVED_PRODUCT_TYPES: Tuple[str, ...] = ("Interferogram", "Coherence", "Displacement")


def band_class(band: str) -> str:
    """Class name for a frequency band letter, e.g. "C" -> "CBand"."""
    if band not in BANDS:
        raise ValueError(f"unknown band '{band}', expected one of {list(BANDS)}")
    return f"{band}Band"


# class name -> parent class from CORE. Every other top-level class sits under Entity,
# so Entity-wide relations such as PART_OF and DERIVED_FROM accept it.
_PARENTS: Dict[str, str] = {
    "Acquisition": "Event",
    "Organization": "Agent",
    "Publication": "Document",
}

_CLASSES: Tuple[str, ...] = (
    "Mission", "Platform", "Sensor", "ImagingMode", "Acquisition", "Product", "ProductType",
    "FrequencyBand", "Polarization", "Orbit", "Track", "Frame", "Footprint", "AreaOfInterest",
    "GroundTarget", "ProcessingStep", "Algorithm", "Organization", "Publication",
)


def build() -> Module:
    """Build the `sar` module. It requires the Juuri `core` module."""
    b = SchemaBuilder(version=VERSION)
    for name in _CLASSES:
        b.cls(name, parent=_PARENTS.get(name, "Entity"))
    for band in BANDS:
        b.cls(band_class(band), parent="FrequencyBand")
    for pol in POLARIZATIONS:
        b.cls(pol, parent="Polarization")
    for mode in MODES:
        b.cls(mode, parent="ImagingMode")
    for ptype in PRODUCT_TYPES + DERIVED_PRODUCT_TYPES:
        b.cls(ptype, parent="ProductType")
    b.disjoint(*(band_class(x) for x in BANDS))
    b.disjoint(*POLARIZATIONS)

    b.relation("CARRIES", "Platform", "Sensor")
    # One platform per acquisition, one mode per acquisition (FR-A4).
    b.relation("ACQUIRED_BY", "Acquisition", "Platform", functional=True)
    b.relation("IN_MODE", "Acquisition", "ImagingMode", functional=True, max=1)
    b.relation("HAS_POLARIZATION", "Acquisition", "Polarization")
    b.relation("ON_TRACK", "Acquisition", "Track")
    b.relation("COVERS", "Acquisition", "Footprint")
    b.relation("DERIVED_FROM", "Entity", "Entity", transitive=True)
    b.relation("PROCESSED_WITH", "Product", "ProcessingStep")
    b.relation("OBSERVES", "Acquisition", "GroundTarget")
    b.relation("DETECTED", "Product", "Event")
    b.relation("PART_OF", "Entity", "Entity", transitive=True)
    b.relation("OPERATED_BY", "Platform", "Organization")
    b.relation("DESCRIBED_IN", "Entity", "Publication")
    # Needed to record band and product type from metadata (FR-B1); not named in FR-A3.
    b.relation("IN_BAND", "Acquisition", "FrequencyBand")
    b.relation("HAS_PRODUCT_TYPE", "Product", "ProductType")
    return b.module("sar", requires=["core"])


SAR: Module = build()

__all__: List[str] = ["SAR", "VERSION", "BANDS", "POLARIZATIONS", "MODES", "PRODUCT_TYPES",
                      "DERIVED_PRODUCT_TYPES", "band_class", "build"]
