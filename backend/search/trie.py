"""Prefix trie for fast game-name and tag autocomplete."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from backend.indexer.index_builder import read_jsonl
from backend.tokenizer.tokenizer import tokenize

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "processed" / "games.jsonl"
DEFAULT_TRIE = ROOT / "index" / "autocomplete" / "trie.json"
MAX_NODE_CANDIDATES = 5


def normalize_prefix(value: object) -> str:
    """Normalize text exactly as autocomplete keys are stored."""
    return " ".join(tokenize(str(value or ""), remove_stopwords=False))


@dataclass(frozen=True)
class Suggestion:
    value: str
    kind: str
    popularity: int


class TrieNode:
    def __init__(self) -> None:
        self.children: dict[str, TrieNode] = {}
        self.candidates: list[int] = []


class AutocompleteTrie:
    """Character trie retaining only the best five candidates at each node."""

    def __init__(self) -> None:
        self.root = TrieNode()
        self.suggestions: list[Suggestion] = []

    def _rank(self, suggestion_id: int) -> tuple[int, int, str]:
        suggestion = self.suggestions[suggestion_id]
        return (-suggestion.popularity, 0 if suggestion.kind == "game" else 1, suggestion.value.casefold())

    def add(self, suggestion: Suggestion) -> None:
        suggestion_id = len(self.suggestions)
        self.suggestions.append(suggestion)
        node = self.root
        for character in normalize_prefix(suggestion.value):
            node = node.children.setdefault(character, TrieNode())
            node.candidates.append(suggestion_id)
            node.candidates.sort(key=self._rank)
            del node.candidates[MAX_NODE_CANDIDATES:]

    def suggest(self, prefix: str, limit: int = 5) -> list[Suggestion]:
        node = self.root
        for character in normalize_prefix(prefix):
            node = node.children.get(character)
            if node is None:
                return []
        return [self.suggestions[item] for item in node.candidates[:limit]]

    @staticmethod
    def _node_to_dict(node: TrieNode) -> dict[str, Any]:
        return {
            "c": node.candidates,
            "n": {character: AutocompleteTrie._node_to_dict(child) for character, child in node.children.items()},
        }

    @staticmethod
    def _node_from_dict(data: dict[str, Any]) -> TrieNode:
        node = TrieNode()
        node.candidates = [int(item) for item in data.get("c", [])]
        node.children = {character: AutocompleteTrie._node_from_dict(child) for character, child in data.get("n", {}).items()}
        return node

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "suggestions": [asdict(suggestion) for suggestion in self.suggestions],
            "root": self._node_to_dict(self.root),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "AutocompleteTrie":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("version") != 1:
            raise ValueError("unsupported autocomplete trie version")
        trie = cls()
        trie.suggestions = [Suggestion(**item) for item in payload["suggestions"]]
        trie.root = trie._node_from_dict(payload["root"])
        return trie


def build_trie(data_path: Path) -> AutocompleteTrie:
    """Create one candidate per game title and one aggregated candidate per tag."""
    candidates: dict[tuple[str, str], Suggestion] = {}
    for game in read_jsonl(data_path):
        popularity = int(game.get("positive", 0) or 0) + int(game.get("recommendations", 0) or 0)
        title = str(game.get("title", "")).strip()
        if normalize_prefix(title):
            key = ("game", normalize_prefix(title))
            current = candidates.get(key)
            candidate = Suggestion(title, "game", popularity)
            if current is None or candidate.popularity > current.popularity:
                candidates[key] = candidate
        for tag in game.get("tags", []) if isinstance(game.get("tags"), list) else []:
            tag = str(tag).strip()
            if normalize_prefix(tag):
                key = ("tag", normalize_prefix(tag))
                current = candidates.get(key)
                candidates[key] = Suggestion(tag, "tag", popularity + (current.popularity if current else 0))

    trie = AutocompleteTrie()
    for suggestion in sorted(candidates.values(), key=lambda item: (item.kind, item.value.casefold())):
        trie.add(suggestion)
    return trie


def main() -> None:
    parser = argparse.ArgumentParser(description="Build autocomplete trie from Steam game names and tags.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--output", type=Path, default=DEFAULT_TRIE)
    args = parser.parse_args()
    trie = build_trie(args.data)
    trie.save(args.output)
    print(f"Wrote {len(trie.suggestions):,} autocomplete suggestions to {args.output}")


if __name__ == "__main__":
    main()
