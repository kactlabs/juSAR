import juuri as jr
import pytest

import jusar as js
from jusar.ontology import RELEASES, VERSION, MigrationError, Release, current_release, release
from jusar.ontology.sar import build

V1 = RELEASES[0]

# A made-up v2 for testing: renames Footprint to SceneFootprint and adds a Ku band.
_v2 = jr.Module.from_dict({
    **V1.module.to_dict(),
    "classes": sorted((set(V1.module.classes) - {"Footprint"}) | {"SceneFootprint", "KuBand"}),
    "subclasses": {**{k: v for k, v in V1.module.subclasses.items() if k != "Footprint"},
                   "SceneFootprint": "Entity", "KuBand": "FrequencyBand"},
    "relations": {**V1.module.relations, "COVERS": ("Acquisition", "SceneFootprint")},
})
V2 = Release("v2", _v2, classes={"Footprint": "SceneFootprint"}, notes="Footprint renamed to SceneFootprint.")
_v3 = jr.Module.from_dict({**_v2.to_dict(),
                           "classes": sorted((set(_v2.classes) - {"SceneFootprint"}) | {"Outline"}),
                           "subclasses": {**{k: v for k, v in _v2.subclasses.items() if k != "SceneFootprint"},
                                          "Outline": "Entity"},
                           "relations": {**_v2.relations, "COVERS": ("Acquisition", "Outline")}})
V3 = Release("v3", _v3, classes={"SceneFootprint": "Outline"})
TEST_RELEASES = (V1, V2, V3)


def scene_store(releases=RELEASES):
    kg = jr.TripleStore(schema=js.sar_schema(releases=releases))
    kg.add("A1", "COVERS", "F1", subject_type="Acquisition", object_type="Footprint", source="scene1.json")
    kg.add("A2", "IN_MODE", "IW", subject_type="Acquisition", object_type="IW", source="scene2.json")
    return kg


def test_latest_release_is_current_version():
    assert RELEASES[-1].version == VERSION
    assert RELEASES[-1].module is js.SAR
    assert len({r.version for r in RELEASES}) == len(RELEASES)
    assert all(r.notes for r in RELEASES)


def test_each_release_module_is_reproducible():
    assert build().to_dict() == js.SAR.to_dict()


def test_sar_schema_uses_juuri_versions():
    s = js.sar_schema()
    assert s.version == "sar-" + VERSION
    assert list(s.modules) == ["core", "sar"]
    kg = scene_store()
    assert [p.schema_version for p in kg.provenance("A1", "COVERS", "F1")] == ["sar-v1"]
    assert current_release(kg) is V1
    assert kg.stale_sources() == []


def test_sar_schema_with_user_modules():
    ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
    assert list(js.sar_schema(ext).modules) == ["core", "sar", "nisar"]


def test_upgrade_runs_migrate_step_and_lists_stale_scenes():
    kg = scene_store(TEST_RELEASES)
    applied = js.upgrade(kg, to="v2", releases=TEST_RELEASES)
    assert applied == [V2]
    assert kg.schema.version == "sar-v2"
    assert "SceneFootprint" in kg.classes_of("F1") and "Footprint" not in kg.classes_of("F1")
    assert "KuBand" in kg.schema.classes
    assert kg.stale_sources() == ["scene1.json", "scene2.json"]
    assert js.stale_scenes(kg) == {"scene1.json": ["sar-v1"], "scene2.json": ["sar-v1"]}


def test_reingested_scene_is_no_longer_stale():
    kg = scene_store(TEST_RELEASES)
    js.upgrade(kg, to="v2", releases=TEST_RELEASES)
    kg.add("A2", "IN_MODE", "IW", source="scene2.json")
    assert kg.stale_sources() == ["scene1.json"]


def test_upgrade_chains_steps_in_one_migrate():
    kg = scene_store(TEST_RELEASES)
    assert js.upgrade(kg, to="v3", releases=TEST_RELEASES) == [V2, V3]
    assert "Outline" in kg.classes_of("F1")
    assert kg.schema.version == "sar-v3"


def test_failed_upgrade_changes_nothing():
    bad = Release("v2", _v2, classes={})  # forgets to retype Footprint
    kg = scene_store((V1, bad))
    with pytest.raises(jr.SchemaError):
        js.upgrade(kg, to="v2", releases=(V1, bad))
    assert kg.schema.version == "sar-v1"
    assert "Footprint" in kg.classes_of("F1") and "SceneFootprint" not in kg.schema.classes


def test_upgrade_keeps_user_modules():
    ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
    kg = jr.TripleStore(schema=js.sar_schema(ext, releases=TEST_RELEASES))
    js.upgrade(kg, to="v2", releases=TEST_RELEASES)
    assert list(kg.schema.modules) == ["core", "sar", "nisar"]
    assert "NisarMode" in kg.schema.classes


def test_upgrade_to_same_release_is_a_no_op():
    kg = scene_store()
    assert js.upgrade(kg) == []


def test_downgrade_is_rejected():
    kg = jr.TripleStore(schema=js.sar_schema(version="v2", releases=TEST_RELEASES))
    with pytest.raises(MigrationError, match="downgrade"):
        js.upgrade(kg, to="v1", releases=TEST_RELEASES)


def test_unversioned_store_needs_from_version():
    kg = jr.TripleStore(schema=jr.Schema([], {}, modules=[jr.CORE, js.SAR]))
    kg.add("A1", "IN_MODE", "IW", subject_type="Acquisition", object_type="IW", source="old.json")
    with pytest.raises(MigrationError, match="from_version"):
        js.upgrade(kg)
    assert js.upgrade(kg, from_version="v1") == []
    assert kg.schema.version == "sar-v1"
    assert js.stale_scenes(kg) == {"old.json": [None]}


def test_wrong_sar_module_is_rejected():
    kg = jr.TripleStore(schema=js.sar_schema(version="v2", releases=TEST_RELEASES))
    with pytest.raises(MigrationError, match="does not match"):
        js.upgrade(kg, from_version="v1", to="v2", releases=TEST_RELEASES)


def test_unknown_release():
    with pytest.raises(MigrationError):
        release("v9")
    with pytest.raises(MigrationError):
        js.sar_schema(version="v9")
