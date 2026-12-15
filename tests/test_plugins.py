"""FR-F2: reasoner plugins load by entry point, so a private package adds reasoners without being in this repo."""
import sys
from pathlib import Path
import juuri as jr
import pytest
import jusar as js
FIX = Path(__file__).parent / "fixtures"
A1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C#acquisition"
PLUGIN = '''
import jusar as js
class FloodMapper(js.Reasoner):
    name = "flood-mapper"
    version = "2.1"
    def __init__(self, threshold=0.5):
        self.threshold = threshold
    def infer(self, kg, ontology):
        for acq, _, band in sorted(kg.find(predicate="IN_BAND", obj="C-band")):
            product = acq.replace("#acquisition", "#floodmap")
            yield js.Inference(product, "DETECTED", "flood-2026-03", parents=[(product, "DERIVED_FROM", acq)],
                               rule="water", confidence=self.threshold)
class Misnamed(FloodMapper):
    name = "something-else"
class NeedsArgs(FloodMapper):
    name = "needs-args"
    def __init__(self, model):
        self.model = model
NOT_A_REASONER = 42
'''
def install(root, package, module, entry_points, source=PLUGIN):
    """A fake installed distribution: a module and a .dist-info with entry_points.txt, on sys.path."""
    (root / f"{module}.py").write_text(source)
    info = root / f"{package}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n")
    lines = "\n".join(f"{name} = {module}:{target}" for name, target in entry_points)
    (info / "entry_points.txt").write_text(f"[jusar.reasoners]\n{lines}\n")
@pytest.fixture
def site(tmp_path, monkeypatch):
    """A directory on sys.path to install fake packages into. Imported plugin modules are dropped afterwards."""
    monkeypatch.syspath_prepend(str(tmp_path))
    modules = set(sys.modules)
    yield tmp_path
    for name in set(sys.modules) - modules:
        del sys.modules[name]
def store():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    for acq in sorted({t[0] for t in kg.find(predicate="IN_BAND")}):
        kg.add(acq.replace("#acquisition", "#floodmap"), "DERIVED_FROM", acq, subject_type="Product", source="log")
    kg.add("report-map", "DETECTED", "flood-2026-03", subject_type="Product", object_type="Flood", source="report")
    return kg
def test_plugins_lists_without_importing(site):
    install(site, "juuriplus", "jp_list", [("flood-mapper", "FloodMapper")])
    assert js.Plugin("flood-mapper", "jp_list:FloodMapper", "juuriplus") in js.plugins()
    assert "jp_list" not in sys.modules
def test_reason_by_name(site):
    install(site, "juuriplus", "jp_run", [("flood-mapper", "FloodMapper")])
    kg = store()
    run = js.reason(kg, "flood-mapper")
    assert run.reasoner == "flood-mapper" and run.version == "2.1" and len(run) == 2
    record = [r for r in kg.provenance(A1.replace("#acquisition", "#floodmap"), "DETECTED", "flood-2026-03")
              if r.source == "reasoner:flood-mapper"]
    assert record[0].chunk_id == "reasoner:flood-mapper@2.1#water" and record[0].confidence == 0.5
def test_reasoner_class_for_arguments(site):
    install(site, "juuriplus", "jp_args", [("flood-mapper", "FloodMapper"), ("needs-args", "NeedsArgs")])
    cls = js.reasoner_class("flood-mapper")
    assert issubclass(cls, js.Reasoner) and cls.__module__ == "jp_args"
    kg = store()
    js.reason(kg, cls(threshold=0.9))
    assert {r.confidence for t in kg.find(predicate="DETECTED") if kg.is_inferred(*t)
            for r in kg.provenance(*t)} == {0.9}
    with pytest.raises(js.ReasonerError, match="NeedsArgs\\(\\) raised TypeError.*reasoner_class"):
        js.reason(kg, "needs-args")
def test_reasoners_loads_all(site):
    install(site, "juuriplus", "jp_all", [("flood-mapper", "FloodMapper"), ("needs-args", "NeedsArgs")])
    found = js.reasoners()
    assert list(found) == ["flood-mapper", "needs-args"]
    assert all(issubclass(c, js.Reasoner) for c in found.values())
def test_unknown_name(site):
    install(site, "juuriplus", "jp_unknown", [("flood-mapper", "FloodMapper")])
    with pytest.raises(KeyError, match="no reasoner plugin named 'nope'.*flood-mapper"):
        js.reasoner_class("nope")
    with pytest.raises(KeyError):
        js.reason(store(), "nope")
def test_entry_point_name_must_match_class_name(site):
    install(site, "juuriplus", "jp_misnamed", [("flood-mapper", "Misnamed")])
    with pytest.raises(js.ReasonerError, match="has name 'something-else'"):
        js.reasoner_class("flood-mapper")
def test_not_a_reasoner(site):
    install(site, "juuriplus", "jp_notr", [("number", "NOT_A_REASONER")])
    with pytest.raises(js.ReasonerError, match="not a jusar.Reasoner subclass"):
        js.reasoner_class("number")
def test_plugin_that_fails_to_import(site):
    install(site, "brokenplus", "jp_broken", [("broken", "Broken")], source="import no_such_module_here\n")
    with pytest.raises(js.ReasonerError, match="could not load jp_broken:Broken from brokenplus.*ModuleNotFound"):
        js.reasoner_class("broken")
    with pytest.raises(js.ReasonerError, match="broken"):
        js.reasoners()                               # never skipped silently
def test_missing_attribute(site):
    install(site, "juuriplus", "jp_attr", [("ghost", "Ghost")])
    with pytest.raises(js.ReasonerError, match="could not load jp_attr:Ghost.*AttributeError"):
        js.reasoner_class("ghost")
def test_two_packages_with_one_name(site):
    install(site, "juuriplus", "jp_one", [("flood-mapper", "FloodMapper")])
    install(site, "otherplus", "jp_two", [("flood-mapper", "FloodMapper")])
    with pytest.raises(js.ReasonerError, match="more than one installed package.*juuriplus.*otherplus"):
        js.reasoner_class("flood-mapper")
def test_reasoners_matches_plugins_in_this_environment():
    assert set(js.reasoners()) == {p.name for p in js.plugins()}
