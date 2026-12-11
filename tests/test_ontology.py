import juuri as jr
import pytest

import jusar as js
from jusar.ontology import BANDS, MODES, POLARIZATIONS, PRODUCT_TYPES, DERIVED_PRODUCT_TYPES, band_class


def make_store(**kw):
    return jr.TripleStore(schema=jr.Schema([], {}, modules=[jr.CORE, js.SAR]), **kw)


def test_module_requires_core():
    assert js.SAR.name == "sar"
    assert js.SAR.requires == ("core",) or list(js.SAR.requires) == ["core"]


def test_schema_needs_core():
    with pytest.raises(jr.SchemaError):
        jr.Schema([], {}, modules=[js.SAR])


def test_classes_and_parents():
    s = make_store().schema
    for name in ["Mission", "Platform", "Sensor", "ImagingMode", "Acquisition", "Product", "ProductType",
                 "FrequencyBand", "Polarization", "Orbit", "Track", "Frame", "Footprint", "AreaOfInterest",
                 "GroundTarget", "ProcessingStep", "Algorithm", "Organization", "Publication"]:
        assert name in s.classes
    assert s.is_a("Acquisition", "Event")
    assert s.is_a("Organization", "Agent")
    assert s.is_a("Publication", "Document")


def test_vocabularies():
    s = make_store().schema
    for b in BANDS:
        assert s.is_a(band_class(b), "FrequencyBand")
    for p in POLARIZATIONS:
        assert s.is_a(p, "Polarization")
    for m in MODES:
        assert s.is_a(m, "ImagingMode")
    for t in PRODUCT_TYPES + DERIVED_PRODUCT_TYPES:
        assert s.is_a(t, "ProductType")


def test_relations_domain_range():
    kg = make_store()
    kg.add("S1A", "CARRIES", "C-SAR", subject_type="Platform", object_type="Sensor")
    with pytest.raises(jr.DomainError):
        kg.add("C-SAR", "CARRIES", "S1A", subject_type="Sensor", object_type="Platform")


def test_transitive_part_of_and_derived_from():
    kg = make_store()
    kg.set_inference("auto")
    kg.add("P3", "DERIVED_FROM", "P2", subject_type="Product", object_type="Product")
    kg.add("P2", "DERIVED_FROM", "A1", object_type="Acquisition")
    assert ("P3", "DERIVED_FROM", "A1") in set(kg.find("P3", "DERIVED_FROM"))
    assert ("P3", "DERIVED_FROM", "A1") not in set(kg.find("P3", "DERIVED_FROM", inferred=False))


def test_one_mode_and_one_platform_per_acquisition():
    kg = make_store()
    kg.add("A1", "IN_MODE", "IW", subject_type="Acquisition", object_type="IW")
    kg.add("A1", "IN_MODE", "EW", object_type="EW")
    kg.add("A1", "ACQUIRED_BY", "S1A", object_type="Platform")
    kg.add("A1", "ACQUIRED_BY", "S1B", object_type="Platform")
    report = kg.conflicts()
    text = str(report)
    assert "IN_MODE" in text and "ACQUIRED_BY" in text


def test_disjoint_bands():
    kg = make_store()
    kg.add("a", "IN_BAND", "b1", subject_type="Acquisition", object_type="CBand")
    with pytest.raises(jr.DisjointClassError):
        kg.add("a2", "IN_BAND", "b1", subject_type="Acquisition", object_type="LBand")


def _acq(kg, name, track, mode):
    kg.add(name, "ON_TRACK", track, subject_type="Acquisition", object_type="Track")
    kg.add(name, "IN_MODE", mode, object_type=mode)


def test_insar_pair_checks():
    kg = make_store()
    _acq(kg, "A1", "T1", "IW")
    _acq(kg, "A2", "T1", "IW")
    _acq(kg, "A3", "T2", "IW")
    _acq(kg, "A4", "T1", "EW")
    kg.add("A5", "ON_TRACK", "T1", subject_type="Acquisition", object_type="Track")
    assert js.is_insar_pair(kg, "A1", "A2")
    assert any("track" in p for p in js.insar_pair_problems(kg, "A1", "A3"))
    assert any("mode" in p for p in js.insar_pair_problems(kg, "A1", "A4"))
    assert any("no mode recorded for A5" in p for p in js.insar_pair_problems(kg, "A1", "A5"))
    assert js.insar_pair_problems(kg, "A1", "A1")


def test_user_module_extends_sar_and_unloads():
    ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
    kg = make_store()
    kg.load_module(ext)
    assert "NisarMode" in kg.schema.classes
    kg.unload_module("nisar")
    assert "NisarMode" not in kg.schema.classes
    assert "IW" in kg.schema.classes
