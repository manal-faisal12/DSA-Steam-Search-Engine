// ScoreDetails.jsx: the per-game score breakdown (BM25 per word, then each metadata bonus),
// so it is visible exactly why one game ranks above another.
export default function ScoreDetails({ breakdown }) {
  if (!breakdown) return null;
  return (
    <details className="score-details">
      <summary>Why this result? (score {breakdown.bm25.toFixed(2)})</summary>
      <div className="table-scroll">
        <table className="explain-table">
          <caption className="sr-only">BM25 score contribution of each query word</caption>
          <thead>
            <tr>
              <th scope="col">Word</th>
              <th scope="col">Times in this game</th>
              <th scope="col">IDF</th>
              <th scope="col">Score</th>
            </tr>
          </thead>
          <tbody>
            {breakdown.terms.map((part) => (
              <tr key={part.term}>
                <th scope="row">{part.term}</th>
                <td>{part.tf}</td>
                <td>{part.idf.toFixed(2)}</td>
                <td>{part.score.toFixed(3)}</td>
              </tr>
            ))}
            {breakdown.bonuses.map((bonus) => (
              <tr key={bonus.name}>
                <th scope="row">{bonus.name}</th>
                <td colSpan={2}>bonus</td>
                <td>{Number(bonus.score).toFixed(3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="explain-note">
        BM25 adds up one score per query word: IDF × tf×(k1+1) ÷ (tf + k1×(1 − b + b×length÷average length)).
        This game has {breakdown.doc_length} indexed words; the average is {breakdown.avg_doc_len}.
        Words that are rare in the catalogue, or repeated in a short description, score higher.
      </p>
    </details>
  );
}
