"""LLM extraction from SAR text: papers, mission handbooks and event reports (FR-B5).

Runs Juuri's ingest() with SAR-tuned prompts. Juuri builds the extraction
prompt from the store's schema (the SAR ontology) and checks every triple
against it: triples that break the ontology are quarantined, not stored.

Juuri's ingest() takes no prompt, so the SAR rules reach the LLM through a
wrapper: SarPromptLLM inserts them into Juuri's extraction prompt, just
before its "Text:" section. The rules live in jusar/prompts/*.txt.
"""

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple, Union

from juuri import Quarantined, TripleStore

KINDS: Tuple[str, ...] = ("paper", "handbook", "report")

# Juuri's extraction prompt (juuri/prompts/extract.txt) starts with this line and has a "Text:" section.
JUURI_PROMPT_START = "You extract knowledge graph triples from text."
JUURI_TEXT_MARKER = "\nText:\n"


class ExtractPromptError(RuntimeError):
    """Juuri's extraction prompt does not have the shape juSAR inserts its SAR rules into."""


def load_prompt(name: str) -> str:
    """A juSAR prompt from jusar/prompts/<name>.txt."""
    return resources.files("jusar").joinpath("prompts", f"{name}.txt").read_text(encoding="utf-8")


def sar_rules(kind: Optional[str] = None) -> str:
    """The SAR rules for a document kind ("paper", "handbook", "report"), or the common rules only for None."""
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be None or one of {list(KINDS)}, got {kind!r}")
    rules = load_prompt("sar_extract").rstrip("\n")
    if kind is not None:
        rules += "\n" + load_prompt(f"sar_{kind}").rstrip("\n")
    return rules


def tune_prompt(prompt: str, rules: str) -> str:
    """Juuri's extraction prompt with `rules` inserted before its "Text:" section.

    Raises ExtractPromptError if the prompt is not Juuri's extraction prompt,
    so a change in Juuri can never send an untuned prompt unnoticed.
    """
    if not prompt.startswith(JUURI_PROMPT_START):
        raise ExtractPromptError("not Juuri's extraction prompt: it does not start with "
                                 f"{JUURI_PROMPT_START!r}; juSAR's SAR rules cannot be added")
    head, marker, text = prompt.partition(JUURI_TEXT_MARKER)
    if not marker:
        raise ExtractPromptError("Juuri's extraction prompt has no 'Text:' section; "
                                 "juSAR's SAR rules cannot be added")
    return f"{head.rstrip()}\n{rules}\n{marker}{text}"


class SarPromptLLM:
    """Wraps an LLM backend (any object with complete(), and optionally complete_json()) for SAR extraction.

    Every prompt passing through gets the SAR rules. Use it only for
    extraction (ingest); other Juuri prompts (ask, summaries) are rejected.
    """

    def __init__(self, llm: Any, kind: Optional[str] = None) -> None:
        if not callable(getattr(llm, "complete", None)):
            raise TypeError("llm must have a complete(prompt) method")
        self.llm, self.kind, self.rules = llm, kind, sar_rules(kind)

    def complete(self, prompt: str) -> str:
        return self.llm.complete(tune_prompt(prompt, self.rules))


class _SarPromptJsonLLM(SarPromptLLM):
    def complete_json(self, prompt: str, schema: Dict[str, Any]) -> str:
        return self.llm.complete_json(tune_prompt(prompt, self.rules), schema)


def sar_llm(llm: Any, kind: Optional[str] = None) -> SarPromptLLM:
    """The SAR prompt wrapper for `llm`. It has complete_json() exactly when `llm` does,
    so Juuri's constrained (JSON Schema) output still works."""
    if callable(getattr(llm, "complete_json", None)):
        return _SarPromptJsonLLM(llm, kind)
    return SarPromptLLM(llm, kind)


@dataclass(frozen=True)
class TextIngest:
    """What ingest_text() did.

    sources: the document names ingested.
    stored: distinct triples stored (Juuri's ingest() count).
    quarantined: the documents' triples held for review because they break
        the ontology, each with its kind and reason (juuri.Quarantined).
    """

    sources: Tuple[str, ...]
    stored: int
    quarantined: Tuple[Quarantined, ...]


DocsLike = Union[Mapping[str, str], str, Path, Sequence[Union[str, Path]]]


def _docs(docs: DocsLike) -> Dict[str, str]:
    if isinstance(docs, Mapping):
        out = dict(docs)
        for name, text in out.items():
            if not isinstance(name, str) or not name or not isinstance(text, str):
                raise ValueError("docs must map non-empty document names to text")
        return out
    paths = [docs] if isinstance(docs, (str, Path)) else list(docs)
    out = {}
    for p in paths:
        path = Path(p)
        if not path.is_file():
            raise FileNotFoundError(f"{path}: no such text file (pass {{name: text}} to ingest text directly)")
        out[str(path)] = path.read_text(encoding="utf-8")
    return out


def ingest_text(kg: TripleStore, docs: DocsLike, llm: Any, kind: Optional[str] = None, **ingest_args: Any) -> TextIngest:
    """Extract facts from SAR text with an LLM and SAR-tuned prompts, checked against the SAR ontology.

    docs: {name: text}, or a text file path, or a list of paths (each named by its path).
    llm: any backend with complete(prompt), and optionally complete_json(prompt, schema), e.g. juuri.OllamaLLM.
    kind: "paper", "handbook" or "report" adds rules for that kind of document.
    ingest_args: passed to Juuri's TripleStore.ingest(), e.g. max_chars, min_confidence,
        replace, embedder, link, on_violation.

    Each fact's provenance is Juuri's: source = the document name, chunk_id =
    "<name>#<chunk>", confidence = the LLM's. Re-ingesting a document replaces
    its facts (Juuri's replace=True default).
    """
    if kg.schema is None or "sar" not in kg.schema.modules:
        raise ValueError("the store has no SAR schema; create it with jusar.sar_schema()")
    texts = _docs(docs)
    if not texts:
        raise ValueError("no documents to ingest")
    stored = kg.ingest(texts, sar_llm(llm, kind), **ingest_args)
    held = {item.id: item for name in texts for item in kg.quarantined(source=name)}
    return TextIngest(tuple(texts), stored, tuple(held[i] for i in sorted(held)))
