import { Bookmark, Eye, Loader2, Star } from "lucide-react";
import { cx } from "../lib/cx";
import { type PersonalStatus, personalStatusActions } from "../lib/model/personal";

export function ListPersonalActionButtons({
  title,
  status,
  watchedScore,
  pendingAction,
  unavailable,
  hardUnavailable,
  editingScore,
  scoreLabel,
  onWant,
  onSeen,
  onOpenScore,
}: {
  title: string;
  status: PersonalStatus | null;
  watchedScore: number | null;
  pendingAction: "want_to_watch" | "seen" | null;
  unavailable: boolean;
  hardUnavailable: boolean;
  editingScore: boolean;
  scoreLabel: string;
  onWant: () => void;
  onSeen: () => void;
  onOpenScore: () => void;
}) {
  const actions = personalStatusActions(status);
  const markSeenButton = (
    <button
      type="button"
      className="personal-action"
      disabled={unavailable}
      aria-label={`Mark seen: ${title}`}
      onClick={onSeen}
    >
      {pendingAction === "seen" ? (
        <>
          <Loader2 className="spin" size={13} aria-hidden="true" />
          <span>Saving…</span>
        </>
      ) : (
        <>
          <Eye size={13} aria-hidden="true" />
          <span>Mark seen</span>
        </>
      )}
    </button>
  );

  const scoreButton = (
    className: string,
    label: string,
    text = actions.score === "edit" ? "Edit score" : "Score",
  ) => (
    <button
      type="button"
      className={cx("personal-action", className)}
      disabled={unavailable}
      aria-label={label}
      aria-expanded={editingScore}
      onClick={onOpenScore}
    >
      <Star size={13} aria-hidden="true" />
      <span>{text}</span>
    </button>
  );

  if (actions.want === "add") {
    return (
      <>
        <button
          type="button"
          className="personal-action is-primary"
          disabled={hardUnavailable}
          aria-disabled={unavailable}
          aria-label={`Add to Want to watch: ${title}`}
          onClick={onWant}
        >
          {pendingAction === "want_to_watch" ? (
            <>
              <Loader2 className="spin" size={13} aria-hidden="true" />
              <span>Adding…</span>
            </>
          ) : (
            <>
              <Bookmark size={13} aria-hidden="true" />
              <span>Add to Want to watch</span>
            </>
          )}
        </button>
        {markSeenButton}
        {scoreButton("", `Score ${title}`, "Score")}
      </>
    );
  }

  if (actions.want === "active") {
    return (
      <>
        <button
          type="button"
          className="personal-action is-primary is-active"
          aria-disabled="true"
          aria-pressed="true"
          aria-label={`In Want to watch: ${title}`}
        >
          <Bookmark size={13} aria-hidden="true" />
          <span>In Want to watch</span>
        </button>
        {markSeenButton}
        {scoreButton("", `Score ${title}`, "Score")}
      </>
    );
  }

  if (actions.seen === "active") {
    return (
      <>
        <span className="personal-status-chip is-seen">
          <Eye size={13} aria-hidden="true" />
          <span>Seen</span>
        </span>
        {scoreButton("is-primary", `Score ${title}`, "Score")}
      </>
    );
  }

  return (
    <>
      <span className="personal-status-chip is-watched">
        <Star size={13} aria-hidden="true" />
        <span>Watched</span>
        {watchedScore !== null ? <strong>{watchedScore.toFixed(1)}</strong> : null}
      </span>
      {scoreButton("is-primary", scoreLabel)}
    </>
  );
}
