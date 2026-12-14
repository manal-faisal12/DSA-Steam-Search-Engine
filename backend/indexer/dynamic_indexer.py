"""
Dynamic Indexer for Steam Game Search Engine.

Adds new games to an existing file-based index.
Appends to the document and forward-index files, updates the byte-offset
table, and rewrites only the barrels that contain the new game's terms.
stats.json is written last and acts as the commit point.

In plain words: this file serves the "dynamic add" requirement of the handout. The
index built by index_builder.py is a set of files on disk (lexicon, forward index,
inverted index split into barrels, offset tables).  When a user adds one new game we do
NOT rebuild everything.  We tokenize the game, give new words new term ids (lexicon),
append the game's line to the document file and forward index, and append the new
postings of each touched term to its barrel.  index_reader.py then reads the result.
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
    """Write `data` as JSON to `path` so a reader never sees a half-written file.

    Input: target path, a JSON-able object, and indent (None gives compact output).
    Output: nothing; the file is replaced.
    Why: we write to a temp file in the SAME folder first, then os.replace() swaps it in
    as one step.  If the program crashes midway, the old file is still intact.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # Temp file lives next to the target so the final swap stays on the same disk.
    fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent),
        suffix=".tmp",
        text=True,
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=indent,
                      separators=None if indent else (",", ":"))

        # Atomic swap: the path points to either the old file or the new one, never half.
        os.replace(temp_name, path)

    except Exception:
        # Something failed: delete the leftover temp file, then re-raise the error.
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


class DynamicIndexer:
    """Adds new documents to an existing index (the "dynamic add" feature).

    It works directly on the index files on disk, so the search side must call
    refresh() afterwards to see the new game.
    """

    def __init__(self, index_dir=INDEX_DIR):
        # index_dir: folder holding lexicon.json, stats.json, barrels/ and so on.
        self.index_dir = Path(index_dir)
        self.barrel_dir = self.index_dir / "barrels"

        if not (self.index_dir / "stats.json").exists():
            raise FileNotFoundError(
                "Index not found. Build the initial index first."
            )

    def _read_postings(self, barrel_number, term_id, offsets_cache):
        """Read the postings of ONE term (by its byte offset) instead of a whole barrel.

        Input: barrel number, term id, and offsets_cache (a dict we fill so each barrel's
        offset table is loaded from disk at most once per add).
        Output: list of [doc_id, frequency] pairs; [] if the term has no postings yet.
        Cost: O(1) seek using the offset table, then one line is read.
        """
        # Load this barrel's offset table (term id -> byte position) on first use.
        if barrel_number not in offsets_cache:
            offset_path = self.barrel_dir / f"offsets_{barrel_number}.json"
            if offset_path.exists():
                with open(offset_path, encoding="utf-8") as file:
                    offsets_cache[barrel_number] = json.load(file)
            else:
                offsets_cache[barrel_number] = {}

        offset = offsets_cache[barrel_number].get(str(term_id))
        # No offset means a brand-new term: it has no postings yet.
        if offset is None:
            return []

        # Binary mode because the offset counts bytes, not characters.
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
        # Same dict that _read_postings loaded, so untouched terms keep their offsets.
        offsets = offsets_cache.get(barrel_number, {})

        self.barrel_dir.mkdir(parents=True, exist_ok=True)
        # "ab" = append bytes: we only ever add lines at the end of the barrel.
        with open(barrel_path, "ab") as file:
            for term_id in sorted(term_postings, key=int):
                # tell() is the byte position where this term's new line will start.
                offsets[str(term_id)] = file.tell()
                line = json.dumps(
                    {"term_id": int(term_id), "postings": term_postings[term_id]},
                    ensure_ascii=False, separators=(",", ":"),
                )
                file.write(line.encode("utf-8") + b"\n")

        # Swap in the updated offset table only after the new lines are on disk.
        atomic_write_json(offset_path, offsets, indent=None)

    def add_game(self, game):
        """
        Add one game dictionary to the existing index.

        Returns the new internal document ID.

        Steps: validate the game, load the small index files, reject duplicate ids,
        tokenize, extend the lexicon, build the forward-index entry and the new postings,
        then save everything.  The order of the saves matters (see the comment below).
        Raises TypeError/ValueError for bad input and RuntimeError if the index files
        disagree with each other.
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

        # Load the small index files into memory (the big ones stay on disk).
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

        # The document count must match the per-document tables; a mismatch means a
        # previous add stopped halfway.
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

        # word -> list of positions where it occurs in this game's text.
        term_positions = defaultdict(list)

        # New words get ids after the current largest term id.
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

        # Group updates by barrel so each barrel's offset table is written once
        # (new postings are appended to the barrel file, see _append_terms).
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

            # Barrels hold a fixed number of term ids (1000 by default): ids 1-1000 go to
            # barrel 0, 1001-2000 to barrel 1, and so on.
            barrel_number = (
                (term_id - 1) // stats["terms_per_barrel"]
            )

            touched = updated_barrels.setdefault(barrel_number, {})

            # First time we see this term: fetch its existing postings, then add ours.
            if str(term_id) not in touched:
                touched[str(term_id)] = self._read_postings(
                    barrel_number, term_id, offsets_cache
                )

            touched[str(term_id)].append([doc_id, frequency])

        # Update the numbers BM25 needs (document count, average length).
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
        # If we crash earlier, stats.json still describes the old index.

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

        # Small whole-file tables are replaced atomically (temp file, then swap).
        atomic_write_json(offsets_path, doc_offsets, indent=None)
        atomic_write_json(lengths_path, document_lengths, indent=None)
        atomic_write_json(lexicon_path, lexicon, indent=None)

        # Append the new postings to each touched barrel (and refresh its offset table).
        for barrel_number, term_postings in updated_barrels.items():
            self._append_terms(barrel_number, term_postings, offsets_cache)

        atomic_write_json(stats_path, stats)

        return doc_id

    def add_json_file(self, json_path):
        """Read one game from a JSON file (utf-8, BOM allowed) and add it.

        Input: path to a file holding one game object.  Output: the new doc id.
        """
        json_path = Path(json_path)

        with open(json_path, encoding="utf-8-sig") as file:
            game = json.load(file)

        return self.add_game(game)

    def add_text(self, title, description, game_id):
        """Add plain text as a game record: title, description and an id you choose.

        The other fields are left empty so the record has the same shape as a real game.
        Output: the new doc id (add_game raises ValueError if the id already exists).
        """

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