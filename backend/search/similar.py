"""More like this: find games that read like a given game.

The game's own text is turned into a weighted query.  Each word is weighted by tf x idf (frequent in
this game, rare in the catalogue), the strongest few words are kept, and every other game is scored
with BM25 on those words, each multiplied by its weight.  Games that share genres with the starting
game get a bonus of up to +50%.  Unlike a normal search this is an OR over the words, so a game
does not need to contain all of them.
"""

from __future__ import annotations

import heapq
from collections import Counter
from typing import Callable

from backend.search.bm25 import BM25, idf
from backend.tokenizer.tokenizer import STOPWORDS

WORDS_USED = 12          # the strongest words of the game that become the query
MAX_DOC_FREQ = 0.05      # ignore words found in more than 5% of all games (too common to tell games apart)
GENRE_BONUS = 0.5        # shared genres raise a score by at most this much


def key_words(ranker: BM25, tokens: list[str], count: int = WORDS_USED) -> list[tuple[str, float]]:
    """The most telling words of a game with weights between 0 and 1."""
    counts = Counter(token for token in tokens if token not in STOPWORDS and len(token) > 2)
    weighted = []
    for word, tf in counts.items():
        doc_freq = len(ranker.get_postings(word))
        if 0 < doc_freq <= max(MAX_DOC_FREQ * ranker.N, 50):
            weighted.append((word, tf * idf(ranker.N, doc_freq)))
    weighted = heapq.nlargest(count, weighted, key=lambda pair: (pair[1], pair[0]))
    if not weighted:
        return []
    top = weighted[0][1]
    return [(word, value / top) for word, value in weighted]


def genre_bonus(own: frozenset[str], other: frozenset[str]) -> float:
    """1 + GENRE_BONUS x (shared genres / all genres of the two games)."""
    union = own | other
    return 1.0 + GENRE_BONUS * (len(own & other) / len(union)) if union else 1.0


def games_like(
    ranker: BM25,
    words: list[tuple[str, float]],
    exclude_doc: int,
    top_k: int,
    bonus: Callable[[int], float] | None = None,
) -> list[tuple[int, float]]:
    """Rank other games by how many of the given weighted words they share (BM25 scoring),
    skipping the game itself; `bonus` can multiply a game's score (we use shared genres)."""
    scores: dict[int, float] = {}
    for word, weight in words:
        postings = ranker.get_postings(word)
        term_weight = idf(ranker.N, len(postings))
        for doc_id, tf in postings:
            if doc_id != exclude_doc:
                scores[doc_id] = scores.get(doc_id, 0.0) + weight * ranker.term_score(tf, doc_id, term_weight)
    if bonus is not None:
        scores = {doc_id: score * bonus(doc_id) for doc_id, score in scores.items()}
    return heapq.nlargest(top_k, scores.items(), key=lambda pair: (pair[1], -pair[0]))
