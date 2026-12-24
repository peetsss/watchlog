import { Check, Loader2, Plus, Star } from "lucide-react";
import type { GroupSummaryView, MovieSearchView } from "../lib/adapters";
import type { PersonalStatus } from "../lib/model/personal";
import { Button } from "./Button";
import { Modal } from "./Modal";
import { MoviePoster } from "./MoviePoster";
import { PersonalActions } from "./PersonalActions";

type SearchMovieDialogBase = {
  movie: MovieSearchView | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onPersonalWantAdded?: () => void;
  onPersonalActionError?: (message: string) => void;
  onPersonalStatusCommitted?: (status: PersonalStatus) => void;
  personalNotice?: string | null;
};

type SearchMovieDialogProps = SearchMovieDialogBase &
  (
    | {
        mode: "group";
        group: GroupSummaryView | null;
        added: boolean;
        pending: boolean;
        onAdd: () => void;
      }
    | {
        mode: "list";
      }
  );

export function SearchMovieDialog(props: SearchMovieDialogProps) {
  const { movie, open, onOpenChange, onPersonalWantAdded, personalNotice } = props;
  const listMode = props.mode === "list";

  if (!movie) return null;

  const groupFooter =
    props.mode === "group" ? (
      <Button onClick={props.onAdd} disabled={props.added || props.pending || !props.group}>
        {props.pending ? (
          <>
            <Loader2 className="spin" size={15} /> Adding…
          </>
        ) : props.added ? (
          <>
            <Check size={15} /> Added
          </>
        ) : (
          <>
            <Plus size={15} /> Add to {props.group?.name ?? "group"}
          </>
        )}
      </Button>
    ) : null;

  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={movie.title}
      description={[movie.year, movie.mediaType === "series" ? "Series" : "Movie"]
        .filter(Boolean)
        .join(" · ")}
      footer={
        <>
          <Button
            variant="ghost"
            className="search-dialog-close"
            onClick={() => onOpenChange(false)}
          >
            Close
          </Button>
          {groupFooter}
        </>
      }
    >
      <div className="search-detail">
        <div className="search-detail-poster">
          <MoviePoster src={movie.poster} title={movie.title} />
        </div>
        <div className="search-detail-copy">
          {movie.tmdbScore !== null ? (
            <p className="search-detail-rating">
              <Star size={12} fill="currentColor" aria-hidden="true" /> TMDB{" "}
              <strong>{movie.tmdbScore.toFixed(1)}</strong>
            </p>
          ) : null}
          <p className="search-detail-overview">
            {movie.overview ||
              (listMode
                ? "No synopsis yet. Add it to My list to load the full details."
                : "No synopsis yet. Add it to a watchlist to load the full details.")}
          </p>
        </div>
      </div>
      <div className="search-detail-personal">
        <p className="search-detail-personal-label">My list</p>
        <PersonalActions
          variant={listMode ? "list" : "panel"}
          movie={{
            title: movie.title,
            movieId: movie.movieId,
            tmdbId: movie.tmdbId,
            mediaType: movie.mediaType,
          }}
          onWantAdded={onPersonalWantAdded}
          onActionError={props.onPersonalActionError}
          onStatusCommitted={props.onPersonalStatusCommitted}
        />
        <p className="search-detail-personal-notice" role="status" aria-live="polite">
          {personalNotice ? (
            <>
              <Check size={13} aria-hidden="true" />
              <span>{personalNotice}</span>
            </>
          ) : null}
        </p>
      </div>
    </Modal>
  );
}
