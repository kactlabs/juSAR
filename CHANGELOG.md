# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - Unreleased

### Added
- `jusar.SAR`, a Juuri module named `sar` that requires `core`, with the SAR classes,
  controlled vocabularies (bands, polarizations, imaging modes, product types) and relations.
- Rules: transitive `PART_OF` and `DERIVED_FROM`; functional `ACQUIRED_BY` and `IN_MODE`.
- `insar_pair_problems()` and `is_insar_pair()`, which check that two acquisitions share track and mode.
- Dependency on `juuri>=0.5.0,<0.6`.

[0.1.0]: https://github.com/kactlabs/juSAR/releases/tag/v0.1.0
