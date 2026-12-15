"""FR-E2: verify() grounding checks using SAR rules (e.g. a claimed C-band product from an L-band mission is
flagged)."""

import hashlib
import json
import math
from pathlib import Path

import juuri as jr
import pytest

import jusar as js

FIX = Path(__file__).parent / "fixtures"
ID1 = "S1A_IW_GRDH_1SDV_20260301T231233_20260301T231258_063012_07E1A4_9F3C"
ID2 = "S1A_IW_GRDH_1SDV_20260313T231233_20260313T231258_063187_07E7C2_1B2D"
A1 = f"{ID1}#acquisition"
QPDH = "NISAR_L1_PR_RSLC_010_164_D_076_2005_QPDH_A_20260120T140558_20260120T140633_X05010_N_F_J_001"
CAP_SS = "CAPELLA_C13_SS_SLC_HH_20260819153732_20260819153747"


@pytest.fixture(scope="module")
def kg():
    store = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(store, FIX / "stac")
    js.ingest_stac(store, FIX / "vendors")
    js.ingest_nisar(store, FIX / "nisar")
    # A NISAR product whose own scene states no band: its mission's scenes are L-band.
    store.add("NISAR_DISP_1", "DERIVED_FROM", "nisar-extra#acquisition", subject_type="Product",
              object_type="Acquisition", source="disp.log")
    store.add("nisar-extra#acquisition", "ACQUIRED_BY", "nisar", source="disp.log")
    return store


def contradiction(kg, s, p, o):
    return js.check_claim(kg, s, p, o)


# -- the rules, one claim at a time --------------------------------------------------

def test_mission_with_several_platforms():
    # Sentinel-1C states no band of its own here; Sentinel-1A, of the same mission, is C-band.
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add("S1C_X#acquisition", "ACQUIRED_BY", "sentinel-1c", subject_type="Acquisition", object_type="Platform",
           source="s1c.json")
    kg.add("sentinel-1c", "PART_OF", "sentinel-1", source="s1c.json")
    c = js.check_claim(kg, "S1C_X#acquisition", "IN_BAND", "L-band")
    assert c.reason == "every other scene of its platform and mission is C-band"
    assert js.check_claim(kg, "S1C_X#acquisition", "IN_BAND", "C-band") is None


def test_band_of_the_scene(kg):
    c = contradiction(kg, ID1, "IN_BAND", "L-band")
    assert c.rule == "band" and c.reason == "the store gives band C-band"
    assert c.evidence[0][0] == (A1, "IN_BAND", "C-band") and c.evidence[0][1] == (f"{ID1} (2026-03-01T23:12:33.12Z)",)
    assert contradiction(kg, ID1, "IN_BAND", "C-band") is None
    assert contradiction(kg, A1, "IN_BAND", "C") is None and contradiction(kg, A1, "IN_BAND", "CBand") is None


def test_c_band_product_from_an_l_band_mission(kg):
    # The FR-E2 example: the product's own scene states no band, but every scene of its mission is L-band.
    c = contradiction(kg, "NISAR_DISP_1", "IN_BAND", "C-band")
    assert c.rule == "band" and c.reason == "every other scene of its platform and mission is L-band"
    assert all(t[1] == "IN_BAND" and t[2] == "L-band" for t, _ in c.evidence)
    assert contradiction(kg, "NISAR_DISP_1", "IN_BAND", "L-band") is None
    assert contradiction(kg, "nisar", "IN_BAND", "C-band").reason == "the store gives band L-band"   # the platform


def test_mode_and_its_subclasses(kg):
    assert contradiction(kg, ID1, "IN_MODE", "EW").reason == "the store gives mode IW"
    assert contradiction(kg, ID1, "IN_MODE", "iw") is None
    assert contradiction(kg, CAP_SS, "IN_MODE", "Spotlight") is None       # SlidingSpotlight is a Spotlight
    assert contradiction(kg, CAP_SS, "IN_MODE", "sliding_spotlight") is None
    assert contradiction(kg, CAP_SS, "IN_MODE", "Stripmap") is not None
    assert contradiction(kg, f"{QPDH}#acquisition", "IN_MODE", "Stripmap") is None   # NISAR states no mode


def test_polarization_orbit_track_platform(kg):
    assert contradiction(kg, ID1, "HAS_POLARIZATION", "HH").reason == "the store gives polarizations VH, VV"
    assert contradiction(kg, ID1, "HAS_POLARIZATION", "vv") is None
    assert contradiction(kg, ID1, "HAS_ORBIT_STATE", "descending").reason == "the store gives orbit state Ascending"
    assert contradiction(kg, ID1, "HAS_ORBIT_STATE", "Ascending") is None
    assert contradiction(kg, ID1, "ON_TRACK", "sentinel-1/track/40") is not None
    assert contradiction(kg, ID1, "ACQUIRED_BY", "Sentinel-1B").reason == "the store gives platform sentinel-1a"
    assert contradiction(kg, ID1, "ACQUIRED_BY", "Sentinel-1A") is None


def test_product_type_and_its_kinds(kg):
    assert contradiction(kg, ID1, "HAS_PRODUCT_TYPE", "SLC").reason == "the store gives product type GRD"
    assert contradiction(kg, QPDH, "HAS_PRODUCT_TYPE", "SLC") is None      # RSLC is a kind of SLC
    assert contradiction(kg, QPDH, "HAS_PRODUCT_TYPE", "RSLC") is None
    assert contradiction(kg, QPDH, "HAS_PRODUCT_TYPE", "GRD") is not None


def test_dates(kg):
    assert contradiction(kg, ID1, "ACQUIRED_AT", "2026-03-02").reason == "the store gives 2026-03-01"
    assert contradiction(kg, ID1, "ACQUIRED_AT", "2026-03-01") is None
    assert contradiction(kg, ID1, "ACQUIRED_AT", "2026-03-01T23:12:45Z") is None
    assert contradiction(kg, ID2, "STARTS_AT", "2026-03-14") is not None   # the Item only states datetime
    assert contradiction(kg, ID1, "ACQUIRED_AT", "early March") is None    # not a date: nothing to compare


def test_numbers_with_units(kg):
    item = "CAPELLA_C13_SM_SLC_HH_20260626121031_20260626121041"
    assert contradiction(kg, item, "INCIDENCE_ANGLE", "45 deg").reason == "the store gives 33.9 deg"
    assert contradiction(kg, item, "INCIDENCE_ANGLE", "30..35 deg") is None
    assert contradiction(kg, item, "CENTER_FREQUENCY", "9650 MHz") is None  # unit conversion
    assert contradiction(kg, item, "CENTER_FREQUENCY", "5.405 GHz") is not None
    assert contradiction(kg, item, "RESOLUTION_RANGE", "66 cm") is None
    assert contradiction(kg, item, "INCIDENCE_ANGLE", "steep") is None     # not a number: nothing to compare


def test_never_guesses(kg):
    assert contradiction(kg, "Sentinel-9X", "IN_BAND", "C-band") is None   # unknown subject
    assert contradiction(kg, "ESA", "IN_BAND", "C-band") is None
    assert contradiction(kg, ID1, "IN_BAND", "Ku-band") is None           # not a band the ontology knows
    assert contradiction(kg, ID1, "OPERATED_BY", "NASA") is None          # no rule for this relation
    assert contradiction(kg, ID1, "INVENTED_BY", "x") is None


def test_text_facts_that_disagree_are_cited_too():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add(A1, "HAS_POLARIZATION", "HH", object_type="HH", source="report.txt", chunk_id="report.txt#2")
    assert contradiction(kg, ID1, "HAS_POLARIZATION", "HH") is None       # a source states it, so not contradicted


# -- verify(): Juuri's check plus the rules ---------------------------------------------

class HashEmbedder:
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


class ClaimsLLM:
    def __init__(self, claims):
        self.claims, self.prompts = claims, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return json.dumps({"claims": [dict(zip(("subject", "predicate", "object"), c)) for c in self.claims]})


def test_verify_adds_contradictions_to_juuris_result(kg):
    kg.embed(HashEmbedder())
    hits = kg.retrieve(A1, HashEmbedder(), seeds=1)
    llm = ClaimsLLM([(A1, "IN_MODE", "IW"), (A1, "IN_BAND", "L-band"), (A1, "HAS_POLARIZATION", "VV")])
    result = js.verify(kg, f"{ID1} is an IW scene in L-band with VV.", hits, llm)
    statuses = {c.object: c.status for c in result.claims}
    assert statuses["IW"] == "supported" and statuses["VV"] == "supported"
    assert statuses["L-band"] == "unsupported"                             # all Juuri can say
    (c,) = result.contradictions
    assert (c.object, c.rule) == ("L-band", "band")                         # juSAR: the store says C-band
    assert not result.grounded and result.score == pytest.approx(2 / 3)
    text = result.to_context()
    assert "UNSUPPORTED: " in text and f"CONTRADICTED: {A1} IN_BAND L-band (the store gives band C-band)" in text
    assert f"  - {A1} IN_BAND C-band [{ID1} (2026-03-01T23:12:33.12Z)]" in text


def test_a_supported_claim_can_still_be_contradicted():
    kg = jr.TripleStore(schema=js.sar_schema())
    js.ingest_stac(kg, FIX / "stac")
    kg.add(A1, "IN_MODE", "EW", object_type="EW", source="wrong.txt")        # two sources disagree
    kg.embed(HashEmbedder())
    hits = kg.retrieve(A1, HashEmbedder(), seeds=1)
    result = js.verify(kg, "It was EW.", hits, ClaimsLLM([(A1, "IN_MODE", "EW")]))
    assert result.claims[0].status == "supported" and result.contradictions == ()   # EW is stated: not contradicted
    assert "IN_MODE" in str(kg.conflicts())                                  # the disagreement shows in conflicts()


def test_grounded_answer(kg):
    kg.embed(HashEmbedder())
    hits = kg.retrieve(A1, HashEmbedder(), seeds=1)
    result = js.verify(kg, "IW, VV.", hits, ClaimsLLM([(A1, "IN_MODE", "IW"), (A1, "HAS_POLARIZATION", "VV")]))
    assert result.grounded and result.score == 1.0 and result.contradictions == ()


def test_no_claims():
    kg = jr.TripleStore(schema=js.sar_schema())
    kg.add("sentinel-1a", "PART_OF", "sentinel-1", subject_type="Platform", object_type="Mission")
    kg.embed(HashEmbedder())
    result = js.verify(kg, "Nothing to say.", kg.retrieve("x", HashEmbedder()), ClaimsLLM([]))
    assert result.score is None and not result.grounded and result.to_context() == ""


def test_check_claims_takes_tuples_and_juuri_claims(kg):
    found = js.check_claims(kg, [(ID1, "IN_BAND", "X"), (ID1, "IN_MODE", "IW"),
                                 jr.Claim(ID1, "HAS_ORBIT_STATE", "descending", "unsupported")])
    assert [c.rule for c in found] == ["band", "orbit state"]
