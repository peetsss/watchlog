import { Check, Film, Home, Info, Loader2, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { RoomBackdrop } from "../../components/RoomBackdrop";
import { WhereToWatch } from "../../components/WhereToWatch";
import type { LobbyView } from "../../lib/adapters";
import { cx } from "../../lib/cx";
import { priorityPosterLimit } from "../../lib/media-policy";
import { prefetchMovieDetailSheet } from "../../lib/movie-detail-loader";
import { tmdbImageSrcSet, tmdbImageUrl } from "../../lib/tmdb-image";
import "./premiere.css";

const PRIORITY_POSTER_LIMIT = priorityPosterLimit("lobby-winner", "premiere-winner-poster");

export function WinnerRoom({
  lobby,
  onOpenFilm,
  onLeave,
  onRestart,
  pendingAction,
}: {
  lobby: LobbyView;
  onOpenFilm: (movieId: number, trigger?: HTMLElement | null) => void;
  onLeave: () => void;
  onRestart: () => void;
  pendingAction: string | null;
}) {
  const winners = lobby.winners;
  const isGroup = lobby.type === "group";

  if (!winners.length) {
    return (
      <section className="winner-room is-empty">
        <RoomBackdrop />
        <div className="final-inner final-empty-inner">
          <EmptyState
            icon={<Film size={24} />}
            title="No unanimous pick."
            body={
              isGroup
                ? "No movie got everyone's pick tonight, so nothing was added to the watchlist."
                : "No movie got everyone's pick tonight."
            }
            action={
              <div className="empty-actions">
                {lobby.capabilities.canRestart ? (
                  <Button onClick={onRestart} disabled={pendingAction === "restart"}>
                    {pendingAction === "restart" ? (
                      <>
                        <Loader2 className="spin" size={15} /> Starting…
                      </>
                    ) : (
                      "Start over"
                    )}
                  </Button>
                ) : null}
                <Button variant="ghost" onClick={onLeave}>
                  Back home
                </Button>
              </div>
            }
          />
        </div>
      </section>
    );
  }

  const single = winners.length === 1;
  const winnerIds = new Set(winners.map((winner) => winner.movie.id));

  return (
    <section className={cx("premiere-winner", !single && "is-multiple")}>
      <RoomBackdrop image={single ? winners[0]?.movie.backdrop : undefined} className="is-winner" />

      <div className="premiere-winner-inner">
        <header className="premiere-winners-head">
          <p className="eyebrow">
            {single ? "Tonight's pick" : "Tonight's picks"} <span className="dot-sep">·</span>{" "}
            {lobby.groupName ?? "Open room"}
          </p>
          {!single ? (
            <h1 className="display premiere-winners-title">
              {winners.length} movies. <em>One room.</em>
            </h1>
          ) : null}
        </header>

        <div className="premiere-winners-list">
          {winners.map((winner, index) => {
            const film = winner.movie;
            return (
              <article className="premiere-winner-entry" key={film.id}>
                <div className="premiere-winner-poster">
                  {film.poster ? (
                    <img
                      src={tmdbImageUrl(film.poster, "w500") ?? undefined}
                      srcSet={tmdbImageSrcSet(film.poster, ["w342", "w500"])}
                      sizes="(max-width: 760px) 150px, 300px"
                      alt={`${film.title} poster`}
                      width={300}
                      height={450}
                      loading={index < PRIORITY_POSTER_LIMIT ? "eager" : "lazy"}
                      decoding="async"
                      fetchPriority={index < PRIORITY_POSTER_LIMIT ? "high" : "low"}
                    />
                  ) : (
                    <span className="movie-poster-fallback" aria-hidden="true">
                      <Film size={28} />
                    </span>
                  )}
                </div>

                <div className="premiere-winner-copy">
                  {single ? (
                    <h1 className="display premiere-title">{film.title}</h1>
                  ) : (
                    <h2 className="display premiere-title">{film.title}</h2>
                  )}
                  <p className="premiere-meta">
                    {[
                      film.year,
                      film.runtime ? `${film.runtime} min` : null,
                      film.genres.join(", "),
                      film.director ? `Dir. ${film.director}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>

                  <WhereToWatch watch={winner.watch} compact />

                  <button
                    type="button"
                    className="text-button premiere-about-film"
                    onClick={(event) => onOpenFilm(film.id, event.currentTarget)}
                    onPointerEnter={prefetchMovieDetailSheet}
                    onFocus={prefetchMovieDetailSheet}
                  >
                    <Info size={14} /> About the movie
                  </button>

                  <div className="premiere-picked">
                    <Users size={15} aria-hidden="true" />
                    <span>
                      {winner.pickCount} of {lobby.playerCount} picked it
                    </span>
                  </div>
                </div>
              </article>
            );
          })}
        </div>

        {single && lobby.finalists.length ? (
          <div className="premiere-winner-tally">
            {lobby.finalists.map((finalist) => (
              <span
                key={finalist.movie.id}
                className={cx("premiere-chip", winnerIds.has(finalist.movie.id) && "is-winner")}
              >
                {finalist.movie.title} <strong>{finalist.pickCount ?? 0}</strong>
              </span>
            ))}
          </div>
        ) : null}

        <div className="premiere-winners-footer">
          <div className="premiere-winner-actions">
            {isGroup && lobby.groupId ? (
              <Link to={`/groups/${lobby.groupId}`} className="btn btn-secondary btn-md">
                <Check size={16} /> On the watchlist
              </Link>
            ) : null}
            <Button variant="secondary" onClick={onLeave}>
              <Home size={16} /> Back home
            </Button>
          </div>

          {lobby.capabilities.canRestart ? (
            <button
              type="button"
              className="text-button premiere-again"
              onClick={onRestart}
              disabled={pendingAction === "restart"}
            >
              {pendingAction === "restart" ? "Starting another night…" : "Start another night"}
            </button>
          ) : null}
        </div>
      </div>

      <p className="premiere-credit">The room has spoken.</p>
    </section>
  );
}
