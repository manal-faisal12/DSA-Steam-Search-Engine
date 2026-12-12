import json

import pytest

from backend.app.main import create_app
from backend.app.search_service import IndexSearchService, SearchFilters
from backend.indexer.index_builder import build_index
from backend.search.query_parser import parse_query
from fastapi.testclient import TestClient

GAMES = [
    {"id": "a", "title": "Zombie City", "description": "Survive the zombie horde in a ruined city with friends.",
     "short_description": "a", "release_year": 2020, "price": 1.0, "genres": ["Action"], "tags": [], "positive": 5, "negative": 0},
    {"id": "b", "title": "Zombie Town", "description": "A quiet town where a zombie outbreak starts. Survival horror.",
     "short_description": "b", "release_year": 2015, "price": 1.0, "genres": ["Action", "Horror"], "tags": [], "positive": 5, "negative": 0},
    {"id": "c", "title": "Garden Days", "description": "Grow a garden and relax in your quiet town.",
     "short_description": "c", "release_year": 2018, "price": 1.0, "genres": ["Simulation"], "tags": [], "positive": 5, "negative": 0},
    {"id": "d", "title": "Farm Friends", "description": "Run a farm with friendly animals.",
     "short_description": "d", "release_year": 2018, "price": 1.0, "genres": ["Simulation"], "tags": [], "positive": 5, "negative": 0},
    {"id": "e", "title": "Ruined Kingdom", "description": "Rebuild a ruined city of the old kingdom with friends.",
     "short_description": "e", "release_year": 2019, "price": 1.0, "genres": ["Strategy"], "tags": [], "positive": 5, "negative": 0},
]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("ops")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=root / "index")
    return root / "index"


@pytest.fixture(scope="module")
def service(built):
    return IndexSearchService(built)


def ids(page):
    return sorted(row["id"] for row in page.results)


# ---- parser -------------------------------------------------------------
def test_parser_reads_required_or_and_excluded_words():
    parsed = parse_query("zombie city OR town -fps")
    assert (parsed.required, parsed.groups, parsed.excluded) == (["zombie"], [["city", "town"]], ["fps"])
    assert parsed.positive_words == ["zombie", "city", "town"]


def test_parser_ignores_lowercase_or_and_hyphens_inside_words():
    assert not parse_query("half-life or portal").has_operators
    assert parse_query("half-life or portal").required == ["half", "life", "or", "portal"]


def test_parser_chains_several_alternatives():
    assert parse_query("cat OR dog OR bird").groups == [["cat", "dog", "bird"]]


def test_a_leading_or_and_a_bare_dash_are_ignored():
    assert not parse_query("OR cat - dog").has_operators


# ---- search -------------------------------------------------------------
def test_minus_removes_games_with_that_word(service):
    assert ids(service.search("zombie")) == ["a", "b"]
    assert ids(service.search("zombie -survival")) == ["a"]


def test_or_matches_either_word(service):
    assert ids(service.search("garden OR farm")) == ["c", "d"]


def test_or_group_is_combined_with_required_words(service):
    assert ids(service.search("zombie city OR town")) == ["a", "b"]
    assert ids(service.search("quiet city OR farm")) == []
    assert ids(service.search("friends city OR kingdom")) == ["a", "e"]


def test_a_game_with_both_alternatives_ranks_first(service):
    page = service.search("ruined city OR kingdom")
    assert page.results[0]["id"] == "e"


def test_only_excluded_words_finds_nothing(service):
    page = service.search("-zombie")
    assert page.total == 0 and page.results == []


def test_filters_work_with_operators(service):
    page = service.search("zombie -horror", filters=SearchFilters(year_from=2016))
    assert ids(page) == ["a"]


def test_plain_queries_do_not_use_the_operator_path(service):
    page = service.search("zombie", explain=True)
    assert page.explain.get("operators") is None


def test_explain_lists_the_operators_and_still_adds_up(service):
    page = service.search("zombie city OR town -fps", explain=True)
    assert page.explain["operators"] == {"required": ["zombie"], "any_of": [["city", "town"]], "excluded": ["fps"]}
    row = page.results[0]
    total = row["breakdown"]["bm25"] + sum(item["score"] for item in row["breakdown"]["bonuses"])
    assert total == pytest.approx(row["score"], abs=1e-2)


def test_pagination_total_counts_all_matches(service):
    page = service.search("zombie OR garden OR farm", limit=1)
    assert page.total == 4 and len(page.results) == 1


# ---- more like this ---------------------------------------------------------
def test_more_like_this_finds_games_with_the_same_words_and_genre(service):
    found = service.similar_to("a", limit=3)
    assert found["results"][0]["id"] == "b"      # zombie + same genre
    assert "a" not in [row["id"] for row in found["results"]]   # never the game itself
    assert all(row["match"] == "like" for row in found["results"])
    assert "zombie" in found["shared_words"]


def test_more_like_this_unknown_id(service):
    with pytest.raises(KeyError):
        service.similar_to("nope")


def test_similar_endpoint(built):
    client = TestClient(create_app(built))
    response = client.get("/games/a/similar", params={"limit": 2})
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Zombie City" and len(body["results"]) == 2
    assert client.get("/games/missing/similar").status_code == 404


def test_search_endpoint_accepts_operators(built):
    client = TestClient(create_app(built))
    body = client.get("/search", params={"query": "zombie -survival"}).json()
    assert [row["id"] for row in body["results"]] == ["a"]
