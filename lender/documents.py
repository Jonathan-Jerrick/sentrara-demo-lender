"""The lender's policy documents and a plain keyword ranking over their passages.

Simple on purpose: a few documents, scored by how often the question's words
appear (rarer words weigh more). The top passages go into the system message,
for the model to answer from, and the same text to Sentrara as
`sentrara.context`, which its groundedness check and answer cache key on
and which it never forwards. They are shown under the answer as its sources.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent / "documents"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "my",
        "of",
        "on",
        "or",
        "our",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "you",
        "your",
        "me",
        "am",
        "any",
        "after",
        "before",
        "about",
        "after",
    ]
)


@dataclass(frozen=True, slots=True)
class Passage:
    id: str
    title: str
    text: str


def _words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1]


@lru_cache
def passages() -> tuple[Passage, ...]:
    out: list[Passage] = []
    for path in sorted(FOLDER.glob("*.md")):
        lines = path.read_text().strip().split("\n")
        title = lines[0].lstrip("# ").strip()
        paragraphs = [p.strip() for p in "\n".join(lines[1:]).split("\n\n") if p.strip()]
        out.extend(Passage(f"{path.stem}#{n}", title, p) for n, p in enumerate(paragraphs, 1))
    return tuple(out)


@lru_cache
def _index() -> tuple[list[Counter[str]], dict[str, float]]:
    counts = [Counter(_words(f"{p.title} {p.text}")) for p in passages()]
    df: Counter[str] = Counter(word for c in counts for word in c)
    total = len(counts)
    idf = {word: math.log(1 + total / n) for word, n in df.items()}
    return counts, idf


def search(question: str, limit: int = 3) -> list[Passage]:
    counts, idf = _index()
    asked = set(_words(question))
    scored = [
        (sum(c[w] * idf.get(w, 0.0) for w in asked) / math.sqrt(1 + sum(c.values())), i)
        for i, c in enumerate(counts)
    ]
    best = sorted((s for s in scored if s[0] > 0), reverse=True)[:limit]
    return [passages()[i] for _, i in best]
