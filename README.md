# Steam Games Search Engine

CS-250 Data Structures & Algorithms semester project (BESE-2025, NUST SEECS, Prof. Dr. Faisal Shafait).
A search engine over 45,000+ Steam games with its own indexing and ranking code, autocomplete,
filters, and live addition of new games. No database is used: the index is plain files.

**Team:** Muhammad Talal Aqdas (frontend, API, autocomplete, deployment) ·
Manal Faisal (BM25 ranking, multi-word and semantic search) ·
Fatima Zahra Mustapha (indexing, barrels, dynamic content).

## How it works

```
games.jsonl ──► tokenizer ──► lexicon + forward index + inverted index (barrels, byte-offset tables)
                                              │
 browser ◄─ React UI ◄─ FastAPI ◄─ BM25 ranker reads only the barrels a query needs
                          │
                          └─ autocomplete trie (top-5 suggestions stored at every node)
```

| Part | Location | What it does |
|---|---|---|
| Data scripts | `backend/indexer/download_data.py`, `clean_data.py` | Download the dataset, keep English games with descriptions, strip HTML, write JSONL |
| Tokenizer | `backend/tokenizer/` | Lowercase, split into words; shared by indexing and queries |
| Indexer | `backend/indexer/index_builder.py` | Lexicon, forward index, inverted index split into barrels with offset tables |
| Dynamic indexer | `backend/indexer/dynamic_indexer.py` | Adds a new game to the existing files |
| Ranking | `backend/search/bm25.py` | Own Okapi BM25 (k1 = 1.2, b = 0.75), all query words must match (AND), rarest word first |
| Semantic search | `backend/search/glove.py` | GloVe query expansion (no LLMs or transformer models) |
| Autocomplete | `backend/search/trie.py` | Compressed trie; typed prefix is walked once and the top-5 answer is read from the node |
| API | `backend/app/` | FastAPI: `/search`, `/suggest`, `/games`, `/health` |
| UI | `frontend/` | React + Vite: search box with suggestions, filters, pagination, add-games page |

### Autocomplete
Titles (and each later word of a title), tags and genres go into a radix trie. Every node keeps its five best
entries (games ranked by review count, tags by how many games use them), so a lookup costs the length of the
prefix and does not depend on how many titles share it. Typical lookup time is well under 1 ms (limit: 100 ms).

### Common words
Words like "and" and "the" are indexed like any other word, because the project requires that a search for
"Data structures and Algorithms" retrieves pages containing all four words. They hardly change the ranking, since
BM25 gives a word that appears in almost every game almost no weight. The index records this in `stats.json`
(`"stopwords_removed": false`), and searches follow whatever the index was built with, so an index built earlier
without common words keeps working. Rebuild the index to get the new behaviour:
`python -m backend.indexer.index_builder --data data/processed/games.jsonl`.

### Ranking
BM25 scores the words in a game's text. The top 1,000 matches are then re-ranked with four facts about the game
itself (`backend/search/ranking.py`): the share of query words in its **title**, in its **tags and genres**, how many
people **reviewed** it (log scale) and how **recent** it is. The final score is
`bm25 × (1 + 0.50·title + 0.20·tags + 0.15·popularity + 0.05·recency)`, each signal between 0 and 1, so metadata can lift a
score by at most 90% and a weak text match never beats a much better one. Add `&boost=false` to a search to see plain
BM25. The "Why this result?" section lists each bonus.

### Semantic search
Each query word becomes a group: the word plus its 3 nearest neighbours in GloVe space, found with our own cosine
similarity (`backend/search/glove.py`, `semantic.py`). A game matches if it has at least one word of every group, so
`zombie` also finds games that say `undead`. Exact matches always come first; when a search has fewer than 20 of them,
similar matches are added after them, marked **Similar match**, and a similar word counts for at most half a typed word.
Turn it off with `&semantic=false`. The vectors are read on a second thread when the server starts, so searching works
immediately. Get the vectors with `python -m backend.indexer.download_glove`; without them the engine keeps working with keywords only.
For the online site, `python -m backend.indexer.make_deploy_subset` picks the most-reviewed games and writes
`data/deploy/games.jsonl` plus `data/deploy/glove_subset.txt`, which keeps only the vectors of those games' words (commit both).

### Query operators
Type `-word` to leave a word out and `OR` (capital letters) between words for either one:
`zombie -survival`, `farm OR garden`, `zombie city OR town -fps` (zombie AND city-or-town, without fps). Lower-case `or`
is an ordinary word and `half-life` stays one word. A game must contain every plain word, one word of every OR group and none
of the excluded words; it is scored with the same BM25 and bonuses. Queries without operators use the normal search,
unchanged (`backend/search/query_parser.py`, `operators.py`).

### More like this
Every result has a **Find similar games** button (`GET /games/{id}/similar`). The game's own text becomes a query:
its 12 strongest words (term frequency × IDF, title counted double) are searched with BM25, each word weighted by its
strength, and games with shared genres get up to +50%. The game itself is never listed
(`backend/search/similar.py`).

### Under the hood and score breakdown
Tick **Show how the search works** under the filters to see what the engine did for the current search: the
term ID, barrel file and byte offset of every query word, how many games contain it (its IDF), how many postings were
scanned, whether the postings came from disk or the cache, and the time spent in each step. Each result also has a
**Why this result?** section that splits its BM25 score into one part per query word. Both come from
`GET /search?...&explain=true`. The flag is off by default, so normal searches are unchanged; with it on, a search
takes about 1 ms longer.

### Did you mean
When a search finds nothing, each query word that is not in the lexicon is replaced by the closest indexed word.
`backend/search/spell.py` measures closeness with our own edit distance (insert, delete, replace, or swap two
neighbouring letters; one mistake allowed in words under 7 letters, two in longer ones). A bigram index (pairs of
neighbouring letters) narrows the ~190,000 indexed words to a few hundred before any distance is computed. Ties are
won by the word that appears in more games. The corrected query is only suggested if it really returns games under
the same filters, and the whole step runs only for searches that found nothing. The response field is `did_you_mean`.

### Adding new content
`POST /games` accepts one or more games (manual form, JSON file, or text file in the UI). A single background
writer thread adds them with the dynamic indexer, then loads a fresh index and trie and swaps them in with
one assignment. Searches keep running on the old index until the swap, so they are never blocked.
Progress is available at `GET /games/jobs/{job_id}`.

## Run it locally

Requires Python 3.11+ and Node 20+.

```bash
pip install -r requirements.txt

# 1. Build the index (the repo ships a 1,000-game test file)
python -m backend.indexer.index_builder                # uses data/test/games_test.jsonl
# for the full dataset:
#   pip install -r requirements-data.txt
#   python backend/indexer/download_data.py
#   python backend/indexer/clean_data.py
#   python -m backend.indexer.index_builder --data data/processed/games.jsonl

# 2. Start the API (http://localhost:8000, docs at /docs)
uvicorn backend.app.main:app --reload

# 3. Start the UI (http://localhost:5173)
cd frontend && npm install && npm run dev
```

Run the tests with `python -m pytest`. Check speed and memory with `python -m backend.search.benchmark`.

### Configuration

| Variable | Where | Default | Meaning |
|---|---|---|---|
| `STEAM_INDEX_DIR` | backend | `data/index` | Folder holding the index files |
| `CORS_ORIGINS` | backend | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated frontend addresses allowed to call the API |
| `STEAM_GLOVE_PATH` | backend | `data/glove/glove.6B.100d.txt` | GloVe vectors file (the small subset file is used if it exists) |
| `VITE_API_BASE_URL` | frontend | `http://localhost:8000` | Address of the API |

## API

| Request | Result |
|---|---|
| `GET /search?query=space strategy&limit=10&offset=0` | Ranked games, `total` matches, `took_ms` |
| `...&genre=Strategy&min_price=0&max_price=10&year_from=2015&year_to=2024` | Same search with filters |
| `GET /games/{id}/similar?limit=10` | Games that read like this one, plus the words that matched |
| `...&boost=false` / `...&semantic=false` | Plain BM25 / no similar-word matches |
| `...&explain=true` | Same search plus lookup details and a score breakdown for each result |
| `GET /suggest?q=star` | Up to 5 suggestions, each marked `game` or `tag` |
| `POST /games` with `{"games":[{"title":"…","description":"…"}]}` | `202` and a job id |
| `GET /games/jobs/{id}` | `queued`, `running`, `done` or `error` |
| `GET /health` | `{"status":"ok","index_loaded":true}` |

## Deployment

The frontend and backend are deployed separately because the backend keeps the index in files and memory.

**Backend (Docker, e.g. Render, Railway or a VM).** The `Dockerfile` builds the index while the image is built.
It uses `data/deploy/games.jsonl`, made on your computer with `python -m backend.indexer.make_deploy_subset --count 10000`
(the 10,000 most-reviewed games, plus a small GloVe file for them); commit both files in `data/deploy/`.
Free hosts have little memory (Render free: 512 MB), so deploy a subset there and show the full dataset locally.
Set `CORS_ORIGINS` to the frontend's public address. New games added on a host with an ephemeral disk are lost on restart.

**Frontend (Vercel).** Import the repo, set the root directory to `frontend`, and add the environment variable
`VITE_API_BASE_URL` with the backend's public address.

## Data and credits

Game data: [Steam Games Dataset by Fronkon Games](https://huggingface.co/datasets/FronkonGames/steam-games-dataset),
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), collected from the
[Steam Store API](https://store.steampowered.com/) and [SteamSpy](https://steamspy.com/).
Word vectors: [GloVe 6B](https://nlp.stanford.edu/projects/glove/) (Stanford, public domain licence).
This project is not affiliated with Valve or Steam.
