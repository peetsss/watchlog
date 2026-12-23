import { Bookmark, Eye, Star } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../lib/api";
import { usePersonalList, useSetPersonalEntry } from "../lib/api-personal";
import { cx } from "../lib/cx";
import {
  findPersonalEntry,
  type PersonalMovieTarget,
  type PersonalStatus,
  personalEntryTarget,
  personalStatusActions,
} from "../lib/model/personal";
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
  const [pendingAction, setPendingAction] = useState<"want_to_watch" | "seen" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const entry = findPersonalEntry(listQuery.data, movie);
  const target = personalEntryTarget(movie);
  const pending = setEntry.isPending;
  const listError = listQuery.isError
    ? listQuery.error?.message || "Couldn't load your list. Try again."
    : null;
  const hardUnavailable = listQuery.isPending || listQuery.isError || target === null;
  const unavailable = pending || pendingAction !== null || hardUnavailable;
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
      const message =
        updateError instanceof ApiError
          ? updateError.message
          : "Couldn't update your list. Try again.";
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

  const scoreLabel =
    actions.score === "edit" && watchedScore !== null
      ? `Edit score for ${movie.title}: ${watchedScore.toFixed(1)}`
      : `Score ${movie.title}`;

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
            scoreLabel={scoreLabel}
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
              aria-label={
                actions.want === "active"
                  ? `${movie.title} is in Want to watch`
                  : `Add ${movie.title} to Want to watch`
              }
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
              aria-label={
                actions.seen === "active"
                  ? `${movie.title} is marked seen`
                  : `Mark ${movie.title} as seen`
              }
              onClick={() => void applyState("seen")}
            >
              <Eye size={13} aria-hidden="true" />
              <span>Seen</span>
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
