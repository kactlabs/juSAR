# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `coverage(kg, aoi, start, end, mode=, band=, polarization=, orbit=)` returns the acquisitions over an
  area of interest in a time window, sorted by start time (FR-D1). The area can be a polygon or a stored
  AOI name. Each result is a `Scene` with its products, time span and stated values. `CoverageIndex`
  builds the spatial index once for repeated queries. Mode filters include subclasses and vendor names,
  a polarization list must all be present, and an acquisition that does not state a filtered value is
  left out.

- `insar_pairs(kg, aoi, max_temporal_days, max_perp_baseline_m=None)` returns InSAR pair candidates
  over an AOI (FR-D2). A pair shares track and mode, has intersecting footprints, and is 1 to
  `max_temporal_days` days apart by UTC date. The perpendicular baseline is read from products derived
  from both acquisitions, and pairs without one are kept. Each `Pair` has its reference and secondary
  `Scene`, track, mode, temporal baseline in days and seconds, and baselines. `Pairs.unpaired` says why
  a scene could not be paired.

- `lineage(kg, product)` and `impact(kg, item)` walk `DERIVED_FROM` upstream to a product's sources and
  downstream to every product made from an item (FR-D3). They are Juuri's `root_cause()` and
  `blast_radius()`. A `Lineage` adds the end entities, every entity reached with its hop count and class,
  cycle and `max_hops` flags, and `to_context()` for cited prompt text. An unknown name raises
  `LineageError`.

- `revisit(kg, aoi, ...)` gives the visits over an AOI per track and merged over every track, with the gaps
  between consecutive visits and their minimum, maximum, median and mean in days and exact seconds
  (FR-D4). Slices of one pass count as one visit. Scenes with no track count only in the merged series.

- `event_chains(kg, kind=, aoi=, start=, end=)` lists events with the products that `DETECTED` them, in
  time order (FR-D5). A detection is dated by the newest acquisition its product was made from. Dates
  a source states for the event come from the `DETECTED` facts' `valid_from` and `valid_to`. Each
  `EventChain` has `to_context()` for cited prompt text.
- SAR ontology release `v3`: the event kinds `Flood`, `OilSpill`, `Subsidence` and `ShipDetection`
  under `Event`. It only adds terms. Stores made with juSAR 0.2.0 are on `sar-v2` and move to v3 with
  `jusar.upgrade(kg)`. The v2 module is kept unchanged as `jusar.ontology.SAR_V2`.

- `query(kg, spec)` and `ask(kg, question, llm)` make every SAR operation (`coverage`, `insar_pairs`,
  `revisit`, `lineage`, `impact`, `event_chains`) callable through query JSON and by an LLM (FR-D6). Other
  ops go to Juuri's `kg.query()` unchanged. `ask()` adds the SAR ops, the stored AOI names and the filter
  syntax to Juuri's own query prompt (`jusar/prompts/sar_query.txt`). Bad keys and values raise
  `juuri.QueryError`.
- `"filters"` on Juuri `match` and `instances` queries: spatial, time and range filters, applied before
  the query's `limit`.
- `register_op()` and `SarOp` add an op to both `query()` and the `ask()` prompt.
- The reasoner plugin interface (FR-F1). A `Reasoner` subclass with a `name` and `version` implements
  `infer(kg, ontology)` and returns `Inference` objects: a triple, the parent triples it came from, the
  rule, confidence and validity dates. `reason(kg, reasoner)` adds them under the source
  `reasoner:<name>` and chunk ID `reasoner:<name>@<version>#<rule>`, replacing the reasoner's earlier
  output. It is all or nothing. If `infer()` fails, returns a fact that does not fit the schema, or cites
  a parent that is not in the store, `ReasonerError` is raised and the earlier output is kept. A reasoner
  that writes to the store itself is also reported. `ReasonerRun` lists the facts, the new triples, and
  the earlier triples the run no longer concludes.
- Reasoner plugins load by entry point (FR-F2). An installed package lists its `Reasoner` classes under
  the entry point group `jusar.reasoners`. `plugins()` lists them without importing them,
  `reasoner_class(name)` loads one, `reasoners()` loads all, and `reason(kg, "name")` runs one by name.
  The entry point name must equal the class's `name`. A plugin that fails to import, is not a `Reasoner`,
  has a mismatched name, or is provided by two packages raises `ReasonerError`; none is skipped.
- Reasoner facts are Juuri inferred facts (FR-F3). `kg.is_inferred()` is true for them, `inferred=False`
  leaves them out, and `kg.explain()` shows the rule (`reasoner:<name>@<version>#<rule>`) and the
  parents down to stated facts, also through Juuri's own rules and other reasoners. Every `Inference`
  must name its parents and may only link entities a stated fact mentions, because Juuri cannot save
  the type or vector of an entity that only inferred facts mention. Juuri drops inferred facts whenever
  it rebuilds them (`remove_source()`, so re-ingest, `merge()`, `infer()`, `set_inference()` and others)
  and never saves them. `stale_reasoners(kg)` says when a reasoner's facts are gone, `rerun(kg)` runs
  every reasoner again in order, `reasoner_runs(kg)` gives the last runs, and
  `remove_reasoner(kg, name)` removes one reasoner's facts. Juuri has no public API for this yet, so
  `jusar/_inferred.py` uses Juuri internals and raises `InternalsError` if they change (see
  `juuri-proposals.md`, proposal 2).
- `to_turtle(kg, path=None, base=...)` exports the store as Turtle/OWL with GeoSPARQL geometry (FR-G1).
  It is Juuri's `kg.to_turtle()` output, with the same arguments, plus a GeoSPARQL section. Every
  `HAS_GEOMETRY` holder is a `geo:Feature`, and every polygon a `geo:Geometry` with a CRS84
  `geo:asWKT` literal. `Geometry` and `HAS_GEOMETRY` are aligned to `geo:Geometry` and
  `geo:hasGeometry`. A geometry that cannot be read raises `GeometryError`.
  `ontology_to_turtle(path=None, base=..., version=...)` exports one SAR ontology release with its
  GeoSPARQL alignment and no data. `wkt_literal(area)` gives the literal for one `Area`.
- `jusar.bench`, a SAR gold question set and retrieval benchmark (FR-E4). The package ships a corpus of
  real metadata: Capella, ICEYE and Umbra STAC Items (CC BY 4.0), NISAR UMM-G granules and one
  Sentinel-1 SAFE product, 39 scenes and 672 facts, with sources and attribution in `corpus/sources.json`.
  `gold.json` has 110 questions in 12 categories, each with the facts a good retrieval returns. `run()`
  scores an embedder with Juuri's `evaluate()`, adds context coverage with juSAR citations and a table by
  category, and `to_dict()` gives every metric. `TrigramEmbedder` is a no-model baseline. From a shell:
  `python -m jusar.bench --model nomic-embed-text` or `--baseline`.
- `conflicts(kg)` finds contradicting specs across sources, such as two incidence ranges for one mode (FR-E3).
  It is Juuri's conflict check with `IN_BAND`, `ON_TRACK` and `HAS_PRODUCT_TYPE` also treated as
  single-valued, and without Juuri's false conflicts for equal values written differently: quantities in
  other units or spellings, one instant in two time zones, one polygon as GeoJSON and WKT, broader and
  narrower vocabulary classes, and platform names in other case. Those are listed in `dismissed` with
  the reason. Values that agree form one side, so each disagreement is reported once with its other
  spellings. Conflicts cite scenes by ID and acquisition time.
- `verify(kg, answer, hits, llm)` adds SAR grounding rules to Juuri's `kg.verify()` (FR-E2). A claim the store's
  metadata contradicts is reported as a `Contradiction` with cited evidence: band (including a mission's
  bands when the scene states none), mode, polarization, orbit state, track, platform, product type,
  acquisition date and numeric parameters. Broader or narrower modes and product types count as
  consistent, and units are converted. `check_claim()` and `check_claims()` run the rules without an LLM.
- `context(kg, question, embedder, tokens=)` gives cited context for any SAR question (FR-E1). It is Juuri's
  `retrieve()` with a `to_context()` laid out like Juuri's, citing scene facts by scene ID and UTC
  acquisition time, plus the file name when it is not the scene ID, instead of a local file path.
  Each fact cites at most `max_refs` sources (default 3) and then `+N more`, so facts that thousands of
  scenes state still fit. `cite()`, `Citer` and `to_context()` are public. SAR query results cite the
  same way.

### Changed

- `cite()` and `context()` cite a reasoner's inferred fact as `inferred: reasoner:<name>@<version>#<rule>`
  instead of `inferred`. Facts from Juuri's own rules are still cited as `inferred`.
- `jusar.SAR` and `jusar.sar_schema()` are now ontology `v3`.
- The event-report extraction prompt asks for the specific event kind instead of `Event`.
- The extraction prompt says a product is typed `Product` and points to its kind with `HAS_PRODUCT_TYPE`.
  It used to list the product types next to "Product", which could lead a model to type an interferogram
  as `Interferogram`. Juuri then rejects that entity's `DETECTED` and `PROCESSED_WITH` facts.
- The `RELEASES` note for `v2` lists everything v2 added. It used to name only the FR-B1/FR-B2 terms.

### Fixed

- `geometry_of()` and `times_of()` raised for one polygon stated as GeoJSON and as WKT, or one instant
  stated in two time zones. They now read those as one value. Their errors and other messages point to
  `jusar.conflicts()`, which also finds two bands or two tracks for one scene.
- `contains()` and `within()` returned false for polygons that share an edge with decimal coordinates,
  including a footprint and itself. Rounding put the shared edge's midpoint outside. A computed midpoint
  now counts as on an edge within 1e-9 of the edge length.
- `SpatialIndex` and `TimeIndex` no longer fail to build when one entity has contradicting facts
  (two geometries for a footprint, or two start times). That entity is left out and listed in
  `index.skipped`.

## [0.2.0] - 2026-12-12

This release adds metadata ingest, LLM text extraction, and geometry, time and numeric filters.
It ships SAR ontology release `v2`.

**Upgrading from 0.1.0.** `jusar.SAR` is now the v2 ontology module. v2 only adds classes and
relations, so existing facts keep their meaning. Build new stores with `jusar.sar_schema()`. Move
stores made with 0.1.0 to v2 with `jusar.upgrade(kg, from_version="v1")`. That argument is needed
because 0.1.0 stores have no SAR schema version. Then list the sources to re-ingest with
`jusar.stale_scenes(kg)`.

### Added

#### Ontology

- SAR ontology release `v2` (FR-A7). It adds:
  - orbit states (`Ascending`, `Descending`, `Geostationary`, `Crossing`);
  - value classes for times (`Instant`), geometry (`Geometry`) and numbers (`Quantity`, with `Angle`,
    `Length`, `Frequency`, `Duration`, `Decibel` and `Number`);
  - `SlidingSpotlight`;
  - the product types GEC, GTC, GEO, SICD, SIDD, CPHD, RSLC, GSLC and GCOV, each under the type it is a
    kind of (SICD, RSLC and GSLC under SLC; GEO under GTC);
  - the relations `HAS_ORBIT_STATE`, `ACQUIRED_AT`, `STARTS_AT`, `ENDS_AT`, `HAS_GEOMETRY` and
    `ON_ORBIT`, and 14 numeric parameter relations.
  The v1 module is kept unchanged as `jusar.ontology.SAR_V1`.
- Ontology releases as Juuri schema versions (FR-A7):
  - `sar_schema()` builds a store schema versioned `sar-<release>`;
  - `RELEASES` lists each release with its notes and migrate step;
  - `upgrade()` applies the steps in one atomic `migrate()`;
  - `stale_scenes()` lists the scenes to re-ingest.
- Mapping from ontology terms to STAC fields (`sar` v1.3.2, `sat` v1.2.0, `product` v1.1.0,
  `instruments` v0.2.0, `view` v1.0.0) and CEOS CARD4L NRB v5.5 items, versioned with the ontology
  (FR-A6). It comes with:
  - `stac_class()` and `mode_class()`, which turn vendor values into ontology classes;
  - `MODE_ALIASES` for Capella `sliding_spotlight` and ICEYE `scan`;
  - `UNMAPPED_STAC`, which lists the `sar:` and `sat:` fields no term holds yet.
- `load_turtle()` and `load_shacl()`, which load OWL/Turtle EO ontologies and SHACL shapes on top of
  `sar` through Juuri's importers (FR-A6). They need the new `[rdf]` extra.

#### Metadata ingest (no LLM)

- `ingest_stac()` reads STAC Items with the `sar`, `sat`, `product`, `instruments` and `view` fields
  (FR-B1). It takes a dict, a file, a folder or a list.
- `ingest_safe()` reads Sentinel-1 SAFE products from `manifest.safe` and the product annotation XML
  (FR-B2). It takes a folder, a manifest, a zip, a folder of these, or a list. The annotations are
  checked against the manifest.
- `ingest_nisar()` reads NISAR granule metadata (UMM-G JSON from NASA CMR) for RSLC, GSLC and GCOV
  products (FR-B7).
- Capella, ICEYE and Umbra STAC Items ingest through `ingest_stac()` (FR-B7). The tests use real
  Items from each company's open data catalog.
- Provenance on every ingested fact (FR-B3): the Item or product ID as the source, the file in
  `chunk_id`, and confidence 1.0. `source_file()` returns a record's file.
- Re-ingesting a scene replaces only its facts (FR-B4). Every new fact is first checked against the
  store as it will be after the old facts are removed, so a failing ingest changes nothing.
  `on_error="skip"` ingests the valid scenes and reports the rest.
- A pluggable reader interface (FR-B6): a new format is one `Reader` subclass. `SceneBuilder` gives
  every reader the same scene shape and checks values against the ontology. Readers can be
  registered by name.
- Every reader lower-cases platform and mission names, and names imaging modes by their class, so
  scenes from different sources join.

#### LLM extraction

- `ingest_text()` extracts facts from SAR papers, mission handbooks and event reports with an LLM and
  SAR-tuned prompts (`jusar/prompts/*.txt`) (FR-B5). Juuri checks every triple against the SAR
  ontology, and triples that break it are quarantined and listed in the report.
- `jusar.OllamaLLM` and `jusar.OllamaEmbedder`, re-exported from Juuri.

#### Geometry, time and numbers

- Footprints and areas of interest as WGS84 polygons from GeoJSON or WKT (FR-C1): `aoi()`,
  `add_aoi()`, `geometry_of()`, `footprint_of()` and `footprints()`.
- Spatial filters `intersects`, `within` and `contains`, and an R-tree `SpatialIndex` (FR-C2).
  `spatial_filter()` and `spatial_query()` work on entity lists, query rows and query results.
- Acquisition start and stop as UTC datetimes, and time-window filters exact to the second (FR-C3):
  `times_of()`, `time_filter()`, `time_query()` and `TimeIndex`.
- Numeric parameters with units, converted exactly to canonical units, and range filters (FR-C4):
  `Quantity`, `add_value()`, `value_of()`, `range_filter()` and `range_query()`. The STAC and SAFE
  readers store incidence angle, frequency, resolution, pixel spacing and looks.

### Changed

- `jusar.SAR` is the v2 ontology module. It was the v1 module in 0.1.0, which is now
  `jusar.ontology.SAR_V1`.

## [0.1.0] - 2026-12-11

### Added

- `jusar.SAR`, a Juuri module named `sar` that requires `core`, with the SAR classes,
  controlled vocabularies (bands, polarizations, imaging modes, product types) and relations.
- Rules: transitive `PART_OF` and `DERIVED_FROM`; functional `ACQUIRED_BY` and `IN_MODE`.
- `insar_pair_problems()` and `is_insar_pair()`, which check that two acquisitions share track and mode.
- Dependency on `juuri>=0.5.0,<0.6`.

[Unreleased]: https://github.com/kactlabs/juSAR/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/kactlabs/juSAR/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/kactlabs/juSAR/releases/tag/v0.1.0
