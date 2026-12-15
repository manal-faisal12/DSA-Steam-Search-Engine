"""
Steam Game Search Engine - Index Builder

Creates:
1. Lexicon: word -> term ID
2. Forward index: document -> terms and positions
3. Inverted index: term -> documents and frequencies
4. Barrels: JSONL files containing term postings
5. Offset tables: term ID -> byte position in barrel
6. Document storage, document byte offsets and statistics

In plain words: this is the offline build step that serves the handout requirements for
the lexicon, the forward index, the inverted index and the barrels.  It reads the games
file once, writes everything under data/index/, and the search side (index_reader.py)
then uses only the offset tables to jump straight to the data it needs.  New games added
later go through dynamic_indexer.py, which follows the same file layout.
"""
import os
import argparse
import json
from collections import defaultdict
from pathlib import Path

from backend.tokenizer.tokenizer import REMOVE_STOPWORDS, tokenize


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "test" / "games_test.jsonl"
INDEX_DIR = ROOT / "data" / "index"

# Each barrel holds the postings of 1000 consecutive term ids.  Small enough that one
# barrel's offset table loads quickly, big enough that we do not make thousands of files.
TERMS_PER_BARREL = 1000


def read_jsonl(path):
    """Yield one parsed JSON object per non-empty line of a JSONL file.

    Input: file path.  Output: a generator of dicts, so the whole file never sits in
    memory.  Raises ValueError with the line number if a line is not valid JSON.
    """
    with open(path, "r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid JSON on line {line_number}: {error}"
                    )


def get_searchable_text(game):
    """Join all searchable text of a game into one string.

    Input: a game dict.  Output: title, descriptions, and the list fields (genres, tags,
    categories, developers, publishers) joined by spaces.  Empty values are skipped.
    Also used by dynamic_indexer.py, so added games are indexed the same way.
    """
    fields = [
        game.get("title", ""),
        game.get("description", ""),
        game.get("short_description", ""),
    ]

    for field in [
        "genres", "tags", "categories", "developers", "publishers"
    ]:
        value = game.get(field, [])

        if isinstance(value, list):
            fields.extend(str(item) for item in value)
        elif value:
            fields.append(str(value))

    return " ".join(str(value) for value in fields if value)


def write_barrel(barrel_dir, barrel_number, term_postings):
    """
    Write one JSONL barrel and its byte-offset table.

    Each line contains one term ID and its postings.
    Offsets are measured in bytes, not characters.
    Files are written to .tmp first and then swapped in atomically.

    Input: barrel folder, barrel number, and {term_id: [[doc_id, frequency], ...]}.
    Output: barrel_N.jsonl (one term per line) and offsets_N.json (term id -> byte
    position of that term's line).  Why offsets: a reader can seek() straight to one
    term's line in O(1) instead of scanning the barrel.  Why bytes: seek() counts
    bytes, and non-English text takes more than one byte per character.
    """

    barrel_dir = Path(barrel_dir)
    barrel_dir.mkdir(parents=True, exist_ok=True)

    barrel_path = barrel_dir / f"barrel_{barrel_number}.jsonl"
    offset_path = barrel_dir / f"offsets_{barrel_number}.json"

    barrel_tmp = barrel_path.with_name(barrel_path.name + ".tmp")
    offset_tmp = offset_path.with_name(offset_path.name + ".tmp")

    offsets = {}

    # "wb" = write bytes, so tell() below is an exact byte position.
    with open(barrel_tmp, "wb") as file:
        for term_id in sorted(term_postings, key=int):
            # Remember where this term's line starts before writing it.
            offsets[str(term_id)] = file.tell()

            record = {
                "term_id": int(term_id),
                "postings": term_postings[term_id],
            }

            line = (
                json.dumps(
                    record,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8") + b"\n"
            )

            file.write(line)

    with open(offset_tmp, "w", encoding="utf-8") as file:
        json.dump(offsets, file, indent=4)

    # Swap the finished files in; each swap is atomic (never a half-written file).
    os.replace(barrel_tmp, barrel_path)
    os.replace(offset_tmp, offset_path)


def build_index(data_path=DEFAULT_DATA, index_dir=INDEX_DIR):
    """Build all index files from a JSONL dataset (a full rebuild from scratch).

    Input: path to the games JSONL and the folder to write the index into.
    Output: files in index_dir: documents.jsonl, doc_offsets.json, forward_index.jsonl,
    lexicon.json, doc_lengths.json, barrels/, and stats.json (written last).
    Single pass over the games; only the lexicon and inverted index are kept in RAM.
    """

    data_path = Path(data_path)
    index_dir = Path(index_dir)

    if not data_path.exists():
        raise FileNotFoundError(f"Dataset not found: {data_path}")

    index_dir.mkdir(parents=True, exist_ok=True)

    barrel_dir = index_dir / "barrels"
    barrel_dir.mkdir(parents=True, exist_ok=True)

    # Remove old barrel and offset files.
    for pattern in ["barrel_*.json", "barrel_*.jsonl", "offsets_*.json"]:
        for old_file in barrel_dir.glob(pattern):
            old_file.unlink()

    lexicon = {}                    # word -> term id
    inverted = defaultdict(list)    # word -> [[doc_id, frequency], ...]
    document_lengths = []
    doc_offsets = []  # byte position of each document line in documents.jsonl

    next_term_id = 1

    print(f"Reading dataset: {data_path}")

    # Documents and the forward index are streamed to disk one record at a
    # time, so memory only holds the lexicon and the inverted index.
    # documents.jsonl is opened in BINARY mode so tell() gives real byte
    # offsets and "\n" is never converted to "\r\n" on Windows.
    with open(index_dir / "documents.jsonl", "wb") as docs_file, \
         open(index_dir / "forward_index.jsonl", "w", encoding="utf-8") as forward_file:

        for doc_id, game in enumerate(read_jsonl(data_path)):
            searchable_text = get_searchable_text(game)
            words = tokenize(searchable_text, remove_stopwords=REMOVE_STOPWORDS)

            # word -> positions where it appears in this game (position = word index).
            term_data = defaultdict(list)

            for position, word in enumerate(words):
                if word not in lexicon:
                    lexicon[word] = next_term_id
                    next_term_id += 1

                term_data[word].append(position)

            # Forward index entry: for this document, which terms it has, how often, where.
            forward_terms = []

            for word, positions in term_data.items():
                term_id = lexicon[word]
                frequency = len(positions)

                forward_terms.append({
                    "term_id": term_id,
                    "frequency": frequency,
                    "positions": positions,
                })

                # Inverted index: add this document to the word's posting list.
                inverted[word].append([doc_id, frequency])

            forward_file.write(
                json.dumps({"doc_id": doc_id, "terms": forward_terms}) + "\n"
            )

            # Remember the byte position of this document so it can be fetched alone later.
            doc_offsets.append(docs_file.tell())
            docs_file.write(
                (
                    json.dumps(
                        {"doc_id": doc_id, "game": game},
                        ensure_ascii=False,
                    ) + "\n"
                ).encode("utf-8")
            )

            # Length (in indexed words) is needed later by BM25 length normalisation.
            document_lengths.append(len(words))

            if (doc_id + 1) % 100 == 0:
                print(f"Indexed {doc_id + 1} games...")

    num_docs = len(document_lengths)

    # Save document byte offsets.
    with open(index_dir / "doc_offsets.json", "w", encoding="utf-8") as file:
        json.dump(doc_offsets, file)

    # Save lexicon.
    with open(index_dir / "lexicon.json", "w", encoding="utf-8") as file:
        json.dump(lexicon, file, ensure_ascii=False)

    # Group inverted-index terms into barrels.
    # Term ids 1..1000 -> barrel 0, 1001..2000 -> barrel 1, ...
    barrels = defaultdict(dict)

    for word, postings in inverted.items():
        term_id = lexicon[word]
        barrel_number = (term_id - 1) // TERMS_PER_BARREL
        barrels[barrel_number][str(term_id)] = postings

    # Write each barrel and its offset table.
    for barrel_number, term_postings in barrels.items():
        write_barrel(barrel_dir, barrel_number, term_postings)

    average_length = (
        sum(document_lengths) / num_docs if num_docs else 0
    )

    stats = {
        "num_docs": num_docs,
        "num_terms": len(lexicon),
        "avg_doc_len": average_length,
        "terms_per_barrel": TERMS_PER_BARREL,
        "num_barrels": len(barrels),
        "stopwords_removed": REMOVE_STOPWORDS,
    }

    with open(index_dir / "doc_lengths.json", "w", encoding="utf-8") as file:
        json.dump(document_lengths, file)

    # stats.json is written last: it is the "commit" marker of a finished build.
    with open(index_dir / "stats.json", "w", encoding="utf-8") as file:
        json.dump(stats, file, indent=4)

    print("\nINDEX BUILD COMPLETE")
    print("--------------------")
    print(f"Documents indexed: {stats['num_docs']}")
    print(f"Unique terms:      {stats['num_terms']}")
    print(f"Average doc length: {stats['avg_doc_len']:.2f}")
    print(f"Barrels created:   {stats['num_barrels']}")
    print(f"Index location:    {index_dir}")


def main():
    """Command-line entry point: read --data and --index-dir, then build the index."""
    parser = argparse.ArgumentParser(
        description="Build the Steam game search indexes."
    )

    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA,
        help="Path to the input JSONL dataset.",
    )
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=INDEX_DIR,
        help="Where to write the index files.",
    )

    args = parser.parse_args()
    build_index(args.data, args.index_dir)


if __name__ == "__main__":
    main()