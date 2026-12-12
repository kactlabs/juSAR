# juSAR

**juSAR** is Juuri for SAR and SAtellite data: a SAR-only knowledge layer on top of [Juuri](https://pypi.org/project/juuri/). It turns SAR metadata, mission documents and research text into a typed, provenance-tracked knowledge graph. It does not process pixels.

```
pip install juSAR
```

Requires Python 3.9+ and `juuri>=0.5.0,<0.6`.

## Status

v0.1.0 is early and the API may change. Implemented so far:

| Part | What you get |
|---|---|
| SAR ontology | `jusar.SAR`, a Juuri module named `sar` that requires `core` |
| Classes | Mission, Platform, Sensor, ImagingMode, Acquisition, Product, ProductType, FrequencyBand, Polarization, Orbit, Track, Frame, Footprint, AreaOfInterest, GroundTarget, ProcessingStep, Algorithm, Organization, Publication |
| Vocabularies | Bands (`XBand`, `CBand`, `SBand`, `LBand`, `PBand`), polarizations (HH, HV, VH, VV), modes (Stripmap, ScanSAR, Spotlight, IW, EW, SM, WV), product types (RAW, SLC, GRD, Interferogram, Coherence, Displacement), orbit states (Ascending, Descending, Geostationary, Crossing) |
| Relations | `CARRIES`, `ACQUIRED_BY`, `IN_MODE`, `HAS_POLARIZATION`, `ON_TRACK`, `COVERS`, `DERIVED_FROM`, `PROCESSED_WITH`, `OBSERVES`, `DETECTED`, `PART_OF`, `OPERATED_BY`, `DESCRIBED_IN`, `IN_BAND`, `HAS_PRODUCT_TYPE`, `HAS_ORBIT_STATE`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`, `HAS_GEOMETRY` |
| Rules | `PART_OF` and `DERIVED_FROM` are transitive. `ACQUIRED_BY` and `IN_MODE` are functional, and `IN_MODE` allows at most one per acquisition |
| InSAR check | `is_insar_pair()` and `insar_pair_problems()` check that two acquisitions share track and mode |
| Standards mapping | Ontology terms mapped to STAC `sar:` / `sat:` / `product:` / `instrument:` fields and CEOS CARD4L NRB v5.5 items |
| Ontology releases | `sar_schema()` versions the store by ontology release, `upgrade()` runs each release's migrate step, and `stale_scenes()` lists the scenes to re-ingest |
| STAC ingest | `ingest_stac()` reads STAC Items (dict, file or folder) into the graph with no LLM call |
| EO ontology import | `load_turtle()` and `load_shacl()` layer existing OWL/Turtle ontologies and SHACL shapes on top of `sar` |

Not built yet: Sentinel-1 SAFE ingest, spatial filters and numeric facts, coverage and lineage queries, reasoner plugins, export. See `juSAR-library-requirements.md` for the plan.

## Quick start

```python
import juuri as jr
import jusar as js

kg = jr.TripleStore(schema=js.sar_schema())   # CORE + SAR, schema version "sar-v2"

kg.add("A1", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A1", "IN_MODE", "IW", object_type="IW")
kg.add("A2", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A2", "IN_MODE", "IW", object_type="IW")

js.is_insar_pair(kg, "A1", "A2")          # True
js.insar_pair_problems(kg, "A1", "A2")    # []
```

`insar_pair_problems()` returns the reasons a pair is not valid, including a missing track or mode. It never assumes a value.

## STAC ingest

`ingest_stac()` reads STAC Items with the `sar` and `sat` extensions. Pass an Item or ItemCollection dict, a JSON file, a folder (every `*.json` under it, in sorted order), or a list of these. Catalog and collection files in a folder are skipped and listed in `ignored`. No LLM is called.

```python
kg = jr.TripleStore(schema=js.sar_schema())
report = js.ingest_stac(kg, "catalog/")
report.items      # IDs of the Items ingested
```

Each Item becomes three entities:

| Entity | Class | Facts |
|---|---|---|
| `<id>` | Product | `HAS_PRODUCT_TYPE`, `DERIVED_FROM <id>#acquisition` |
| `<id>#acquisition` | Acquisition | `IN_MODE`, `IN_BAND`, `HAS_POLARIZATION`, `HAS_ORBIT_STATE`, `ON_TRACK`, `ACQUIRED_BY`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`, `COVERS` |
| `<id>#footprint` | Footprint | `HAS_GEOMETRY` |

How values are stored:

- Times are converted to UTC to the second or finer, e.g. `2026-03-14T00:12:45+01:00` becomes the `Instant` entity `2026-03-13T23:12:45Z`. A time without an offset is rejected.
- Footprints must be GeoJSON Polygon or MultiPolygon in WGS84. The geometry is stored as canonical GeoJSON text, as a `Geometry` entity.
- Juuri has no typed literals yet, so times and geometries are entity names for now.
- Tracks are named `<constellation or platform>/track/<sat:relative_orbit>`, e.g. `sentinel-1/track/33`. Sentinel-1A and 1B scenes on one relative orbit therefore share a track.
- `instrument:modes` and `product:type` are read alongside the deprecated `sar:instrument_mode` and `sar:product_type`. If they disagree, the Item is rejected.

Provenance on every fact: source is the Item ID, `chunk_id` is the file it came from (`None` for a dict), and confidence is 1.0. Re-ingesting an Item replaces only that Item's facts.

An unknown value, such as band `Ku` or product type `RTC`, raises `StacError` with the file and Item ID, and nothing is added. Pass `on_error="skip"` to ingest the valid Items and list the rest in `report.skipped`.

First ingest runs at about 16,000 Items per second. Re-ingesting an Item that is already in the store is much slower, because Juuri's `remove_source()` rebuilds the store each time.

## Extending the ontology

Add your own classes as a Juuri module that requires `sar`. Load and unload it at runtime:

```python
ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
kg.load_module(ext)
kg.unload_module("nisar")
```

## Mapping to STAC and CEOS

`jusar.ontology.TABLE` maps each ontology term to the STAC fields and CEOS CARD4L NRB v5.5 items that carry it. Its version, `MAPPING_VERSION`, always equals the ontology version.

```python
from jusar.ontology import for_term, for_stac, stac_class, UNMAPPED_STAC

for_term("IN_BAND").stac                   # ('sar:frequency_band',)
for_term("IN_BAND").ceos                   # ('1.6.4 Source Data Acquisition Parameters: Radar band',)
stac_class("sar:frequency_band", "C")      # 'CBand'
stac_class("sar:frequency_band", "Ku")     # raises MappingError: the ontology has no Ku band
UNMAPPED_STAC["sar:center_frequency"]      # 'FR-C4 numeric parameters with units'
```

`sar:product_type` and `sar:instrument_mode` are deprecated in the STAC SAR extension. They map to the same terms as their replacements, `product:type` and `instrument:modes`.

## Loading existing EO ontologies

Needs `pip install juSAR[rdf]`. Classes are matched to the SAR ontology by name. A parent class, domain, range or rule that disagrees with `sar` raises `SchemaError`.

```python
js.load_turtle(kg, "eo", path="eo-ontology.ttl")   # loaded as a module that requires "sar"
js.load_shacl(kg, path="shapes.ttl")               # shapes become constraints on the schema
kg.unload_module("eo")
```

## Ontology releases

Each SAR ontology release is a Juuri schema version (`sar-v1`, `sar-v2`), and every fact records the release it was added under. `upgrade()` moves a store to a newer release in one `migrate()` call: either every fact fits, or nothing changes. Modules you loaded on top of `sar` stay loaded.

```python
kg = jr.TripleStore(schema=js.sar_schema())
kg.add("A1", "IN_MODE", "IW", subject_type="Acquisition", object_type="IW", source="scene1.json")

js.upgrade(kg)              # [] when the store is on the latest release
js.stale_scenes(kg)         # {} until an upgrade; then {"scene1.json": ["sar-v2"]}
```

A store made with juSAR 0.1.0 is on `sar-v1`. `js.upgrade(kg)` moves it to `v2`, which only adds terms. A store made with a plain `jr.Schema(...)` has no SAR version. Tell `upgrade()` which release it is on, e.g. `js.upgrade(kg, from_version="v2")`. After that, every earlier source shows as stale.

Each release in `jusar.ontology.RELEASES` carries its notes and its migrate step, `classes={old class: new class}`. Downgrades raise `MigrationError`.

## Development

```
pip install -r requirements.txt
python -m pytest tests
```

See `CHANGELOG.md` for release notes.
