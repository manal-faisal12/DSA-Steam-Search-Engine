import json

import pytest

from backend.indexer.dynamic_indexer import DynamicIndexer
from backend.indexer.index_builder import build_index
from backend.indexer.index_reader import GameSearchIndex

BASE = [
    {"id": "1", "title": "Alpha Farm", "description": "A calm farm with many animals and crops.", "release_year": 2020, "price": 1.0, "genres": ["Simulation"], "tags": []},
    {"id": "2", "title": "Beta Quest", "description": "A long quest across a farm in the north.", "release_year": 2021, "price": 2.0, "genres": ["RPG"], "tags": []},
]


@pytest.fixture()
def index_dir(tmp_path):
    data = tmp_path / "g.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in BASE), encoding="utf-8")
    build_index(data_path=data, index_dir=tmp_path / "index")
    return tmp_path / "index"


def new_game(game_id, text):
    return {"id": game_id, "title": f"Game {game_id}", "description": text, "release_year": 2024, "price": 0.0, "genres": [], "tags": []}


def test_old_and_new_postings_both_survive_several_adds(index_dir):
    indexer = DynamicIndexer(index_dir)
    indexer.add_game(new_game("3", "farm robots in space"))
    indexer.add_game(new_game("4", "farm of unicorns"))
    index = GameSearchIndex(index_dir)
    farm = {doc for doc, _ in index.barrels.get_postings("farm")}
    assert farm == {0, 1, 2, 3}                       # two built games and two added ones
    assert {doc for doc, _ in index.barrels.get_postings("unicorns")} == {3}   # a new word
    assert [row["id"] for row in index.search("farm robots")] == ["3"]   # AND search sees the new game


def test_an_add_appends_instead_of_rewriting_the_barrel(index_dir):
    barrel = index_dir / "barrels" / "barrel_0.jsonl"
    before = barrel.read_bytes()
    DynamicIndexer(index_dir).add_game(new_game("3", "farm and crops"))
    after = barrel.read_bytes()
    assert after.startswith(before)                    # the old bytes are untouched, new lines come after
    assert len(after) > len(before)


def test_offset_tables_point_at_the_right_term(index_dir):
    DynamicIndexer(index_dir).add_game(new_game("3", "farm cats"))
    for offsets_file in (index_dir / "barrels").glob("offsets_*.json"):
        number = offsets_file.stem.split("_")[1]
        offsets = json.loads(offsets_file.read_text(encoding="utf-8"))
        with open(index_dir / "barrels" / f"barrel_{number}.jsonl", "rb") as handle:
            for term_id, offset in offsets.items():
                handle.seek(offset)
                assert json.loads(handle.readline())["term_id"] == int(term_id)


def test_duplicate_ids_are_still_rejected(index_dir):
    with pytest.raises(ValueError):
        DynamicIndexer(index_dir).add_game(new_game("1", "anything here"))
    DynamicIndexer(index_dir).add_game(new_game("11", "id 1 is only part of this id"))  # "1" appears inside "11": not a duplicate


def test_service_sees_an_added_game_in_search_autocomplete_and_similar(index_dir):
    from backend.app.search_service import IndexSearchService
    service = IndexSearchService(index_dir)
    assert [row["title"] for row in service.search("quokka").results] == []
    before = service.snapshot
    job = service.submit_games([new_game("9", "A quokka runs a farm in the sun.") | {"title": "Quokka Ranch"}])
    for _ in range(100):
        if service.job(job)["status"] not in ("queued", "running"):
            break
        __import__("time").sleep(0.05)
    assert service.job(job)["status"] == "done"
    assert [row["title"] for row in service.search("quokka").results] == ["Quokka Ranch"]
    assert service.suggest("quok")[0]["text"] == "Quokka Ranch"
    assert service.similar_to("9")["results"], "the new game can be used for more-like-this"
    assert service.snapshot is not before and len(before.meta) == 2  # the old snapshot was left alone
    assert service.snapshot.trie is before.trie                        # the big trie is reused, not rebuilt
