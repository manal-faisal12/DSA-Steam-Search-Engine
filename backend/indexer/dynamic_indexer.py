"""
Dynamic Indexer for Steam Game Search Engine.

Adds new games to an existing file-based index.
Appends to the document and forward-index files, updates the byte-offset
table, and rewrites only the barrels that contain the new game's terms.
stats.json is written last and acts as the commit point.
"""

import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path

from backend.indexer.index_builder import (
    get_searchable_text,
)
from backend.tokenizer.tokenizer import tokenize


ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = ROOT / "data" / "index"


def atomic_write_json(path, data, indent=2):
    """Write JSON safely using a temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent),
        suffix=".tmp",
        text=True,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=indent,
                      separators=None if indent else (",", ":"))

        os.replace(temp_name, path)

    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


class DynamicIndexer:
    """Adds new documents to an existing index."""

    def __init__(self, index_dir=INDEX_DIR):
        self.index_dir = Path(index_dir)
        self.barrel_dir = self.index_dir / "barrels"

        if not (self.index_dir / "stats.json").exists():
            raise FileNotFoundError(
                "Index not found. Build the initial index first."
            )

    def _read_postings(self, barrel_number, term_id, offsets_cache):
        """Read the postings of ONE term (by its byte offset) instead of a whole barrel."""
        if barrel_number not in offsets_cache:
            offset_path = self.barrel_dir / f"offsets_{barrel_number}.json"
            if offset_path.exists():
                with open(offset_path, encoding="utf-8") as file:
                    offsets_cache[barrel_number] = json.load(file)
            else:
                offsets_cache[barrel_number] = {}

        offset = offsets_cache[barrel_number].get(str(term_id))
        if offset is None:
            return []

        with open(self.barrel_dir / f"barrel_{barrel_number}.jsonl", "rb") as file:
            file.seek(offset)
            return json.loads(file.readline())["postings"]

    def _append_terms(self, barrel_number, term_postings, offsets_cache):
        """Write only the changed terms: append their new lines and point the offset table at them.

        Rewriting whole barrels made every add cost as much as a large part of the index
        (the common words sit in the first barrels and every game contains them).  Appending
        touches a few kilobytes per term.  The old lines stay in the file as unused space
        until the index is rebuilt.  Readers keep working during the update: the barrel only
        grows, and the offset table is swapped in atomically after the new lines are on disk.
        """
        barrel_path = self.barrel_dir / f"barrel_{barrel_number}.jsonl"
        offset_path = self.barrel_dir / f"offsets_{barrel_number}.json"
        offsets = offsets_cache.get(barrel_number, {})

        self.barrel_dir.mkdir(parents=True, exist_ok=True)
        with open(barrel_path, "ab") as file:
            for term_id in sorted(term_postings, key=int):
                offsets[str(term_id)] = file.tell()
                line = json.dumps(
                    {"term_id": int(term_id), "postings": term_postings[term_id]},
                    ensure_ascii=False, separators=(",", ":"),
                )
                file.write(line.encode("utf-8") + b"\n")

        atomic_write_json(offset_path, offsets, indent=None)

    def add_game(self, game):
        """
        Add one game dictionary to the existing index.

        Returns the new internal document ID.
        """

        if not isinstance(game, dict):
            raise TypeError("Game must be a dictionary.")

        if game.get("id") is None or str(game.get("id")).strip() == "":
            raise ValueError("Game must have a unique 'id' field.")

        stats_path = self.index_dir / "stats.json"
        lexicon_path = self.index_dir / "lexicon.json"
        documents_path = self.index_dir / "documents.jsonl"
        forward_path = self.index_dir / "forward_index.jsonl"
        lengths_path = self.index_dir / "doc_lengths.json"
        offsets_path = self.index_dir / "doc_offsets.json"

        with open(lexicon_path, encoding="utf-8") as file:
            lexicon = json.load(file)

        with open(stats_path, encoding="utf-8") as file:
            stats = json.load(file)

        with open(lengths_path, encoding="utf-8") as file:
            document_lengths = json.load(file)

        with open(offsets_path, encoding="utf-8") as file:
            doc_offsets = json.load(file)

        # Stream through documents.jsonl once: reject duplicate external IDs
        # and count the existing documents (the count is the new doc_id).
        # Only lines that contain the id as text are parsed, which keeps this fast.
        doc_id = 0
        needle = json.dumps(str(game["id"]), ensure_ascii=False)[1:-1]

        with open(documents_path, encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue

                if needle in line:
                    existing_game = json.loads(line).get("game", {})

                    if str(existing_game.get("id")) == str(game["id"]):
                        raise ValueError(
                            f"Game ID {game['id']} already exists."
                        )

                doc_id += 1

        # A previous crash can leave extra lines in documents.jsonl.
        if doc_id != len(document_lengths) or doc_id != len(doc_offsets):
            raise RuntimeError(
                "Index files are inconsistent (possible interrupted add). "
                "Rebuild the index."
            )

        words = tokenize(
            get_searchable_text(game),
            # follow the index being extended: an older index built without stopwords stays that way
            remove_stopwords=stats.get("stopwords_removed", True),
        )

        if not words:
            raise ValueError("Game contains no searchable words.")

        term_positions = defaultdict(list)

        next_term_id = max(
            (int(value) for value in lexicon.values()),
            default=0,
        ) + 1

        for position, word in enumerate(words):
            if word not in lexicon:
                lexicon[word] = next_term_id
                next_term_id += 1

            term_positions[word].append(position)

        forward_terms = []

        # Group updates by barrel so each barrel is rewritten once.
        updated_barrels = {}
        offsets_cache = {}

        for word, positions in term_positions.items():
            term_id = int(lexicon[word])
            frequency = len(positions)

            forward_terms.append({
                "term_id": term_id,
                "frequency": frequency,
                "positions": positions,
            })

            barrel_number = (
                (term_id - 1) // stats["terms_per_barrel"]
            )

            touched = updated_barrels.setdefault(barrel_number, {})

            if str(term_id) not in touched:
                touched[str(term_id)] = self._read_postings(
                    barrel_number, term_id, offsets_cache
                )

            touched[str(term_id)].append([doc_id, frequency])

        document_lengths.append(len(words))

        stats["num_docs"] = doc_id + 1
        stats["num_terms"] = len(lexicon)
        stats["avg_doc_len"] = (
            sum(document_lengths) / len(document_lengths)
        )
        stats["num_barrels"] = max(
            len(list(self.barrel_dir.glob("barrel_*.jsonl"))),
            (max(updated_barrels) + 1) if updated_barrels else 0,
        )

        # ---- Save everything. stats.json goes LAST (commit point). ----

        # The new document starts at the current end of documents.jsonl.
        doc_offsets.append(documents_path.stat().st_size)

        # Binary append with manual encoding keeps byte offsets exact
        # (text mode would write "\r\n" on Windows).
        with open(documents_path, "ab") as file:
            file.write(
                (
                    json.dumps(
                        {"doc_id": doc_id, "game": game},
                        ensure_ascii=False,
                    ) + "\n"
                ).encode("utf-8")
            )

        with open(forward_path, "ab") as file:
            file.write(
                (
                    json.dumps(
                        {"doc_id": doc_id, "terms": forward_terms}
                    ) + "\n"
                ).encode("utf-8")
            )

        atomic_write_json(offsets_path, doc_offsets, indent=None)
        atomic_write_json(lengths_path, document_lengths, indent=None)
        atomic_write_json(lexicon_path, lexicon, indent=None)

        for barrel_number, term_postings in updated_barrels.items():
            self._append_terms(barrel_number, term_postings, offsets_cache)

        atomic_write_json(stats_path, stats)

        return doc_id

    def add_json_file(self, json_path):
        """Add one game stored in a JSON file."""
        json_path = Path(json_path)

        with open(json_path, encoding="utf-8-sig") as file:
            game = json.load(file)

        return self.add_game(game)

    def add_text(self, title, description, game_id):
        """Add plain-text content as a searchable game record."""

        game = {
            "id": str(game_id),
            "title": title,
            "description": description,
            "short_description": description,
            "genres": [],
            "tags": [],
            "categories": [],
            "developers": [],
            "publishers": [],
        }

        return self.add_game(game)


if __name__ == "__main__":
    print(
        "DynamicIndexer is ready. "
        "Import it to add new games to the existing index."
    )