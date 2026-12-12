"""Search with the -word and OR operators, scored with the same BM25 as a normal search.

A game matches when it contains every required word, at least one word of every OR group,
and none of the excluded words.  Its score is the sum of the BM25 scores of the query words
it contains, so the numbers in the "Why this result?" panel add up as usual.
"""

from __future__ import annotations

from typing import Callable

from backend.search.bm25 import BM25, idf


def search_with_operators(
    ranker: BM25,
    required: list[str],
    groups: list[list[str]],
    excluded: list[str],
    candidate_filter: Callable[[int], bool] | None = None,
) -> list[tuple[int, float]]:
    """All matching games as [(doc_id, score)], best first."""
    postings = {word: ranker.get_postings(word) for word in dict.fromkeys(required + [w for g in groups for w in g])}

    # One set of games per requirement: a single word, or the union of an OR group.
    requirements: list[set[int]] = [{doc for doc, _ in postings[word]} for word in required]
    requirements += [{doc for word in group for doc, _ in postings[word]} for group in groups]
    if not requirements or any(not docs for docs in requirements):
        return []

    requirements.sort(key=len)  # intersect from the smallest set
    allowed = set(requirements[0])
    for docs in requirements[1:]:
        allowed &= docs
        if not allowed:
            return []

    for word in excluded:
        allowed -= {doc for doc, _ in ranker.get_postings(word)}
    if candidate_filter is not None:
        allowed = {doc for doc in allowed if candidate_filter(doc)}
    if not allowed:
        return []

    scores: dict[int, float] = {}
    for word, plist in postings.items():
        weight = idf(ranker.N, len(plist))
        for doc_id, tf in plist:
            if doc_id in allowed:
                scores[doc_id] = scores.get(doc_id, 0.0) + ranker.term_score(tf, doc_id, weight)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
