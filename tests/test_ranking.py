import json

import pytest

from backend.app.search_service import IndexSearchService
from backend.indexer.index_builder import build_index
from backend.search.ranking import (
    BONUS_CAP, Signals, bonus_parts, multiplier, query_words, rerank, signals_from_game,
)

GAMES = [
    # More "dragon" in the text, but not in the title and few reviews: the better BM25 match.
    {"id": "1", "title": "Dungeon Crawler", "description": "A dragon appears. Dragon dragon dragon: fight the dragon in the dungeon.",
     "short_description": "x", "release_year": 2005, "price": 5.0, "genres": ["Action"], "tags": ["Dungeon"],
     "positive": 1, "negative": 0},
    # One mention, but it is in the title, the tags, the game is recent and has many reviews.
    {"id": "2", "title": "Dragon Keep", "description": "A knight guards a keep against a dragon at night in winter.",
     "short_description": "y", "release_year": 2025, "price": 5.0, "genres": ["Action"], "tags": ["Dragon", "Knight"],
     "positive": 5000, "negative": 100},
]


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    root = tmp_path_factory.mktemp("rank")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=root / "index")
    return IndexSearchService(root / "index")


def ids(page):
    return [row["id"] for row in page.results]


def test_plain_bm25_prefers_the_game_that_repeats_the_word(service):
    assert ids(service.search("dragon", boost=False))[0] == "1"


def test_metadata_bonuses_lift_the_title_match_with_many_reviews(service):
    assert ids(service.search("dragon"))[0] == "2"


def test_boost_changes_the_order_but_not_the_set_of_results(service):
    assert sorted(ids(service.search("dragon"))) == sorted(ids(service.search("dragon", boost=False)))
    assert service.search("dragon").total == service.search("dragon", boost=False).total


def test_each_signal_is_between_zero_and_one():
    signals = signals_from_game(GAMES[1])
    parts = bonus_parts(signals, ["dragon", "keep"], max_popularity=signals.popularity)
    assert parts["title"] == 1.0 and parts["popularity"] == 1.0
    assert all(0.0 <= value <= 1.0 for value in parts.values())
    assert 1.0 <= multiplier(parts) <= 1.0 + BONUS_CAP


def test_common_words_do_not_count_as_a_title_match():
    assert query_words(["the", "dragon", "and", "keep"]) == ["dragon", "keep"]
    assert query_words(["the", "and"]) == ["the", "and"]  # nothing else to match on


def test_missing_year_and_reviews_give_no_bonus():
    bare = signals_from_game({"title": "Thing"})
    parts = bonus_parts(bare, ["zzz"], max_popularity=10.0)
    assert parts == {"title": 0.0, "tags": 0.0, "popularity": 0.0, "recency": 0.0}


def test_rerank_keeps_matches_below_the_depth_in_bm25_order():
    plain = Signals(frozenset(), frozenset(), 0.0, None)
    strong = Signals(frozenset({"x"}), frozenset({"x"}), 5.0, 2025)
    ranked = [(0, 3.0), (1, 2.9), (2, 2.0), (3, 1.0)]
    out = rerank(ranked, [plain, strong, plain, plain], ["x"], max_popularity=5.0, depth=2)
    assert [doc for doc, _ in out] == [1, 0, 2, 3]


def test_the_explain_panel_lists_every_bonus_and_it_adds_up(service):
    page = service.search("dragon", explain=True)
    row = page.results[0]
    names = [item["name"] for item in row["breakdown"]["bonuses"]]
    assert names == ["title", "tags", "popularity", "recency"]
    total = row["breakdown"]["bm25"] + sum(item["score"] for item in row["breakdown"]["bonuses"])
    assert total == pytest.approx(row["score"], abs=1e-2)
    assert page.explain["boosted"] is True


def test_filters_still_apply_with_boost(service):
    assert ids(service.search("dragon", filters=__import__("backend.app.search_service", fromlist=["SearchFilters"]).SearchFilters(year_to=2010))) == ["1"]
