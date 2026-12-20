import { Check, Eye, Loader2, Star } from "lucide-react";
import { Link } from "react-router-dom";
import { Avatar } from "../../components/Avatar";
import { Button } from "../../components/Button";
import { MovieDetailBody } from "../../components/MovieDetailBody";
import { PersonalActions } from "../../components/PersonalActions";
import type { GroupFilmView, GroupSummaryView } from "../../lib/adapters";
import { useFilmScores } from "../../lib/api-groups";
import { useMovieDetail } from "../../lib/api-movies";
import { cx } from "../../lib/cx";
import { groupFilmProvenance } from "../../lib/model/group";
import { useSession } from "../../state/Session";

export function GroupFilmSheet({
  group,
  film,
  open,
  onOpenChange,
  onScore,
}: {
  group: GroupSummaryView;
  film: GroupFilmView | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onScore: () => void;
}) {
  const { viewer } = useSession();
  const scoresQuery = useFilmScores(open ? group.id : undefined, open ? (film?.id ?? null) : null);
  const detailQuery = useMovieDetail(open ? (film?.movie.id ?? null) : null);

  if (!film) return null;

  const movie = film.movie;
  const scores = scoresQuery.scores;
  const watched = film.status === "watched";
  const otherGroups = film.alsoInGroups.filter((entry) => entry.id !== group.id);
  const viewerId = viewer ? String(viewer.id) : null;

  return (
    <MovieDetailBody
      movie={movie}
      detail={detailQuery.data ?? null}
      open={open}
      onOpenChange={onOpenChange}
      description={`Movie details for ${movie.title}, the club's scores and watchlist status.`}
      eyebrow={
        watched ? (
          <>
            <Eye size={13} aria-hidden="true" /> Watched
          </>
        ) : (
          <>
            <Check size={13} aria-hidden="true" /> Up next
          </>
        )
      }
      chip={
        film.clubScore !== null ? (
          <span className="detail-chip is-positive group-detail-score-chip">
            <Star size={11} fill="currentColor" aria-hidden="true" /> {film.clubScore.toFixed(1)}{" "}
            club score
          </span>
        ) : (
          <span className="detail-chip">Not scored yet</span>
        )
      }
      creditsPending={detailQuery.isPending}
      personalActions={
        viewer && !viewer.is_guest ? (
          <PersonalActions
            variant="panel"
            movie={{
              title: movie.title,
              movieId: movie.id,
              tmdbId: movie.tmdbId,
              mediaType: movie.mediaType,
            }}
          />
        ) : undefined
      }
      beforeStory={
        <section className="detail-section group-scores">
          <h3>The scores</h3>
          {scoresQuery.isPending ? (
            <p className="group-scores-empty">
              <Loader2 className="spin" size={14} aria-hidden="true" /> Loading scores…
            </p>
          ) : scoresQuery.isError ? (
            <p className="group-scores-empty">Couldn't load the scores. Try again in a moment.</p>
          ) : scores.length ? (
            <>
              <div className="group-score-summary">
                <strong>{film.clubScore !== null ? film.clubScore.toFixed(1) : "—"}</strong>
                <span>
                  from {film.scoreCount} {film.scoreCount === 1 ? "score" : "scores"}
                </span>
              </div>
              <ul className="group-score-list">
                {scores.map(({ person, score }) => (
                  <li key={person.id} className={cx(person.id === viewerId && "is-you")}>
                    <Avatar person={person} size={28} />
                    <span className="group-score-name">
                      {person.name}
                      {person.id === viewerId ? <em>You</em> : null}
                    </span>
                    <span className="group-score-bar" aria-hidden="true">
                      <span
                        style={{
                          transform: `scaleX(${Math.max(0.02, score / 10)})`,
                          background: person.color,
                        }}
                      />
                    </span>
                    <strong>{score.toFixed(1)}</strong>
                  </li>
                ))}
              </ul>
              {film.yourScore === null ? (
                <p className="group-scores-note">You haven't added your score yet.</p>
              ) : null}
            </>
          ) : (
            <p className="group-scores-empty">
              No one has scored this yet. Watch it, then add the club's first score.
            </p>
          )}
        </section>
      }
      afterWatch={
        <>
          <section className="detail-section">
            <h3>In the club</h3>
            <div className="detail-club">
              <div className="detail-club-head">
                <strong>{group.name}</strong>
                <span>
                  {group.memberCount} {group.memberCount === 1 ? "member" : "members"}
                </span>
              </div>
              <div className="detail-club-row">
                <span className="detail-muted">
                  {groupFilmProvenance(film, { prefixAddedBy: true })}
                </span>
                <span className="detail-chip">{watched ? "Watched" : "Up next"}</span>
              </div>
            </div>
          </section>

          <section className="detail-section">
            <h3>In your groups</h3>
            {otherGroups.length ? (
              <ul className="detail-groups">
                {otherGroups.map((entry) => (
                  <li key={entry.id}>
                    <Link
                      to={`/groups/${entry.id}`}
                      className="detail-group-link"
                      onClick={() => onOpenChange(false)}
                    >
                      <span>{entry.name}</span>
                      <em>{entry.status === "watched" ? "Watched" : "Up next"}</em>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="detail-muted">Only in this group so far.</p>
            )}
          </section>
        </>
      }
      footer={
        <>
          <Button onClick={onScore}>
            <Star size={15} />
            {watched
              ? film.yourScore === null
                ? "Add your score"
                : "Update your score"
              : "Score this movie"}
          </Button>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Close
          </Button>
        </>
      }
    />
  );
}
