import json

import pytest

from backend.app.search_service import IndexSearchService
from backend.indexer.index_builder import build_index
from tests.test_app import GAMES


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    root = tmp_path_factory.mktemp("service")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=root / "index")
    return IndexSearchService(root / "index")


def test_search_reports_time_spent_in_each_phase(service):
    page = service.search("space")
    assert set(page.timings) == {"tokenize_ms", "rank_ms", "fetch_ms"}
    assert all(value >= 0 for value in page.timings.values())
    assert sum(page.timings.values()) <= page.took_ms + 0.5


def test_describe_term_locates_a_word_in_the_barrels(service):
    from backend.app.search_service import describe_term
    index = service.index
    info = describe_term(index, "space", from_cache=False)
    assert info["in_index"] is True
    assert info["doc_freq"] == 2
    assert info["barrel"] == (info["term_id"] - 1) // index.stats["terms_per_barrel"]
    assert info["byte_offset"] is not None and info["byte_offset"] >= 0
    assert info["idf"] > 0


def test_describe_term_handles_unknown_words(service):
    from backend.app.search_service import describe_term
    info = describe_term(service.index, "nonexistentword", from_cache=False)
    assert info["in_index"] is False and info["doc_freq"] == 0 and info["barrel"] is None


def test_score_breakdown_adds_up_to_the_ranker_score(service):
    from backend.app.search_service import score_breakdown
    index = service.index
    terms = ["space", "farm"]
    ranked = index.ranker.search(terms, top_k=None, require_all=False)
    breakdown = score_breakdown(index, terms, [doc_id for doc_id, _ in ranked])
    assert ranked
    for doc_id, score in ranked:
        detail = breakdown[doc_id]
        assert detail["bm25"] == pytest.approx(score, abs=1e-3)
        assert {part["term"] for part in detail["terms"]} <= set(terms)
        assert all(part["tf"] >= 1 and part["score"] > 0 for part in detail["terms"])
        assert detail["doc_length"] == index.doc_lengths[doc_id]


def test_explain_is_off_by_default(service):
    page = service.search("space")
    assert page.explain is None
    assert all("breakdown" not in row for row in page.results)


def test_explain_describes_the_lookup_and_each_result(service):
    page = service.search("space farm", explain=True)
    info = page.explain
    assert [t["term"] for t in info["terms"]] == ["space", "farm"]
    assert info["matches"] == page.total == 1
    assert info["postings_scanned"] == sum(t["doc_freq"] for t in info["terms"])
    assert info["index_docs"] == 3
    row = page.results[0]
    extra = sum(item["score"] for item in row["breakdown"]["bonuses"])
    assert row["breakdown"]["bm25"] + extra == pytest.approx(row["score"], abs=1e-2)
    assert {part["term"] for part in row["breakdown"]["terms"]} == {"space", "farm"}


def test_explain_reports_cache_use_and_barrel_reads(tmp_path_factory):
    root = tmp_path_factory.mktemp("cache")
    data = root / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=root / "index")
    fresh = IndexSearchService(root / "index")
    first = fresh.search("space", explain=True).explain
    second = fresh.search("space", explain=True).explain
    assert first["cache_hits"] == 0 and first["barrels_read"] == [0]
    assert second["cache_hits"] == 1 and second["barrels_read"] == []


def test_explain_for_a_query_with_no_words(service):
    page = service.search("!!!", explain=True)
    assert page.total == 0 and page.explain["terms"] == []


def test_explain_lists_common_words_like_any_other_word(service):
    page = service.search("space and", explain=True)
    assert [t["term"] for t in page.explain["terms"]] == ["space", "and"]
    assert page.total == 1

def test_did_you_mean_corrects_a_typo_that_finds_games(service):
    page = service.search("spase")
    assert page.total == 0 and page.did_you_mean == "space"


def test_did_you_mean_fixes_every_misspelled_word(service):
    assert service.search("spase farn").did_you_mean == "space farm"


def test_no_suggestion_when_the_search_already_has_results(service):
    assert service.search("space").did_you_mean is None


def test_no_suggestion_for_gibberish(service):
    assert service.search("qwertyuiopx").did_you_mean is None


def test_no_suggestion_when_all_words_are_spelled_right(service):
    # both words exist, but no single game contains both "strategy" and "animals"
    page = service.search("strategy animals")
    assert page.total == 0 and page.did_you_mean is None


def test_suggestion_must_respect_the_filters(service):
    from backend.app.search_service import SearchFilters
    # "spase" -> "space" exists, but only in strategy/simulation games, not in Casual ones
    page = service.search("spase", filters=SearchFilters(genre="Casual"))
    assert page.did_you_mean is None


def test_an_older_index_built_without_stopwords_is_still_queried_without_them(tmp_path, monkeypatch):
    import backend.indexer.index_builder as builder
    monkeypatch.setattr(builder, "REMOVE_STOPWORDS", True)
    data = tmp_path / "games.jsonl"
    data.write_text("\n".join(json.dumps(game) for game in GAMES), encoding="utf-8")
    build_index(data_path=data, index_dir=tmp_path / "index")
    old = IndexSearchService(tmp_path / "index")
    assert old.index.stats["stopwords_removed"] is True
    # "and" is not in this index, so the query must ignore it instead of matching nothing
    assert old.search("space and").total == 2


def test_new_indexes_record_that_stopwords_are_kept(service):
    assert service.index.stats["stopwords_removed"] is False


def test_results_carry_the_banner_address(tmp_path):
    from backend.indexer.index_builder import build_index
    game = {"id": "7", "title": "Banner Game", "description": "a banner test game " * 10, "short_description": "x",
            "release_year": 2020, "price": 1.0, "genres": [], "tags": [], "header_image": "https://example.com/b.jpg"}
    data = tmp_path / "g.jsonl"
    data.write_text(json.dumps(game), encoding="utf-8")
    build_index(data_path=data, index_dir=tmp_path / "i")
    assert IndexSearchService(tmp_path / "i").search("banner").results[0]["header_image"] == "https://example.com/b.jpg"
