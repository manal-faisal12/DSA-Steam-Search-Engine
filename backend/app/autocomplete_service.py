"""Lazy-loading API adapter for Talal's persisted autocomplete trie."""

from __future__ import annotations

from pathlib import Path

from backend.search.trie import AutocompleteTrie, Suggestion


class AutocompleteService:
    def __init__(self, trie_path: Path) -> None:
        self.trie_path = trie_path
        self._trie: AutocompleteTrie | None = None

    @property
    def loaded(self) -> bool:
        return self._trie is not None

    def suggest(self, prefix: str, limit: int = 5) -> list[Suggestion]:
        if not self.trie_path.exists():
            return []
        if self._trie is None:
            self._trie = AutocompleteTrie.load(self.trie_path)
        return self._trie.suggest(prefix, limit)
