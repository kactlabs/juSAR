"""SAR operations in query() JSON and in ask() (FR-D6).

    js.query(kg, {"op": "coverage", "aoi": "toronto", "start": "2026-03-01", "end": "2026-03-31", "band": "C"})
    js.ask(kg, "Which C-band VV scenes cover Toronto in March 2026?", llm).to_context(tokens=2000)

Juuri's query() accepts a fixed set of ops and has no hook to add more, so
juSAR wraps it:

- query(kg, spec) runs a SAR op from the registry (coverage, insar_pairs,
  revisit, lineage, impact, event_chains, and any added with register_op()).
  Any other op goes to Juuri's kg.query() unchanged.
- A Juuri "match" or "instances" query may carry "filters" (spatial, time or
  range). Juuri runs it at its largest limit, the filters are applied, and the
  query's own "limit" is applied last, so filtering never loses rows that would
  have fitted.
- ask(kg, question, llm) sends Juuri's own question-to-query prompt with the
  SAR ops, the stored AOI names and the filter syntax added before its "Worked
  examples." section (text in jusar/prompts/sar_query.txt), then runs the query
  the LLM writes with query().

Every SAR op checks its JSON the way Juuri does: unknown keys and bad values
raise juuri.QueryError, never a guess. Entity names (for lineage, impact and
AOI names) are linked with Juuri's link_entity(), which also never guesses.
"""

from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from juuri import QueryError, QueryResult, TripleStore
from juuri.query import MAX_LIMIT, link_entity, parse_query
from juuri.query import build_prompt as juuri_query_prompt
from juuri.retrieve import estimate_tokens
from juuri.temporal import parse_as_of

from .context import Citer
from .coverage import coverage
from .events import event_chains
from .extract import load_prompt
from .geo import Area, GeometryError
from .lineage import impact, lineage
from .pairs import insar_pairs
from .quantities import range_filter
from .revisit import revisit
from .spatial import geometry_for, spatial_filter
from .times import time_filter

JUURI_PROMPT_START = "You turn a question into one structured query for a knowledge graph."
JUURI_EXAMPLES_MARKER = "\nWorked examples."
MAX_AOI_NAMES = 50


class QueryPromptError(RuntimeError):
    """Juuri's query prompt does not have the shape juSAR inserts its SAR ops into."""


# -- results -------------------------------------------------------------------

@dataclass(frozen=True)
class SarResult:
    """The result of a SAR op run through query() or ask().

    query: the validated query. value: what the op returned (a list of Scenes, Pairs, a Lineage, a Revisit,
    a list of EventChains). lines: the cited text blocks to_context() packs. truncated: "limit" cut the results.
    """

    query: Dict[str, Any]
    value: Any
    lines: Tuple[str, ...]
    count: int
    truncated: bool = False

    def __len__(self) -> int:
        return self.count

    def to_context(self, tokens: int = 2000, count_tokens: Optional[Callable[[str], int]] = None) -> str:
        """Cited text for a prompt, within a token budget, like Juuri's QueryResult.to_context().
        Blocks that do not fit are dropped; empty string if there are no results."""
        if tokens < 1:
            raise ValueError("tokens must be positive")
        count = count_tokens or estimate_tokens
        used, kept = 0, []
        for block in self.lines:
            cost = count(block)
            if used + cost <= tokens:
                used += cost
                kept.append(block)
        if not kept:
            return ""
        note = [f"(only the first {self.query.get('limit')} results)"] if self.truncated else []
        return "\n".join(kept + note)


# -- argument checks -------------------------------------------------------------

def _text(args: Dict[str, Any], key: str, required: bool = False) -> Optional[str]:
    value = args.get(key)
    if value is None:
        if required:
            raise QueryError(f"'{key}' is required")
        return None
    if not isinstance(value, str) or not value.strip():
        raise QueryError(f"'{key}' must be a non-empty string")
    return value.strip()


def _names(args: Dict[str, Any], key: str) -> Any:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value):
        return [v.strip() for v in value]
    raise QueryError(f"'{key}' must be a name or a non-empty list of names")


def _number(args: Dict[str, Any], key: str, required: bool = False) -> Any:
    value = args.get(key)
    if value is None:
        if required:
            raise QueryError(f"'{key}' is required")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise QueryError(f"'{key}' must be a number >= 0")
    return value


def _int(args: Dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise QueryError(f"'{key}' must be an integer from {low} to {high}")
    return value


def _aoi(kg: TripleStore, value: Any) -> Area:
    """A GeoJSON object, WKT text, or the name of an entity with a geometry (linked with link_entity)."""
    try:
        if isinstance(value, dict):
            return Area.parse(value)
        if not isinstance(value, str) or not value.strip():
            raise QueryError("'aoi' must be an area name, WKT text or a GeoJSON object")
        text = value.strip()
        if text.upper().startswith(("POLYGON", "MULTIPOLYGON", "SRID=")) or text.startswith("{"):
            return Area.parse(text)
    except GeometryError as exc:
        raise QueryError(f"invalid 'aoi': {exc}") from exc
    name = link_entity(kg, text)
    area = geometry_for(kg, name)
    if area is None:
        raise QueryError(f"'aoi' {text!r} is '{name}', which has no geometry; store one with jusar.add_aoi()")
    return area


SCENE_FILTERS = ("start", "end", "mode", "band", "polarization", "orbit")


def _scene_filters(args: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: _text(args, k) for k in ("start", "end")}
    out.update({k: _names(args, k) for k in ("mode", "band", "polarization", "orbit")})
    return out


# -- the registry ---------------------------------------------------------------

@dataclass(frozen=True)
class SarOp:
    """An op that query() and ask() can run.

    name: the "op" value. keys: every key the op accepts, besides "op".
    run(kg, args) -> SarResult, with args already checked against `keys`.
    prompt: the op's lines for the ask() prompt. The built-in ops' lines are in prompts/sar_query.txt, so theirs
        is "".
    """

    name: str
    keys: FrozenSet[str]
    run: Callable[[TripleStore, Dict[str, Any]], SarResult]
    prompt: str = ""


OPS: Dict[str, SarOp] = {}
JUURI_OPS: FrozenSet[str] = frozenset({"match", "instances", "root_cause", "blast_radius", "paths"})


def register_op(op: SarOp, replace_existing: bool = False) -> SarOp:
    """Add an op to query() and ask(). A name Juuri already uses, or one already registered, raises ValueError."""
    if not isinstance(op, SarOp) or not op.name or not isinstance(op.name, str):
        raise TypeError("register_op() needs a SarOp with a name")
    if op.name in JUURI_OPS:
        raise ValueError(f"'{op.name}' is a Juuri query op")
    if op.name in OPS and not replace_existing:
        raise ValueError(f"an op named '{op.name}' is already registered")
    OPS[op.name] = op
    return op


def _refs(kg: TripleStore, entity: str, most: int = 3) -> str:
    """The citations of an entity's stated facts (scene ID and time for reader facts), sorted, at most `most`."""
    citer = Citer(kg)
    refs = sorted({citer.cite(r) for _, p, o in kg.find(entity, inferred=False)
                   for r in kg.provenance(entity, p, o) if r.chunk_id or r.source})
    return ", ".join(refs[:most]) + (", ..." if len(refs) > most else "") if refs else "no source"


def _limited(items: List[Any], args: Dict[str, Any]) -> Tuple[List[Any], bool]:
    limit = args["limit"]
    return items[:limit], len(items) > limit


def _run_coverage(kg: TripleStore, args: Dict[str, Any]) -> SarResult:
    scenes = coverage(kg, args["aoi_area"], **_scene_filters(args))
    kept, cut = _limited(scenes, args)
    lines = [f"COVERAGE: {len(scenes)} acquisitions"]
    for s in kept:
        when = s.span.start_text if s.span else "time unknown"
        lines.append(f"- {when} {s.acquisition}: mode {', '.join(s.modes) or '?'}, band {', '.join(s.bands) or '?'}, "
                     f"polarizations {'+'.join(s.polarizations) or '?'}, orbit {', '.join(s.orbit_states) or '?'}, "
                     f"track {', '.join(s.tracks) or '?'} [{_refs(kg, s.acquisition)}]")
    return SarResult(args["query"], kept, tuple(lines), len(kept), cut)


def _run_pairs(kg: TripleStore, args: Dict[str, Any]) -> SarResult:
    pairs = insar_pairs(kg, args["aoi_area"], args["max_temporal_days"], args.get("max_perp_baseline_m"),
                        **_scene_filters(args))
    kept, cut = _limited(list(pairs), args)
    lines = [f"INSAR PAIRS: {len(pairs)} candidates"]
    for p in kept:
        bperp = ", ".join(f"{q.text} ({prod})" for prod, q in p.baselines) or "not stated"
        lines.append(f"- {p.reference.span.start_text} {p.reference.acquisition} -> {p.secondary.span.start_text} "
                     f"{p.secondary.acquisition}: track {p.track}, mode {p.mode}, {p.temporal_days} days, "
                     f"perpendicular baseline {bperp} [{_refs(kg, p.reference.acquisition)}; "
                     f"{_refs(kg, p.secondary.acquisition)}]")
    if pairs.unpaired:
        lines.append(f"({len(pairs.unpaired)} scenes over the area cannot be paired: "
                     f"{', '.join(sorted(set(pairs.unpaired.values())))})")
    return SarResult(args["query"], pairs, tuple(lines), len(kept), cut)


def _run_revisit(kg: TripleStore, args: Dict[str, Any]) -> SarResult:
    result = revisit(kg, args["aoi_area"], **_scene_filters(args))

    def line(name: str, series) -> str:
        gaps = [g.days for g in series.gaps]
        stats = (f"median {series.median_days} days, min {series.min_days}, max {series.max_days}"
                 if gaps else "no gap (fewer than two visits)")
        return f"- {name}: {len(series.visits)} visits, gaps {gaps} days, {stats}"

    lines = ["REVISIT:"] + [line(t, s) for t, s in result.tracks.items()] + [line("any track", result.overall)]
    return SarResult(args["query"], result, tuple(lines), len(result.overall.visits))


def _run_walk(walk: Callable) -> Callable[[TripleStore, Dict[str, Any]], SarResult]:
    def run(kg: TripleStore, args: Dict[str, Any]) -> SarResult:
        entity = link_entity(kg, args["entity"])
        args["query"]["entity"] = entity
        result = walk(kg, entity, args["max_hops"])
        head = f"{'SOURCES' if result.direction == 'upstream' else 'PRODUCTS'} of {entity}: {', '.join(result.ends) or 'none'}"
        lines = [head] + ([result.to_context()] if result.chains and result.depths else [])
        return SarResult(args["query"], result, tuple(lines), len(result.ends))
    return run


def _run_events(kg: TripleStore, args: Dict[str, Any]) -> SarResult:
    chains = event_chains(kg, kind=args.get("kind"), aoi=args.get("aoi_area"), start=args.get("start"),
                          end=args.get("end"))
    kept, cut = _limited(chains, args)
    lines = [f"EVENTS: {len(chains)}"] + [c.to_context() for c in kept]
    return SarResult(args["query"], kept, tuple(lines), len(kept), cut)


_LIMIT = ("limit",)
for _op in (
    SarOp("coverage", frozenset(("aoi", *SCENE_FILTERS, *_LIMIT)), _run_coverage),
    SarOp("insar_pairs", frozenset(("aoi", "max_temporal_days", "max_perp_baseline_m", *SCENE_FILTERS, *_LIMIT)),
          _run_pairs),
    SarOp("revisit", frozenset(("aoi", *SCENE_FILTERS)), _run_revisit),
    SarOp("lineage", frozenset(("entity", "max_hops")), _run_walk(lineage)),
    SarOp("impact", frozenset(("entity", "max_hops")), _run_walk(impact)),
    SarOp("event_chains", frozenset(("kind", "aoi", "start", "end", *_LIMIT)), _run_events),
):
    register_op(_op)
_BUILT_IN = frozenset(OPS)


def _check(kg: TripleStore, op: SarOp, spec: Dict[str, Any]) -> Dict[str, Any]:
    extra = set(spec) - op.keys - {"op"}
    if extra:
        raise QueryError(f"unknown keys for '{op.name}': {sorted(extra)}")
    args: Dict[str, Any] = dict(spec)
    clean = {k: v for k, v in spec.items()}
    if op.name in _BUILT_IN:
        if "aoi" in op.keys:
            if op.name == "event_chains" and spec.get("aoi") is None:
                args["aoi_area"] = None
            else:
                if spec.get("aoi") is None:
                    raise QueryError("'aoi' is required")
                args["aoi_area"] = _aoi(kg, spec["aoi"])
        if "limit" in op.keys:
            args["limit"] = clean["limit"] = _int(spec, "limit", 50, 1, MAX_LIMIT)
        if "max_hops" in op.keys:
            args["max_hops"] = clean["max_hops"] = _int(spec, "max_hops", 10, 1, 100)
        if "entity" in op.keys:
            _text(spec, "entity", required=True)
        if op.name == "insar_pairs":
            _number(spec, "max_temporal_days", required=True)
            _number(spec, "max_perp_baseline_m")
        if op.name == "event_chains":
            _text(spec, "kind")
        for key in SCENE_FILTERS:
            if key in op.keys:
                (_text if key in ("start", "end") else _names)(spec, key)
    args["query"] = clean
    return args


# -- filters on Juuri queries -----------------------------------------------------

FILTER_KEYS = {
    "spatial": {"type", "aoi", "op", "var"},
    "time": {"type", "start", "end", "op", "var"},
    "range": {"type", "parameter", "low", "high", "unit", "op", "var"},
}


def _apply_filters(kg: TripleStore, result: QueryResult, filters: Sequence[Dict[str, Any]]) -> QueryResult:
    for f in filters:
        kind = f.get("type")
        if kind not in FILTER_KEYS:
            raise QueryError(f"filter 'type' must be one of {sorted(FILTER_KEYS)}, got {kind!r}")
        extra = set(f) - FILTER_KEYS[kind]
        if extra:
            raise QueryError(f"unknown keys for a {kind} filter: {sorted(extra)}")
        var = _text(f, "var")
        try:
            if kind == "spatial":
                if f.get("aoi") is None:
                    raise QueryError("a spatial filter needs 'aoi'")
                result = spatial_filter(kg, result, _aoi(kg, f["aoi"]), f.get("op", "intersects"), var)
            elif kind == "time":
                result = time_filter(kg, result, _text(f, "start"), _text(f, "end"), f.get("op", "overlaps"), var)
            else:
                result = range_filter(kg, result, _text(f, "parameter", required=True), f.get("low"), f.get("high"),
                                      _text(f, "unit"), f.get("op", "overlaps"), var)
        except QueryError:
            raise
        except ValueError as exc:
            raise QueryError(f"{kind} filter: {exc}") from exc
    return result


def _juuri_with_filters(kg: TripleStore, spec: Dict[str, Any]) -> QueryResult:
    filters = spec.get("filters")
    if not isinstance(filters, list) or not filters or not all(isinstance(f, dict) for f in filters):
        raise QueryError("'filters' must be a non-empty list of filter objects")
    if spec.get("op") not in ("match", "instances"):
        raise QueryError("'filters' work on 'match' and 'instances' queries, whose results are entities")
    base = {k: v for k, v in spec.items() if k != "filters"}
    limit = _int(base, "limit", 50, 1, MAX_LIMIT)
    wide = kg.query({**base, "limit": MAX_LIMIT})
    kept = _apply_filters(kg, wide, filters)
    query = {**wide.query, "limit": limit, "filters": filters}
    return replace(kept, query=query, rows=kept.rows[:limit],
                   truncated=len(kept.rows) > limit or (wide.truncated and len(kept.rows) >= limit))


# -- entry points -------------------------------------------------------------------

def query(kg: TripleStore, spec: Any) -> Any:
    """Run a query: a SAR op (a SarResult) or a Juuri op (a Juuri QueryResult), as a dict or JSON text."""
    if isinstance(spec, str):
        spec = parse_query(spec)
    if not isinstance(spec, dict):
        raise QueryError("query must be a JSON object")
    name = spec.get("op")
    if name in OPS:
        op = OPS[name]
        args = _check(kg, op, spec)
        try:
            return op.run(kg, args)
        except QueryError:
            raise
        except ValueError as exc:                # the op's own checks (CoverageError, TimeError, ...)
            raise QueryError(f"{name}: {exc}") from exc
    if name in JUURI_OPS and "filters" in spec:
        return _juuri_with_filters(kg, spec)
    if name not in JUURI_OPS:
        raise QueryError(f"'op' must be one of {sorted(JUURI_OPS | set(OPS))}, got {name!r}")
    return kg.query(spec)


def _aoi_names(kg: TripleStore) -> str:
    names = sorted(kg.instances("AreaOfInterest")) if "AreaOfInterest" in kg.schema.classes else []
    if not names:
        return "none stored, so write a WKT POLYGON"
    shown = ", ".join(f'"{n}"' for n in names[:MAX_AOI_NAMES])
    return shown + (f", and {len(names) - MAX_AOI_NAMES} more" if len(names) > MAX_AOI_NAMES else "")


def build_prompt(kg: TripleStore, question: str, today: Optional[str] = None) -> str:
    """The ask() prompt: Juuri's query prompt for the store's schema, with the SAR ops inserted."""
    if kg.schema is None:
        raise QueryError("ask needs a schema; create the store with jusar.sar_schema()")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    day = parse_as_of(today) if today else date.today().isoformat()
    base = juuri_query_prompt(question.strip(), kg.schema, day)
    if not base.startswith(JUURI_PROMPT_START):
        raise QueryPromptError(f"not Juuri's query prompt: it does not start with {JUURI_PROMPT_START!r}")
    head, marker, tail = base.partition(JUURI_EXAMPLES_MARKER)
    if not marker:
        raise QueryPromptError("Juuri's query prompt has no 'Worked examples.' section; the SAR ops cannot be added")
    extra = "\n".join(op.prompt.rstrip("\n") for name, op in sorted(OPS.items())
                      if name not in _BUILT_IN and op.prompt)
    block = load_prompt("sar_query").format(aois=_aoi_names(kg), extra_ops=extra).rstrip("\n")
    return f"{head.rstrip()}\n{block}{marker}{tail}"


def ask(kg: TripleStore, question: str, llm: Any, today: Optional[str] = None) -> Any:
    """Turn a question into a query with the LLM (Juuri's ops and the SAR ops) and run it with query().

    llm: any backend with complete(prompt). today ("YYYY-MM-DD") resolves relative dates; default the current date.
    The query that ran is in result.query. Raises QueryError if the LLM output is not a valid query.
    """
    if not callable(getattr(llm, "complete", None)):
        raise TypeError("llm must have a complete(prompt) method")
    raw = llm.complete(build_prompt(kg, question, today))
    return query(kg, parse_query(raw))
