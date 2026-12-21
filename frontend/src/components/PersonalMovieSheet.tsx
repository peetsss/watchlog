import { Bookmark, Eye, Star } from "lucide-react";
import { useMovieDetail } from "../lib/api-movies";
import type { PersonalEntryView } from "../lib/model/personal";
import { Button } from "./Button";
import { MovieDetailBody } from "./MovieDetailBody";
import { PersonalActions } from "./PersonalActions";

export function PersonalMovieSheet({
  entry,
  open,
  onOpenChange,
}: {
  entry: PersonalEntryView | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const detailQuery = useMovieDetail(open && entry ? entry.movie.id : null);

  if (!entry) return null;

  const movie = entry.movie;
  const score = entry.status === "watched" ? entry.score : null;

  return (
    <MovieDetailBody
      movie={movie}
      detail={detailQuery.data ?? null}
      open={open}
      onOpenChange={onOpenChange}
      description={`Movie details for ${movie.title} and its place in My list.`}
      eyebrow={
        entry.status === "want_to_watch" ? (
          <>
            <Bookmark size={13} aria-hidden="true" /> Want to watch
          </>
        ) : entry.status === "seen" ? (
          <>
            <Eye size={13} aria-hidden="true" /> Seen
          </>
        ) : (
          <>
            <Eye size={13} aria-hidden="true" /> Watched
          </>
        )
      }
      chip={
        score !== null ? (
          <span className="detail-chip is-positive">
            <Star size={11} fill="currentColor" aria-hidden="true" /> {score.toFixed(1)} your score
          </span>
        ) : null
      }
      creditsPending={detailQuery.isPending}
      personalActions={
        <PersonalActions
          variant="panel"
          movie={{
            title: movie.title,
            movieId: movie.id,
            tmdbId: movie.tmdbId,
            mediaType: movie.mediaType,
          }}
        />
      }
      footer={
        <Button variant="ghost" onClick={() => onOpenChange(false)}>
          Close
        </Button>
      }
    />
  );
}
