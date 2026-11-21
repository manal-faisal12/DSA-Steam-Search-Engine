"""Measure in-memory trie lookup performance on a persisted autocomplete index."""

from __future__ import annotations

import argparse
import statistics
import time
from pathlib import Path

from backend.search.trie import DEFAULT_TRIE, AutocompleteTrie


def benchmark(trie_path: Path, prefixes: list[str], runs: int = 20) -> dict[str, float]:
    trie = AutocompleteTrie.load(trie_path)
    durations: list[float] = []
    for prefix in prefixes:
        for _ in range(runs):
            started = time.perf_counter()
            trie.suggest(prefix, limit=5)
            durations.append((time.perf_counter() - started) * 1_000)
    ordered = sorted(durations)
    return {
        "lookups": len(durations),
        "mean_ms": statistics.mean(durations),
        "p95_ms": ordered[max(0, round(len(ordered) * 0.95) - 1)],
        "max_ms": max(durations),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Steam autocomplete trie lookups.")
    parser.add_argument("--trie", type=Path, default=DEFAULT_TRIE)
    parser.add_argument("--runs", type=int, default=20)
    args = parser.parse_args()
    result = benchmark(args.trie, ["space", "star", "the", "war", "sim"], args.runs)
    print("Autocomplete benchmark")
    for key, value in result.items():
        print(f"{key}: {value:.3f}" if isinstance(value, float) else f"{key}: {value}")


if __name__ == "__main__":
    main()
