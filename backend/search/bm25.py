"""
Own implementation of Okapi BM25 (no external ranking libraries).

    score(D, Q) = sum over q in Q of  IDF(q) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * |D| / avgdl))
    IDF(q)      = ln(1 + (N - df + 0.5) / (df + 0.5))        (never negative)

The scorer does NOT know how the index is stored. It only needs:
  * corpus stats (N, avgdl, per-document length)
  * a `get_postings(term)` callable returning [(doc_id, tf), ...]

Plug in your barrel loader as `get_postings`, so only the barrels a query needs
are read from disk.

IN PLAIN WORDS (handout: "ranking with our own BM25"):
  BM25 gives every (word, game) pair a score and a game's score is the sum over the query
  words. Three ideas sit inside the formula:
    1. IDF (rarity): a word found in few games is worth more than one found in most games.
    2. Saturation (k1 = 1.2): seeing a word 10 times is NOT 10x better than once; extra
       repeats help less and less.
    3. Length normalisation (b = 0.75): a long description contains words by luck, so its
       scores are shrunk; a short one is boosted. avgdl is the average game length.
  A "postings list" is the list of (doc_id, how many times the word appears) for one word.
"""
from __future__ import annotations

import heapq
import json
import math
from array import array
from typing import Callable, Iterable, Sequence

Postings = Sequence[tuple[int, int]]  # [(doc_id, term_frequency), ...]


def idf(num_docs: int, doc_freq: int) -> float:
    """Rarity of a word: big when few games contain it, near 0 when most do.

    num_docs = N (all games), doc_freq = df (games containing the word). The "1 +" inside
    the log keeps the result above zero, so a very common word never lowers a score.
    """
    return math.log(1.0 + (num_docs - doc_freq + 0.5) / (doc_freq + 0.5))


class BM25:
    """Scores and ranks games for a set of query words. Knows nothing about files:
    it asks `get_postings(word)` for the list of games, so any index can be plugged in."""

    def __init__(
        self,
        num_docs: int,
        avg_doc_len: float,
        doc_lengths: Sequence[int],
        get_postings: Callable[[str], Postings],
        k1: float = 1.2,
        b: float = 0.75,
    ):
        self.N = num_docs
        self.avgdl = avg_doc_len or 1.0
        self.doc_len = doc_lengths  # indexable by doc_id
        self.get_postings = get_postings
        self.k1 = k1
        self.b = b

    # ---- scoring -------------------------------------------------------
    def term_score(self, tf: int, doc_id: int, term_idf: float) -> float:
        """BM25 score of ONE word in ONE game: idf * tf * (k1+1) / (tf + k1 * length_factor).

        tf = how many times the word appears in the game. `norm` is the length factor:
        above 1 for games longer than average (score shrinks), below 1 for shorter ones.
        Cost: O(1), a few multiplications; game lengths are looked up by doc_id.
        """
        norm = self.k1 * (1.0 - self.b + self.b * self.doc_len[doc_id] / self.avgdl)
        return term_idf * tf * (self.k1 + 1.0) / (tf + norm)

    def search(
        self,
        terms: Iterable[str],
        top_k: int | None = 10,
        require_all: bool = True,
        candidate_filter: Callable[[int], bool] | None = None,
    ) -> list[tuple[int, float]]:
        """
        Returns [(doc_id, score)] sorted by score desc.
        require_all=True  -> AND semantics (every query word must appear, any position).
        candidate_filter  -> optional predicate on doc_id (genre/price/year filters).
        top_k             -> keep only the best k (None = return everything, fully sorted).

        Steps: (1) read each word's postings, (2) for AND keep only games that appear in
        every list, (3) add up the BM25 score of each word per game, (4) return the best k.
        Using a heap for the best k costs O(n log k), cheaper than a full sort, O(n log n).
        """
        terms = list(dict.fromkeys(terms))  # dedupe, keep order
        if not terms:
            return []

        postings = {t: self.get_postings(t) for t in terms}
        # AND search: if any word has no games at all, nothing can match.
        if require_all and any(len(p) == 0 for p in postings.values()):
            return []

        allowed: set[int] | None = None
        if require_all:
            # Intersect starting from the rarest term (cheapest): the answer can never be
            # bigger than the shortest list, so every later intersection stays small.
            ordered = sorted(postings.values(), key=len)
            allowed = {d for d, _ in ordered[0]}
            for plist in ordered[1:]:
                allowed &= {d for d, _ in plist}
                if not allowed:
                    return []

        scores: dict[int, float] = {}
        for term, plist in postings.items():
            if not plist:
                continue
            w = idf(self.N, len(plist))  # df of a word = length of its postings list
            for doc_id, tf in plist:
                if allowed is not None and doc_id not in allowed:
                    continue
                if candidate_filter is not None and not candidate_filter(doc_id):
                    continue
                scores[doc_id] = scores.get(doc_id, 0.0) + self.term_score(tf, doc_id, w)

        if top_k is None:
            return sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        return heapq.nlargest(top_k, scores.items(), key=lambda x: (x[1], -x[0]))

    def search_weighted(
        self,
        required_terms: Iterable[str],
        optional_terms: dict[str, float] | None = None,
        top_k: int | None = 10,
        candidate_filter: Callable[[int], bool] | None = None,
    ) -> list[tuple[int, float]]:
        """
        Required terms use AND semantics. Optional terms (e.g. GloVe expansions,
        weight 0-1) only add a down-weighted bonus to documents that already
        match every required term; they never add new candidates.

        Used by semantic search: exact words decide WHICH games match, GloVe neighbours
        (weight = similarity x 0.5) only nudge the order a little.
        """
        required = list(dict.fromkeys(required_terms))
        scores = dict(self.search(required, top_k=None, require_all=True,
                                  candidate_filter=candidate_filter))
        if not scores:
            return []

        for term, weight in (optional_terms or {}).items():
            if term in required:
                continue
            plist = self.get_postings(term)
            if not plist:
                continue
            w = idf(self.N, len(plist)) * weight
            for doc_id, tf in plist:
                if doc_id in scores:
                    scores[doc_id] += self.term_score(tf, doc_id, w)

        if top_k is None:
            return sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        return heapq.nlargest(top_k, scores.items(), key=lambda x: (x[1], -x[0]))

# ---- corpus stats persistence (file-based, no database) ------------------
def save_stats(path_prefix: str, doc_lengths: Sequence[int]) -> None:
    """Writes <prefix>.json (N, avgdl) and <prefix>.lens (uint32 array indexed by doc_id)."""
    n = len(doc_lengths)
    avgdl = sum(doc_lengths) / n if n else 0.0
    with open(path_prefix + ".json", "w") as f:
        json.dump({"num_docs": n, "avg_doc_len": avgdl}, f)
    with open(path_prefix + ".lens", "wb") as f:
        array("I", doc_lengths).tofile(f)


def load_stats(path_prefix: str) -> tuple[int, float, array]:
    with open(path_prefix + ".json") as f:
        meta = json.load(f)
    lens = array("I")
    with open(path_prefix + ".lens", "rb") as f:
        lens.fromfile(f, meta["num_docs"])
    return meta["num_docs"], meta["avg_doc_len"], lens