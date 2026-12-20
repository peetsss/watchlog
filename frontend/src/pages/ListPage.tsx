import { Bookmark, Eye, Loader2, Lock, Plus, Search, Star, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Button } from "../components/Button";
import { MoviePoster } from "../components/MoviePoster";
import { PersonalScoreEditor } from "../components/PersonalScoreEditor";
import { ScreenState } from "../components/ScreenState";
import { type MovieSearchView, movieMeta } from "../lib/adapters";
import { ApiError } from "../lib/api";
import { useMovieSearch } from "../lib/api-movies";
import { useDeletePersonalEntry, usePersonalList, useSetPersonalEntry } from "../lib/api-personal";
import {
  findPersonalEntry,
  type PersonalEntryView,
  type PersonalMovieTarget,
  type PersonalStatus,
  personalEntryTarget,
  personalStatusLabel,
} from "../lib/model/personal";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { usePageTitle } from "../lib/usePageTitle";
import "./list.css";

type EntryTarget = PersonalEntryView;

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function entryTarget(entry: EntryTarget): PersonalMovieTarget {
  return {
    movieId: entry.movie.id,
    tmdbId: entry.movie.tmdbId,
    mediaType: entry.movie.mediaType,
  };
}

function searchTarget(movie: MovieSearchView): PersonalMovieTarget {
  return {
    movieId: movie.movieId,
    tmdbId: movie.tmdbId,
    mediaType: movie.mediaType,
  };
}

function PersonalEntryCard({
  entry,
  disabled,
  editingScore,
  onSetStatus,
  onStartScore,
  onCancelScore,
  onSaveScore,
  onRemove,
}: {
  entry: EntryTarget;
  disabled: boolean;
  editingScore: boolean;
  onSetStatus: (status: PersonalStatus) => void;
  onStartScore: () => void;
  onCancelScore: () => void;
  onSaveScore: (score: number) => Promise<void>;
  onRemove: () => void;
}) {
  const title = entry.movie.title;
  const watched = entry.status === "watched";
  const score = entry.score;

  return (
    <article className="personal-card" aria-labelledby={`personal-title-${entry.id}`}>
      <div className="personal-card-poster">
        <MoviePoster src={entry.movie.poster} title={title} />
        <button
          type="button"
          className="icon-button personal-card-remove"
          disabled={disabled}
          aria-label={`Remove ${title} from My list`}
          title="Remove from My list"
          onClick={onRemove}
        >
          <Trash2 size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="personal-card-body">
        <div className="personal-card-copy">
          <h3 className="display personal-card-title" id={`personal-title-${entry.id}`}>
            {title}
          </h3>
          <p className="personal-card-meta">{movieMeta(entry.movie)}</p>
        </div>

        {watched && score !== null ? (
          <div className="personal-card-score">
            <div className="personal-card-score-row">
              <Star size={14} fill="currentColor" aria-hidden="true" />
              <strong>{score.toFixed(1)}</strong>
              <span>Your score</span>
            </div>
            <div className="personal-card-score-track" aria-hidden="true">
              <span style={{ left: `${score * 10}%` }} />
            </div>
          </div>
        ) : null}

        <div className="personal-card-actions">
          {entry.status === "want_to_watch" ? (
            <Button
              size="sm"
              variant="secondary"
              disabled={disabled}
              aria-label={`Mark seen: ${title}`}
              onClick={() => onSetStatus("seen")}
            >
              <Eye size={14} aria-hidden="true" /> Mark seen
            </Button>
          ) : null}
          {entry.status === "seen" ? (
            <Button
              size="sm"
              variant="secondary"
              disabled={disabled}
              aria-label={`Move ${title} to Want to watch`}
              onClick={() => onSetStatus("want_to_watch")}
            >
              <Bookmark size={14} aria-hidden="true" /> Want to watch
            </Button>
          ) : null}
          {watched ? (
            <>
              <Button
                size="sm"
                variant="secondary"
                disabled={disabled || editingScore}
                aria-label={`Edit score for ${title}`}
                onClick={onStartScore}
              >
                <Star size={14} aria-hidden="true" /> Edit score
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                aria-label={`Clear score for ${title} and mark seen`}
                onClick={() => onSetStatus("seen")}
              >
                <Eye size={14} aria-hidden="true" /> Clear score
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                aria-label={`Move ${title} to Want to watch`}
                onClick={() => onSetStatus("want_to_watch")}
              >
                <Bookmark size={14} aria-hidden="true" /> Want to watch
              </Button>
            </>
          ) : (
            <Button
              size="sm"
              variant="secondary"
              disabled={disabled || editingScore}
              aria-label={`Score ${title}`}
              onClick={onStartScore}
            >
              <Star size={14} aria-hidden="true" /> Score
            </Button>
          )}
        </div>
      </div>

      {editingScore ? (
        <PersonalScoreEditor
          movieTitle={title}
          initialScore={score ?? 8}
          onSave={onSaveScore}
          onCancel={onCancelScore}
        />
      ) : null}
    </article>
  );
}

function PersonalSection({
  sectionKey,
  index,
  title,
  note,
  entries,
  emptyHint,
  disabled,
  scoringEntryId,
  onSetStatus,
  onStartScore,
  onCancelScore,
  onSaveScore,
  onRemove,
}: {
  sectionKey: string;
  index: string;
  title: string;
  note: string;
  entries: PersonalEntryView[];
  emptyHint: string;
  disabled: boolean;
  scoringEntryId: number | null;
  onSetStatus: (entry: PersonalEntryView, status: PersonalStatus) => void;
  onStartScore: (entry: PersonalEntryView) => void;
  onCancelScore: () => void;
  onSaveScore: (entry: PersonalEntryView, score: number) => Promise<void>;
  onRemove: (entry: PersonalEntryView) => void;
}) {
  return (
    <section className="list-section" aria-labelledby={`list-section-${sectionKey}`}>
      <header className="list-section-head">
        <span className="list-section-index" aria-hidden="true">
          {index}
        </span>
        <h2 className="display list-section-title" id={`list-section-${sectionKey}`}>
          {title}
        </h2>
        <span className="list-section-count">{entries.length}</span>
        <span className="list-section-note">{note}</span>
      </header>
      {entries.length ? (
        <div className="personal-grid">
          {entries.map((entry) => (
            <PersonalEntryCard
              key={entry.id}
              entry={entry}
              disabled={disabled}
              editingScore={scoringEntryId === entry.id}
              onSetStatus={(status) => onSetStatus(entry, status)}
              onStartScore={() => onStartScore(entry)}
              onCancelScore={onCancelScore}
              onSaveScore={(score) => onSaveScore(entry, score)}
              onRemove={() => onRemove(entry)}
            />
          ))}
        </div>
      ) : (
        <p className="list-empty-hint">{emptyHint}</p>
      )}
    </section>
  );
}

export function ListPage() {
  usePageTitle("My list");
  const listQuery = usePersonalList();
  const setEntry = useSetPersonalEntry();
  const deleteEntry = useDeletePersonalEntry();
  const [query, setQuery] = useState("");
  const debouncedQuery = useDebouncedValue(query.trim(), 350);
  const search = useMovieSearch(debouncedQuery);
  const [actionError, setActionError] = useState<string | null>(null);
  const [searchActionError, setSearchActionError] = useState<string | null>(null);
  const [busyEntryId, setBusyEntryId] = useState<number | null>(null);
  const [busySearchKey, setBusySearchKey] = useState<string | null>(null);
  const [scoringEntryId, setScoringEntryId] = useState<number | null>(null);

  const entries = listQuery.data ?? [];
  const actionsDisabled = busyEntryId !== null || scoringEntryId !== null;
  const wantEntries = entries.filter((entry) => entry.status === "want_to_watch");
  const seenEntries = entries.filter((entry) => entry.status === "seen");
  const watchedEntries = entries.filter((entry) => entry.status === "watched");
  const scoredEntries = watchedEntries.filter((entry) => entry.score !== null);
  const averageScore = scoredEntries.length
    ? scoredEntries.reduce((total, entry) => total + (entry.score ?? 0), 0) / scoredEntries.length
    : null;
  const sections = [
    {
      sectionKey: "want",
      index: "01",
      title: "Want to watch",
      note: "Saved for later",
      entries: wantEntries,
      emptyHint: "Nothing queued yet. Search for a title above or add one from Search.",
    },
    {
      sectionKey: "seen",
      index: "02",
      title: "Seen",
      note: "Marked seen, not scored",
      entries: seenEntries,
      emptyHint:
        "Nothing marked seen yet. Mark a movie Seen when you've watched it, even before scoring.",
    },
    {
      sectionKey: "watched",
      index: "03",
      title: "Watched",
      note: "Scored 1 to 10",
      entries: watchedEntries,
      emptyHint: "No scores yet. Give a Seen or Want to watch movie a score from 1 to 10.",
    },
  ];
  const searchResults = search.data ?? [];
  const searchFailure = search.error instanceof ApiError ? search.error : null;

  const runEntryAction = async (
    entry: PersonalEntryView,
    action: () => Promise<void>,
    fallback: string,
  ) => {
    setActionError(null);
    setBusyEntryId(entry.id);
    try {
      await action();
    } catch (error) {
      setActionError(errorMessage(error, fallback));
    } finally {
      setBusyEntryId(null);
    }
  };

  const setStatus = (entry: PersonalEntryView, status: PersonalStatus) => {
    const target = personalEntryTarget(entryTarget(entry));
    if (!target) return;
    void runEntryAction(
      entry,
      async () => {
        await setEntry.mutateAsync({ target, status });
        setScoringEntryId((current) => (current === entry.id ? null : current));
      },
      "Couldn't update the movie. Try again.",
    );
  };

  const removeEntry = (entry: PersonalEntryView) => {
    void runEntryAction(
      entry,
      async () => {
        await deleteEntry.mutateAsync(entry.movie.id);
        setScoringEntryId((current) => (current === entry.id ? null : current));
      },
      "Couldn't remove the movie. Try again.",
    );
  };

  const saveScore = async (entry: PersonalEntryView, score: number) => {
    const target = personalEntryTarget(entryTarget(entry));
    if (!target) throw new Error("This movie is missing an identity.");
    setActionError(null);
    setBusyEntryId(entry.id);
    try {
      await setEntry.mutateAsync({ target, status: "watched", score });
      setScoringEntryId(null);
    } finally {
      setBusyEntryId(null);
    }
  };

  const startScore = (entry: PersonalEntryView) => {
    setActionError(null);
    setScoringEntryId(entry.id);
  };

  const cancelScore = () => setScoringEntryId(null);

  const addFromSearch = async (movie: MovieSearchView) => {
    const target = personalEntryTarget(searchTarget(movie));
    if (!target) {
      setSearchActionError("This title can't be added right now.");
      return;
    }
    setSearchActionError(null);
    setBusySearchKey(movie.key);
    try {
      await setEntry.mutateAsync({ target, status: "want_to_watch" });
    } catch (error) {
      setSearchActionError(errorMessage(error, "Couldn't add the movie. Try again."));
    } finally {
      setBusySearchKey(null);
    }
  };

  if (listQuery.isPending) {
    return (
      <div className="page-inner list-page">
        <ScreenState state="loading" label="Opening your list…" />
      </div>
    );
  }

  if (listQuery.isError || !listQuery.data) {
    return (
      <div className="page-inner list-page">
        <ScreenState
          state="problem"
          icon={<Bookmark size={24} />}
          title="My list didn't load."
          body={listQuery.error?.message ?? "Try again in a moment."}
          retry={() => void listQuery.refetch()}
        />
      </div>
    );
  }

  return (
    <div className="page-inner list-page">
      <header className="page-head list-head">
        <div>
          <p className="eyebrow">Private to you</p>
          <h1 className="display page-title">My list</h1>
          <p className="lede page-lede">
            Keep what you want to watch, what you&apos;ve seen, and the scores you stand by.
          </p>
        </div>
        <dl className="list-ledger" aria-label="List summary">
          <div className="list-ledger-item">
            <dt className="list-ledger-label">Titles</dt>
            <dd className="list-ledger-value">{entries.length}</dd>
          </div>
          <div className="list-ledger-item">
            <dt className="list-ledger-label">Average score</dt>
            <dd className="list-ledger-value">
              {averageScore !== null ? averageScore.toFixed(1) : "—"}
            </dd>
          </div>
        </dl>
      </header>

      <section className="list-add" aria-labelledby="list-add-title">
        <div className="list-add-head">
          <div>
            <p className="section-kicker">Add a title</p>
            <h2 className="display list-add-title" id="list-add-title">
              Find something for your list
            </h2>
          </div>
          <p className="list-add-note">Search the catalogue, then add it to Want to watch.</p>
        </div>

        <div className="search-field list-search-field">
          <Search size={18} aria-hidden="true" />
          <input
            type="search"
            aria-label="Search titles to add to My list"
            placeholder="Search a movie or series by title"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          {query ? (
            <button
              type="button"
              className="search-clear"
              aria-label="Clear title search"
              onClick={() => setQuery("")}
            >
              <X size={16} />
            </button>
          ) : null}
        </div>

        {searchActionError ? (
          <p className="field-error list-search-error" role="alert">
            {searchActionError}
          </p>
        ) : null}

        {debouncedQuery ? (
          search.isPending ? (
            <p className="list-search-status" role="status">
              <Loader2 className="spin" size={14} aria-hidden="true" /> Searching the catalogue…
            </p>
          ) : search.isError ? (
            <div className="list-search-status is-error" role="alert">
              <span>
                {searchFailure?.code === "tmdb_unavailable"
                  ? "Movie search is offline."
                  : (searchFailure?.message ?? "Search didn't answer.")}
              </span>
              <button
                type="button"
                className="text-button subtle"
                onClick={() => void search.refetch()}
              >
                Try again
              </button>
            </div>
          ) : searchResults.length ? (
            <ul className="list-search-results" aria-label="Search results">
              {searchResults.map((movie) => {
                const existing = findPersonalEntry(entries, searchTarget(movie));
                const pending = busySearchKey === movie.key;
                return (
                  <li className="list-search-item" key={movie.key}>
                    <div className="list-search-main">
                      <span className="list-search-poster" aria-hidden="true">
                        <MoviePoster src={movie.poster} title={movie.title} />
                      </span>
                      <div className="list-search-copy">
                        <strong>{movie.title}</strong>
                        <span>
                          {[movie.year, movie.mediaType === "series" ? "Series" : "Movie"]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      </div>
                    </div>
                    {existing ? (
                      <span className="list-search-state">
                        On your list · {personalStatusLabel(existing.status)}
                        {existing.status === "watched" && existing.score !== null
                          ? ` ${existing.score.toFixed(1)}`
                          : ""}
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={busySearchKey !== null}
                        aria-label={`Add ${movie.title} to Want to watch`}
                        onClick={() => void addFromSearch(movie)}
                      >
                        {pending ? (
                          <Loader2 className="spin" size={14} aria-hidden="true" />
                        ) : (
                          <Plus size={14} aria-hidden="true" />
                        )}
                        Add to Want to watch
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="list-search-empty">
              No matches for &ldquo;{debouncedQuery}&rdquo;. Try another title.
            </p>
          )
        ) : null}
      </section>

      {actionError ? (
        <p className="field-error list-action-error" role="alert">
          {actionError}
        </p>
      ) : null}

      <div className="list-sections">
        {sections.map((section) => (
          <PersonalSection
            key={section.sectionKey}
            sectionKey={section.sectionKey}
            index={section.index}
            title={section.title}
            note={section.note}
            entries={section.entries}
            emptyHint={section.emptyHint}
            disabled={actionsDisabled}
            scoringEntryId={scoringEntryId}
            onSetStatus={setStatus}
            onStartScore={startScore}
            onCancelScore={cancelScore}
            onSaveScore={saveScore}
            onRemove={removeEntry}
          />
        ))}
      </div>

      <p className="list-foot">
        <Lock size={13} aria-hidden="true" /> Only you can see this list.
      </p>
    </div>
  );
}
