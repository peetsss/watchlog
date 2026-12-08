import { Film, Info, Star } from "lucide-react";
import type { LobbyView, MovieSummaryView } from "../lib/adapters";
import { useMovieDetail } from "../lib/api-movies";
import { Button } from "./Button";
import { MovieDetailBody } from "./MovieDetailBody";

const VOTE_LABEL = {
  in: "I'm in",
  seen: "Seen it",
  out: "Not for me",
} as const;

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

  const finalist = lobby?.finalists.find((entry) => entry.movie.id === movieId);
  const summary: MovieSummaryView | null =
    (lobby?.currentMovie?.id === movieId ? lobby.currentMovie : null) ??
    finalist?.movie ??
    (lobby?.winner?.id === movieId ? lobby.winner : null);

  const movie = detailQuery.data ?? summary;
  if (!movieId || !movie) return null;

  const isCurrent = lobby?.status === "playing" && lobby?.currentMovie?.id === movie.id;
  const isWinner = lobby?.winner?.id === movie.id;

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
      beforeStory={
        lobby ? (
          <section className="detail-section">
            <h3>In the room</h3>
            <div className="detail-club">
              <div className="detail-club-head">
                <strong>{lobby.groupName ?? "Open room"}</strong>
                <span>{lobby.playerCount} in the room</span>
              </div>
              <div className="detail-club-row">
                {isCurrent && !lobby.revealed ? (
                  <span className="detail-muted">
                    {lobby.viewerVote
                      ? `Your vote: ${VOTE_LABEL[lobby.viewerVote]}. You can change it before the reveal.`
                      : "You haven't voted on this one yet."}
                  </span>
                ) : isCurrent && lobby.revealed && lobby.voteTally ? (
                  <span className="detail-muted">
                    {lobby.voteTally.interested} in · {lobby.voteTally.watched} seen ·{" "}
                    {lobby.voteTally.notInterested} out
                  </span>
                ) : isWinner ? (
                  <span className="detail-muted">Tonight's pick for the room.</span>
                ) : finalist ? (
                  <span className="detail-muted">In the final round.</span>
                ) : (
                  <span className="detail-muted">Not on tonight's table.</span>
                )}
              </div>
            </div>
          </section>
        ) : null
      }
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          {lobby?.groupId ? (
            <span className="detail-muted">
              <Info size={13} aria-hidden="true" /> {lobby.groupName}
            </span>
          ) : null}
        </>
      }
    />
  );
}
