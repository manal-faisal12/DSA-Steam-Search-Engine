// App.jsx: the whole page (handout: "professional UI").
// Holds the page state: the typed query, the submitted query, filters, current page and the
// search result. Parts: GameCard (one result), Pagination, Footer (dataset credit, CC BY 4.0),
// SideTips, and the hero with the mascot. Search and Add-games are two views switched by tabs.
// Flow of a search: the user presses Enter or picks a suggestion -> handleSubmit sets `submitted`
// -> the effect below calls the API; if the query, filters or page change before the answer
// arrives, the old request is aborted so a late answer can never overwrite a newer one.
import { useCallback, useEffect, useRef, useState } from "react";
import { PAGE_SIZE, fetchSimilar, searchGames } from "./api";
import Filters, { EMPTY_FILTERS, toApiFilters } from "./Filters";
import AddContent from "./AddContent";
import ExplainPanel from "./ExplainPanel";
import Mascot from "./Mascot";
import PixelArt from "./Sprites";
import Stars, { Earth, Fleet } from "./Stars";
import ScoreDetails from "./ScoreDetails";
import SearchBox from "./SearchBox";

function Thumb({ game, rank }) {
  const [failed, setFailed] = useState(false);
  const usable = !failed && typeof game.header_image === "string" && game.header_image.startsWith("https://");
  return (
    <div className="thumb">
      {usable ? (
        <img
          src={game.header_image} alt="" width="460" height="215" loading="lazy" decoding="async"
          referrerPolicy="no-referrer" onError={() => setFailed(true)}
        />
      ) : (
        <span className="initial" aria-hidden="true">{game.title.charAt(0).toUpperCase()}</span>
      )}
      <span className="rank" title="Position in the results">#{rank}</span>
    </div>
  );
}

// A small 3D tilt that follows the mouse (mouse only; touch and keyboard users are unaffected).
function tilt(event) {
  if (event.pointerType !== "mouse") return;
  const box = event.currentTarget.getBoundingClientRect();
  const x = (event.clientX - box.left) / box.width - 0.5;
  const y = (event.clientY - box.top) / box.height - 0.5;
  event.currentTarget.style.setProperty("--ry", `${(x * 5).toFixed(2)}deg`);
  event.currentTarget.style.setProperty("--rx", `${(-y * 4).toFixed(2)}deg`);
}

function untilt(event) {
  event.currentTarget.style.removeProperty("--ry");
  event.currentTarget.style.removeProperty("--rx");
}

function GameCard({ game, rank, onFindSimilar }) {
  const steamUrl = /^\d+$/.test(game.id) ? `https://store.steampowered.com/app/${game.id}` : null;
  return (
    <article className="game-card" onPointerMove={tilt} onPointerLeave={untilt}>
      <Thumb game={game} rank={rank} />
      <div className="card-body">
        {game.match === "similar" && <p className="similar-badge">Similar match: uses a related word, not exactly what you typed</p>}
        <h2>{game.title}</h2>
        <ul className="chips" aria-label="Game details">
          {game.release_year && <li>{game.release_year}</li>}
          {game.price === 0 ? <li className="free">Free to play</li> : <li>${game.price.toFixed(2)}</li>}
          {game.genres.slice(0, 4).map((genre) => <li className="genre" key={genre}>{genre}</li>)}
        </ul>
        <p className="blurb">{game.short_description || "No short description available."}</p>
        <div className="card-actions">
          {steamUrl && (
            <a className="steam-link" href={steamUrl} target="_blank" rel="noopener noreferrer">
              View on Steam<span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
          {onFindSimilar && (
            <button type="button" className="link-button" onClick={() => onFindSimilar(game)}>Find similar games</button>
          )}
        </div>
        <ScoreDetails breakdown={game.breakdown} />
      </div>
    </article>
  );
}

function SideTips() {
  return (
    <aside className="side-tips" aria-label="Search help">
      <section className="side-card">
        <h2>Search tips</h2>
        <ul>
          <li><code>zombie -survival</code> leaves a word out</li>
          <li><code>farm OR garden</code> finds either word</li>
          <li>Results marked “Similar match” use related words, so <code>zombie</code> can find “undead”</li>
          <li>“Find similar games” on any result lists games that read alike</li>
        </ul>
      </section>
      <section className="side-card">
        <h2>How results are ranked</h2>
        <p>Every game gets a BM25 text score. Matches in the title or tags, more reviews and a recent release raise it a little. Tick “Show how the search works” to see each part.</p>
      </section>
    </aside>
  );
}

function Pagination({ page, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (pages <= 1) return null;
  return (
    <nav className="pagination" aria-label="Result pages">
      <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button type="button" className="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}

function Footer() {
  return (
    <footer className="site-footer">
      <p>
        Game data from the{" "}
        <a href="https://huggingface.co/datasets/FronkonGames/steam-games-dataset">Fronkon Games Steam Games Dataset</a>,
        licensed under{" "}
        <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.
        Collected from the <a href="https://store.steampowered.com/">Steam Store API</a> and{" "}
        <a href="https://steamspy.com/">SteamSpy</a>.
      </p>
      <p>CS-250 Data Structures &amp; Algorithms · NUST SEECS · BESE-2025. Not affiliated with Valve or Steam.</p>
    </footer>
  );
}

const INTERNALS_KEY = "showInternals";

function readStoredFlag() {
  try {
    return window.localStorage.getItem(INTERNALS_KEY) === "1";
  } catch {
    return false;
  }
}

export default function App() {
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [page, setPage] = useState(1);
  const [submitted, setSubmitted] = useState("");
  const [search, setSearch] = useState({ status: "idle", results: [], total: 0, tookMs: 0, explain: null, message: "" });
  const [view, setView] = useState("search");
  const [showInternals, setShowInternals] = useState(readStoredFlag);
  const [similar, setSimilar] = useState(null); // { game, status, results, words, message } while "more like this" is open
  const resultsRef = useRef(null);

  // Runs a search whenever the submitted query, filters, page or "show internals" switch change.
  // The returned cleanup aborts the previous request (stale answers are ignored).
  useEffect(() => {
    if (!submitted) return undefined;
    const controller = new AbortController();
    setSearch((current) => ({ ...current, status: "loading", message: "" }));
    searchGames(submitted, { filters: toApiFilters(filters), page, signal: controller.signal, explain: showInternals })
      .then((payload) => setSearch({
        status: "success", results: payload.results, total: payload.total, tookMs: payload.took_ms,
        explain: payload.explain, didYouMean: payload.did_you_mean, message: "",
      }))
      .catch((error) => {
        if (error.name === "AbortError") return;
        setSearch({ status: "error", results: [], total: 0, tookMs: 0, explain: null, message: error.message });
      });
    return () => controller.abort();
  }, [submitted, filters, page, showInternals]);

  // Called when the user submits (Enter, button or picking a suggestion): reset to page 1.
  const handleSubmit = useCallback((text) => {
    const trimmed = text.trim();
    if (!trimmed) {
      setSubmitted("");
      setSearch({ status: "error", results: [], total: 0, tookMs: 0, explain: null, message: "Enter a game, genre, or keyword to search." });
      return;
    }
    setPage(1);
    setSubmitted(trimmed);
  }, []);

  function heroPointer(event) {
    if (event.pointerType !== "mouse") return;
    const box = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty("--mx", (((event.clientX - box.left) / box.width) * 2 - 1).toFixed(3));
    event.currentTarget.style.setProperty("--my", (((event.clientY - box.top) / box.height) * 2 - 1).toFixed(3));
  }

  // "Find similar games" button on a card: asks the API for games that read like this one.
  function openSimilar(game) {
    setSimilar({ game, status: "loading", results: [], words: [], message: "" });
    fetchSimilar(game.id)
      .then((payload) => setSimilar({ game, status: "done", results: payload.results, words: payload.shared_words, message: "" }))
      .catch((error) => setSimilar({ game, status: "error", results: [], words: [], message: error.message }));
    resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function acceptSuggestion(text) {
    setQuery(text);
    handleSubmit(text);
  }

  function changePage(next) {
    setPage(next);
    resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // The "show how the search works" switch; the choice is remembered in localStorage (inside
  // try/catch because storage can be blocked in private windows).
  function toggleInternals(event) {
    const next = event.target.checked;
    setShowInternals(next);
    try {
      window.localStorage.setItem(INTERNALS_KEY, next ? "1" : "0");
    } catch {
      /* the setting just won't be remembered */
    }
  }

  function changeFilters(next) {
    setFilters(next);
    setPage(1);
  }

  // The mascot's mood follows the search state: searching, found something, or found nothing.
  const loading = search.status === "loading";
  let mood = "idle";
  if (loading) mood = "searching";
  else if (similar?.status === "done" && similar.results.length > 0) mood = "found";
  else if (search.status === "success") mood = search.total > 0 ? "found" : "none";
  else if (search.status === "error") mood = "none";
  return (
    <>
      <Earth />
      <Fleet />
      <Stars />
      <header className="top-nav">
        <span className="brand">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <circle cx="12" cy="12" r="6" /><path d="M12 2v5M12 17v5M2 12h5M17 12h5" />
          </svg>
          Steam Game Finder
        </span>
        <nav aria-label="Main">
          <button type="button" className={view === "search" ? "tab current" : "tab"} aria-current={view === "search" ? "page" : undefined} onClick={() => setView("search")}>Search</button>
          <button type="button" className={view === "add" ? "tab current" : "tab"} aria-current={view === "add" ? "page" : undefined} onClick={() => setView("add")}>Add games</button>
        </nav>
      </header>
      <main className="page-shell">
        {view === "add" ? <AddContent /> : (<>
        <section className="hero" aria-labelledby="page-title" onPointerMove={heroPointer}>
          <Mascot mood={mood} />
          <div className="sprites" aria-hidden="true">
            <PixelArt sprite="rocket" className="sprite s1" />
            <PixelArt sprite="chest" className="sprite s2" />
            <PixelArt sprite="potion" className="sprite s3" />
          </div>
          <h1 id="page-title">Find your next Steam game</h1>
          <p>Search Steam games by title, description, genre or tag.</p>
          <SearchBox value={query} onChange={setQuery} onSubmit={handleSubmit} busy={loading} />
          <div className={loading ? "scanline on" : "scanline"} aria-hidden="true" />
          <Filters filters={filters} onChange={changeFilters} />
          <p className="hint search-tip">Tip: put <code>-</code> before a word to leave it out (<code>zombie -survival</code>) and <code>OR</code> between words for either (<code>farm OR garden</code>).</p>
          <label className="internals-toggle">
            <input type="checkbox" checked={showInternals} onChange={toggleInternals} />
            Show how the search works
          </label>
        </section>

        <div className="results-layout">
        <div>
        {similar && (
          <section className="results" aria-live="polite" aria-label={`Games like ${similar.game.title}`}>
            <p className="summary">
              <button type="button" className="secondary" onClick={() => setSimilar(null)}>Back to results</button>{" "}
              Games like <strong>{similar.game.title}</strong>
            </p>
            {similar.status === "loading" && <p>Finding similar games…</p>}
            {similar.status === "error" && <p className="error" role="alert">{similar.message}</p>}
            {similar.status === "done" && similar.words.length > 0 && (
              <p className="hint">Matched on the strongest words of this game: {similar.words.join(", ")}.</p>
            )}
            {similar.status === "done" && similar.results.length === 0 && <p>No similar games were found.</p>}
            {similar.results.map((game, index) => <GameCard game={game} rank={index + 1} key={game.id} />)}
          </section>
        )}
        <section className="results" ref={resultsRef} aria-live="polite" aria-busy={loading} hidden={Boolean(similar)}>
          {search.status === "idle" && (
            <div className="empty">
              <PixelArt sprite="slime" className="empty-sprite" />
              <p className="hint">Results will appear here after you search.</p>
            </div>
          )}
          {loading && search.results.length === 0 && <p>Searching the catalogue…</p>}
          {search.status === "error" && <p className="error" role="alert">{search.message}</p>}
          {search.status === "success" && search.total === 0 && (
            <div className="empty sad">
              <PixelArt sprite="slime" className="empty-sprite" />
            <p>
              No games matched “{submitted}”.{" "}
              {search.didYouMean ? (
                <>
                  Did you mean{" "}
                  <button type="button" className="link-button" onClick={() => acceptSuggestion(search.didYouMean)}>
                    {search.didYouMean}
                  </button>
                  ?
                </>
              ) : (
                "Try fewer words or clear the filters."
              )}
            </p>
            </div>
          )}
          {showInternals && search.explain && <ExplainPanel explain={search.explain} />}
          {search.status === "success" && search.total > 0 && (
            <p className="summary">
              {search.total.toLocaleString()} result{search.total === 1 ? "" : "s"} in {Math.round(search.tookMs)} ms
            </p>
          )}
          {search.results.map((game, index) => (
            <GameCard game={game} rank={(page - 1) * PAGE_SIZE + index + 1} key={game.id} onFindSimilar={openSimilar} />
          ))}
          <Pagination page={page} total={search.total} onPage={changePage} />
        </section>
        </div>
        <SideTips />
        </div>
        </>)}
      </main>
      <Footer />
    </>
  );
}
