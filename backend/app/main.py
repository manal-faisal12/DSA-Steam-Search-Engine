"""FastAPI application for the Steam search interface."""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .schemas import (
    AddGamesRequest,
    ExplainInfo,
    GameResult,
    HealthResponse,
    JobStatus,
    SearchResponse,
    SimilarResponse,
    Suggestion,
    SuggestResponse,
)
from .search_service import IndexSearchService, IndexUnavailableError, SearchFilters

DEFAULT_INDEX_DIR = Path(os.environ.get("STEAM_INDEX_DIR", "data/index"))
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


def _allowed_origins() -> list[str]:
    """Websites allowed to call this API (CORS). Set CORS_ORIGINS on the host to the Vercel URL."""
    raw = os.environ.get("CORS_ORIGINS", DEFAULT_ORIGINS)
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(index_dir: Path | None = None, warm_up: bool = False) -> FastAPI:
    """Build the FastAPI app and register the endpoints. Tests call it with a small index;
    the real server uses the module-level `app` below (warm_up=True)."""
    app = FastAPI(title="Steam Games Search API", version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    service = IndexSearchService(index_dir or DEFAULT_INDEX_DIR)
    app.state.search_service = service
    if warm_up:  # the server answers /health at once while the index loads in the background
        threading.Thread(target=service.warm_up, name="warm-up", daemon=True).start()

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        """Cheap liveness check used by the host; also says whether the index has loaded."""
        return HealthResponse(status="ok", index_loaded=service.loaded)

    @app.get("/search", response_model=SearchResponse)
    def search(
        query: str = Query(min_length=1, max_length=200),
        limit: int = Query(default=10, ge=1, le=50),
        offset: int = Query(default=0, ge=0),
        genre: str | None = Query(default=None, max_length=60),
        min_price: float | None = Query(default=None, ge=0),
        max_price: float | None = Query(default=None, ge=0),
        year_from: int | None = Query(default=None, ge=1970, le=2100),
        year_to: int | None = Query(default=None, ge=1970, le=2100),
        explain: bool = Query(default=False),
        boost: bool = Query(default=True),
        semantic: bool = Query(default=True),
    ) -> SearchResponse:
        filters = SearchFilters(genre or None, min_price, max_price, year_from, year_to)
        try:
            page = service.search(query, limit=limit, offset=offset, filters=filters, explain=explain,
                                 boost=boost, semantic=semantic)
        except IndexUnavailableError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return SearchResponse(
            query=query,
            results=[GameResult(**row) for row in page.results],
            total=page.total,
            offset=offset,
            limit=limit,
            took_ms=round(page.took_ms, 2),
            engine="bm25_barrels",
            did_you_mean=page.did_you_mean,
            explain=ExplainInfo(**page.explain, **{k: round(v, 3) for k, v in page.timings.items()})
            if page.explain is not None else None,
        )

    @app.get("/suggest", response_model=SuggestResponse)
    def suggest(
        q: str = Query(min_length=1, max_length=100),
        limit: int = Query(default=5, ge=1, le=5),
    ) -> SuggestResponse:
        started = time.perf_counter()
        try:
            rows = service.suggest(q, limit)
        except IndexUnavailableError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return SuggestResponse(
            prefix=q,
            suggestions=[Suggestion(**row) for row in rows],
            took_ms=round((time.perf_counter() - started) * 1000, 3),
        )

    @app.get("/games/{game_id}/similar", response_model=SimilarResponse)
    def similar(game_id: str, limit: int = Query(default=10, ge=1, le=20)) -> SimilarResponse:
        """"Find similar games": games whose text and genres resemble the given game (404 if unknown id)."""
        try:
            found = service.similar_to(game_id, limit)
        except IndexUnavailableError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except KeyError as error:
            raise HTTPException(status_code=404, detail="No game with that id.") from error
        found["took_ms"] = round(found["took_ms"], 2)
        found["results"] = [GameResult(**row) for row in found["results"]]
        return SimilarResponse(**found)

    @app.post("/games", response_model=JobStatus, status_code=202)
    def add_games(request: AddGamesRequest) -> JobStatus:
        """Accept new games (from JSON, a text file or the form), queue them and return a job
        id at once (HTTP 202). The page polls /games/jobs/{id}; searching is never blocked."""
        games = []
        for item in request.games:
            game = item.model_dump()
            game["id"] = (game["id"] or f"user-{uuid.uuid4().hex[:10]}").strip()
            game["short_description"] = game["short_description"] or game["description"][:300]
            game.update({"categories": [], "developers": [], "publishers": [], "positive": 0, "negative": 0})
            games.append(game)
        try:
            job_id = service.submit_games(games)
        except IndexUnavailableError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return JobStatus(**service.job(job_id))

    @app.get("/games/jobs/{job_id}", response_model=JobStatus)
    def job_status(job_id: str) -> JobStatus:
        """How an add-games job is going: queued, running, done or error."""
        job = service.job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Unknown job id.")
        return JobStatus(**job)

    return app


app = create_app(warm_up=True)
