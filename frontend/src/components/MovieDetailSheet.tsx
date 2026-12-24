import { Film, Star } from "lucide-react";
import type { LobbyView, MovieSummaryView } from "../lib/adapters";
import { useMovieDetail } from "../lib/api-movies";
import { useSession } from "../state/Session";
import { Button } from "./Button";
import { MovieDetailBody } from "./MovieDetailBody";
import { PersonalActions } from "./PersonalActions";

export function MovieDetailSheet({
  movieId,
  lobby,
  open,
  onOpenChange,
}: {
  movieId: number | null;
  lobby: LobbyView | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const detailQuery = useMovieDetail(open ? movieId : null);
  const { status } = useSession();

  const finalist = lobby?.finalists.find((entry) => entry.movie.id === movieId);
  const winner = lobby?.winners.find((entry) => entry.movie.id === movieId);
  const summary: MovieSummaryView | null =
    (lobby?.currentMovie?.id === movieId ? lobby.currentMovie : null) ??
    finalist?.movie ??
    winner?.movie ??
    null;

  const movie = detailQuery.data ?? summary;
  if (!movieId || !movie) return null;

  const isCurrent = lobby?.status === "playing" && lobby?.currentMovie?.id === movie.id;
  const isWinner = lobby?.winners.some((entry) => entry.movie.id === movie.id) ?? false;

  return (
    <MovieDetailBody
      movie={movie}
      detail={detailQuery.data ?? null}
      open={open}
      onOpenChange={onOpenChange}
      description={`Movie details for ${movie.title} and its place in tonight's room.`}
      eyebrow={
        isWinner ? (
          <>
            <Star size={13} fill="currentColor" aria-hidden="true" /> Tonight's pick
          </>
        ) : finalist ? (
          <>
            <Star size={13} aria-hidden="true" /> Finalist
          </>
        ) : isCurrent ? (
          <>
            <Film size={13} aria-hidden="true" /> On the table
          </>
        ) : (
          "The room"
        )
      }
      chip={
        isWinner ? (
          <span className="detail-chip is-positive">The room has spoken</span>
        ) : finalist && lobby?.picksRevealed ? (
          <span className="detail-chip">
            {finalist.pickCount ?? 0} {finalist.pickCount === 1 ? "pick" : "picks"}
          </span>
        ) : null
      }
      creditsPending={detailQuery.isPending}
      personalActions={
        status === "member" ? (
          <PersonalActions
            variant="panel"
            movie={{
              title: movie.title,
              movieId: movie.id,
              tmdbId: movie.tmdbId,
              mediaType: movie.mediaType,
            }}
          />
        ) : undefined
      }
      footer={
        <Button variant="ghost" onClick={() => onOpenChange(false)}>
          Close
        </Button>
      }
    />
  );
}
