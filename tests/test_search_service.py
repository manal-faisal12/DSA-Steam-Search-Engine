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
    assert row["breakdown"]["bm25"] == pytest.approx(row["score"], abs=1e-3)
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


def test_explain_for_a_stopword_only_query(service):
    page = service.search("the", explain=True)
    assert page.total == 0 and page.explain["terms"] == []
