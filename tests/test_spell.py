import pytest

from backend.search.spell import SpellChecker, edit_distance


@pytest.mark.parametrize("a, b, expected", [
    ("space", "space", 0),
    ("space", "spase", 1),     # replace
    ("space", "spce", 1),      # delete
    ("space", "spaace", 1),    # insert
    ("space", "sapce", 1),     # swap neighbours counts as one edit
    ("kitten", "sitting", 3),
    ("", "abc", 3),
])
def test_edit_distance(a, b, expected):
    assert edit_distance(a, b, limit=5) == expected


def test_edit_distance_gives_up_beyond_the_limit():
    assert edit_distance("zombie", "apocalypse", limit=2) == 3
    assert edit_distance("abcdef", "uvwxyz", limit=1) == 2


def test_edit_distance_is_symmetric():
    assert edit_distance("farming", "framing", 4) == edit_distance("framing", "farming", 4)


WORDS = ["space", "spade", "farm", "farming", "zombie", "zombies", "apocalypse", "strategy", "simulation"]


def test_known_words_need_no_correction():
    assert SpellChecker(WORDS).candidates("farm") == [("farm", 0)]


def test_finds_close_words_closest_first():
    found = SpellChecker(WORDS).candidates("spase")
    assert found[0][1] == 1
    assert {word for word, _ in found} == {"space", "spade"}


def test_long_words_allow_two_mistakes():
    checker = SpellChecker(WORDS)
    assert checker.candidates("apocalpse")[0] == ("apocalypse", 1)
    assert checker.candidates("apokalypse")[0] == ("apocalypse", 1)
    assert checker.candidates("apokalipse")[0] == ("apocalypse", 2)
    assert checker.candidates("strtegi")[0][0] == "strategy"


def test_short_words_allow_only_one_mistake():
    assert SpellChecker(WORDS).candidates("spxxe") == []


def test_nothing_is_suggested_for_gibberish():
    assert SpellChecker(WORDS).candidates("qwertyuiop") == []
    assert SpellChecker(WORDS).candidates("q") == []


def test_best_prefers_the_more_common_word_among_equal_distances():
    checker = SpellChecker(WORDS)
    counts = {"space": 90, "spade": 3}
    assert checker.best("spase", lambda w: counts.get(w, 0)) == "space"
    assert checker.best("qwertyuiop", lambda w: 1) is None
