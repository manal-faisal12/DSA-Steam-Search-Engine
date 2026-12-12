import json

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.indexer.index_builder import build_index

GAMES = [
    {"id": "1", "title": "Space Tactics", "description": "Turn based space strategy with fleets and planets.",
     "short_description": "Tactical space combat", "release_year": 2021, "price": 9.99,
     "genres": ["Strategy"], "tags": ["Space"], "categories": [], "positive": 50, "negative": 5},
    {"id": "2", "title": "Farm Valley", "description": "Relaxing farming simulation with animals and crops.",
     "short_description": "Grow crops", "release_year": 2023, "price": 0.0,
     "genres": ["Simulation", "Casual"], "tags": ["Farming"], "categories": [], "positive": 900, "negative": 10},
    {"id": "3", "title": "Space Farm", "description": "Run a farm on a distant planet in space.",
     "short_description": "Farm among the stars", "release_year": 2019, "price": 19.5,
     "genres": ["Simulation"], "tags": ["Space", "Farming"], "categories": [], "positive": 10, "negative": 1},
]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("api")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    index_dir = root / "index"
    build_index(data_path=data, index_dir=index_dir)
    return TestClient(create_app(index_dir))


def titles(response):
    return [row["title"] for row in response.json()["results"]]


def test_health_reports_ready_before_index_is_loaded(tmp_path):
    response = TestClient(create_app(tmp_path / "missing")).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "index_loaded": False}


def test_search_returns_503_when_index_is_missing(tmp_path):
    response = TestClient(create_app(tmp_path / "missing")).get("/search", params={"query": "space"})
    assert response.status_code == 503


def test_search_uses_bm25_over_the_index(client):
    response = client.get("/search", params={"query": "space"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["engine"] == "bm25_barrels"
    assert payload["total"] == 2
    assert set(titles(response)) == {"Space Tactics", "Space Farm"}
    assert payload["results"][0]["score"] >= payload["results"][1]["score"]


def test_multi_word_query_requires_every_word(client):
    response = client.get("/search", params={"query": "space farm"})
    assert titles(response) == ["Space Farm"]


def test_common_words_are_searchable_as_the_handout_requires(client):
    # "Data structures and Algorithms" must match pages containing all of its words, including "and"
    response = client.get("/search", params={"query": "space strategy and planets"})
    assert titles(response) == ["Space Tactics"]
    only_stopword = client.get("/search", params={"query": "the"})
    assert only_stopword.json()["total"] == 1 and titles(only_stopword) == ["Space Farm"]


def test_punctuation_only_query_returns_nothing(client):
    response = client.get("/search", params={"query": "!!!"})
    assert response.status_code == 200 and response.json()["total"] == 0


def test_search_rejects_blank_query(client):
    assert client.get("/search", params={"query": ""}).status_code == 422


def test_genre_filter_is_case_insensitive(client):
    response = client.get("/search", params={"query": "farm", "genre": "simulation"})
    assert set(titles(response)) == {"Farm Valley", "Space Farm"}
    response = client.get("/search", params={"query": "farm", "genre": "Casual"})
    assert titles(response) == ["Farm Valley"]


def test_price_filter(client):
    response = client.get("/search", params={"query": "farm", "max_price": 0})
    assert titles(response) == ["Farm Valley"]
    response = client.get("/search", params={"query": "farm", "min_price": 10})
    assert titles(response) == ["Space Farm"]


def test_year_filter(client):
    response = client.get("/search", params={"query": "farm", "year_from": 2020})
    assert titles(response) == ["Farm Valley"]
    response = client.get("/search", params={"query": "farm", "year_to": 2019})
    assert titles(response) == ["Space Farm"]


def test_pagination_keeps_total_and_slices_results(client):
    first = client.get("/search", params={"query": "farm", "limit": 1, "offset": 0}).json()
    second = client.get("/search", params={"query": "farm", "limit": 1, "offset": 1}).json()
    assert first["total"] == second["total"] == 2
    assert len(first["results"]) == len(second["results"]) == 1
    assert first["results"][0]["id"] != second["results"][0]["id"]
    beyond = client.get("/search", params={"query": "farm", "offset": 5}).json()
    assert beyond["results"] == [] and beyond["total"] == 2


def test_cors_allows_configured_origin(client):
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_suggest_returns_ranked_prefix_matches(client):
    response = client.get("/suggest", params={"q": "spa"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["prefix"] == "spa"
    assert {row["text"] for row in payload["suggestions"]} >= {"Space Tactics", "Space Farm"}
    assert len(payload["suggestions"]) <= 5


def test_suggest_includes_tags_and_unknown_prefix_is_empty(client):
    kinds = {row["kind"] for row in client.get("/suggest", params={"q": "farm"}).json()["suggestions"]}
    assert "tag" in kinds
    assert client.get("/suggest", params={"q": "zzzz"}).json()["suggestions"] == []


def test_suggest_is_fast_and_validates_input(client):
    client.get("/suggest", params={"q": "s"})
    payload = client.get("/suggest", params={"q": "sp"}).json()
    assert payload["took_ms"] < 100
    assert client.get("/suggest", params={"q": ""}).status_code == 422
    assert client.get("/suggest", params={"q": "sp", "limit": 9}).status_code == 422


def test_suggest_returns_503_when_index_is_missing(tmp_path):
    response = TestClient(create_app(tmp_path / "missing")).get("/suggest", params={"q": "sp"})
    assert response.status_code == 503


def wait_for_job(client, job_id, timeout=20):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/games/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError("indexing job did not finish")


@pytest.fixture
def writable_client(tmp_path):
    data = tmp_path / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    index_dir = tmp_path / "index"
    build_index(data_path=data, index_dir=index_dir)
    return TestClient(create_app(index_dir))


def test_added_game_becomes_searchable_and_suggestible(writable_client):
    client = writable_client
    assert client.get("/search", params={"query": "quokka"}).json()["total"] == 0
    response = client.post("/games", json={"games": [{
        "title": "Quokka Quest", "description": "Befriend a cheerful quokka on a sunny island.",
        "genres": ["Adventure"], "price": 4.5, "release_year": 2024,
    }]})
    assert response.status_code == 202
    job = wait_for_job(client, response.json()["job_id"])
    assert job["status"] == "done" and job["added"] == 1
    found = client.get("/search", params={"query": "quokka"}).json()
    assert found["total"] == 1 and found["results"][0]["title"] == "Quokka Quest"
    assert client.get("/suggest", params={"q": "quok"}).json()["suggestions"][0]["text"] == "Quokka Quest"
    # the original games are still found, and new content respects filters
    assert client.get("/search", params={"query": "space"}).json()["total"] == 2
    assert client.get("/search", params={"query": "quokka", "genre": "Adventure"}).json()["total"] == 1


def test_duplicate_id_is_reported_as_job_error(writable_client):
    client = writable_client
    body = {"games": [{"id": "dup-1", "title": "Same", "description": "First copy of the game."}]}
    assert wait_for_job(client, client.post("/games", json=body).json()["job_id"])["status"] == "done"
    second = wait_for_job(client, client.post("/games", json=body).json()["job_id"])
    assert second["status"] == "error" and "already exists" in second["error"]


def test_add_games_validates_input(writable_client):
    client = writable_client
    assert client.post("/games", json={"games": []}).status_code == 422
    assert client.post("/games", json={"games": [{"title": " ", "description": "x"}]}).status_code == 422
    assert client.get("/games/jobs/nope").status_code == 404


def test_search_has_no_explain_data_by_default(client):
    payload = client.get("/search", params={"query": "space"}).json()
    assert payload["explain"] is None
    assert all(row["breakdown"] is None for row in payload["results"])


def test_explain_flag_returns_lookup_details_and_breakdowns(client):
    payload = client.get("/search", params={"query": "space farm", "explain": "true"}).json()
    info = payload["explain"]
    assert [t["term"] for t in info["terms"]] == ["space", "farm"]
    assert info["matches"] == payload["total"] == 1
    assert info["postings_scanned"] >= 2
    assert {"tokenize_ms", "rank_ms", "fetch_ms", "explain_ms"} <= set(info)
    row = payload["results"][0]
    bonuses = sum(item["score"] for item in row["breakdown"]["bonuses"])
    assert abs(row["breakdown"]["bm25"] + bonuses - row["score"]) < 1e-2  # BM25 plus the metadata bonuses
    assert [part["term"] for part in row["breakdown"]["terms"]] == ["space", "farm"]


def test_explain_respects_filters_and_pagination(client):
    payload = client.get("/search", params={"query": "farm", "explain": "true", "genre": "Casual", "limit": 1}).json()
    assert payload["explain"]["filters_applied"] is True
    assert payload["total"] == 1 and payload["results"][0]["title"] == "Farm Valley"


def test_search_suggests_a_correction_for_a_typo(client):
    payload = client.get("/search", params={"query": "spase tactics"}).json()
    assert payload["total"] == 0
    assert payload["did_you_mean"] == "space tactics"


def test_search_without_typo_has_no_suggestion(client):
    assert client.get("/search", params={"query": "space"}).json()["did_you_mean"] is None


def test_suggestion_is_not_repeated_on_later_pages(client):
    payload = client.get("/search", params={"query": "spase", "offset": 10}).json()
    assert payload["did_you_mean"] is None


def test_warm_up_loads_the_index_in_the_background(tmp_path):
    import time
    data = tmp_path / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=tmp_path / "index")
    service = create_app(tmp_path / "index", warm_up=True).state.search_service
    for _ in range(100):
        if service.loaded:
            break
        time.sleep(0.05)
    assert service.loaded
