"""Reads the small query language of the search box.

    zombie -survival          games with "zombie" but not "survival"
    farm OR garden            games with "farm" or "garden" (or both)
    zombie city OR town -fps  all of them together: zombie AND (city OR town), not "fps"

Only a capital OR is the operator; a lower-case "or" is an ordinary word.  A "-" only counts
at the very start of a word, so "half-life" and "multi-player" stay normal words.  A query
without operators is handled by the normal search, exactly as before.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from backend.tokenizer.tokenizer import tokenize


@dataclass
class ParsedQuery:
    """A query split into parts: words that must all appear, OR-groups where one word of the
    group must appear, and excluded words (-word) that must not appear."""
    required: list[str] = field(default_factory=list)       # every one must appear
    groups: list[list[str]] = field(default_factory=list)   # at least one word of each must appear
    excluded: list[str] = field(default_factory=list)       # none may appear

    @property
    def has_operators(self) -> bool:
        """True when -word or OR was used; plain queries keep using the original fast path."""
        return bool(self.groups or self.excluded)

    @property
    def positive_words(self) -> list[str]:
        """Every word that may add to the score (required words plus all OR-group words)."""
        words = list(self.required)
        for group in self.groups:
            words.extend(group)
        return list(dict.fromkeys(words))


def parse_query(query: str, remove_stopwords: bool = False) -> ParsedQuery:
    """Read the operators: "-word" excludes a word; capital "OR" joins the words on both
    sides into a group; everything else is a required word. A lowercase "or" is an ordinary
    word, and "half-life" is not an exclusion because the "-" is inside the word."""
    items: list[list[str]] = []        # words of each positive item, in order
    is_group: list[bool] = []
    excluded: list[str] = []
    after_or = False
    for token in query.split():
        if token == "OR":
            after_or = bool(items)  # a leading OR has nothing to join
            continue
        if len(token) > 1 and token.startswith("-"):
            words = tokenize(token[1:], remove_stopwords=remove_stopwords)
            if words:
                excluded.extend(words)
                after_or = False
                continue
        words = tokenize(token, remove_stopwords=remove_stopwords)
        if not words:
            continue
        if after_or and items:
            items[-1].extend(words)
            is_group[-1] = True
        else:
            items.append(list(words))
            is_group.append(False)
        after_or = False

    parsed = ParsedQuery(excluded=list(dict.fromkeys(excluded)))
    for words, grouped in zip(items, is_group):
        if grouped:
            parsed.groups.append(list(dict.fromkeys(words)))
        else:
            parsed.required.extend(words)
    parsed.required = list(dict.fromkeys(parsed.required))
    return parsed
