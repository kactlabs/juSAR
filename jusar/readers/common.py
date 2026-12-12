"""What every metadata reader shares: the error type, schema check and adding facts with provenance."""

from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from juuri import Provenance, SchemaError, TripleStore

# subject, predicate, object, subject_type, object_type, chunk_id (the file the fact was read from)
Fact = Tuple[str, str, str, Optional[str], Optional[str], Optional[str]]
Scene = Tuple[str, Sequence[Fact]]  # (source: the item or product ID, its facts)

CONFIDENCE = 1.0
ON_ERROR = ("raise", "skip")


class ReaderError(ValueError):
    """Metadata that cannot be ingested. `where` names the file, item or product."""

    def __init__(self, where: str, reason: str) -> None:
        self.where, self.reason = where, reason
        super().__init__(f"{where}: {reason}")


def source_file(record: Provenance) -> Optional[str]:
    """The file a provenance record was read from, or None (a dict Item, or a record with no chunk_id).

    Works for both readers: a STAC chunk_id is "<file>#<Item ID>" and a SAFE chunk_id is the file itself.
    The Item or product ID is always record.source.
    """
    chunk, source = record.chunk_id, record.source
    if chunk is None:
        return None
    suffix = f"#{source}"
    return chunk[:-len(suffix)] if source and chunk.endswith(suffix) else chunk


def check_on_error(on_error: str) -> None:
    if on_error not in ON_ERROR:
        raise ValueError(f"on_error must be one of {list(ON_ERROR)}")


def check_schema(kg: TripleStore, scenes: Iterable[Scene], error: type) -> None:
    """Raise `error` unless the store has a SAR schema with every relation the facts use."""
    if kg.schema is None or "sar" not in kg.schema.modules:
        raise error("<store>", "the store has no SAR schema; create it with jusar.sar_schema()")
    used = {f[1] for _, facts in scenes for f in facts}
    missing = sorted(used - set(kg.schema.relations))
    if missing:
        raise error("<store>", f"the store's SAR ontology lacks {missing}; run jusar.upgrade(kg) first")


class _Survivors:
    """Whether an entity is still in a triple after remove_source() for every source in `removed`.

    Asked lazily per entity through the subject and object indexes, and settled
    by the first triple another source (or no source) backs, so a shared
    entity such as a mode costs one lookup.
    """

    def __init__(self, kg: TripleStore, removed: Set[str]) -> None:
        self.kg, self.removed = kg, removed
        self.cache: Dict[str, bool] = {}

    def _kept(self, triple) -> bool:
        records = [r for r in self.kg.provenance(*triple) if not r.inferred]
        return not records or any(r.source is None or r.source not in self.removed for r in records)

    def __contains__(self, entity: str) -> bool:
        if not self.removed:
            return True
        if entity not in self.cache:
            kg = self.kg
            touching = (t for direction in ({"subject": entity}, {"obj": entity})
                        for t in kg.find(inferred=False, **direction))
            self.cache[entity] = any(self._kept(t) for t in touching)
        return self.cache[entity]


def _dry_run(kg: TripleStore, facts: Sequence[Fact], types: Dict[str, Optional[str]],
             survivors: "_Survivors") -> Dict[str, Optional[str]]:
    """Check facts as kg.add() would, after the planned removals. Returns the types they set. Raises SchemaError."""
    added: Dict[str, Optional[str]] = {}

    def known(entity: str) -> Optional[str]:
        if entity in added:
            return added[entity]
        if entity in types:
            return types[entity]
        have = kg.type_of(entity)
        if have is None or entity not in survivors:
            return None
        return have

    def resolve(entity: str, given: Optional[str]) -> Optional[str]:
        have = known(entity)
        if given is not None and have is not None and given != have:
            raise SchemaError(f"'{entity}' is already typed '{have}', got '{given}'")
        return given if given is not None else have

    for s, p, o, st, ot, _ in facts:
        s, o = kg.canonical(s), kg.canonical(o)
        st, ot = resolve(s, st), resolve(o, ot)
        if s == o and st is not None and ot is not None and st != ot:
            raise SchemaError(f"'{s}' cannot be both '{st}' and '{ot}'")
        kg.schema.check(st, p, ot, s, o)
        added[s], added[o] = st, ot
    return added


def plan(kg: TripleStore, scenes: Sequence[Scene], replace: bool, on_error: str,
         error: type) -> Tuple[List[Scene], List[Tuple[str, str]]]:
    """Check every fact against the store before anything changes (FR-B4).

    Facts are checked in order, with the entity types the store will have
    after the replaced scenes' old facts are removed. A scene whose facts
    would fail raises `error`, or is left out with on_error="skip" and listed
    as (source, reason). Returns the scenes to add and the skipped ones.
    """
    accepted = list(scenes)
    skipped: List[Tuple[str, str]] = []
    existing = set(kg.sources()) if replace else set()
    while True:
        removed = {source for source, _ in accepted if source in existing}
        survivors = _Survivors(kg, removed)
        types: Dict[str, Optional[str]] = {}
        ok: List[Scene] = []
        for scene in accepted:
            source, facts = scene
            try:
                types.update(_dry_run(kg, facts, types, survivors))
            except SchemaError as exc:
                if on_error == "raise":
                    raise error(source, f"would not fit the store, nothing was changed: {exc}") from exc
                skipped.append((source, str(exc)))
                continue
            ok.append(scene)
        if len(ok) == len(accepted):
            return ok, skipped
        # A skipped scene keeps its old facts, which can change the types other scenes see: check again.
        accepted = ok


def add_scenes(kg: TripleStore, scenes: Sequence[Scene], replace: bool, timestamp: Optional[str]) -> int:
    """Add each scene's facts under its source. With replace, a scene already in the store loses its old facts first.

    Call plan() first: it checks that every add below succeeds. Returns how many facts were added.
    """
    # Juuri's remove_source() rebuilds the store, so call it only for scenes already ingested.
    existing = set(kg.sources()) if replace else set()
    count = 0
    for source, facts in scenes:
        if source in existing:
            kg.remove_source(source)
    for source, facts in scenes:
        for s, p, o, st, ot, chunk in facts:
            kg.add(s, p, o, subject_type=st, object_type=ot, source=source, chunk_id=chunk,
                   confidence=CONFIDENCE, timestamp=timestamp)
            count += 1
    return count
