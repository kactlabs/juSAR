"""Cited context for SAR questions, with scene IDs and dates in the citations (FR-E1).

    text = js.context(kg, "Which Sentinel-1 scenes cover Toronto?", embedder, tokens=2000)

context() is Juuri's retrieve() followed by a to_context() laid out like
Juuri's own (FACTS:, then SOURCES: passages of cited text chunks), with one
change: the citation. Juuri cites a fact by its chunk_id, else its source, so a
STAC fact cites "<full file path>#<Item ID>" and a SAFE fact the path of
manifest.safe: no acquisition date, and a local path that uses up the token
budget. juSAR cites a fact a metadata reader added by its scene:

    S1A_IW_GRDH_1SDV_..._9F3C (2026-03-01T23:12:33.12Z)
    S1B_IW_GRDH_1SDV_..._ECC8 (2021-04-01T05:26:23.794457Z, manifest.safe)

that is, the scene ID, its UTC acquisition time (from jusar.times.times_of),
and the file name when it is not just the scene ID again. Facts from text keep
Juuri's "<document>#<chunk>", so their passages are still found. The full file
path stays in the provenance (jusar.source_file()); it is never put in a prompt.
"""

from pathlib import PurePath
from typing import Any, Callable, Dict, List, Optional

from juuri import Provenance, TripleStore
from juuri.retrieve import Hits, _validity_note, estimate_tokens

from .readers.common import source_file
from .times import TimeError, times_of


class Citer:
    """Turns provenance records into citations, remembering each scene's time. One per store and query."""

    def __init__(self, kg: TripleStore) -> None:
        self.kg = kg
        self._when: Dict[str, Optional[str]] = {}

    def _scene_time(self, source: str) -> Optional[str]:
        if source not in self._when:
            when = None
            if self.kg.type_of(source) is not None:            # the source is an entity: a scene the readers made
                try:
                    spans = times_of(self.kg, source)
                except TimeError:
                    spans = []
                if spans:
                    first, last = spans[0].start_text, spans[-1].start_text
                    when = first if first == last else f"{first} to {last}"
            self._when[source] = when
        return self._when[source]

    def cite(self, record: Provenance) -> str:
        """The citation for one provenance record."""
        if record.inferred:
            # A reasoner's fact (FR-F3) names the reasoner, version and rule; Juuri's own rules carry no source.
            return f"inferred: {record.chunk_id}" if record.chunk_id else "inferred"
        source = record.source
        when = self._scene_time(source) if source else None
        if when is None:
            return record.chunk_id or source or "no source"
        details = [when]
        path = source_file(record)
        if path is not None:
            name = PurePath(path.replace("!/", "/")).name       # a file inside a zip: its own name
            if not name.startswith(source):
                details.append(name)
        return f"{source} ({', '.join(details)})"

    def refs(self, records, most: Optional[int] = None) -> List[str]:
        """The citations of a fact's records, each once, in record order.

        most: cite at most this many and add "+N more", so a fact that thousands of scenes state
        (sentinel-1a PART_OF sentinel-1) still fits a prompt. None cites all.
        """
        out: List[str] = []
        seen = set()
        extra = 0
        for record in records:
            ref = self.cite(record)
            if ref in seen:
                continue
            seen.add(ref)
            if most is None or len(out) < most:
                out.append(ref)
            else:
                extra += 1
        if extra:
            out.append(f"+{extra:,} more")
        return out or ["no source"]


def cite(kg: TripleStore, record: Provenance) -> str:
    """The citation for one provenance record: a scene's ID and acquisition time, or Juuri's chunk ID or source."""
    return Citer(kg).cite(record)


def to_context(kg: TripleStore, hits: Hits, tokens: int = 2000, passages: bool = True,
               count_tokens: Optional[Callable[[str], int]] = None, max_refs: Optional[int] = 3) -> str:
    """Cited prompt text for Juuri retrieve() hits, within `tokens`, with SAR citations.

    The same layout, order and budget rules as Juuri's Hits.to_context(): facts in rank order, each with
    its citations; facts that do not fit are dropped; then the text of cited chunks while budget remains.
    max_refs: citations per fact before "+N more" (None: all). Passages are added for every cited chunk.
    """
    if tokens < 1:
        raise ValueError("tokens must be positive")
    count = count_tokens or estimate_tokens
    citer = Citer(kg)
    header = "FACTS:"
    used = count(header)
    lines: List[str] = []
    chunks: List[str] = []
    for hit in hits.hits:
        refs = citer.refs(hit.provenance, max_refs)
        line = f"- {hit.triple[0]} {hit.triple[1]} {hit.triple[2]}{_validity_note(hit.provenance)} [{', '.join(refs)}]"
        cost = count(line)
        if used + cost > tokens:
            continue
        used += cost
        lines.append(line)
        for record in hit.provenance:
            if record.chunk_id and record.chunk_id in hits.chunks and record.chunk_id not in chunks:
                chunks.append(record.chunk_id)
    if not lines:
        return ""
    parts = [header, *lines]
    if passages:
        sources_header = "SOURCES:"
        cost = count(sources_header)
        extra: List[str] = []
        for chunk in chunks:
            line = f"[{chunk}] {hits.chunks[chunk]}"
            line_cost = count(line)
            if used + cost + line_cost > tokens:
                continue
            cost += line_cost
            extra.append(line)
        if extra:
            parts += ["", sources_header, *extra]
    return "\n".join(parts)


def context(kg: TripleStore, question: str, embedder: Any, tokens: int = 2000, passages: bool = True,
            count_tokens: Optional[Callable[[str], int]] = None, max_refs: Optional[int] = 3,
            **retrieve_args: Any) -> str:
    """Cited context for any SAR question: Juuri's kg.retrieve(question, embedder, ...) and to_context().

    Call kg.embed(embedder) first, as for Juuri's retrieve(). retrieve_args go to retrieve(), e.g. seeds, hops,
    expand, classes, weights, as_of.
    """
    hits = kg.retrieve(question, embedder, **retrieve_args)
    return to_context(kg, hits, tokens, passages, count_tokens, max_refs)
