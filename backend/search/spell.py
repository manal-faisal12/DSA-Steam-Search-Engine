"""Spelling correction for the "Did you mean" suggestion.

Two small pieces, both written from scratch:

* ``edit_distance``: the number of single-letter edits (insert, delete, replace,
  swap two neighbours) between two words, stopping early once it is too big.
* ``SpellChecker``: finds indexed words close to a misspelled one.  Comparing a
  typo with all ~190,000 indexed words would be slow, so a bigram index (pairs of
  neighbouring letters) first narrows the search to words that share letter pairs
  with the typo, and only those few are measured with ``edit_distance``.
"""

from __future__ import annotations

from array import array
from collections import Counter
from typing import Callable, Iterable

MAX_CANDIDATES_CHECKED = 400


def edit_distance(a: str, b: str, limit: int) -> int:
    """Optimal string alignment distance, or ``limit + 1`` if it is larger than ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous2: list[int] | None = None
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        row_best = current[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                value = min(value, previous2[j - 2] + 1)  # two neighbouring letters swapped
            current[j] = value
            row_best = min(row_best, value)
        if row_best > limit:  # every path from here is already too expensive
            return limit + 1
        previous2, previous = previous, current
    return min(previous[len(b)], limit + 1)


def _bigrams(word: str) -> set[str]:
    """Overlapping letter pairs of a word: "game" -> {"ga", "am", "me"}."""
    return {word[i:i + 2] for i in range(len(word) - 1)}


class SpellChecker:
    """"Did you mean": suggests a known word close to a mistyped one.

    A bigram index (letter pair -> words containing it) quickly picks a few candidates that
    share pairs with the typo; only those are measured with edit distance, so we never
    compare against all ~190,000 words.
    """

    def __init__(self, words: Iterable[str]) -> None:
        self.words = list(words)
        self.known = set(self.words)
        index: dict[str, array] = {}
        for position, word in enumerate(self.words):
            for gram in _bigrams(word):
                index.setdefault(gram, array("I")).append(position)
        self._bigram_index = index

    def max_distance_for(self, word: str) -> int:
        """Short words only tolerate one mistake; longer ones tolerate two."""
        return 1 if len(word) < 7 else 2

    def candidates(self, word: str, max_distance: int | None = None) -> list[tuple[str, int]]:
        """Indexed words within ``max_distance`` edits of ``word``, closest first."""
        if word in self.known:
            return [(word, 0)]
        limit = self.max_distance_for(word) if max_distance is None else max_distance
        grams = _bigrams(word)
        if not grams:
            return []
        shared: Counter[int] = Counter()
        for gram in grams:
            shared.update(self._bigram_index.get(gram, ()))
        # one edit spoils at most three letter pairs, so a real match keeps the rest
        needed = max(1 if limit == 1 else 2, len(grams) - 3 * limit)
        promising = [pos for pos, count in shared.most_common(MAX_CANDIDATES_CHECKED) if count >= needed]
        found = []
        for position in promising:
            candidate = self.words[position]
            distance = edit_distance(word, candidate, limit)
            if distance <= limit:
                found.append((candidate, distance))
        found.sort(key=lambda item: (item[1], item[0]))
        return found

    def best(self, word: str, frequency: Callable[[str], int]) -> str | None:
        """The most likely intended word: fewest edits, then the most common among ties."""
        found = self.candidates(word)
        if not found:
            return None
        closest = found[0][1]
        tied = [candidate for candidate, distance in found if distance == closest][:8]
        return max(tied, key=lambda candidate: (frequency(candidate), candidate))
