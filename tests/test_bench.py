"""FR-E4: the SAR gold question set and retrieval benchmark."""
import json
import juuri as jr
import pytest
import jusar as js
from jusar import bench
from jusar.bench.__main__ import main
CATEGORIES = {"mode", "band", "polarization", "orbit", "platform", "product_type", "track", "incidence",
              "resolution", "time", "mission", "aggregate"}
@pytest.fixture(scope="module")
def kg():
    return bench.corpus_store()
@pytest.fixture(scope="module")
def result(kg):
    return bench.run(bench.TrigramEmbedder(), kg=kg)
def test_gold_set_size_and_ids():
    cases = bench.gold()
    assert len(cases) >= 100
    assert len({c["id"] for c in cases}) == len(cases)
    assert {c["category"] for c in cases} == CATEGORIES
    assert all(c["question"].strip() and c["triples"] for c in cases)
def test_every_gold_fact_is_in_the_corpus_graph(kg):
    # A miss is retrieval's, never ingest's.
    for case in bench.gold():
        for s, p, o in case["triples"]:
            assert (s, p, o) in set(kg.find(s, p, o)), (case["id"], s, p, o)
def test_corpus_counts_and_sources():
    counts = bench.load_corpus(jr.TripleStore(schema=js.sar_schema()))
    assert counts == {"capella": 12, "iceye": 14, "umbra": 6, "nisar": 6, "safe": 1}
    sources = json.loads((bench.CORPUS / "sources.json").read_text())
    assert sources
def test_corpus_graph_is_deterministic(kg):
    again = bench.corpus_store()
    assert sorted(again.find()) == sorted(kg.find())
def test_category_filter_and_unknown_category():
    assert {c["category"] for c in bench.gold(["band", "orbit"])} == {"band", "orbit"}
    with pytest.raises(ValueError, match="unknown categories"):
        bench.gold(["nope"])
def test_juuri_cases_drop_extra_keys():
    case = bench.juuri_cases(bench.gold()[:1])[0]
    assert set(case) == {"question", "triples"}
def test_trigram_embedder_is_unit_length_and_deterministic():
    e = bench.TrigramEmbedder()
    a, b = e.embed(["Sentinel-1 IW", "Sentinel-1 IW"])
    assert a == b and len(a) == 256
    assert abs(sum(v * v for v in a) - 1.0) < 1e-9
def test_run_scores_every_case(result):
    assert len(result.evaluation.results) == len(result.cases) == len(result.sar_context_coverage)
    assert 0 < result.evaluation.hit_rate <= 1
    assert all(0 <= v <= 1 for v in result.sar_context_coverage)
    assert set(result.by_category()) == CATEGORIES
    assert sum(len(e.results) for e in result.by_category().values()) == len(result.cases)
def test_run_is_deterministic(kg, result):
    again = bench.run(bench.TrigramEmbedder(), kg=kg)
    assert again.to_dict() == result.to_dict()
def test_to_dict_is_json_ready(result):
    data = json.loads(json.dumps(result.to_dict()))
    assert data["overall"]["cases"] == len(result.cases)
    assert set(data["by_category"]) == CATEGORIES
    assert [c["id"] for c in data["cases"]] == [c["id"] for c in result.cases]
def test_summary_has_category_table(result):
    text = result.summary()
    assert "juSAR citations" in text
    for name in CATEGORIES:
        assert name in text
def test_smaller_budget_fits_fewer_facts(kg, result):
    small = bench.run(bench.TrigramEmbedder(), tokens=300, kg=kg)
    assert small.mean_sar_context_coverage <= result.mean_sar_context_coverage
def test_unknown_retrieve_argument_raises(kg):
    with pytest.raises(ValueError, match="unknown retrieve arguments"):
        bench.run(bench.TrigramEmbedder(), kg=kg, seed=3)
def test_cli_baseline_and_json(tmp_path, capsys):
    out = tmp_path / "bench.json"
    assert main(["--baseline", "--category", "band", "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "character-trigram baseline" in printed
    data = json.loads(out.read_text())
    assert data["embedder"].startswith("character-trigram")
    assert set(data["by_category"]) == {"band"}
def test_cli_list(capsys):
    assert main(["--list", "--category", "time"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(bench.gold(["time"]))
def test_cli_errors():
    with pytest.raises(SystemExit):
        main(["--category", "nope", "--baseline"])
    with pytest.raises(SystemExit):
        main([])                                    # neither --model nor --baseline
