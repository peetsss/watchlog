import {
  ArrowRight,
  ChevronRight,
  Film,
  Link2,
  Loader2,
  Plus,
  Search,
  Star,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Avatar, AvatarStack } from "../../components/Avatar";
import { Button, buttonClass } from "../../components/Button";
import { EmptyState } from "../../components/EmptyState";
import { MoviePoster } from "../../components/MoviePoster";
import { ScreenState } from "../../components/ScreenState";
import { StartNightDialog } from "../../components/StartNightDialog";
import type { GroupFilmView } from "../../lib/adapters";
import { movieMeta } from "../../lib/adapters";
import { ApiError } from "../../lib/api";
import { getGroupInviteLink, useSetFilmScore } from "../../lib/api-groups";
import { copyText } from "../../lib/copy";
import { cx } from "../../lib/cx";
import type { GroupSort } from "../../lib/group-view";
import { priorityPosterLimit } from "../../lib/media-policy";
import { groupFilmProvenance } from "../../lib/model/group";
import { nightAction } from "../../lib/night-view";
import { groupPageMetadata } from "../../lib/page-metadata";
import { usePageMetadata } from "../../lib/usePageMetadata";
import { useToast } from "../../state/Toast";
import { GroupFilmSheet } from "./GroupFilmSheet";
import { GroupScoreDialog } from "./GroupScoreDialog";
import { useGroupScreen } from "./useGroupScreen";
import "./group.css";

const PRIORITY_POSTER_LIMIT = priorityPosterLimit("group", "movie-poster");

export function GroupPage() {
  const { id } = useParams<{ id: string }>();
  const screen = useGroupScreen(id);
  const setScore = useSetFilmScore();
  const { showToast } = useToast();

  const [sheetId, setSheetId] = useState<number | null>(null);
  const [scoreId, setScoreId] = useState<number | null>(null);
  const [inviting, setInviting] = useState(false);
  const [startOpen, setStartOpen] = useState(false);

  const {
    group,
    films,
    visibleFilms: visible,
    stats,
    filter,
    setFilter,
    query,
    setQuery,
    sort,
    setSort,
  } = screen;
  const metadata = groupPageMetadata(group?.name ?? null);
  usePageMetadata(metadata);

  const sheetFilm = films.find((film) => film.id === sheetId) ?? null;
  const scoreFilm = films.find((film) => film.id === scoreId) ?? null;

  if (screen.loading) {
    return (
      <div className="page-inner group-page">
        <ScreenState state="loading" label="Opening the watchlist…" />
      </div>
    );
  }

  if (screen.error) {
    const error = screen.error;
    const denied = error instanceof ApiError && [403, 404].includes(error.status);
    return (
      <div className="page-inner group-page">
        <ScreenState
          state="problem"
          icon={<Film size={24} />}
          title={denied ? "This group isn't here." : "The group didn't load."}
          body={
            denied
              ? "The link may be old, or you're not a member. Your other crews are still where you left them."
              : error instanceof Error
                ? error.message
                : "Try again in a moment."
          }
          retry={denied ? undefined : () => void screen.retry()}
          action={
            <Link to="/groups" className={buttonClass("primary", "md")}>
              Back to groups
            </Link>
          }
        />
      </div>
    );
  }

  if (!group) return null;
  const action = nightAction(group.activeLobby);

  const handleInvite = async () => {
    setInviting(true);
    try {
      const link = await getGroupInviteLink(group.id);
      const copied = await copyText(link);
      showToast(copied ? "Invite link copied." : "Couldn't copy the link — try again.");
    } catch (error) {
      showToast(error instanceof ApiError ? error.message : "Couldn't create an invite link.");
    } finally {
      setInviting(false);
    }
  };

  const openScore = (film: GroupFilmView | null) => {
    if (!film) return;
    setSheetId(null);
    setScoreId(film.id);
  };

  const clearFilters = () => {
    setFilter("all");
    setQuery("");
  };

  return (
    <div className="page-inner group-page">
      <header className="group-head">
        <div>
          <p className="group-crumbs">
            <Link to="/groups">Groups</Link>
            <ChevronRight size={12} aria-hidden="true" />
            <span>{group.name}</span>
          </p>
          <p className="eyebrow">
            The watchlist <span className="dot-sep">·</span> {group.memberCount}{" "}
            {group.memberCount === 1 ? "member" : "members"}
          </p>
          <h1 className="display group-title">{group.name}</h1>
          <p className="group-desc">
            {group.description || "A group for the movies you keep between you."}
          </p>
          <div className="group-members">
            <AvatarStack people={group.members} size={24} />
            <span>
              {group.memberCount} {group.memberCount === 1 ? "member" : "members"} ·{" "}
              <strong>{stats.total}</strong> {stats.total === 1 ? "movie" : "movies"} between you
            </span>
          </div>
        </div>

        <div className="group-actions">
          <Button variant="secondary" onClick={handleInvite} disabled={inviting}>
            {inviting ? <Loader2 className="spin" size={15} /> : <Link2 size={15} />} Invite
          </Button>
          <Link to={`/search?group=${group.id}`} className={buttonClass("secondary", "md")}>
            <Plus size={15} /> Add a movie
          </Link>
          <Button onClick={() => setStartOpen(true)} disabled={action.disabled}>
            {action.label} <ArrowRight size={16} />
          </Button>
        </div>
      </header>

      <div className="group-stats">
        <div className="group-stat">
          <strong>{stats.total}</strong>
          <span>Movies</span>
        </div>
        <div className="group-stat">
          <strong>{stats.upNext}</strong>
          <span>Up next</span>
        </div>
        <div className="group-stat">
          <strong>{stats.watched}</strong>
          <span>Watched</span>
        </div>
        <div className="group-stat">
          <strong>{stats.average !== null ? stats.average.toFixed(1) : "—"}</strong>
          <span>Club average</span>
          <em>{stats.scoreCount} scores</em>
        </div>
      </div>

      <div className="group-toolbar">
        <fieldset className="group-tabs" aria-label="Filter the watchlist">
          <button
            type="button"
            className={cx("group-tab", filter === "all" && "is-active")}
            aria-pressed={filter === "all"}
            onClick={() => setFilter("all")}
          >
            All <span>{stats.total}</span>
          </button>
          <button
            type="button"
            className={cx("group-tab", filter === "up_next" && "is-active")}
            aria-pressed={filter === "up_next"}
            onClick={() => setFilter("up_next")}
          >
            Up next <span>{stats.upNext}</span>
          </button>
          <button
            type="button"
            className={cx("group-tab", filter === "watched" && "is-active")}
            aria-pressed={filter === "watched"}
            onClick={() => setFilter("watched")}
          >
            Watched <span>{stats.watched}</span>
          </button>
        </fieldset>

        <div className="search-field group-search">
          <Search size={16} aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a movie on the list"
            aria-label="Search the watchlist"
          />
          {query ? (
            <button
              type="button"
              className="search-clear"
              aria-label="Clear search"
              onClick={() => setQuery("")}
            >
              <X size={14} />
            </button>
          ) : null}
        </div>

        <label className="group-sort">
          <span>Sort</span>
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value as GroupSort)}
            aria-label="Sort the watchlist"
          >
            <option value="recent">Recently added</option>
            <option value="score">Highest score</option>
            <option value="title">Title</option>
          </select>
        </label>
      </div>

      {visible.length ? (
        <>
          <div className="watch-grid">
            {visible.map((film, index) => {
              const movie = film.movie;
              const watched = film.status === "watched";
              const average = film.clubScore;

              return (
                <article className="watch-card" key={film.id}>
                  <button
                    type="button"
                    className="watch-card-open"
                    onClick={() => setSheetId(film.id)}
                    aria-label={`About ${movie.title}, club average ${
                      average !== null ? average.toFixed(1) : "not scored yet"
                    }, ${film.scoreCount} ${film.scoreCount === 1 ? "score" : "scores"}`}
                  />
                  <div className="watch-card-poster">
                    <MoviePoster
                      src={movie.poster}
                      title={movie.title}
                      priority={index < PRIORITY_POSTER_LIMIT}
                    />
                    <span className={cx("watch-card-status", `is-${film.status}`)}>
                      {watched ? "Watched" : "Up next"}
                    </span>
                  </div>

                  <div className="watch-card-body">
                    <h2>{movie.title}</h2>
                    <p className="watch-card-meta">{movieMeta(film.movie)}</p>

                    <div className={cx("watch-score", !watched && "is-up-next")}>
                      <div className="watch-score-top">
                        <span className="watch-score-value">
                          {average !== null ? average.toFixed(1) : "—"}
                        </span>
                        <span className="watch-score-meta">
                          <Star size={11} fill="currentColor" aria-hidden="true" />{" "}
                          {film.scoreCount
                            ? `${film.scoreCount} ${film.scoreCount === 1 ? "score" : "scores"}`
                            : "No scores yet"}
                        </span>
                      </div>
                      <div
                        className={cx("watch-score-track", !film.scoreCount && "is-empty")}
                        aria-hidden="true"
                      >
                        {average !== null ? (
                          <span
                            className="watch-score-dot"
                            style={{ left: `${average * 10}%`, background: "var(--amber)" }}
                          />
                        ) : null}
                      </div>
                      <div className="watch-score-you">
                        {watched ? (
                          film.yourScore !== null ? (
                            <>
                              You <strong>{film.yourScore.toFixed(1)}</strong>
                            </>
                          ) : (
                            <span>You haven't scored it</span>
                          )
                        ) : (
                          <span>Not watched yet</span>
                        )}
                      </div>
                    </div>

                    <div
                      className={cx(
                        "watch-card-added",
                        film.source === "movie_night" && "is-winner",
                      )}
                    >
                      {film.source === "member" && film.addedBy ? (
                        <Avatar person={film.addedBy} size={16} />
                      ) : null}
                      <span>{groupFilmProvenance(film)}</span>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>

          <footer className="group-foot">
            <p>
              {stats.upNext} {stats.upNext === 1 ? "movie is" : "movies are"} waiting for the room.
            </p>
          </footer>
        </>
      ) : (
        <EmptyState
          icon={filter === "all" && !query ? <Film size={24} /> : <Search size={24} />}
          title={filter === "all" && !query ? "The shelf is empty." : "Nothing in this cut."}
          body={
            filter === "all" && !query
              ? "A watchlist starts with one movie somebody won't stop talking about. Add the first one."
              : "No movie matches this filter. Clear it and the rest of the watchlist is still there."
          }
          action={
            filter === "all" && !query ? (
              <Link to={`/search?group=${group.id}`} className={buttonClass("primary", "md")}>
                <Plus size={16} /> Add the first movie
              </Link>
            ) : (
              <Button variant="secondary" onClick={clearFilters}>
                Clear the filter
              </Button>
            )
          }
        />
      )}

      <GroupFilmSheet
        group={group}
        film={sheetFilm}
        open={Boolean(sheetFilm)}
        onOpenChange={(open) => {
          if (!open) setSheetId(null);
        }}
        onScore={() => openScore(sheetFilm)}
      />

      <GroupScoreDialog
        groupName={group.name}
        film={scoreFilm}
        open={Boolean(scoreFilm)}
        onOpenChange={(open) => {
          if (!open) setScoreId(null);
        }}
        onSave={async (score) => {
          if (!scoreFilm) return;
          await setScore.mutateAsync({
            groupId: group.id,
            filmId: scoreFilm.id,
            score,
          });
          showToast(
            scoreFilm.status === "up_next"
              ? `Your score is saved. ${scoreFilm.movie.title} moves to watched once most of the group scores it.`
              : "Your score is saved.",
          );
        }}
      />

      <StartNightDialog open={startOpen} onOpenChange={setStartOpen} initialGroupId={group.id} />
    </div>
  );
}
