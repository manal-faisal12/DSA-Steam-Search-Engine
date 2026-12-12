"""
Writes a small GloVe file that holds only the words found in a game file.

    python -m backend.indexer.build_glove_subset                      (uses data/test/games_test.jsonl)
    python -m backend.indexer.build_glove_subset --data other.jsonl

The full GloVe file is ~350 MB, too big to ship to a small host.  The deployed site only
needs the vectors of the words in its own games, so this keeps those and rounds each number
to 3 decimals.  Output: data/test/glove_subset.txt (commit it, then rebuild the Docker image).
Run `python -m backend.indexer.download_glove` first to get the full file.
"""
import argparse
import json
from pathlib import Path

from backend.search.glove import GLOVE_PATH, SUBSET_PATH
from backend.tokenizer.tokenizer import STOPWORDS, tokenize

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data" / "test" / "games_test.jsonl"


def collect_words(data_path: Path) -> set[str]:
    words: set[str] = set()
    with open(data_path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                game = json.loads(line)
                words.update(tokenize(f"{game.get('title', '')} {game.get('description', '')}"))
    return words - STOPWORDS


def build_subset(data_path: Path, glove_path: Path = GLOVE_PATH, out_path: Path = SUBSET_PATH) -> int:
    wanted = collect_words(data_path)
    kept = 0
    with open(glove_path, encoding="utf-8") as source, open(out_path, "w", encoding="utf-8") as out:
        for line in source:
            word, _, rest = line.partition(" ")
            if word in wanted:
                numbers = " ".join(f"{float(x):.3f}" for x in rest.split())
                out.write(f"{word} {numbers}\n")
                kept += 1
    return kept


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--glove", type=Path, default=GLOVE_PATH)
    args = parser.parse_args()
    if not args.glove.is_file():
        raise SystemExit(f"{args.glove} not found. Run: python -m backend.indexer.download_glove")
    kept = build_subset(args.data, args.glove)
    print(f"Wrote {kept} word vectors to {SUBSET_PATH}")


if __name__ == "__main__":
    main()
