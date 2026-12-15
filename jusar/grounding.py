"""SAR grounding checks: claims in an LLM answer that contradict the store (FR-E2).

    result = js.verify(kg, answer, hits, llm)
    result.grounded           # every claim supported and none contradicted
    result.contradictions     # claims the store's metadata contradicts, with cited evidence

Juuri's verify() marks each claim of the answer supported or unsupported by
whether a retrieved triple backs it. It never compares a claim with what the
store says, so "S1B_..._ECC8 is L-band" is merely unsupported, although the
store says the scene is C-band. js.verify() runs Juuri's check unchanged,
then checks every claim it extracted against SAR rules (check_claim()):

  IN_BAND           the scene's band; if the scene states none, the bands of every scene the
                    platforms of its mission took ("a C-band product from an L-band mission")
  IN_MODE, HAS_ORBIT_STATE, ON_TRACK, ACQUIRED_BY
                    the value the scene states
  HAS_POLARIZATION  the scene's polarizations
  HAS_PRODUCT_TYPE  the stated type, or a broader or narrower kind of it (SLC for an RSLC product is fine)
  ACQUIRED_AT, STARTS_AT, ENDS_AT
                    the claimed UTC date against the scene's acquisition date
  numeric parameters (INCIDENCE_ANGLE, WAVELENGTH, ...)
                    the claimed value against the stated one, after unit conversion

A claim about a product is checked against the scenes it was made from, one
about a platform or mission against the scenes it took. A claim whose subject
the store does not know, or about which the store states nothing, is not
contradicted: the rules never guess.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from juuri import QueryError, TripleStore
from juuri.query import link_entity
from juuri.verify import Claim, Verification

from .context import Citer
from .ontology.mapping import MappingError, mode_class
from .ontology.sar import BANDS, ORBIT_STATES, PARAMETERS, POLARIZATIONS
from .quantities import QuantityError, checked, values_for
from .readers.scene import platform_name
from .times import TimeError, own_span

Triple = Tuple[str, str, str]
_ORBITS = {s.lower(): s for s in ORBIT_STATES}
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


@dataclass(frozen=True)
class Contradiction:
    """A claim the store contradicts.

    subject / predicate / object: the claim. rule: which check found it.
    reason: one sentence. evidence: the stored facts that contradict it, each with its citations.
    """

    subject: str
    predicate: str
    object: str
    rule: str
    reason: str
    evidence: Tuple[Tuple[Triple, Tuple[str, ...]], ...]

    def to_context(self) -> str:
        lines = [f"CONTRADICTED: {self.subject} {self.predicate} {self.object} ({self.reason})"]
        lines += [f"  - {' '.join(t)} [{', '.join(refs)}]" for t, refs in self.evidence]
        return "\n".join(lines)


@dataclass(frozen=True)
class SarVerification:
    """Juuri's Verification with the SAR contradictions added.

    verification: Juuri's result, unchanged. contradictions: claims the store contradicts (a claim
    Juuri found supported can also be contradicted, when sources disagree).
    """

    verification: Verification
    contradictions: Tuple[Contradiction, ...]

    @property
    def claims(self) -> List[Claim]:
        return self.verification.claims

    def _contradicted(self, claim: Claim) -> bool:
        return any((c.subject, c.predicate, c.object) == (claim.subject, claim.predicate, claim.object)
                   for c in self.contradictions)

    @property
    def grounded(self) -> bool:
        """At least one claim, every claim supported, and none contradicted."""
        return self.verification.grounded and not self.contradictions

    @property
    def score(self) -> Optional[float]:
        """Share of claims that are supported and not contradicted; None if the answer made no claims."""
        if not self.claims:
            return None
        good = [c for c in self.verification.supported if not self._contradicted(c)]
        return len(good) / len(self.claims)

    def to_context(self) -> str:
        """Every claim with Juuri's status, then every contradiction with its cited evidence."""
        parts = [self.verification.to_context()] if self.claims else []
        parts += [c.to_context() for c in self.contradictions]
        return "\n".join(p for p in parts if p)


# -- what the store states --------------------------------------------------------

def _is(kg: TripleStore, entity: str, cls: str) -> bool:
    kind = kg.type_of(entity)
    return kind is not None and cls in kg.schema.classes and kg.schema.is_a(kind, cls)


def _acquisitions(kg: TripleStore, entity: str) -> List[str]:
    """The acquisitions a claim about `entity` is about: itself, those a product was made from, or those a
    platform or mission took."""
    if _is(kg, entity, "Acquisition"):
        return [entity]
    if _is(kg, entity, "Platform"):
        return sorted({s for s, _, _ in kg.find(predicate="ACQUIRED_BY", obj=entity, inferred=False)})
    if _is(kg, entity, "Mission"):
        platforms = {s for s, _, _ in kg.find(predicate="PART_OF", obj=entity, inferred=False) if _is(kg, s, "Platform")}
        return sorted({a for p in platforms for a in _acquisitions(kg, p)})
    found: Set[str] = set()
    for chain in kg.root_cause(entity, "DERIVED_FROM"):
        for _, _, reached in chain.triples:
            if _is(kg, reached, "Acquisition"):
                found.add(reached)
    return sorted(found)


def _stated(kg: TripleStore, entities: Sequence[str], relation: str) -> List[Triple]:
    return sorted(t for e in entities for t in kg.find(e, relation, inferred=False))


def _mission_scenes(kg: TripleStore, acquisitions: Sequence[str]) -> List[str]:
    """Every scene taken by the acquisitions' platforms, and by the other platforms of their missions.

    A single-satellite mission such as NISAR has no PART_OF: its platform is the mission.
    """
    platforms = {o for _, _, o in _stated(kg, acquisitions, "ACQUIRED_BY")}
    missions = {o for p in platforms for _, _, o in kg.find(p, "PART_OF", inferred=False) if _is(kg, o, "Mission")}
    scenes = {a for p in platforms for a in _acquisitions(kg, p)} | {a for m in missions for a in _acquisitions(kg, m)}
    return sorted(scenes - set(acquisitions))


# -- claimed values -----------------------------------------------------------------

def _band(text: str) -> Optional[str]:
    t = text.strip()
    for suffix in ("-band", " band", "band"):
        if t.lower().endswith(suffix):
            t = t[:-len(suffix)]
            break
    t = t.strip().upper()
    return t if t in BANDS else None


def _band_of(kg: TripleStore, entity: str) -> Optional[str]:
    kind = kg.type_of(entity) or ""
    return kind[:-4] if kind.endswith("Band") and kind[:-4] in BANDS else _band(entity)


# -- the rules ------------------------------------------------------------------------

Rule = Callable[[TripleStore, str, str, Citer], Optional[Tuple[str, str, List[Triple]]]]


def _differs(relation: str, claimed: str, normalise: Callable[[str], Optional[str]], what: str) -> Rule:
    """A rule for a relation whose stated values are complete for the scene: a claimed value not among them."""
    def rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
        want = normalise(obj)
        if want is None:
            return None
        acqs = _acquisitions(kg, subject)
        stated = _stated(kg, acqs, relation)
        if not stated:
            return None
        values = {normalise(o) for _, _, o in stated}
        if want in values:
            return None
        return claimed, f"the store gives {what} {', '.join(sorted(v for v in values if v))}", stated
    return rule


def _band_rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
    want = _band(obj)
    if want is None:
        return None
    acqs = _acquisitions(kg, subject)
    stated = _stated(kg, acqs, "IN_BAND")
    level = "band"
    if not stated:                                     # nothing on the scene itself: what does its mission use?
        stated = _stated(kg, _mission_scenes(kg, acqs), "IN_BAND")
        level = "every other scene of its platform and mission is"
    if not stated:
        return None
    bands = {_band_of(kg, o) for _, _, o in stated}
    if want in bands:
        return None
    named = ", ".join(f"{b}-band" for b in sorted(b for b in bands if b))
    reason = f"the store gives band {named}" if level == "band" else f"{level} {named}"
    return "band", reason, stated if len(stated) <= 3 else stated[:3]


def _type_rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
    schema = kg.schema
    want = obj.strip()
    if want not in schema.classes or not schema.is_a(want, "ProductType"):
        return None
    stated = sorted(kg.find(subject, "HAS_PRODUCT_TYPE", inferred=False))
    types = [kg.type_of(o) or o for _, _, o in stated]
    if not stated or any(t in schema.classes and (schema.is_a(t, want) or schema.is_a(want, t)) for t in types):
        return None
    return "product type", f"the store gives product type {', '.join(sorted(set(types)))}", stated


def _mode_rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
    try:
        want = mode_class(obj)
    except MappingError:
        return None
    stated = _stated(kg, _acquisitions(kg, subject), "IN_MODE")
    if not stated:
        return None
    schema = kg.schema
    modes = [kg.type_of(o) or o for _, _, o in stated]
    if any(m in schema.classes and (schema.is_a(m, want) or schema.is_a(want, m)) for m in modes):
        return None                                  # "Spotlight" for a SlidingSpotlight scene is right, if broader
    return "mode", f"the store gives mode {', '.join(sorted(set(modes)))}", stated


def _date_rule(relation: str) -> Rule:
    def rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
        m = _DATE.match(obj.strip())
        if not m:
            return None
        try:
            claimed = date.fromisoformat(m.group(1))
        except ValueError:
            return None
        stated: List[Triple] = []
        days = set()
        for acq in _acquisitions(kg, subject):
            try:
                span = own_span(kg, acq)
            except TimeError:
                continue
            if span is None:
                continue
            days.add((span.end if relation == "ENDS_AT" else span.start).date())
            facts = sorted(kg.find(acq, relation, inferred=False))
            if not facts:                            # e.g. a STARTS_AT claim on a scene that only states ACQUIRED_AT
                facts = sorted(t for r in ("STARTS_AT", "ACQUIRED_AT", "ENDS_AT") for t in kg.find(acq, r, inferred=False))
            stated += facts
        if not days or claimed in days:
            return None
        return "date", f"the store gives {', '.join(d.isoformat() for d in sorted(days))}", sorted(set(stated))
    return rule


def _parameter_rule(relation: str) -> Rule:
    def rule(kg: TripleStore, subject: str, obj: str, citer: Citer):
        try:
            _, want = checked(relation, obj)
        except QuantityError:
            return None
        try:
            known = values_for(kg, subject, relation)
        except QuantityError:
            return None
        if not known:
            return None
        if any(q.low <= want.high and want.low <= q.high for _, q in known):
            return None
        evidence = [t for holder, _ in known for t in kg.find(holder, relation, inferred=False)]
        return relation.lower(), f"the store gives {', '.join(q.text for _, q in known)}", sorted(set(evidence))
    return rule


def _pol(text: str) -> Optional[str]:
    t = text.strip().upper()
    return t if t in POLARIZATIONS else None


def _orbit(text: str) -> Optional[str]:
    return _ORBITS.get(text.strip().lower())


RULES: Dict[str, Rule] = {
    "IN_BAND": _band_rule,
    "IN_MODE": _mode_rule,
    "HAS_POLARIZATION": _differs("HAS_POLARIZATION", "polarization", _pol, "polarizations"),
    "HAS_ORBIT_STATE": _differs("HAS_ORBIT_STATE", "orbit state", _orbit, "orbit state"),
    "ON_TRACK": _differs("ON_TRACK", "track", lambda t: t.strip().lower() or None, "track"),
    "ACQUIRED_BY": _differs("ACQUIRED_BY", "platform", lambda t: platform_name(t) or None, "platform"),
    "HAS_PRODUCT_TYPE": _type_rule,
    "ACQUIRED_AT": _date_rule("ACQUIRED_AT"),
    "STARTS_AT": _date_rule("STARTS_AT"),
    "ENDS_AT": _date_rule("ENDS_AT"),
}
RULES.update({relation: _parameter_rule(relation) for relation in PARAMETERS})


def check_claim(kg: TripleStore, subject: str, predicate: str, obj: str,
                citer: Optional[Citer] = None) -> Optional[Contradiction]:
    """The contradiction the store holds against one claim, or None (consistent, or nothing to check against)."""
    rule = RULES.get(predicate)
    if rule is None or kg.schema is None:
        return None
    try:
        entity = link_entity(kg, subject)
    except QueryError:                               # a subject the store does not know: nothing to compare
        return None
    citer = citer or Citer(kg)
    found = rule(kg, entity, obj, citer)
    if found is None:
        return None
    name, reason, evidence = found
    cited = tuple((t, tuple(citer.refs(kg.provenance(*t), 3))) for t in evidence)
    return Contradiction(subject, predicate, obj, name, reason, cited)


def check_claims(kg: TripleStore, claims: Sequence[Any]) -> Tuple[Contradiction, ...]:
    """check_claim() for each claim, given as juuri Claims or (subject, predicate, object) tuples."""
    citer = Citer(kg)
    out = []
    for claim in claims:
        s, p, o = (claim.subject, claim.predicate, claim.object) if isinstance(claim, Claim) else claim
        found = check_claim(kg, s, p, o, citer)
        if found is not None:
            out.append(found)
    return tuple(out)


def verify(kg: TripleStore, answer: str, hits: Any, llm: Any) -> SarVerification:
    """Juuri's grounding check (kg.verify(answer, hits, llm)) plus the SAR rules on every claim it extracted."""
    verification = kg.verify(answer, hits, llm)
    return SarVerification(verification, check_claims(kg, verification.claims))
