"""FR-D3: lineage(product) and impact(item): upstream sources and downstream products, built on Juuri
root_cause / blast_radius over DERIVED_FROM."""

from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
A1, A2 = f"{ID1}#acquisition", f"{ID2}#acquisition"


def store():
    """Two real scenes, an interferogram made from their products, and two products made from it."""
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add("IFG", "DERIVED_FROM", ID1, subject_type="Product", source="processing.log")
    kg.add("IFG", "HAS_PRODUCT_TYPE", "Interferogram", object_type="Interferogram", source="processing.log")
    kg.add("IFG", "DERIVED_FROM", ID2, source="processing.log")
    kg.add("DISP", "DERIVED_FROM", "IFG", subject_type="Product", source="processing.log")
    kg.add("DISP", "HAS_PRODUCT_TYPE", "Displacement", object_type="Displacement", source="processing.log")
    kg.add("COH", "DERIVED_FROM", "IFG", subject_type="Product", source="processing.log")
    kg.add("COH", "HAS_PRODUCT_TYPE", "Coherence", object_type="Coherence", source="processing.log")
    return kg


def test_lineage_reaches_the_sources():
    kg = store()
    result = js.lineage(kg, "DISP")
    assert result.direction == "upstream" and result.entity == "DISP"
    assert result.ends == (A1, A2)
    assert result.depths == {"IFG": 1, ID1: 2, ID2: 2, A1: 3, A2: 3}
    assert result.entities == ["IFG", ID1, ID2, A1, A2]
    assert result.types["IFG"] == "Product" and result.types[A1] == "Acquisition"
    assert result.complete and len(result.chains) == 2
    assert [t[2] for t in result.chains[0].triples] == ["IFG", ID1, A1]


def test_impact_reaches_the_final_products():
    kg = store()
    result = js.impact(kg, A1)
    assert result.direction == "downstream"
    assert result.ends == ("COH", "DISP")
    assert result.depths == {ID1: 1, "IFG": 2, "COH": 3, "DISP": 3}
    assert js.impact(kg, ID2).ends == ("COH", "DISP")
    assert js.impact(kg, "IFG").ends == ("COH", "DISP")


def test_built_on_juuri_root_cause_and_blast_radius():
    kg = store()
    assert list(js.lineage(kg, "DISP").chains) == kg.root_cause("DISP", "DERIVED_FROM")
    assert list(js.impact(kg, A1).chains) == kg.blast_radius(A1, "DERIVED_FROM")


def test_nothing_beyond():
    kg = store()
    sources = js.lineage(kg, A1)
    assert sources.ends == () and sources.depths == {} and sources.complete
    assert js.impact(kg, "DISP").ends == ()


def test_unknown_entity_is_an_error():
    with pytest.raises(js.LineageError, match="not in the store"):
        js.lineage(store(), "DISPP")
    with pytest.raises(js.LineageError):
        js.impact(store(), "nope")


def test_inferred_shortcuts_add_no_chains():
    kg = store()
    plain = js.lineage(kg, "DISP")
    kg.set_inference("auto")                                     # DERIVED_FROM is transitive: adds DISP -> A1 etc.
    assert ("DISP", "DERIVED_FROM", A1) in set(kg.find("DISP", "DERIVED_FROM"))
    inferred = js.lineage(kg, "DISP")
    assert inferred.ends == plain.ends and inferred.depths == plain.depths
    assert len(inferred.chains) == len(plain.chains)


def test_every_hop_keeps_its_provenance():
    kg = store()
    (first, _) = js.lineage(kg, "DISP").chains
    sources = [{r.source for r in prov} for prov in first.provenance]
    assert sources == [{"processing.log"}, {"processing.log"}, {ID1}]   # the last hop is the STAC reader's fact
    text = js.lineage(kg, "DISP").to_context()
    assert "LINEAGE of DISP, branch 1:" in text and f"{ID1} DERIVED_FROM {A1}" in text and "[" in text


def test_cycles_and_max_hops_are_reported():
    kg = store()
    kg.add(A1, "DERIVED_FROM", "DISP", source="bad.txt")          # a loop: not a real lineage
    looped = js.lineage(kg, "DISP")
    assert looped.cyclic and not looped.complete
    assert A2 in looped.ends and A1 not in looped.ends          # the looping branch has no single end
    short = js.lineage(store(), "DISP", max_hops=1)
    assert short.truncated and short.ends == () and short.depths == {"IFG": 1}


def test_text_extracted_facts_join_the_lineage():
    kg = store()
    kg.add("FLOOD_MAP", "DERIVED_FROM", "COH", subject_type="Product", source="report.txt", chunk_id="report.txt#0")
    assert js.impact(kg, A1).ends == ("DISP", "FLOOD_MAP")
    assert js.lineage(kg, "FLOOD_MAP").ends == (A1, A2)
