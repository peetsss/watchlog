import { ArrowLeft, Check, ChevronDown, Loader2, Plus, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { MoviePoster } from "../components/MoviePoster";
import { PersonalActions } from "../components/PersonalActions";
import { ScreenState } from "../components/ScreenState";
import { SearchMovieDialog } from "../components/SearchMovieDialog";
import type { MovieSearchView } from "../lib/adapters";
import { ApiError } from "../lib/api";
import { useAddFilm, useGroupList, useGroupWatchlist } from "../lib/api-groups";
import { recordSearchEvent, useMovieSearch } from "../lib/api-movies";
import { usePersonalList } from "../lib/api-personal";
import { cx } from "../lib/cx";
import { resolveTargetGroupId } from "../lib/group-selection";
import { priorityPosterLimit } from "../lib/media-policy";
import { ROUTE_METADATA } from "../lib/page-metadata";
import { useDebouncedValue } from "../lib/useDebouncedValue";
import { usePageMetadata } from "../lib/usePageMetadata";
import { useToast } from "../state/Toast";
import { useSearchPersonalAdds } from "./useSearchPersonalAdds";

type MediaFilter = "all" | "movie" | "series";

const PRIORITY_POSTER_LIMIT = priorityPosterLimit("search", "movie-poster");

export function SearchPage() {
  usePageMetadata(ROUTE_METADATA.search);
  const groupsQuery = useGroupList();
  const { showToast } = useToast();
  const [params] = useSearchParams();
  const fromList = params.get("from") === "list";
  const requestedGroup = fromList ? null : params.get("group");
  const [query, setQuery] = useState("");
  const [mediaFilter, setMediaFilter] = useState<MediaFilter>("all");
  const [yearInput, setYearInput] = useState("");
  const [manualGroupId, setManualGroupId] = useState("");
  const [addedKeys, setAddedKeys] = useState<Set<string>>(new Set());
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);
  const [detailMovie, setDetailMovie] = useState<MovieSearchView | null>(null);
  const [dialogSession, setDialogSession] = useState(0);

  const groups = groupsQuery.data ?? [];
  const debouncedQuery = useDebouncedValue(query.trim(), 350);
  const parsedYear = /^\d{4}$/.test(yearInput) ? Number(yearInput) : null;
  const year = parsedYear !== null && parsedYear >= 1888 && parsedYear <= 2100 ? parsedYear : null;
  const search = useMovieSearch(debouncedQuery, year);
  const addFilm = useAddFilm();
  const personalListQuery = usePersonalList();

  // biome-ignore lint/correctness/useExhaustiveDependencies: reset the manual pick when the URL group changes
  useEffect(() => {
    setManualGroupId("");
  }, [requestedGroup]);

  const targetGroupId = resolveTargetGroupId({
    manualGroupId,
    requestedGroupId: requestedGroup,
    groupIds: groups.map((group) => group.id),
  });

  const targetGroup = groups.find((group) => group.id === targetGroupId);
  const watchlist = useGroupWatchlist(fromList ? undefined : targetGroup?.id);

  const results = search.data ?? [];
  const filtered = useMemo(
    () =>
      mediaFilter === "all" ? results : results.filter((movie) => movie.mediaType === mediaFilter),
    [mediaFilter, results],
  );
  const movieCount = results.filter((movie) => movie.mediaType === "movie").length;
  const seriesCount = results.filter((movie) => movie.mediaType === "series").length;
  const detailPosition = detailMovie
    ? results.findIndex((result) => result.key === detailMovie.key)
    : -1;

  const isAdded = (movie: MovieSearchView) => {
    if (addedKeys.has(`${targetGroupId}:${movie.key}`)) return true;
    return (
      watchlist.data?.films.some(
        (film) => film.movie.tmdbId === movie.tmdbId && film.movie.mediaType === movie.mediaType,
      ) ?? false
    );
  };

  const recordEvent = (eventType: "click" | "add", movie: MovieSearchView, position?: number) => {
    void recordSearchEvent({
      event_type: eventType,
      query: debouncedQuery,
      movie_id: movie.movieId,
      tmdb_id: movie.tmdbId,
      media_type: movie.mediaType,
      position,
    }).catch(() => undefined);
  };

  const handleAdd = async (movie: MovieSearchView, position?: number): Promise<boolean> => {
    if (!targetGroup) return false;
    setAddError(null);
    setPendingKey(movie.key);
    try {
      await addFilm.mutateAsync({
        groupId: targetGroup.id,
        tmdbId: movie.tmdbId,
        mediaType: movie.mediaType,
      });
      setAddedKeys((current) => {
        const next = new Set(current);
        next.add(`${targetGroup.id}:${movie.key}`);
        return next;
      });
      recordEvent("add", movie, position);
      showToast(`Added ${movie.title} to ${targetGroup.name}.`);
      return true;
    } catch (error) {
      setAddError(error instanceof ApiError ? error.message : "Couldn't add the movie. Try again.");
      return false;
    } finally {
      setPendingKey(null);
    }
  };

  const {
    dialogNotice,
    handleCardAdded,
    handleDialogAdded,
    handleDialogError,
    handleStatusCommitted,
    openDialog,
    closeDialog,
  } = useSearchPersonalAdds({
    recordAdd: (movie, position) => recordEvent("add", movie, position),
    notify: (message) => showToast(message),
    setError: setAddError,
  });

  const closeDetailDialog = () => {
    closeDialog();
    setDetailMovie(null);
    setDialogSession(0);
  };

  const handleDetailOpenChange = (open: boolean) => {
    if (!open) closeDetailDialog();
  };

  const openDetailDialog = (movie: MovieSearchView) => {
    setDialogSession(openDialog(movie.key));
    setDetailMovie(movie);
  };

  const dialogBaseProps = {
    movie: detailMovie,
    open: Boolean(detailMovie),
    onOpenChange: handleDetailOpenChange,
    onPersonalWantAdded: () => {
      if (detailMovie) {
        handleDialogAdded(
          detailMovie,
          detailPosition >= 0 ? detailPosition : undefined,
          dialogSession,
        );
      }
    },
    onPersonalActionError: (message: string) => {
      if (detailMovie) handleDialogError(message, dialogSession);
    },
    onPersonalStatusCommitted: (status: Parameters<typeof handleStatusCommitted>[1]) => {
      if (detailMovie) handleStatusCommitted(detailMovie.key, status);
    },
    personalNotice: dialogNotice,
  };

  const searchError = search.error instanceof ApiError ? search.error : null;
  const personalListError = personalListQuery.isError
    ? personalListQuery.error?.message || "Couldn't load your list. Try again."
    : null;

  return (
    <div className={cx("page-inner search-page", fromList && "is-list-mode")}>
      <header className="page-head">
        <div>
          <p className="eyebrow">{fromList ? "Add to My list" : "Find the next one"}</p>
          <h1 className="display page-title">Search</h1>
          <p className="lede page-lede">
            {fromList
              ? "Find a movie or series to save to Want to watch."
              : "Look something up, then drop it straight into a watchlist."}
          </p>
          {fromList ? (
            <Link to="/list" className="text-link search-back-link">
              <ArrowLeft size={13} /> Back to My list
            </Link>
          ) : requestedGroup && targetGroup ? (
            <Link to={`/groups/${targetGroup.id}`} className="text-link search-back-link">
              <ArrowLeft size={13} /> Back to {targetGroup.name}
            </Link>
          ) : null}
        </div>
      </header>

      <div className="search-toolbar">
        <div className="search-field">
          <Search size={18} aria-hidden="true" />
          <input
            type="search"
            aria-label="Search movies and series by title"
            placeholder="Title, e.g. Inception"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          {query ? (
            <button
              type="button"
              className="search-clear"
              onClick={() => setQuery("")}
              aria-label="Clear search"
            >
              <X size={16} />
            </button>
          ) : null}
        </div>

        <label className="year-field">
          <span>Year</span>
          <input
            type="number"
            inputMode="numeric"
            min={1888}
            max={2100}
            placeholder="Any"
            value={yearInput}
            onChange={(event) => {
              const next = event.target.value.replace(/\D/g, "").slice(0, 4);
              if (next.length === 4 && (Number(next) < 1888 || Number(next) > 2100)) return;
              setYearInput(next);
            }}
            aria-label="Filter by release year"
          />
        </label>

        {!fromList ? (
          <label className="group-select">
            <span>Adding to</span>
            <span className="select-wrap">
              <select
                value={targetGroupId}
                onChange={(event) => setManualGroupId(event.target.value)}
                aria-label="Choose a group to add movies to"
                disabled={!groups.length}
              >
                {groups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.name}
                  </option>
                ))}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </span>
          </label>
        ) : null}
      </div>

      {results.length ? (
        <fieldset className="filter-row" aria-label="Filter by type">
          {(
            [
              { value: "all", label: "All", count: results.length },
              { value: "movie", label: "Movies", count: movieCount },
              { value: "series", label: "Series", count: seriesCount },
            ] as const
          ).map((item) => (
            <button
              key={item.value}
              type="button"
              className={cx("filter-chip", mediaFilter === item.value && "is-active")}
              aria-pressed={mediaFilter === item.value}
              onClick={() => setMediaFilter(item.value)}
            >
              {item.label}
              <span className="chip-count">{item.count}</span>
            </button>
          ))}
        </fieldset>
      ) : null}

      {addError ? (
        <p className="field-error search-add-error" role="alert">
          {addError}
        </p>
      ) : null}

      {fromList && personalListError ? (
        <div className="search-personal-error" role="alert">
          <p className="field-error">{personalListError}</p>
          <button
            type="button"
            className="text-button subtle"
            onClick={() => void personalListQuery.refetch()}
          >
            Try again
          </button>
        </div>
      ) : null}

      {!debouncedQuery ? (
        <ScreenState
          state="problem"
          icon={<Search size={24} />}
          title="Start with a title."
          body={
            fromList
              ? "Search the catalog for a movie or series, then add it to Want to watch."
              : "Search the catalog for a movie or series, then add it to the watchlist you're planning for."
          }
        />
      ) : search.isPending ? (
        <ScreenState state="loading" label="Searching the catalog…" />
      ) : search.isError ? (
        <ScreenState
          state="problem"
          icon={<Search size={24} />}
          title={
            searchError?.code === "tmdb_unavailable"
              ? "Movie search is offline."
              : "Search didn't answer."
          }
          body={
            searchError?.code === "tmdb_unavailable"
              ? "The catalog service isn't configured or reachable right now. Add a TMDB API key to the API, then try again."
              : (searchError?.message ?? "Try again in a moment.")
          }
          retry={() => void search.refetch()}
        />
      ) : filtered.length ? (
        <>
          <div className="results-head">
            <p className="result-count" aria-live="polite">
              {filtered.length} {filtered.length === 1 ? "result" : "results"}
            </p>
            {mediaFilter !== "all" ? (
              <button
                type="button"
                className="text-button subtle"
                onClick={() => setMediaFilter("all")}
              >
                Clear filter
              </button>
            ) : null}
          </div>

          <div className="search-grid">
            {filtered.map((movie, index) => {
              const added = !fromList && isAdded(movie);
              const pending = !fromList && pendingKey === movie.key;
              const position = results.findIndex((result) => result.key === movie.key);
              const eventPosition = position >= 0 ? position : undefined;
              const personalMovie = {
                title: movie.title,
                movieId: movie.movieId,
                tmdbId: movie.tmdbId,
                mediaType: movie.mediaType,
              };
              const meta = [movie.year, movie.mediaType === "series" ? "Series" : "Movie"]
                .filter(Boolean)
                .join(" · ");

              return (
                <article className="search-card" key={movie.key}>
                  <button
                    type="button"
                    className="search-card-open"
                    onClick={() => {
                      recordEvent("click", movie, eventPosition);
                      setAddError(null);
                      openDetailDialog(movie);
                    }}
                    aria-label={`Details for ${movie.title}`}
                  />
                  <div className="search-poster">
                    <MoviePoster
                      src={movie.poster}
                      title={movie.title}
                      priority={index < PRIORITY_POSTER_LIMIT}
                    />
                  </div>
                  <div className="search-card-body">
                    <h2 className="display">{movie.title}</h2>
                    <p className="search-meta">
                      {meta}
                      {movie.tmdbScore !== null ? (
                        <>
                          {" · "}TMDB <strong>{movie.tmdbScore.toFixed(1)}</strong>
                        </>
                      ) : null}
                    </p>
                    {movie.overview ? <p className="search-overview">{movie.overview}</p> : null}
                    {fromList ? (
                      <PersonalActions
                        variant="list"
                        movie={personalMovie}
                        onWantAdded={() => handleCardAdded(movie, eventPosition)}
                        onStatusCommitted={(status) => handleStatusCommitted(movie.key, status)}
                        suppressListError
                      />
                    ) : (
                      <>
                        <button
                          type="button"
                          className={cx("add-button", added && "is-added")}
                          onClick={() => handleAdd(movie, eventPosition)}
                          disabled={added || pending || !targetGroup}
                          aria-label={
                            added
                              ? `${movie.title} added to ${targetGroup?.name ?? "your group"}`
                              : `Add ${movie.title} to ${targetGroup?.name ?? "your group"}`
                          }
                        >
                          {pending ? (
                            <>
                              <Loader2 className="spin" size={15} /> Adding…
                            </>
                          ) : added ? (
                            <>
                              <Check size={15} /> Added
                            </>
                          ) : (
                            <>
                              <Plus size={15} /> Add
                            </>
                          )}
                        </button>
                        <PersonalActions
                          variant="card"
                          movie={personalMovie}
                          onWantAdded={() => handleCardAdded(movie, eventPosition)}
                          onStatusCommitted={(status) => handleStatusCommitted(movie.key, status)}
                        />
                      </>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </>
      ) : results.length === 0 ? (
        <EmptyState
          icon={<Search size={24} />}
          title={`No matches for “${debouncedQuery}”.`}
          body="Try another title or check the spelling."
        />
      ) : (
        <EmptyState
          icon={<Search size={24} />}
          title="Nothing in this cut."
          body="No result matches this type. Clear the filter and the rest of the search is still there."
          action={
            <button
              type="button"
              className="btn btn-secondary btn-md"
              onClick={() => setMediaFilter("all")}
            >
              Clear filter
            </button>
          }
        />
      )}

      {!fromList && !groupsQuery.isPending && !groups.length ? (
        <p className="search-note">Create a group before adding movies to a watchlist.</p>
      ) : null}

      {fromList ? (
        <SearchMovieDialog mode="list" {...dialogBaseProps} />
      ) : (
        <SearchMovieDialog
          mode="group"
          {...dialogBaseProps}
          group={targetGroup ?? null}
          added={detailMovie ? isAdded(detailMovie) : false}
          pending={detailMovie ? pendingKey === detailMovie.key : false}
          onAdd={() => {
            if (!detailMovie) return;
            void handleAdd(detailMovie, detailPosition >= 0 ? detailPosition : undefined).then(
              (addedMovie) => {
                if (addedMovie) closeDetailDialog();
              },
            );
          }}
        />
      )}
    </div>
  );
}
