import { ExternalLink } from "lucide-react";
import type { MovieDetailView } from "../lib/adapters";
import { movieRatingSources } from "../lib/ratings";

export function MovieRatings({ movie }: { movie: MovieDetailView }) {
  const sources = movieRatingSources(movie);
  if (!sources.length) return null;

  return (
    <section className="detail-section movie-ratings">
      <h3>Ratings & links</h3>
      <div className="movie-rating-line">
        {sources.map((source, index) => (
          <span className="movie-rating-item" key={source.label}>
            {index > 0 ? (
              <span className="movie-rating-sep" aria-hidden="true">
                ·
              </span>
            ) : null}
            {source.url ? (
              <a
                className="movie-rating-link"
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                <span>{source.label}</span>
                {source.value ? <strong>{source.value}</strong> : null}
                <ExternalLink size={10} aria-hidden="true" />
              </a>
            ) : (
              <span className="movie-rating-link">
                <span>{source.label}</span>
                {source.value ? <strong>{source.value}</strong> : null}
              </span>
            )}
          </span>
        ))}
      </div>
    </section>
  );
}
