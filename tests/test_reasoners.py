"""FR-F1: the Reasoner plugin interface: a store and the ontology in, new facts with their own provenance tag out."""
from pathlib import Path
import juuri as jr
import pytest
import jusar as js
FIX = Path(__file__).parent / "fixtures"
SCENES = ("S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C",
          "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D")
A1, A2 = (f"{s}#acquisition" for s in SCENES)
P1, P2 = (f"{s}#floodmap" for s in SCENES)
EVENT = "flood-2026-03"
def store():
    """The STAC fixtures, plus stated facts naming the entities the reasoners link: two flood-map products
    from a processing log, the event from a report, and two programmes."""
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    for acq, product in ((A1, P1), (A2, P2)):
        kg.add(product, "DERIVED_FROM", acq, subject_type="Product", source="processing.log")
    kg.add("report-map", "DETECTED", EVENT, subject_type="Product", object_type="Flood", source="report.txt")
    kg.add("copernicus", "PART_OF", "eu-space", subject_type="Mission", object_type="Mission", source="programmes.txt")
    kg.add("esa-missions", "PART_OF", "esa", subject_type="Mission", object_type="Mission", source="programmes.txt")
    return kg
class FloodMapper(js.Reasoner):
    """A made-up plugin: a flood map made from a C-band acquisition detected the event."""
    name = "flood-mapper"
    version = "1.0"
    def __init__(self, only=None):
        self.only = only
        self.seen = None
    def infer(self, kg, ontology):
        self.seen = ontology
        for product, _, acq in sorted(kg.find(predicate="DERIVED_FROM", inferred=False)):
            if not product.endswith("#floodmap") or (self.only and acq not in self.only):
                continue
            if (acq, "IN_BAND", "C-band") not in set(kg.find(acq, "IN_BAND")):
                continue
            yield js.Inference(product, "DETECTED", EVENT, object_type="Flood",
                               parents=[(product, "DERIVED_FROM", acq), (acq, "IN_BAND", "C-band")],
                               rule="cband-water", confidence=0.8)
def records(kg, *triple):
    return [r for r in kg.provenance(*triple) if r.source == "reasoner:flood-mapper"]
def test_facts_get_the_reasoners_provenance_tag():
    kg = store()
    run = js.reason(kg, FloodMapper(), timestamp="2026-04-01T00:00:00Z")
    assert run.reasoner == "flood-mapper" and run.version == "1.0" and run.source == "reasoner:flood-mapper"
    assert len(run) == 2 and set(run.new) == {(P1, "DETECTED", EVENT), (P2, "DETECTED", EVENT)}
    assert run.dropped == ()
    r = records(kg, P1, "DETECTED", EVENT)
    assert len(r) == 1 and r[0].inferred
    assert r[0].chunk_id == "reasoner:flood-mapper@1.0#cband-water"
    assert r[0].confidence == 0.8 and r[0].timestamp == "2026-04-01T00:00:00Z"
    assert "reasoner:flood-mapper" in kg.sources()
def test_reasoner_gets_the_store_and_ontology():
    kg = store()
    mapper = FloodMapper()
    js.reason(kg, mapper)
    assert mapper.seen is kg.schema and "sar" in mapper.seen.modules
def test_sar_operations_read_stated_facts_only():
    # juSAR's SAR operations and Juuri's traversals read stated facts, so reasoner facts, being inferred,
    # stay out of them; kg.find() and kg.query() see them.
    kg = store()
    js.reason(kg, FloodMapper())
    assert [c.event for c in js.event_chains(kg, kind="Flood")] == [EVENT]
    assert [d.product for d in js.event_chains(kg, kind="Flood")[0].detections] == ["report-map"]
    assert (P1, "DETECTED", EVENT) in set(kg.find(predicate="DETECTED"))
    rows = kg.query({"op": "match", "patterns": [{"subject": "?p", "predicate": "DETECTED", "object": EVENT}]})
    assert len(rows) == 3
def test_rerun_replaces_earlier_output():
    kg = store()
    js.reason(kg, FloodMapper())
    run = js.reason(kg, FloodMapper(only={A2}))
    assert run.new == ()
    assert run.dropped == ((P1, "DETECTED", EVENT),)
    assert not list(kg.find(P1, "DETECTED"))
    assert len(records(kg, P2, "DETECTED", EVENT)) == 1
def test_rerun_with_a_new_version_records_it():
    kg = store()
    js.reason(kg, FloodMapper())
    class V2(FloodMapper):
        version = "2.0"
    js.reason(kg, V2())
    r = records(kg, P1, "DETECTED", EVENT)
    assert [x.chunk_id for x in r] == ["reasoner:flood-mapper@2.0#cband-water"]
def test_facts_another_source_states_are_not_new():
    kg = store()
    kg.add(P1, "DETECTED", EVENT, subject_type="Product", object_type="Flood",
           source="report.txt")
    run = js.reason(kg, FloodMapper(only={A1}))
    triple = (P1, "DETECTED", EVENT)
    assert triple not in run.new
    assert not kg.is_inferred(*triple)                                   # stated stays stated
    assert [r.source for r in kg.provenance(*triple)] == ["report.txt"]
    assert kg.derivations(*triple)[0].rule == "reasoner:flood-mapper@1.0#cband-water"
    js.remove_reasoner(kg, "flood-mapper")
    assert list(kg.find(*triple))                                        # report.txt still backs it
def snapshot(kg):
    return sorted((t, tuple(kg.provenance(*t))) for t in kg.find())
class Bad(js.Reasoner):
    name = "bad"
    version = "1"
    def __init__(self, make):
        self.make = make
    def infer(self, kg, ontology):
        return self.make(kg)
@pytest.mark.parametrize("make, message", [
    (lambda kg: [js.Inference(A1, "IN_MODE", "flood-2026-03", object_type="Flood",
                              parents=[(A1, "IN_BAND", "C-band")])], "would not fit"),
    (lambda kg: [js.Inference(A1, "IN_BAND", "C-band")], "no parents"),
    (lambda kg: [js.Inference(A1, "IN_BAND", "L-band", object_type="LBand", parents=[(A1, "IN_BAND", "X")])],
     "not in the store"),
    (lambda kg: [js.Inference(A1, "IN_BAND", "L-band", object_type="LBand", parents=[(A1, "IN_BAND", "C-band")])],
     "no stated fact mentions"),
    (lambda kg: [js.Inference(A1, "HAS_POLARIZATION", "VV", parents=[(A1, "HAS_POLARIZATION", "VV")])],
     "its own parent"),
    (lambda kg: [(A1, "IN_BAND", "C-band")], "not a jusar.Inference"),
    (lambda kg: 1 / 0, "ZeroDivisionError"),
    (lambda kg: [kg.add("x", "PART_OF", "y", subject_type="Platform", object_type="Mission")],
     "changed the store"),
])
def test_failed_runs_leave_the_store_unchanged(make, message):
    kg = store()
    js.reason(kg, FloodMapper())
    before = snapshot(kg)
    with pytest.raises(js.ReasonerError, match=message) as err:
        js.reason(kg, Bad(make))
    assert err.value.reasoner == "bad"
    if message == "changed the store":
        # juSAR cannot undo what the plugin wrote itself, and says so; its earlier output is still restored.
        assert "not undone" in str(err.value)
        assert records(kg, P1, "DETECTED", EVENT)
    else:
        assert "store is unchanged" in str(err.value)
        assert snapshot(kg) == before
def test_failed_rerun_restores_earlier_output():
    kg = store()
    js.reason(kg, FloodMapper(), timestamp="2026-04-01T00:00:00Z")
    before = snapshot(kg)
    class Broken(FloodMapper):
        def infer(self, kg, ontology):
            yield from super().infer(kg, ontology)
            raise RuntimeError("model file missing")
    with pytest.raises(js.ReasonerError, match="model file missing"):
        js.reason(kg, Broken())
    assert snapshot(kg) == before
def test_reasoner_does_not_see_its_own_earlier_output():
    kg = store()
    js.reason(kg, FloodMapper())
    seen = []
    class Peek(FloodMapper):
        def infer(self, kg, ontology):
            seen.extend(t for t in kg.find(predicate="DETECTED") if kg.is_inferred(*t))
            return super().infer(kg, ontology)
    js.reason(kg, Peek())
    assert seen == []
@pytest.mark.parametrize("name, version", [("", "1"), ("has space", "1"), ("a#b", "1"), ("ok", ""),
                                           ("ok", "1 0"), (3, "1")])
def test_bad_name_or_version(name, version):
    class R(js.Reasoner):
        def infer(self, kg, ontology):
            return []
    R.name, R.version = name, version
    with pytest.raises(ValueError):
        js.reason(store(), R())
def test_not_a_reasoner():
    with pytest.raises(TypeError):
        js.reason(store(), object())
def test_base_class_infer_is_abstract():
    class R(js.Reasoner):
        name, version = "r", "1"
    with pytest.raises(js.ReasonerError, match="NotImplementedError"):
        js.reason(store(), R())
def test_store_needs_sar_schema():
    class R(js.Reasoner):
        name, version = "r", "1"
        def infer(self, kg, ontology):
            return []
    with pytest.raises(js.ReasonerError, match="no SAR schema"):
        js.reason(jr.TripleStore(), R())
@pytest.mark.parametrize("kwargs", [dict(subject=""), dict(confidence=1.5), dict(confidence=True),
                                    dict(rule="two words"), dict(rule="a#b"), dict(parents=[("a", "b")]),
                                    dict(subject_type="")])
def test_bad_inference(kwargs):
    args = dict(subject="a", predicate="PART_OF", obj="b")
    args.update(kwargs)
    with pytest.raises(ValueError):
        js.Inference(**args)
def test_inference_parents_become_tuples():
    f = js.Inference("a", "PART_OF", "b", parents=[["a", "PART_OF", "c"]])
    assert f.parents == (("a", "PART_OF", "c"),) and f.triple == ("a", "PART_OF", "b")
def test_empty_run():
    class Nothing(js.Reasoner):
        name, version = "nothing", "0.1"
        def infer(self, kg, ontology):
            return []
    kg = store()
    before = snapshot(kg)
    run = js.reason(kg, Nothing())
    assert len(run) == 0 and run.new == () and snapshot(kg) == before
def test_with_juuri_rule_inference_on():
    # Reasoner facts feed Juuri's own rules (PART_OF is transitive), and a rerun keeps them consistent.
    class Grouper(js.Reasoner):
        name, version = "grouper", "1"
        def __init__(self, group):
            self.group = group
        def infer(self, kg, ontology):
            yield js.Inference("sentinel-1", "PART_OF", self.group, object_type="Mission",
                               parents=[(A1, "ACQUIRED_BY", "sentinel-1a")])
    kg = store()
    kg.set_inference("auto")
    js.reason(kg, Grouper("copernicus"))
    assert kg.is_inferred("sentinel-1a", "PART_OF", "copernicus")
    js.reason(kg, Grouper("esa-missions"))
    assert not list(kg.find("sentinel-1a", "PART_OF", "copernicus"))
    assert kg.is_inferred("sentinel-1a", "PART_OF", "esa-missions")
