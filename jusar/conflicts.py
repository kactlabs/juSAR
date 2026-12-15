"""Contradicting specs across sources (FR-E3).

    report = js.conflicts(kg)
    for c in report:                      # e.g. two different incidence ranges for one mode
        print(c.to_context())
    report.dismissed                      # what Juuri flagged that is not a contradiction, and why

js.conflicts() is Juuri's conflict check (juuri.conflicts.find_conflicts, the
code behind kg.conflicts(): functional constraints, validity periods,
successions, cross_source_only) with two SAR changes.

More relations are single-valued. Juuri only checks the relations the ontology
marks functional. An acquisition is also in one band and on one track, and a
product has one product type, so IN_BAND, ON_TRACK and HAS_PRODUCT_TYPE are
checked too (SINGLE_VALUED). They are added for this check only; the ontology
is unchanged.

Equal values are not conflicts. Juuri compares values as text, so it reports:
  - one quantity written two ways: "29.1..46 deg" and "29.1–46.0°", "5.55 cm" and "0.0555 m"
  - one instant in two time zones: "2026-03-01T23:12:33Z" and "2026-03-02T00:12:33+01:00"
  - one polygon as GeoJSON and as WKT
  - a vocabulary value and a broader or narrower one: mode Spotlight and SlidingSpotlight, product type
    SLC and RSLC, or two names of one class ("iw" and "IW")
  - one platform in another letter case or spacing
Those are dropped and listed in report.dismissed with the reason. Anything that
cannot be read as the same value is kept: the check never guesses agreement.
"""

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Tuple

from juuri import Module, Schema, TripleStore
from juuri.conflicts import Conflict, find_conflicts
from juuri.retrieve import Fact, estimate_tokens

from .context import Citer
from .geo import Area, GeometryError
from .ontology.sar import PARAMETERS
from .quantities import QuantityError, checked
from .readers.scene import platform_name
from .readers.values import instant_key
from .times import TimeError

SINGLE_VALUED: Tuple[str, ...] = ("IN_BAND", "ON_TRACK", "HAS_PRODUCT_TYPE")
VOCABULARIES: Tuple[str, ...] = ("ImagingMode", "ProductType", "FrequencyBand", "OrbitState", "Polarization")
TIMES: Tuple[str, ...] = ("ACQUIRED_AT", "STARTS_AT", "ENDS_AT")


@dataclass(frozen=True)
class SarConflict:
    """A Juuri Conflict, with SAR citations.

    conflict: Juuri's Conflict (kind, a, b, reason, overlap, undated, succession, ...).
    sar_rule: True if the relation is single-valued by SINGLE_VALUED, not by the ontology.
    """

    conflict: Conflict
    sar_rule: bool
    citer: Citer = field(repr=False, compare=False)
    also_a: Tuple[Fact, ...] = ()
    also_b: Tuple[Fact, ...] = ()

    @property
    def cross_source(self) -> bool:
        """True if the two sides, with their other spellings, name sources and share none."""
        a = {p.source for f in (self.conflict.a, *self.also_a) for p in f.provenance if p.source}
        b = {p.source for f in (self.conflict.b, *self.also_b) for p in f.provenance if p.source}
        return bool(a) and bool(b) and a.isdisjoint(b)

    def to_context(self, max_refs: Optional[int] = 3) -> str:
        """Like Juuri's Conflict.to_context(), citing scenes by ID and acquisition time."""
        c = self.conflict
        rule = "single-valued in SAR" if self.sar_rule else c.kind
        lines = [f"CONFLICT ({rule}): {c.reason}"]
        for fact, also in ((c.a, self.also_a), (c.b, self.also_b)):
            refs = ", ".join(self.citer.refs(fact.provenance, max_refs))
            line = f"- {' '.join(fact.triple)} [{refs}]"
            for same in also:
                line += f"; also stated as {same.triple[2]} [{', '.join(self.citer.refs(same.provenance, max_refs))}]"
            lines.append(line)
        if c.undated:
            lines.append("(dates unknown: they may not overlap)")
        elif c.overlap is not None:
            start, end = c.overlap
            lines.append(f"(both hold {start or 'from the start'} to {end or 'now'})")
        if c.succession:
            lines.append(f"(probably a succession: '{' '.join(c.ends)}' has no end date, "
                         f"it may have ended on {c.suggested_end})")
        return "\n".join(lines)


@dataclass(frozen=True)
class Dismissed:
    """A Juuri conflict that is not one: the two values agree. reason says how."""

    conflict: Conflict
    reason: str


@dataclass
class SarConflictReport:
    """Conflicts, proven ones (dated overlap) first, as Juuri orders them.

    dismissed: Juuri conflicts dropped because the values agree. truncated: more conflicts than `limit`.
    """

    conflicts: List[SarConflict]
    dismissed: List[Dismissed]
    truncated: bool = False

    def __iter__(self):
        return iter(self.conflicts)

    def __len__(self) -> int:
        return len(self.conflicts)

    def to_context(self, tokens: int = 2000, count_tokens: Optional[Callable[[str], int]] = None) -> str:
        """Conflicts as cited text for a prompt, within a token budget. Empty if there are none."""
        if tokens < 1:
            raise ValueError("tokens must be positive")
        count = count_tokens or estimate_tokens
        used, parts = 0, []
        for c in self.conflicts:
            text = c.to_context()
            if used + count(text) <= tokens:
                used += count(text)
                parts.append(text)
        return "\n\n".join(parts)


class _View:
    """What find_conflicts() reads from a store: its schema (here with the SAR single-valued relations) and
    history()."""

    def __init__(self, kg: TripleStore, schema: Schema) -> None:
        self.schema, self.history = schema, kg.history


def _schema(kg: TripleStore) -> Schema:
    extra = {r: "functional" for r in SINGLE_VALUED
             if r in kg.schema.relations and "functional" not in kg.schema.constraints.get(r, ())}
    if not extra:
        return kg.schema
    return kg.schema.with_module(Module("sar-single-valued", constraints=extra, requires=["sar"]))


def agree(kg: TripleStore, predicate: str, a: str, b: str) -> Optional[str]:
    """How two objects of one single-valued relation say the same thing, or None if they differ."""
    if predicate in PARAMETERS:
        try:
            qa, qb = checked(predicate, a)[1], checked(predicate, b)[1]
        except QuantityError:
            return None
        return f"the same value, {qa.text}" if qa == qb else None
    if predicate in TIMES:
        try:
            return "the same instant" if instant_key(a, a, predicate, TimeError) == \
                instant_key(b, b, predicate, TimeError) else None
        except TimeError:
            return None
    if predicate == "HAS_GEOMETRY":
        try:
            return "the same polygon" if Area.parse(a) == Area.parse(b) else None
        except GeometryError:
            return None
    if predicate == "ACQUIRED_BY":
        return f"the same platform, {platform_name(a)}" if platform_name(a) == platform_name(b) else None
    if predicate == "ON_TRACK":
        return "the same track" if a.strip().lower() == b.strip().lower() else None
    schema = kg.schema
    ta, tb = kg.type_of(a), kg.type_of(b)
    if ta is None or tb is None or ta not in schema.classes or tb not in schema.classes:
        return None
    if not any(schema.is_a(ta, v) and schema.is_a(tb, v) for v in VOCABULARIES):
        return None
    if ta == tb:
        return f"both {ta}"
    if schema.is_a(ta, tb):
        return f"{ta} is a kind of {tb}"
    if schema.is_a(tb, ta):
        return f"{tb} is a kind of {ta}"
    return None


def conflicts(kg: TripleStore, as_of: Optional[str] = None, include_undated: bool = True,
              relations: Optional[Sequence[str]] = None, cross_source_only: bool = False,
              limit: int = 1000) -> SarConflictReport:
    """Contradicting facts, as kg.conflicts() finds them, with SAR's single-valued relations and without
    values that agree. Arguments as in Juuri's TripleStore.conflicts()."""
    if kg.schema is None or "sar" not in kg.schema.modules:
        raise ValueError("the store has no SAR schema; create it with jusar.sar_schema()")
    if limit < 1:
        raise ValueError("limit must be >= 1")
    schema = _schema(kg)
    # Juuri stops at its limit before juSAR drops the agreeing pairs, so it gets no limit of its own.
    found = find_conflicts(_View(kg, schema), as_of, include_undated, relations, cross_source_only, 10 ** 9)
    citer = Citer(kg)
    kept: List[Conflict] = []
    dismissed: List[Dismissed] = []
    for c in found:
        if c.kind == "functional" and c.a.triple[1] == c.b.triple[1]:
            why = agree(kg, c.a.triple[1], c.a.triple[2], c.b.triple[2])
            if why is not None:
                dismissed.append(Dismissed(c, why))
                continue
        kept.append(c)
    merged = _merge(kg, kept, dismissed, citer)
    return SarConflictReport(merged[:limit], dismissed, len(merged) > limit)


def _merge(kg: TripleStore, kept: List[Conflict], dismissed: List[Dismissed], citer: Citer) -> List[SarConflict]:
    """One SarConflict per disagreement: values that agree (a dismissed pair) are one side.

    Without this, "29.1..46 deg" and "29.1–46.0°" against "30..45 deg" would be two conflicts.
    """
    parent: dict = {}

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for d in dismissed:
        s, p, a = d.conflict.a.triple
        parent[root((s, p, a))] = root((s, p, d.conflict.b.triple[2]))
    out: List[SarConflict] = []
    index: dict = {}
    for c in kept:
        s, p, _ = c.a.triple
        ra, rb = root(c.a.triple), root(c.b.triple)
        key = (s, p, frozenset((ra, rb)))
        if key not in index:
            sar_rule = "functional" not in kg.schema.constraints.get(p, ())
            index[key] = (len(out), ra)
            out.append(SarConflict(c, sar_rule, citer))
            continue
        i, first_a = index[key]
        merged = out[i]
        sides = [list(merged.also_a), list(merged.also_b)]
        known = {merged.conflict.a.triple, merged.conflict.b.triple} | {f.triple for f in (*merged.also_a, *merged.also_b)}
        for fact, r in ((c.a, ra), (c.b, rb)):
            if fact.triple not in known:
                sides[0 if r == first_a else 1].append(fact)
                known.add(fact.triple)
        out[i] = SarConflict(merged.conflict, merged.sar_rule, citer, tuple(sides[0]), tuple(sides[1]))
    return out
