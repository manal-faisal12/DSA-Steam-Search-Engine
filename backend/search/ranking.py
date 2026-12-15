"""Metadata ranking on top of BM25.

BM25 only looks at the words in a game's text.  This module re-ranks the best
BM25 matches using four facts about the game itself:

    title       the share of query words that appear in the game's title
    tags        the share of query words that appear in its tags or genres
    popularity  how many players reviewed it (log scale, so one hit does not dominate)
    recency     how recently it was released

The final score is a multiplier on the BM25 score:

    final = bm25 * (1 + TITLE*title + TAGS*tags + POPULARITY*pop + RECENCY*recent)

Every signal is between 0 and 1, so the bonuses can raise a score by at most
BONUS_CAP (a bit under +100%).  A game with no matching words is never in the
list to begin with, and a much better text match is never overtaken by a
popular but weak one.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, NamedTuple

from backend.tokenizer.tokenizer import STOPWORDS, tokenize

WEIGHTS = {"title": 0.50, "tags": 0.20, "popularity": 0.15, "recency": 0.05}
BONUS_CAP = sum(WEIGHTS.values())
RERANK_DEPTH = 1000  # only the best BM25 matches are re-ranked, so cost stays small
RECENT_FROM, RECENT_TO = 2000, 2026  # release years mapped to 0..1


class Signals(NamedTuple):
    """The ranking facts of one game, kept in RAM so ranking never reads the disk."""

    title_terms: frozenset[str]
    tag_terms: frozenset[str]
    popularity: float  # log(1 + reviews), not yet scaled
    year: int | None


def signals_from_game(game: dict[str, Any]) -> Signals:
    """Pull the ranking facts out of one game record: words of its title, words of its
    tags/genres, log of its review count, and its release year."""
    title_terms = frozenset(tokenize(str(game.get("title") or "")))
    labels: list[str] = []
    for key in ("tags", "genres"):
        value = game.get(key)
        if isinstance(value, list):
            labels.extend(str(item) for item in value)
    tag_terms = frozenset(word for label in labels for word in tokenize(label))
    reviews = _count(game.get("positive")) + _count(game.get("negative"))
    year = game.get("release_year")
    return Signals(title_terms, tag_terms, math.log1p(reviews), year if isinstance(year, int) else None)


def _count(value: Any) -> int:
    """Turn a review count into a non-negative int (missing or bad values count as 0)."""
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def query_words(terms: Iterable[str]) -> list[str]:
    """The query words that carry meaning ('and' and 'the' never count as a title match)."""
    words = list(dict.fromkeys(terms))
    meaningful = [word for word in words if word not in STOPWORDS]
    return meaningful or words


def bonus_parts(signals: Signals, words: list[str], max_popularity: float) -> dict[str, float]:
    """Each signal as a number between 0 and 1."""
    if not words:
        title = tags = 0.0
    else:
        title = sum(word in signals.title_terms for word in words) / len(words)
        tags = sum(word in signals.tag_terms for word in words) / len(words)
    popularity = signals.popularity / max_popularity if max_popularity > 0 else 0.0
    if signals.year is None:
        recent = 0.0
    else:
        recent = min(max((signals.year - RECENT_FROM) / (RECENT_TO - RECENT_FROM), 0.0), 1.0)
    return {"title": title, "tags": tags, "popularity": min(popularity, 1.0), "recency": recent}


def multiplier(parts: dict[str, float]) -> float:
    """1 + the weighted sum of the signals: 1.0 means no bonus, at most about 1.9."""
    return 1.0 + sum(WEIGHTS[name] * value for name, value in parts.items())


def rerank(
    ranked: list[tuple[int, float]],
    signals: list[Signals | None],
    terms: list[str],
    max_popularity: float,
    depth: int = RERANK_DEPTH,
) -> list[tuple[int, float]]:
    """Apply the metadata bonuses to the best `depth` BM25 matches and sort them again.

    The matches below `depth` keep their BM25 order after the re-ranked ones, so the
    total number of results and the paging stay exactly the same.
    """
    words = query_words(terms)
    head = []
    for doc_id, score in ranked[:depth]:
        item = signals[doc_id] if 0 <= doc_id < len(signals) else None
        if item is not None:
            score *= multiplier(bonus_parts(item, words, max_popularity))
        head.append((doc_id, score))
    head.sort(key=lambda pair: (-pair[1], pair[0]))
    return head + ranked[depth:]


def explain_bonuses(signals: Signals | None, terms: list[str], bm25: float, max_popularity: float) -> list[dict[str, float | str]]:
    """The bonus of each signal as an amount added to the BM25 score (for the explain panel)."""
    if signals is None:
        return []
    parts = bonus_parts(signals, query_words(terms), max_popularity)
    return [
        {"name": name, "score": round(bm25 * WEIGHTS[name] * value, 4),
         "detail": f"{value:.2f} of 1.00 × weight {WEIGHTS[name]:.2f}"}
        for name, value in parts.items()
    ]
