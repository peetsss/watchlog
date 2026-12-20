import { ArrowRight, Check, Film, Info, Loader2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { RoomBackdrop } from "../../components/RoomBackdrop";
import { WhereToWatch } from "../../components/WhereToWatch";
import type { LobbyView } from "../../lib/adapters";
import type { LobbyAction, LobbyActionPayload } from "../../lib/api-lobby";
import { cx } from "../../lib/cx";
import "./premiere.css";

export function FinalRoom({
  lobby,
  send,
  pendingAction,
  onOpenFilm,
  onLeave,
}: {
  lobby: LobbyView;
  send: (action: LobbyAction, payload?: LobbyActionPayload) => Promise<boolean>;
  pendingAction: string | null;
  onOpenFilm: (movieId: number, trigger?: HTMLElement | null) => void;
  onLeave: () => void;
}) {
  const finalists = lobby.finalists;
  const viewerPicksKey = lobby.viewerPicks.join(",");
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set(lobby.viewerPicks));

  useEffect(() => {
    setSelectedIds(new Set(viewerPicksKey ? viewerPicksKey.split(",").map(Number) : []));
  }, [viewerPicksKey]);

  const locked = lobby.viewerPicks.length > 0;
  const pickPending = pendingAction === "pick";
  const picksRevealed = lobby.picksRevealed;
  const canFinalize = lobby.capabilities.canFinalize;
  const selectedMovieIds = finalists
    .map((finalist) => finalist.movie.id)
    .filter((id) => selectedIds.has(id));
  const selectedCount = selectedMovieIds.length;

  if (!finalists.length) {
    return (
      <section className="final-room is-empty">
        <RoomBackdrop image={undefined} />
        <div className="final-inner final-empty-inner">
          <EmptyState
            icon={<Film size={24} />}
            title="No movie made the cut."
            body="Not one movie got a unanimous yes tonight. That's allowed. Call it a night and try again."
            action={
              <Button variant="ghost" onClick={onLeave}>
                Back home
              </Button>
            }
          />
        </div>
      </section>
    );
  }

  return (
    <section className="premiere-final">
      <RoomBackdrop image={finalists[0]?.movie.backdrop ?? undefined} />

      <div className="premiere-final-inner">
        <header className="premiere-final-head">
          <p className="eyebrow">
            Final round <span className="dot-sep">·</span> {lobby.groupName ?? "Open room"}
          </p>
          <h1 className="display">
            {finalists.length} {finalists.length === 1 ? "movie" : "movies"}. <em>One stage.</em>
          </h1>
          <p className="lede">
            {finalists.length === 1
              ? "One movie made it through. Pick it if you'd watch it — a movie needs everyone's pick to win."
              : `${finalists.length} movies made it through. Pick every movie you'd watch — a movie needs everyone's pick to win.`}
          </p>
        </header>

        <div className="premiere-lineup">
          {finalists.map((finalist, index) => {
            const movie = finalist.movie;
            const selected = selectedIds.has(movie.id);
            return (
              <article
                key={movie.id}
                className={cx("premiere-card", selected && "is-selected", locked && "is-locked")}
              >
                <button
                  type="button"
                  className="premiere-select"
                  onClick={() => {
                    setSelectedIds((current) => {
                      const next = new Set(current);
                      if (next.has(movie.id)) next.delete(movie.id);
                      else next.add(movie.id);
                      return next;
                    });
                  }}
                  aria-pressed={selected}
                  aria-label={`Select ${movie.title}`}
                  disabled={locked || pickPending}
                >
                  <span className="premiere-num">{String(index + 1).padStart(2, "0")}</span>
                  <span className="premiere-poster">
                    {movie.poster ? (
                      <img
                        src={movie.poster}
                        alt={`${movie.title} poster`}
                        width={300}
                        height={450}
                        decoding="async"
                        fetchPriority="high"
                      />
                    ) : (
                      <span className="movie-poster-fallback" aria-hidden="true">
                        <Film size={22} />
                      </span>
                    )}
                    {selected ? (
                      <span className="premiere-check" aria-hidden="true">
                        <Check size={14} strokeWidth={2.8} />
                      </span>
                    ) : null}
                  </span>
                  <span className="premiere-card-copy">
                    <strong>{movie.title}</strong>
                    <span className="premiere-meta">
                      {[
                        movie.year,
                        movie.runtime ? `${movie.runtime} min` : null,
                        movie.genres.slice(0, 2).join(", "),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                    {picksRevealed && finalist.pickCount !== null ? (
                      <span
                        className="premiere-pick-count"
                        style={{ animationDelay: `${index * 30}ms` }}
                      >
                        {finalist.pickCount} {finalist.pickCount === 1 ? "pick" : "picks"}
                      </span>
                    ) : null}
                  </span>
                </button>
                <div className="premiere-actions">
                  <button
                    type="button"
                    className="premiere-about"
                    onClick={(event) => onOpenFilm(movie.id, event.currentTarget)}
                    aria-label={`About ${movie.title}`}
                  >
                    <Info size={15} /> About
                  </button>
                  <div className="premiere-watch">
                    <WhereToWatch watch={finalist.watch} compact />
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </div>

      <div className="premiere-bar">
        <div className="premiere-status" role="status" aria-live="polite">
          {!locked ? (
            <>
              <Sparkles size={15} aria-hidden="true" />
              <span>
                {selectedCount > 0
                  ? `${selectedCount} selected. Lock in when you're ready.`
                  : "Pick at least one movie to lock in."}
              </span>
            </>
          ) : !picksRevealed ? (
            <>
              <Loader2 className="spin" size={15} aria-hidden="true" />
              <span>
                Locked in. {lobby.submittedCount} of {lobby.playerCount} picks are in
                {lobby.viewerIsHost ? " — you can roll when you're ready." : "."}
              </span>
            </>
          ) : (
            <>
              <Check size={15} aria-hidden="true" />
              <span>Everyone has picked. Roll the premiere.</span>
            </>
          )}
        </div>

        {!locked ? (
          <Button
            onClick={() => {
              if (!selectedCount) return;
              void send("pick", { movie_ids: selectedMovieIds });
            }}
            disabled={selectedCount === 0 || pickPending}
          >
            {pickPending ? (
              <>
                <Loader2 className="spin" size={15} /> Locking in…
              </>
            ) : (
              <>
                Lock in {selectedCount} {selectedCount === 1 ? "movie" : "movies"}{" "}
                <ArrowRight size={15} />
              </>
            )}
          </Button>
        ) : canFinalize ? (
          <Button onClick={() => void send("finalize")} disabled={pendingAction === "finalize"}>
            {pendingAction === "finalize" ? (
              <>
                <Loader2 className="spin" size={15} /> Rolling…
              </>
            ) : picksRevealed ? (
              <>
                Roll the pick <ArrowRight size={15} />
              </>
            ) : (
              <>
                Roll with {lobby.submittedCount} of {lobby.playerCount} picks{" "}
                <ArrowRight size={15} />
              </>
            )}
          </Button>
        ) : (
          <Button disabled>Waiting for the room</Button>
        )}
      </div>
    </section>
  );
}
