"""Search service that connects the API to the file-based BM25 index.

The service owns no ranking logic.  It tokenizes the query exactly like the
indexer does, asks the BM25 ranker for matches, applies optional metadata
filters and slices out one page of results.

MAP OF THIS FILE (read top to bottom; each part is marked with a "----" divider comment):
  1. SearchFilters / DocMeta ........ genre, price and year filters using small in-RAM facts.
  2. _Snapshot ...................... everything a search needs, published as ONE object.
  3. _extend_snapshot / _load_snapshot  building a snapshot at start-up and after each add.
  4. _settle_memory ................. gc.freeze(): stops garbage-collector pauses on big data.
  5. IndexSearchService ............. the class the API calls:
       - snapshot / reload ........... lazy load, and swap in a new snapshot atomically
       - GloVe loader, warm_up ....... word vectors load in the background; common queries
                                       are run once at start so the first real search is fast
       - submit_games / _run_job ..... adding games on ONE writer thread, never blocking search
       - suggest ..................... autocomplete (big trie + small trie of added games)
       - search ...................... tokenize -> BM25 (AND) -> metadata re-rank
                                       -> similar-word fill (only below 20 exact) -> one page
       - similar_to .................. "find similar games"
  6. _to_result / _explain_summary .. turn raw ids and scores into the JSON the page shows.

KEY IDEA: searches never wait for writers. A search grabs ONE snapshot reference and works
only on it. An add updates files on disk, builds a NEW snapshot, then swaps it in with a
single assignment, so a search sees either the old or the new version, never half of one.
"""

from __future__ import annotations

import gc
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from backend.indexer.dynamic_indexer import DynamicIndexer
from backend.indexer.index_reader import GameSearchIndex
from backend.search.bm25 import idf
from backend.search.operators import search_with_operators
from backend.search.query_parser import ParsedQuery, parse_query
from backend.search.similar import games_like, genre_bonus, key_words
from backend.search.glove import GLOVE_PATH, SUBSET_PATH, GloVeExpander
from backend.search.ranking import Signals, explain_bonuses, rerank, signals_from_game
from backend.search.semantic import FILL_BELOW, build_groups, similar_matches
from backend.search.spell import SpellChecker
from backend.search.trie import AutocompleteTrie, build_trie
from backend.tokenizer.tokenizer import tokenize


class IndexUnavailableError(RuntimeError):
    """Raised when the search index has not been built yet."""


@dataclass(frozen=True)
class SearchFilters:
    """The optional filters from the page: genre, price range and release-year range.
    Each is None when unused. They are checked against DocMeta, so no disk reads happen."""
    genre: str | None = None
    min_price: float | None = None
    max_price: float | None = None
    year_from: int | None = None
    year_to: int | None = None

    @property
    def active(self) -> bool:
        """True when at least one filter is set (lets a plain search skip filtering)."""
        return any(value is not None for value in (
            self.genre, self.min_price, self.max_price, self.year_from, self.year_to,
        ))

    def matches(self, meta: "DocMeta") -> bool:
        """True when a game passes every filter that is set."""
        if self.genre is not None and self.genre.casefold() not in meta.genres:
            return False
        if self.min_price is not None and meta.price < self.min_price:
            return False
        if self.max_price is not None and meta.price > self.max_price:
            return False
        if self.year_from is not None or self.year_to is not None:
            if meta.year is None:
                return False
            if self.year_from is not None and meta.year < self.year_from:
                return False
            if self.year_to is not None and meta.year > self.year_to:
                return False
        return True


class DocMeta(NamedTuple):
    """The few fields filters need, kept in RAM so filtering never reads the disk."""

    year: int | None
    price: float
    genres: frozenset[str]


@dataclass
class _Snapshot:
    """Everything a search needs, published together so a swap is one assignment."""

    index: GameSearchIndex
    trie: AutocompleteTrie
    meta: list[DocMeta | None]
    signals: list[Signals | None]  # title, tags, popularity and year of every game, for ranking
    max_popularity: float = 0.0
    ids: dict[str, int] = field(default_factory=dict)  # game id -> doc id, for more-like-this
    added: list[dict[str, Any]] = field(default_factory=list)  # games added since the trie was built
    added_trie: AutocompleteTrie | None = None  # small trie of those games, so their titles autocomplete at once
    spell: SpellChecker | None = None  # built the first time a search finds nothing


def _slim(game: dict[str, Any]) -> dict[str, Any]:
    """The few fields the autocomplete trie needs."""
    return {
        "title": game.get("title"), "tags": game.get("tags"),
        "genres": [str(label) for label in _as_list(game.get("genres"))],
        "positive": game.get("positive", 0), "negative": game.get("negative", 0),
    }


def _extend_snapshot(old: _Snapshot, index_dir: Path) -> _Snapshot:
    """A new snapshot that reuses everything from `old` and reads only the games added since.

    Rebuilding the whole snapshot reads every document again (about 10 s for 80,000 games and
    it slows the searches running at the same moment).  Here only the new games are read, by
    byte offset.  The old snapshot is never changed, so searches running on it stay consistent.
    """
    index = GameSearchIndex(index_dir)
    known, total = len(old.meta), len(index.doc_offsets)
    if total < known:  # the index was rebuilt behind our back: start again
        return _load_snapshot(index_dir)
    meta = old.meta + [None] * (total - known)
    signals = old.signals + [None] * (total - known)
    ids = dict(old.ids)
    max_popularity = old.max_popularity
    added = list(old.added)
    for doc_id in range(known, total):
        game = index.get_document(doc_id)["game"]
        ids[str(game.get("id"))] = doc_id
        year = game.get("release_year")
        meta[doc_id] = DocMeta(
            year if isinstance(year, int) else None,
            _to_float(game.get("price")),
            frozenset(str(label).casefold() for label in _as_list(game.get("genres"))),
        )
        signals[doc_id] = signals_from_game(game)
        max_popularity = max(max_popularity, signals[doc_id].popularity)
        added.append(_slim(game))
    return _Snapshot(
        index=index, trie=old.trie, meta=meta, signals=signals, max_popularity=max_popularity, ids=ids,
        added=added, added_trie=build_trie(added) if added else None,
    )


# ---- Section: snapshots (building the in-memory view of the index) ----
def _load_snapshot(index_dir: Path) -> _Snapshot:
    """Build a snapshot from scratch: read every game once (by byte offset) to fill the
    filter facts, ranking signals, id lookup and the autocomplete trie. Slow (about 10 s
    for 80,000 games) but done once at start-up; adds use the cheaper _extend_snapshot."""
    index = GameSearchIndex(index_dir)
    meta: list[DocMeta | None] = [None] * len(index.doc_offsets)
    signals: list[Signals | None] = [None] * len(index.doc_offsets)
    max_popularity = 0.0
    ids: dict[str, int] = {}
    slim: list[dict[str, Any]] = []
    with open(Path(index_dir) / "documents.jsonl", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            game = record["game"]
            doc_id = int(record["doc_id"])
            ids[str(game.get("id"))] = doc_id
            year = game.get("release_year")
            genres = [str(label) for label in _as_list(game.get("genres"))]
            if 0 <= doc_id < len(meta):
                meta[doc_id] = DocMeta(
                    year if isinstance(year, int) else None,
                    _to_float(game.get("price")),
                    frozenset(label.casefold() for label in genres),
                )
                signals[doc_id] = signals_from_game(game)
                max_popularity = max(max_popularity, signals[doc_id].popularity)
            slim.append({
                "title": game.get("title"), "tags": game.get("tags"), "genres": genres,
                "positive": game.get("positive", 0), "negative": game.get("negative", 0),
            })
    return _Snapshot(index=index, trie=build_trie(slim), meta=meta, signals=signals, max_popularity=max_popularity, ids=ids)


@dataclass
class SearchPage:
    total: int
    results: list[dict[str, Any]]
    took_ms: float = 0.0
    terms: list[str] = field(default_factory=list)
    # milliseconds spent in each phase: tokenize, rank, fetch (reading the shown documents)
    timings: dict[str, float] = field(default_factory=dict)
    # filled only when the caller asks to explain the search
    explain: dict[str, Any] | None = None
    # a corrected query that does return results, when the search found nothing
    did_you_mean: str | None = None


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    return [value] if value else []


def _to_float(value: Any) -> float:
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def _settle_memory(first_load: bool = True) -> None:
    """Stop Python's garbage collector from re-scanning the big, long-lived index objects.

    The snapshot holds millions of small objects.  Without this, a search that creates many
    temporary objects (such as "the", which matches nearly every game) can trigger a full
    garbage-collection pass over all of them and take ~0.5 s extra.  Freezing moves them
    out of the collector's sight; they are still freed normally when a snapshot is replaced.
    The full collection runs only at start-up; doing it during a reload would pause every
    search for a second, which the handout forbids ("index updates must not block search").
    """
    if first_load:
        gc.collect()
    gc.freeze()


def _find_glove(index_dir: Path, given: Path | None) -> Path | None:
    """Where the GloVe vectors are: an explicit path, STEAM_GLOVE_PATH, a small subset file, or the full download."""
    candidates = [given, os.environ.get("STEAM_GLOVE_PATH"), Path(index_dir) / "glove_subset.txt", SUBSET_PATH, GLOVE_PATH]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _term_location(barrels, term: str) -> tuple[int, int] | None:
    """Return (term_id, barrel_number) for a word, or None if it is not indexed."""
    term_id = barrels.lexicon.get(term)
    if term_id is None:
        return None
    term_id = int(term_id)
    return term_id, (term_id - 1) // barrels.stats["terms_per_barrel"]


def _is_cached(barrels, term: str) -> bool:
    """True if the postings of this word are already in the barrel cache."""
    location = _term_location(barrels, term)
    return location is not None and (location[1], location[0]) in barrels.cache


def describe_term(index: GameSearchIndex, term: str, from_cache: bool) -> dict[str, Any]:
    """Describe how one query word is found in the index (shown by the explain panel)."""
    barrels = index.barrels
    location = _term_location(barrels, term)
    if location is None:
        return {"term": term, "in_index": False, "term_id": None, "barrel": None,
                "byte_offset": None, "doc_freq": 0, "idf": 0.0, "from_cache": False}
    term_id, barrel = location
    postings = barrels.get_postings(term)  # a cache hit by now, so no second disk read
    offset = barrels.offset_cache.get(barrel, {}).get(str(term_id))
    doc_freq = len(postings)
    return {
        "term": term, "in_index": True, "term_id": term_id, "barrel": barrel,
        "byte_offset": offset, "doc_freq": doc_freq,
        "idf": round(idf(index.stats["num_docs"], doc_freq), 4) if doc_freq else 0.0,
        "from_cache": from_cache,
    }


def score_breakdown(
    index: GameSearchIndex, terms: list[str], doc_ids: list[int],
    signals: list[Signals | None] | None = None, max_popularity: float = 0.0,
) -> dict[int, dict[str, Any]]:
    """Explain the BM25 score of the given documents, word by word.

    Only the few documents on the current page are explained, so the cost is one
    pass over each query word's postings.  The numbers come from the ranker's own
    scoring function, so they add up to the score shown for each result.
    """
    wanted = set(doc_ids)
    ranker = index.ranker
    per_doc: dict[int, list[dict[str, Any]]] = {doc_id: [] for doc_id in doc_ids}
    for term in dict.fromkeys(terms):
        postings = index.barrels.get_postings(term)
        if not postings:
            continue
        weight = idf(ranker.N, len(postings))
        for doc_id, tf in postings:
            if doc_id in wanted:
                per_doc[doc_id].append({
                    "term": term, "tf": tf, "idf": round(weight, 4),
                    "score": round(ranker.term_score(tf, doc_id, weight), 4),
                })
    breakdown = {}
    for doc_id, parts in per_doc.items():
        bm25 = sum(part["score"] for part in parts)
        item = signals[doc_id] if signals is not None and 0 <= doc_id < len(signals) else None
        breakdown[doc_id] = {
            "terms": parts,
            "bm25": round(bm25, 4),
            "doc_length": index.doc_lengths[doc_id],
            "avg_doc_len": round(ranker.avgdl, 2),
            "bonuses": explain_bonuses(item, terms, bm25, max_popularity),
        }
    return breakdown


class IndexSearchService:
    """Lazy wrapper around :class:`GameSearchIndex`, the trie and filter metadata."""

    def __init__(self, index_dir: Path, glove_path: Path | None = None) -> None:
        self.index_dir = Path(index_dir)
        self._glove_path = _find_glove(self.index_dir, glove_path)
        self._expander: GloVeExpander | None = None
        self._glove_thread: threading.Thread | None = None
        self._glove_error: str | None = None
        self._snapshot: _Snapshot | None = None
        self._lock = threading.Lock()
        self._spell_lock = threading.Lock()
        # One writer thread: new games are added one at a time while searches
        # keep reading the current snapshot.
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="indexer")
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()

    @property
    def loaded(self) -> bool:
        return self._snapshot is not None

    @property
    def snapshot(self) -> _Snapshot:
        if self._snapshot is None:
            with self._lock:
                if self._snapshot is None:
                    if not (self.index_dir / "stats.json").exists():
                        raise IndexUnavailableError(
                            f"No search index found in {self.index_dir}. "
                            "Run: python -m backend.indexer.index_builder"
                        )
                    self._snapshot = _load_snapshot(self.index_dir)
                    _settle_memory()
                    self._start_glove(self._snapshot)
        return self._snapshot

    # ---- GloVe word vectors (loaded in the background) -------------------
    def _start_glove(self, snapshot: _Snapshot) -> None:
        """Read the word vectors on a second thread so the server starts, and searches, at once."""
        if self._glove_path is None or self._glove_thread is not None:
            return

        def load() -> None:
            try:
                self._expander = GloVeExpander(snapshot.index.barrels.lexicon, self._glove_path)
            except Exception as error:  # semantic search stays off; keyword search is unaffected
                self._glove_error = str(error)

        self._glove_thread = threading.Thread(target=load, name="glove-loader", daemon=True)
        self._glove_thread.start()

    WARM_UP_QUERIES = ("the", "and", "game", "action", "adventure", "indie", "simulation", "strategy", "open world")

    def warm_up(self) -> None:
        """Load the index and read the busiest words once, so the first real search is not the slow one.

        Meant for a background thread at server start.  A failure is ignored here; the first
        real request would report it.
        """
        try:
            self.snapshot
            for query in self.WARM_UP_QUERIES:
                self.search(query, limit=1)
        except Exception:
            pass

    def wait_for_glove(self, timeout: float | None = None) -> None:
        if self._glove_thread is not None:
            self._glove_thread.join(timeout)

    @property
    def glove_status(self) -> str:
        if self._expander is not None:
            return "ready"
        if self._glove_error is not None:
            return "error"
        if self._glove_path is None:
            return "missing"
        return "loading"

    @property
    def index(self) -> GameSearchIndex:
        return self.snapshot.index

    @property
    def trie(self) -> AutocompleteTrie:
        return self.snapshot.trie

    def reload(self) -> None:
        """Build a fresh snapshot, then swap it in with one assignment.

        A search running at that moment finishes on the old, complete snapshot.
        """
        if self._snapshot is None:
            return
        fresh = _extend_snapshot(self._snapshot, self.index_dir)
        with self._lock:
            self._snapshot = fresh
        del fresh
        _settle_memory(first_load=False)

    # ---- adding new content -------------------------------------------
    def submit_games(self, games: list[dict[str, Any]]) -> str:
        """Queue games for indexing and return a job id to poll."""
        self.snapshot  # raises IndexUnavailableError if no index exists
        job_id = uuid.uuid4().hex[:12]
        self._jobs[job_id] = {
            "job_id": job_id, "status": "queued", "total": len(games),
            "added": 0, "error": None, "ids": [str(g["id"]) for g in games],
        }
        while len(self._jobs) > 100:
            self._jobs.popitem(last=False)
        self._writer.submit(self._run_job, job_id, games)
        return job_id

    def job(self, job_id: str) -> dict[str, Any] | None:
        """Status of an add-games job (queued / running / done / error), or None if unknown."""
        return self._jobs.get(job_id)

    def _run_job(self, job_id: str, games: list[dict[str, Any]]) -> None:
        """Runs on the single writer thread: add each game to the files, then reload once so
        all of them become searchable together."""
        job = self._jobs[job_id]
        job["status"] = "running"
        try:
            indexer = DynamicIndexer(self.index_dir)
            for game in games:
                indexer.add_game(game)
                job["added"] += 1
        except Exception as error:  # reported to the user through the job status
            job["error"] = str(error)
        finally:
            if job["added"]:
                try:
                    self.reload()
                except Exception as error:
                    job["error"] = job["error"] or f"index reload failed: {error}"
        job["status"] = "error" if job["error"] else "done"

    # ---- spelling ------------------------------------------------------
    def _spell_checker(self, snapshot: _Snapshot) -> SpellChecker:
        if snapshot.spell is None:
            with self._spell_lock:
                if snapshot.spell is None:
                    snapshot.spell = SpellChecker(snapshot.index.barrels.lexicon)
        return snapshot.spell

    def _did_you_mean(self, snapshot: _Snapshot, terms: list[str], candidate_filter) -> str | None:
        """Fix misspelled words and return the new query, but only if it finds games."""
        barrels = snapshot.index.barrels
        spell = self._spell_checker(snapshot)
        fixed, changed = [], False
        for term in terms:
            if term in barrels.lexicon:
                fixed.append(term)
                continue
            better = spell.best(term, lambda word: len(barrels.get_postings(word)))
            if better is None:
                return None
            fixed.append(better)
            changed = True
        if not changed:  # every word is spelled right; the words just never appear together
            return None
        found = snapshot.index.ranker.search(fixed, top_k=1, require_all=True, candidate_filter=candidate_filter)
        return " ".join(fixed) if found else None

    # ---- querying ------------------------------------------------------
    def suggest(self, prefix: str, limit: int = 5) -> list[dict[str, str]]:
        snapshot = self.snapshot
        found = snapshot.trie.suggest(prefix, limit)
        if snapshot.added_trie is not None and len(found) < limit:  # titles of games added after start-up
            known = {item["text"] for item in found}
            found += [item for item in snapshot.added_trie.suggest(prefix, limit) if item["text"] not in known]
        return found[:limit]

    def search(
        self,
        query: str,
        limit: int = 10,
        offset: int = 0,
        filters: SearchFilters | None = None,
        explain: bool = False,
        boost: bool = True,
        semantic: bool = True,
    ) -> SearchPage:
        """boost=False turns the metadata bonuses off (plain BM25); semantic=False turns off similar-word matches."""
        started = time.perf_counter()
        snapshot = self.snapshot  # one reference: index, trie and metadata stay consistent
        index = snapshot.index
        stopwords_removed = index.stats.get("stopwords_removed", True)
        parsed = parse_query(query, remove_stopwords=stopwords_removed)
        if parsed.has_operators:  # -word or OR was used; a plain query never takes this path
            return self._search_with_operators(snapshot, parsed, limit, offset, filters, explain, boost, started)
        terms = tokenize(query, remove_stopwords=stopwords_removed)
        tokenized = time.perf_counter()
        if not terms:
            nothing = _explain_summary(index, [], {}, 0, filters) if explain else None
            return SearchPage(total=0, results=[], terms=[], explain=nothing)

        # Remember which words were already cached *before* ranking reads them.
        was_cached = {t: _is_cached(index.barrels, t) for t in dict.fromkeys(terms)} if explain else {}

        candidate_filter = None
        if filters is not None and filters.active:
            meta = snapshot.meta

            def candidate_filter(doc_id: int) -> bool:
                return 0 <= doc_id < len(meta) and meta[doc_id] is not None and filters.matches(meta[doc_id])

        ranked = index.ranker.search(
            terms, top_k=None, require_all=True, candidate_filter=candidate_filter,
        )
        exact = len(ranked)
        if boost and ranked:
            ranked = rerank(ranked, snapshot.signals, terms, snapshot.max_popularity)
        similar: list[tuple[int, float]] = []
        groups: list[dict[str, float]] = []
        expander = self._expander if semantic else None
        if expander is not None and exact < FILL_BELOW:
            groups = build_groups(terms, expander)
            similar = similar_matches(
                index.ranker, groups, {doc_id for doc_id, _ in ranked}, FILL_BELOW - exact, candidate_filter,
            )
            ranked = ranked + similar
        ranked_at = time.perf_counter()
        suggestion = None
        if not ranked and offset == 0:
            suggestion = self._did_you_mean(snapshot, terms, candidate_filter)
        shown = [
            (doc_id, _to_result(index.get_document(doc_id)["game"], score, "exact" if position < exact else "similar"))
            for position, (doc_id, score) in enumerate(ranked[offset:offset + limit], start=offset)
            if 0 <= doc_id < len(index.doc_offsets)
        ]
        finished = time.perf_counter()
        timings = {
            "tokenize_ms": (tokenized - started) * 1000,
            "rank_ms": (ranked_at - tokenized) * 1000,
            "fetch_ms": (finished - ranked_at) * 1000,
        }
        details = None
        if explain:
            details = _explain_summary(index, terms, was_cached, len(ranked), filters)
            details["boosted"] = boost
            if expander is not None and not groups:  # similar words are shown even when there were enough exact matches
                groups = build_groups(terms, expander)
            details["semantic"] = {
                "status": self.glove_status if semantic else "off",
                "similar_words": {
                    term: sorted(word for word in group if word != term)
                    for group in groups for term in group if group[term] == 1.0
                } if groups else {},
                "similar_matches": len(similar),
            }
            exact_shown = [doc_id for doc_id, result in shown if result["match"] == "exact"]
            breakdown = score_breakdown(index, terms, exact_shown, snapshot.signals, snapshot.max_popularity)
            for doc_id, result in shown:
                if doc_id in breakdown:
                    result["breakdown"] = breakdown[doc_id]
            details["explain_ms"] = round((time.perf_counter() - finished) * 1000, 3)
        return SearchPage(
            total=len(ranked), results=[result for _, result in shown],
            took_ms=(finished - started) * 1000, terms=terms, timings=timings, explain=details,
            did_you_mean=suggestion,
        )


    def _search_with_operators(
        self, snapshot: _Snapshot, parsed: ParsedQuery, limit: int, offset: int,
        filters: SearchFilters | None, explain: bool, boost: bool, started: float,
    ) -> SearchPage:
        """The -word / OR path: same BM25 and bonuses, different matching rule."""
        index = snapshot.index
        words = parsed.positive_words
        if not words:  # only excluded words: there is nothing to look for
            return SearchPage(total=0, results=[], terms=[], explain=_explain_summary(index, [], {}, 0, filters) if explain else None)
        was_cached = {t: _is_cached(index.barrels, t) for t in words} if explain else {}
        ranked = search_with_operators(
            index.ranker, parsed.required, parsed.groups, parsed.excluded, _filter_for(snapshot, filters),
        )
        found = len(ranked)
        if boost and ranked:
            ranked = rerank(ranked, snapshot.signals, words, snapshot.max_popularity)
        ranked_at = time.perf_counter()
        shown = [
            (doc_id, _to_result(index.get_document(doc_id)["game"], score))
            for doc_id, score in ranked[offset:offset + limit]
            if 0 <= doc_id < len(index.doc_offsets)
        ]
        finished = time.perf_counter()
        details = None
        if explain:
            details = _explain_summary(index, words, was_cached, found, filters)
            details["boosted"] = boost
            details["semantic"] = {"status": "off", "similar_words": {}, "similar_matches": 0}
            details["operators"] = {"required": parsed.required, "any_of": parsed.groups, "excluded": parsed.excluded}
            breakdown = score_breakdown(index, words, [doc_id for doc_id, _ in shown], snapshot.signals, snapshot.max_popularity)
            for doc_id, result in shown:
                result["breakdown"] = breakdown[doc_id]
            details["explain_ms"] = round((time.perf_counter() - finished) * 1000, 3)
        return SearchPage(
            total=found, results=[result for _, result in shown], took_ms=(finished - started) * 1000, terms=words,
            timings={"tokenize_ms": 0.0, "rank_ms": (ranked_at - started) * 1000, "fetch_ms": (finished - ranked_at) * 1000},
            explain=details,
        )

    # ---- more like this --------------------------------------------------
    def similar_to(self, game_id: str, limit: int = 10) -> dict[str, Any]:
        """Games that read like the given game.  Raises KeyError for an unknown id."""
        started = time.perf_counter()
        snapshot = self.snapshot
        index = snapshot.index
        doc_id = snapshot.ids[str(game_id)]
        game = index.get_document(doc_id)["game"]
        text = f"{game.get('title', '')} {game.get('title', '')} {game.get('description', '')}"  # the title counts double
        words = key_words(index.ranker, tokenize(text, remove_stopwords=index.stats.get("stopwords_removed", True)))
        own = snapshot.meta[doc_id].genres if snapshot.meta[doc_id] is not None else frozenset()

        def bonus(other: int) -> float:
            meta = snapshot.meta[other] if 0 <= other < len(snapshot.meta) else None
            return genre_bonus(own, meta.genres) if meta is not None else 1.0

        ranked = games_like(index.ranker, words, doc_id, limit, bonus)
        results = [_to_result(index.get_document(other)["game"], score, "like") for other, score in ranked]
        return {
            "game_id": str(game_id), "title": str(game.get("title", "")),
            "shared_words": [word for word, _ in words], "results": results,
            "took_ms": (time.perf_counter() - started) * 1000,
        }


def _filter_for(snapshot: _Snapshot, filters: SearchFilters | None):
    """A doc_id -> bool test for the metadata filters, or None when no filter is set."""
    if filters is None or not filters.active:
        return None
    meta = snapshot.meta
    return lambda doc_id: 0 <= doc_id < len(meta) and meta[doc_id] is not None and filters.matches(meta[doc_id])


def _explain_summary(index, terms, was_cached, matches, filters) -> dict[str, Any]:
    """Numbers for the "under the hood" panel: per word df/barrel/cache use, how many
    postings were scanned, which barrels were read from disk and how many matches there were."""
    infos = [describe_term(index, term, was_cached.get(term, False)) for term in dict.fromkeys(terms)]
    return {
        "terms": infos,
        "postings_scanned": sum(info["doc_freq"] for info in infos),
        "barrels_read": sorted({info["barrel"] for info in infos if info["in_index"] and not info["from_cache"]}),
        "cache_hits": sum(1 for info in infos if info["from_cache"]),
        "matches": matches,
        "filters_applied": bool(filters is not None and filters.active),
        "index_docs": index.stats["num_docs"],
    }


def _to_result(game: dict[str, Any], score: float, match: str = "exact") -> dict[str, Any]:
    year = game.get("release_year")
    return {
        "id": str(game.get("id")),
        "title": str(game.get("title", "")),
        "short_description": str(game.get("short_description") or game.get("description") or ""),
        "release_year": year if isinstance(year, int) else None,
        "price": _to_float(game.get("price")),
        "genres": [str(label) for label in _as_list(game.get("genres"))],
        "score": round(float(score), 4),
        "match": match,
        "header_image": str(game.get("header_image") or ""),
    }
