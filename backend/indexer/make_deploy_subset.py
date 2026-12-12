"""
Makes the smaller game file that is put online, and the small GloVe file that goes with it.

    python -m backend.indexer.make_deploy_subset --count 10000

Reads data/processed/games.jsonl, keeps the `count` most-reviewed games (so the demo shows
well-known titles), and writes
    data/deploy/games.jsonl          the subset (commit it)
    data/deploy/glove_subset.txt     GloVe vectors for only the words of that subset (commit it)

The GloVe step needs data/glove/glove.6B.100d.txt (python -m backend.indexer.download_glove).
Free hosts have little memory, so the full 80,000 games stay on your computer for the viva.
"""
import argparse
import heapq
import json
from pathlib import Path

from backend.indexer.build_glove_subset import build_subset
from backend.search.glove import GLOVE_PATH, SUBSET_PATH

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "processed" / "games.jsonl"
OUT = ROOT / "data" / "deploy" / "games.jsonl"


def reviews(game: dict) -> int:
    try:
        return int(game.get("positive") or 0) + int(game.get("negative") or 0)
    except (TypeError, ValueError):
        return 0


def pick_games(source: Path, count: int) -> list[dict]:
    """The `count` most-reviewed games, most-reviewed first (ties keep file order)."""
    with open(source, encoding="utf-8") as handle:
        games = (json.loads(line) for line in handle if line.strip())
        return heapq.nlargest(count, games, key=reviews)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--glove", type=Path, default=GLOVE_PATH)
    args = parser.parse_args()

    games = pick_games(args.source, args.count)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as handle:
        for game in games:
            handle.write(json.dumps(game, ensure_ascii=False) + "\n")
    print(f"Wrote {len(games):,} games to {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")

    if args.glove.is_file():
        kept = build_subset(OUT, args.glove, SUBSET_PATH)
        print(f"Wrote {kept:,} word vectors to {SUBSET_PATH} ({SUBSET_PATH.stat().st_size / 1e6:.1f} MB)")
    else:
        print(f"{args.glove} not found, so no GloVe subset was made (run download_glove first).")


if __name__ == "__main__":
    main()
