"""Reasoner plugins (FR-F1 to FR-F3): new facts from your own algorithm, as tagged Juuri inferred facts.

    class CoherenceReasoner(jusar.Reasoner):
        name = "coherence"
        version = "1.0"

        def infer(self, kg, ontology):
            for product, _, _ in kg.find(predicate="HAS_PRODUCT_TYPE", obj="Coherence"):
                ...
                yield jusar.Inference(product, "DETECTED", "flood-2026-03", object_type="Flood",
                                      parents=[(product, "HAS_PRODUCT_TYPE", "Coherence")], rule="low-coherence")

    run = jusar.reason(kg, CoherenceReasoner())

A reasoner reads the store and the ontology (the store's Juuri schema, with the
SAR module) and returns Inference objects. It does not write to the store:
reason() does that, under the source "reasoner:<name>" with the chunk ID
"reasoner:<name>@<version>#<rule>", so every fact says which reasoner, which
version and which of its rules produced it.

The facts are Juuri inferred facts (FR-F3): kg.find(..., inferred=False) leaves
them out, kg.is_inferred() is true for them, and kg.explain() shows the rule
("reasoner:<name>@<version>#<rule>") and the parents, down to stated facts.
Every Inference must name its parents, and, as with Juuri's own rules, may only
link entities that some stated fact mentions: Juuri keeps no type or vector for
an entity only inferred facts mention, so a saved store could not be loaded.
A fact some source also states stays stated and only gains the derivation.

Like Juuri's own inferred facts, they are not saved, and Juuri drops them
whenever it rebuilds its inferred facts: remove_source() (so re-ingest),
merge(), rename_class(), infer(), set_inference() and drop_inferred() do.
juSAR remembers which reasoners ran on each store object: stale_reasoners(kg)
says when their facts are gone or rest on facts that are gone, and rerun(kg)
concludes them again. remove_reasoner(kg, name) removes a reasoner's facts.

reason() is all or nothing. The reasoner's earlier output is removed before it
runs, so it never reasons from its own old facts and a rerun replaces them.
Every fact is then checked against the schema, and every parent must be in the
store. If infer() raises, returns a fact that does not fit or cites a missing
parent, the earlier output is put back, nothing is added, and ReasonerError
says why. A reasoner that writes to the store itself also raises
ReasonerError; its earlier output is put back, but juSAR cannot undo the
writes, and the error says so. (Only a change in the number of triples is
detected.)

Plugins (FR-F2): an installed package makes its reasoners available by entry
point, so they need not be in this repository. In the plugin's pyproject.toml:

    [project.entry-points."jusar.reasoners"]
    flood-mapper = "juuriplus.flood:FloodMapper"

The entry point's name must equal the class's `name`, so the provenance tag is
the name it was loaded by. plugins() lists them without importing anything,
reasoner_class(name) loads one, reasoners() loads all, and
reason(kg, "flood-mapper") runs one by name.

Adding inferred facts needs Juuri internals; jusar._inferred is the only module
that touches them.
"""

import re
import weakref
from datetime import datetime, timezone
from dataclasses import dataclass, field
from importlib import metadata
from typing import Any, ClassVar, Dict, Iterable, List, Optional, Sequence, Tuple, Type, Union

from juuri import Schema, TripleStore

from . import _inferred
from .readers.common import Fact, check_schema, plan

Triple = Tuple[str, str, str]
PREFIX = "reasoner:"
GROUP = "jusar.reasoners"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class ReasonerError(ValueError):
    """A reasoner run that could not be added. The store is as it was before reason()."""

    def __init__(self, reasoner: str, reason: str) -> None:
        self.reasoner, self.reason = reasoner, reason
        super().__init__(f"reasoner '{reasoner}': {reason}")


@dataclass(frozen=True)
class Inference:
    """One fact a reasoner concludes.

    subject, predicate, obj: the triple. subject_type / object_type: as in kg.add().
    parents: the stored triples it was concluded from; each must be in the store.
    rule: which of the reasoner's rules produced it (part of the chunk ID), or None.
    confidence: between 0 and 1, or None. valid_from / valid_to: as in kg.add().
    """

    subject: str
    predicate: str
    obj: str
    subject_type: Optional[str] = None
    object_type: Optional[str] = None
    parents: Sequence[Triple] = field(default=())
    rule: Optional[str] = None
    confidence: Optional[float] = None
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None

    def __post_init__(self) -> None:
        for name in ("subject", "predicate", "obj"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Inference {name} must be a non-empty string, got {value!r}")
        for name in ("subject_type", "object_type", "rule", "valid_from", "valid_to"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"Inference {name} must be None or a non-empty string, got {value!r}")
        if self.rule is not None and any(c.isspace() or c == "#" for c in self.rule):
            raise ValueError(f"Inference rule must have no spaces or '#', got {self.rule!r}")
        if self.confidence is not None and (isinstance(self.confidence, bool) or
                                            not isinstance(self.confidence, (int, float)) or
                                            not 0.0 <= self.confidence <= 1.0):
            raise ValueError(f"Inference confidence must be None or between 0 and 1, got {self.confidence!r}")
        parents = tuple(tuple(p) for p in self.parents)
        for p in parents:
            if len(p) != 3 or not all(isinstance(x, str) and x for x in p):
                raise ValueError(f"Inference parents must be (subject, predicate, object) triples, got {p!r}")
        object.__setattr__(self, "parents", parents)

    @property
    def triple(self) -> Triple:
        return (self.subject, self.predicate, self.obj)


class Reasoner:
    """Base class for reasoner plugins. Subclasses set `name` and `version` and implement infer().

    name: letters, digits, '_', '.' or '-'; the facts' source is "reasoner:<name>".
    version: the algorithm's version, recorded in each fact's chunk ID.
    """

    name: ClassVar[str] = ""
    version: ClassVar[str] = ""

    def infer(self, kg: TripleStore, ontology: Schema) -> Iterable[Inference]:
        """The facts this reasoner concludes from the store. Read kg; do not change it."""
        raise NotImplementedError

    @property
    def source(self) -> str:
        """The provenance source of this reasoner's facts."""
        return PREFIX + self.name


@dataclass(frozen=True)
class ReasonerRun:
    """What reason() did.

    reasoner, version, source: the reasoner and the provenance source its facts are under.
    facts: the inferences, in the order they were added.
    new: triples that were not in the store before this run (including the reasoner's earlier output).
    dropped: triples of the earlier output that this run did not conclude again, and so are gone.
    """

    reasoner: str
    version: str
    source: str
    facts: Tuple[Inference, ...]
    new: Tuple[Triple, ...]
    dropped: Tuple[Triple, ...]

    def __len__(self) -> int:
        return len(self.facts)


def _check_reasoner(reasoner: Any) -> None:
    if not isinstance(reasoner, Reasoner):
        raise TypeError(f"reason() needs a jusar.Reasoner instance, got {reasoner!r}")
    label = type(reasoner).__name__
    if not isinstance(reasoner.name, str) or not _NAME.fullmatch(reasoner.name):
        raise ValueError(f"{label}.name must be letters, digits, '_', '.' or '-', got {reasoner.name!r}")
    if not isinstance(reasoner.version, str) or not reasoner.version.strip() or any(
            c.isspace() or c == "#" for c in reasoner.version):
        raise ValueError(f"{label}.version must be a non-empty string with no spaces or '#', "
                         f"got {reasoner.version!r}")


def _chunk(reasoner: Reasoner, rule: Optional[str]) -> str:
    base = f"{reasoner.source}@{reasoner.version}"
    return f"{base}#{rule}" if rule else base


def _has(kg: TripleStore, triple: Sequence[str]) -> bool:
    s, p, o = (kg.canonical(triple[0]), triple[1], kg.canonical(triple[2]))
    return any(True for _ in kg.find(s, p, o))


@dataclass(frozen=True)
class Plugin:
    """An installed reasoner entry point. name: the reasoner's name. target: "module:Class". package: its
    distribution, or None if unknown."""

    name: str
    target: str
    package: Optional[str]


def _entry_points() -> List[Any]:
    try:
        found = metadata.entry_points(group=GROUP)
    except TypeError:                                # Python 3.9: entry_points() takes no arguments
        found = metadata.entry_points().get(GROUP, [])
    return list(found)


def _package(ep: Any) -> Optional[str]:
    dist = getattr(ep, "dist", None)
    return dist.metadata["Name"] if dist is not None else None


def plugins() -> Tuple[Plugin, ...]:
    """The installed reasoner entry points, sorted by name, without importing them."""
    return tuple(sorted((Plugin(ep.name, ep.value, _package(ep)) for ep in _entry_points()),
                        key=lambda p: (p.name, p.package or "", p.target)))


def reasoner_class(name: str) -> Type[Reasoner]:
    """Load the installed reasoner called `name`. Raises KeyError if none is installed, ReasonerError otherwise."""
    found = [ep for ep in _entry_points() if ep.name == name]
    if not found:
        known = sorted({p.name for p in plugins()})
        raise KeyError(f"no reasoner plugin named '{name}' in entry point group '{GROUP}'; installed: {known}")
    if len({(ep.value, _package(ep)) for ep in found}) > 1:
        where = sorted(f"{ep.value} ({_package(ep) or 'unknown package'})" for ep in found)
        raise ReasonerError(name, f"more than one installed package provides it: {where}; uninstall all but one")
    ep = found[0]
    origin = f"{ep.value} from {_package(ep) or 'an unknown package'}"
    try:
        cls = ep.load()
    except Exception as exc:                        # any import failure in the plugin package
        raise ReasonerError(name, f"could not load {origin}: {type(exc).__name__}: {exc}") from exc
    if not (isinstance(cls, type) and issubclass(cls, Reasoner)):
        raise ReasonerError(name, f"{origin} is {cls!r}, not a jusar.Reasoner subclass")
    if cls.name != name:
        raise ReasonerError(name, f"{origin} has name {cls.name!r}; the entry point and the class must have "
                                  "the same name, which is its provenance tag")
    return cls


def reasoners() -> Dict[str, Type[Reasoner]]:
    """Every installed reasoner, loaded, by name. Raises ReasonerError for the first one that cannot load."""
    return {name: reasoner_class(name) for name in sorted({p.name for p in plugins()})}


@dataclass
class _Entry:
    """A reasoner that ran on a store, with what it concluded (so the facts can be put back after a clear)."""

    reasoner: Reasoner
    run: ReasonerRun
    chunks: Tuple[str, ...]
    timestamp: Optional[str]


_RUNS: "weakref.WeakKeyDictionary[TripleStore, Dict[str, _Entry]]" = weakref.WeakKeyDictionary()


def _stated_entity(kg: TripleStore, name: str) -> bool:
    name = kg.canonical(name)
    return any(True for _ in kg.find(name, inferred=False)) or any(True for _ in kg.find(obj=name, inferred=False))


def _insert(kg: TripleStore, entry: _Entry) -> None:
    """Add an entry's facts as inferred facts. Facts whose parents or entities are gone are left out."""
    for fact, chunk in zip(entry.run.facts, entry.chunks):
        if all(_has(kg, parent) for parent in fact.parents) and all(
                _stated_entity(kg, e) for e in (fact.subject, fact.obj)):
            _inferred.add(kg, fact.triple, fact.parents, chunk, entry.run.source, chunk, fact.confidence,
                          entry.timestamp, fact.valid_from, fact.valid_to)


def _relayer(kg: TripleStore, entries: Sequence[_Entry]) -> None:
    """Drop every inferred fact, let Juuri redo its rules, then add the entries' facts again in order."""
    _inferred.clear(kg)
    for entry in entries:
        _insert(kg, entry)


def _instance(reasoner: Union[Reasoner, str]) -> Reasoner:
    if isinstance(reasoner, str):
        cls = reasoner_class(reasoner)
        try:
            reasoner = cls()
        except Exception as exc:                    # the plugin's constructor
            raise ReasonerError(cls.name, f"{cls.__name__}() raised {type(exc).__name__}: {exc}; load it with "
                                          "reasoner_class() and pass an instance") from exc
    _check_reasoner(reasoner)
    return reasoner


def reason(kg: TripleStore, reasoner: Union[Reasoner, str], timestamp: Optional[str] = None) -> ReasonerRun:
    """Run `reasoner` on the store and add its facts as Juuri inferred facts tagged "reasoner:<name>".

    kg: a store made with jusar.sar_schema(). reasoner: a Reasoner, or the name of an installed plugin,
    which is made with no arguments. timestamp: the provenance time (default now, UTC).
    All or nothing: raises ReasonerError if the run cannot be added; nothing is added and the earlier
    output is kept.
    """
    reasoner = _instance(reasoner)
    name, source = reasoner.name, reasoner.source
    check_schema(kg, [], lambda where, why: ReasonerError(name, why))
    _inferred.check(kg)
    runs = _RUNS.setdefault(kg, {})
    old = runs.get(name)
    before = {(kg.canonical(f.subject), f.predicate, kg.canonical(f.obj)) for f in old.run.facts} if old else set()
    if old is not None:
        _relayer(kg, [e for n, e in runs.items() if n != name])    # the reasoner must not see its own old facts

    def fail(reason: str, cause: Optional[BaseException] = None, outcome: str = "the store is unchanged"
             ) -> ReasonerError:
        if old is not None:
            _relayer(kg, list(runs.values()))
        error = ReasonerError(name, f"{reason}; {outcome}")
        error.__cause__ = cause
        return error

    size = len(kg)
    try:
        facts = list(reasoner.infer(kg, kg.schema))
    except Exception as exc:                    # any plugin failure: undo, then report it as the reasoner's
        raise fail(f"infer() raised {type(exc).__name__}: {exc}", exc)
    if len(kg) != size:
        raise fail(f"infer() changed the store ({size} triples before, {len(kg)} after); a reasoner must only "
                   "return Inference objects", outcome="its earlier output is restored, but the changes infer() "
                   "made are not undone")
    for i, fact in enumerate(facts):
        if not isinstance(fact, Inference):
            raise fail(f"infer() returned {fact!r} at position {i}, not a jusar.Inference")
        if fact.triple in fact.parents:
            raise fail(f"{fact.triple} is its own parent")
        missing = [p for p in fact.parents if not _has(kg, p)]
        if missing:
            raise fail(f"{fact.triple} cites parents that are not in the store: {missing}")
        if not fact.parents:
            raise fail(f"{fact.triple} has no parents; an inferred fact must say what it was concluded from")
        unknown = [e for e in (fact.subject, fact.obj) if not _stated_entity(kg, e)]
        if unknown:
            raise fail(f"{fact.triple} names {unknown}, which no stated fact mentions. An inferred fact links "
                       "entities the store has: Juuri cannot save the type or vector of an entity only inferred "
                       "facts mention. Add new entities as stated facts first (kg.add(..., source=...))")
    chunks = tuple(_chunk(reasoner, f.rule) for f in facts)
    planned: List[Fact] = [(f.subject, f.predicate, f.obj, f.subject_type, f.object_type, c)
                           for f, c in zip(facts, chunks)]
    try:
        plan(kg, [(source, planned)], replace=False, on_error="raise",
             error=lambda where, why: ReasonerError(name, why))
    except ReasonerError as exc:
        raise fail(exc.reason.replace(", nothing was changed", ""), exc)

    new: Dict[Triple, None] = {}
    concluded = set()
    for fact in facts:
        triple = (kg.canonical(fact.subject), fact.predicate, kg.canonical(fact.obj))
        if triple not in before and not _has(kg, triple):
            new[triple] = None
        concluded.add(triple)
    dropped = tuple(t for t in sorted(before) if t not in concluded)
    run = ReasonerRun(name, reasoner.version, source, tuple(facts), tuple(new), dropped)
    entry = _Entry(reasoner, run, chunks, timestamp or datetime.now(timezone.utc).isoformat())
    runs[name] = entry                              # a rerun keeps its place in the order
    if old is None:
        _insert(kg, entry)
    else:
        _relayer(kg, list(runs.values()))           # reasoners after it may build on its new facts
    return run


def reasoner_runs(kg: TripleStore) -> Dict[str, ReasonerRun]:
    """The reasoners that ran on this store object, in the order they first ran, with their last run."""
    return {n: e.run for n, e in _RUNS.get(kg, {}).items()}


def stale_reasoners(kg: TripleStore) -> Dict[str, str]:
    """Reasoners whose facts are no longer all in the store, or rest on facts that are gone, with why.

    Juuri drops every inferred fact when it rebuilds them: remove_source() (and so re-ingest), merge(),
    rename_class(), infer(), set_inference() and drop_inferred() do. A saved store keeps none of them.
    Run rerun(kg) to conclude them again.
    """
    out = {}
    for name, entry in _RUNS.get(kg, {}).items():
        gone = [f.triple for f in entry.run.facts if not _has(kg, f.triple)]
        orphaned = [f.triple for f in entry.run.facts if not all(_has(kg, p) for p in f.parents)]
        if gone or orphaned:
            parts = []
            if gone:
                parts.append(f"{len(gone)} of its {len(entry.run.facts)} facts are no longer in the store")
            if orphaned:
                parts.append(f"{len(orphaned)} rest on facts that are gone")
            out[name] = "; ".join(parts)
    return out


def rerun(kg: TripleStore, timestamp: Optional[str] = None) -> Tuple[ReasonerRun, ...]:
    """Run every reasoner that ran on this store again, in the order they first ran. All or nothing.

    Use it after the data changed or Juuri dropped the inferred facts (see stale_reasoners()).
    If one fails, the earlier outputs are put back (those whose parents still hold) and ReasonerError is raised.
    """
    runs = _RUNS.get(kg, {})
    entries = list(runs.values())
    if not entries:
        return ()
    _inferred.check(kg)
    saved = dict(runs)
    runs.clear()
    _relayer(kg, [])
    done = []
    try:
        for entry in entries:
            done.append(reason(kg, entry.reasoner, timestamp=timestamp))
    except ReasonerError as exc:
        runs.clear()
        runs.update(saved)
        _relayer(kg, entries)
        raise ReasonerError(exc.reasoner, f"rerun stopped: {exc.reason}. Every reasoner's earlier output is put "
                                          "back where its parents still hold") from exc
    return tuple(done)


def remove_reasoner(kg: TripleStore, name: str) -> int:
    """Remove a reasoner's facts from the store and forget it. Returns how many facts it had concluded."""
    runs = _RUNS.get(kg, {})
    if name not in runs:
        raise KeyError(f"reasoner '{name}' has not run on this store; ran: {list(runs)}")
    entry = runs.pop(name)
    _relayer(kg, list(runs.values()))
    return len(entry.run.facts)


__all__ = ["GROUP", "PREFIX", "Inference", "Plugin", "Reasoner", "ReasonerError", "ReasonerRun", "plugins",
           "reason", "reasoner_class", "reasoner_runs", "reasoners", "remove_reasoner", "rerun", "stale_reasoners"]
