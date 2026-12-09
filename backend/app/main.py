import asyncio
import html
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from backend.indexer.concurrent_index_manager import ConcurrentIndexManager


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX_DIR = ROOT / "data" / "full_index"


def create_app(index_dir=None):
    """Create the FastAPI application using the selected index directory."""

    selected_index = Path(
        index_dir or os.environ.get("STEAM_INDEX_DIR", DEFAULT_INDEX_DIR)
    ).resolve()

    index_manager = ConcurrentIndexManager(selected_index)

    @asynccontextmanager
    async def lifespan(app):
        yield
        index_manager.close()

    app = FastAPI(
        title="Steam Game Search Engine",
        lifespan=lifespan
    )

    app.state.index_manager = index_manager

    @app.get("/", response_class=HTMLResponse)
    def home():
        return """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Add a Steam Game</title>
            <style>
                body {
                    font-family: Arial, sans-serif;
                    max-width: 650px;
                    margin: 50px auto;
                    padding: 20px;
                    background: #f4f4f4;
                }
                form {
                    background: white;
                    padding: 25px;
                    border-radius: 10px;
                }
                label {
                    display: block;
                    margin-top: 15px;
                    font-weight: bold;
                }
                input, textarea {
                    width: 100%;
                    padding: 10px;
                    margin-top: 5px;
                    box-sizing: border-box;
                }
                textarea {
                    height: 140px;
                }
                button {
                    margin-top: 20px;
                    padding: 12px 20px;
                    background: #1769aa;
                    color: white;
                    border: none;
                    cursor: pointer;
                }
            </style>
        </head>
        <body>
            <h1>Add a New Game</h1>
            <p>Enter the game details below.</p>

            <form action="/games" method="post">
                <label for="game_id">Game ID</label>
                <input id="game_id" name="game_id"
                       type="text" required>

                <label for="title">Game Title</label>
                <input id="title" name="title"
                       type="text" required>

                <label for="description">Description</label>
                <textarea id="description" name="description"
                          required></textarea>

                <button type="submit">Add Game</button>
            </form>
        </body>
        </html>
        """

    @app.post("/games", response_class=HTMLResponse)
    async def add_game(request: Request):
        form = await request.form()

        game_id = str(form.get("game_id", "")).strip()
        title = str(form.get("title", "")).strip()
        description = str(form.get("description", "")).strip()

        if not game_id or not title or not description:
            return HTMLResponse(
                "<h2>All fields are required.</h2>"
                '<a href="/">Go back</a>',
                status_code=400,
            )

        game = {
            "id": game_id,
            "title": title,
            "description": description,
            "short_description": description,
            "genres": [],
            "tags": [],
            "categories": [],
            "developers": [],
            "publishers": [],
        }

        try:
            future = app.state.index_manager.add_game_async(game)
            result = await asyncio.wrap_future(future)

        except ValueError as error:
            return HTMLResponse(
                f"<h2>Error: {html.escape(str(error))}</h2>"
                '<a href="/">Go back</a>',
                status_code=400,
            )

        except Exception:
            return HTMLResponse(
                "<h2>Something went wrong while adding the game.</h2>"
                '<a href="/">Go back</a>',
                status_code=500,
            )

        safe_title = html.escape(title)

        return HTMLResponse(
            f"""
            <h2>Game added successfully!</h2>
            <p>Title: {safe_title}</p>
            <p>Internal document ID: {result["doc_id"]}</p>
            <p>The new index version is ready and searchable.</p>
            <a href="/">Add another game</a>
            """
        )

    @app.get("/search")
    def search_games(q: str):
        results = app.state.index_manager.search(q)
        return JSONResponse({"results": results})

    return app


app = create_app()
