"""Ontology releases and upgrades (FR-A7).

Each release of the SAR ontology is a Juuri schema version. A store built
with sar_schema() records the release on every fact (Provenance.schema_version),
so after upgrade() Juuri's stale_sources() lists the scenes to re-ingest.

A release ships its migrate() step: `classes`, the {old class: new class}
retyping applied when a store moves to it. To publish a new release, add a
Release to RELEASES and set sar.VERSION to its version.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence

from juuri import CORE, Module, Schema, SchemaError, TripleStore

from .sar import SAR, SAR_V1, SAR_V2, VERSION

PREFIX = "sar-"


class MigrationError(SchemaError):
    """A store cannot be moved between ontology releases as asked."""


@dataclass(frozen=True)
class Release:
    """One release of the SAR ontology.

    version: the ontology version, e.g. "v1".
    module: the `sar` module of this release.
    classes: the migrate() step into this release, {old class: new class}.
    notes: what changed, for the release notes (NFR-8).
    """

    version: str
    module: Module
    classes: Mapping[str, str] = field(default_factory=dict)
    notes: str = ""

    @property
    def schema_version(self) -> str:
        """The Juuri schema version for this release, e.g. "sar-v1"."""
        return PREFIX + self.version


RELEASES: Sequence[Release] = (
    Release("v1", SAR_V1, notes="First release: SAR classes, vocabularies, relations and rules (FR-A1 to FR-A4)."),
    Release("v2", SAR_V2, notes="Shipped in juSAR 0.2.0. Adds OrbitState (Ascending, Descending, Geostationary, "
                                "Crossing); Instant, Geometry and the Quantity classes; SlidingSpotlight and the "
                                "vendor product types; HAS_ORBIT_STATE, ACQUIRED_AT, STARTS_AT, ENDS_AT, "
                                "HAS_GEOMETRY, ON_ORBIT and 14 numeric parameter relations (FR-B1 to FR-B7, FR-C1 "
                                "to FR-C4). Additive: v1 stores upgrade with no retyping."),
    Release("v3", SAR, notes="Adds the event kinds Flood, OilSpill, Subsidence and ShipDetection under Event, for "
                             "event chains (FR-D5). Additive: v2 stores upgrade with no retyping."),
)


def release(version: str, releases: Sequence[Release] = RELEASES) -> Release:
    """The release with this ontology version. Raises MigrationError if there is none."""
    for r in releases:
        if r.version == version:
            return r
    raise MigrationError(f"no SAR ontology release '{version}'; known: {[r.version for r in releases]}")


def sar_schema(*modules: Module, version: str = VERSION, releases: Sequence[Release] = RELEASES) -> Schema:
    """A schema of CORE, the SAR module of release `version`, and `modules` on top, versioned as that release."""
    r = release(version, releases)
    return Schema([], {}, version=r.schema_version, modules=[CORE, r.module, *modules])


def current_release(kg: TripleStore, releases: Sequence[Release] = RELEASES) -> Release:
    """The release the store's schema is on, read from its schema version.

    Raises MigrationError for a store without a schema, without a version, or
    with a version that is not a SAR release. Nothing is guessed.
    """
    if kg.schema is None:
        raise MigrationError("the store has no schema")
    label = kg.schema.version
    if label is None or not label.startswith(PREFIX):
        raise MigrationError(f"schema version {label!r} is not a SAR release; "
                             f"pass from_version= to upgrade() to say which release the store is on")
    return release(label[len(PREFIX):], releases)


def _swap(schema: Schema, target: Release) -> Schema:
    data = schema.to_dict()
    names = [m["name"] for m in data["modules"]]
    if "sar" not in names:
        raise MigrationError("the store's schema has no 'sar' module")
    data["modules"] = [target.module.to_dict() if m["name"] == "sar" else m for m in data["modules"]]
    data["version"] = target.schema_version
    return Schema.from_dict(data)


def upgrade(kg: TripleStore, to: str = VERSION, from_version: Optional[str] = None,
            releases: Sequence[Release] = RELEASES) -> List[Release]:
    """Move the store to release `to`, applying each release's migrate() step in order.

    The steps are combined into one kg.migrate() call, so either every fact
    fits the new release or nothing changes. Other modules on the store stay
    loaded. from_version: the release a store with no SAR schema version is on.
    Returns the releases applied (empty if the store is already on `to`).
    Downgrades raise MigrationError.
    """
    start = release(from_version, releases) if from_version is not None else current_release(kg, releases)
    target = release(to, releases)
    order = [r.version for r in releases]
    i, j = order.index(start.version), order.index(target.version)
    if j < i:
        raise MigrationError(f"cannot downgrade from {start.version} to {target.version}")
    if kg.schema is None or "sar" not in kg.schema.modules:
        raise MigrationError("the store's schema has no 'sar' module")
    if kg.schema.modules["sar"].to_dict() != start.module.to_dict():
        raise MigrationError(f"the store's 'sar' module does not match release {start.version}")
    steps = list(releases[i + 1:j + 1])
    if not steps and kg.schema.version == target.schema_version:
        return []
    mapping: Dict[str, str] = {}
    for step in steps:
        mapping = {old: step.classes.get(new, new) for old, new in mapping.items()}
        for old, new in step.classes.items():
            mapping.setdefault(old, new)
    mapping = {old: new for old, new in mapping.items() if old in kg.schema.classes and old != new}
    kg.migrate(_swap(kg.schema, target), classes=mapping)
    return steps


def stale_scenes(kg: TripleStore) -> Dict[str, List[Optional[str]]]:
    """Sources to re-ingest after an upgrade, each with the schema versions its facts were added under.

    The sources are exactly Juuri's kg.stale_sources(): scene files, item IDs
    or text chunks whose evidence predates the store's current schema version.
    """
    stale = set(kg.stale_sources())
    if not stale:
        return {}
    current = kg.schema.version if kg.schema is not None else None
    found: Dict[str, set] = {s: set() for s in stale}
    for s, p, o in kg.find(inferred=False):
        for record in kg.provenance(s, p, o):
            if record.source in found and record.schema_version != current:
                found[record.source].add(record.schema_version)
    return {src: sorted(versions, key=lambda v: (v is None, v or "")) for src, versions in sorted(found.items())}
