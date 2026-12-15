"""The SAR gold question set and retrieval benchmark (FR-E4).

    result = jusar.bench.run(jusar.OllamaEmbedder("nomic-embed-text"))
    print(result.summary())

or from a shell:

    python -m jusar.bench --model nomic-embed-text

The corpus (corpus/) is real metadata: Capella, ICEYE and Umbra STAC Items,
NISAR UMM-G granules and a Sentinel-1 SAFE product (corpus/sources.json lists
the providers, licences and attribution). gold.json holds the questions, each
with the facts a good retrieval returns for it, in Juuri's evaluate() case
format plus an id and a category. Every gold fact is a fact the readers state
for the corpus, so a miss is retrieval's, not ingest's.

run() builds a store from the corpus, embeds it, and scores retrieval with
Juuri's TripleStore.evaluate(): hit rate, coverage, precision, MRR and context
coverage. It adds the context coverage with juSAR's citations (jusar.to_context),
which are shorter than Juuri's file paths, and a breakdown by category.

TrigramEmbedder is a character-trigram baseline with no language model. It
shows what matching the words of the question alone retrieves; use a real
embedding model for numbers that mean something.
"""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import juuri as jr
from juuri import Evaluation, TripleStore
from juuri.retrieve import estimate_tokens

from ..context import to_context
from ..ontology.releases import sar_schema
from ..readers.nisar import ingest_nisar
from ..readers.safe import ingest_safe
from ..readers.stac import ingest_stac

HERE = Path(__file__).parent
CORPUS = HERE / "corpus"
GOLD = HERE / "gold.json"
TIMESTAMP = "2026-01-01T00:00:00Z"          # fixed provenance time, so the corpus graph is deterministic (NFR-5)
RETRIEVE_ARGS = ("seeds", "hops", "expand", "direction", "min_score")


def load_corpus(kg: TripleStore) -> Dict[str, int]:
    """Ingest the corpus into `kg` (a store made with jusar.sar_schema()). Returns scenes per folder."""
    counts = {}
    for folder in ("capella", "iceye", "umbra"):
        counts[folder] = len(ingest_stac(kg, CORPUS / folder, timestamp=TIMESTAMP).items)
    counts["nisar"] = len(ingest_nisar(kg, CORPUS / "nisar", timestamp=TIMESTAMP).scenes)
    counts["safe"] = len(ingest_safe(kg, CORPUS / "safe", timestamp=TIMESTAMP).products)
    return counts


def corpus_store() -> TripleStore:
    """A new store with the corpus ingested."""
    kg = jr.TripleStore(schema=sar_schema())
    load_corpus(kg)
    return kg


def gold(categories: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """The gold cases: {"id", "category", "question", "triples"}, optionally only some categories."""
    cases = json.loads(GOLD.read_text(encoding="utf-8"))["cases"]
    if categories is not None:
        unknown = set(categories) - {c["category"] for c in cases}
        if unknown:
            raise ValueError(f"unknown categories {sorted(unknown)}; known: {sorted({c['category'] for c in cases})}")
        cases = [c for c in cases if c["category"] in categories]
    return cases


def juuri_cases(cases: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The cases in Juuri's evaluate() format (question and triples only)."""
    return [{"question": c["question"], "triples": c["triples"]} for c in cases]


class TrigramEmbedder:
    """A no-model baseline: hashed character trigrams, 256 dimensions, unit length. Deterministic."""

    dimensions = 256

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dimensions
            padded = f"  {text.lower()} "
            for i in range(len(padded) - 2):
                vec[int(hashlib.md5(padded[i:i + 3].encode()).hexdigest(), 16) % self.dimensions] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


class _Cached:
    """Embeds each question once, though both Juuri's evaluate() and the juSAR context check retrieve it."""

    def __init__(self, embedder: Any) -> None:
        self.embedder, self.cache = embedder, {}

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        todo = [t for t in dict.fromkeys(texts) if t not in self.cache]
        if todo:
            for text, vec in zip(todo, self.embedder.embed(todo)):
                self.cache[text] = list(vec)
        return [self.cache[t] for t in texts]


def _in_context(context: str, triple: Sequence[str]) -> bool:
    """A context line "- subject PREDICATE object [...]" states the triple (case and spacing ignored)."""
    norm = lambda s: " ".join(s.split()).casefold()                     # noqa: E731
    want = (norm(triple[0]), norm(triple[2]))
    for line in context.splitlines():
        if line.startswith("- "):
            subject, sep, obj = line[2:].rsplit(" [", 1)[0].split(" (valid ", 1)[0].partition(f" {triple[1]} ")
            if sep and (norm(subject), norm(obj)) == want:
                return True
    return False


@dataclass
class Benchmark:
    """The result of run().

    evaluation: Juuri's Evaluation over every case. cases: the gold cases, in the same order as its results.
    sar_context_coverage: per case, the share of gold facts in juSAR's to_context() at the same token budget.
    """

    evaluation: Evaluation
    cases: List[Dict[str, Any]]
    sar_context_coverage: List[float]
    tokens: int

    def by_category(self) -> Dict[str, Evaluation]:
        """Juuri Evaluations of each category's cases."""
        out: Dict[str, Evaluation] = {}
        for case, result in zip(self.cases, self.evaluation.results):
            out.setdefault(case["category"], Evaluation(self.evaluation.params)).results.append(result)
        return out

    def sar_context_by_category(self) -> Dict[str, float]:
        totals: Dict[str, List[float]] = {}
        for case, value in zip(self.cases, self.sar_context_coverage):
            totals.setdefault(case["category"], []).append(value)
        return {k: sum(v) / len(v) for k, v in totals.items()}

    @property
    def mean_sar_context_coverage(self) -> float:
        return sum(self.sar_context_coverage) / len(self.sar_context_coverage)

    def summary(self) -> str:
        """Juuri's summary, juSAR's context coverage, and a table by category."""
        lines = [self.evaluation.summary(),
                 f"  context coverage, juSAR citations {self.mean_sar_context_coverage:.2f}  ({self.tokens} tokens)",
                 "",
                 f"  {'category':<14}{'cases':>6}{'hit':>7}{'cov':>7}{'MRR':>7}{'ctx':>7}{'ctx jS':>8}"]
        sar = self.sar_context_by_category()
        for name, ev in sorted(self.by_category().items()):
            lines.append(f"  {name:<14}{len(ev.results):>6}{ev.hit_rate:>7.2f}{ev.coverage:>7.2f}{ev.mrr:>7.2f}"
                         f"{ev.context_coverage:>7.2f}{sar[name]:>8.2f}")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        """Every metric, overall, per category and per case, as plain JSON-ready data."""
        ev = self.evaluation

        def metrics(e: Evaluation) -> Dict[str, float]:
            return {"cases": len(e.results), "hit_rate": e.hit_rate, "coverage": e.coverage, "precision": e.precision,
                    "mrr": e.mrr, "context_coverage": e.context_coverage, "avg_hits": e.avg_hits,
                    "avg_context_tokens": e.avg_context_tokens}

        return {"params": dict(ev.params), "tokens": self.tokens,
                "overall": {**metrics(ev), "sar_context_coverage": self.mean_sar_context_coverage, "missing": ev.missing},
                "by_category": {k: {**metrics(e), "sar_context_coverage": self.sar_context_by_category()[k]}
                                for k, e in sorted(self.by_category().items())},
                "cases": [{"id": c["id"], "category": c["category"], "hit": r.hit, "coverage": r.coverage,
                           "reciprocal_rank": r.reciprocal_rank, "context_coverage": r.context_coverage,
                           "sar_context_coverage": s}
                          for c, r, s in zip(self.cases, ev.results, self.sar_context_coverage)]}


def run(embedder: Any, tokens: int = 2000, categories: Optional[Sequence[str]] = None,
        kg: Optional[TripleStore] = None, **retrieve_args: Any) -> Benchmark:
    """Score retrieval on the gold set with Juuri's evaluate().

    embedder: any object with embed(texts) -> vectors, e.g. jusar.OllamaEmbedder("nomic-embed-text").
    kg: a store with the corpus loaded (default: a new one); it is embedded if it has no vectors yet.
    retrieve_args: seeds, hops, expand, direction, min_score, passed to retrieve().
    """
    bad = set(retrieve_args) - set(RETRIEVE_ARGS)
    if bad:
        raise ValueError(f"unknown retrieve arguments {sorted(bad)}; use {list(RETRIEVE_ARGS)}")
    cached = _Cached(embedder)
    kg = kg if kg is not None else corpus_store()
    kg.embed(cached)
    cases = gold(categories)
    evaluation = kg.evaluate(cached, juuri_cases(cases), tokens=tokens, **retrieve_args)
    sar = []
    for case in cases:
        hits = kg.retrieve(case["question"], cached, **retrieve_args)
        context = to_context(kg, hits, tokens=tokens, passages=False, count_tokens=estimate_tokens)
        sar.append(sum(_in_context(context, t) for t in case["triples"]) / len(case["triples"]))
    return Benchmark(evaluation, cases, sar, tokens)


__all__ = ["CORPUS", "GOLD", "Benchmark", "TrigramEmbedder", "corpus_store", "gold", "juuri_cases", "load_corpus",
           "run"]
