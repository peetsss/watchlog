import { Bookmark, Eye, Star } from "lucide-react";
import { useState } from "react";
import { usePersonalList, useSetPersonalEntry } from "../lib/api-personal";
import { cx } from "../lib/cx";
import {
  findPersonalEntry,
  type PersonalMovieTarget,
  type PersonalStatus,
  personalEntryTarget,
  personalScoreLabel,
  personalSeenLabel,
  personalStatusActions,
  personalWantLabel,
} from "../lib/model/personal";
import {
  type PersonalPendingAction,
  personalActionAvailability,
  personalActionErrorMessage,
  personalListErrorMessage,
} from "../lib/personal-actions";
import { ListPersonalActionButtons } from "./ListPersonalActionButtons";
import { PersonalScoreEditor } from "./PersonalScoreEditor";
import "./personal.css";

export function PersonalActions({
  movie,
  variant = "panel",
  onWantAdded,
  onActionError,
  onStatusCommitted,
  suppressListError = false,
}: {
  movie: PersonalMovieTarget & { title: string };
  variant?: "card" | "panel" | "list";
  onWantAdded?: () => void;
  onActionError?: (message: string) => void;
  onStatusCommitted?: (status: PersonalStatus) => void;
  suppressListError?: boolean;
}) {
  const listQuery = usePersonalList();
  const setEntry = useSetPersonalEntry();
  const [editingScore, setEditingScore] = useState(false);
  const [pendingAction, setPendingAction] = useState<PersonalPendingAction>(null);
  const [error, setError] = useState<string | null>(null);
  const entry = findPersonalEntry(listQuery.data, movie);
  const target = personalEntryTarget(movie);
  const pending = setEntry.isPending;
  const listError = personalListErrorMessage(listQuery.isError ? listQuery.error : null);
  const { hardUnavailable, unavailable } = personalActionAvailability({
    listPending: listQuery.isPending,
    listError: listQuery.isError,
    hasTarget: target !== null,
    mutationPending: pending,
    pendingAction,
  });
  const status = entry?.status ?? null;
  const actions = personalStatusActions(status);
  const watchedScore = actions.score === "edit" ? (entry?.score ?? null) : null;
  const listMode = variant === "list";

  const applyState = async (nextStatus: "want_to_watch" | "seen") => {
    if (!target || unavailable || pendingAction !== null) return;
    setError(null);
    const addingToWant = nextStatus === "want_to_watch" && status !== "want_to_watch";
    setPendingAction(nextStatus);
    try {
      await setEntry.mutateAsync({ target, status: nextStatus });
      setEditingScore(false);
      if (addingToWant) onWantAdded?.();
      onStatusCommitted?.(nextStatus);
    } catch (updateError) {
      const message = personalActionErrorMessage(
        updateError,
        "Couldn't update your list. Try again.",
      );
      setError(message);
      onActionError?.(message);
    } finally {
      setPendingAction(null);
    }
  };

  const saveScore = async (score: number) => {
    if (!target) throw new Error("This movie is missing an identity.");
    if (listQuery.isPending || listQuery.isError) {
      throw new Error("Your list is unavailable.");
    }
    setError(null);
    await setEntry.mutateAsync({ target, status: "watched", score });
    setEditingScore(false);
    onStatusCommitted?.("watched");
  };

  const scoreLabel = personalScoreLabel(movie.title, actions.score, watchedScore);
  const wantLabel = personalWantLabel(movie.title, actions.want);
  const seenLabel = personalSeenLabel(movie.title, actions.seen);

  const openScoreEditor = () => {
    setError(null);
    setEditingScore(true);
  };

  return (
    <div
      className={cx(
        "personal-actions",
        variant === "panel" && "is-panel",
        variant === "card" && "is-card",
        listMode && "is-list",
      )}
    >
      <fieldset
        className="personal-action-group"
        aria-label={`My list actions for ${movie.title}`}
        aria-busy={pending}
      >
        {listMode ? (
          <ListPersonalActionButtons
            title={movie.title}
            status={status}
            watchedScore={watchedScore}
            pendingAction={pendingAction}
            unavailable={unavailable}
            hardUnavailable={hardUnavailable}
            editingScore={editingScore}
            onWant={() => void applyState("want_to_watch")}
            onSeen={() => void applyState("seen")}
            onOpenScore={openScoreEditor}
          />
        ) : (
          <>
            <button
              type="button"
              className={cx("personal-action", actions.want === "active" && "is-active")}
              disabled={unavailable || actions.want === "active"}
              aria-pressed={actions.want === "active"}
              aria-label={wantLabel}
              onClick={() => void applyState("want_to_watch")}
            >
              <Bookmark size={13} aria-hidden="true" />
              <span>{variant === "card" ? "Want" : "Want to watch"}</span>
            </button>
            <button
              type="button"
              className={cx("personal-action", actions.seen === "active" && "is-active")}
              disabled={unavailable || actions.seen === "active"}
              aria-pressed={actions.seen === "active"}
              aria-label={seenLabel}
              onClick={() => void applyState("seen")}
            >
              <Eye size={13} aria-hidden="true" />
              <span>{actions.seen === "clear" ? "Clear score" : "Seen"}</span>
            </button>
            <button
              type="button"
              className={cx("personal-action", actions.score === "edit" && "is-active")}
              disabled={unavailable}
              aria-pressed={actions.score === "edit"}
              aria-expanded={editingScore}
              aria-label={scoreLabel}
              onClick={openScoreEditor}
            >
              <Star size={13} aria-hidden="true" />
              <span>{watchedScore !== null ? watchedScore.toFixed(1) : "Score"}</span>
            </button>
          </>
        )}
      </fieldset>
      {listError && !suppressListError ? (
        <div className="personal-actions-error" role="alert">
          <p className="field-error">{listError}</p>
          <button
            type="button"
            className="text-button subtle"
            onClick={() => void listQuery.refetch()}
          >
            Try again
          </button>
        </div>
      ) : error ? (
        <p className="field-error personal-actions-error" role="alert">
          {error}
        </p>
      ) : null}
      {editingScore ? (
        <PersonalScoreEditor
          movieTitle={movie.title}
          initialScore={watchedScore ?? 8}
          onSave={saveScore}
          onCancel={() => setEditingScore(false)}
        />
      ) : null}
    </div>
  );
}
