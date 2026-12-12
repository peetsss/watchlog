import { useQueryClient } from "@tanstack/react-query";
import { Film, Loader2, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Button } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { MovieDetailSheet } from "../../components/MovieDetailSheet";
import { PublicFrame } from "../../components/PublicFrame";
import { ScreenState } from "../../components/ScreenState";
import { SkipLink } from "../../components/SkipLink";
import { Wordmark } from "../../components/Wordmark";
import type { LobbyView } from "../../lib/adapters";
import { ApiError } from "../../lib/api";
import { cx } from "../../lib/cx";
import { CLOSED_ROOM_COPY, roomGate } from "../../lib/lobby-session";
import { prefetchHome } from "../../lib/prefetch";
import { invalidateSession } from "../../lib/query-policy";
import { useLobbyRoom } from "../../lib/useLobbyRoom";
import { usePageTitle } from "../../lib/usePageTitle";
import { useSession } from "../../state/Session";
import { useToast } from "../../state/Toast";
import { FinalRoom } from "./FinalRoom";
import { PlayingRoom } from "./PlayingRoom";
import { WaitingRoom } from "./WaitingRoom";
import { WinnerRoom } from "./WinnerRoom";

const POOL_LABELS = {
  random: "Random",
  taste: "Group taste",
  popular: "Popular picks",
} as const;

function stageLabel(lobby: LobbyView): string {
  if (lobby.status === "ready") return "Waiting room";
  if (lobby.status === "playing") return `Movie ${lobby.roundNumber} of ${lobby.poolSize}`;
  if (lobby.status === "final_round") return "Final round";
  return "The pick";
}

function ClosedRoom({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: React.ReactNode;
}) {
  return (
    <PublicFrame footer={false}>
      <EmptyState icon={<Film size={24} />} title={title} body={body} action={action} />
    </PublicFrame>
  );
}

export function LobbyPage() {
  const { id } = useParams<{ id: string }>();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { status, person } = useSession();
  const { showToast } = useToast();
  const lastTrigger = useRef<HTMLElement | null>(null);
  const shellRef = useRef<HTMLDivElement | null>(null);
  const room = useLobbyRoom(id);
  const currentLobby = room.lobby;

  const rawMovie = params.get("film");
  const detailMovieId =
    rawMovie !== null && Number.isFinite(Number(rawMovie)) ? Number(rawMovie) : null;

  usePageTitle(
    detailMovieId
      ? currentLobby?.currentMovie?.id === detailMovieId
        ? currentLobby.currentMovie.title
        : "Movie"
      : currentLobby
        ? currentLobby.stage === "winner"
          ? "Tonight's pick"
          : "Movie night"
        : "Room closed",
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: scroll to the top whenever the night advances
  useEffect(() => {
    window.scrollTo(0, 0);
    if (shellRef.current) shellRef.current.scrollTop = 0;
  }, [currentLobby?.stage, currentLobby?.roundNumber]);

  useEffect(() => {
    if (room.restartedTo) {
      navigate(`/lobby/${room.restartedTo}`, { replace: true });
    }
  }, [navigate, room.restartedTo]);

  useEffect(() => {
    if (room.closed === "left") {
      navigate("/", { replace: true });
    }
  }, [navigate, room.closed]);

  useEffect(() => {
    if (room.closed === "unauthorized") {
      const next = id ? `/lobby/${id}` : "/";
      navigate(`/auth?next=${encodeURIComponent(next)}`, { replace: true });
    }
  }, [id, navigate, room.closed]);

  useEffect(() => {
    if (room.actionMessage) showToast(room.actionMessage);
  }, [room.actionMessage, showToast]);

  useEffect(() => {
    if (room.error instanceof ApiError && room.error.status === 401) {
      invalidateSession(queryClient);
    }
  }, [queryClient, room.error]);

  const openFilm = (movieId: number, trigger?: HTMLElement | null) => {
    lastTrigger.current =
      trigger ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    const next = new URLSearchParams(params);
    next.set("film", String(movieId));
    setParams(next);
  };

  const closeFilm = () => {
    const trigger = lastTrigger.current;
    const next = new URLSearchParams(params);
    next.delete("film");
    setParams(next, { replace: true });
    window.setTimeout(() => {
      if (trigger?.isConnected) trigger.focus();
    }, 50);
  };

  const exitRoom = async () => {
    if (!currentLobby) {
      navigate("/");
      return;
    }
    if (currentLobby.status === "finished") {
      navigate("/");
      return;
    }
    const ok = currentLobby.viewerIsHost ? await room.end() : await room.leave();
    if (ok) navigate("/");
  };

  const gate = roomGate({
    lobby: currentLobby,
    error: room.error,
    closed: room.closed,
  });

  if (gate.kind === "loading") {
    return (
      <PublicFrame footer={false}>
        <ScreenState state="loading" label="Opening the room…" />
      </PublicFrame>
    );
  }

  if (gate.kind === "closed") {
    const copy = CLOSED_ROOM_COPY[gate.reason];
    return (
      <ClosedRoom
        title={copy.title}
        body={copy.body}
        action={<Button onClick={() => navigate("/")}>Back home</Button>}
      />
    );
  }

  if (gate.kind === "error") {
    return (
      <ClosedRoom
        title="The room didn't load."
        body={gate.error.message}
        action={<Button onClick={() => void room.refetch()}>Try again</Button>}
      />
    );
  }

  const lobby = gate.lobby;

  return (
    <div ref={shellRef} className={cx("lobby-shell", `stage-${lobby.stage}`)}>
      <SkipLink />
      <header className="lobby-top">
        <Wordmark prefetchOnIntent={status === "member"} />
        <div className="room-meta">
          <span className="room-name">
            {lobby.groupName ??
              `Hosted by ${lobby.players.find((player) => player.isHost)?.name ?? "a member"}`}
          </span>
          <span className="tag">{POOL_LABELS[lobby.poolStrategy]}</span>
          {room.connection === "offline" ? <span className="tag">Reconnecting</span> : null}
          <span className="room-stage">{stageLabel(lobby)}</span>
        </div>
        <button
          type="button"
          className="room-exit"
          onClick={() => void exitRoom()}
          onFocus={status === "member" ? prefetchHome : undefined}
          onMouseEnter={status === "member" ? prefetchHome : undefined}
          disabled={room.pendingAction === "leave" || room.pendingAction === "end"}
          aria-label={
            lobby.status === "finished"
              ? "Go home"
              : lobby.viewerIsHost
                ? "End the room and go home"
                : "Leave the room and go home"
          }
        >
          {room.pendingAction === "leave" || room.pendingAction === "end" ? (
            <Loader2 className="spin" size={16} />
          ) : (
            <X size={16} />
          )}
          <span>{lobby.status === "finished" ? "Home" : lobby.viewerIsHost ? "End" : "Leave"}</span>
        </button>
      </header>

      <main className="lobby-main" id="main-content" tabIndex={-1}>
        {status === "guest" ? (
          <div className="room-guest-bar">
            <span>Playing as {person?.name ?? "Guest"}</span>
            <Link to={`/auth?next=${encodeURIComponent(`/lobby/${lobby.uuid}`)}`}>
              Save this night
            </Link>
          </div>
        ) : null}

        <div className="room-scene" key={lobby.stage}>
          {lobby.stage === "waiting" ? (
            <WaitingRoom
              lobby={lobby}
              onReady={() => void room.send("ready")}
              onUnready={() => void room.send("unready")}
              onStart={() => void room.send("start")}
              onUpdateIdeas={room.updateIdeas}
              pendingAction={room.pendingAction}
            />
          ) : null}
          {lobby.stage === "playing" ? (
            <PlayingRoom
              lobby={lobby}
              send={room.send}
              pendingAction={room.pendingAction}
              onOpenFilm={openFilm}
            />
          ) : null}
          {lobby.stage === "final" ? (
            <FinalRoom
              lobby={lobby}
              send={room.send}
              pendingAction={room.pendingAction}
              onOpenFilm={openFilm}
              onLeave={() => void exitRoom()}
            />
          ) : null}
          {lobby.stage === "winner" ? (
            <WinnerRoom
              lobby={lobby}
              onOpenFilm={openFilm}
              onLeave={() => navigate("/")}
              onRestart={() => void room.restart()}
              pendingAction={room.pendingAction}
            />
          ) : null}
        </div>
      </main>

      <MovieDetailSheet
        movieId={detailMovieId}
        lobby={lobby}
        open={detailMovieId !== null}
        onOpenChange={(next) => {
          if (!next) closeFilm();
        }}
      />
    </div>
  );
}
