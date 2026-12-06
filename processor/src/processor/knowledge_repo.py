"""Knowledge repository (RAG) for course content generation.

Treats the supplied learning materials (KADs, project briefs, marking guides)
AND the operator-provided URLs (scraped in depth) as a single searchable
corpus. Content generation retrieves the relevant chunks for a session instead
of writing from a truncated digest — this is what gives context-specific detail
and lets the structure be modified when the materials carry information the LAP
doesn't.

Design constraints:
  * No external services. In-memory index, optionally persisted to a JSON file
    so a long job can resume retrieval after a re-plan.
  * Retrieval is lexical (token overlap / BM25-lite) — deterministic, fast, no
    embedding model needed. Good enough for "which KAD section + which URL
    chunk covers this session's topic".
  * Every chunk keeps provenance (source filename or URL + heading) so the
    generated page can cite it and the validator can confirm grounding.
"""
from __future__ import annotations

import math
import re
import html
from dataclasses import dataclass, field
from typing import Iterable

from .models import SourceDoc


@dataclass
class Chunk:
    text: str
    source: str            # filename or URL
    heading: str = ""
    kind: str = "doc"      # "doc" | "url"
    unit: str = ""         # unit code the chunk relates to, if known
    index: int = 0


@dataclass
class ScoredChunk:
    chunk: Chunk
    score: float
    matched_terms: list[str] = field(default_factory=list)


_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "will", "shall", "have", "has", "had", "you", "your", "may", "must", "can",
    "should", "would", "could", "into", "over", "under", "each", "any", "all",
    "not", "but", "its", "their", "they", "them", "then", "than", "when", "what",
    "how", "why", "where", "who", "whom", "which", "while", "during", "after",
    "before", "between", "against", "through", "out", "off", "up", "down",
}


def _tokenize(text: str) -> list[str]:
    out = []
    for tok in _TOKEN_RE.findall((text or "").lower()):
        if tok not in _STOPWORDS and not tok.isdigit():
            out.append(tok)
    return out


def _chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Split long text into reading-order chunks with a little overlap."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    # Prefer splitting on paragraph boundaries.
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paragraphs:
        if len(buf) + len(p) + 2 > max_chars and buf:
            chunks.append(buf.strip())
            buf = buf[-overlap:] + "\n\n" + p if overlap else p
        else:
            buf = (buf + "\n\n" + p).strip() if buf else p
    if buf.strip():
        chunks.append(buf.strip())
    # Hard-split any chunk that's still too big (one giant paragraph).
    final: list[str] = []
    for c in chunks:
        while len(c) > max_chars:
            final.append(c[:max_chars])
            c = c[max_chars - overlap:]
        if c.strip():
            final.append(c.strip())
    return final


class KnowledgeRepo:
    """A lexical retrieval index over course materials + scraped URLs."""

    def __init__(self, name: str = "course") -> None:
        self.name = name
        self.chunks: list[Chunk] = []
        self._term_freq: dict[str, list[int]] = {}   # term -> [chunk indices]
        self._doc_freq: dict[str, int] = {}          # term -> number of chunks containing it
        self._chunk_tokens: list[set[str]] = []
        self._n_docs = 0

    # -- Ingestion ---------------------------------------------------------

    def add_document(self, doc: SourceDoc, unit_hint: str = "") -> int:
        """Add all sections (+ tables) of a SourceDoc as chunks."""
        added = 0
        for s in doc.sections:
            text = s.text or ""
            for t in (s.tables or []):
                for row in t:
                    cells = [c for c in row if c]
                    if cells:
                        text += "\n" + " | ".join(cells)
            for chunk in _chunk_text(text):
                self._add(Chunk(
                    text=chunk,
                    source=doc.filename or doc.doc_id,
                    heading=s.heading or "",
                    kind="doc",
                    unit=unit_hint,
                    index=len(self.chunks),
                ))
                added += 1
        return added

    def add_text(self, text: str, source: str, heading: str = "", kind: str = "url", unit_hint: str = "") -> int:
        """Add free text (e.g. scraped URL content) as chunks."""
        added = 0
        for chunk in _chunk_text(text):
            self._add(Chunk(
                text=chunk,
                source=source,
                heading=heading,
                kind=kind,
                unit=unit_hint,
                index=len(self.chunks),
            ))
            added += 1
        return added

    def _add(self, chunk: Chunk) -> None:
        self.chunks.append(chunk)
        tokens = set(_tokenize(chunk.text + " " + chunk.heading))
        self._chunk_tokens.append(tokens)
        for term in tokens:
            self._term_freq.setdefault(term, []).append(chunk.index)
            self._doc_freq[term] = self._doc_freq.get(term, 0) + 1
        self._n_docs = len(self.chunks)

    # -- Retrieval ---------------------------------------------------------

    def search(self, query: str, top_k: int = 8, unit_filter: str = "") -> list[ScoredChunk]:
        """BM25-lite retrieval. `unit_filter` boosts chunks tagged with that unit."""
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        k1, b = 1.5, 0.75
        avgdl = max(1, sum(len(t) for t in self._chunk_tokens) / max(1, self._n_docs))
        scores: dict[int, float] = {}
        matched: dict[int, set[str]] = {i: set() for i in range(self._n_docs)}
        for term in set(q_tokens):
            postings = self._term_freq.get(term)
            if not postings:
                continue
            idf = math.log(1 + (self._n_docs - self._doc_freq.get(term, 0) + 0.5) /
                           (self._doc_freq.get(term, 0) + 0.5))
            for ci in postings:
                # `_chunk_tokens[ci]` is a set, so presence is binary (tf=2 here).
                tf = 2 if term in self._chunk_tokens[ci] else 0
                dl = max(1, len(self._chunk_tokens[ci]))
                score = idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avgdl))
                scores[ci] = scores.get(ci, 0.0) + score
                matched[ci].add(term)
        if unit_filter:
            uf = unit_filter.lower()
            for i, ch in enumerate(self.chunks):
                if ch.unit and uf in ch.unit.lower():
                    scores[i] = scores.get(i, 0.0) + 2.0   # strong boost for matching unit
                    matched[i].add(f"[unit:{ch.unit}]")
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        out: list[ScoredChunk] = []
        for ci, sc in ranked[:top_k]:
            out.append(ScoredChunk(chunk=self.chunks[ci], score=sc, matched_terms=sorted(matched[ci])))
        return out

    def context_block(self, query: str, top_k: int = 8, unit_filter: str = "") -> str:
        """Render the top chunks as a CONTEXT block for the content prompt."""
        results = self.search(query, top_k=top_k, unit_filter=unit_filter)
        if not results:
            return "NO MATCHING CONTEXT (rely on the assigned source sections + LAP skeleton).\n"
        parts = [f"RETRIEVED CONTEXT (from the knowledge repository — {len(results)} most relevant chunks):"]
        for i, r in enumerate(results, 1):
            src = r.chunk.source
            head = f" [{r.chunk.heading}]" if r.chunk.heading else ""
            kind = f" ({r.chunk.kind})" if r.chunk.kind != "doc" else ""
            parts.append(f"\n--- Context {i} — {src}{head}{kind} ---")
            parts.append(r.chunk.text[:900])
        parts.append("\nUse ONLY facts present in this retrieved context + the assigned source sections. Cite the source where you use a specific fact.")
        return "\n".join(parts) + "\n\n"

    # -- Persistence -------------------------------------------------------

    def stats(self) -> dict:
        kinds: dict[str, int] = {}
        for c in self.chunks:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        return {
            "name": self.name,
            "chunks": len(self.chunks),
            "kinds": kinds,
            "sources": sorted({c.source for c in self.chunks}),
        }


def build_repo(
    docs: list[SourceDoc],
    unit_by_doc: dict[str, str] | None = None,
    name: str = "course",
) -> KnowledgeRepo:
    """Ingest all provided learning materials into a KnowledgeRepo.

    `unit_by_doc` maps a filename -> unit code so chunks can be tagged for
    unit-aware retrieval.
    """
    repo = KnowledgeRepo(name=name)
    unit_by_doc = unit_by_doc or {}
    for d in docs:
        repo.add_document(d, unit_hint=unit_by_doc.get(d.filename, ""))
    return repo
