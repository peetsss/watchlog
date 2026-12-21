import {
  Bookmark,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Eye,
  EyeOff,
  Filter,
  Loader2,
  Lock,
  type LucideIcon,
  Plus,
  Search,
  Star,
  Trash2,
  X,
} from "lucide-react";
import {
  type CSSProperties,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Button } from "../components/Button";
import { MoviePoster } from "../components/MoviePoster";
import { PersonalMovieSheet } from "../components/PersonalMovieSheet";
import { PersonalScoreEditor } from "../components/PersonalScoreEditor";
import { ScreenState } from "../components/ScreenState";
import { type MovieSearchView, movieMeta } from "../lib/adapters";
import { ApiError } from "../lib/api";
import { useMovieSearch } from "../lib/api-movies";
import { useDeletePersonalEntry, usePersonalList, useSetPersonalEntry } from "../lib/api-personal";
import { cx } from "../lib/cx";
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
import { useToast } from "../state/Toast";
import "./list.css";

type SectionKey = "want" | "seen" | "watched";
type EntryTarget = PersonalEntryView;
const SECTION_KEYS: SectionKey[] = ["want", "seen", "watched"];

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

function cardStyle(index: number): CSSProperties {
  return { "--card-index": index } as CSSProperties;
}

function PersonalEntryCard({
  entry,
  index,
  disabled,
  editingScore,
  onOpenDetails,
  onSetStatus,
  onStartScore,
  onCancelScore,
  onSaveScore,
  onRemove,
}: {
  entry: EntryTarget;
  index: number;
  disabled: boolean;
  editingScore: boolean;
  onOpenDetails: () => void;
  onSetStatus: (status: PersonalStatus) => void;
  onStartScore: () => void;
  onCancelScore: () => void;
  onSaveScore: (score: number) => Promise<void>;
  onRemove: () => void;
}) {
  const title = entry.movie.title;
  const watched = entry.status === "watched";
  const score = entry.score;
  const locked = disabled || editingScore;

  return (
    <article
      className={cx("personal-card reels-card", editingScore && "is-editing")}
      style={cardStyle(index)}
      aria-labelledby={`personal-title-${entry.id}`}
    >
      <button
        type="button"
        className="reels-card-open"
        aria-label={`Details for ${title}`}
        onClick={onOpenDetails}
      />

      <div className="reels-card-poster">
        <MoviePoster src={entry.movie.poster} title={title} />
        {watched && score !== null ? (
          <p className="personal-card-score reels-score">
            <Star size={12} fill="currentColor" aria-hidden="true" />
            <strong>{score.toFixed(1)}</strong>
            <span>Your score</span>
          </p>
        ) : null}
        <button
          type="button"
          className="icon-button personal-card-remove reels-remove"
          disabled={locked}
          aria-label={`Remove ${title} from My list`}
          title="Remove from My list"
          onClick={onRemove}
        >
          <Trash2 size={15} aria-hidden="true" />
        </button>
      </div>

      <div className="reels-card-body">
        <h3
          className="display personal-card-title reels-card-title"
          id={`personal-title-${entry.id}`}
        >
          {title}
        </h3>
        <p className="personal-card-meta reels-card-meta">{movieMeta(entry.movie)}</p>

        <div className="personal-card-actions reels-actions">
          {entry.status === "want_to_watch" ? (
            <>
              <button
                type="button"
                className="btn reels-action-primary"
                disabled={locked}
                aria-label={`Mark seen: ${title}`}
                onClick={() => onSetStatus("seen")}
              >
                <Eye size={14} aria-hidden="true" /> Mark seen
              </button>
              <button
                type="button"
                className="btn reels-action-link"
                disabled={locked}
                aria-label={`Score ${title}`}
                title="Score this film"
                onClick={onStartScore}
              >
                <Star size={14} aria-hidden="true" /> Score
              </button>
            </>
          ) : null}

          {entry.status === "seen" ? (
            <>
              <button
                type="button"
                className="btn reels-action-primary"
                disabled={locked}
                aria-label={`Score ${title}`}
                onClick={onStartScore}
              >
                <Star size={14} aria-hidden="true" /> Score
              </button>
              <button
                type="button"
                className="btn reels-action-link"
                disabled={locked}
                aria-label={`Move ${title} to Want to watch`}
                title="Move to Want to watch"
                onClick={() => onSetStatus("want_to_watch")}
              >
                <Bookmark size={14} aria-hidden="true" /> Want
              </button>
            </>
          ) : null}

          {watched ? (
            <>
              <button
                type="button"
                className="btn reels-action-primary"
                disabled={locked}
                aria-label={`Edit score for ${title}`}
                onClick={onStartScore}
              >
                <Star size={14} aria-hidden="true" /> Edit score
              </button>
              <button
                type="button"
                className="btn reels-action-link"
                disabled={locked}
                aria-label={`Clear score for ${title} and mark seen`}
                title="Clear score and move to Seen"
                onClick={() => onSetStatus("seen")}
              >
                <EyeOff size={14} aria-hidden="true" /> Clear
              </button>
              <button
                type="button"
                className="btn reels-action-link"
                disabled={locked}
                aria-label={`Move ${title} to Want to watch`}
                title="Move to Want to watch"
                onClick={() => onSetStatus("want_to_watch")}
              >
                <Bookmark size={14} aria-hidden="true" /> Want
              </button>
            </>
          ) : null}
        </div>
      </div>

      {editingScore ? (
        <div className="reels-editor reels-score-panel">
          <PersonalScoreEditor
            movieTitle={title}
            initialScore={score ?? 8}
            onSave={onSaveScore}
            onCancel={onCancelScore}
          />
        </div>
      ) : null}
    </article>
  );
}

function ReelsSection({
  sectionKey,
  title,
  note,
  icon: Icon,
  entries,
  emptyHint,
  filterQuery,
  expanded,
  busyEntryId,
  scoringEntryId,
  onFilterChange,
  onToggleExpanded,
  onOpenDetails,
  onSetStatus,
  onStartScore,
  onCancelScore,
  onSaveScore,
  onRemove,
  onAddFilm,
}: {
  sectionKey: SectionKey;
  title: string;
  note: string;
  icon: LucideIcon;
  entries: PersonalEntryView[];
  emptyHint: string;
  filterQuery: string;
  expanded: boolean;
  busyEntryId: number | null;
  scoringEntryId: number | null;
  onFilterChange: (value: string) => void;
  onToggleExpanded: () => void;
  onOpenDetails: (entry: PersonalEntryView) => void;
  onSetStatus: (entry: PersonalEntryView, status: PersonalStatus) => void;
  onStartScore: (entry: PersonalEntryView) => void;
  onCancelScore: () => void;
  onSaveScore: (entry: PersonalEntryView, score: number) => Promise<void>;
  onRemove: (entry: PersonalEntryView) => void;
  onAddFilm?: () => void;
}) {
  const railRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ left: false, right: false });
  const headingId = `list-section-${sectionKey}`;
  const shelfId = `list-shelf-${sectionKey}`;
  const trimmedFilter = filterQuery.trim();
  const normalizedFilter = trimmedFilter.toLowerCase();
  const filteredEntries = normalizedFilter
    ? entries.filter((entry) => entry.movie.title.toLowerCase().includes(normalizedFilter))
    : entries;
  const hasMatches = filteredEntries.length > 0;
  const showRail = hasMatches && !expanded;
  const showAddTile = sectionKey === "want" && showRail && !trimmedFilter && Boolean(onAddFilm);
  const railItemCount = showRail ? filteredEntries.length + (showAddTile ? 1 : 0) : 0;

  const syncEdges = useCallback(() => {
    const rail = railRef.current;
    if (!rail) return;
    setEdges({
      left: rail.scrollLeft > 4,
      right: rail.scrollLeft + rail.clientWidth < rail.scrollWidth - 4,
    });
  }, []);

  useLayoutEffect(() => {
    if (railItemCount === 0) {
      setEdges({ left: false, right: false });
      return;
    }
    syncEdges();
  }, [railItemCount, syncEdges]);

  useEffect(() => {
    if (railItemCount === 0) return;
    const rail = railRef.current;
    if (!rail) return;
    rail.addEventListener("scroll", syncEdges, { passive: true });
    const observer = new ResizeObserver(syncEdges);
    observer.observe(rail);
    window.addEventListener("resize", syncEdges);
    return () => {
      rail.removeEventListener("scroll", syncEdges);
      observer.disconnect();
      window.removeEventListener("resize", syncEdges);
    };
  }, [railItemCount, syncEdges]);

  const scrollByCard = (direction: number) => {
    const rail = railRef.current;
    if (!rail) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    rail.scrollBy({
      left: direction * Math.max(220, rail.clientWidth * 0.68),
      behavior: reduced ? "auto" : "smooth",
    });
  };

  const cards = filteredEntries.map((entry, index) => (
    <PersonalEntryCard
      key={entry.id}
      entry={entry}
      index={index}
      disabled={busyEntryId === entry.id}
      editingScore={scoringEntryId === entry.id}
      onOpenDetails={() => onOpenDetails(entry)}
      onSetStatus={(status) => onSetStatus(entry, status)}
      onStartScore={() => onStartScore(entry)}
      onCancelScore={onCancelScore}
      onSaveScore={(score) => onSaveScore(entry, score)}
      onRemove={() => onRemove(entry)}
    />
  ));

  return (
    <section
      className={cx("list-section reels-section", `is-${sectionKey}`)}
      aria-labelledby={headingId}
    >
      <header className={cx("reels-section-head", expanded && "is-expanded")}>
        <div className="reels-section-heading">
          <span className="reels-section-icon" aria-hidden="true">
            <Icon size={15} strokeWidth={1.9} />
          </span>
          <h2 className="display list-section-title reels-section-title" id={headingId}>
            {title}
          </h2>
          <span className="list-section-count reels-count">
            {trimmedFilter ? `${filteredEntries.length} of ${entries.length}` : entries.length}
          </span>
          <span className="reels-note">{note}</span>
        </div>

        {entries.length > 0 ? (
          <>
            <div className="reels-section-search">
              <Filter size={14} aria-hidden="true" />
              <input
                type="search"
                aria-label={`Filter ${title}`}
                placeholder={`Filter ${title}`}
                value={filterQuery}
                onChange={(event) => onFilterChange(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    if (filterQuery) onFilterChange("");
                    else event.currentTarget.blur();
                  }
                }}
              />
              {filterQuery ? (
                <button
                  type="button"
                  className="reels-section-clear"
                  aria-label={`Clear ${title} filter`}
                  onClick={() => onFilterChange("")}
                >
                  <X size={13} aria-hidden="true" />
                </button>
              ) : null}
            </div>

            <button
              type="button"
              className="reels-see-all"
              aria-expanded={expanded}
              aria-controls={shelfId}
              aria-label={expanded ? `Show less of ${title}` : `See all ${title} films`}
              disabled={!expanded && !hasMatches}
              onClick={onToggleExpanded}
            >
              {expanded ? "Show less" : "See all"}
              {expanded ? (
                <ChevronUp size={13} aria-hidden="true" />
              ) : (
                <ChevronDown size={13} aria-hidden="true" />
              )}
            </button>

            {showRail ? (
              <div className="reels-arrows">
                <button
                  type="button"
                  className="reels-arrow"
                  aria-label={`Scroll ${title} left`}
                  disabled={!edges.left}
                  onClick={() => scrollByCard(-1)}
                >
                  <ChevronLeft size={16} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className="reels-arrow"
                  aria-label={`Scroll ${title} right`}
                  disabled={!edges.right}
                  onClick={() => scrollByCard(1)}
                >
                  <ChevronRight size={16} aria-hidden="true" />
                </button>
              </div>
            ) : null}
          </>
        ) : null}
      </header>

      <div id={shelfId} className={cx("reels-shelf", expanded && "is-grid")}>
        {hasMatches ? (
          expanded ? (
            <div className="personal-grid reels-grid">{cards}</div>
          ) : (
            <div ref={railRef} className="reels-rail">
              {cards}
              {showAddTile && onAddFilm ? (
                <button type="button" className="reels-add-tile" onClick={onAddFilm}>
                  <span className="reels-add-icon" aria-hidden="true">
                    <Plus size={20} />
                  </span>
                  <span className="reels-add-title">Add a film</span>
                  <span className="reels-add-sub">Search the catalogue</span>
                </button>
              ) : null}
            </div>
          )
        ) : (
          <p className="list-empty-hint reels-empty">
            {entries.length === 0
              ? emptyHint
              : `No films in ${title} match “${trimmedFilter}”. Clear the filter to see all ${entries.length}.`}
          </p>
        )}
      </div>
    </section>
  );
}

export function ListPage() {
  usePageTitle("My list");
  const listQuery = usePersonalList();
  const setEntry = useSetPersonalEntry();
  const deleteEntry = useDeletePersonalEntry();
  const { showToast } = useToast();
  const [query, setQuery] = useState("");
  const trimmedQuery = query.trim();
  const debouncedQuery = useDebouncedValue(trimmedQuery, 350);
  const search = useMovieSearch(debouncedQuery);
  const [actionError, setActionError] = useState<string | null>(null);
  const [searchActionError, setSearchActionError] = useState<string | null>(null);
  const [busyEntryId, setBusyEntryId] = useState<number | null>(null);
  const [busySearchKey, setBusySearchKey] = useState<string | null>(null);
  const [scoringEntryId, setScoringEntryId] = useState<number | null>(null);
  const [detailEntryId, setDetailEntryId] = useState<number | null>(null);
  const [sectionFilters, setSectionFilters] = useState<Record<SectionKey, string>>({
    want: "",
    seen: "",
    watched: "",
  });
  const [expandedSections, setExpandedSections] = useState<Record<SectionKey, boolean>>({
    want: false,
    seen: false,
    watched: false,
  });
  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchWrapRef = useRef<HTMLDivElement>(null);

  const entries = listQuery.data ?? [];
  const wantEntries = entries.filter((entry) => entry.status === "want_to_watch");
  const seenEntries = entries.filter((entry) => entry.status === "seen");
  const watchedEntries = entries.filter((entry) => entry.status === "watched");
  const scoredEntries = watchedEntries.filter((entry) => entry.score !== null);
  const averageScore = scoredEntries.length
    ? scoredEntries.reduce((total, entry) => total + (entry.score ?? 0), 0) / scoredEntries.length
    : null;
  const detailEntry = entries.find((entry) => entry.id === detailEntryId) ?? null;
  const wantCount = wantEntries.length;
  const seenCount = seenEntries.length;
  const watchedCount = watchedEntries.length;

  const updateAddQuery = (value: string) => {
    setQuery(value);
    setSearchActionError(null);
  };

  const sections: {
    sectionKey: SectionKey;
    title: string;
    note: string;
    icon: LucideIcon;
    entries: PersonalEntryView[];
    emptyHint: string;
  }[] = [
    {
      sectionKey: "want",
      title: "Want to watch",
      note: "Saved for later",
      icon: Bookmark,
      entries: wantEntries,
      emptyHint: "Nothing queued yet. Search the catalogue above or add a film from Search.",
    },
    {
      sectionKey: "seen",
      title: "Seen",
      note: "Marked seen, not scored",
      icon: Eye,
      entries: seenEntries,
      emptyHint:
        "Nothing marked seen yet. Mark a movie Seen when you've watched it, even before scoring.",
    },
    {
      sectionKey: "watched",
      title: "Watched",
      note: "Scored 1 to 10",
      icon: Star,
      entries: watchedEntries,
      emptyHint: "No scores yet. Give a Seen or Want to watch movie a score from 1 to 10.",
    },
  ];
  const searchResults = search.data ?? [];
  const searchFailure = search.error instanceof ApiError ? search.error : null;
  const searchSettled = debouncedQuery === trimmedQuery;
  const searchPending = !searchSettled || search.isPending;
  const showSearchPanel = trimmedQuery.length > 0;

  useEffect(() => {
    const counts: Record<SectionKey, number> = {
      want: wantCount,
      seen: seenCount,
      watched: watchedCount,
    };
    const prune = <T,>(current: Record<SectionKey, T>, emptyValue: T) => {
      let next = current;
      for (const key of SECTION_KEYS) {
        if (counts[key] === 0 && current[key] !== emptyValue) {
          if (next === current) next = { ...current };
          next[key] = emptyValue;
        }
      }
      return next;
    };
    setSectionFilters((current) => prune(current, ""));
    setExpandedSections((current) => prune(current, false));
  }, [wantCount, seenCount, watchedCount]);

  useEffect(() => {
    if (!trimmedQuery) return;
    const onPointerDown = (event: PointerEvent) => {
      const wrap = searchWrapRef.current;
      if (wrap && !wrap.contains(event.target as Node)) {
        setQuery("");
        setSearchActionError(null);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [trimmedQuery]);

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
        showToast(`Removed ${entry.movie.title} from My list.`, {
          label: "Undo",
          onClick: () => {
            const target = personalEntryTarget(entryTarget(entry));
            if (!target) return;
            void runEntryAction(
              entry,
              async () => {
                await setEntry.mutateAsync({
                  target,
                  status: entry.status,
                  score: entry.status === "watched" ? (entry.score ?? 8) : undefined,
                });
              },
              "Couldn't restore the movie. Try again.",
            );
          },
        });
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

  const focusAddSearch = () => {
    const input = searchInputRef.current;
    if (!input) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    input.focus({ preventScroll: true });
    if (typeof input.scrollIntoView === "function") {
      input.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
    }
  };

  const changeSectionFilter = (sectionKey: SectionKey, value: string) => {
    setSectionFilters((current) => ({ ...current, [sectionKey]: value }));
  };

  const toggleExpanded = (sectionKey: SectionKey) => {
    setExpandedSections((current) => ({ ...current, [sectionKey]: !current[sectionKey] }));
  };

  if (listQuery.isPending) {
    return (
      <div className="page-inner list-page reels-page">
        <ScreenState state="loading" label="Opening your list…" />
      </div>
    );
  }

  if (listQuery.isError || !listQuery.data) {
    return (
      <div className="page-inner list-page reels-page">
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
    <div className="page-inner list-page reels-page">
      <header className="reels-head">
        <div className="reels-heading">
          <p className="eyebrow">Private to you</p>
          <h1 className="display reels-title">My list</h1>
          <p className="lede reels-lede">
            Your own late-night programme — queued, seen, and scored.
          </p>
          <dl className="reels-summary" aria-label="List summary">
            <div className="reels-summary-item">
              <dt>films</dt>
              <dd>{entries.length}</dd>
            </div>
            <div className="reels-summary-item">
              <dt>scored</dt>
              <dd>{scoredEntries.length}</dd>
            </div>
            <div className="reels-summary-item is-average">
              <dt>average</dt>
              <dd>{averageScore !== null ? averageScore.toFixed(1) : "—"}</dd>
            </div>
          </dl>
        </div>

        <div className="reels-search-wrap" ref={searchWrapRef}>
          <div className="reels-search">
            <Search size={16} aria-hidden="true" />
            <input
              ref={searchInputRef}
              type="search"
              aria-label="Search titles to add to My list"
              placeholder="Add a film to your list…"
              value={query}
              onChange={(event) => updateAddQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  if (query) updateAddQuery("");
                  else event.currentTarget.blur();
                }
              }}
            />
            {query ? (
              <button
                type="button"
                className="reels-search-clear"
                aria-label="Clear title search"
                onClick={() => {
                  updateAddQuery("");
                  searchInputRef.current?.focus();
                }}
              >
                <X size={14} aria-hidden="true" />
              </button>
            ) : null}
          </div>

          {showSearchPanel ? (
            <section
              className="list-search-results reels-search-results"
              aria-label="Search results"
            >
              {searchPending ? (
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
                <ul className="list-search-list">
                  {searchResults.map((movie) => {
                    const existing = findPersonalEntry(entries, searchTarget(movie));
                    const pending = busySearchKey === movie.key;
                    return (
                      <li className="list-search-item" key={movie.key}>
                        <div className="list-search-main">
                          <span className="list-search-poster" aria-hidden="true">
                            <MoviePoster src={movie.poster} title={movie.title} priority />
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
                            className="reels-result-add"
                            disabled={busySearchKey !== null}
                            aria-label={`Add ${movie.title} to Want to watch`}
                            onClick={() => void addFromSearch(movie)}
                          >
                            {pending ? (
                              <Loader2 className="spin" size={14} aria-hidden="true" />
                            ) : (
                              <Plus size={14} aria-hidden="true" />
                            )}
                            Add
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
              )}
              {searchActionError ? (
                <p className="field-error list-search-error" role="alert">
                  {searchActionError}
                </p>
              ) : null}
            </section>
          ) : null}
        </div>
      </header>

      {actionError ? (
        <p className="field-error list-action-error" role="alert">
          {actionError}
        </p>
      ) : null}

      <div className="reels-sections">
        {sections.map((section) => (
          <ReelsSection
            key={section.sectionKey}
            sectionKey={section.sectionKey}
            title={section.title}
            note={section.note}
            icon={section.icon}
            entries={section.entries}
            emptyHint={section.emptyHint}
            filterQuery={sectionFilters[section.sectionKey]}
            expanded={expandedSections[section.sectionKey]}
            busyEntryId={busyEntryId}
            scoringEntryId={scoringEntryId}
            onFilterChange={(value) => changeSectionFilter(section.sectionKey, value)}
            onToggleExpanded={() => toggleExpanded(section.sectionKey)}
            onOpenDetails={(entry) => setDetailEntryId(entry.id)}
            onSetStatus={setStatus}
            onStartScore={startScore}
            onCancelScore={cancelScore}
            onSaveScore={saveScore}
            onRemove={removeEntry}
            onAddFilm={section.sectionKey === "want" ? focusAddSearch : undefined}
          />
        ))}
      </div>

      <p className="reels-foot">
        <Lock size={13} aria-hidden="true" /> Only you can see this list.
      </p>

      <PersonalMovieSheet
        entry={detailEntry}
        open={detailEntry !== null}
        onOpenChange={(open) => {
          if (!open) setDetailEntryId(null);
        }}
      />
    </div>
  );
}
