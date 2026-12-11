"""Semantic search: find games that mean the same thing, not just spell the same word.

Every query word is replaced by a *group*: the word itself plus its closest
neighbours in GloVe space (cosine similarity, see glove.py).  A game matches when
it contains at least one word of every group, so "zombie shooter" also finds
games that say "undead" and "shooting".

Exact matches always come first.  This module only supplies the extra, "similar"
matches that are shown after them when a search has few exact results.  A similar
word counts for less than the word typed (its BM25 weight is multiplied by its
cosine similarity times SIMILAR_WEIGHT), so a near match never beats a real one.
"""

from __future__ import annotations

import heapq
from typing import Callable

from backend.search.bm25 import BM25, idf
from backend.tokenizer.tokenizer import STOPWORDS

SIMILAR_WEIGHT = 0.5      # a similar word is worth at most half a typed word
NEIGHBOURS_PER_WORD = 3   # GloVe neighbours added to each query word
MAX_GROUP_POSTINGS = 0.25  # ignore a similar word found in more than 25% of all games ...
MIN_GROUP_LIMIT = 100      # ... but always allow words found in up to 100 games (tiny catalogues)
FILL_BELOW = 20           # add similar matches only when there are fewer exact ones


def build_groups(terms: list[str], expander) -> list[dict[str, float]]:
    """One {word: weight} group per query word.  Common words such as 'and' stay as they are."""
    groups = []
    for term in dict.fromkeys(terms):
        group = {term: 1.0}
        if expander is not None and term not in STOPWORDS:
            for word, similarity in expander.neighbours(term, k=NEIGHBOURS_PER_WORD):
                group.setdefault(word, similarity * SIMILAR_WEIGHT)
        groups.append(group)
    return groups


def similar_matches(
    ranker: BM25,
    groups: list[dict[str, float]],
    exclude: set[int],
    top_k: int,
    candidate_filter: Callable[[int], bool] | None = None,
) -> list[tuple[int, float]]:
    """Games that match every group through at least one word, but not through the typed words alone."""
    per_group: list[dict[int, float]] = []
    for group in groups:
        scores: dict[int, float] = {}
        for word, weight in group.items():
            postings = ranker.get_postings(word)
            if not postings or (word_is_new(group, word) and len(postings) > max(MAX_GROUP_POSTINGS * ranker.N, MIN_GROUP_LIMIT)):
                continue
            term_weight = idf(ranker.N, len(postings)) * weight
            for doc_id, tf in postings:
                value = ranker.term_score(tf, doc_id, term_weight)
                if value > scores.get(doc_id, 0.0):  # the best word of the group counts
                    scores[doc_id] = value
        if not scores:
            return []
        per_group.append(scores)

    per_group.sort(key=len)  # intersect from the smallest group
    common = set(per_group[0])
    for scores in per_group[1:]:
        common &= scores.keys()
        if not common:
            return []
    totals = []
    for doc_id in common:
        if doc_id in exclude or (candidate_filter is not None and not candidate_filter(doc_id)):
            continue
        totals.append((doc_id, sum(scores[doc_id] for scores in per_group)))
    return heapq.nlargest(top_k, totals, key=lambda pair: (pair[1], -pair[0]))


def word_is_new(group: dict[str, float], word: str) -> bool:
    """True for a neighbour added by GloVe, False for the word the user typed (weight 1.0)."""
    return group[word] < 1.0
