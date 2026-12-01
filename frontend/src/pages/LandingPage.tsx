import { ArrowRight, Check, Clapperboard, Eye, Link2, Star, X } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Avatar } from "../components/Avatar";
import { Button, buttonClass } from "../components/Button";
import { MoviePoster } from "../components/MoviePoster";
import { PublicFooter } from "../components/PublicFooter";
import { SkipLink } from "../components/SkipLink";
import { Wordmark } from "../components/Wordmark";
import { cx } from "../lib/cx";
import { usePageTitle } from "../lib/usePageTitle";
import { FILMS, PEOPLE } from "./landing/demo";
import { RoomPreview } from "./landing/RoomPreview";
import "./landing/room.css";
import "./landing.css";

const JoinDialog = lazy(() =>
  import("../components/JoinDialog").then((module) => ({ default: module.JoinDialog })),
);

function ProofCard({
  title,
  copy,
  children,
}: {
  title: string;
  copy: string;
  children: React.ReactNode;
}) {
  return (
    <article className="landing-proof-card">
      <div className="landing-proof-visual" aria-hidden="true">
        {children}
      </div>
      <div className="landing-proof-copy">
        <h3>{title}</h3>
        <p>{copy}</p>
      </div>
    </article>
  );
}

export function LandingPage() {
  usePageTitle(
    "Movie nights",
    "A quieter place for movie people. Open a room, send one link, and let the club settle tonight's film.",
  );
  const { hash } = useLocation();
  const [joinOpen, setJoinOpen] = useState(false);

  useEffect(() => {
    if (!hash) return;
    document.getElementById(hash.slice(1))?.scrollIntoView();
  }, [hash]);

  return (
    <>
      <SkipLink targetId="landing-main" />
      <div className="landing">
        <header className="landing-top">
          <div className="landing-top-inner">
            <Wordmark />
            <nav className="landing-nav" aria-label="Landing">
              <a href="#the-room">The room</a>
              <a href="#the-night">The night</a>
              <a href="#the-log">The log</a>
            </nav>
            <div className="landing-top-actions">
              <Link to="/auth" className="landing-signin">
                Sign in
              </Link>
              <Link to="/start" className={buttonClass("primary", "sm")}>
                <Clapperboard size={15} aria-hidden="true" />
                Start a night
              </Link>
            </div>
          </div>
        </header>

        <main id="landing-main" tabIndex={-1}>
          <section className="landing-hero" id="the-room" aria-labelledby="landing-title">
            <div className="landing-copy">
              <p className="eyebrow landing-eyebrow">
                <span className="landing-room-dot" aria-hidden="true" />
                Lobby-first movie nights
              </p>
              <h1 className="display landing-title" id="landing-title">
                The lobby is <em>open</em>.
              </h1>
              <p className="lede landing-lede">
                Open a room, send one link, and let the room settle tonight's movie. Everyone
                readies up, votes movie by movie, and lands on one pick.
              </p>
              <div className="landing-actions">
                <Link to="/start" className={buttonClass("primary", "lg")}>
                  <Clapperboard size={18} aria-hidden="true" />
                  Start a movie night
                </Link>
                <Button variant="secondary" size="lg" onClick={() => setJoinOpen(true)}>
                  <Link2 size={17} aria-hidden="true" />
                  Join with a link
                </Button>
              </div>
              <div className="landing-metrics">
                <span>No account to start</span>
                <span>One link in</span>
                <span>Votes stay hidden</span>
              </div>
            </div>
            <div className="landing-room-wrap">
              <RoomPreview />
            </div>
          </section>

          <section className="landing-proof" id="the-night" aria-labelledby="landing-proof-title">
            <div className="landing-proof-head">
              <div>
                <span className="section-kicker">The night, piece by piece</span>
                <h2 className="display landing-section-title" id="landing-proof-title">
                  Built for the room.
                </h2>
              </div>
              <p className="landing-section-copy">
                Every stage is visible to everyone. No refreshing, no recap, no “what are we
                watching?” twenty messages later.
              </p>
            </div>

            <div className="landing-proof-grid">
              <ProofCard
                title="Everyone in one room"
                copy="Ready states, invites and names in one place. The host can see the room at a glance."
              >
                <div className="landing-people">
                  {PEOPLE.map((person) => (
                    <Avatar key={person.id} person={person} size={38} />
                  ))}
                </div>
                <div className="landing-readybar">
                  <span />
                </div>
                <div className="landing-scoreline">
                  <span>3 of 4 ready</span>
                  <strong>Waiting room</strong>
                </div>
              </ProofCard>

              <ProofCard
                title="One movie at a time"
                copy="Three calls per movie. Votes reveal together, so nobody follows the room."
              >
                <div className="landing-mini-reel">
                  <div className="landing-mini-poster">
                    <MoviePoster src={FILMS[0].poster} title={FILMS[0].title} />
                  </div>
                  <div className="landing-mini-votes">
                    <span className="landing-mini-vote is-on">
                      <Check size={13} aria-hidden="true" /> I'm in
                    </span>
                    <span className="landing-mini-vote">
                      <Eye size={13} aria-hidden="true" /> Seen it
                    </span>
                    <span className="landing-mini-vote">
                      <X size={13} aria-hidden="true" /> Not for me
                    </span>
                  </div>
                </div>
                <div className="landing-scoreline">
                  <span>Movie 2 of 5</span>
                  <strong>Votes hidden</strong>
                </div>
              </ProofCard>

              <ProofCard
                title="The room decides"
                copy="Unanimous yeses make the shortlist. One pick each finishes the night."
              >
                <div className="landing-mini-finalists">
                  {FILMS.map((film, index) => (
                    <span
                      key={film.id}
                      className={cx("landing-mini-finalist", index === 1 && "is-winner")}
                    >
                      <MoviePoster src={film.poster} title={film.title} />
                    </span>
                  ))}
                </div>
                <div className="landing-scoreline">
                  <span>Final round</span>
                  <strong>The room has spoken</strong>
                </div>
              </ProofCard>
            </div>
          </section>

          <section className="landing-after" id="the-log" aria-labelledby="landing-after-title">
            <div className="landing-after-grid">
              <div>
                <span className="section-kicker">After the credits</span>
                <h2 className="display landing-section-title" id="landing-after-title">
                  The night ends. The log stays.
                </h2>
                <p className="landing-section-copy">
                  Keep the crew, the watchlist and the scores in one place. Next time, the room
                  already knows what you watched — and what everyone thought of it.
                </p>
                <p className="landing-after-link">
                  <Link to="/auth" className="text-link">
                    Create an account
                    <ArrowRight size={14} aria-hidden="true" />
                  </Link>
                </p>
              </div>

              <div className="landing-log">
                <div className="landing-log-poster">
                  <MoviePoster src={FILMS[0].poster} title={FILMS[0].title} />
                </div>
                <div className="landing-log-body">
                  <span className="section-kicker">
                    Friday Film Club
                    <span className="landing-log-when"> · Last night</span>
                  </span>
                  <h3 className="display landing-log-title">{FILMS[0].title}</h3>
                  <p className="landing-log-meta">{FILMS[0].meta}</p>
                  <div className="landing-log-score">
                    <Star size={14} fill="currentColor" aria-hidden="true" />
                    <strong>8.2</strong>
                    <span>Club score · 3 scores</span>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section className="landing-cta" aria-labelledby="landing-cta-title">
            <div className="landing-cta-inner">
              <div>
                <span className="section-kicker">The room is open</span>
                <h2 className="display landing-cta-title" id="landing-cta-title">
                  Start tonight's movie.
                </h2>
                <p className="landing-cta-copy">
                  No account needed. Send the link and let the room decide.
                </p>
              </div>
              <div className="landing-cta-actions">
                <Link to="/start" className={buttonClass("primary", "lg")}>
                  <Clapperboard size={18} aria-hidden="true" />
                  Start a movie night
                </Link>
                <Button variant="secondary" size="lg" onClick={() => setJoinOpen(true)}>
                  <Link2 size={17} aria-hidden="true" />
                  Join with a link
                </Button>
              </div>
            </div>
          </section>
        </main>

        <PublicFooter className="landing-foot" />

        {joinOpen ? (
          <Suspense
            fallback={
              <span className="sr-only" role="status">
                Opening the join dialog…
              </span>
            }
          >
            <JoinDialog open onOpenChange={setJoinOpen} />
          </Suspense>
        ) : null}
      </div>
    </>
  );
}
