"""Adding reasoner facts as Juuri inferred facts (FR-F3). The only juSAR module that uses Juuri internals.

Juuri 0.5 has no public way to add an inferred fact from outside its own rules
(see juuri-proposals.md, proposal 2). Juuri marks a triple as inferred when
every provenance record has inferred=True, and explain() reads the store's
derivations. This module writes those two things the way Juuri's own rule
engine (juuri.infer.Reasoner.emit) does, and nothing else.

check() runs first on every call: if a Juuri release changes these internals,
juSAR raises InternalsError instead of writing something Juuri cannot read.
"""

from datetime import datetime, timezone
from typing import Optional, Sequence, Tuple

import juuri
from juuri import Derivation, Provenance, TripleStore
from juuri.infer import MAX_DERIVATIONS
from juuri.temporal import parse_date

Triple = Tuple[str, str, str]
_ATTRS = ("_insert", "_prov", "_derivations", "_clear_inferred", "_data_changed", "_run_rules",
          "_stated", "_inference", "_inference_stale")


class InternalsError(RuntimeError):
    """This Juuri release does not have the internals juSAR uses to add inferred facts."""


def check(kg: TripleStore) -> None:
    missing = [a for a in _ATTRS if not hasattr(kg, a)]
    fields = getattr(Provenance, "__dataclass_fields__", {})
    if missing or "inferred" not in fields or not hasattr(Derivation, "__dataclass_fields__"):
        raise InternalsError(f"juuri {juuri.__version__} lacks {missing or ['Provenance.inferred / Derivation']}; "
                             "juSAR's reasoner support needs juuri>=0.5.0,<0.6")


def clear(kg: TripleStore) -> None:
    """Drop every inferred fact, then let Juuri redo its own rules per its inference mode.

    "auto": its rules are recomputed now; "manual": they stay dropped and kg.inference_stale is set;
    "off": nothing.
    """
    check(kg)
    kg._clear_inferred()
    kg._data_changed()


def add(kg: TripleStore, triple: Triple, parents: Sequence[Triple], rule: str, source: str, chunk_id: str,
        confidence: Optional[float], timestamp: Optional[str], valid_from: Optional[str],
        valid_to: Optional[str]) -> None:
    """Add one inferred fact: a record with inferred=True under `source`, and a derivation named `rule`.

    The caller has checked the fact against the schema (readers.common.plan) and that both entities are in
    stated facts, so no entity type or vector changes: like Juuri's rules, this only links known entities.
    A triple that is already stated keeps its stated records only, and just gains the derivation.
    """
    check(kg)
    s, p, o = kg.canonical(triple[0]), triple[1], kg.canonical(triple[2])
    tid = kg._insert(s, p, o)
    records = kg._prov.setdefault(tid, [])
    found = kg._derivations.setdefault(tid, [])
    derivation = Derivation(rule, p, tuple((kg.canonical(a), b, kg.canonical(c)) for a, b, c in parents))
    if derivation not in found and len(found) < MAX_DERIVATIONS:
        found.append(derivation)
    if not any(not r.inferred for r in records):    # a stated triple's own records decide when it holds
        version = kg.schema.version if kg.schema is not None else None
        record = Provenance(source, chunk_id, confidence, timestamp or datetime.now(timezone.utc).isoformat(),
                            parse_date(valid_from), parse_date(valid_to, end=True), version, None, True)
        if all(r.key != record.key for r in records):
            records.append(record)
    if kg._inference == "auto":
        kg._run_rules([tid])                        # Juuri's rules build on the new fact, as after kg.add()
    elif kg._inference == "manual":
        kg._inference_stale = True
