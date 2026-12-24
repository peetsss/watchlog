import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Info,
  Loader2,
  Plus,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "../../components/Button";
import { TasteSwitches, type TasteSwitchFlags } from "../../components/TasteSwitches";
import type { LobbyIdeaKind, LobbyIdeaView, LobbyView } from "../../lib/adapters";
import { type LobbyIdeaInput, useIdeaVocabulary } from "../../lib/api-lobby";
import { useMovieSearch } from "../../lib/api-movies";
import { copyText } from "../../lib/copy";
import { cx } from "../../lib/cx";
import { waitingView } from "../../lib/waiting-view";
import { useToast } from "../../state/Toast";
import { IdeaIcon } from "./IdeaIcon";
import { type ToggleCall, WordCloud } from "./WordCloud";
import { focusWithRetry, serverKey } from "./word-cloud";

const MAX_IDEAS = 3;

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

export function WaitingRoom({
  lobby,
  onReady,
  onUnready,
  onStart,
  onUpdateIdeas,
  onTasteChange,
  pendingAction,
}: {
  lobby: LobbyView;
  onReady: () => void;
  onUnready: () => void;
  onStart: () => void;
  onUpdateIdeas: (ideas: LobbyIdeaInput[]) => Promise<string | null>;
  onTasteChange: (flags: TasteSwitchFlags) => void;
  pendingAction: string | null;
}) {
  const { showToast } = useToast();
  const vocabulary = useIdeaVocabulary();
  const [draft, setDraft] = useState("");
  const [debouncedDraft, setDebouncedDraft] = useState("");
  const [comboOpen, setComboOpen] = useState(false);
  const [comboIndex, setComboIndex] = useState(-1);
  const comboRef = useRef<HTMLDivElement | null>(null);
  const [ideasExpanded, setIdeasExpanded] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedDraft(draft), 180);
    return () => clearTimeout(timer);
  }, [draft]);
  const movieSearch = useMovieSearch(
    debouncedDraft.trim().length >= 2 ? debouncedDraft.trim() : "",
  );
  const [ideaError, setIdeaError] = useState<string | null>(null);
  const [savingIdeas, setSavingIdeas] = useState(false);

  useEffect(() => {
    const viewport = window.visualViewport;
    const room = roomRef.current;
    if (!viewport || !room) return;
    const update = () => {
      room.style.setProperty("--app-height", `${viewport.height}px`);
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    return () => {
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
    };
  }, []);
  const roomRef = useRef<HTMLElement | null>(null);
  const headingRef = useRef<HTMLElement | null>(null);
  const dockRef = useRef<HTMLElement | null>(null);
  const sideRef = useRef<HTMLDivElement | null>(null);
  const actionBarRef = useRef<HTMLDivElement | null>(null);
  const tasteToggleRef = useRef<HTMLButtonElement | null>(null);
  const tasteMenuRef = useRef<HTMLDivElement | null>(null);
  const titleInputRef = useRef<HTMLInputElement | null>(null);
  const [tasteOpen, setTasteOpen] = useState(false);
  const reserved = useMemo(
    () => ({ heading: headingRef, dock: dockRef, side: sideRef, actionBar: actionBarRef }),
    [],
  );

  useEffect(() => {
    if (!tasteOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setTasteOpen(false);
      tasteToggleRef.current?.focus();
    };
    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (tasteMenuRef.current?.contains(target) || tasteToggleRef.current?.contains(target))
        return;
      setTasteOpen(false);
    };
    document.addEventListener("keydown", handleKeyDown);
    document.addEventListener("pointerdown", handlePointerDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("pointerdown", handlePointerDown);
    };
  }, [tasteOpen]);

  const view = waitingView(lobby);
  const tasteTitle = lobby.type === "open" ? "Taste source" : "Taste sources";
  const inviteUrl = `${window.location.origin}/join/${lobby.uuid}`;
  const atLimit = lobby.viewerIdeas.length >= MAX_IDEAS;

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
    return true;
  };

  const addIdea = async (kind: LobbyIdeaKind, value: string): Promise<boolean> => {
    const cleaned = value.trim();
    if (!cleaned || atLimit || savingIdeas) return false;
    const duplicate = lobby.viewerIdeas.some(
      (idea) => idea.normalized === serverKey(kind, cleaned),
    );
    if (duplicate) return false;
    return updateIdeas([...lobby.viewerIdeas.map(ideaInput), { kind, value: cleaned }]);
  };

  const removeIdea = async (idea: LobbyIdeaView, focusInput: boolean): Promise<boolean> => {
    if (savingIdeas) return false;
    const trigger = document.activeElement;
    const saved = await updateIdeas(
      lobby.viewerIdeas.filter((current) => current.normalized !== idea.normalized).map(ideaInput),
    );
    if (
      saved &&
      focusInput &&
      (document.activeElement === trigger || document.activeElement === document.body)
    ) {
      focusWithRetry(() => titleInputRef.current);
    }
    return saved;
  };

  const toggleIdea = (kind: LobbyIdeaKind, label: string, key: string): ToggleCall => {
    const mine = lobby.viewerIdeas.find((idea) => idea.normalized === key);
    if (mine) {
      if (savingIdeas) {
        return { result: "busy", settled: Promise.resolve(false) };
      }
      return { result: "removed", settled: removeIdea(mine, false) };
    }
    if (atLimit) {
      setIdeaError("Three ideas is the limit. Remove one of yours first.");
      return { result: "cap", settled: Promise.resolve(false) };
    }
    return { result: "added", settled: addIdea(kind, label) };
  };

  const addDraft = async () => {
    const cleaned = draft.trim();
    if (!cleaned) return;
    if (isDecadeLike(cleaned) && !isDecade(cleaned)) {
      setIdeaError("Use a decade like 1990s or an exact year like 1999.");
      return;
    }
    const saved = isDecade(cleaned)
      ? await addIdea("decade", cleaned)
      : await addIdea("title", cleaned);
    if (saved) setDraft("");
  };

  type Suggestion = { kind: LobbyIdeaKind; value: string; year?: string | null };
  const suggestions = useMemo<Suggestion[]>(() => {
    const query = draft.trim().toLocaleLowerCase();
    if (!query) return [];
    const mineKeys = new Set(lobby.viewerIdeas.map((idea) => idea.normalized));
    const vocabMatches: Suggestion[] = [
      ...(vocabulary.data?.genres ?? [])
        .filter((genre) => genre.toLocaleLowerCase().includes(query))
        .map((value) => ({ kind: "genre" as const, value })),
      ...(vocabulary.data?.decades ?? [])
        .filter((decade) => decade.toLocaleLowerCase().includes(query))
        .map((value) => ({ kind: "decade" as const, value })),
    ]
      .filter((suggestion) => !mineKeys.has(serverKey(suggestion.kind, suggestion.value)))
      .slice(0, 4);
    const moviesCurrent = debouncedDraft.trim() === draft.trim();
    const movieMatches: Suggestion[] = (moviesCurrent ? (movieSearch.data ?? []) : [])
      .filter((movie) => !mineKeys.has(serverKey("title", movie.title)))
      .map((movie) => ({ kind: "title" as const, value: movie.title, year: movie.year }))
      .slice(0, Math.max(0, 8 - vocabMatches.length));
    return [...vocabMatches, ...movieMatches];
  }, [draft, debouncedDraft, lobby.viewerIdeas, vocabulary.data, movieSearch.data]);
  const comboShown = comboOpen && suggestions.length > 0;

  const activeIndex = comboIndex >= suggestions.length ? -1 : comboIndex;

  useEffect(() => {
    if (comboShown && activeIndex >= 0) {
      document
        .getElementById(`idea-suggestion-${activeIndex}`)
        ?.scrollIntoView({ block: "nearest" });
    }
  }, [comboShown, activeIndex]);

  const selectSuggestion = async (suggestion: Suggestion) => {
    setComboOpen(false);
    setComboIndex(-1);
    if (await addIdea(suggestion.kind, suggestion.value)) setDraft("");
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

  return (
    <section className="waiting-room" ref={roomRef}>
      <WordCloud
        cloud={lobby.wordCloud}
        viewerIdeas={lobby.viewerIdeas}
        ideaCount={lobby.ideaCount}
        vocabulary={vocabulary.data}
        onToggleIdea={toggleIdea}
        reserved={reserved}
        titleInputRef={titleInputRef}
      />

      <div className="waiting-inner">
        <div className="side-col" ref={sideRef}>
          <header className="side-head" ref={headingRef}>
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
              Tap a word in the cloud to put it forward yourself. Top ideas lead the deck when the
              host starts.
            </p>

            <div className="players-mini">
              <div className="players-head">
                <span className="lbl">In the room</span>
                <span className="ready-text">
                  {view.readyCount} of {view.playerCount} ready
                </span>
                <div className="players-actions">
                  {lobby.type === "open" ? (
                    <button type="button" className="invite-pill" onClick={handleCopy}>
                      <Copy size={13} aria-hidden="true" /> Copy invite
                    </button>
                  ) : null}
                  <button
                    ref={tasteToggleRef}
                    type="button"
                    className="taste-toggle"
                    aria-label={tasteTitle}
                    aria-expanded={tasteOpen}
                    aria-controls={tasteOpen ? "taste-menu" : undefined}
                    onClick={() => setTasteOpen((open) => !open)}
                  >
                    <SlidersHorizontal size={13} aria-hidden="true" />
                    <span aria-hidden="true">Taste</span>
                    <ChevronDown size={13} aria-hidden="true" />
                  </button>
                </div>
              </div>
              <ul className="person-pills" aria-label="Everyone in the room">
                {lobby.players.map((player) => {
                  const isViewer = player.id === lobby.viewerId;
                  const pillContent = (
                    <>
                      <span
                        className="dot"
                        style={{ backgroundColor: player.color }}
                        aria-hidden="true"
                      />
                      <span>
                        {player.name}
                        {isViewer ? (
                          <>
                            {" "}
                            <em className="you-tag">You</em>
                          </>
                        ) : null}
                      </span>
                      {player.isReady ? (
                        <Check
                          className="person-check"
                          size={13}
                          strokeWidth={3}
                          aria-hidden="true"
                        />
                      ) : (
                        <span className="waiting-dot" aria-hidden="true" />
                      )}
                    </>
                  );
                  return (
                    <li
                      key={player.id}
                      className="person-pill"
                      aria-label={
                        isViewer
                          ? undefined
                          : `${player.name}, ${player.isReady ? "ready" : "waiting"}`
                      }
                    >
                      {isViewer ? (
                        <button
                          type="button"
                          className="person-pill-button"
                          aria-pressed={player.isReady}
                          aria-label={`${player.name} you, ${player.isReady ? "ready. Activate to not ready" : "waiting. Activate to mark ready"}`}
                          disabled={pendingAction === "ready" || pendingAction === "unready"}
                          onClick={() => (player.isReady ? onUnready() : onReady())}
                        >
                          {pillContent}
                        </button>
                      ) : (
                        pillContent
                      )}
                    </li>
                  );
                })}
              </ul>
              {lobby.type !== "open" ? (
                <p className="private-line">
                  Private to {lobby.groupName} — everyone in the group is already in the room.
                </p>
              ) : null}
            </div>
            {tasteOpen ? (
              <div className="taste-menu" id="taste-menu" ref={tasteMenuRef}>
                <TasteSwitches
                  roomType={lobby.type}
                  useGroupTaste={lobby.useGroupTaste}
                  useMemberTaste={lobby.useMemberTaste}
                  canChange={lobby.viewerIsHost && lobby.capabilities.canChangeTaste}
                  disabled={pendingAction === "taste"}
                  onChange={onTasteChange}
                />
              </div>
            ) : null}
          </header>

          <section
            className={cx("dock", ideasExpanded && "is-expanded")}
            ref={dockRef}
            aria-labelledby="dock-title"
          >
            <div className="dock-top">
              <span className="dock-label" id="dock-title">
                Your three ideas
              </span>
              <span className={cx("limit", atLimit && "is-full")}>
                {lobby.viewerIdeas.length} of {MAX_IDEAS} yours
              </span>
            </div>
            <div className="dock-panel" id="your-ideas-panel">
              <p className="deck-note">
                <strong>Top ideas lead the deck.</strong> Tap a word in the cloud, or add a title or
                exact year.
              </p>

              {vocabulary.isError ? (
                <p className="field-help">
                  Suggestions are unavailable — grey words are hidden, but you can still tap cloud
                  words and add a movie title or exact year.
                </p>
              ) : null}

              {lobby.viewerIdeas.length ? (
                <ul className="own-chips" aria-label="Your ideas">
                  {lobby.viewerIdeas.map((idea) => (
                    <li key={idea.normalized} className="own-chip">
                      <IdeaIcon kind={idea.kind} />
                      <span>{idea.value}</span>
                      <button
                        type="button"
                        className="own-chip-remove"
                        onClick={() => void removeIdea(idea, true)}
                        disabled={savingIdeas}
                        aria-label={`Remove ${idea.value}`}
                      >
                        <X size={14} />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="own-empty">
                  Nothing yet. Tap a grey word in the cloud or type a title.
                </p>
              )}
            </div>

            <form
              className="title-form"
              onSubmit={(event) => {
                event.preventDefault();
                void addDraft();
              }}
            >
              <label htmlFor="idea-input">Movie title or exact year</label>
              <div className="title-row">
                <button
                  type="button"
                  className="ideas-toggle"
                  aria-expanded={ideasExpanded}
                  aria-controls="your-ideas-panel"
                  aria-label={`Your ideas, ${lobby.viewerIdeas.length} of ${MAX_IDEAS}. ${ideasExpanded ? "Collapse" : "Expand"}`}
                  onClick={() => setIdeasExpanded((value) => !value)}
                >
                  {ideasExpanded ? <ChevronDown size={18} /> : <ChevronUp size={18} />}
                  <span className="ideas-count-badge" aria-hidden="true">
                    {lobby.viewerIdeas.length}
                  </span>
                </button>
                <div className="idea-combobox" ref={comboRef}>
                  <input
                    id="idea-input"
                    ref={titleInputRef}
                    className="text-input idea-input"
                    value={draft}
                    placeholder={atLimit ? "Three ideas is the limit" : "e.g. Heat, or 1999"}
                    autoComplete="off"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    enterKeyHint="send"
                    maxLength={80}
                    disabled={atLimit || savingIdeas}
                    role="combobox"
                    aria-expanded={comboShown}
                    aria-controls="idea-suggestions"
                    aria-activedescendant={
                      comboShown && activeIndex >= 0 ? `idea-suggestion-${activeIndex}` : undefined
                    }
                    onChange={(event) => {
                      setDraft(event.target.value);
                      setIdeaError(null);
                      setComboOpen(true);
                      setComboIndex(-1);
                    }}
                    onFocus={() => setComboOpen(true)}
                    onBlur={(event) => {
                      if (!comboRef.current?.contains(event.relatedTarget as Node | null)) {
                        setComboOpen(false);
                        setComboIndex(-1);
                      }
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "ArrowDown" && suggestions.length) {
                        event.preventDefault();
                        setComboOpen(true);
                        setComboIndex(activeIndex + 1 >= suggestions.length ? 0 : activeIndex + 1);
                      } else if (event.key === "ArrowUp" && suggestions.length) {
                        event.preventDefault();
                        setComboOpen(true);
                        setComboIndex(activeIndex <= 0 ? suggestions.length - 1 : activeIndex - 1);
                      } else if (event.key === "Enter" && comboShown && activeIndex >= 0) {
                        const suggestion = suggestions[activeIndex];
                        if (suggestion) {
                          event.preventDefault();
                          void selectSuggestion(suggestion);
                        }
                      } else if (event.key === "Escape") {
                        setComboOpen(false);
                        setComboIndex(-1);
                      }
                    }}
                  />
                  {comboShown ? (
                    <div
                      className="idea-suggestions"
                      id="idea-suggestions"
                      role="listbox"
                      tabIndex={-1}
                      aria-label="Suggestions"
                    >
                      {suggestions.map((suggestion, index) => (
                        <div
                          key={`${suggestion.kind}:${suggestion.value}`}
                          id={`idea-suggestion-${index}`}
                          role="option"
                          tabIndex={-1}
                          aria-selected={index === activeIndex}
                          className={cx("idea-suggestion", index === activeIndex && "is-active")}
                          onMouseEnter={() => setComboIndex(index)}
                          onMouseDown={(event) => {
                            event.preventDefault();
                            void selectSuggestion(suggestion);
                          }}
                        >
                          <IdeaIcon kind={suggestion.kind} />
                          <span>{suggestion.value}</span>
                          {suggestion.year ? (
                            <span className="suggestion-year">{suggestion.year}</span>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
                <Button
                  type="submit"
                  variant="secondary"
                  disabled={!draft.trim() || atLimit || savingIdeas}
                >
                  {savingIdeas ? <Loader2 className="spin" size={15} /> : <Plus size={15} />}
                  Add
                </Button>
              </div>
              <p className="field-help">
                Free text is for titles and exact years — genres come from taps, so a typo can never
                become a title.
              </p>
              {ideaError ? (
                <p className="field-error" role="alert">
                  {ideaError}
                </p>
              ) : null}
            </form>
          </section>

          <div className="room-rules-wrap">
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
        </div>

        <div className="room-actionbar" ref={actionBarRef}>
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
