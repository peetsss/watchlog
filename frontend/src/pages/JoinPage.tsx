import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Clock, Link2, Loader2, Lock, Users } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button } from "../components/Button";
import { EmptyState } from "../components/EmptyState";
import { PublicFooter } from "../components/PublicFooter";
import { SkipLink } from "../components/SkipLink";
import { Wordmark } from "../components/Wordmark";
import { ApiError } from "../lib/api";
import { joinLobby, useLobbyPreview } from "../lib/api-lobby";
import { createGuest } from "../lib/api-session";
import { stills } from "../lib/stills";
import { usePageTitle } from "../lib/usePageTitle";
import { SESSION_QUERY_KEY, useSession } from "../state/Session";

function statusLabel(status: string): string {
  if (status === "ready") return "Waiting to start";
  if (status === "playing") return "In progress";
  if (status === "final_round") return "Final round";
  return "Finished";
}

export function JoinPage() {
  const { lobbyId } = useParams<{ lobbyId: string }>();
  const preview = useLobbyPreview(lobbyId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { status, person } = useSession();
  const [joining, setJoining] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const room = preview.data ?? null;
  const host = room?.hostUsername
    ? `${room.hostUsername.charAt(0).toUpperCase()}${room.hostUsername.slice(1)}`
    : null;
  usePageTitle(
    host ? `Join ${host}'s movie night` : "Join a movie night",
    "You have a seat in a watchlog movie night. Open the link, pick a name and join the room.",
    { canonical: false },
  );

  if (preview.isPending) {
    return (
      <div className="closed-room">
        <SkipLink />
        <div className="closed-room-top">
          <Wordmark />
        </div>
        <main className="closed-room-main" id="main-content" tabIndex={-1}>
          <h1 className="display closed-room-title">You're invited.</h1>
          <p className="session-loading" role="status">
            <Loader2 className="spin" size={17} aria-hidden="true" />
            <span>Opening the invite…</span>
          </p>
        </main>
        <PublicFooter className="closed-room-foot" />
      </div>
    );
  }

  if (preview.isError || !room) {
    const privateRoom = preview.error instanceof ApiError && preview.error.status === 403;
    const missing = preview.error instanceof ApiError && [404, 422].includes(preview.error.status);
    return (
      <div className="join-page">
        <SkipLink />
        <header className="join-top">
          <Wordmark />
          <Link to="/" className="text-link">
            Back home
          </Link>
        </header>
        <main className="join-main" id="main-content" tabIndex={-1}>
          <div className="join-invalid">
            <EmptyState
              icon={<Link2 size={24} />}
              title={
                privateRoom
                  ? "This room is private."
                  : missing
                    ? "This invite has expired."
                    : "The invite didn't load."
              }
              body={
                privateRoom
                  ? "Group rooms are only open to their members. Ask the host for a group invite."
                  : missing
                    ? "Room invites are unique to the night. Ask the host for a fresh one."
                    : preview.error instanceof Error
                      ? preview.error.message
                      : "Try again in a moment."
              }
              action={
                <div className="empty-actions">
                  {!missing && !privateRoom ? (
                    <Button onClick={() => void preview.refetch()}>Try again</Button>
                  ) : null}
                  <Button variant="ghost" onClick={() => navigate("/")}>
                    Back home
                  </Button>
                </div>
              }
            />
          </div>
        </main>
        <PublicFooter className="join-legal" />
      </div>
    );
  }

  const handleJoin = async () => {
    setError(null);
    if (status === "anonymous" && displayName.trim().length < 2) {
      setError("Add a display name of at least 2 characters.");
      return;
    }
    setJoining(true);
    try {
      if (status === "anonymous") {
        await createGuest(displayName.trim());
        await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
        await queryClient.refetchQueries({ queryKey: SESSION_QUERY_KEY });
      }
      if (!room.isParticipant) await joinLobby(room.uuid);
      navigate(`/lobby/${room.uuid}`, { replace: true });
    } catch (joinError) {
      setError(
        joinError instanceof ApiError ? joinError.message : "Couldn't join the room. Try again.",
      );
    } finally {
      setJoining(false);
    }
  };

  const canEnter = room.isParticipant || room.canJoin;

  return (
    <div className="join-page">
      <SkipLink />
      <header className="join-top">
        <Wordmark />
        <Link to="/" className="text-link">
          Back home
        </Link>
      </header>
      <main className="join-main" id="main-content" tabIndex={-1}>
        <div className="join-layout">
          <section className="join-card">
            <p className="eyebrow">You're invited</p>
            <h1 className="display join-title">
              {host ? `${host} saved you a seat.` : "A seat is waiting."}
            </h1>
            <p className="lede join-lede">
              {room.groupName ?? "An open movie night"}. {room.playerCount}{" "}
              {room.playerCount === 1 ? "person is" : "people are"} already in the room.
            </p>

            <div className="join-host">
              <span className="side-anon-avatar" aria-hidden="true">
                <Users size={18} />
              </span>
              <div>
                <span className="join-host-label">Hosted by</span>
                <strong>{host ?? "A member"}</strong>
              </div>
              <span className="tag tag-amber">Host</span>
            </div>

            <div className="join-rows">
              <div className="join-row">
                <Link2 size={17} aria-hidden="true" />
                <span>Room</span>
                <strong>{room.groupName ?? "Open lobby"}</strong>
              </div>
              <div className="join-row">
                <Users size={17} aria-hidden="true" />
                <span>In the room</span>
                <strong>
                  {room.playerCount} {room.playerCount === 1 ? "person" : "people"}
                </strong>
              </div>
              <div className="join-row">
                <Clock size={17} aria-hidden="true" />
                <span>Status</span>
                <strong>{statusLabel(room.status)}</strong>
              </div>
            </div>

            {status === "anonymous" ? (
              <div className="join-guest">
                <label className="field-label" htmlFor="join-display-name">
                  Your display name
                </label>
                <input
                  id="join-display-name"
                  className="text-input"
                  type="text"
                  autoComplete="nickname"
                  aria-label="Your display name"
                  value={displayName}
                  onChange={(event) => {
                    setDisplayName(event.target.value);
                    if (error) setError(null);
                  }}
                />
                <p className="field-help">No account needed. You can save the night later.</p>
              </div>
            ) : status === "guest" ? (
              <div className="join-guest-note">
                Playing as <strong>{person?.name ?? "Guest"}</strong>
              </div>
            ) : null}

            {error ? (
              <p className="field-error" role="alert">
                {error}
              </p>
            ) : null}

            <div className="join-actions">
              {canEnter ? (
                <Button size="lg" onClick={handleJoin} disabled={joining}>
                  {joining ? (
                    <>
                      <Loader2 className="spin" size={17} /> Joining…
                    </>
                  ) : (
                    <>
                      {room.isParticipant
                        ? "Rejoin the room"
                        : status === "anonymous" || status === "guest"
                          ? `Join as ${person?.name ?? "guest"}`
                          : "Join the room"}{" "}
                      <ArrowRight size={17} />
                    </>
                  )}
                </Button>
              ) : (
                <Button size="lg" disabled>
                  This room can't be joined
                </Button>
              )}
              <button type="button" className="text-button" onClick={() => navigate("/")}>
                Not tonight
              </button>
            </div>

            <p className="join-privacy">
              <Lock size={14} aria-hidden="true" />
              The link is the only key. This room never appears in a public list.
            </p>
          </section>

          <aside className="join-visual" aria-hidden="true">
            <img
              className="join-visual-image"
              src={stills.pastLives.backdrop}
              alt=""
              width={1600}
              height={900}
              loading="lazy"
              decoding="async"
            />
            <div className="join-visual-scrim" />
            <div className="join-visual-copy">
              <span className="section-kicker">Tonight's plan</span>
              <p className="display">One room. One link. One pick.</p>
              <span className="join-visual-note">
                No group chat. No spreadsheet. Just the room.
              </span>
            </div>
            <div className="join-visual-poster">
              <img src={stills.pastLives.poster} alt="" width={84} height={126} />
            </div>
          </aside>
        </div>
      </main>
      <PublicFooter className="join-legal" />
    </div>
  );
}
