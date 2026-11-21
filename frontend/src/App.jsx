import { useEffect, useState } from "react";
import { getSuggestions, searchGames } from "./api";

function GameCard({ game }) {
  const metadata = [
    game.release_year ? String(game.release_year) : null,
    game.price === 0 ? "Free to play" : `$${game.price.toFixed(2)}`,
  ].filter(Boolean);

  return (
    <article className="game-card">
      <h2>{game.title}</h2>
      <p className="game-meta">{metadata.join(" · ")}</p>
      <p>{game.short_description || "No short description available."}</p>
      {game.genres.length > 0 && <p className="tags">{game.genres.join(" · ")}</p>}
    </article>
  );
}

export default function App() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState({ status: "idle", results: [], message: "" });
  const [suggestions, setSuggestions] = useState([]);
  const [activeSuggestion, setActiveSuggestion] = useState(-1);

  useEffect(() => {
    const prefix = query.trim();
    if (prefix.length < 2) {
      setSuggestions([]);
      setActiveSuggestion(-1);
      return undefined;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const payload = await getSuggestions(prefix, controller.signal);
        setSuggestions(payload.suggestions);
        setActiveSuggestion(-1);
      } catch (error) {
        if (error.name !== "AbortError") setSuggestions([]);
      }
    }, 250);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [query]);

  async function submitSearch(value) {
    const submittedQuery = value.trim();
    if (!submittedQuery) {
      setSearch({ status: "error", results: [], message: "Enter a game, genre, or keyword to search." });
      return;
    }
    setQuery(submittedQuery);
    setSuggestions([]);
    setSearch({ status: "loading", results: [], message: "" });
    try {
      const payload = await searchGames(submittedQuery);
      setSearch({ status: "success", results: payload.results, message: "" });
    } catch (error) {
      setSearch({ status: "error", results: [], message: error.message });
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    submitSearch(query);
  }

  function chooseSuggestion(value) {
    submitSearch(value);
  }

  function handleKeyDown(event) {
    if (event.key === "ArrowDown" && suggestions.length) {
      event.preventDefault();
      setActiveSuggestion((index) => (index + 1) % suggestions.length);
    } else if (event.key === "ArrowUp" && suggestions.length) {
      event.preventDefault();
      setActiveSuggestion((index) => (index <= 0 ? suggestions.length - 1 : index - 1));
    } else if (event.key === "Escape") {
      setSuggestions([]);
      setActiveSuggestion(-1);
    } else if (event.key === "Enter" && activeSuggestion >= 0) {
      event.preventDefault();
      chooseSuggestion(suggestions[activeSuggestion].value);
    }
  }

  return (
    <main className="page-shell">
      <section className="hero" aria-labelledby="page-title">
        <p className="eyebrow">CS-250 · DSA Semester Project</p>
        <h1 id="page-title">Find your next Steam game</h1>
        <p>Search the project’s cleaned Steam catalogue by title or keywords.</p>
        <form className="search-form" onSubmit={handleSubmit} role="search">
          <label className="sr-only" htmlFor="search-input">Search Steam games</label>
          <div className="autocomplete-wrap">
            <input
              id="search-input"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Try: space strategy"
              autoComplete="off"
              role="combobox"
              aria-autocomplete="list"
              aria-expanded={suggestions.length > 0}
              aria-controls="autocomplete-list"
              aria-activedescendant={activeSuggestion >= 0 ? `suggestion-${activeSuggestion}` : undefined}
            />
            {suggestions.length > 0 && (
              <ul id="autocomplete-list" className="suggestions" role="listbox" aria-label="Search suggestions">
                {suggestions.map((suggestion, index) => (
                  <li
                    id={`suggestion-${index}`}
                    key={`${suggestion.kind}-${suggestion.value}`}
                    className={index === activeSuggestion ? "active" : ""}
                    role="option"
                    aria-selected={index === activeSuggestion}
                    onMouseDown={() => chooseSuggestion(suggestion.value)}
                  >
                    <span>{suggestion.value}</span><small>{suggestion.kind === "game" ? "Game" : "Tag"}</small>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <button type="submit" disabled={search.status === "loading"}>
            {search.status === "loading" ? "Searching…" : "Search"}
          </button>
        </form>
      </section>

      <section className="results" aria-live="polite" aria-busy={search.status === "loading"}>
        {search.status === "idle" && <p className="hint">Results will appear here after you search.</p>}
        {search.status === "loading" && <p>Searching the catalogue…</p>}
        {search.status === "error" && <p className="error" role="alert">{search.message}</p>}
        {search.status === "success" && search.results.length === 0 && <p>No games matched that search.</p>}
        {search.status === "success" && search.results.map((game) => <GameCard game={game} key={game.id} />)}
      </section>
    </main>
  );
}
