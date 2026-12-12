"""FR-B6: a pluggable reader interface, so a new format is one class.

VendorReader below is a complete reader for a made-up vendor JSON format, written
the way a third-party format would be: one class, with no changes to juSAR.
"""

import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.readers import READERS, Reader, ReaderError, SceneBuilder, Unit, get, ingest, register

STAC = Path(__file__).parent / "fixtures" / "stac"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
SAFE = Path(__file__).parent / "fixtures" / "safe" / f"{PID}.SAFE"


class VendorError(ReaderError):
    pass


class VendorReader(Reader):
    """One delivery = one JSON file: {"scene", "sat", "fleet", "beam", "pol", "freq_ghz", "level", "t0", "t1", "aoi"}."""

    name = "vendor-test"
    error = VendorError

    def units(self, inputs, ignored):
        for path in sorted(Path(inputs).glob("*.json")):
            yield Unit(json.loads(path.read_text()), where=str(path), file=str(path))

    def parse(self, unit):
        m = unit.data
        scene = SceneBuilder(m.get("scene"), self.error, unit.where, chunk=unit.file)
        scene.platform(m["sat"], mission=m["fleet"])
        scene.mode({"strip": "Stripmap", "spot": "Spotlight"}.get(m["beam"], m["beam"]))
        scene.polarizations(m["pol"])
        scene.band_from_frequency(m["freq_ghz"])
        scene.product_type(m["level"])
        scene.starts_at(m["t0"])
        scene.ends_at(m["t1"])
        scene.footprint(m["aoi"])
        return scene.build()


DELIVERY = {
    "scene": "VX1_SPOT_0001", "sat": "vx-1", "fleet": "vx", "beam": "spot", "pol": ["VV"], "freq_ghz": 9.65,
    "level": "SLC", "t0": "2026-05-01T10:00:00Z", "t1": "2026-05-01T10:00:05Z",
    "aoi": {"type": "Polygon", "coordinates": [[[80.2, 13.0], [80.3, 13.0], [80.3, 13.1], [80.2, 13.0]]]},
}


def deliveries(tmp_path, *items):
    for i, item in enumerate(items):
        (tmp_path / f"d{i}.json").write_text(json.dumps(item))
    return tmp_path


def store():
    return jr.TripleStore(schema=js.sar_schema())


def objects(kg, s, p):
    return sorted(t[2] for t in kg.find(s, p, inferred=False))


def test_a_new_format_is_one_class(tmp_path):
    kg = store()
    report = VendorReader().ingest(kg, deliveries(tmp_path, DELIVERY))
    acq = "VX1_SPOT_0001#acquisition"
    assert report.scenes == ("VX1_SPOT_0001",) and report.skipped == ()
    assert objects(kg, acq, "IN_MODE") == ["Spotlight"]
    assert objects(kg, acq, "IN_BAND") == ["X-band"]
    assert objects(kg, "vx-1", "PART_OF") == ["vx"]
    assert objects(kg, "VX1_SPOT_0001", "HAS_PRODUCT_TYPE") == ["SLC"]
    assert objects(kg, acq, "COVERS") == ["VX1_SPOT_0001#footprint"]
    (rec,) = kg.provenance(acq, "IN_MODE", "Spotlight")
    assert rec.source == "VX1_SPOT_0001" and rec.confidence == 1.0 and rec.chunk_id == str(tmp_path / "d0.json")


def test_new_reader_gets_the_shared_ingest_behaviour(tmp_path):
    bad = dict(DELIVERY, scene="VX1_BAD", level="L1Z")
    kg = store()
    with pytest.raises(VendorError, match="L1Z"):                  # invalid unit: nothing added
        VendorReader().ingest(kg, deliveries(tmp_path, DELIVERY, bad))
    assert len(kg) == 0
    report = VendorReader().ingest(kg, tmp_path, on_error="skip")   # skip mode
    assert report.scenes == ("VX1_SPOT_0001",) and "L1Z" in report.skipped[0][1]
    changed = dict(DELIVERY, pol=["HH"])                             # re-ingest replaces only that scene
    (tmp_path / "d1.json").unlink()
    (tmp_path / "d0.json").write_text(json.dumps(changed))
    VendorReader().ingest(kg, tmp_path)
    assert objects(kg, "VX1_SPOT_0001#acquisition", "HAS_POLARIZATION") == ["HH"]


def test_duplicate_scene_ids_and_store_checks(tmp_path):
    (tmp_path / "dup").mkdir()
    (tmp_path / "one").mkdir()
    with pytest.raises(VendorError, match="twice"):
        VendorReader().ingest(store(), deliveries(tmp_path / "dup", DELIVERY, DELIVERY))
    with pytest.raises(VendorError, match="upgrade"):
        VendorReader().ingest(jr.TripleStore(schema=js.sar_schema(version="v1")), deliveries(tmp_path / "one", DELIVERY))


def test_new_reader_scene_has_the_same_shape_as_stac():
    kg_stac, kg_vendor = store(), store()
    js.ingest_stac(kg_stac, STAC)
    acq = next(t[0] for t in kg_stac.find(predicate="IN_MODE"))
    stac_relations = {t[1] for t in kg_stac.find(acq, inferred=False)}
    unit = Unit(DELIVERY, "x", None)
    _, facts = VendorReader().parse(unit)
    vendor_relations = {f[1] for f in facts if f[0] == "VX1_SPOT_0001#acquisition"}
    assert vendor_relations <= stac_relations | {"STARTS_AT", "ENDS_AT"}


def test_registry():
    assert get("stac") is js.readers.StacReader and get("safe") is js.readers.SafeReader
    register(VendorReader)
    try:
        assert READERS["vendor-test"] is VendorReader
        register(VendorReader)                                       # registering again is fine
        with pytest.raises(ValueError, match="already registered"):
            register(type("Other", (VendorReader,), {}))
    finally:
        READERS.pop("vendor-test")
    with pytest.raises(KeyError, match="stac"):
        get("nope")
    with pytest.raises(TypeError):
        register(dict)
    with pytest.raises(ValueError, match="name"):
        register(type("NoName", (Reader,), {}))


def test_ingest_by_name_or_instance(tmp_path):
    kg = store()
    assert ingest(kg, STAC, "stac").scenes == js.ingest_stac(store(), STAC).items
    assert ingest(kg, SAFE, js.readers.SafeReader(annotations=False)).scenes == (PID,)
    assert objects(kg, f"{PID}#acquisition", "IN_BAND") == []
    with pytest.raises(TypeError):
        ingest(kg, STAC, object())


@pytest.mark.parametrize("call,match", [
    (lambda b: b.mode("XX"), "mode 'XX'"),
    (lambda b: b.band("Ku"), "band 'Ku'"),
    (lambda b: b.band_from_frequency(14.0), "outside"),
    (lambda b: b.band_from_frequency("5"), "number"),
    (lambda b: b.polarizations(["VV", "VV"]), "repeat"),
    (lambda b: b.polarizations(["XY"]), "polarization 'XY'"),
    (lambda b: b.product_type("L2"), "product type 'L2'"),
    (lambda b: b.orbit_state("polar"), "orbit state 'polar'"),
    (lambda b: b.track("s1", -1), "relative orbit"),
    (lambda b: b.orbit("s1a", "7"), "absolute orbit"),
    (lambda b: b.platform(""), "platform"),
    (lambda b: b.acquired_at("2026-01-01T00:00:00"), "offset"),
    (lambda b: b.footprint({"type": "Point", "coordinates": [0, 0]}), "Point"),
    (lambda b: b.starts_at("2026-01-02T00:00:00Z").ends_at("2026-01-01T00:00:00Z").build(), "after"),
])
def test_scene_builder_checks_values(call, match):
    with pytest.raises(VendorError, match=match):
        call(SceneBuilder("S", VendorError, "where"))


def test_scene_builder_basics():
    with pytest.raises(VendorError, match="scene ID"):
        SceneBuilder("", VendorError)
    b = SceneBuilder("S", VendorError, chunk="f.json")
    b.platform("sat-1", mission="sat-1").orbit_state("ASCENDING").band("C", chunk="other.xml")
    scene_id, facts = b.build()
    assert scene_id == "S"
    assert ("sat-1", "PART_OF", "sat-1") not in {f[:3] for f in facts}   # mission named like the platform
    assert ("S#acquisition", "HAS_ORBIT_STATE", "ascending", None, "Ascending", "f.json") in facts
    assert ("S#acquisition", "IN_BAND", "C-band", None, "CBand", "other.xml") in facts
