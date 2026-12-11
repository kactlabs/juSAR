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
| Vocabularies | Bands (`XBand`, `CBand`, `SBand`, `LBand`, `PBand`), polarizations (HH, HV, VH, VV), modes (Stripmap, ScanSAR, Spotlight, IW, EW, SM, WV), product types (RAW, SLC, GRD, Interferogram, Coherence, Displacement) |
| Relations | `CARRIES`, `ACQUIRED_BY`, `IN_MODE`, `HAS_POLARIZATION`, `ON_TRACK`, `COVERS`, `DERIVED_FROM`, `PROCESSED_WITH`, `OBSERVES`, `DETECTED`, `PART_OF`, `OPERATED_BY`, `DESCRIBED_IN`, `IN_BAND`, `HAS_PRODUCT_TYPE` |
| Rules | `PART_OF` and `DERIVED_FROM` are transitive. `ACQUIRED_BY` and `IN_MODE` are functional, and `IN_MODE` allows at most one per acquisition |
| InSAR check | `is_insar_pair()` and `insar_pair_problems()` check that two acquisitions share track and mode |

Not built yet: STAC and Sentinel-1 SAFE ingest, geometry and numeric facts, coverage and lineage queries, reasoner plugins, export. See `juSAR-library-requirements.md` for the plan.

## Quick start

```python
import juuri as jr
import jusar as js

kg = jr.TripleStore(schema=jr.Schema([], {}, modules=[jr.CORE, js.SAR]))

kg.add("A1", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A1", "IN_MODE", "IW", object_type="IW")
kg.add("A2", "ON_TRACK", "T124", subject_type="Acquisition", object_type="Track")
kg.add("A2", "IN_MODE", "IW", object_type="IW")

js.is_insar_pair(kg, "A1", "A2")          # True
js.insar_pair_problems(kg, "A1", "A2")    # []
```

`insar_pair_problems()` returns the reasons a pair is not valid, including a missing track or mode. It never assumes a value.

## Extending the ontology

Add your own classes as a Juuri module that requires `sar`. Load and unload it at runtime:

```python
ext = jr.SchemaBuilder().cls("NisarMode", parent="ImagingMode").module("nisar", requires=["sar"])
kg.load_module(ext)
kg.unload_module("nisar")
```

## Development

```
pip install -r requirements.txt
python -m pytest tests
```

See `CHANGELOG.md` for release notes.
