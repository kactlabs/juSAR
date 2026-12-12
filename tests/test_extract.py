"""FR-B5: LLM extraction from SAR text with SAR-tuned prompts, validated against the ontology.

The LLM is a fake that records prompts and returns canned JSON, so no model or network is needed.
"""

import json
from pathlib import Path

import juuri as jr
import pytest

import jusar as js
from jusar.extract import JUURI_PROMPT_START, KINDS, load_prompt, sar_rules, tune_prompt

STAC = Path(__file__).parent / "fixtures" / "stac"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"

HANDBOOK = "Sentinel-1A is part of the Sentinel-1 mission and is operated by ESA. It carries C-SAR."


class FakeLLM:
    """Returns `triples` for every prompt and keeps the prompts it was sent."""

    def __init__(self, triples):
        self.triples, self.prompts = triples, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return json.dumps({"triples": self.triples})


class FakeJsonLLM(FakeLLM):
    def __init__(self, triples):
        super().__init__(triples)
        self.schemas = []

    def complete_json(self, prompt, schema):
        self.schemas.append(schema)
        return self.complete(prompt)


def t(s, st, p, o, ot, confidence=0.9):
    return {"subject": s, "subject_type": st, "predicate": p, "object": o, "object_type": ot,
            "confidence": confidence}


GOOD = [
    t("sentinel-1a", "Platform", "PART_OF", "sentinel-1", "Mission"),
    t("sentinel-1a", "Platform", "OPERATED_BY", "ESA", "Organization"),
    t("sentinel-1a", "Platform", "CARRIES", "c-sar", "Sensor"),
]


def store():
    return jr.TripleStore(schema=js.sar_schema())


def test_prompt_has_juuri_schema_and_sar_rules():
    llm = FakeLLM(GOOD)
    js.ingest_text(store(), {"s1_handbook.txt": HANDBOOK}, llm)
    (prompt,) = llm.prompts
    assert prompt.startswith(JUURI_PROMPT_START)
    assert "- IW (a kind of ImagingMode)" in prompt                     # Juuri lists the SAR ontology
    assert "- IN_MODE: Acquisition -> ImagingMode" in prompt
    assert sar_rules() in prompt
    assert prompt.index("SAR rules") < prompt.index("\nText:\n") < prompt.index(HANDBOOK)


@pytest.mark.parametrize("kind", KINDS)
def test_kind_adds_its_rules(kind):
    llm = FakeLLM([])
    js.ingest_text(store(), {"doc": "text"}, llm, kind=kind)
    assert load_prompt(f"sar_{kind}").strip() in llm.prompts[0]
    others = [k for k in KINDS if k != kind]
    assert all(load_prompt(f"sar_{k}").strip() not in llm.prompts[0] for k in others)


def test_unknown_kind():
    with pytest.raises(ValueError, match="kind"):
        js.ingest_text(store(), {"doc": "text"}, FakeLLM([]), kind="novel")


def test_valid_triples_are_stored_with_provenance():
    kg = store()
    report = js.ingest_text(kg, {"s1_handbook.txt": HANDBOOK}, FakeLLM(GOOD), kind="handbook")
    assert report.sources == ("s1_handbook.txt",) and report.stored == 3 and report.quarantined == ()
    (rec,) = kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")
    assert rec.source == "s1_handbook.txt" and rec.chunk_id == "s1_handbook.txt#0" and rec.confidence == 0.9
    assert rec.schema_version == "sar-" + js.ontology.VERSION
    assert kg.chunk_text("s1_handbook.txt#0") == HANDBOOK


def test_triples_that_break_the_ontology_are_quarantined():
    bad = [
        t("C-SAR", "Sensor", "CARRIES", "sentinel-1a", "Platform"),            # domain and range swapped
        t("scene1", "Acquisition", "IN_BAND", "Ku-band", "KuBand"),            # class not in the ontology
        t("sentinel-1a", "Platform", "HAS_INCIDENCE_ANGLE", "30", "Angle"),   # relation not in the ontology
        t("C-band", "CBand", "PART_OF", "C-band", "LBand"),                   # one entity, two disjoint types
    ]
    kg = store()
    report = js.ingest_text(kg, {"paper.txt": "..."}, FakeLLM(GOOD + bad), on_violation="quarantine")
    assert report.stored == 3
    kinds = sorted(q.kind for q in report.quarantined)
    assert len(kinds) == 4 and "undeclared_relation" in kinds and "undeclared_class" in kinds
    assert not list(kg.find(predicate="HAS_INCIDENCE_ANGLE"))


def test_reject_drops_violations():
    kg = store()
    report = js.ingest_text(kg, {"doc": "..."}, FakeLLM([t("x", "Sensor", "CARRIES", "y", "Platform")]),
                            on_violation="reject")
    assert report.stored == 0 and report.quarantined == () and len(kg) == 0


def test_text_facts_join_metadata_facts():
    kg = store()
    js.ingest_stac(kg, STAC)
    js.ingest_text(kg, {"s1_handbook.txt": HANDBOOK}, FakeLLM(GOOD))
    # 'sentinel-1a' from the handbook is the same entity the STAC Items were acquired by.
    assert ("sentinel-1a", "OPERATED_BY", "ESA") in set(kg.find("sentinel-1a"))
    assert {r.source for r in kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")} >= {"s1_handbook.txt", ID1}


def test_reingest_replaces_only_that_document():
    kg = store()
    js.ingest_stac(kg, STAC)
    js.ingest_text(kg, {"a.txt": "x"}, FakeLLM(GOOD))
    js.ingest_text(kg, {"a.txt": "x"}, FakeLLM(GOOD[:1]))
    assert not list(kg.find("sentinel-1a", "OPERATED_BY"))
    assert {r.source for r in kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")} >= {"a.txt", ID1}
    assert ID1 in kg.sources()


def test_json_backend_keeps_constrained_output():
    llm = FakeJsonLLM(GOOD)
    js.ingest_text(store(), {"doc": "x"}, llm)
    assert len(llm.schemas) == 1 and sar_rules() in llm.prompts[0]
    assert hasattr(js.sar_llm(llm), "complete_json")
    assert not hasattr(js.sar_llm(FakeLLM([])), "complete_json")


def test_text_files(tmp_path):
    f = tmp_path / "report.txt"
    f.write_text("Flood seen in S1A scene.", encoding="utf-8")
    kg = store()
    report = js.ingest_text(kg, f, FakeLLM(GOOD[:1]))
    assert report.sources == (str(f),)
    assert kg.provenance("sentinel-1a", "PART_OF", "sentinel-1")[0].source == str(f)
    with pytest.raises(FileNotFoundError, match="name: text"):
        js.ingest_text(kg, tmp_path / "missing.txt", FakeLLM([]))


def test_needs_a_sar_store_and_documents():
    with pytest.raises(ValueError, match="sar_schema"):
        js.ingest_text(jr.TripleStore(), {"doc": "x"}, FakeLLM([]))
    with pytest.raises(ValueError, match="no documents"):
        js.ingest_text(store(), {}, FakeLLM([]))
    with pytest.raises(TypeError, match="complete"):
        js.sar_llm(object())


def test_tune_prompt_refuses_an_unknown_prompt_shape():
    with pytest.raises(js.ExtractPromptError, match="not Juuri's extraction prompt"):
        tune_prompt("Answer the question: ...", "rules")
    with pytest.raises(js.ExtractPromptError, match="Text:"):
        tune_prompt(JUURI_PROMPT_START + "\nno text section", "rules")
    assert tune_prompt(JUURI_PROMPT_START + "\nRules:\n- a\n\nText:\nhello", "R") == \
        JUURI_PROMPT_START + "\nRules:\n- a\nR\n\nText:\nhello"


def test_no_python_prompt_text():
    # Prompts live in jusar/prompts/*.txt, not in code.
    src = (Path(js.__file__).parent / "extract.py").read_text()
    assert "Name entities" not in src and "SAR rules (" not in src
    for name in ("sar_extract", "sar_paper", "sar_handbook", "sar_report"):
        assert (Path(js.__file__).parent / "prompts" / f"{name}.txt").is_file()
