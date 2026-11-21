from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.search.trie import AutocompleteTrie, Suggestion


def test_autocomplete_endpoint_returns_persisted_trie_results(tmp_path):
    trie = AutocompleteTrie()
    trie.add(Suggestion("Space Engineers", "game", 30))
    trie.add(Suggestion("Space", "tag", 10))
    path = tmp_path / "trie.json"
    trie.save(path)
    client = TestClient(create_app(tmp_path / "missing.jsonl", path))

    response = client.get("/autocomplete", params={"prefix": "spac", "limit": 3})

    assert response.status_code == 200
    assert response.json() == {
        "prefix": "spac",
        "suggestions": [
            {"value": "Space Engineers", "kind": "game"},
            {"value": "Space", "kind": "tag"},
        ],
    }


def test_autocomplete_endpoint_validates_limit(tmp_path):
    client = TestClient(create_app(tmp_path / "missing.jsonl", tmp_path / "missing-trie.json"))
    assert client.get("/autocomplete", params={"prefix": "space", "limit": 2}).status_code == 422
