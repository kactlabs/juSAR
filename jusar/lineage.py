"""Product lineage and impact over DERIVED_FROM (FR-D3).

    js.lineage(kg, "DISP_2026_Q1")       # upstream: what the product was made from, down to the sources
    js.impact(kg, "S1A_..._9F3C#acquisition")   # downstream: every product made from it

Both are Juuri's own walks: lineage() is kg.root_cause(entity, "DERIVED_FROM")
and impact() is kg.blast_radius(entity, "DERIVED_FROM"). They follow stated
facts only, so the shortcuts that transitive inference adds to DERIVED_FROM
never show up as extra chains, and every hop keeps its provenance.

On top of Juuri's chains a Lineage gives the entities at the ends (the sources
upstream, the final products downstream), every entity reached with its fewest
hops and its class, and whether any chain hit a cycle or max_hops.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from juuri import TripleStore
from juuri.paths import Chain

RELATION = "DERIVED_FROM"


class LineageError(ValueError):
    """A lineage or impact query that cannot run (an entity the store does not have)."""


@dataclass(frozen=True)
class Lineage:
    """The result of lineage() or impact().

    entity: the entity asked about (its canonical name). direction: "upstream" or "downstream".
    chains: Juuri's chains, one per branch, each hop with its provenance.
    depths: every entity reached, with the fewest DERIVED_FROM hops from `entity`.
    types: the class of each entity reached (None if untyped).
    ends: the sources (upstream) or final products (downstream), sorted; empty if there is nothing beyond `entity`.
    cyclic: some branch came back to an entity already on it. truncated: some branch stopped at max_hops.
    """

    entity: str
    direction: str
    chains: Tuple[Chain, ...]
    depths: Dict[str, int]
    types: Dict[str, Optional[str]]
    ends: Tuple[str, ...]
    cyclic: bool
    truncated: bool

    @property
    def entities(self) -> List[str]:
        """Every entity reached, nearest first."""
        return sorted(self.depths, key=lambda e: (self.depths[e], e))

    @property
    def complete(self) -> bool:
        """No branch hit a cycle or max_hops, so `ends` is the whole answer."""
        return not (self.cyclic or self.truncated)

    def to_context(self) -> str:
        """Cited text for a prompt: one numbered block per branch, from Juuri's Chain.to_context()."""
        title = "LINEAGE" if self.direction == "upstream" else "IMPACT"
        blocks = [c.to_context(f"{title} of {self.entity}, branch {i}") for i, c in enumerate(self.chains, 1)]
        return "\n\n".join(blocks)


def _walk(kg: TripleStore, entity: str, direction: str, max_hops: int) -> Lineage:
    chains = kg.root_cause(entity, RELATION, max_hops) if direction == "upstream" \
        else kg.blast_radius(entity, RELATION, max_hops)
    if not chains:
        raise LineageError(f"'{entity}' is not in the store")
    start = chains[0].start
    depths: Dict[str, int] = {}
    for chain in chains:
        for hop, (s, _, o) in enumerate(chain.triples, 1):
            reached = o if direction == "upstream" else s
            if reached != start and (reached not in depths or hop < depths[reached]):
                depths[reached] = hop
    ends = sorted({c.end for c in chains if c.triples and not c.cyclic and not c.truncated})
    return Lineage(start, direction, tuple(chains), depths, {e: kg.type_of(e) for e in depths}, tuple(ends),
                   any(c.cyclic for c in chains), any(c.truncated for c in chains))


def lineage(kg: TripleStore, product: str, max_hops: int = 10) -> Lineage:
    """Upstream: what `product` was DERIVED_FROM, branch by branch, down to its sources."""
    return _walk(kg, product, "upstream", max_hops)


def impact(kg: TripleStore, item: str, max_hops: int = 10) -> Lineage:
    """Downstream: every product DERIVED_FROM `item` (a scene, acquisition or product), branch by branch."""
    return _walk(kg, item, "downstream", max_hops)
