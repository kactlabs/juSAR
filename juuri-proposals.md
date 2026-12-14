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
