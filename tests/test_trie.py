import json

from backend.search.trie import AutocompleteTrie, Suggestion, build_trie, normalize_prefix


def test_normalize_prefix_folds_accents_and_punctuation():
    assert normalize_prefix("Pokémon: Scarlet") == "pokemon scarlet"


def test_trie_returns_highest_popularity_prefix_matches():
    trie = AutocompleteTrie()
    trie.add(Suggestion("Space Traders", "game", 10))
    trie.add(Suggestion("Space Engineers", "game", 30))
    trie.add(Suggestion("Space", "tag", 100))
    assert [item.value for item in trie.suggest("spac")] == ["Space", "Space Engineers", "Space Traders"]


def test_trie_round_trip(tmp_path):
    trie = AutocompleteTrie()
    trie.add(Suggestion("Deep Rock Galactic", "game", 99))
    output = tmp_path / "trie.json"
    trie.save(output)
    assert [item.value for item in AutocompleteTrie.load(output).suggest("deep")] == ["Deep Rock Galactic"]


def test_build_trie_includes_titles_and_aggregates_tags(tmp_path):
    dataset = tmp_path / "games.jsonl"
    dataset.write_text("\n".join(json.dumps(item) for item in [
        {"title": "Alpha Force", "positive": 8, "recommendations": 2, "tags": ["Space"]},
        {"title": "Beta Force", "positive": 4, "recommendations": 1, "tags": ["Space"]},
    ]) + "\n", encoding="utf-8")
    trie = build_trie(dataset)
    assert [item.value for item in trie.suggest("alpha")] == ["Alpha Force"]
    assert trie.suggest("space")[0].popularity == 15
