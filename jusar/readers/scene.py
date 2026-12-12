"""SceneBuilder: the standard entities and facts of one scene, shared by every reader (FR-B6).

One scene (an acquisition and the product made from it) is:
  <id>               Product      HAS_PRODUCT_TYPE, DERIVED_FROM <id>#acquisition
  <id>#acquisition   Acquisition  IN_MODE, IN_BAND, HAS_POLARIZATION, HAS_ORBIT_STATE, ON_TRACK,
                                  ON_ORBIT, ACQUIRED_BY, ACQUIRED_AT, STARTS_AT, ENDS_AT, COVERS
  <id>#footprint     Footprint    HAS_GEOMETRY <canonical GeoJSON>
  <platform>         Platform     PART_OF <mission>

Values are checked against the ontology's vocabularies, and a value it lacks
raises the reader's error. Nothing is guessed.
"""

from typing import Any, Iterable, List, Optional, Type

from ..ontology.mapping import MappingError, band_for_frequency, mode_class
from ..quantities import QuantityError, checked
from ..ontology.sar import BANDS, METADATA_PRODUCT_TYPES, ORBIT_STATES, POLARIZATIONS, band_class
from .common import Fact, ReaderError, Scene
from .values import canonical_geometry, instant_key, utc_instant

_ORBIT_STATES = {s.lower(): s for s in ORBIT_STATES}


def platform_name(name: str) -> str:
    """The entity name of a platform or mission: lower case, as in STAC and the text-extraction prompt."""
    return name.strip().lower()


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class SceneBuilder:
    """Collect the facts of one scene, then build() it.

    scene_id: the item or product ID; it is the provenance source of every fact.
    error: the reader's ReaderError subclass. where: names the scene in errors.
    chunk: the provenance chunk_id of each fact unless a method is given another one.
    """

    def __init__(self, scene_id: Any, error: Type[ReaderError] = ReaderError, where: Optional[str] = None,
                 chunk: Optional[str] = None) -> None:
        self.error, self.where = error, where or str(scene_id)
        if not isinstance(scene_id, str) or not scene_id.strip():
            raise error(self.where, f"scene ID must be a non-empty string, got {scene_id!r}")
        self.id, self.chunk = scene_id, chunk
        self.acquisition, self.footprint_id = f"{scene_id}#acquisition", f"{scene_id}#footprint"
        self.facts: List[Fact] = []
        self._times: dict = {}
        self.fact(self.id, "DERIVED_FROM", self.acquisition, "Product", "Acquisition")

    def fail(self, reason: str) -> None:
        raise self.error(self.where, reason)

    def fact(self, s: str, p: str, o: str, subject_type: Optional[str] = None, object_type: Optional[str] = None,
             chunk: Optional[str] = None) -> "SceneBuilder":
        """Add any fact. The ontology checks it on ingest."""
        self.facts.append((s, p, o, subject_type, object_type, chunk if chunk is not None else self.chunk))
        return self

    def _name(self, value: Any, what: str) -> str:
        if not isinstance(value, str) or not value.strip():
            self.fail(f"{what} must be a non-empty string, got {value!r}")
        return value

    def _vocab(self, value: Any, allowed: Iterable[str], what: str) -> str:
        allowed = tuple(allowed)
        if not isinstance(value, str) or value not in allowed:
            self.fail(f"{what} {value!r} has no juSAR class; known: {sorted(allowed)}")
        return value

    def platform(self, name: Any, mission: Optional[Any] = None, chunk: Optional[str] = None) -> "SceneBuilder":
        """ACQUIRED_BY the platform, and the platform PART_OF its mission. A mission named like the platform is skipped.

        Names are lower-cased ("Umbra-07" -> "umbra-07"), so every reader and the text prompts name a platform alike.
        """
        name = platform_name(self._name(name, "platform"))
        self.fact(self.acquisition, "ACQUIRED_BY", name, object_type="Platform", chunk=chunk)
        if mission is not None:
            mission = platform_name(self._name(mission, "mission"))
            if mission != name:
                self.fact(name, "PART_OF", mission, object_type="Mission", chunk=chunk)
        return self

    def mode(self, value: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """IN_MODE the mode class, named by the class: "spotlight" and "SPOTLIGHT" give Spotlight (see MODE_ALIASES)."""
        try:
            cls = mode_class(value)
        except MappingError as exc:
            self.fail(str(exc))
        return self.fact(self.acquisition, "IN_MODE", cls, object_type=cls, chunk=chunk)

    def band(self, letter: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """IN_BAND "<letter>-band", e.g. band("C") -> C-band (CBand)."""
        self._vocab(letter, BANDS, "band")
        return self.fact(self.acquisition, "IN_BAND", f"{letter}-band", object_type=band_class(letter), chunk=chunk)

    def band_from_frequency(self, ghz: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """The band of a centre frequency in GHz, e.g. 5.405 -> C-band."""
        if not isinstance(ghz, (int, float)) or isinstance(ghz, bool):
            self.fail(f"frequency must be a number in GHz, got {ghz!r}")
        try:
            letter = band_for_frequency(float(ghz))
        except MappingError as exc:
            self.fail(str(exc))
        return self.band(letter, chunk)

    def polarizations(self, values: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        if not isinstance(values, (list, tuple)) or not all(isinstance(v, str) for v in values):
            self.fail(f"polarizations must be a list of strings, got {values!r}")
        if len(set(values)) != len(values):
            self.fail(f"polarizations must not repeat values, got {list(values)!r}")
        for v in values:
            self.fact(self.acquisition, "HAS_POLARIZATION", v, object_type=self._vocab(v, POLARIZATIONS,
                                                                                     "polarization"), chunk=chunk)
        return self

    def product_type(self, value: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        cls = self._vocab(value, METADATA_PRODUCT_TYPES, "product type")
        return self.fact(self.id, "HAS_PRODUCT_TYPE", value, object_type=cls, chunk=chunk)

    def orbit_state(self, value: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """HAS_ORBIT_STATE "ascending", "descending", "geostationary" or "crossing" (any letter case)."""
        if not isinstance(value, str) or value.lower() not in _ORBIT_STATES:
            self.fail(f"orbit state {value!r} has no juSAR class; known: {sorted(_ORBIT_STATES)}")
        state = value.lower()
        return self.fact(self.acquisition, "HAS_ORBIT_STATE", state, object_type=_ORBIT_STATES[state], chunk=chunk)

    def track(self, owner: Any, relative_orbit: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """ON_TRACK "<owner>/track/<relative orbit>". owner: the mission (constellation), or the platform."""
        owner = platform_name(self._name(owner, "track owner (mission or platform)"))
        if not _whole(relative_orbit):
            self.fail(f"relative orbit must be a whole number >= 0, got {relative_orbit!r}")
        return self.fact(self.acquisition, "ON_TRACK", f"{owner}/track/{relative_orbit}", object_type="Track",
                         chunk=chunk)

    def orbit(self, platform: Any, absolute_orbit: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """ON_ORBIT "<platform>/orbit/<absolute orbit>"."""
        platform = platform_name(self._name(platform, "orbit platform"))
        if not _whole(absolute_orbit):
            self.fail(f"absolute orbit must be a whole number >= 0, got {absolute_orbit!r}")
        return self.fact(self.acquisition, "ON_ORBIT", f"{platform}/orbit/{absolute_orbit}", object_type="Orbit",
                         chunk=chunk)

    def _time(self, relation: str, value: Any, field: str, chunk: Optional[str]) -> "SceneBuilder":
        instant = utc_instant(value, self.where, field, self.error)
        self._times[relation] = (value, field)
        return self.fact(self.acquisition, relation, instant, object_type="Instant", chunk=chunk)

    def acquired_at(self, value: Any, field: str = "datetime", chunk: Optional[str] = None) -> "SceneBuilder":
        """ACQUIRED_AT an RFC 3339 time with an offset, stored in UTC. field: names the value in errors."""
        return self._time("ACQUIRED_AT", value, field, chunk)

    def starts_at(self, value: Any, field: str = "start_datetime", chunk: Optional[str] = None) -> "SceneBuilder":
        return self._time("STARTS_AT", value, field, chunk)

    def ends_at(self, value: Any, field: str = "end_datetime", chunk: Optional[str] = None) -> "SceneBuilder":
        return self._time("ENDS_AT", value, field, chunk)

    def value(self, parameter: str, value: Any, unit: Optional[str] = None, field: Optional[str] = None,
              on: str = "acquisition", chunk: Optional[str] = None) -> "SceneBuilder":
        """A numeric parameter, e.g. value("incidence_angle", 38.9, "deg") or value("center_frequency", 5.405, "GHz").

        Stored as a Quantity in the parameter's canonical unit (see jusar.quantities). Metadata values must be
        numbers, not text. on: "acquisition" (default) or "product". field: names the value in errors.
        """
        if on not in ("acquisition", "product"):
            self.fail(f"on must be 'acquisition' or 'product', got {on!r}")
        label = field or parameter
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.fail(f"{label} must be a number, got {value!r}")
        try:
            relation, quantity = checked(parameter, value, unit)
        except QuantityError as exc:
            self.fail(f"{label}: {exc}")
        subject = self.acquisition if on == "acquisition" else self.id
        return self.fact(subject, relation, quantity.text, object_type=quantity.dimension, chunk=chunk)

    def footprint(self, geometry: Any, chunk: Optional[str] = None) -> "SceneBuilder":
        """COVERS <id>#footprint, which HAS_GEOMETRY the GeoJSON Polygon or MultiPolygon (WGS84)."""
        text = canonical_geometry(geometry, self.where, self.error)
        self.fact(self.acquisition, "COVERS", self.footprint_id, object_type="Footprint", chunk=chunk)
        return self.fact(self.footprint_id, "HAS_GEOMETRY", text, object_type="Geometry", chunk=chunk)

    def build(self) -> Scene:
        """The scene: (ID, facts). Checks that the start time is not after the end time."""
        if "STARTS_AT" in self._times and "ENDS_AT" in self._times:
            (start, sf), (end, ef) = self._times["STARTS_AT"], self._times["ENDS_AT"]
            if instant_key(start, self.where, sf, self.error) > instant_key(end, self.where, ef, self.error):
                self.fail(f"{sf} is after {ef}")
        return self.id, tuple(self.facts)
