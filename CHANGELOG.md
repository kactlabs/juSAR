# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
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

## [0.1.0] - 2026-12-11

### Added
- `jusar.SAR`, a Juuri module named `sar` that requires `core`, with the SAR classes,
  controlled vocabularies (bands, polarizations, imaging modes, product types) and relations.
- Rules: transitive `PART_OF` and `DERIVED_FROM`; functional `ACQUIRED_BY` and `IN_MODE`.
- `insar_pair_problems()` and `is_insar_pair()`, which check that two acquisitions share track and mode.
- Dependency on `juuri>=0.5.0,<0.6`.

[Unreleased]: https://github.com/kactlabs/juSAR/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kactlabs/juSAR/releases/tag/v0.1.0
