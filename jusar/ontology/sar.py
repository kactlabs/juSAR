"""The SAR ontology (FR-A1 to FR-A4), declared once and exposed as a Juuri Module named "sar".

Each release adds to the one before. build("v1") always gives the v1 module
exactly as published, so stores made with it can be upgraded (FR-A7).
"""

from typing import Dict, List, Tuple

from juuri import Module, SchemaBuilder

VERSIONS: Tuple[str, ...] = ("v1", "v2", "v3")
VERSION = VERSIONS[-1]

BANDS: Tuple[str, ...] = ("X", "C", "S", "L", "P")
POLARIZATIONS: Tuple[str, ...] = ("HH", "HV", "VH", "VV")
MODES: Tuple[str, ...] = ("Stripmap", "ScanSAR", "Spotlight", "IW", "EW", "SM", "WV")
PRODUCT_TYPES: Tuple[str, ...] = ("RAW", "SLC", "GRD")
DERIVED_PRODUCT_TYPES: Tuple[str, ...] = ("Interferogram", "Coherence", "Displacement")
# v2: values of STAC sat:orbit_state, as classes.
ORBIT_STATES: Tuple[str, ...] = ("Ascending", "Descending", "Geostationary", "Crossing")
# v2: modes and product types of commercial and new missions (FR-B7), as {class: parent}.
# A vendor type that is a kind of an existing one has it as parent, so a query for SLC also finds RSLC.
MODES_V2: Dict[str, str] = {"SlidingSpotlight": "Spotlight"}            # Capella sliding_spotlight
PRODUCT_TYPES_V2: Dict[str, str] = {
    "GEC": "ProductType",    # Geocoded Ellipsoid Corrected (STAC product:type, Capella, Umbra)
    "GTC": "ProductType",    # Geocoded Terrain Corrected (STAC product:type)
    "GEO": "GTC",            # Capella: Geocoded Terrain Corrected
    "SICD": "SLC",           # Sensor Independent Complex Data (NGA format of a complex image; Capella, Umbra)
    "SIDD": "ProductType",   # Sensor Independent Derived Data (NGA format of a detected image)
    "CPHD": "ProductType",   # Compensated Phase History Data
    "RSLC": "SLC",           # NISAR Range Doppler Single Look Complex
    "GSLC": "SLC",           # NISAR Geocoded Single Look Complex
    "GCOV": "ProductType",   # NISAR Geocoded Polarimetric Covariance
}
ALL_MODES: Tuple[str, ...] = MODES + tuple(MODES_V2)
# v3: event kinds (FR-D5), as {name users type: class}.
EVENT_KINDS: Dict[str, str] = {"flood": "Flood", "oil spill": "OilSpill", "subsidence": "Subsidence",
                               "ship": "ShipDetection"}
# v2: numeric parameters (FR-C4). Each dimension is a Quantity class; each parameter is a functional relation.
DIMENSIONS: Tuple[str, ...] = ("Angle", "Length", "Frequency", "Duration", "Decibel", "Number")
PARAMETERS: Dict[str, str] = {
    "INCIDENCE_ANGLE": "Angle",
    "CENTER_FREQUENCY": "Frequency",
    "BANDWIDTH": "Frequency",
    "WAVELENGTH": "Length",
    "RESOLUTION_RANGE": "Length",
    "RESOLUTION_AZIMUTH": "Length",
    "PIXEL_SPACING_RANGE": "Length",
    "PIXEL_SPACING_AZIMUTH": "Length",
    "LOOKS_RANGE": "Number",
    "LOOKS_AZIMUTH": "Number",
    "LOOKS_EQUIVALENT_NUMBER": "Number",
    "NESZ": "Decibel",
    "PERPENDICULAR_BASELINE": "Length",
    "TEMPORAL_BASELINE": "Duration",
}
# Product types a metadata reader may state. Interferogram, Coherence and Displacement are derived in juSAR.
METADATA_PRODUCT_TYPES: Tuple[str, ...] = PRODUCT_TYPES + tuple(PRODUCT_TYPES_V2)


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


def _v1(b: SchemaBuilder) -> None:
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


def _v2(b: SchemaBuilder) -> None:
    # Terms STAC ingest (FR-B1) needs. Instant and Geometry hold values as entity names
    # until Juuri has typed literals: an Instant is named by its UTC time
    # ("2026-03-01T05:12:33Z"), a Geometry by its canonical GeoJSON text.
    b.cls("OrbitState", parent="Entity")
    for state in ORBIT_STATES:
        b.cls(state, parent="OrbitState")
    b.disjoint(*ORBIT_STATES)
    for name, parent in MODES_V2.items():
        b.cls(name, parent=parent)
    for name, parent in PRODUCT_TYPES_V2.items():
        b.cls(name, parent=parent)
    b.cls("Instant", parent="Entity")
    b.cls("Geometry", parent="Entity")
    b.relation("HAS_ORBIT_STATE", "Acquisition", "OrbitState", functional=True)
    b.relation("ACQUIRED_AT", "Acquisition", "Instant", functional=True)
    b.relation("STARTS_AT", "Acquisition", "Instant", functional=True)
    b.relation("ENDS_AT", "Acquisition", "Instant", functional=True)
    # Footprints and areas of interest both have a geometry (FR-C1), so the domain is Entity.
    b.relation("HAS_GEOMETRY", "Entity", "Geometry", functional=True)
    # Absolute orbit of an acquisition (sat:absolute_orbit, SAFE orbitNumber), for FR-B2.
    b.relation("ON_ORBIT", "Acquisition", "Orbit", functional=True)
    # Numeric parameters with units (FR-C4). A value is a Quantity entity named by its canonical text
    # ("0.0555 m", "29.1..46 deg"), until Juuri has typed literals.
    b.cls("Quantity", parent="Entity")
    for dimension in DIMENSIONS:
        b.cls(dimension, parent="Quantity")
    for relation, dimension in PARAMETERS.items():
        b.relation(relation, "Entity", dimension, functional=True)


def _v3(b: SchemaBuilder) -> None:
    # Event kinds for event chains (FR-D5). A ship is an object, so its event is the detection of it.
    for kind in EVENT_KINDS.values():
        b.cls(kind, parent="Event")


_STEPS = {"v1": _v1, "v2": _v2, "v3": _v3}


def build(version: str = VERSION) -> Module:
    """Build the `sar` module of release `version`. It requires the Juuri `core` module."""
    if version not in VERSIONS:
        raise ValueError(f"unknown SAR ontology version '{version}', expected one of {list(VERSIONS)}")
    b = SchemaBuilder(version=version)
    for v in VERSIONS[:VERSIONS.index(version) + 1]:
        _STEPS[v](b)
    return b.module("sar", requires=["core"])


SAR_V1: Module = build("v1")
SAR_V2: Module = build("v2")
SAR: Module = build()

__all__: List[str] = ["SAR", "SAR_V1", "SAR_V2", "EVENT_KINDS", "VERSION", "VERSIONS", "BANDS", "POLARIZATIONS", "MODES", "PRODUCT_TYPES",
                      "DERIVED_PRODUCT_TYPES", "ORBIT_STATES", "MODES_V2", "PRODUCT_TYPES_V2", "ALL_MODES",
                      "METADATA_PRODUCT_TYPES", "DIMENSIONS", "PARAMETERS", "band_class", "build"]
