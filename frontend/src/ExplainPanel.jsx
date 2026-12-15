// ExplainPanel.jsx: the "under the hood" panel. Shows what the engine did for the last search:
// the timeline of phases, each word's document frequency and barrel, how many postings were
// scanned, and a note on ranking (BM25, metadata bonuses, similar words). Data comes from the
// `explain` object the API returns when explain=true.
const PHASES = [
  { key: "tokenize_ms", label: "Split query into words", className: "phase-a" },
  { key: "rank_ms", label: "Read postings and rank (BM25)", className: "phase-b" },
  { key: "fetch_ms", label: "Load the games shown", className: "phase-c" },
];

const fmt = (value) => (value < 10 ? value.toFixed(2) : value.toFixed(1));

function Timeline({ explain }) {
  const total = PHASES.reduce((sum, phase) => sum + explain[phase.key], 0) || 1;
  return (
    <div className="timeline" role="img" aria-label="Time spent in each step of the search">
      <div className="timeline-bar">
        {PHASES.map((phase) => (
          <span
            key={phase.key}
            className={phase.className}
            style={{ width: `${Math.max((explain[phase.key] / total) * 100, 2)}%` }}
          />
        ))}
      </div>
      <ul className="timeline-legend">
        {PHASES.map((phase) => (
          <li key={phase.key}>
            <span className={`swatch ${phase.className}`} aria-hidden="true" />
            {phase.label}: <strong>{fmt(explain[phase.key])} ms</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ExplainPanel({ explain }) {
  const { terms } = explain;
  if (terms.length === 0) {
    return (
      <section className="explain-panel" aria-label="How this search worked">
        <h2>Under the hood</h2>
        <p>Your query only contains very common words that are not indexed, so there was nothing to look up.</p>
      </section>
    );
  }
  const diskReads = explain.barrels_read.length;
  return (
    <section className="explain-panel" aria-label="How this search worked">
      <h2>Under the hood</h2>
      <p className="explain-summary">
        Looked up <strong>{terms.length}</strong> word{terms.length === 1 ? "" : "s"} in the lexicon, scanned{" "}
        <strong>{explain.postings_scanned.toLocaleString()}</strong> postings out of{" "}
        <strong>{explain.index_docs.toLocaleString()}</strong> games, and kept the{" "}
        <strong>{explain.matches.toLocaleString()}</strong> {explain.operators ? "that match your query" : "that contain every word"}
        {explain.filters_applied ? " and pass your filters" : ""}.{" "}
        {diskReads > 0
          ? `Read ${diskReads} barrel file${diskReads === 1 ? "" : "s"} from disk`
          : "Everything came from the cache"}
        {explain.cache_hits > 0 && diskReads > 0 ? `, ${explain.cache_hits} word${explain.cache_hits === 1 ? "" : "s"} from the cache` : ""}.
      </p>
      <RankingNote explain={explain} />
      <Timeline explain={explain} />
      <div className="table-scroll">
        <table className="explain-table">
          <caption className="sr-only">Index lookup for each query word</caption>
          <thead>
            <tr>
              <th scope="col">Word</th>
              <th scope="col">Term ID</th>
              <th scope="col">Barrel</th>
              <th scope="col">Byte offset</th>
              <th scope="col">Games containing it</th>
              <th scope="col">IDF</th>
              <th scope="col">Read from</th>
            </tr>
          </thead>
          <tbody>
            {terms.map((term) =>
              term.in_index ? (
                <tr key={term.term}>
                  <th scope="row">{term.term}</th>
                  <td>{term.term_id}</td>
                  <td>{term.barrel}</td>
                  <td>{term.byte_offset}</td>
                  <td>{term.doc_freq.toLocaleString()}</td>
                  <td>{term.idf.toFixed(2)}</td>
                  <td>{term.from_cache ? "cache" : "disk"}</td>
                </tr>
              ) : (
                <tr key={term.term}>
                  <th scope="row">{term.term}</th>
                  <td colSpan={6}>not in the index, so no game can match</td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      <p className="explain-note">
        The lexicon gives each word a term ID. The term ID tells us which barrel file holds its postings, and the byte
        offset lets us jump straight to that line without reading the rest of the file. Rarer words (higher IDF) count for more.
      </p>
    </section>
  );
}

function RankingNote({ explain }) {
  const semantic = explain.semantic;
  const similar = semantic ? Object.entries(semantic.similar_words || {}).filter(([, words]) => words.length > 0) : [];
  const operators = explain.operators;
  return (
    <p className="explain-summary">
      {operators
        ? `Query operators: all of [${operators.required.join(", ")}]${operators.any_of.map((group) => ` and one of [${group.join(", ")}]`).join("")}${operators.excluded.length ? `, none of [${operators.excluded.join(", ")}]` : ""}. `
        : ""}
      Ranking: BM25 {explain.boosted ? "plus bonuses for title match, tags, popularity and recency" : "only (bonuses are off)"}.{" "}
      {similar.length > 0
        ? `Related words from GloVe: ${similar.map(([word, words]) => `${word} → ${words.join(", ")}`).join("; ")}.`
        : semantic && semantic.status === "missing"
          ? "Similar-word search is off because no GloVe file was found."
          : semantic && semantic.status === "loading"
            ? "Similar-word search is still loading its word vectors."
            : ""}
    </p>
  );
}
