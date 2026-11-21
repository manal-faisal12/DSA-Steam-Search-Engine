from pathlib import Path

import pytest

from backend.search.benchmark_autocomplete import benchmark


def test_full_trie_prefix_lookups_stay_under_100ms():
    trie = Path("index/autocomplete/trie.json")
    if not trie.exists():
        pytest.skip("build the full autocomplete trie before running its performance test")
    result = benchmark(trie, ["space", "star", "the", "war", "sim"], runs=5)
    assert result["p95_ms"] < 100
    assert result["max_ms"] < 100
