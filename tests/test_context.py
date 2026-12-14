"""FR-E1: cited context for any SAR question via Juuri retrieve + to_context, with scene IDs and dates in
citations."""

import hashlib
import json
import math
import zipfile
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.context import Citer

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
PID = "S1B_IW_GRDH_1SDV_20210401T052623_20210401T052648_026269_032297_ECC8"
HANDBOOK = "Sentinel-1A is part of the Sentinel-1 mission and is operated by ESA."


class HashEmbedder:
    """A deterministic stand-in for an embedding model: hashed character trigrams, normalised."""

    def embed(self, texts):
        out = []
        for text in texts:
            vec = [0.0] * 64
            t = f"  {text.lower()} "
            for i in range(len(t) - 2):
                vec[int(hashlib.md5(t[i:i + 3].encode()).hexdigest(), 16) % 64] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


class FakeLLM:
    def complete(self, prompt):
        return json.dumps({"triples": [{"subject": "sentinel-1a", "subject_type": "Platform", "predicate": "OPERATED_BY",
                                        "object": "ESA", "object_type": "Organization", "confidence": 0.9}]})


def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    js.ingest_safe(kg, FIX / "safe")
    js.ingest_text(kg, {"s1_handbook.txt": HANDBOOK}, FakeLLM())
    kg.embed(HashEmbedder())
    return kg


def test_scene_facts_cite_scene_id_and_time():
    kg = store()
    text = js.context(kg, "sentinel-1a", HashEmbedder(), tokens=4000, seeds=1)
    assert text.startswith("FACTS:")
    assert f"[{ID1} (2026-03-01T23:12:33.12Z)" in text
    assert f"{ID2} (2026-03-13T23:12:45Z)" in text
    assert str(FIX) not in text and "/Users" not in text                  # no local paths in the prompt


def test_safe_facts_name_the_file_they_came_from():
    kg = store()
    citer = Citer(kg)
    (mode,) = kg.provenance(f"{PID}#acquisition", "IN_MODE", "IW")
    assert citer.cite(mode) == f"{PID} (2021-04-01T05:26:23.794457Z, manifest.safe)"
    (band,) = kg.provenance(f"{PID}#acquisition", "IN_BAND", "C-band")
    assert citer.cite(band).startswith(f"{PID} (2021-04-01T05:26:23.794457Z, s1b-iw-grd-")
    assert citer.cite(band).endswith(".xml)")


def test_text_facts_keep_juuri_citations_and_passages():
    kg = store()
    text = js.context(kg, "ESA", HashEmbedder(), tokens=4000, seeds=1)
    assert "- sentinel-1a OPERATED_BY ESA [s1_handbook.txt#0]" in text
    assert "SOURCES:" in text and f"[s1_handbook.txt#0] {HANDBOOK}" in text
    assert "SOURCES:" not in js.context(kg, "ESA", HashEmbedder(), tokens=4000, passages=False, seeds=1)


def test_same_facts_and_order_as_juuri():
    kg = store()
    hits = kg.retrieve("sentinel-1a", HashEmbedder(), seeds=2)
    ours = js.to_context(kg, hits, tokens=100_000).split("\n\nSOURCES:")[0].splitlines()
    theirs = hits.to_context(tokens=100_000).split("\n\nSOURCES:")[0].splitlines()
    strip = lambda line: line.rsplit(" [", 1)[0]                          # the fact without its citations
    assert [strip(l) for l in ours] == [strip(l) for l in theirs] and len(ours) > 10


def test_token_budget():
    kg = store()
    hits = kg.retrieve("sentinel-1a", HashEmbedder(), seeds=2)
    for budget in (40, 200, 800):
        text = js.to_context(kg, hits, tokens=budget)
        assert jr.retrieve.estimate_tokens(text) <= budget + len(text.splitlines())   # per-line rounding
    assert js.to_context(kg, hits, tokens=1) == ""
    with pytest.raises(ValueError):
        js.to_context(kg, hits, tokens=0)


def test_citations_are_shorter_than_juuri_paths():
    kg = store()
    hits = kg.retrieve("sentinel-1a", HashEmbedder(), seeds=2)
    ours, theirs = js.to_context(kg, hits, tokens=100_000), hits.to_context(tokens=100_000)
    assert len(ours) < len(theirs) * 0.7


def test_other_sources():
    kg = jr.TripleStore(schema=js.sar_schema())
    item = json.loads((FIX / "stac" / "sentinel-1-grd" / f"{ID1}.json").read_text())
    js.ingest_stac(kg, item)                                               # a dict: no file
    js.add_aoi(kg, "toronto", "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))")
    citer = Citer(kg)
    (mode,) = kg.provenance(f"{ID1}#acquisition", "IN_MODE", "IW")
    assert citer.cite(mode) == f"{ID1} (2026-03-01T23:12:33.12Z)"
    (aoi,) = kg.provenance("toronto", "HAS_GEOMETRY", js.geometry_of(kg, "toronto").text)
    assert citer.cite(aoi) == "aoi:toronto"                                # not a scene: Juuri's own citation
    assert citer.cite(jr.Provenance(None, None, None, "t")) == "no source"
    assert citer.cite(jr.Provenance(None, None, None, "t", inferred=True)) == "inferred"


def test_products_made_from_several_scenes():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="x")
    kg.add("IFG", "DERIVED_FROM", ID2, source="x")
    record = jr.Provenance("IFG", None, 1.0, "t")
    assert Citer(kg).cite(record) == "IFG (2026-03-01T23:12:33.12Z to 2026-03-13T23:12:45Z)"


def test_zip_member_name(tmp_path):
    archive = tmp_path / f"{PID}.zip"
    safe = FIX / "safe" / f"{PID}.SAFE"
    with zipfile.ZipFile(archive, "w") as zf:
        for f in sorted(safe.rglob("*")):
            if f.is_file():
                zf.write(f, f"{PID}.SAFE/{f.relative_to(safe).as_posix()}")
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_safe(kg, archive)
    (mode,) = kg.provenance(f"{PID}#acquisition", "IN_MODE", "IW")
    assert js.cite(kg, mode) == f"{PID} (2021-04-01T05:26:23.794457Z, manifest.safe)"


def test_a_fact_many_scenes_state_still_fits():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, [{"type": "Feature", "id": f"S1A_SCENE_{i:04d}", "geometry": None, "properties": {
        "datetime": f"2026-01-{1 + i % 28:02d}T05:30:00Z", "platform": "sentinel-1a", "constellation": "sentinel-1"}}
        for i in range(2000)])
    kg.embed(HashEmbedder())
    hits = kg.retrieve("sentinel-1", HashEmbedder(), seeds=1, hops=0)
    text = js.to_context(kg, hits, tokens=2000)
    line = next(l for l in text.splitlines() if l.startswith("- sentinel-1a PART_OF sentinel-1"))
    assert line.endswith("+1,997 more]") and line.count("S1A_SCENE_") == 3
    assert "PART_OF" not in hits.to_context(tokens=2000)                     # Juuri's line, citing 2,000 files, never fits
    assert "+" not in js.to_context(kg, hits, tokens=10 ** 7, max_refs=None).split("PART_OF")[1].split("\n")[0]


def test_retrieve_arguments_pass_through():
    kg = store()
    narrow = js.context(kg, "sentinel-1a", HashEmbedder(), tokens=100_000, seeds=1, hops=0)
    wide = js.context(kg, "sentinel-1a", HashEmbedder(), tokens=100_000, seeds=1, hops=2)
    assert len(narrow.splitlines()) < len(wide.splitlines())
