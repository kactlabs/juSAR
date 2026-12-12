"""Filtering the result of any query by a test on one entity: shared by the spatial and time filters."""

from dataclasses import replace
from typing import Any, Callable, Optional, Sequence, Union

from juuri import QueryResult
from juuri.query import Row

Results = Union[QueryResult, Sequence[Row], Sequence[str]]


def filter_results(results: Results, keep: Callable[[str], bool], var: Optional[str] = None) -> Any:
    """Keep the results whose entity passes `keep`.

    results: a list of entity names (returns a list), a list of Juuri query rows
        (returns a list), or a QueryResult (returns a copy with its rows filtered;
        chains are kept as they are).
    var: for rows, the variable to test, e.g. "?scene" or "scene". Needed when rows bind several variables.
    """
    if isinstance(results, QueryResult):
        return replace(results, rows=filter_results(results.rows, keep, var))
    items = list(results)
    if all(isinstance(r, str) for r in items):
        return [e for e in items if keep(e)]
    if not all(isinstance(r, Row) for r in items):
        raise TypeError("results must be entity names, query rows, or a QueryResult")
    out = []
    for row in items:
        name = var
        if name is None:
            if len(row.bindings) != 1:
                raise ValueError(f"rows bind {sorted(row.bindings)}: pass var= to say which one to test")
            name = next(iter(row.bindings))
        key = name if name.startswith("?") else f"?{name}"
        if key not in row.bindings:
            raise ValueError(f"rows have no variable {key}; they bind {sorted(row.bindings)}")
        if keep(row.bindings[key]):
            out.append(row)
    return out
