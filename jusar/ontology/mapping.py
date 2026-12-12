"""Mapping from juSAR ontology terms to STAC fields and CEOS ARD terms (FR-A6).

The table is versioned with the ontology: MAPPING_VERSION always equals the
ontology VERSION, so a mapping change ships as an ontology release.

Sources:
  STAC SAR extension v1.3.2         https://stac-extensions.github.io/sar/v1.3.2/schema.json
  STAC Satellite extension v1.2.0   https://stac-extensions.github.io/sat/v1.2.0/schema.json
  STAC Product extension v1.1.0     https://stac-extensions.github.io/product/v1.1.0/schema.json
  STAC Instruments extension v0.2.0 https://stac-extensions.github.io/instruments/v0.2.0/schema.json
  CEOS CARD4L Normalised Radar Backscatter (NRB) PFS v5.5
"""

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

from .sar import (ALL_MODES, BANDS, METADATA_PRODUCT_TYPES, MODES, ORBIT_STATES, POLARIZATIONS, VERSION,
                  band_class)

MAPPING_VERSION = VERSION

STANDARDS: Mapping[str, str] = {
    "stac:sar": "https://stac-extensions.github.io/sar/v1.3.2/schema.json",
    "stac:sat": "https://stac-extensions.github.io/sat/v1.2.0/schema.json",
    "stac:product": "https://stac-extensions.github.io/product/v1.1.0/schema.json",
    "stac:instruments": "https://stac-extensions.github.io/instruments/v0.2.0/schema.json",
    "stac:view": "https://stac-extensions.github.io/view/v1.0.0/schema.json",
    "ceos:nrb": "CEOS CARD4L Normalised Radar Backscatter PFS v5.5",
}

# STAC fields deprecated by the SAR extension v1.3.2, mapped to their replacements.
DEPRECATED_STAC: Mapping[str, str] = {
    "sar:product_type": "product:type",
    "sar:instrument_mode": "instrument:modes",
}


class MappingError(ValueError):
    """A STAC field or value has no juSAR ontology term."""


@dataclass(frozen=True)
class TermMapping:
    """One ontology term and the standard terms that mean the same thing.

    term: an ontology class or relation name.
    kind: "class" or "relation".
    stac: STAC field names that carry this term. Deprecated fields come after their replacement.
    ceos: CEOS CARD4L NRB items, as "<item number> <item name>[: <sub-item>]".
    """

    term: str
    kind: str
    stac: Tuple[str, ...] = ()
    ceos: Tuple[str, ...] = ()


TABLE: Tuple[TermMapping, ...] = (
    TermMapping("Acquisition", "class", ("datetime",), ("1.6 Source Data Attributes",)),
    TermMapping("OrbitState", "class", ("sat:orbit_state",),
                ("1.6.5 Source Data Orbit Information: Pass direction",)),
    TermMapping("Instant", "class", ("datetime", "start_datetime", "end_datetime"),
                ("1.5 Data Collection Time", "1.6.3 Source Data Acquisition Time")),
    TermMapping("Geometry", "class", ("geometry",), ()),
    TermMapping("Mission", "class", ("constellation",), ()),
    TermMapping("Platform", "class", ("platform", "sat:platform_international_designator"),
                ("1.6.2 Instrument: Satellite name",)),
    TermMapping("Sensor", "class", ("instruments",), ("1.6.2 Instrument: Instrument name",)),
    TermMapping("Product", "class", ("id",), ("1.6.6 Source Data Processing Information: Product ID",)),
    TermMapping("ProductType", "class", ("product:type", "sar:product_type"), ("1.3 Product type",)),
    TermMapping("ProcessingStep", "class", (), ("1.6.6 Source Data Processing Information",)),
    TermMapping("Algorithm", "class", (), ("3.4 Radiometric Terrain Correction Algorithms",
                                           "4.1 Geometric Correction Algorithms")),
    TermMapping("Footprint", "class", ("geometry", "bbox"), ()),
    TermMapping("Track", "class", ("sat:relative_orbit",), ()),
    TermMapping("Orbit", "class", ("sat:absolute_orbit",), ("1.6.5 Source Data Orbit Information",)),
    TermMapping("FrequencyBand", "class", ("sar:frequency_band",),
                ("1.6.4 Source Data Acquisition Parameters: Radar band",)),
    TermMapping("ImagingMode", "class", ("instrument:modes", "sar:instrument_mode"),
                ("1.6.4 Source Data Acquisition Parameters: Observation mode",)),
    TermMapping("Polarization", "class", ("sar:polarizations",),
                ("1.6.4 Source Data Acquisition Parameters: Polarization(s)",
                 "3.1 Backscatter Measurements: Polarization")),
    TermMapping("ACQUIRED_BY", "relation", ("platform",), ("1.6.2 Instrument: Satellite name",)),
    TermMapping("CARRIES", "relation", ("instruments",), ("1.6.2 Instrument",)),
    TermMapping("IN_BAND", "relation", ("sar:frequency_band",),
                ("1.6.4 Source Data Acquisition Parameters: Radar band",)),
    TermMapping("IN_MODE", "relation", ("instrument:modes", "sar:instrument_mode"),
                ("1.6.4 Source Data Acquisition Parameters: Observation mode",)),
    TermMapping("HAS_POLARIZATION", "relation", ("sar:polarizations",),
                ("1.6.4 Source Data Acquisition Parameters: Polarization(s)",)),
    TermMapping("HAS_PRODUCT_TYPE", "relation", ("product:type", "sar:product_type"), ("1.3 Product type",)),
    TermMapping("ON_TRACK", "relation", ("sat:relative_orbit",), ()),
    TermMapping("ON_ORBIT", "relation", ("sat:absolute_orbit",), ("1.6.5 Source Data Orbit Information",)),
    TermMapping("PART_OF", "relation", ("constellation",), ()),
    TermMapping("CENTER_FREQUENCY", "relation", ("sar:center_frequency",),
                ("1.6.4 Source Data Acquisition Parameters: Centre frequency",)),
    TermMapping("BANDWIDTH", "relation", ("sar:bandwidth",), ()),
    TermMapping("INCIDENCE_ANGLE", "relation", ("view:incidence_angle",), ()),
    TermMapping("RESOLUTION_RANGE", "relation", ("sar:resolution_range",), ()),
    TermMapping("RESOLUTION_AZIMUTH", "relation", ("sar:resolution_azimuth",), ()),
    TermMapping("PIXEL_SPACING_RANGE", "relation", ("sar:pixel_spacing_range",), ()),
    TermMapping("PIXEL_SPACING_AZIMUTH", "relation", ("sar:pixel_spacing_azimuth",), ()),
    TermMapping("LOOKS_RANGE", "relation", ("sar:looks_range",),
                ("1.6.6 Source Data Processing Information: Range number of Looks",)),
    TermMapping("LOOKS_AZIMUTH", "relation", ("sar:looks_azimuth",),
                ("1.6.6 Source Data Processing Information: Azimuth number of Looks",)),
    TermMapping("LOOKS_EQUIVALENT_NUMBER", "relation", ("sar:looks_equivalent_number",), ()),
    TermMapping("COVERS", "relation", ("geometry",), ()),
    TermMapping("HAS_GEOMETRY", "relation", ("geometry",), ()),
    TermMapping("HAS_ORBIT_STATE", "relation", ("sat:orbit_state",),
                ("1.6.5 Source Data Orbit Information: Pass direction",)),
    TermMapping("ACQUIRED_AT", "relation", ("datetime",), ("1.6.3 Source Data Acquisition Time",)),
    TermMapping("STARTS_AT", "relation", ("start_datetime",), ("1.5 Data Collection Time",)),
    TermMapping("ENDS_AT", "relation", ("end_datetime",), ("1.5 Data Collection Time",)),
    TermMapping("DERIVED_FROM", "relation", ("links[rel=derived_from]",), ("1.6 Source Data Attributes",)),
    TermMapping("PROCESSED_WITH", "relation", (),
                ("1.6.6 Source Data Processing Information: Software version",)),
)

# STAC fields of the sar and sat extensions that no ontology term holds yet, with the requirement that adds them.
UNMAPPED_STAC: Mapping[str, str] = {
    "sar:observation_direction": "no ontology term for antenna pointing yet",
    "sar:relative_burst": "no ontology term for bursts yet",
    "sar:beam_ids": "no ontology term for beams yet",
    "sat:orbit_cycle": "no ontology term for repeat cycles yet",
    "sat:orbit_state_vectors": "no ontology term for state vectors yet",
    "sat:anx_datetime": "FR-C3 UTC datetimes",
    "sat:acquisition_station": "no ontology term for ground stations yet",
    "sat:osv": "no ontology term for orbit files yet",
}

# STAC values -> ontology classes, for fields whose values are controlled vocabularies.
_BAND_VALUES: Dict[str, str] = {b: band_class(b) for b in BANDS}
_POL_VALUES: Dict[str, str] = {p: p for p in POLARIZATIONS}
_MODE_VALUES: Dict[str, str] = {m: m for m in MODES}
_PRODUCT_VALUES: Dict[str, str] = {t: t for t in METADATA_PRODUCT_TYPES}

STAC_VALUES: Mapping[str, Mapping[str, str]] = {
    "sar:frequency_band": _BAND_VALUES,
    "sar:polarizations": _POL_VALUES,
    "instrument:modes": _MODE_VALUES,
    "sar:instrument_mode": _MODE_VALUES,
    "product:type": _PRODUCT_VALUES,
    "sar:product_type": _PRODUCT_VALUES,
    "sat:orbit_state": {s.lower(): s for s in ORBIT_STATES},
}


# Frequency ranges in GHz, [low, high), from the STAC SAR extension's common band names table.
# Only the bands the ontology has are listed; Ku, K and Ka are not.
BAND_RANGES_GHZ: Tuple[Tuple[str, float, float], ...] = (
    ("P", 0.25, 1.0), ("L", 1.0, 2.0), ("S", 2.0, 4.0), ("C", 4.0, 8.0), ("X", 8.0, 12.5),
)


def band_for_frequency(ghz: float) -> str:
    """The band letter for a centre frequency in GHz, e.g. 5.405 -> "C". Raises MappingError outside P to X."""
    for band, low, high in BAND_RANGES_GHZ:
        if low <= ghz < high:
            return band
    raise MappingError(f"frequency {ghz} GHz is outside the ontology's bands (P to X, 0.25 to 12.5 GHz)")


# Vendor names for imaging modes that differ from the class name by more than letter case (FR-B7).
# Matching is case-insensitive, so "SPOTLIGHT" (Umbra) and "spotlight" (Capella, ICEYE) need no entry.
MODE_ALIASES: Mapping[str, str] = {
    "sliding_spotlight": "SlidingSpotlight",   # Capella STAC sar:instrument_mode
    "scan": "ScanSAR",                         # ICEYE Scan and Scan Wide use ScanSAR (ICEYE product specification 2.6)
}
_MODE_BY_KEY: Dict[str, str] = {m.lower(): m for m in ALL_MODES}
_MODE_BY_KEY.update(MODE_ALIASES)


def mode_class(value: str) -> str:
    """The imaging-mode class for a mode name in any letter case, e.g. "spotlight" -> "Spotlight", "scan" -> "ScanSAR".

    Raises MappingError for a name that is neither a mode class nor in MODE_ALIASES.
    """
    if not isinstance(value, str) or value.lower() not in _MODE_BY_KEY:
        raise MappingError(f"mode {value!r} has no juSAR class; known: {sorted(ALL_MODES)}, "
                           f"aliases: {sorted(MODE_ALIASES)}")
    return _MODE_BY_KEY[value.lower()]


def stac_class(field: str, value: str) -> str:
    """The ontology class for a controlled STAC value, e.g. ("sar:frequency_band", "C") -> "CBand".

    Raises MappingError for a field without a vocabulary or a value the ontology lacks
    (for example band "Ku" or product type "RTC"). Nothing is guessed.
    """
    values = STAC_VALUES.get(field)
    if values is None:
        raise MappingError(f"STAC field '{field}' has no value vocabulary; known: {sorted(STAC_VALUES)}")
    if value not in values:
        raise MappingError(f"STAC {field}='{value}' has no juSAR class; known: {sorted(values)}")
    return values[value]


def for_term(term: str) -> TermMapping:
    """The mapping row for an ontology term. Raises MappingError if the term is not in the table."""
    for row in TABLE:
        if row.term == term:
            return row
    raise MappingError(f"ontology term '{term}' is not in the mapping table")


def for_stac(field: str) -> List[TermMapping]:
    """The mapping rows that use a STAC field. A deprecated field also matches its replacement's rows."""
    return [row for row in TABLE if field in row.stac]


def for_ceos(item: str) -> List[TermMapping]:
    """The mapping rows whose CEOS reference starts with `item`, e.g. "1.6.4"."""
    return [row for row in TABLE if any(ref.startswith(item) for ref in row.ceos)]


def replacement(field: str) -> Optional[str]:
    """The current STAC field for a deprecated one, or None if `field` is not deprecated."""
    return DEPRECATED_STAC.get(field)
