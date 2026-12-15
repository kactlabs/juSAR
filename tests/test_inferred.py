"""FR-F3: reasoner output uses Juuri's inferred-fact marking: explain() shows how each fact was reached and
inferred=False filters it out."""
from pathlib import Path
import juuri as jr
import pytest
import jusar as js
from jusar import _inferred
from jusar.bench import TrigramEmbedder
FIX = Path(__file__).parent / "fixtures"
SCENES = ("S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C",
          "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D")
A1, A2 = (f"{s}#acquisition" for s in SCENES)
P1, P2 = (f"{s}#floodmap" for s in SCENES)
EVENT, CONFIRMED = "flood-2026-03", "flood-2026-03-confirmed"
RULE = "reasoner:flood-mapper@1.0#cband-water"
def store(mode=None):
    """STAC fixtures plus stated facts naming the entities reasoners link (products, events, programmes)."""
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    for acq, product in ((A1, P1), (A2, P2)):
        kg.add(product, "DERIVED_FROM", acq, subject_type="Product", source="processing.log")
    kg.add("report-map", "DETECTED", EVENT, subject_type="Product", object_type="Flood", source="report.txt")
    kg.add("report-map", "DETECTED", CONFIRMED, object_type="Flood", source="report.txt")
    kg.add("copernicus", "PART_OF", "eu-space", subject_type="Mission", object_type="Mission", source="programmes.txt")
    if mode:
        kg.set_inference(mode)
    return kg
class FloodMapper(js.Reasoner):
    name, version = "flood-mapper", "1.0"
    def infer(self, kg, ontology):
        for product, _, acq in sorted(kg.find(predicate="DERIVED_FROM", inferred=False)):
            if product.endswith("#floodmap") and (acq, "IN_BAND", "C-band") in set(kg.find(acq, "IN_BAND")):
                yield js.Inference(product, "DETECTED", EVENT,
                                   parents=[(product, "DERIVED_FROM", acq), (acq, "IN_BAND", "C-band")],
                                   rule="cband-water")
class EventCounter(js.Reasoner):
    """Builds on other reasoners' output: an event two inferred detections agree on is confirmed."""
    name, version = "event-counter", "0.1"
    def infer(self, kg, ontology):
        products = sorted(p for p, _, _ in kg.find(predicate="DETECTED", obj=EVENT) if kg.is_inferred(p, "DETECTED", EVENT))
        if len(products) >= 2:
            for product in products:
                yield js.Inference(product, "DETECTED", CONFIRMED, parents=[(product, "DETECTED", EVENT)],
                                   rule="two-detections")
def snapshot(kg):
    return sorted((t, tuple(kg.provenance(*t))) for t in kg.find())
def test_inferred_marking_and_filter():
    kg = store()
    js.reason(kg, FloodMapper())
    triple = (P1, "DETECTED", EVENT)
    assert kg.is_inferred(*triple)
    assert triple in set(kg.find(predicate="DETECTED"))
    assert triple not in set(kg.find(predicate="DETECTED", inferred=False))
    assert all(r.inferred and r.source == "reasoner:flood-mapper" for r in kg.provenance(*triple))
    assert not kg.is_inferred(A1, "IN_BAND", "C-band")
def test_explain_shows_rule_and_parents():
    kg = store()
    js.reason(kg, FloodMapper())
    e = kg.explain(P1, "DETECTED", EVENT)
    assert not e.stated and e.rule == RULE and e.depth == 1
    assert e.reason() == RULE
    assert e.facts() == [(P1, "DERIVED_FROM", A1), (A1, "IN_BAND", "C-band")]
    assert {r.source for r in e.evidence()} == {"processing.log", SCENES[0]}
    text = e.to_context()
    assert f"[inferred: {RULE}]" in text and "IN_BAND C-band" in text
    d = kg.derivations(P1, "DETECTED", EVENT)
    assert [(x.rule, x.parents) for x in d] == [(RULE, ((P1, "DERIVED_FROM", A1), (A1, "IN_BAND", "C-band")))]
def test_explain_through_two_reasoners():
    kg = store()
    js.reason(kg, FloodMapper())
    js.reason(kg, EventCounter())
    e = kg.explain(P1, "DETECTED", CONFIRMED)
    assert e.rule == "reasoner:event-counter@0.1#two-detections" and e.depth == 2
    assert e.parents[0].rule == RULE
    assert e.facts() == [(P1, "DERIVED_FROM", A1), (A1, "IN_BAND", "C-band")]
def test_explain_through_juuri_rules():
    # A reasoner fact feeds Juuri's transitive PART_OF; explain() walks from Juuri's rule to the reasoner's.
    class Grouper(js.Reasoner):
        name, version = "grouper", "1"
        def infer(self, kg, ontology):
            yield js.Inference("sentinel-1", "PART_OF", "copernicus",
                               parents=[(A1, "ACQUIRED_BY", "sentinel-1a")], rule="esa")
    kg = store("auto")
    js.reason(kg, Grouper())
    e = kg.explain("sentinel-1a", "PART_OF", "copernicus")
    assert e.rule == "transitive"
    assert [p.rule for p in e.parents] == [None, "reasoner:grouper@1#esa"]
    assert kg.is_inferred("sentinel-1a", "PART_OF", "eu-space")      # Juuri chains on through the reasoner fact
    assert ("sentinel-1a", "PART_OF", "copernicus") not in set(kg.find(predicate="PART_OF", inferred=False))
def test_context_cites_the_reasoner():
    kg = store()
    js.reason(kg, FloodMapper())
    record = kg.provenance(P1, "DETECTED", EVENT)[0]
    assert js.Citer(kg).cite(record) == f"inferred: {RULE}"
    assert js.Citer(kg).cite(jr.Provenance(None, None, None, "t", inferred=True)) == "inferred"
def test_store_with_reasoner_facts_saves_and_loads(tmp_path):
    kg = store()
    js.reason(kg, FloodMapper())
    kg.embed(TrigramEmbedder())
    path = tmp_path / "kg.juuri"
    kg.save(str(path))
    loaded = jr.TripleStore.load(str(path))
    assert set(loaded.find(predicate="DETECTED")) == set(kg.find(predicate="DETECTED", inferred=False))
    assert js.reasoner_runs(loaded) == {}                      # not saved: rerun the reasoners on the loaded store
    js.reason(loaded, FloodMapper())
    assert set(loaded.find(predicate="DETECTED")) == set(kg.find(predicate="DETECTED"))
def test_reingest_drops_them_and_rerun_restores():
    kg = store()
    js.reason(kg, FloodMapper())
    js.reason(kg, EventCounter())
    assert js.stale_reasoners(kg) == {}
    kg.remove_source(SCENES[0])                                 # what re-ingest does to a scene
    stale = js.stale_reasoners(kg)
    assert set(stale) == {"flood-mapper", "event-counter"}
    assert "no longer in the store" in stale["flood-mapper"] and "rest on facts that are gone" in stale["flood-mapper"]
    runs = js.rerun(kg)
    assert [r.reasoner for r in runs] == ["flood-mapper", "event-counter"]
    assert {t for t in kg.find(predicate="DETECTED") if kg.is_inferred(*t)} == {(P2, "DETECTED", EVENT)}
    assert len(runs[1]) == 0                                    # one detection left: not confirmed
    assert js.stale_reasoners(kg) == {}
def test_juuri_infer_drops_them():
    kg = store("manual")
    js.reason(kg, FloodMapper())
    assert kg.inference_stale
    kg.infer()
    assert not kg.is_inferred(P1, "DETECTED", EVENT) and not list(kg.find(P1, "DETECTED"))
    assert "flood-mapper" in js.stale_reasoners(kg)
    js.rerun(kg)
    assert kg.is_inferred(P1, "DETECTED", EVENT)
def test_rerun_keeps_juuri_rule_output_in_auto_mode():
    kg = store("auto")
    kg.add("sentinel-1", "PART_OF", "copernicus", source="programmes.txt")
    js.reason(kg, FloodMapper())
    juuri_inferred = {t for t in kg.find(predicate="PART_OF") if kg.is_inferred(*t)}
    assert juuri_inferred
    js.rerun(kg)
    assert {t for t in kg.find(predicate="PART_OF") if kg.is_inferred(*t)} == juuri_inferred
def test_rerunning_one_keeps_the_others():
    kg = store()
    js.reason(kg, FloodMapper())
    js.reason(kg, EventCounter())
    js.reason(kg, FloodMapper())                               # replace FloodMapper's output
    assert kg.is_inferred(P1, "DETECTED", CONFIRMED)
    assert list(js.reasoner_runs(kg)) == ["flood-mapper", "event-counter"]
def test_remove_reasoner():
    kg = store()
    js.reason(kg, FloodMapper())
    js.reason(kg, EventCounter())
    assert js.remove_reasoner(kg, "event-counter") == 2
    assert not list(kg.find(P1, "DETECTED", CONFIRMED))
    assert kg.is_inferred(P1, "DETECTED", EVENT)
    js.remove_reasoner(kg, "flood-mapper")
    assert not list(kg.find(P1, "DETECTED"))
    assert kg.type_of(P1) == "Product"                          # stated facts and types are untouched
    with pytest.raises(KeyError):
        js.remove_reasoner(kg, "flood-mapper")
def test_removing_a_parent_reasoner_makes_the_child_stale():
    kg = store()
    js.reason(kg, FloodMapper())
    js.reason(kg, EventCounter())
    js.remove_reasoner(kg, "flood-mapper")
    assert not list(kg.find(P1, "DETECTED", CONFIRMED))         # its parents are gone, so it is left out
    assert "event-counter" in js.stale_reasoners(kg)
def test_failed_rerun_restores_everything():
    kg = store()
    js.reason(kg, FloodMapper())
    flaky = EventCounter()
    js.reason(kg, flaky)
    before = snapshot(kg)
    flaky.infer = lambda kg, ontology: 1 / 0
    with pytest.raises(js.ReasonerError, match="rerun stopped.*ZeroDivisionError"):
        js.rerun(kg)
    assert snapshot(kg) == before
def test_rerun_with_nothing_registered():
    assert js.rerun(store()) == ()
def test_new_entities_are_refused():
    class Minter(js.Reasoner):
        name, version = "minter", "1"
        def infer(self, kg, ontology):
            yield js.Inference(P1, "DETECTED", "brand-new-event", object_type="Flood",
                               parents=[(P1, "DERIVED_FROM", A1)])
    kg = store()
    before = snapshot(kg)
    with pytest.raises(js.ReasonerError, match="'brand-new-event'.*no stated fact mentions"):
        js.reason(kg, Minter())
    assert snapshot(kg) == before
def test_dated_inference():
    class Dated(js.Reasoner):
        name, version = "dated", "1"
        def infer(self, kg, ontology):
            yield js.Inference(P1, "DETECTED", EVENT, parents=[(P1, "DERIVED_FROM", A1)],
                               valid_from="2026-03", valid_to="2026-03")
    kg = store()
    js.reason(kg, Dated())
    r = kg.provenance(P1, "DETECTED", EVENT)[0]
    assert (r.valid_from, r.valid_to) == ("2026-03-01", "2026-03-31")
    assert list(kg.find(P1, "DETECTED", EVENT, as_of="2026-03-15"))
    assert not list(kg.find(P1, "DETECTED", EVENT, as_of="2026-04-15", include_undated=False))
def test_internals_check(monkeypatch):
    monkeypatch.setattr(_inferred, "_ATTRS", _inferred._ATTRS + ("_not_in_juuri",))
    with pytest.raises(js.InternalsError, match="_not_in_juuri"):
        js.reason(store(), FloodMapper())
