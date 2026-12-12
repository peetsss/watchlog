import {
  ArrowRight,
  CalendarDays,
  Check,
  Clapperboard,
  Copy,
  Film,
  Info,
  Link2,
  Loader2,
  Plus,
  Users,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Avatar } from "../../components/Avatar";
import { Button } from "../../components/Button";
import type { LobbyIdeaKind, LobbyIdeaView, LobbyView } from "../../lib/adapters";
import { type LobbyIdeaInput, useIdeaVocabulary } from "../../lib/api-lobby";
import { copyText } from "../../lib/copy";
import { cx } from "../../lib/cx";
import { stills } from "../../lib/stills";
import { waitingView } from "../../lib/waiting-view";
import { useToast } from "../../state/Toast";

const MAX_IDEAS = 3;
const IDEA_PLACEHOLDER = "Comedy, 1990s or a movie title";

function ideaIcon(kind: LobbyIdeaKind) {
  if (kind === "genre") return <Clapperboard size={13} aria-hidden="true" />;
  if (kind === "decade") return <CalendarDays size={13} aria-hidden="true" />;
  return <Film size={13} aria-hidden="true" />;
}

function isDecade(value: string): boolean {
  if (/^\d{4}$/.test(value)) {
    const year = Number(value);
    return year >= 1888 && year <= 2100;
  }
  const match = /^(\d{2,4})s$/.exec(value);
  if (match === null) return false;
  const raw = Number(match[1]);
  const start = match[1].length === 2 ? (raw <= 29 ? 2000 + raw : 1900 + raw) : raw;
  return start >= 1880 && start <= 2090 && start % 10 === 0;
}

function isDecadeLike(value: string): boolean {
  return /^\d{2,4}s$/i.test(value) || /^\d{4}$/.test(value);
}

function ideaInput(idea: LobbyIdeaView): LobbyIdeaInput {
  return { kind: idea.kind, value: idea.value };
}

function cloudAnnouncement(lobby: LobbyView): string {
  if (!lobby.wordCloud.length) return "No ideas yet. Be the first to suggest one.";
  const top = lobby.wordCloud
    .slice(0, 3)
    .map((idea) => `${idea.label}, ${idea.count} ${idea.count === 1 ? "person" : "people"}`)
    .join("; ");
  return `The room has ${lobby.ideaCount} ${lobby.ideaCount === 1 ? "idea" : "ideas"}. ${top}.`;
}

export function WaitingRoom({
  lobby,
  onReady,
  onUnready,
  onStart,
  onUpdateIdeas,
  pendingAction,
}: {
  lobby: LobbyView;
  onReady: () => void;
  onUnready: () => void;
  onStart: () => void;
  onUpdateIdeas: (ideas: LobbyIdeaInput[]) => Promise<string | null>;
  pendingAction: string | null;
}) {
  const { showToast } = useToast();
  const collage = useMemo(() => [stills.pastLives, stills.grandBudapest, stills.paddington2], []);
  const vocabulary = useIdeaVocabulary();
  const [draft, setDraft] = useState("");
  const [ideaError, setIdeaError] = useState<string | null>(null);
  const [savingIdeas, setSavingIdeas] = useState(false);

  const view = waitingView(lobby);
  const displayUrl = `${window.location.origin.replace(/^https?:\/\//, "")}/join/${lobby.uuid}`;
  const inviteUrl = `${window.location.origin}/join/${lobby.uuid}`;
  const atLimit = lobby.viewerIdeas.length >= MAX_IDEAS;
  const vocabularyPending = vocabulary.isPending;

  const suggestions = useMemo(() => {
    const query = draft.trim().toLocaleLowerCase();
    if (!query) return [];
    const genres = (vocabulary.data?.genres ?? []).map((value) => ({
      kind: "genre" as const,
      value,
    }));
    const decades = (vocabulary.data?.decades ?? []).map((value) => ({
      kind: "decade" as const,
      value,
    }));
    const chosen = new Set(
      lobby.viewerIdeas.map((idea) => `${idea.kind}:${idea.value.toLocaleLowerCase()}`),
    );
    return [...genres, ...decades]
      .filter((idea) => idea.value.toLocaleLowerCase().includes(query))
      .filter((idea) => !chosen.has(`${idea.kind}:${idea.value.toLocaleLowerCase()}`))
      .slice(0, 6);
  }, [draft, lobby.viewerIdeas, vocabulary.data]);

  const exactGenre = vocabulary.data?.genres.find(
    (genre) => genre.toLocaleLowerCase() === draft.trim().toLocaleLowerCase(),
  );
  const exactDecade = vocabulary.data?.decades.find(
    (decade) => decade.toLocaleLowerCase() === draft.trim().toLocaleLowerCase(),
  );
  const canAddTitle = Boolean(draft.trim()) && !exactGenre && !exactDecade;

  const handleCopy = async () => {
    const copied = await copyText(inviteUrl);
    showToast(copied ? "Invite link copied." : "Couldn't copy the link — select it instead.");
  };

  const updateIdeas = async (ideas: LobbyIdeaInput[]) => {
    setIdeaError(null);
    setSavingIdeas(true);
    const message = await onUpdateIdeas(ideas);
    setSavingIdeas(false);
    if (message) {
      setIdeaError(message);
      return false;
    }
    setDraft("");
    return true;
  };

  const addIdea = async (kind: LobbyIdeaKind, value: string) => {
    const cleaned = value.trim();
    if (!cleaned || atLimit || savingIdeas) return;
    const duplicate = lobby.viewerIdeas.some(
      (idea) =>
        idea.kind === kind && idea.value.toLocaleLowerCase() === cleaned.toLocaleLowerCase(),
    );
    if (duplicate) {
      setDraft("");
      return;
    }
    await updateIdeas([...lobby.viewerIdeas.map(ideaInput), { kind, value: cleaned }]);
  };

  const addDraft = async () => {
    if (vocabularyPending) return;
    const cleaned = draft.trim();
    if (!cleaned) return;
    if (exactGenre) {
      await addIdea("genre", exactGenre);
      return;
    }
    if (isDecadeLike(cleaned) && !isDecade(cleaned)) {
      setIdeaError("Use a decade like 1990s or an exact year like 1999.");
      return;
    }
    if (exactDecade || isDecade(cleaned)) {
      await addIdea("decade", cleaned);
      return;
    }
    await addIdea("title", cleaned);
  };

  const removeIdea = async (idea: LobbyIdeaView) => {
    if (savingIdeas) return;
    await updateIdeas(
      lobby.viewerIdeas.filter((current) => current.normalized !== idea.normalized).map(ideaInput),
    );
  };

  let primary: React.ReactNode;

  if (view.primaryKind === "start") {
    primary = (
      <Button onClick={onStart} disabled={pendingAction === "start"}>
        {pendingAction === "start" ? (
          <>
            <Loader2 className="spin" size={15} /> Starting…
          </>
        ) : (
          <>
            {view.primaryLabel} <ArrowRight size={16} />
          </>
        )}
      </Button>
    );
  } else if (view.primaryKind === "ready") {
    primary = (
      <Button onClick={onReady} disabled={pendingAction === "ready"}>
        {pendingAction === "ready" ? (
          <>
            <Loader2 className="spin" size={15} /> Ready…
          </>
        ) : (
          <>
            I'm in <Check size={16} />
          </>
        )}
      </Button>
    );
  } else if (view.primaryKind === "waiting") {
    primary = (
      <span className="room-status-pill" role="status">
        <Check size={15} /> You're in. Waiting on {view.waitingOn}.
      </span>
    );
  } else {
    primary = (
      <span className="room-status-pill is-starting" role="status">
        <Loader2 className="spin" size={15} /> {view.hostName} is starting the night…
      </span>
    );
  }

  const maxCount = Math.max(1, ...lobby.wordCloud.map((idea) => idea.count));

  return (
    <section className="waiting-room">
      <div className="waiting-collage" aria-hidden="true">
        {collage.map((movie, index) => (
          <img
            key={movie.id}
            src={movie.poster}
            alt=""
            width={300}
            height={450}
            loading={index === 0 ? "eager" : "lazy"}
            decoding="async"
            fetchPriority={index === 0 ? "high" : undefined}
            style={{ transform: `rotate(${index * 4 - 4}deg)` }}
          />
        ))}
      </div>

      <div className="waiting-inner">
        <div className="waiting-grid">
          <div className="waiting-main">
            <div className="waiting-heading">
              <p className="eyebrow">
                <span className="live-pill">
                  <span className="live-dot" aria-hidden="true" /> Live
                </span>
                {lobby.groupName ?? "Open room"} · waiting room
              </p>
              <h1 className="display waiting-title">
                {view.allReady ? "Everyone's in." : "What should we watch?"}
              </h1>
              <p className="lede waiting-lede">
                Suggest a genre, a decade or a movie. The room sees the ideas form, and the host
                starts when it is time.
              </p>
            </div>

            <section className="idea-panel" aria-labelledby="ideas-title">
              <div className="idea-panel-head">
                <div>
                  <h2 id="ideas-title">Shape the deck</h2>
                  <p>
                    {lobby.ideaCount
                      ? `${lobby.ideaCount} ${lobby.ideaCount === 1 ? "idea is" : "ideas are"} in the cloud.`
                      : "No ideas yet. Start the cloud."}
                  </p>
                </div>
                <span className="idea-count">
                  {lobby.viewerIdeas.length} of {MAX_IDEAS} yours
                </span>
              </div>

              <form
                className="idea-composer"
                onSubmit={(event) => {
                  event.preventDefault();
                  void addDraft();
                }}
              >
                <label className="sr-only" htmlFor="idea-input">
                  Add a genre, decade or movie title
                </label>
                <div className="idea-input-row">
                  <input
                    id="idea-input"
                    className="text-input idea-input"
                    value={draft}
                    placeholder={
                      atLimit
                        ? "Three ideas is the limit"
                        : vocabularyPending
                          ? "Loading suggestions…"
                          : IDEA_PLACEHOLDER
                    }
                    autoComplete="off"
                    maxLength={80}
                    disabled={atLimit || savingIdeas || vocabularyPending}
                    onChange={(event) => {
                      setDraft(event.target.value);
                      setIdeaError(null);
                    }}
                  />
                  <Button
                    type="submit"
                    variant="secondary"
                    disabled={!draft.trim() || atLimit || savingIdeas}
                  >
                    {savingIdeas ? <Loader2 className="spin" size={15} /> : <Plus size={15} />}
                    Add
                  </Button>
                </div>

                {suggestions.length ? (
                  <div className="idea-suggestions">
                    {suggestions.map((suggestion) => (
                      <button
                        key={`${suggestion.kind}:${suggestion.value}`}
                        type="button"
                        className="idea-suggestion"
                        onClick={() => void addIdea(suggestion.kind, suggestion.value)}
                      >
                        {ideaIcon(suggestion.kind)}
                        {suggestion.value}
                      </button>
                    ))}
                  </div>
                ) : null}

                {canAddTitle ? (
                  <button
                    type="button"
                    className="idea-suggestion idea-suggestion-title"
                    onClick={() => void addIdea("title", draft)}
                  >
                    <Film size={13} aria-hidden="true" />
                    Use “{draft.trim()}” as a movie title
                  </button>
                ) : null}

                {vocabulary.isError ? (
                  <p className="field-help">
                    Suggestions are unavailable. You can still add a movie title or a decade.
                  </p>
                ) : null}

                {ideaError ? (
                  <p className="field-error" role="alert">
                    {ideaError}
                  </p>
                ) : null}
              </form>

              {lobby.viewerIdeas.length ? (
                <ul className="idea-chips" aria-label="Your ideas">
                  {lobby.viewerIdeas.map((idea) => (
                    <li key={idea.normalized} className="idea-chip">
                      {ideaIcon(idea.kind)}
                      <span>{idea.value}</span>
                      <button
                        type="button"
                        className="idea-chip-remove"
                        onClick={() => void removeIdea(idea)}
                        disabled={savingIdeas}
                        aria-label={`Remove ${idea.value}`}
                      >
                        <X size={12} />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : null}

              <div className="idea-cloud-wrap">
                <div className="idea-cloud-head">
                  <span>From the room</span>
                  <span className="sr-only" role="status" aria-live="polite">
                    {cloudAnnouncement(lobby)}
                  </span>
                </div>
                {lobby.wordCloud.length ? (
                  <ul className="idea-cloud" aria-label="Ideas from the room">
                    {lobby.wordCloud.map((idea) => (
                      <li
                        key={idea.normalized}
                        className="idea-word"
                        data-kind={idea.kind}
                        style={{ fontSize: `${0.95 + (idea.count / maxCount) * 0.9}rem` }}
                      >
                        {idea.label}
                        <span className="sr-only">
                          , suggested by {idea.count} {idea.count === 1 ? "person" : "people"}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="idea-cloud-empty">
                    The cloud is empty. Add the first genre, decade or movie.
                  </p>
                )}
              </div>
            </section>

            <div className="players-rail" data-no-pull>
              <ul className="players-rail-list" aria-label="Everyone in the room">
                {lobby.players.map((player) => (
                  <li
                    key={player.id}
                    className={cx("players-rail-person", player.isReady && "is-ready")}
                  >
                    <Avatar person={player} size={26} />
                    <span className="players-rail-name">
                      {player.name}
                      {player.id === lobby.viewerId ? <em>You</em> : null}
                    </span>
                    <span className="players-rail-state">
                      {player.isReady ? "Ready" : "Waiting"}
                    </span>
                  </li>
                ))}
              </ul>
              {lobby.type === "open" ? (
                <div className="players-rail-invite">
                  <Button variant="secondary" size="sm" onClick={handleCopy}>
                    <Copy size={14} /> Copy invite link
                  </Button>
                </div>
              ) : null}
            </div>

            <p className="room-rules">
              <Info size={15} aria-hidden="true" />
              Everyone votes on each movie. A unanimous yes puts it on the shortlist — then everyone
              picks one.
            </p>
            {view.isHost && !view.allReady ? (
              <p className="room-rules">
                <Info size={15} aria-hidden="true" />
                Starting now removes anyone who isn't ready.
              </p>
            ) : null}
          </div>

          <aside className="players-panel" aria-labelledby="players-title">
            <div className="players-head">
              <h2 id="players-title">In the room</h2>
              <span>
                {view.readyCount} of {view.playerCount} ready
              </span>
            </div>
            <ul className="players-list">
              {lobby.players.map((player) => {
                const ready = player.isReady;
                return (
                  <li
                    key={player.id}
                    className={cx(
                      "player-row",
                      player.id === lobby.viewerId && "is-you",
                      ready && "is-ready",
                    )}
                  >
                    <Avatar person={player} size={40} />
                    <div className="player-copy">
                      <span className="player-name">
                        {player.name}
                        {player.id === lobby.viewerId ? <span className="tag">You</span> : null}
                        {player.isGuest ? <span className="tag">Guest</span> : null}
                        {player.isHost ? <span className="tag tag-amber">Host</span> : null}
                      </span>
                      <span className="player-state">{ready ? "Ready" : "Still deciding"}</span>
                    </div>
                    <span
                      className={cx("ready-mark", ready && "is-ready")}
                      role="img"
                      aria-label={ready ? "Ready" : "Not ready yet"}
                    >
                      {ready ? <Check size={14} strokeWidth={2.8} /> : null}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="players-foot">{view.waitingSentence}</p>

            {lobby.type === "open" ? (
              <div className="players-invite">
                <div className="invite-block">
                  <div className="invite-copy">
                    <span className="invite-label">Invite link</span>
                    <span className="invite-url mono">{displayUrl}</span>
                  </div>
                  <Button variant="secondary" size="sm" onClick={handleCopy}>
                    <Copy size={15} /> Copy
                  </Button>
                </div>
                <p className="invite-note">
                  <Link2 size={14} aria-hidden="true" /> Anyone with the link can join. The room
                  isn't listed publicly.
                </p>
              </div>
            ) : (
              <div className="private-note">
                <span className="private-icon" aria-hidden="true">
                  <Users size={17} />
                </span>
                <div>
                  <strong>Private to {lobby.groupName}</strong>
                  <span>Everyone in the group is already in the room. No link needed.</span>
                </div>
              </div>
            )}
          </aside>
        </div>

        <div className="room-actionbar">
          <div className="ready-summary">
            <div className="ready-dots" aria-hidden="true">
              {lobby.players.map((player) => (
                <span key={player.id} className={cx("ready-dot", player.isReady && "is-ready")} />
              ))}
            </div>
            <span>
              {view.readyCount} of {view.playerCount} ready
            </span>
            {lobby.ideaCount ? (
              <span className="ready-ideas">
                {lobby.ideaCount} {lobby.ideaCount === 1 ? "idea" : "ideas"} in the cloud
              </span>
            ) : null}
          </div>
          <div className="room-actions">
            {view.meReady ? (
              <button
                type="button"
                className="text-button subtle"
                onClick={onUnready}
                disabled={pendingAction === "unready"}
              >
                {pendingAction === "unready" ? "Updating…" : "Not ready"}
              </button>
            ) : view.isHost ? (
              <button
                type="button"
                className="text-button subtle"
                onClick={onReady}
                disabled={pendingAction === "ready"}
              >
                {pendingAction === "ready" ? "Updating…" : "I'm in"}
              </button>
            ) : null}
            {primary}
            <span className="sr-only" role="status" aria-live="polite">
              {view.meReady ? "You're in." : "You're not ready yet."}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
