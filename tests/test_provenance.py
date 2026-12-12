"""FR-B3: every ingested fact keeps provenance: file path, item or product ID, and confidence 1.0."""

import json
import zipfile
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
STAC = FIX / "stac"
COL = STAC / "sentinel-1-grd"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
SAFE = FIX / "safe" / f"{PID}.SAFE"
TS = "2026-12-11T00:00:00Z"


def store():
    return jr.TripleStore(schema=js.sar_schema())


def records(kg):
    return [(t, r) for t in kg.find(inferred=False) for r in kg.provenance(*t)]


def item_files():
    return sorted(COL.glob("S1A_*.json"))


def test_every_stac_fact_has_file_item_id_and_confidence():
    kg = store()
    report = js.ingest_stac(kg, STAC)
    files = {json.loads(f.read_text())["id"]: f for f in item_files()}
    seen = set()
    for fact, r in records(kg):
        assert r.source in report.items, fact
        assert r.confidence == 1.0, fact
        assert r.chunk_id == f"{files[r.source]}#{r.source}", fact
        assert Path(js.source_file(r)) == files[r.source]
        seen.add(r.source)
    assert seen == set(report.items)
    assert len(kg) > 0


def test_every_safe_fact_has_file_product_id_and_confidence():
    kg = store()
    js.ingest_safe(kg, SAFE)
    files = set()
    for fact, r in records(kg):
        assert r.source == PID, fact
        assert r.confidence == 1.0, fact
        path = Path(js.source_file(r))
        assert path.is_file() and SAFE in path.parents, fact
        files.add(path.name)
    assert "manifest.safe" in files
    assert any(f.startswith("s1b-iw-grd-") for f in files)  # the band fact cites an annotation


def test_items_in_one_collection_file_are_told_apart(tmp_path):
    items = [json.loads(f.read_text()) for f in item_files()]
    path = tmp_path / "items.json"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": items}))
    kg = store()
    js.ingest_stac(kg, path)
    chunks = {r.chunk_id for _, r in records(kg)}
    assert chunks == {f"{path}#{i['id']}" for i in items}
    assert {js.source_file(r) for _, r in records(kg)} == {str(path)}


def test_dict_items_have_no_file():
    kg = store()
    item = json.loads(item_files()[0].read_text())
    js.ingest_stac(kg, item)
    for _, r in records(kg):
        assert r.source == item["id"] and r.chunk_id is None and r.confidence == 1.0
        assert js.source_file(r) is None


def test_zip_facts_name_the_file_inside_the_zip(tmp_path):
    archive = tmp_path / f"{PID}.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for f in sorted(SAFE.rglob("*")):
            if f.is_file():
                zf.write(f, f"{PID}.SAFE/{f.relative_to(SAFE).as_posix()}")
    kg = store()
    js.ingest_safe(kg, archive)
    for _, r in records(kg):
        assert js.source_file(r).startswith(f"{archive}!/{PID}.SAFE/")


def test_fact_shared_by_scenes_keeps_one_record_per_scene():
    kg = store()
    js.ingest_stac(kg, COL)
    ids = sorted(json.loads(f.read_text())["id"] for f in item_files())
    shared = kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")
    assert sorted(r.source for r in shared) == ids
    js.ingest_stac(kg, item_files()[0])  # re-ingest one scene
    assert sorted(r.source for r in kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")) == ids


def test_provenance_survives_save_and_load(tmp_path):
    kg = store()
    js.ingest_stac(kg, STAC, timestamp=TS)
    js.ingest_safe(kg, SAFE, timestamp=TS)
    before = sorted(records(kg), key=repr)
    path = tmp_path / "store.json"
    kg.save(path)
    loaded = jr.TripleStore.load(path)
    assert sorted(records(loaded), key=repr) == before
    assert all(r.confidence == 1.0 for _, r in before)


def test_provenance_is_used_in_citations():
    # Juuri cites a fact by chunk_id, falling back to source; both carry the scene ID.
    kg = store()
    js.ingest_stac(kg, STAC)
    js.ingest_safe(kg, SAFE)
    for _, r in records(kg):
        ref = r.chunk_id or r.source
        assert r.source in ref


@pytest.mark.parametrize("chunk,source,expected", [
    ("a/b.json#X", "X", "a/b.json"),
    ("a/manifest.safe", "X", "a/manifest.safe"),
    ("a/b#c.json#X", "X", "a/b#c.json"),
    (None, "X", None),
])
def test_source_file(chunk, source, expected):
    assert js.source_file(jr.Provenance(source, chunk, 1.0, TS)) == expected
