"""SAR rules that Juuri inference, validate() and cardinality cannot express (FR-A4)."""

from typing import List

from juuri import TripleStore


def _single(kg: TripleStore, subject: str, predicate: str) -> List[str]:
    return sorted({t[2] for t in kg.find(subject=subject, predicate=predicate, inferred=False)})


def insar_pair_problems(kg: TripleStore, first: str, second: str) -> List[str]:
    """Reasons `first` and `second` cannot form an InSAR pair. An empty list means they can.

    A pair must share track and mode. A missing track or mode is reported, not assumed.
    """
    problems: List[str] = []
    if first == second:
        problems.append("an acquisition cannot be paired with itself")
    for relation, label in (("ON_TRACK", "track"), ("IN_MODE", "mode")):
        a, b = _single(kg, first, relation), _single(kg, second, relation)
        if not a or not b:
            missing = [name for name, values in ((first, a), (second, b)) if not values]
            problems.append(f"no {label} recorded for {', '.join(missing)}")
        elif set(a) != set(b):
            problems.append(f"different {label}: {first}={a}, {second}={b}")
    return problems


def is_insar_pair(kg: TripleStore, first: str, second: str) -> bool:
    """True if the two acquisitions share track and mode."""
    return not insar_pair_problems(kg, first, second)
