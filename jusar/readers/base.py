"""The reader interface (FR-B6): a new metadata format is one Reader subclass.

A reader says how to find its units (one unit becomes one scene) and how to
parse a unit into facts. Reader.ingest() does the rest, the same way for
every format: invalid units raise or are skipped, duplicate scene IDs are
rejected, the store's schema is checked, every fact is dry-run against the
store before anything changes, and re-ingested scenes replace their old facts.

    @register
    class VendorReader(Reader):
        name = "vendor"
        error = VendorError

        def units(self, inputs, ignored):
            for path in sorted(Path(inputs).glob("*.json")):
                yield Unit(json.loads(path.read_text()), where=str(path), file=str(path))

        def parse(self, unit):
            meta = unit.data
            scene = SceneBuilder(meta["id"], self.error, unit.where, chunk=unit.file)
            scene.platform(meta["satellite"], mission=meta["constellation"])
            scene.mode(meta["mode"])
            return scene.build()

    report = VendorReader().ingest(kg, "deliveries/")   # or jusar.readers.ingest(kg, "deliveries/", "vendor")

SceneBuilder (jusar.readers.scene) makes the standard entities and facts, so
every reader gives scenes the same shape.
"""

from dataclasses import dataclass
from typing import Any, ClassVar, Dict, Iterable, List, Optional, Sequence, Tuple, Type, Union

from juuri import TripleStore

from .common import ReaderError, Scene, add_scenes, check_on_error, check_schema, plan


@dataclass(frozen=True)
class Unit:
    """One thing a reader turns into one scene, e.g. one STAC Item or one SAFE product.

    data: whatever parse() needs.
    where: names the unit in errors (a file, "<file>#<id>", or a label).
    file: the file the unit was read from, for provenance, or None (in-memory data).
    """

    data: Any
    where: str
    file: Optional[str] = None


@dataclass(frozen=True)
class Ingest:
    """What Reader.ingest() did.

    scenes: IDs of the scenes ingested, in ingest order.
    facts: facts added.
    skipped: (where, reason) for each unit left out with on_error="skip".
    ignored: inputs the reader passed over on purpose (e.g. STAC catalog files).
    """

    scenes: Tuple[str, ...]
    facts: int
    skipped: Tuple[Tuple[str, str], ...]
    ignored: Tuple[str, ...]


class Reader:
    """Base class for metadata readers. Subclasses set `name` and `error`, and implement units() and parse().

    name: the reader's registry name, e.g. "stac".
    error: the ReaderError subclass the reader raises.
    """

    name: ClassVar[str] = ""
    error: ClassVar[Type[ReaderError]] = ReaderError

    def units(self, inputs: Any, ignored: List[str]) -> Iterable[Unit]:
        """The units in `inputs` (paths, dicts, ...), in a deterministic order.

        Append to `ignored` what is passed over on purpose. Raise self.error
        for inputs that cannot be read at all; that stops the ingest.
        """
        raise NotImplementedError

    def parse(self, unit: Unit) -> Scene:
        """The scene of one unit: (scene ID, facts), usually SceneBuilder(...).build().

        Raise self.error for an invalid unit; with on_error="skip" it is left out. Never touch a store here.
        """
        raise NotImplementedError

    def release(self, units: Sequence[Unit]) -> None:
        """Free what units() opened (e.g. zip files). Called once parsing is over, also after an error."""

    def ingest(self, kg: TripleStore, inputs: Any, replace: bool = True, on_error: str = "raise",
               timestamp: Optional[str] = None) -> Ingest:
        """Ingest `inputs` into `kg`. No LLM is called.

        replace: a scene already in the store loses its earlier facts first (its source is the scene ID).
        on_error: "raise" stops before anything is added if any unit is invalid or
            would not fit the store; "skip" leaves those out and lists them in `skipped`.
        timestamp: the provenance timestamp for every fact (default: now, UTC).
        """
        check_on_error(on_error)
        ignored: List[str] = []
        units = list(self.units(inputs, ignored))
        scenes: List[Scene] = []
        skipped: List[Tuple[str, str]] = []
        seen: Dict[str, str] = {}
        try:
            for unit in units:
                try:
                    scene = self.parse(unit)
                    if scene[0] in seen:
                        raise self.error(unit.where, f"scene '{scene[0]}' appears twice (first in {seen[scene[0]]})")
                except ReaderError as exc:
                    if on_error == "raise":
                        raise
                    skipped.append((exc.where, exc.reason))
                    continue
                seen[scene[0]] = unit.where
                scenes.append(scene)
        finally:
            self.release(units)
        check_schema(kg, scenes, self.error)
        scenes, rejected = plan(kg, scenes, replace, on_error, self.error)
        skipped.extend(rejected)
        facts = add_scenes(kg, scenes, replace, timestamp)
        return Ingest(tuple(source for source, _ in scenes), facts, tuple(skipped), tuple(ignored))


READERS: Dict[str, Type[Reader]] = {}


def register(cls: Type[Reader]) -> Type[Reader]:
    """Add a Reader subclass to the registry under its `name`. Usable as a class decorator."""
    if not (isinstance(cls, type) and issubclass(cls, Reader)) or cls is Reader:
        raise TypeError(f"register() needs a Reader subclass, got {cls!r}")
    if not cls.name or not isinstance(cls.name, str):
        raise ValueError(f"{cls.__name__} needs a non-empty `name`")
    if not (isinstance(cls.error, type) and issubclass(cls.error, ReaderError)):
        raise TypeError(f"{cls.__name__}.error must be a ReaderError subclass")
    if cls.name in READERS and READERS[cls.name] is not cls:
        raise ValueError(f"a reader named '{cls.name}' is already registered: {READERS[cls.name].__name__}")
    READERS[cls.name] = cls
    return cls


def get(name: str) -> Type[Reader]:
    """The registered Reader class called `name`. Raises KeyError with the known names."""
    if name not in READERS:
        raise KeyError(f"no reader named '{name}'; registered: {sorted(READERS)}")
    return READERS[name]


def ingest(kg: TripleStore, inputs: Any, reader: Union[str, Reader], **options: Any) -> Ingest:
    """Ingest `inputs` with a reader given by registry name or as an instance. options go to Reader.ingest()."""
    instance = get(reader)() if isinstance(reader, str) else reader
    if not isinstance(instance, Reader):
        raise TypeError(f"reader must be a registered name or a Reader instance, got {reader!r}")
    return instance.ingest(kg, inputs, **options)
