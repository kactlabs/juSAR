# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `ingest_safe()` reads Sentinel-1 SAFE products (folder, `manifest.safe`, zip, folder of these, or a
  list) from `manifest.safe` and the product annotation XML, with no LLM call (FR-B2). It reads mission,
  platform, mode, polarisations, product type, absolute and relative orbit, pass, start and stop time and
  footprint, and the band from `radarFrequency`. Annotations are checked against the manifest. Each fact's
  provenance names the file it came from.
- `ingest_text()` extracts facts from SAR papers, mission handbooks and event reports with an LLM and
  SAR-tuned prompts (`jusar/prompts/*.txt`), checked against the SAR ontology by Juuri (FR-B5). Triples
  that break the ontology are quarantined and listed in the report. `sar_llm()` is the prompt wrapper.
- `jusar.OllamaLLM` and `jusar.OllamaEmbedder`, re-exported from Juuri.
- Pluggable reader interface (FR-B6): a new metadata format is one `Reader` subclass with `units()` and
  `parse()`. `Reader.ingest()` gives it the shared error handling, dry run and replace. `SceneBuilder` makes
  the standard scene entities and facts and checks values against the ontology. Readers can be registered
  by name (`register`, `get`, `ingest`). The STAC and SAFE readers are now `StacReader` and `SafeReader`.
- Numeric parameters with units and range filters (FR-C4): `Quantity`, `add_value()`, `value_of()`,
  `values_for()`, `range_filter()` and `range_query()` in `jusar.quantities`. Ontology v2 adds the `Quantity`
  classes (Angle, Length, Frequency, Duration, Decibel, Number) and 14 functional parameter relations. STAC
  reads its numeric `sar:` fields and `view:incidence_angle`. SAFE reads frequency, incidence and pixel
  spacing from its annotations. The extraction prompt says how to write values.
- Acquisition start and stop as UTC datetimes, and time-window filters to the second (FR-C3):
  `times_of()`, `Span`, `time_filter()`, `time_query()` and `TimeIndex` in `jusar.times`. Windows take RFC
  3339 times, aware datetimes or dates; comparisons are exact to any fractional-second digit.
- Spatial filters `intersects`, `within` and `contains` with a spatial index (FR-C2): `SpatialIndex`
  (an STR-packed R-tree over every geometry), `spatial_filter()` for entity lists, query rows and
  `QueryResult`s, `spatial_query()`, and `geometry_for()`, which finds the geometry of acquisitions and
  products through `COVERS` and `DERIVED_FROM`.
- Footprints and areas of interest as WGS84 polygons from GeoJSON or WKT (FR-C1): `Area`, `aoi()`,
  `add_aoi()`, `geometry_of()`, `footprint_of()` and `footprints()` in `jusar.geo`. Every reader's
  footprints use the same checks and canonical text.
- Commercial and new-mission metadata (FR-B7). Capella, ICEYE and Umbra STAC Items ingest through
  `ingest_stac()`. `ingest_nisar()` reads NISAR granule metadata (UMM-G JSON from NASA CMR) for RSLC,
  GSLC and GCOV products. It rejects pair products.
- Ontology v2: `SlidingSpotlight` (under Spotlight) and product types GEC, GTC, GEO (under GTC),
  SICD, RSLC and GSLC (under SLC), SIDD, CPHD and GCOV. `MODE_ALIASES` maps Capella `sliding_spotlight`
  and ICEYE `scan` to their classes.
- `ReaderError`, the base class of `StacError` and `SafeError`.
- Re-ingesting a scene replaces only its facts (FR-B4). Every new fact is checked against the store as it
  will be after the old facts are removed, including entity types, so a failing re-ingest changes nothing.
- Provenance on every ingested fact (FR-B3): the Item or product ID as `source`, the file in `chunk_id`, and
  confidence 1.0. STAC `chunk_id`s are `<file>#<Item ID>` so Items from one ItemCollection file are told
  apart in citations. `source_file()` returns the file path of a record from either reader.
- `ingest_stac()` reads STAC Items (dict, file, folder or list) into the graph with no LLM call (FR-B1).
  It reads `sar:instrument_mode` / `instrument:modes`, `sar:frequency_band`, `sar:polarizations`,
  `sar:product_type` / `product:type`, `sat:orbit_state`, `sat:relative_orbit`, `sat:absolute_orbit`,
  `datetime`,
  `start_datetime`, `end_datetime`, `geometry`, `platform` and `constellation`. Provenance is the Item ID, the file, and
  confidence 1.0. Invalid Items raise `StacError` before anything is added, or are skipped with
  `on_error="skip"`.
- SAR ontology release `v2`: `OrbitState` (`Ascending`, `Descending`, `Geostationary`, `Crossing`),
  `Instant` and `Geometry`, with `HAS_ORBIT_STATE`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`,
  `HAS_GEOMETRY` and `ON_ORBIT`. Additive: `jusar.upgrade(kg)` moves v1 stores to v2 with no retyping.
- Mapping table from ontology terms to STAC fields (`sar` v1.3.2, `sat` v1.2.0, `product` v1.1.0,
  `instruments` v0.2.0) and CEOS CARD4L NRB v5.5 items, versioned with the ontology (FR-A6).
- `stac_class()` turns controlled STAC values into ontology classes and raises `MappingError` for
  values the ontology lacks.
- `UNMAPPED_STAC` lists every `sar:` and `sat:` field that no ontology term holds yet, with the
  requirement that adds it.
- `load_turtle()` loads an OWL/Turtle EO ontology as a module on top of `sar`, and `load_shacl()`
  adds SHACL shapes as constraints. Both go through Juuri's `import_turtle` and `import_shacl`.
- `[rdf]` extra, which pulls `juuri[rdf]` for the two loaders.
- Ontology releases as Juuri schema versions (FR-A7): `sar_schema()` builds a store schema versioned
  `sar-<release>`, `RELEASES` lists each release with its notes and migrate step, `upgrade()` applies
  the steps in one atomic `migrate()`, and `stale_scenes()` lists the scenes to re-ingest.

### Changed
- The STAC numeric `sar:` fields are mapped and no longer listed in `UNMAPPED_STAC`.
- `HAS_GEOMETRY` takes any entity as subject (footprints and AOIs). Geometry text is canonical: coordinates
  are floats, heights are dropped, and a ring must enclose an area with 3 distinct positions.
- Imaging modes are matched in any letter case and named by their class (`spotlight` and `SPOTLIGHT` are
  the `Spotlight` entity).
- Platform and mission names are lower-cased by every reader (`ICEYE-X31` is `iceye-x31`).
- `parse_item()` returns a `(scene ID, facts)` tuple, like every reader's `parse()`.
- `orbit_state` values are matched in any letter case, so SAFE's `DESCENDING` and STAC's `descending` give
  the same `descending` entity.
- STAC: `PART_OF` is not added when `constellation` equals `platform`; the name is one Platform entity.
- `jusar.SAR` is now the v2 module. The v1 module is kept unchanged as `jusar.ontology.SAR_V1`.
- `sat:orbit_state` is mapped to `HAS_ORBIT_STATE` and no longer listed in `UNMAPPED_STAC`.

## [0.1.0] - 2026-12-11

### Added
- `jusar.SAR`, a Juuri module named `sar` that requires `core`, with the SAR classes,
  controlled vocabularies (bands, polarizations, imaging modes, product types) and relations.
- Rules: transitive `PART_OF` and `DERIVED_FROM`; functional `ACQUIRED_BY` and `IN_MODE`.
- `insar_pair_problems()` and `is_insar_pair()`, which check that two acquisitions share track and mode.
- Dependency on `juuri>=0.5.0,<0.6`.

[Unreleased]: https://github.com/kactlabs/juSAR/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kactlabs/juSAR/releases/tag/v0.1.0
