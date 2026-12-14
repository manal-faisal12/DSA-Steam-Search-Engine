// api.js: the only file that talks to the backend (the FastAPI server).
// - API_BASE_URL comes from VITE_API_BASE_URL at build time (the Render URL when deployed),
//   or http://localhost:8000 when running locally.
// - getJson() is shared by search, suggestions and "find similar". It passes an AbortSignal so
//   the page can cancel an old request when a newer one starts, and it turns network failures
//   into friendly messages instead of raw errors.
// - addGames() posts new games; getJob() asks how the indexing job is going (the server answers
//   at once and indexes in the background, so the page polls).
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

export const PAGE_SIZE = 10;

async function getJson(path, params, signal, failureMessage) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}?${params}`, { signal });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Cannot reach the search server. Please try again shortly.");
  }
  if (!response.ok) throw new Error(failureMessage);
  return response.json();
}

export function searchGames(query, { filters = {}, page = 1, signal, explain = false } = {}) {
  const params = new URLSearchParams({
    query,
    limit: String(PAGE_SIZE),
    offset: String((page - 1) * PAGE_SIZE),
  });
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "" && value !== null && value !== undefined) params.set(key, String(value));
  }
  if (explain) params.set("explain", "true");
  return getJson("/search", params, signal, "Search is unavailable. Please try again shortly.");
}

export async function fetchSuggestions(prefix, signal) {
  const params = new URLSearchParams({ q: prefix, limit: "5" });
  const payload = await getJson("/suggest", params, signal, "Suggestions are unavailable.");
  return payload.suggestions;
}

export async function addGames(games) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}/games`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ games }),
    });
  } catch {
    throw new Error("Cannot reach the search server. Please try again shortly.");
  }
  if (response.status === 422) throw new Error("Some fields are invalid. Each game needs a title and a description.");
  if (!response.ok) throw new Error("The game could not be queued for indexing.");
  return response.json();
}

export async function getJob(jobId) {
  const response = await fetch(`${API_BASE_URL}/games/jobs/${encodeURIComponent(jobId)}`);
  if (!response.ok) throw new Error("Could not check indexing progress.");
  return response.json();
}

export async function fetchSimilar(gameId, signal) {
  const payload = await getJson(`/games/${encodeURIComponent(gameId)}/similar`, new URLSearchParams({ limit: "10" }), signal,
    "Similar games are unavailable. Please try again shortly.");
  return payload;
}
