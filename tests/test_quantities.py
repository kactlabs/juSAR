"""FR-C4: numeric parameters with units (incidence angle, resolution, wavelength, NESZ, baselines) and range filters."""

import json
from decimal import Decimal
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.quantities import PARAMETERS, Quantity, QuantityError, range_filter, range_query, value_of, values_for

FIX = Path(__file__).parent / "fixtures"
STAC = FIX / "stac"
VENDORS = FIX / "vendors"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
A1, AS = f"{ID1}#acquisition", f"{PID}#acquisition"


def store():
    return jr.TripleStore(schema=js.sar_schema())


# -- values --

@pytest.mark.parametrize("value,unit,text", [
    (5.55, "cm", "0.0555 m"),
    ("5.55 cm", None, "0.0555 m"),
    (5.405, "GHz", "5405000000 Hz"),
    ("29.1..46 deg", None, "29.1..46 deg"),
    ("29.1–46.0°", None, "29.1..46 deg"),
    ("29.1-46.0 deg", None, "29.1..46 deg"),
    ("20 to 30 m", None, "20..30 m"),
    ((29.1, 46.0), "deg", "29.1..46 deg"),
    ("-22 dB", None, "-22 dB"),
    ("-25..-20 dB", None, "-25..-20 dB"),
    ("12 days", None, "1036800 s"),
    (1, None, "1"),
    ("4.4", None, "4.4"),
    (250, "km", "250000 m"),
    (Decimal("0.10"), "m", "0.1 m"),
    (9.57371111974964, "GHz", "9573711119.74964 Hz"),
    ("5.55 CM", None, "0.0555 m"),
])
def test_canonical_text(value, unit, text):
    assert Quantity.parse(value, unit).text == text


def test_same_value_in_any_unit_is_the_same_quantity():
    assert Quantity.parse("5.55 cm") == Quantity.parse("0.0555 m") == Quantity.parse(55.5, "mm")
    assert Quantity.parse("5.405 GHz") == Quantity.parse(5405, "MHz")
    q = Quantity.parse("29.1..46 deg")
    assert q.is_range and q.low == Decimal("29.1") and q.high == Decimal(46) and q.unit == "deg"
    assert Quantity.parse("5.55 cm").to("cm") == (Decimal("5.55"), Decimal("5.55"))


@pytest.mark.parametrize("value,unit,match", [
    ("five m", None, "not a number"),
    (5, "furlong", "not known"),
    (1.2, "rad", "radians"),
    (5, "MM", "not known"),                 # mega-metres or millimetres: not guessed
    ("46..29.1 deg", None, "above its end"),
    ("5 cm", "m", "own unit"),
    (float("nan"), "m", "finite"),
    (True, "m", "not a number"),
    ((1, 2, 3), "m", "range"),
])
def test_bad_values(value, unit, match):
    with pytest.raises(QuantityError, match=match):
        Quantity.parse(value, unit)


def test_parameters_check_their_dimension():
    kg = store()
    js.add_value(kg, "IW", "incidence_angle", (29.1, 46.0), "deg", source="s1_handbook.txt", subject_type="IW")
    with pytest.raises(QuantityError, match="takes an Angle"):
        js.add_value(kg, "IW", "incidence_angle", 30, subject_type="IW")                 # no unit: a Number, not an Angle
    with pytest.raises(QuantityError, match="takes a Length"):
        js.add_value(kg, "S1", "wavelength", 5.405, "GHz", subject_type="Sensor")
    with pytest.raises(QuantityError, match="not known"):
        js.add_value(kg, "S1", "squint", 1, "deg", subject_type="Sensor")
    with pytest.raises(QuantityError, match="upgrade"):
        js.add_value(jr.TripleStore(schema=js.sar_schema(version="v1")), "IW", "incidence_angle", 30, "deg",
                     subject_type="IW")


def test_every_fr_c4_parameter_exists():
    s = js.sar_schema()
    for relation in ("INCIDENCE_ANGLE", "RESOLUTION_RANGE", "RESOLUTION_AZIMUTH", "WAVELENGTH", "NESZ",
                     "PERPENDICULAR_BASELINE", "TEMPORAL_BASELINE"):
        assert relation in s.relations and relation in PARAMETERS
    assert s.is_a("Angle", "Quantity") and s.is_a("Decibel", "Quantity")


def test_add_and_read_values():
    kg = store()
    q = js.add_value(kg, "C-SAR", "wavelength", 5.55, "cm", source="s1_handbook.txt", subject_type="Sensor")
    assert kg.type_of(q.text) == "Length" and q.text == "0.0555 m"
    assert value_of(kg, "C-SAR", "WAVELENGTH") == Quantity.parse("55.5 mm")
    (rec,) = kg.provenance("C-SAR", "WAVELENGTH", "0.0555 m")
    assert rec.source == "s1_handbook.txt"
    assert value_of(kg, "C-SAR", "nesz") is None


def test_non_canonical_text_from_an_llm_is_still_read():
    kg = store()
    kg.add("IW", "INCIDENCE_ANGLE", "29.1–46.0°", subject_type="IW", object_type="Angle", source="paper.txt")
    assert value_of(kg, "IW", "incidence_angle") == Quantity.parse("29.1..46 deg")


def test_contradicting_values_are_reported():
    kg = store()
    js.add_value(kg, "IW", "incidence_angle", "29.1..46 deg", source="handbook.txt", subject_type="IW")
    js.add_value(kg, "IW", "incidence_angle", "30..45 deg", source="paper.txt", subject_type="IW")
    with pytest.raises(QuantityError, match="functional"):
        value_of(kg, "IW", "incidence_angle")
    assert "INCIDENCE_ANGLE" in str(kg.conflicts())       # FR-E3: two incidence ranges for one mode


def test_same_value_two_ways_is_one_fact():
    kg = store()
    js.add_value(kg, "C-SAR", "wavelength", "5.55 cm", source="a", subject_type="Sensor")
    js.add_value(kg, "C-SAR", "wavelength", 0.0555, "m", source="b", subject_type="Sensor")
    assert len(list(kg.find("C-SAR", "WAVELENGTH"))) == 1


# -- readers --

def test_stac_numeric_fields():
    kg = store()
    js.ingest_stac(kg, VENDORS / "capella")
    item = "CAPELLA_C13_SM_SLC_HH_20260626121031_20260626121041"
    acq = f"{item}#acquisition"
    assert value_of(kg, acq, "center_frequency").text == "9650000000 Hz"
    assert value_of(kg, acq, "incidence_angle").text == "33.9 deg"
    assert value_of(kg, item, "resolution_range").text == "0.66 m"
    assert value_of(kg, item, "resolution_azimuth").text == "1.29 m"
    assert value_of(kg, item, "pixel_spacing_range").text == "1.11 m"
    assert value_of(kg, item, "looks_azimuth").text == "1"
    assert value_of(kg, acq, "resolution_range") is None          # a product value, not the acquisition's
    assert [q.text for _, q in values_for(kg, acq, "resolution_range")] == ["0.66 m"]   # found through the product
    assert [q.text for _, q in values_for(kg, item, "incidence_angle")] == ["33.9 deg"]  # and the other way


def test_stac_rejects_text_values():
    item = json.loads((STAC / "sentinel-1-grd" / f"{ID1}.json").read_text())
    item["properties"]["sar:center_frequency"] = "5.405 GHz"
    with pytest.raises(js.StacError, match="sar:center_frequency must be a number"):
        js.ingest_stac(store(), item)


def test_safe_annotation_values():
    kg = store()
    js.ingest_safe(kg, FIX / "safe" / f"{PID}.SAFE")
    assert value_of(kg, AS, "incidence_angle").text == "38.92921583041158 deg"
    assert value_of(kg, AS, "center_frequency").text == "5405000454.33435 Hz"
    assert value_of(kg, PID, "pixel_spacing_range").text == "10 m"
    (rec,) = kg.provenance(AS, "INCIDENCE_ANGLE", "38.92921583041158 deg")
    assert "annotation" in js.source_file(rec)


def test_safe_states_nothing_when_annotations_disagree(tmp_path):
    import shutil
    dest = tmp_path / f"{PID}.SAFE"
    shutil.copytree(FIX / "safe" / f"{PID}.SAFE", dest)
    vh = next((dest / "annotation").glob("*-vh-*.xml"))
    vh.write_text(vh.read_text().replace("3.892921583041158e+01", "3.901000000000000e+01"))   # like an SLC's sub-swaths
    kg = store()
    js.ingest_safe(kg, dest)
    assert value_of(kg, AS, "incidence_angle") is None
    assert value_of(kg, PID, "pixel_spacing_range").text == "10 m"


# -- range filters --

def test_range_filter_overlaps_and_within():
    kg = store()
    js.ingest_stac(kg, VENDORS)
    scenes = sorted({t[0] for t in kg.find(predicate="INCIDENCE_ANGLE")})
    angles = {s: value_of(kg, s, "incidence_angle").low for s in scenes}
    kept = range_filter(kg, scenes, "incidence_angle", 30, 40, "deg")
    assert kept == sorted(s for s, a in angles.items() if 30 <= a <= 40)
    assert range_filter(kg, scenes, "incidence_angle", low="40 deg") == sorted(s for s, a in angles.items() if a >= 40)
    assert range_filter(kg, scenes, "incidence_angle", 0, 90, "deg") == scenes


def test_range_values_and_mode_specs():
    kg = store()
    js.add_value(kg, "IW", "incidence_angle", "29.1..46 deg", source="handbook", subject_type="IW")
    js.add_value(kg, "EW", "incidence_angle", "18.9..47 deg", source="handbook", subject_type="EW")
    js.add_value(kg, "SM", "incidence_angle", "18.3..46.8 deg", source="handbook", subject_type="SM")
    modes = ["IW", "EW", "SM"]
    assert range_filter(kg, modes, "incidence_angle", 20, 45, "deg") == modes                 # all overlap
    assert range_filter(kg, modes, "incidence_angle", 29, 46, "deg", op="within") == ["IW"]
    assert range_filter(kg, modes, "incidence_angle", "29..46 deg", op="within") == ["IW"]   # a range as bounds


def test_units_are_converted_in_filters():
    kg = store()
    js.add_value(kg, "C-SAR", "wavelength", "5.55 cm", source="h", subject_type="Sensor")
    js.add_value(kg, "PALSAR-2", "wavelength", "22.9 cm", source="h", subject_type="Sensor")
    assert range_filter(kg, ["C-SAR", "PALSAR-2"], "wavelength", 0.05, 0.1, "m") == ["C-SAR"]
    assert range_filter(kg, ["C-SAR", "PALSAR-2"], "wavelength", high="10 cm") == ["C-SAR"]
    with pytest.raises(QuantityError, match="takes a Length"):
        range_filter(kg, ["C-SAR"], "wavelength", 1, 2, "GHz")


def test_baselines_on_an_interferogram():
    kg = store()
    kg.add("IFG_1", "DERIVED_FROM", ID1, subject_type="Product", object_type="Product", source="lineage.txt")
    js.add_value(kg, "IFG_1", "perpendicular_baseline", 85.3, "m", source="lineage.txt", subject_type="Product")
    js.add_value(kg, "IFG_1", "temporal_baseline", 12, "days", source="lineage.txt", subject_type="Product")
    assert range_filter(kg, ["IFG_1"], "perpendicular_baseline", high=150, unit="m") == ["IFG_1"]
    assert range_filter(kg, ["IFG_1"], "temporal_baseline", high="6 d") == []
    assert value_of(kg, "IFG_1", "temporal_baseline").to("days") == (Decimal(12), Decimal(12))


def test_query_results():
    kg = store()
    js.ingest_stac(kg, VENDORS / "capella")
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_MODE", "object": "Spotlight"}]}
    kept = range_query(kg, spec, "incidence_angle", 0, 90, "deg", var="?scene")
    assert len(kept.rows) == len(kg.query(spec).rows) == 1


def test_bad_filters():
    kg = store()
    with pytest.raises(ValueError, match="op"):
        range_filter(kg, ["IW"], "incidence_angle", 1, 2, "deg", op="near")
    with pytest.raises(ValueError, match="low, high"):
        range_filter(kg, ["IW"], "incidence_angle")
    with pytest.raises(QuantityError, match="above"):
        range_filter(kg, ["IW"], "incidence_angle", 40, 30, "deg")
