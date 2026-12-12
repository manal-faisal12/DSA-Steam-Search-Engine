"""One-run check of the handout's performance rules, through the same code the website uses.

    python -m backend.search.verify                 (checks speed, memory, autocomplete, GloVe)
    python -m backend.search.verify --test-add      (also adds ONE test game and times it)

Run from the repo root after building the index.  --test-add leaves one extra game
("Zzverify Demo Game") in the index, so the count becomes 80,001; that is harmless.
"""
import argparse
import statistics
import time
from pathlib import Path

from backend.app.search_service import IndexSearchService
from backend.indexer.index_reader import INDEX_DIR

ONE_WORD = ["space", "farming", "zombie", "puzzle", "racing", "the", "and"]
FIVE_WORD = [
    "relaxing farming simulation game animals", "open world survival crafting game",
    "space strategy turn based combat", "cooperative horror survival game online",
    "pixel art roguelike dungeon crawler", "the legend of the lost city",
    "data structures and algorithms game",
]
PREFIXES = ["z", "sp", "far", "min", "the", "ele", "cou", "ro"]


def rss_gb() -> float:
    import psutil
    return psutil.Process().memory_info().rss / 1024 ** 3


def timed(function, *args, **kwargs):
    start = time.perf_counter()
    result = function(*args, **kwargs)
    return (time.perf_counter() - start) * 1000, result


def line(label, times, limit_ms):
    worst = max(times)
    verdict = "OK" if worst < limit_ms else "TOO SLOW"
    print(f"  {label:26s} median {statistics.median(times):7.1f} ms | worst {worst:7.1f} ms | limit {limit_ms} ms  {verdict}")
    return worst < limit_ms


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=INDEX_DIR)
    parser.add_argument("--test-add", action="store_true")
    args = parser.parse_args()
    passed = []

    service = IndexSearchService(args.index)
    load_ms, _ = timed(lambda: service.snapshot)
    print(f"Index and autocomplete trie loaded in {load_ms / 1000:.1f} s ({service.snapshot.index.stats['num_docs']:,} games)")
    glove_ms, _ = timed(service.wait_for_glove, 600)
    print(f"GloVe: {service.glove_status} (loaded in the background, waited {glove_ms / 1000:.1f} s)")
    memory = rss_gb()
    print(f"Memory with GloVe loaded: {memory:.2f} GB  (limit 2 GB)  {'OK' if memory <= 2 else 'TOO MUCH'}")
    passed.append(memory <= 2)

    print("Search speed (full pipeline: BM25, bonuses, similar words)")
    for mode in ("first time (cold)", "again (warm)"):
        one = [timed(service.search, q)[0] for q in ONE_WORD]
        five = [timed(service.search, q)[0] for q in FIVE_WORD]
        if mode.startswith("first"):  # show which queries were slow the first time
            print("    cold, per query:", ", ".join(f"{q[:22]!r} {t:.0f}" for q, t in zip(ONE_WORD + FIVE_WORD, one + five)))
        passed.append(line(f"1 word, {mode}", one, 500))
        passed.append(line(f"5 words, {mode}", five, 1500))
    for words in (2, 3, 4, 5):
        query = " ".join(["open", "world", "survival", "crafting", "game"][:words])
        passed.append(line(f"{words} words (warm)", [timed(service.search, query)[0] for _ in range(5)], 1500))

    print("Autocomplete")
    passed.append(line("suggestions per keystroke", [timed(service.suggest, p)[0] for p in PREFIXES * 3], 100))

    print("Semantic search")
    for query in ("zombie", "farming", "spaceship", "zombie unicorn", "dragon castle knight"):
        page = service.search(query, explain=True)
        similar = page.explain["semantic"]["similar_words"]
        print(f"  {query!r}: {page.total:,} results, related words: {similar or 'none'}, similar-only matches: {page.explain['semantic']['similar_matches']}")

    if args.test_add:
        print("Adding a new game while searching")
        game = {"id": "zzverify1", "title": "Zzverify Demo Game", "short_description": "check",
                "description": "A zzverifyunique test game used to prove new content is searchable quickly. " * 4,
                "release_year": 2026, "price": 1.0, "genres": ["Indie"], "tags": ["Test"]}
        start = time.perf_counter()
        job_id = service.submit_games([game])
        slowest = 0.0
        while service.job(job_id)["status"] in ("queued", "running"):
            slowest = max(slowest, timed(service.search, "space farming")[0])  # searches must not be blocked
            time.sleep(0.05)
        took = time.perf_counter() - start
        found = [row["id"] for row in service.search("zzverifyunique").results]
        print(f"  job {service.job(job_id)['status']} in {took:.1f} s (limit 60 s), searchable: {'zzverify1' in found}")
        print(f"  slowest search while indexing: {slowest:.0f} ms (must stay normal, not wait for the job)")
        passed.append(took < 60 and "zzverify1" in found and slowest < 1500)

    print("\nALL CHECKS PASSED" if all(passed) else "\nSOME CHECKS FAILED - read the lines marked TOO SLOW / TOO MUCH")


if __name__ == "__main__":
    main()
