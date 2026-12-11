import json

import pytest

from backend.app.search_service import IndexSearchService
from backend.indexer.index_builder import build_index
from backend.search.glove import GloVeExpander
from backend.search.semantic import build_groups

GAMES = [
    {"id": "1", "title": "Zombie Siege", "description": "Survive the zombie apocalypse in a ruined city.",
     "short_description": "a", "release_year": 2020, "price": 1.0, "genres": ["Action"], "tags": [], "positive": 5, "negative": 0},
    {"id": "2", "title": "Night of the Undead", "description": "The undead rise and you must hold the farmhouse.",
     "short_description": "b", "release_year": 2019, "price": 1.0, "genres": ["Action"], "tags": [], "positive": 5, "negative": 0},
    {"id": "3", "title": "Tractor Days", "description": "Plant wheat and harvest it on your quiet farm.",
     "short_description": "c", "release_year": 2018, "price": 1.0, "genres": ["Simulation"], "tags": [], "positive": 5, "negative": 0},
]

# zombie and undead point the same way; farm is far from both.
VECTORS = {
    "zombie": [1.0, 0.1, 0.0], "undead": [0.9, 0.2, 0.0], "farm": [0.0, 0.1, 1.0],
    "city": [0.1, 1.0, 0.0], "the": [0.5, 0.5, 0.5],
}


@pytest.fixture(scope="module")
def paths(tmp_path_factory):
    root = tmp_path_factory.mktemp("sem")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=root / "index")
    glove = root / "glove.txt"
    glove.write_text("\n".join(f"{word} " + " ".join(map(str, vec)) for word, vec in VECTORS.items()), encoding="utf-8")
    return root / "index", glove


def make_service(paths, use_glove=True):
    index_dir, glove = paths
    service = IndexSearchService(index_dir, glove_path=glove if use_glove else None)
    service.snapshot  # loads the index and starts reading the vectors
    service.wait_for_glove(10)
    return service


def test_expander_finds_the_nearest_word_by_cosine_similarity(paths):
    service = make_service(paths)
    expander = service._expander
    assert expander is not None
    assert expander.neighbours("zombie", k=3)[0][0] == "undead"
    assert expander.neighbours("farm", k=3) == []  # nothing close enough


def test_similar_word_games_come_after_the_exact_ones(paths):
    page = make_service(paths).search("zombie")
    assert [(row["id"], row["match"]) for row in page.results] == [("1", "exact"), ("2", "similar")]
    assert page.total == 2


def test_exact_results_are_the_same_with_or_without_glove(paths):
    with_glove = make_service(paths).search("zombie", semantic=False)
    without = make_service(paths, use_glove=False).search("zombie")
    assert [row["id"] for row in with_glove.results] == [row["id"] for row in without.results] == ["1"]


def test_every_query_word_needs_a_match_or_a_similar_word(paths):
    service = make_service(paths)
    assert [row["id"] for row in service.search("zombie city").results] == ["1"]
    assert service.search("undead farm").results == []  # no game has anything like both


def test_similar_matches_are_filled_in_only_for_short_result_lists(paths):
    service = make_service(paths)
    service.search("zombie")
    from backend.search import semantic
    assert semantic.FILL_BELOW > 2  # the tiny test catalogue is always "short"


def test_explain_shows_the_similar_words(paths):
    page = make_service(paths).search("zombie", explain=True)
    info = page.explain["semantic"]
    assert info["status"] == "ready"
    assert info["similar_words"] == {"zombie": ["undead"]}
    assert info["similar_matches"] == 1
    assert [row["match"] for row in page.results if "breakdown" in row] == ["exact"]


def test_missing_glove_file_means_keyword_search_only(paths):
    service = make_service(paths, use_glove=False)
    assert service.glove_status == "missing"
    assert [row["id"] for row in service.search("zombie").results] == ["1"]


def test_common_words_are_never_expanded(paths):
    index_dir, glove = paths
    expander = GloVeExpander({"the": 1, "zombie": 2, "undead": 3}, glove)
    assert build_groups(["the", "zombie"], expander)[0] == {"the": 1.0}


def test_subset_file_keeps_only_the_words_of_the_games(tmp_path):
    from backend.indexer.build_glove_subset import build_subset
    games = tmp_path / "g.jsonl"
    games.write_text(json.dumps(GAMES[0]) + "\n", encoding="utf-8")
    full = tmp_path / "full.txt"
    full.write_text("zombie 1.0001 0.1\nfarm 0.0 1.0\nthe 0.5 0.5\n", encoding="utf-8")
    out = tmp_path / "subset.txt"
    assert build_subset(games, full, out) == 1  # zombie only: 'farm' is not in the game, 'the' is a common word
    assert out.read_text(encoding="utf-8").split() == ["zombie", "1.000", "0.100"]
