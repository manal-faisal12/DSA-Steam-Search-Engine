
from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_manual_form_loads(temporary_index):
    app = create_app(temporary_index)
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 200
    assert "Add a New Game" in response.text
    assert 'name="game_id"' in response.text
    assert 'name="title"' in response.text
    assert 'name="description"' in response.text


def test_manual_form_adds_searchable_game(temporary_index):
    app = create_app(temporary_index)
    client = TestClient(app)

    response = client.post(
        "/games",
        data={
            "game_id": "manual-test-001",
            "title": "Galaxy Explorer",
            "description": (
                "Explore mysterious galaxies and discover "
                "distant planets."
            ),
        },
    )

    assert response.status_code == 200
    assert "Game added successfully" in response.text

    search_response = client.get(
        "/search",
        params={"q": "mysterious galaxies"},
    )

    assert search_response.status_code == 200

    results = search_response.json()["results"]

    assert len(results) > 0
    assert results[0]["id"] == "manual-test-001"
    assert results[0]["title"] == "Galaxy Explorer"


def test_manual_form_rejects_duplicate_id(temporary_index):
    app = create_app(temporary_index)
    client = TestClient(app)

    game_data = {
        "game_id": "duplicate-manual-001",
        "title": "Test Galaxy",
        "description": "Explore a galaxy full of planets.",
    }

    first_response = client.post("/games", data=game_data)
    second_response = client.post("/games", data=game_data)

    assert first_response.status_code == 200
    assert second_response.status_code == 400
    assert "already exists" in second_response.text
