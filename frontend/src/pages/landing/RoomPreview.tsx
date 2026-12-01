import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Eye, X } from "lucide-react";
import { Avatar } from "../../components/Avatar";
import { MoviePoster } from "../../components/MoviePoster";
import type { Person } from "../../lib/person";
import { cx } from "../../lib/cx";
import { FILMS, PEOPLE, type Stage, type Vote } from "./demo";

const STAGE_TABS: Array<{ id: Stage; label: string }> = [
  { id: "ready", label: "Ready up" },
  { id: "vote", label: "Vote" },
  { id: "pick", label: "The pick" },
];

const VOTE_OPTIONS: Array<{ id: Vote; label: string; icon: typeof Check }> = [
  { id: "in", label: "I'm in", icon: Check },
  { id: "seen", label: "Seen it", icon: Eye },
  { id: "out", label: "Not for me", icon: X },
];

function RoomPlayer({
  person,
  note,
  ready,
}: {
  person: Person;
  note: string;
  ready: boolean;
}) {
  return (
    <div className={cx("landing-player", ready && "is-ready")}>
      <Avatar person={person} size={27} />
      <span className="landing-player-name">
        {person.name}
        <span>{note}</span>
      </span>
      <span className="landing-player-state" aria-hidden="true">
        {ready ? "✓" : "…"}
      </span>
    </div>
  );
}

function ReadyStage({ onStart }: { onStart: () => void }) {
  return (
    <div className="landing-stage landing-stage-ready">
      <span className="section-kicker">Waiting room</span>
      <h2
        className="display landing-stage-title landing-stage-heading"
        data-stage-heading
        tabIndex={-1}
      >
        The room is filling up.
      </h2>
      <p className="landing-stage-copy">3 of 4 ready. The host starts when the room is in.</p>
      <div className="landing-players">
        <RoomPlayer person={PEOPLE[0]} note="Host · ready" ready />
        <RoomPlayer person={PEOPLE[1]} note="Ready" ready />
        <RoomPlayer person={PEOPLE[2]} note="Ready" ready />
        <RoomPlayer person={PEOPLE[3]} note="Still deciding" ready={false} />
      </div>
      <button type="button" className="landing-room-primary" onClick={onStart}>
        Start the night
        <ArrowRight size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

function VoteStage({ vote, onVote }: { vote: Vote | null; onVote: (vote: Vote) => void }) {
  const film = FILMS[0];
  const chosen = VOTE_OPTIONS.find((option) => option.id === vote);

  return (
    <div className="landing-stage landing-stage-vote">
      <div className="landing-film">
        <div className="landing-film-poster">
          <MoviePoster src={film.poster} title={film.title} />
        </div>
        <div className="landing-film-copy">
          <span className="section-kicker">Movie 2 of 5</span>
          <h2
            className="display landing-film-title landing-stage-heading"
            data-stage-heading
            tabIndex={-1}
          >
            {film.title}
          </h2>
          <p className="landing-film-meta">{film.meta}</p>
          <p className="landing-film-note">
            One movie at a time. The next one is already waiting.
          </p>
        </div>
      </div>
      <div className="landing-vote">
        <span className="section-kicker">Your call</span>
        <p className="landing-vote-question">Are you in?</p>
        <div className="landing-vote-row">
          {VOTE_OPTIONS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              className="landing-vote-button"
              aria-pressed={vote === id}
              onClick={() => onVote(id)}
            >
              <Icon size={13} aria-hidden="true" />
              {label}
            </button>
          ))}
        </div>
        <p className="landing-vote-hint">
          {chosen
            ? `You chose “${chosen.label}”. You can change it until the reveal.`
            : "A unanimous yes puts it on the shortlist. Votes reveal together."}
        </p>
      </div>
    </div>
  );
}

function PickStage({
  selectedId,
  locked,
  revealed,
  onSelect,
  onLock,
  onReset,
}: {
  selectedId: string | null;
  locked: boolean;
  revealed: boolean;
  onSelect: (id: string) => void;
  onLock: () => void;
  onReset: () => void;
}) {
  const selected = selectedId
    ? (FILMS.find((film) => film.id === selectedId) ?? null)
    : null;

  if (revealed && selected) {
    return (
      <div className="landing-stage landing-stage-pick">
        <div className="landing-pick-winner">
          <div className="landing-winner-poster">
            <MoviePoster src={selected.poster} title={selected.title} />
          </div>
          <div className="landing-winner-copy">
            <span className="section-kicker">Tonight's pick</span>
            <h2
              className="display landing-stage-heading"
              data-stage-heading
              tabIndex={-1}
            >
              {selected.title}
            </h2>
            <p>3 of 4 picked it.</p>
            <p className="landing-winner-meta">The room has spoken.</p>
            <button type="button" className="landing-winner-reset" onClick={onReset}>
              Start another night
            </button>
          </div>
        </div>
      </div>
    );
  }

  const status = locked
    ? "Locked in. 3 of 4 picks are in."
    : selected
      ? "Lock it in when you're ready."
      : "Pick a movie to begin.";

  return (
    <div className="landing-stage landing-stage-pick">
      <div>
        <span className="section-kicker">Final round</span>
        <h2
          className="display landing-pick-title landing-stage-heading"
          data-stage-heading
          tabIndex={-1}
        >
          3 movies. One stage.
        </h2>
        <p className="landing-pick-sub">
          Choose the one you want to see. The room does the rest.
        </p>
      </div>
      <div className="landing-finalists">
        {FILMS.map((film) => (
          <button
            key={film.id}
            type="button"
            className="landing-finalist"
            aria-label={`Select ${film.title}`}
            aria-pressed={film.id === selectedId}
            disabled={locked}
            onClick={() => onSelect(film.id)}
          >
            <span className="landing-finalist-poster">
              <MoviePoster src={film.poster} title={film.title} />
              <span className="landing-finalist-check" aria-hidden="true">
                <Check size={11} strokeWidth={3} />
              </span>
            </span>
            <span className="landing-finalist-copy">
              <strong>{film.title}</strong>
              <span>{film.year}</span>
            </span>
          </button>
        ))}
      </div>
      <div className="landing-pick-foot">
        <span className="landing-pick-status" aria-live="polite">
          {status}
        </span>
        <button
          type="button"
          className="landing-pick-lock"
          onClick={onLock}
          disabled={!locked && !selected}
        >
          {locked ? "Roll the pick" : selected ? `Lock in ${selected.title}` : "Pick a movie"}
          <ArrowRight size={14} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

export function RoomPreview() {
  const [stage, setStage] = useState<Stage>("ready");
  const [vote, setVote] = useState<Vote | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [locked, setLocked] = useState(false);
  const [revealed, setRevealed] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const shouldFocusStage = useRef(false);

  useEffect(() => {
    if (!shouldFocusStage.current) return;
    shouldFocusStage.current = false;
    panelRef.current?.querySelector<HTMLElement>("[data-stage-heading]")?.focus();
  }, [stage, revealed]);

  const goToStage = (next: Stage) => {
    shouldFocusStage.current = true;
    setStage(next);
  };

  const restart = () => {
    shouldFocusStage.current = true;
    setVote(null);
    setSelectedId(null);
    setLocked(false);
    setRevealed(false);
    setStage("ready");
  };

  const lockIn = () => {
    if (!selectedId) return;
    if (!locked) {
      setLocked(true);
      return;
    }
    shouldFocusStage.current = true;
    setRevealed(true);
  };

  return (
    <div className="landing-room" role="group" aria-label="Preview of a watchlog movie night">
      <div className="landing-room-top">
        <div className="landing-room-id">
          <span className="landing-room-dot" aria-hidden="true" />
          <span>Preview room</span>
        </div>
        <div className="landing-room-meta">
          <span>Friday Film Club</span>
          <span className="landing-sep">·</span>
          <span>4 in the room</span>
        </div>
      </div>

      <div className="landing-room-tabs" role="group" aria-label="Movie night stages">
        {STAGE_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className="landing-room-tab"
            aria-pressed={stage === tab.id}
            onClick={() => setStage(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="landing-room-panel" ref={panelRef}>
        {stage === "ready" ? <ReadyStage onStart={() => goToStage("vote")} /> : null}
        {stage === "vote" ? <VoteStage vote={vote} onVote={setVote} /> : null}
        {stage === "pick" ? (
          <PickStage
            selectedId={selectedId}
            locked={locked}
            revealed={revealed}
            onSelect={setSelectedId}
            onLock={lockIn}
            onReset={restart}
          />
        ) : null}
      </div>
    </div>
  );
}
