"""The reasoner plugin interface (FR-F1): new facts from your own algorithm, with their own provenance tag.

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

reason() is all or nothing. The reasoner's earlier output is removed before it
runs, so it never reasons from its own old facts and a rerun replaces them.
Every fact is then checked against the schema, and every parent must be in the
store. If infer() raises, returns a fact that does not fit or cites a missing
parent, the earlier output is put back, nothing is added, and ReasonerError
says why. A reasoner that writes to the store itself also raises
ReasonerError; its earlier output is put back, but juSAR cannot undo the
writes, and the error says so. (Only a change in the number of triples is
detected.) kg.remove_source("reasoner:<name>") removes the output.
"""

import re
from dataclasses import dataclass, field
from importlib import metadata
from typing import Any, ClassVar, Dict, Iterable, List, Optional, Sequence, Tuple, Type, Union

from juuri import Provenance, Schema, TripleStore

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


def _output(kg: TripleStore, source: str) -> List[Tuple[Triple, Optional[str], Optional[str], List[Provenance]]]:
    """Every triple with a record from `source`: the triple, its types and those records."""
    if source not in kg.sources():
        return []
    out = []
    for s, p, o in kg.find(inferred=False):
        records = [r for r in kg.provenance(s, p, o) if r.source == source]
        if records:
            out.append(((s, p, o), kg.type_of(s), kg.type_of(o), records))
    return out


def _restore(kg: TripleStore, source: str, old: Sequence[Tuple[Triple, Optional[str], Optional[str],
                                                                 List[Provenance]]]) -> None:
    """Put the store's `source` facts back as they were."""
    if source in kg.sources():
        kg.remove_source(source)
    for (s, p, o), st, ot, records in old:
        for r in records:
            kg.add(s, p, o, subject_type=st, object_type=ot, source=r.source, chunk_id=r.chunk_id,
                   confidence=r.confidence, timestamp=r.timestamp, valid_from=r.valid_from, valid_to=r.valid_to,
                   repair=r.repair)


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


def reason(kg: TripleStore, reasoner: Union[Reasoner, str], timestamp: Optional[str] = None) -> ReasonerRun:
    """Run `reasoner` on the store and add its facts under source "reasoner:<name>". All or nothing.

    kg: a store made with jusar.sar_schema(). reasoner: a Reasoner, or the name of an installed plugin,
    which is made with no arguments. timestamp: the provenance time (default now, UTC).
    Raises ReasonerError if the run cannot be added: nothing is added and the earlier output is kept.
    """
    if isinstance(reasoner, str):
        cls = reasoner_class(reasoner)
        try:
            reasoner = cls()
        except Exception as exc:                    # the plugin's constructor
            raise ReasonerError(cls.name, f"{cls.__name__}() raised {type(exc).__name__}: {exc}; load it with "
                                          "reasoner_class() and pass an instance") from exc
    _check_reasoner(reasoner)
    name, source = reasoner.name, reasoner.source
    check_schema(kg, [], lambda where, why: ReasonerError(name, why))
    old = _output(kg, source)
    before = {triple for triple, *_ in old}
    if old:
        kg.remove_source(source)

    def fail(reason: str, cause: Optional[BaseException] = None, outcome: str = "the store is unchanged"
             ) -> ReasonerError:
        _restore(kg, source, old)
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
    planned: List[Fact] = [(f.subject, f.predicate, f.obj, f.subject_type, f.object_type, _chunk(reasoner, f.rule))
                           for f in facts]
    try:
        plan(kg, [(source, planned)], replace=False, on_error="raise",
             error=lambda where, why: ReasonerError(name, why))
    except ReasonerError as exc:
        raise fail(exc.reason.replace(", nothing was changed", ""), exc)

    new: Dict[Triple, None] = {}
    concluded = set()
    for fact, (s, p, o, st, ot, chunk) in zip(facts, planned):
        triple = (kg.canonical(s), p, kg.canonical(o))
        if triple not in before and not _has(kg, triple):
            new[triple] = None
        kg.add(s, p, o, subject_type=st, object_type=ot, source=source, chunk_id=chunk, confidence=fact.confidence,
               timestamp=timestamp, valid_from=fact.valid_from, valid_to=fact.valid_to)
        concluded.add(triple)
    dropped = tuple(t for t in sorted(before) if t not in concluded)
    return ReasonerRun(name, reasoner.version, source, tuple(facts), tuple(new), dropped)


__all__ = ["GROUP", "PREFIX", "Inference", "Plugin", "Reasoner", "ReasonerError", "ReasonerRun", "plugins",
           "reason", "reasoner_class", "reasoners"]
