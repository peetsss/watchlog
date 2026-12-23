import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Eye, Info, Loader2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Avatar } from "../../components/Avatar";
import { Button } from "../../components/Button";
import { MovieRatings } from "../../components/MovieRatings";
import { PersonalScoreEditor } from "../../components/PersonalScoreEditor";
import { WhereToWatch } from "../../components/WhereToWatch";
import type { LobbyView, LobbyVote } from "../../lib/adapters";
import { VOTE_TO_API } from "../../lib/adapters";
import type { LobbyAction, LobbyActionPayload } from "../../lib/api-lobby";
import { useMovieDetail } from "../../lib/api-movies";
import { usePersonalList, useSetPersonalEntry } from "../../lib/api-personal";
import { cx } from "../../lib/cx";
import { findPersonalEntry } from "../../lib/model/personal";
import { prefetchMovieDetailSheet } from "../../lib/movie-detail-loader";
import { invalidatePersonalSurfaces } from "../../lib/query-policy";
import { ROOM_BACKDROP_SIZES, tmdbImageSrcSet, tmdbImageUrl } from "../../lib/tmdb-image";
import { useOverlayOpen } from "../../state/Overlay";
import "./reel.css";

const VOTE_LABEL: Record<LobbyVote, string> = {
  in: "I'm in",
  seen: "Seen it",
  out: "Not for me",
};

const VOTE_OPTIONS: Array<{
  choice: LobbyVote;
  label: string;
  help: string;
  icon: typeof Check;
}> = [
  { choice: "in", label: "I'm in", help: "Put it on the shortlist", icon: Check },
  { choice: "seen", label: "Seen it", help: "Already watched", icon: Eye },
  { choice: "out", label: "Not for me", help: "Skip it tonight", icon: X },
];

function ballotMark(choice: LobbyVote) {
  if (choice === "in") return <Check size={9} strokeWidth={3.2} />;
  if (choice === "seen") return <Eye size={9} strokeWidth={2.8} />;
  return <X size={9} strokeWidth={3.2} />;
}

export function PlayingRoom({
  lobby,
  send,
  pendingAction,
  onOpenFilm,
}: {
  lobby: LobbyView;
  send: (action: LobbyAction, payload?: LobbyActionPayload) => Promise<boolean>;
  pendingAction: string | null;
  onOpenFilm: (movieId: number, trigger?: HTMLElement | null) => void;
}) {
  const movie = lobby.currentMovie;
  const viewerPlayer = lobby.players.find((player) => player.id === lobby.viewerId);
  const viewerIsMember = viewerPlayer !== undefined && !viewerPlayer.isGuest;
  const movieDetail = useMovieDetail(movie?.id ?? null);
  const queryClient = useQueryClient();
  const personalList = usePersonalList(viewerIsMember);
  const setEntry = useSetPersonalEntry();
  const overlayOpen = useOverlayOpen();
  const votingRef = useRef(false);
  const autoAdvanceTimer = useRef<number | null>(null);
  const scheduledReveal = useRef<string | null>(null);
  const sendRef = useRef(send);
  const [backdropLoadedId, setBackdropLoadedId] = useState<number | null>(null);
  const pendingSeenMovieId = useRef<number | null>(null);
  const dismissedScoreMovies = useRef(new Set<number>());
  const scoreMovieKey = `${lobby.poolIndex}:${movie?.id ?? ""}`;
  const scoreMovieKeyRef = useRef(scoreMovieKey);
  const [scoreMovieId, setScoreMovieId] = useState<number | null>(null);

  useEffect(() => {
    sendRef.current = send;
  }, [send]);

  useEffect(() => {
    if (scoreMovieKeyRef.current === scoreMovieKey) return;
    scoreMovieKeyRef.current = scoreMovieKey;
    setScoreMovieId(null);
    pendingSeenMovieId.current = null;
  }, [scoreMovieKey]);

  useEffect(() => {
    if (lobby.revealed) setScoreMovieId(null);
  }, [lobby.revealed]);

  useEffect(() => {
    const pendingMovieId = pendingSeenMovieId.current;
    if (pendingMovieId === null || pendingMovieId !== movie?.id) return;
    if (!viewerIsMember) {
      pendingSeenMovieId.current = null;
      return;
    }
    if (lobby.viewerVote !== "seen") {
      if (lobby.revealed) {
        pendingSeenMovieId.current = null;
        setScoreMovieId(null);
      }
      return;
    }
    pendingSeenMovieId.current = null;
    invalidatePersonalSurfaces(queryClient, pendingMovieId);
    if (lobby.revealed || dismissedScoreMovies.current.has(pendingMovieId)) {
      setScoreMovieId(null);
      return;
    }
    setScoreMovieId(pendingMovieId);
  }, [lobby.revealed, lobby.viewerVote, movie?.id, queryClient, viewerIsMember]);

  useEffect(() => {
    if (pendingAction !== "vote") votingRef.current = false;
  }, [pendingAction]);

  useEffect(() => {
    if (movie?.id == null || !lobby.revealed) {
      scheduledReveal.current = null;
      return;
    }
    const revealKey = `${movie.id}:${lobby.poolIndex}`;
    if (scheduledReveal.current === revealKey) return;
    scheduledReveal.current = revealKey;
    autoAdvanceTimer.current = window.setTimeout(() => {
      autoAdvanceTimer.current = null;
      void sendRef.current("next-round");
    }, 2000);
    return () => {
      scheduledReveal.current = null;
      if (autoAdvanceTimer.current !== null) {
        window.clearTimeout(autoAdvanceTimer.current);
        autoAdvanceTimer.current = null;
      }
    };
  }, [lobby.poolIndex, lobby.revealed, movie?.id]);

  const castVote = useCallback(
    (choice: LobbyVote) => {
      if (!movie || lobby.revealed || lobby.viewerVote === choice || votingRef.current) return;
      const targetMovieId = movie.id;
      pendingSeenMovieId.current = viewerIsMember && choice === "seen" ? targetMovieId : null;
      votingRef.current = true;
      void send("vote", {
        movie_id: targetMovieId,
        choice: VOTE_TO_API[choice],
      }).then((ok) => {
        if (!ok) {
          votingRef.current = false;
          if (pendingSeenMovieId.current === targetMovieId) pendingSeenMovieId.current = null;
        }
      });
    },
    [lobby.revealed, lobby.viewerVote, movie, send, viewerIsMember],
  );

  useEffect(() => {
    if (!movie || lobby.revealed || pendingAction === "vote") return;

    const handleKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
      if (overlayOpen) return;
      const option = VOTE_OPTIONS[Number(event.key) - 1];
      if (!option) return;
      castVote(option.choice);
    };

    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [castVote, lobby.revealed, movie, overlayOpen, pendingAction]);

  if (!movie) {
    return (
      <section className="reel-room" data-no-pull>
        <div className="reel-scrim" aria-hidden="true" />
        <div className="reel-content">
          <p className="session-loading" role="status">
            <Loader2 className="spin" size={17} aria-hidden="true" />
            <span>Loading the next movie…</span>
          </p>
        </div>
      </section>
    );
  }

  const myVote = lobby.viewerVote;
  const reveal = lobby.revealed;
  const tally = lobby.voteTally;
  const segments = Math.min(Math.max(lobby.poolSize, 1), 12);
  const activeSegment = Math.min(
    segments - 1,
    Math.floor((lobby.poolIndex / Math.max(lobby.poolSize, 1)) * segments),
  );
  const moveOn = () => {
    if (autoAdvanceTimer.current !== null) {
      window.clearTimeout(autoAdvanceTimer.current);
      autoAdvanceTimer.current = null;
    }
    void send("next-round");
  };
  const personalListSettled =
    personalList.isSuccess && !personalList.isFetching && !personalList.isRefetchError;
  const showScoreStrip =
    viewerIsMember && !reveal && scoreMovieId === movie.id && personalListSettled;
  const existingEntry = findPersonalEntry(personalList.data, {
    movieId: movie.id,
    tmdbId: movie.tmdbId,
    mediaType: movie.mediaType,
  });
  const suggestedScore =
    existingEntry?.status === "watched" && existingEntry.score !== null ? existingEntry.score : 8;
  const saveScore = async (score: number) => {
    await setEntry.mutateAsync({
      target: { movieId: movie.id },
      status: "watched",
      score,
    });
    dismissedScoreMovies.current.add(movie.id);
    setScoreMovieId(null);
  };
  const skipScore = () => {
    dismissedScoreMovies.current.add(movie.id);
    setScoreMovieId(null);
  };

  const backdropReady = backdropLoadedId === movie.id;

  return (
    <section className="reel-room" data-no-pull>
      {movie.backdrop ? (
        <img
          key={movie.id}
          className={cx("reel-bg", backdropReady && "is-active")}
          src={tmdbImageUrl(movie.backdrop, "w1280") ?? undefined}
          srcSet={tmdbImageSrcSet(movie.backdrop, ROOM_BACKDROP_SIZES)}
          sizes="100vw"
          alt=""
          width={1280}
          height={720}
          loading="lazy"
          fetchPriority="low"
          decoding="async"
          aria-hidden="true"
          onLoad={() => setBackdropLoadedId(movie.id)}
          onError={() => setBackdropLoadedId(movie.id)}
        />
      ) : (
        <div key={movie.id} className="reel-bg is-active" aria-hidden="true" />
      )}
      <div className="reel-scrim" aria-hidden="true" />

      <div className="reel-content">
        <header className="reel-head">
          <p className="eyebrow">
            Movie {lobby.roundNumber} of {lobby.poolSize} <span className="dot-sep">·</span>{" "}
            {lobby.playerCount} in the room
          </p>
          <h1 className="display">The reel.</h1>
          <p className="lede">One movie at a time. The next one is already waiting.</p>
        </header>

        <div className="reel-deck">
          <article key={movie.id} className="reel-card is-current">
            <button
              type="button"
              className="reel-poster"
              onClick={(event) => onOpenFilm(movie.id, event.currentTarget)}
              onPointerEnter={prefetchMovieDetailSheet}
              onFocus={prefetchMovieDetailSheet}
              aria-label={`Open details for ${movie.title}`}
            >
              {movie.poster ? (
                <img
                  src={tmdbImageUrl(movie.poster, "w500") ?? undefined}
                  srcSet={tmdbImageSrcSet(movie.poster, ["w342", "w500"])}
                  sizes="(max-width: 760px) 42vw, 300px"
                  alt={`${movie.title} poster`}
                  width={300}
                  height={450}
                  loading="eager"
                  draggable={false}
                  decoding="async"
                  fetchPriority="high"
                />
              ) : (
                <span className="movie-poster-fallback" aria-hidden="true">
                  <Info size={24} />
                </span>
              )}
            </button>

            <div className="reel-copy">
              {myVote && !reveal ? (
                <span className="reel-stamp is-waiting">
                  {pendingAction === "vote" ? (
                    <>
                      <Loader2 className="spin" size={14} aria-hidden="true" /> Saving vote…
                    </>
                  ) : (
                    "Vote in — change anytime"
                  )}
                </span>
              ) : null}

              {reveal ? (
                <span className={cx("reel-stamp", lobby.shortlisted ? "is-yes" : "is-no")}>
                  {lobby.shortlisted ? (
                    <Check size={14} aria-hidden="true" />
                  ) : (
                    <X size={14} aria-hidden="true" />
                  )}
                  {lobby.shortlisted ? "On the shortlist" : "Skipped tonight"}
                </span>
              ) : null}

              <h2 className="display">{movie.title}</h2>
              <p className="reel-meta">
                {[
                  movie.year,
                  movie.runtime ? `${movie.runtime} min` : null,
                  movie.genres.join(", "),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {movie.director ? (
                <p className="reel-director">Directed by {movie.director}</p>
              ) : null}
              {movie.description ? <p className="reel-synopsis">{movie.description}</p> : null}
              <div className="reel-details">
                {movieDetail.data ? (
                  <>
                    <MovieRatings movie={movieDetail.data} />
                    <WhereToWatch watch={movieDetail.data.watch} compact />
                  </>
                ) : null}
              </div>
              <p className="reel-open-hint">Tap the poster for cast, links and full details.</p>
            </div>
          </article>
        </div>

        <div className="reel-progress" aria-hidden="true">
          {Array.from({ length: segments }, (_, index) => (
            <span
              // biome-ignore lint/suspicious/noArrayIndexKey: the progress dots are a fixed-length decorative list
              key={index}
              className={cx(
                "reel-dot",
                index === activeSegment && "is-active",
                index < activeSegment && "is-past",
              )}
            />
          ))}
        </div>

        <div className="reel-panel">
          {!reveal ? (
            <>
              <div className="reel-call">
                <span className="section-kicker">Your call</span>
                <p>{myVote ? "Change your mind?" : "Are you in?"}</p>
              </div>
              <div className="reel-choices">
                {VOTE_OPTIONS.map((option, index) => {
                  const Icon = option.icon;
                  return (
                    <button
                      key={option.choice}
                      type="button"
                      className={cx(
                        "reel-choice",
                        option.choice === "in" && "is-in",
                        myVote === option.choice && "is-selected",
                      )}
                      aria-pressed={myVote === option.choice}
                      onClick={() => castVote(option.choice)}
                      disabled={pendingAction === "vote"}
                    >
                      <Icon size={17} strokeWidth={2.2} aria-hidden="true" />
                      <span>{option.label}</span>
                      <kbd>{index + 1}</kbd>
                    </button>
                  );
                })}
              </div>
              <p className="reel-hint" role="status" aria-live="polite">
                {pendingAction === "vote"
                  ? "Saving your vote…"
                  : myVote
                    ? `You chose “${VOTE_LABEL[myVote]}”. You can change it until the reveal.`
                    : "A unanimous yes puts it on the shortlist. Votes reveal together."}
              </p>
              {showScoreStrip ? (
                <section className="reel-score-strip" aria-label={`Score ${movie.title}`}>
                  <div className="reel-score-strip-copy">
                    <span className="section-kicker">Seen it</span>
                    <p>Want to score it now?</p>
                  </div>
                  <PersonalScoreEditor
                    key={`${movie.id}:${suggestedScore}`}
                    movieTitle={movie.title}
                    initialScore={suggestedScore}
                    onSave={saveScore}
                    onCancel={skipScore}
                    cancelLabel="Skip"
                  />
                </section>
              ) : null}
            </>
          ) : (
            <div
              className={cx("reel-result", lobby.shortlisted ? "is-yes" : "is-no")}
              role="status"
              aria-live="polite"
            >
              <div className="reel-result-copy">
                <span className="section-kicker">
                  {lobby.shortlisted ? "On the shortlist" : "Skipped tonight"}
                </span>
                <h2 className="display">
                  {lobby.shortlisted ? "Everyone was in." : "Not everyone was in."}
                </h2>
                <p>
                  {lobby.shortlisted
                    ? `${movie.title} moves to the shortlist.`
                    : `${tally?.interested ?? 0} of ${tally?.total ?? lobby.playerCount} were in. A movie needs every vote.`}
                </p>
              </div>

              <div className="reel-ballot-strip">
                {lobby.ballot.map(({ person, choice }, index) => (
                  <span
                    key={person.id}
                    className={cx("reel-ballot-line", `is-${choice}`)}
                    style={{ animationDelay: `${Math.min(index, 5) * 25}ms` }}
                    role="img"
                    aria-label={`${person.name}: ${VOTE_LABEL[choice]}`}
                    title={`${person.name}: ${VOTE_LABEL[choice]}`}
                  >
                    <Avatar person={person} size={26} />
                    <span className="reel-ballot-mark" aria-hidden="true">
                      {ballotMark(choice)}
                    </span>
                  </span>
                ))}
              </div>

              <Button onClick={moveOn} disabled={pendingAction === "next-round"}>
                {pendingAction === "next-round" ? (
                  <>
                    <Loader2 className="spin" size={15} /> Moving on…
                  </>
                ) : (
                  <>
                    {lobby.remainingCount <= 1 ? "Finish the reel" : "Next movie"}{" "}
                    <ArrowRight size={16} />
                  </>
                )}
              </Button>
            </div>
          )}

          {lobby.capabilities.canAdvance && !reveal ? (
            <button
              type="button"
              className="text-button subtle"
              onClick={() => void send("advance")}
              disabled={pendingAction === "advance"}
            >
              {pendingAction === "advance" ? "Skipping…" : "Skip this movie"}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}
