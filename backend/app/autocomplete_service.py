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

    def preload(self) -> None:
        """Load the trie during application setup, never on an API request."""
        if self._trie is None and self.trie_path.exists():
            self._trie = AutocompleteTrie.load(self.trie_path)

    def suggest(self, prefix: str, limit: int = 5) -> list[Suggestion]:
        self.preload()
        if self._trie is None:
            return []
        return self._trie.suggest(prefix, limit)
