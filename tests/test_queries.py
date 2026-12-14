"""FR-D6: all SAR ops callable through query() JSON and through ask(), so the LLM can pick them."""

import json
from pathlib import Path

import juuri as jr
import pytest
from juuri import QueryError, QueryResult

import jusar as js
from jusar.queries import OPS, SarOp, SarResult, build_prompt

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
A1, A2 = f"{ID1}#acquisition", f"{ID2}#acquisition"
TORONTO = "POLYGON ((-79.6 43.6, -79.2 43.6, -79.2 43.85, -79.6 43.85, -79.6 43.6))"


@pytest.fixture
def kg():
    store = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(store, FIX / "stac")
    js.ingest_stac(store, FIX / "vendors")
    js.add_aoi(store, "toronto", TORONTO)
    store.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="ifg.log")
    store.add("IFG", "HAS_PRODUCT_TYPE", "Interferogram", object_type="Interferogram", source="ifg.log")
    store.add("IFG", "DERIVED_FROM", ID2, source="ifg.log")
    store.add("IFG", "DETECTED", "Toronto flood March 2026", object_type="Flood", source="report.txt")
    return store


class FakeLLM:
    """Replies with `reply` and keeps the prompt."""

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.reply) if isinstance(self.reply, dict) else self.reply


# -- query() ---------------------------------------------------------------------

def test_coverage(kg):
    result = js.query(kg, {"op": "coverage", "aoi": "toronto", "start": "2026-03-01", "end": "2026-03-31",
                           "band": "C", "polarization": "VV"})
    assert isinstance(result, SarResult) and len(result) == 2
    assert [s.acquisition for s in result.value] == [A1, A2]
    text = result.to_context()
    assert text.startswith("COVERAGE: 2 acquisitions")
    assert f"- 2026-03-01T23:12:33.12Z {A1}: mode IW, band C-band, polarizations VH+VV" in text
    assert f"[{ID1} (2026-03-01T23:12:33.12Z)]" in text           # cites the scene and its time (FR-E1)
    assert str(FIX) not in text                                     # no local path in a prompt


def test_every_built_in_op(kg):
    pairs = js.query(kg, {"op": "insar_pairs", "aoi": "toronto", "max_temporal_days": 12})
    assert len(pairs) == 1 and "12 days" in pairs.to_context() and "not stated" in pairs.to_context()
    revisit = js.query(kg, {"op": "revisit", "aoi": "toronto"})
    assert "sentinel-1/track/33: 2 visits, gaps [12] days" in revisit.to_context()
    up = js.query(kg, {"op": "lineage", "entity": "IFG"})
    assert up.value.ends == (A1, A2) and up.to_context().startswith(f"SOURCES of IFG: {A1}, {A2}")
    down = js.query(kg, {"op": "impact", "entity": A1})
    assert down.value.ends == ("IFG",)
    events = js.query(kg, {"op": "event_chains", "kind": "flood", "aoi": "toronto"})
    assert len(events) == 1 and "EVENT Toronto flood March 2026 (Flood)" in events.to_context()
    assert set(OPS) >= {"coverage", "insar_pairs", "revisit", "lineage", "impact", "event_chains"}


def test_json_text_and_wkt_and_geojson_aois(kg):
    as_text = js.query(kg, json.dumps({"op": "coverage", "aoi": TORONTO}))
    as_geojson = js.query(kg, {"op": "coverage", "aoi": js.aoi(TORONTO).to_geojson()})
    by_scene = js.query(kg, {"op": "coverage", "aoi": A1})                 # an entity with a geometry
    assert len(as_text) == len(as_geojson) == 2 and A1 in [s.acquisition for s in by_scene.value]


def test_names_are_linked_without_guessing(kg):
    assert len(js.query(kg, {"op": "coverage", "aoi": "Toronto"})) == 2   # same words, other case
    with pytest.raises(QueryError, match="unknown entity"):
        js.query(kg, {"op": "coverage", "aoi": "Montreal"})
    with pytest.raises(QueryError, match="no geometry"):
        js.query(kg, {"op": "coverage", "aoi": "sentinel-1a"})
    assert js.query(kg, {"op": "lineage", "entity": "ifg"}).query["entity"] == "IFG"


def test_limit(kg):
    result = js.query(kg, {"op": "coverage", "aoi": "toronto", "limit": 1})
    assert len(result) == 1 and result.truncated and "(only the first 1 results)" in result.to_context()


@pytest.mark.parametrize("spec,match", [
    ({"op": "coverage"}, "'aoi' is required"),
    ({"op": "coverage", "aoi": "toronto", "as_of": "2026-01-01"}, "unknown keys"),
    ({"op": "coverage", "aoi": "toronto", "band": "Ku"}, "band 'Ku'"),
    ({"op": "coverage", "aoi": "toronto", "band": 5}, "'band'"),
    ({"op": "coverage", "aoi": "toronto", "start": "2026-03-01T00:00:00"}, "offset"),
    ({"op": "coverage", "aoi": "toronto", "limit": 0}, "'limit'"),
    ({"op": "coverage", "aoi": "POLYGON ((0 0, 1 1))"}, "invalid 'aoi'"),
    ({"op": "insar_pairs", "aoi": "toronto"}, "max_temporal_days"),
    ({"op": "insar_pairs", "aoi": "toronto", "max_temporal_days": -3}, "max_temporal_days"),
    ({"op": "lineage"}, "'entity' is required"),
    ({"op": "event_chains", "kind": "earthquake"}, "not an event kind"),
    ({"op": "teleport"}, "'op' must be one of"),
])
def test_bad_queries_raise_query_error(kg, spec, match):
    with pytest.raises(QueryError, match=match):
        js.query(kg, spec)


def test_juuri_ops_pass_through_unchanged(kg):
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_MODE", "object": "IW"}]}
    ours, theirs = js.query(kg, spec), kg.query(spec)
    assert isinstance(ours, QueryResult) and ours.rows == theirs.rows
    assert js.query(kg, {"op": "instances", "class": "Platform"}).rows == kg.query(
        {"op": "instances", "class": "Platform"}).rows


def test_filters_on_juuri_queries(kg):
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_BAND", "object": "?band"}],
            "filters": [{"type": "spatial", "aoi": "toronto", "var": "?scene"},
                        {"type": "time", "start": "2026-03-10", "end": "2026-03-31", "var": "?scene"}]}
    result = js.query(kg, spec)
    assert [r.bindings["?scene"] for r in result.rows] == [A2]
    assert result.query["filters"] == spec["filters"]
    ranged = js.query(kg, {"op": "match",
                           "patterns": [{"subject": "?scene", "predicate": "INCIDENCE_ANGLE", "object": "?angle"}],
                           "filters": [{"type": "range", "parameter": "INCIDENCE_ANGLE", "low": 30, "high": 40,
                                        "unit": "deg", "var": "?scene"}]})
    angles = [js.value_of(kg, r.bindings["?scene"], "incidence_angle").low for r in ranged.rows]
    assert angles and all(30 <= a <= 40 for a in angles)


def test_filters_apply_before_the_limit():
    # Juuri would stop at "limit" rows before any filter; juSAR filters first, so nothing that fits is lost.
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "vendors")
    js.ingest_stac(kg, FIX / "stac")
    js.add_aoi(kg, "toronto", TORONTO)
    # Juuri sorts rows by their bindings, so "capella-13" rows come before "sentinel-1a" ones.
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "ACQUIRED_BY", "object": "?platform"}],
            "limit": 1, "filters": [{"type": "spatial", "aoi": "toronto", "var": "?scene"}]}
    unfiltered_first = kg.query({k: v for k, v in spec.items() if k != "filters"}).rows[0].bindings["?scene"]
    assert unfiltered_first not in (A1, A2)                                 # a vendor scene comes first
    result = js.query(kg, spec)
    assert [r.bindings["?scene"] for r in result.rows] == [A1] and result.truncated


@pytest.mark.parametrize("filters,match", [
    ([{"type": "nearby", "var": "?scene"}], "filter 'type'"),
    ([{"type": "spatial", "var": "?scene"}], "needs 'aoi'"),
    ([{"type": "time", "start": "2026-01-01", "var": "?scene", "op": "during"}], "time filter"),
    ([{"type": "range", "parameter": "HEIGHT", "low": 1, "var": "?scene"}], "range filter"),
    ([{"type": "spatial", "aoi": "toronto", "var": "?scene", "buffer": 5}], "unknown keys"),
    ("toronto", "non-empty list"),
])
def test_bad_filters(kg, filters, match):
    spec = {"op": "match", "patterns": [{"subject": "?scene", "predicate": "IN_BAND", "object": "?band"}],
            "filters": filters}
    with pytest.raises(QueryError, match=match):
        js.query(kg, spec)


def test_filters_need_entity_results(kg):
    with pytest.raises(QueryError, match="match' and 'instances'"):
        js.query(kg, {"op": "root_cause", "entity": "IFG", "relation": "DERIVED_FROM",
                      "filters": [{"type": "spatial", "aoi": "toronto"}]})


# -- ask() -----------------------------------------------------------------------

def test_ask_runs_the_query_the_llm_picks(kg):
    llm = FakeLLM({"op": "coverage", "aoi": "toronto", "start": "2026-03-01", "end": "2026-03-31",
                   "band": "C", "polarization": "VV"})
    result = js.ask(kg, "Which C-band VV scenes cover Toronto in March 2026?", llm, today="2026-12-12")
    assert [s.acquisition for s in result.value] == [A1, A2]
    assert result.query["op"] == "coverage"
    assert result.to_context(tokens=2000).startswith("COVERAGE: 2 acquisitions")


def test_ask_prompt(kg):
    prompt = build_prompt(kg, "Which C-band VV scenes cover Toronto in March 2026?", today="2026-12-12")
    assert prompt.startswith("You turn a question into one structured query for a knowledge graph.")
    assert "- IN_BAND: Acquisition -> FrequencyBand" in prompt                # Juuri's part: the SAR schema
    assert '1. "match"' in prompt and '5. "instances"' in prompt              # Juuri's own ops stay
    for n, op in enumerate(("coverage", "insar_pairs", "revisit", "lineage", "impact", "event_chains"), 6):
        assert f'{n}. "{op}"' in prompt
    assert 'Stored areas of interest: "toronto"' in prompt
    assert prompt.index("SAR rules:") < prompt.index("\nWorked examples.") < prompt.rindex("\nQuestion:\n")
    assert prompt.rstrip().endswith("Which C-band VV scenes cover Toronto in March 2026?")
    assert "Today's date is 2026-12-12." in prompt
    assert '{"op": "coverage", "aoi": "toronto"' in prompt and "{{" not in prompt     # braces came out single


def test_ask_prompt_without_aois():
    kg = jr.TripleStore(schema=js.sar_schema())
    assert "Stored areas of interest: none stored, so write a WKT POLYGON" in build_prompt(kg, "q")


def test_ask_still_does_juuri_queries(kg):
    llm = FakeLLM({"op": "instances", "class": "Platform"})
    result = js.ask(kg, "Which satellites are there?", llm)
    assert isinstance(result, QueryResult) and "sentinel-1a" in [r.bindings["?entity"] for r in result.rows]


def test_ask_errors(kg):
    with pytest.raises(QueryError, match="could not write a query"):
        js.ask(kg, "What is the weather?", FakeLLM({"error": "Weather is not covered."}))
    with pytest.raises(QueryError, match="not valid JSON"):
        js.ask(kg, "q", FakeLLM("coverage of toronto please"))
    with pytest.raises(QueryError, match="unknown keys"):
        js.ask(kg, "q", FakeLLM({"op": "coverage", "aoi": "toronto", "as_of": "2026-03-01"}))
    with pytest.raises(TypeError, match="complete"):
        js.ask(kg, "q", object())
    with pytest.raises(QueryError, match="schema"):
        js.ask(jr.TripleStore(), "q", FakeLLM({}))


def test_prompt_shape_is_checked(monkeypatch, kg):
    import jusar.queries as q
    monkeypatch.setattr(q, "juuri_query_prompt", lambda question, schema, day: "Answer: " + question)
    with pytest.raises(js.QueryPromptError, match="not Juuri's query prompt"):
        build_prompt(kg, "q")
    monkeypatch.setattr(q, "juuri_query_prompt",
                        lambda question, schema, day: q.JUURI_PROMPT_START + "\nno examples\nQuestion:\n" + question)
    with pytest.raises(js.QueryPromptError, match="Worked examples"):
        build_prompt(kg, "q")


# -- the registry ----------------------------------------------------------------

def test_registered_op_joins_query_and_ask(kg):
    def run(store, args):
        n = len(list(store.find(predicate="DETECTED")))
        return SarResult(args["query"], n, (f"DETECTIONS: {n}",), n)

    op = SarOp("count_detections", frozenset(), run,
               prompt='12. "count_detections": how many detections the store holds.\n   {"op": "count_detections"}')
    js.register_op(op)
    try:
        assert js.query(kg, {"op": "count_detections"}).value == 1
        assert '12. "count_detections"' in build_prompt(kg, "q")
        assert js.ask(kg, "How many detections?", FakeLLM({"op": "count_detections"})).to_context() == "DETECTIONS: 1"
        with pytest.raises(QueryError, match="unknown keys"):
            js.query(kg, {"op": "count_detections", "kind": "flood"})
        with pytest.raises(ValueError, match="already registered"):
            js.register_op(op)
    finally:
        OPS.pop("count_detections")
    with pytest.raises(ValueError, match="Juuri query op"):
        js.register_op(SarOp("match", frozenset(), run))


def test_to_context_budget(kg):
    result = js.query(kg, {"op": "coverage", "aoi": "toronto"})
    short = result.to_context(tokens=12)
    assert short == "COVERAGE: 2 acquisitions"
    with pytest.raises(ValueError):
        result.to_context(tokens=0)
