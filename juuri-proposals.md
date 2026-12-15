# Juuri proposals from juSAR

Changes juSAR needs in Juuri. Each one says what breaks today, why, and what to change. Line numbers are for juuri 0.5.0 as published on PyPI.

## 1. Find provenance records by key, not by scanning the list

**Status:** proposed. **Affects:** `TripleStore.add()` and `TripleStore._rebuild()` (used by `remove_source()`, `merge()`, `migrate()` and friends).

### Problem

A fact that many sources state gets slower to add to as it gains records. Adding one more record costs time in proportion to the records it already has, so adding *n* records to one fact costs O(n²).

juSAR hits this on every metadata ingest. Each scene states facts that every other scene from the same platform also states, e.g. `sentinel-1a PART_OF sentinel-1`, and each scene must keep its own record for FR-B3 provenance and FR-B4 replace. A Sentinel-1 archive has hundreds of thousands of scenes from 2 or 3 platforms, so one fact collects tens of thousands of records.

Measured with juSAR's STAC reader on juuri 0.5.0, ingesting scenes that differ only in ID:

| Scenes | Without a shared fact | With one shared fact (`platform` + `constellation`) |
|---|---|---|
| 2,500 | 0.04 s | 0.36 s |
| 5,000 | 0.08 s | 1.34 s |
| 10,000 | 0.17 s | 5.12 s |

Doubling the scenes makes the shared case about 4× slower. At 100,000 scenes on two platforms, ingest takes about 4 minutes instead of about 2 seconds. That breaks juSAR's NFR-4 targets: 100,000 acquisitions in memory, and at least 500 STAC Items per second.

The same pattern makes `remove_source()` slow on large stores. In juSAR, re-ingesting one scene takes about 0.26 s on a 2,000-scene store.

### Cause

Both places check whether a record is already stored by comparing its `Provenance.key` with every stored record. `key` is a property that builds a new tuple on each call.

`store.py` line 197, in `add()`:

```python
for i, existing in enumerate(records):
    if existing.key == record.key:
        if (existing.schema_version, existing.repair) != (version, repair):
            records[i] = record
        break
else:
    records.append(record)
```

`store.py` line 468, in `_rebuild()`:

```python
for r in records:
    if not any(k.key == r.key for k in kept):
        kept.append(r)
```

### Proposed change

Keep the list of records as it is. Its order is what `save()` writes, and juSAR's NFR-5 needs byte-identical saves. Change only how a duplicate is found. Then a lookup costs O(1) and adding *n* records costs O(n).

**Part A: `_rebuild()`. This is local and safe.** The duplicate check only needs a set that lives for the duration of the loop:

```python
kept = self._prov.setdefault(tid, [])
seen = {k.key for k in kept}
for r in records:
    if r.key not in seen:
        seen.add(r.key)
        kept.append(r)
```

The result is the same as before: same records, same order. No other code changes.

Checked by patching this into juuri 0.5.0 at runtime:

- On a store built from juSAR's STAC, SAFE, vendor and NISAR fixtures, `remove_source()` and `merge()` give the same 234 facts as before, with the same provenance records in the same order.
- `remove_source()` with one fact shared by every scene:

| Scenes | 0.5.0 | Part A |
|---|---|---|
| 2,000 | 0.199 s | 0.010 s |
| 4,000 | 0.752 s | 0.026 s |

Part A fixes the pairwise compare inside a rebuild. Each `remove_source()` call still rebuilds the whole store, so re-ingesting many scenes stays O(scenes × store size) until removal can take several sources in one rebuild.

**Part B: `add()`. This needs an index kept next to the list.** Keep `{key: position}` for each triple, so `add()` finds an existing record without scanning:

```python
keys = self._prov_keys.setdefault(tid, {})
i = keys.get(record.key)
if i is None:
    keys[record.key] = len(records)
    records.append(record)
elif (records[i].schema_version, records[i].repair) != (version, repair):
    records[i] = record
```

The risk is a stale index. Six places change provenance lists directly, and each one must also update or drop the triple's index:

| Where | What it does |
|---|---|
| `store.py` 196, `add()` | `records.clear()` when an inferred fact becomes stated |
| `store.py` 463–469, `_rebuild()` | rebuilds every list |
| `store.py` 1032–1039, `end_fact()` | replaces a record with a new `valid_to`, which changes its key |
| `infer.py` 178 and 191 | sets inferred records |
| `persist.py` 281, `load()` | sets loaded records |

To keep this safe, put a triple's records behind one small class, say `Records`, that holds both the list and the index. Its methods would be `add()`, `replace()`, `clear()` and iteration. Then make those six places call it instead of editing lists directly, so no code path can update one without the other. A simpler, riskier option is to build the index lazily and drop it at each of the six places.

### Compatibility

- Provenance data is unchanged. `save()` output stays byte-identical, and so do `provenance()` results and their order.
- The rule for what counts as a duplicate is unchanged: the same `Provenance.key`.
- Memory grows by one dict entry per record. juSAR's NFR-4 target is about 3 million triples on a 16 GB laptop, and this fits within it.

### Tests to add in Juuri

- Adding 20,000 records to one fact takes roughly the same time per record as adding the first 1,000.
- Duplicates still collapse to one record, and a duplicate under a new schema version still replaces the old record.
- After `end_fact()`, re-adding the original record, with the old `valid_to`, stores it as a new record.
- `remove_source()`, `merge()` and `load()` keep the same records, in the same order, as 0.5.0.
- `save()` gives byte-identical output to 0.5.0 for the same store.

### What juSAR does until then

Nothing changes in juSAR's code. Every scene still cites the shared facts it states. Large archives therefore ingest slowly, and the README says so under Re-ingest. Once a Juuri release has this fix, juSAR can raise its pin from `juuri>=0.5.0,<0.6` and update that section.

## 2. Let outside reasoners add inferred facts, and keep them across rebuilds

**Status:** proposed. **Affects:** `TripleStore` inference (`_reinfer()`, `_rebuild()`, `_clear_inferred()`), `juuri.infer`, `explain()`.

### Problem

juSAR's FR-F3 needs a plugin's conclusions to be Juuri inferred facts, so that `explain()` shows how each was reached and `inferred=False` leaves them out. Juuri 0.5.0 has no public way to do that:

- **No way in:** `add()` always makes a stated record. The only code that makes inferred records and derivations is the rule engine, `juuri.infer.Reasoner.emit()` (`infer.py` 161), which only runs the four schema rules.
- **No way to survive a rebuild:** every rebuild drops all inferred facts and recomputes only the schema rules. That covers `_rebuild()` (`store.py` 436, used by `remove_source()`, `merge()`, `rename_class()` and others), `_clear_inferred()` (1518) and `_reinfer()` (1530, used by `infer()` and `set_inference()`). A plugin's facts vanish on the next re-ingest of any scene, and Juuri cannot recompute them.

### What juSAR does until then

`jusar/_inferred.py` writes the plugin's facts the way `emit()` does: it appends an inferred `Provenance` record that keeps the reasoner's source and chunk ID, and adds a `Derivation` whose `rule` is `reasoner:<name>@<version>#<rule>`. It then calls `_run_rules([tid])` in auto mode or sets `_inference_stale` in manual mode. It checks for every private attribute it uses and raises `InternalsError` if one is missing.

juSAR also keeps a per-store registry of the reasoners that ran. `stale_reasoners(kg)` tells the user when a rebuild has dropped their facts, and `rerun(kg)` runs them again. When one reasoner is rerun, juSAR rebuilds the whole inferred layer, because Juuri cannot remove one inferred triple without a rebuild.

An inferred fact may only link entities that a stated fact mentions. `save()` writes the type and vector of every entity, but not inferred triples (`persist.py` 62 to 64). `load()` then rejects a type or vector for an entity that is in no fact (`persist.py` 282 to 288). An entity that only a plugin's facts mention therefore makes the saved store unloadable. Juuri's own rules never create entities, so they never hit this.

### Proposed change

1. **`add_inferred()`**, a public `TripleStore.add_inferred(subject, predicate, obj, rule, parents, source=None, chunk_id=None, confidence=None, valid_from=None, valid_to=None)`. It runs the schema check and makes an inferred record that keeps `source` and `chunk_id`. It adds a `Derivation(rule, predicate, parents)`, and raises if a parent is not in the store. Then it fires the schema rules on the new triple as `add()` does. `Explanation.reason()` already prints an unknown rule name as is.
2. **Rule providers**, through `TripleStore.add_rule_provider(name, provider)` and `remove_rule_provider(name)`. `provider(store)` returns the facts for `add_inferred()`. `_reinfer()` would run the schema rules, then each provider in order with the schema rules firing on its output, so every rebuild brings plugin facts back. The providers are code, so `save()` does not store them; after `load()` the caller registers them again.
3. **Removing one provider's facts**, through `remove_rule_provider()` or a `drop_inferred(rule_prefix=...)`. It would drop only the facts whose every derivation comes from that provider, without a full rebuild.
4. **Optional: entities only inferred facts mention.** `save()` could skip types and vectors of entities that are in no stated fact, so `load()` accepts the file. Without this change, the rule that an inferred fact links known entities stays.

### Compatibility

- Stores, saved files and the four schema rules behave as in 0.5.0 when no provider is registered and `add_inferred()` is not called.
- `Provenance` keeps its fields; inferred records may now carry a `source` and `chunk_id`. Code that assumes an inferred record has `source=None` would need checking. `sources()` already lists any record's source.

### Tests to add in Juuri

- `add_inferred()` facts are `is_inferred()`, are left out by `find(inferred=False)`, are not saved, and are explained with their rule and parents.
- A registered provider's facts come back after `remove_source()`, `merge()`, `infer()` and `set_inference("auto")`, and the schema rules chain on them.
- Removing a provider drops only its facts and leaves the schema rules' output.
- Optional: a store whose inferred facts mention a new entity saves and loads.

Once Juuri has 1 and 2, juSAR would register each reasoner as a provider, and could then drop `_inferred.py`, the registry, `stale_reasoners()` and most of `rerun()`.
