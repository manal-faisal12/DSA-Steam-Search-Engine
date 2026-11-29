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
