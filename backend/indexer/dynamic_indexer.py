
"""
Dynamic Indexer for Steam Game Search Engine.

Adds new games to an existing file-based index.
Updates JSONL barrel files and their byte-offset tables.
Uses atomic append operations for efficient concurrent indexing.
"""

import json
import os
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from backend.indexer.index_builder import (
    get_searchable_text,
    write_barrel,
)
from backend.tokenizer.tokenizer import tokenize


ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = ROOT / "data" / "index"


def atomic_write_json(path, data):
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
            json.dump(data, file, ensure_ascii=False, indent=2)

        os.replace(temp_name, path)

    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def atomic_write_jsonl(path, records):
    """Rewrite a JSONL file safely using a temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent),
        suffix=".tmp",
        text=True,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            for record in records:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")

        os.replace(temp_name, path)

    except Exception:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def atomic_append_jsonl(path, record):
    """
    Create a replacement JSONL file by copying the old file
    and appending one record.

    The original file is never modified in place. This is
    important when index versions share files through hard links.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent),
        suffix=".tmp",
    )

    try:
        with os.fdopen(fd, "wb") as destination:
            if path.exists():
                with open(path, "rb") as source:
                    shutil.copyfileobj(
                        source,
                        destination,
                        length=1024 * 1024,
                    )

            destination.write(
                (
                    json.dumps(record, ensure_ascii=False) + "\n"
                ).encode("utf-8")
            )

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

    def _load_barrel(self, barrel_number):
        """Load all term postings from one JSONL barrel."""
        barrel_path = (
            self.barrel_dir / f"barrel_{barrel_number}.jsonl"
        )

        term_postings = {}

        if not barrel_path.exists():
            return term_postings

        with open(barrel_path, "r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue

                record = json.loads(line)

                term_postings[str(record["term_id"])] = (
                    record["postings"]
                )

        return term_postings

    def _check_duplicate_id(self, documents_path, game_id):
        """Check for an existing game ID without loading all documents."""
        with open(documents_path, "r", encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue

                record = json.loads(line)
                existing_game = record.get("game", {})

                if str(existing_game.get("id")) == str(game_id):
                    raise ValueError(
                        f"Game ID {game_id} already exists."
                    )

    def add_game(self, game):
        """Add one game dictionary to the existing index."""

        if not isinstance(game, dict):
            raise TypeError("Game must be a dictionary.")

        if game.get("id") is None or str(game.get("id")).strip() == "":
            raise ValueError("Game must have a unique 'id' field.")

        stats_path = self.index_dir / "stats.json"
        lexicon_path = self.index_dir / "lexicon.json"
        documents_path = self.index_dir / "documents.jsonl"
        forward_path = self.index_dir / "forward_index.jsonl"
        lengths_path = self.index_dir / "doc_lengths.json"

        with open(lexicon_path, encoding="utf-8") as file:
            lexicon = json.load(file)

        with open(stats_path, encoding="utf-8") as file:
            stats = json.load(file)

        # Check duplicates one document at a time.
        self._check_duplicate_id(documents_path, game["id"])

        old_num_docs = stats["num_docs"]
        doc_id = old_num_docs

        words = tokenize(
            get_searchable_text(game),
            remove_stopwords=True,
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
        updated_barrels = defaultdict(dict)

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

            if barrel_number not in updated_barrels:
                updated_barrels[barrel_number] = self._load_barrel(
                    barrel_number
                )

            term_key = str(term_id)

            postings = updated_barrels[barrel_number].setdefault(
                term_key,
                [],
            )

            postings.append([doc_id, frequency])

        # Write updated barrels and regenerate their offset tables.
        for barrel_number, term_postings in updated_barrels.items():
            write_barrel(
                self.barrel_dir,
                barrel_number,
                term_postings,
            )

        # Append the new records using atomic replacement.
        atomic_append_jsonl(
            forward_path,
            {
                "doc_id": doc_id,
                "terms": forward_terms,
            },
        )

        atomic_append_jsonl(
            documents_path,
            {
                "doc_id": doc_id,
                "game": game,
            },
        )

        # Document lengths are a relatively small JSON array.
        with open(lengths_path, "r", encoding="utf-8") as file:
            document_lengths = json.load(file)

        document_lengths.append(len(words))

        stats["num_docs"] = old_num_docs + 1
        stats["num_terms"] = len(lexicon)

        # Update the average without summing all previous lengths.
        old_total_length = (
            stats["avg_doc_len"] * old_num_docs
        )

        stats["avg_doc_len"] = (
            old_total_length + len(words)
        ) / stats["num_docs"]

        stats["num_barrels"] = len(
            list(self.barrel_dir.glob("barrel_*.jsonl"))
        )

        # Save updated metadata.
        atomic_write_json(lexicon_path, lexicon)
        atomic_write_json(lengths_path, document_lengths)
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

    def add_text_file(self, text_path, game_id, title=None):
        """Read a real .txt file and add its contents as a searchable game."""

        text_path = Path(text_path)

        if not text_path.exists():
            raise FileNotFoundError(
                f"Text file not found: {text_path}"
            )

        if text_path.suffix.lower() != ".txt":
            raise ValueError("Input file must have a .txt extension.")

        description = text_path.read_text(
            encoding="utf-8-sig"
        ).strip()

        if not description:
            raise ValueError("Text file is empty.")

        if title is None:
            game_title = text_path.stem.replace("_", " ").strip()
        else:
            game_title = str(title).strip()

        if not game_title:
            raise ValueError("Game title cannot be empty.")

        game = {
            "id": str(game_id),
            "title": game_title,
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
