import { Bookmark, Eye, Star } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../lib/api";
import { usePersonalList, useSetPersonalEntry } from "../lib/api-personal";
import { cx } from "../lib/cx";
import {
  findPersonalEntry,
  type PersonalMovieTarget,
  personalEntryTarget,
} from "../lib/model/personal";
import { PersonalScoreEditor } from "./PersonalScoreEditor";
import "./personal.css";

export function PersonalActions({
  movie,
  variant = "panel",
}: {
  movie: PersonalMovieTarget & { title: string };
  variant?: "card" | "panel";
}) {
  const listQuery = usePersonalList();
  const setEntry = useSetPersonalEntry();
  const [editingScore, setEditingScore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const entry = findPersonalEntry(listQuery.data, movie);
  const target = personalEntryTarget(movie);
  const pending = setEntry.isPending;
  const listError = listQuery.isError
    ? listQuery.error?.message || "Couldn't load your list. Try again."
    : null;
  const unavailable = pending || listQuery.isPending || listQuery.isError || target === null;
  const status = entry?.status ?? null;
  const watchedScore = status === "watched" ? (entry?.score ?? null) : null;

  const applyState = async (nextStatus: "want_to_watch" | "seen") => {
    if (!target || unavailable) return;
    setError(null);
    try {
      await setEntry.mutateAsync({ target, status: nextStatus });
      setEditingScore(false);
    } catch (updateError) {
      setError(
        updateError instanceof ApiError
          ? updateError.message
          : "Couldn't update your list. Try again.",
      );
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
  };

  return (
    <div className={cx("personal-actions", variant === "panel" && "is-panel")}>
      <fieldset
        className="personal-action-group"
        aria-label={`My list actions for ${movie.title}`}
        aria-busy={pending}
      >
        <button
          type="button"
          className={cx("personal-action", status === "want_to_watch" && "is-active")}
          disabled={unavailable || status === "want_to_watch"}
          aria-pressed={status === "want_to_watch"}
          aria-label={
            status === "want_to_watch"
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
          className={cx("personal-action", status === "seen" && "is-active")}
          disabled={unavailable || status === "seen"}
          aria-pressed={status === "seen"}
          aria-label={
            status === "seen" ? `${movie.title} is marked seen` : `Mark ${movie.title} as seen`
          }
          onClick={() => void applyState("seen")}
        >
          <Eye size={13} aria-hidden="true" />
          <span>Seen</span>
        </button>
        <button
          type="button"
          className={cx("personal-action", status === "watched" && "is-active")}
          disabled={unavailable}
          aria-pressed={status === "watched"}
          aria-expanded={editingScore}
          aria-label={
            status === "watched" && watchedScore !== null
              ? `Edit score for ${movie.title}: ${watchedScore.toFixed(1)}`
              : `Score ${movie.title}`
          }
          onClick={() => {
            setError(null);
            setEditingScore(true);
          }}
        >
          <Star size={13} aria-hidden="true" />
          <span>{watchedScore !== null ? watchedScore.toFixed(1) : "Score"}</span>
        </button>
      </fieldset>
      {listError ? (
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
