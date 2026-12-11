import juuri as jr
import pytest

import jusar as js
from jusar.ontology import (DEPRECATED_STAC, MAPPING_VERSION, STAC_VALUES, TABLE, UNMAPPED_STAC, VERSION,
                            MappingError, for_ceos, for_stac, for_term, replacement, stac_class)

# Every field of STAC sar v1.3.2 and sat v1.2.0, as listed in their READMEs.
SAR_FIELDS = {
    "sar:polarizations", "sar:frequency_band", "sar:center_frequency", "sar:bandwidth",
    "sar:resolution_range", "sar:resolution_azimuth", "sar:pixel_spacing_range", "sar:pixel_spacing_azimuth",
    "sar:looks_range", "sar:looks_azimuth", "sar:looks_equivalent_number", "sar:observation_direction",
    "sar:relative_burst", "sar:beam_ids", "sar:product_type", "sar:instrument_mode",
}
SAT_FIELDS = {
    "sat:platform_international_designator", "sat:orbit_state", "sat:absolute_orbit", "sat:relative_orbit",
    "sat:orbit_cycle", "sat:orbit_state_vectors", "sat:anx_datetime", "sat:acquisition_station", "sat:osv",
}


def schema():
    return jr.Schema([], {}, modules=[jr.CORE, js.SAR])


def test_version_follows_ontology():
    assert MAPPING_VERSION == VERSION


def test_every_term_exists_in_ontology():
    s = schema()
    for row in TABLE:
        assert row.kind in ("class", "relation")
        names = s.classes if row.kind == "class" else s.relations
        assert row.term in names, row.term


def test_terms_unique():
    terms = [r.term for r in TABLE]
    assert len(terms) == len(set(terms))


def test_every_sar_and_sat_field_is_mapped_or_listed_unmapped():
    mapped = {f for r in TABLE for f in r.stac}
    for field in SAR_FIELDS | SAT_FIELDS:
        assert (field in mapped) != (field in UNMAPPED_STAC), field


def test_deprecated_fields_sit_next_to_replacement():
    for old, new in DEPRECATED_STAC.items():
        assert replacement(old) == new
        for row in for_stac(old):
            assert row.stac.index(new) < row.stac.index(old)
    assert replacement("sar:polarizations") is None


def test_value_vocabularies_point_at_classes():
    s = schema()
    for values in STAC_VALUES.values():
        for cls in values.values():
            assert cls in s.classes


def test_stac_class():
    assert stac_class("sar:frequency_band", "C") == "CBand"
    assert stac_class("sar:polarizations", "VV") == "VV"
    assert stac_class("instrument:modes", "IW") == "IW"
    assert stac_class("sar:instrument_mode", "IW") == "IW"
    assert stac_class("product:type", "GRD") == "GRD"


@pytest.mark.parametrize("field,value", [
    ("sar:frequency_band", "Ku"),
    ("product:type", "RTC"),
    ("sar:polarizations", "vv"),
    ("sat:orbit_state", "ascending"),
])
def test_stac_class_never_guesses(field, value):
    with pytest.raises(MappingError):
        stac_class(field, value)


def test_lookups():
    assert for_term("IN_BAND").stac == ("sar:frequency_band",)
    assert {r.term for r in for_stac("sar:polarizations")} == {"Polarization", "HAS_POLARIZATION"}
    assert "FrequencyBand" in {r.term for r in for_ceos("1.6.4")}
    with pytest.raises(MappingError):
        for_term("NotATerm")
