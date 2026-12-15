"""Numeric parameters with units, and range filters (FR-C4).

A value is a Quantity: one number or a range, in a dimension's canonical unit.
In the graph it is a Quantity entity (Angle, Length, Frequency, Duration,
Decibel or Number) named by its canonical text, linked from the entity it
describes by a parameter relation such as INCIDENCE_ANGLE:

  "29.1 deg"        a single value
  "29.1..46 deg"    a range, both ends included
  "0.0555 m"        5.55 cm, converted exactly
  "5405000000 Hz"   5.405 GHz

Canonical units: Angle deg, Length m, Frequency Hz, Duration s, Decibel dB,
Number none. Accepted input units are in UNITS; conversion is exact (decimal
arithmetic). Radians are not accepted, because converting them is inexact.

Juuri has no typed literals yet (gap 1), so values live in juSAR until it does.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from juuri import QueryResult, TripleStore

from .ontology.sar import DIMENSIONS, PARAMETERS
from .results import Results, filter_results

CANONICAL: Dict[str, str] = {"Angle": "deg", "Length": "m", "Frequency": "Hz", "Duration": "s", "Decibel": "dB",
                             "Number": ""}
# unit as written (matched case-sensitively first, then case-insensitively) -> (dimension, factor to canonical)
UNITS: Dict[str, Tuple[str, Decimal]] = {
    "deg": ("Angle", Decimal(1)), "degree": ("Angle", Decimal(1)), "degrees": ("Angle", Decimal(1)),
    "°": ("Angle", Decimal(1)),
    "m": ("Length", Decimal(1)), "km": ("Length", Decimal(1000)), "cm": ("Length", Decimal("0.01")),
    "mm": ("Length", Decimal("0.001")),
    "Hz": ("Frequency", Decimal(1)), "kHz": ("Frequency", Decimal(10) ** 3), "MHz": ("Frequency", Decimal(10) ** 6),
    "GHz": ("Frequency", Decimal(10) ** 9),
    "s": ("Duration", Decimal(1)), "min": ("Duration", Decimal(60)), "h": ("Duration", Decimal(3600)),
    "d": ("Duration", Decimal(86400)), "day": ("Duration", Decimal(86400)), "days": ("Duration", Decimal(86400)),
    "dB": ("Decibel", Decimal(1)),
    "": ("Number", Decimal(1)),
}
_NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
_TEXT = re.compile(rf"^\s*({_NUMBER})(?:\s*(?:\.\.|–|—|\bto\b|-)\s*({_NUMBER}))?\s*([^\d\s.+-].*?)?\s*$")


class QuantityError(ValueError):
    """A value that cannot be read, or one in the wrong dimension for its parameter."""


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise QuantityError(f"{value!r} is not a number")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        number = Decimal(repr(value))       # the shortest decimal for the float, as JSON wrote it
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation as exc:
            raise QuantityError(f"{value!r} is not a number") from exc
    else:
        raise QuantityError(f"{value!r} is not a number")
    if not number.is_finite():
        raise QuantityError(f"{value!r} is not finite")
    return number


def _unit(unit: Optional[str]) -> Tuple[str, Decimal]:
    key = (unit or "").strip()
    if key in UNITS:
        return UNITS[key]
    lowered = {u.lower(): v for u, v in UNITS.items()}
    if key.lower() in lowered and key.lower() not in ("m", "mm"):     # "MM" or "M" could mean mega: no guessing
        return lowered[key.lower()]
    if key.lower() in ("rad", "radian", "radians"):
        raise QuantityError("radians are not accepted: give degrees (the conversion would not be exact)")
    raise QuantityError(f"unit {unit!r} is not known; known: {sorted(u for u in UNITS if u)}")


def _plain(number: Decimal) -> str:
    """A decimal without exponent or trailing zeros: 5.405E+9 -> "5405000000", 0.05550 -> "0.0555"."""
    text = format(number.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@dataclass(frozen=True)
class Quantity:
    """A value or a range in one dimension, in its canonical unit. low == high for a single value."""

    dimension: str
    low: Decimal
    high: Decimal

    def __post_init__(self) -> None:
        if self.dimension not in CANONICAL:
            raise QuantityError(f"dimension must be one of {list(CANONICAL)}, got {self.dimension!r}")
        if self.low > self.high:
            raise QuantityError(f"range starts at {_plain(self.low)}, above its end {_plain(self.high)}")

    @property
    def unit(self) -> str:
        """The canonical unit, e.g. "m"; "" for a Number."""
        return CANONICAL[self.dimension]

    @property
    def is_range(self) -> bool:
        return self.low != self.high

    @property
    def text(self) -> str:
        """The canonical text, used as the name of the Quantity entity: "29.1 deg", "29.1..46 deg", "3"."""
        number = _plain(self.low) if not self.is_range else f"{_plain(self.low)}..{_plain(self.high)}"
        return f"{number} {self.unit}" if self.unit else number

    def to(self, unit: str) -> Tuple[Decimal, Decimal]:
        """(low, high) in another unit of the same dimension, e.g. q.to("cm")."""
        dimension, factor = _unit(unit)
        if dimension != self.dimension:
            raise QuantityError(f"cannot give a {self.dimension} in {unit!r} (a {dimension} unit)")
        return self.low / factor, self.high / factor

    @classmethod
    def of(cls, value: Any, unit: Optional[str] = None) -> "Quantity":
        """From a number or a (low, high) pair and a unit, e.g. Quantity.of(5.55, "cm"), Quantity.of((29.1, 46), "deg")."""
        dimension, factor = _unit(unit)
        if isinstance(value, (tuple, list)):
            if len(value) != 2:
                raise QuantityError(f"a range is (low, high), got {value!r}")
            low, high = _decimal(value[0]), _decimal(value[1])
        else:
            low = high = _decimal(value)
        return cls(dimension, low * factor, high * factor)

    @classmethod
    def parse(cls, value: Any, unit: Optional[str] = None) -> "Quantity":
        """From a Quantity, a number with `unit`, a (low, high) pair with `unit`, or text with its unit:
        "5.55 cm", "29.1..46 deg", "29.1–46.0°", "20 to 30 m", "-22 dB", "3"."""
        if isinstance(value, Quantity):
            return value
        if not isinstance(value, str):
            return cls.of(value, unit)
        m = _TEXT.match(value)
        if not m:
            raise QuantityError(f"{value!r} is not a number or range with a unit, e.g. '5.55 cm' or '29.1..46 deg'")
        low, high, written = m.group(1), m.group(2), m.group(3)
        if written and unit and written.strip() != unit.strip():
            raise QuantityError(f"{value!r} has its own unit; do not also pass unit={unit!r}")
        return cls.of((low, high) if high is not None else low, written if written else unit)


QuantityLike = Union[Quantity, str, int, float, Decimal, Tuple[Any, Any]]


def _a(word: str) -> str:
    return f"an {word}" if word[0] in "AEIOU" else f"a {word}"


def _parameter(name: str) -> Tuple[str, str]:
    relation = name.upper()
    if relation not in PARAMETERS:
        raise QuantityError(f"parameter {name!r} is not known; known: {sorted(PARAMETERS)}")
    return relation, PARAMETERS[relation]


def checked(parameter: str, value: QuantityLike, unit: Optional[str] = None) -> Tuple[str, Quantity]:
    """(relation, Quantity) for a value of `parameter`, checking that its dimension fits the parameter."""
    relation, dimension = _parameter(parameter)
    quantity = Quantity.parse(value, unit)
    if quantity.dimension != dimension:
        raise QuantityError(f"{relation} takes {_a(dimension)}, got {quantity.text!r} ({_a(quantity.dimension)})")
    return relation, quantity


def add_value(kg: TripleStore, entity: str, parameter: str, value: QuantityLike, unit: Optional[str] = None,
              source: Optional[str] = None, chunk_id: Optional[str] = None, confidence: Optional[float] = 1.0,
              subject_type: Optional[str] = None) -> Quantity:
    """Add `entity` PARAMETER value, e.g. add_value(kg, "IW", "incidence_angle", (29.1, 46.0), "deg", source="handbook").

    The value is stored under its canonical text as a Quantity entity of the parameter's dimension. Returns it.
    subject_type: the entity's class, needed the first time the entity appears (as in kg.add()).
    """
    relation, quantity = checked(parameter, value, unit)
    if kg.schema is None or relation not in kg.schema.relations:
        raise QuantityError(f"the store's schema has no {relation}; create it with jusar.sar_schema() "
                            "or run jusar.upgrade(kg)")
    kg.add(entity, relation, quantity.text, subject_type=subject_type, object_type=quantity.dimension, source=source,
           chunk_id=chunk_id, confidence=confidence)
    return quantity


def value_of(kg: TripleStore, entity: str, parameter: str) -> Optional[Quantity]:
    """The entity's own value of `parameter`, or None. Text that is not canonical (e.g. from an LLM) is parsed too."""
    relation, dimension = _parameter(parameter)
    texts = sorted({t[2] for t in kg.find(entity, relation, inferred=False)})
    values = {checked(relation, text)[1] for text in texts}
    if len(values) > 1:
        raise QuantityError(f"'{entity}' has {len(values)} {relation} values {sorted(v.text for v in values)}; "
                            f"{relation} is functional, see jusar.conflicts()")
    return next(iter(values)) if values else None


def values_for(kg: TripleStore, entity: str, parameter: str, max_hops: int = 10) -> List[Tuple[str, Quantity]]:
    """The values of `parameter` for any entity, as (entity holding the value, Quantity), sorted; empty if none.

    In order: its own value; else those of what it is DERIVED_FROM, followed up to max_hops (a product takes
    its acquisition's incidence angle); else those of the products DERIVED_FROM it directly (an acquisition
    takes its products' resolution).
    """
    own = value_of(kg, entity, parameter)
    if own is not None:
        return [(entity, own)]
    upstream = _upstream(kg, entity, parameter, max_hops)
    if upstream:
        return upstream
    downstream = {}
    for product, _, _ in sorted(kg.find(predicate="DERIVED_FROM", obj=entity, inferred=False)):
        value = value_of(kg, product, parameter)
        if value is not None:
            downstream[product] = value
    return sorted(downstream.items())


def _upstream(kg: TripleStore, entity: str, parameter: str, max_hops: int) -> List[Tuple[str, Quantity]]:
    found: Dict[str, Quantity] = {}
    seen: Set[str] = {entity}
    frontier = [entity]
    for _ in range(max_hops):
        nxt: List[str] = []
        for node in frontier:
            for _, _, source in sorted(kg.find(node, "DERIVED_FROM")):
                if source in seen:
                    continue
                seen.add(source)
                value = value_of(kg, source, parameter)
                if value is not None:
                    found[source] = value
                else:
                    nxt.append(source)
        if not nxt:
            break
        frontier = nxt
    return sorted(found.items())


OPS: Tuple[str, ...] = ("overlaps", "within")


def range_filter(kg: TripleStore, results: Results, parameter: str, low: Optional[QuantityLike] = None,
                 high: Optional[QuantityLike] = None, unit: Optional[str] = None, op: str = "overlaps",
                 var: Optional[str] = None) -> Any:
    """Keep the results whose `parameter` value `op`s [low, high] (both included; either may be None).

    overlaps: the value (or its range) shares a point with [low, high]. within: it lies wholly inside.
    unit: the unit of low and high when they are plain numbers, e.g. range_filter(kg, scenes, "incidence_angle",
        30, 40, "deg"). Entities without the parameter are dropped. results / var as in jusar.time_filter.
    """
    if op not in OPS:
        raise ValueError(f"op must be one of {list(OPS)}, got {op!r}")
    if low is None and high is None:
        raise ValueError("give low, high, or both")
    relation, dimension = _parameter(parameter)
    lo = None if low is None else checked(relation, low, unit)[1].low
    hi = None if high is None else checked(relation, high, unit)[1].high
    if lo is not None and hi is not None and lo > hi:
        raise QuantityError(f"low {low!r} is above high {high!r}")

    def fits(q: Quantity) -> bool:
        if op == "overlaps":
            return (hi is None or q.low <= hi) and (lo is None or q.high >= lo)
        return (lo is None or q.low >= lo) and (hi is None or q.high <= hi)

    cache: Dict[str, bool] = {}

    def keep(entity: str) -> bool:
        if entity not in cache:
            values = [q for _, q in values_for(kg, entity, relation)]
            cache[entity] = bool(values) and (any(map(fits, values)) if op == "overlaps" else all(map(fits, values)))
        return cache[entity]

    return filter_results(results, keep, var)


def range_query(kg: TripleStore, spec: Any, parameter: str, low: Optional[QuantityLike] = None,
                high: Optional[QuantityLike] = None, unit: Optional[str] = None, op: str = "overlaps",
                var: Optional[str] = None) -> QueryResult:
    """Run a Juuri query (kg.query(spec)) and keep the rows whose `var` passes range_filter().

    The query's own `limit` applies before the filter, so raise it when the range is selective.
    """
    return range_filter(kg, kg.query(spec), parameter, low, high, unit, op, var)


__all__ = ["CANONICAL", "DIMENSIONS", "OPS", "PARAMETERS", "UNITS", "Quantity", "QuantityError", "add_value", "checked",
           "range_filter", "range_query", "value_of", "values_for"]
