import json

from backend.indexer.make_deploy_subset import pick_games, reviews


def write(path, games):
    path.write_text("\n".join(json.dumps(game) for game in games), encoding="utf-8")


def test_the_most_reviewed_games_are_picked_first(tmp_path):
    games = [
        {"id": "a", "positive": 5, "negative": 1},
        {"id": "b", "positive": 500, "negative": 100},
        {"id": "c"},                                   # no review counts at all
        {"id": "d", "positive": "30", "negative": None},  # text and missing values
    ]
    source = tmp_path / "g.jsonl"
    write(source, games)
    assert [game["id"] for game in pick_games(source, 3)] == ["b", "d", "a"]
    assert reviews({"positive": "x"}) == 0
