import { Dialog } from "@base-ui/react/dialog";
import { Loader2, X } from "lucide-react";
import { type ReactNode, useRef } from "react";
import type { MovieDetailView, MovieSummaryView } from "../lib/adapters";
import { tmdbImageUrl } from "../lib/tmdb-image";
import { useSheetSwipe } from "../lib/useSheetSwipe";
import { useOverlayRegistration } from "../state/Overlay";
import { MoviePoster } from "./MoviePoster";
import { MovieRatings } from "./MovieRatings";
import { WhereToWatch } from "./WhereToWatch";

type MovieDetailBodyProps = {
  movie: MovieSummaryView;
  detail: MovieDetailView | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  description: string;
  eyebrow: ReactNode;
  chip?: ReactNode;
  personalActions?: ReactNode;
  beforeStory?: ReactNode;
  afterWatch?: ReactNode;
  creditsPending?: boolean;
  footer: ReactNode;
};

export function MovieDetailBody({
  movie,
  detail,
  open,
  onOpenChange,
  description,
  eyebrow,
  chip,
  personalActions,
  beforeStory,
  afterWatch,
  creditsPending = false,
  footer,
}: MovieDetailBodyProps) {
  const swipe = useSheetSwipe(open, () => onOpenChange(false));
  const closeRef = useRef<HTMLButtonElement>(null);
  useOverlayRegistration(open);
  const cast = detail?.cast.slice(0, 5) ?? [];
  const credits = [
    { label: "Director", value: movie.director ?? detail?.director },
    ...(detail
      ? [
          { label: "Writers", value: detail.writers.length ? detail.writers.join(", ") : null },
          { label: "Cast", value: cast.length ? cast.join(", ") : null },
          { label: "Language", value: detail.language },
        ]
      : []),
  ].filter((entry) => entry.value);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="detail-overlay" />
        <Dialog.Popup className="detail-sheet" initialFocus={closeRef}>
          <Dialog.Description className="sr-only">{description}</Dialog.Description>

          <div className="detail-hero" {...swipe}>
            <div
              className="detail-backdrop"
              style={
                movie.backdrop
                  ? { backgroundImage: `url(${tmdbImageUrl(movie.backdrop, "w780")})` }
                  : undefined
              }
              aria-hidden="true"
            />
            <div className="detail-hero-scrim" />
            <Dialog.Close
              ref={closeRef}
              type="button"
              className="icon-button detail-close"
              aria-label="Close movie details"
            >
              <X size={18} />
            </Dialog.Close>

            <div className="detail-heading">
              <div className="detail-poster">
                <MoviePoster src={movie.poster} title={movie.title} />
              </div>
              <div className="detail-heading-copy">
                <p className="eyebrow">{eyebrow}</p>
                <Dialog.Title className="detail-title">{movie.title}</Dialog.Title>
                <p className="detail-meta">
                  {[
                    movie.year,
                    movie.runtime ? `${movie.runtime} min` : null,
                    movie.genres.join(", "),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {detail?.tagline ? <p className="detail-tagline">“{detail.tagline}”</p> : null}
                {chip}
              </div>
            </div>
          </div>

          {/* biome-ignore lint/a11y/noNoninteractiveTabindex: scrollable detail body needs keyboard focus */}
          <section className="detail-body" aria-label="Movie details" tabIndex={0}>
            {personalActions ? (
              <section className="detail-section personal-detail-section">
                <h3>My list</h3>
                {personalActions}
              </section>
            ) : null}

            {beforeStory}

            <section className="detail-section">
              <h3>The story</h3>
              <p>{movie.description || "No synopsis yet."}</p>
            </section>

            <section className="detail-section">
              <h3>The credits</h3>
              {creditsPending ? (
                <p className="detail-muted">
                  <Loader2 className="spin" size={13} aria-hidden="true" /> Loading credits…
                </p>
              ) : credits.length ? (
                <dl className="detail-credits">
                  {credits.map((entry) => (
                    <div key={entry.label}>
                      <dt>{entry.label}</dt>
                      <dd>{entry.value}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="detail-muted">No credits yet.</p>
              )}
            </section>

            {detail ? <MovieRatings movie={detail} /> : null}
            {detail ? <WhereToWatch watch={detail.watch} /> : null}

            {afterWatch}
          </section>

          <div className="detail-footer">{footer}</div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
