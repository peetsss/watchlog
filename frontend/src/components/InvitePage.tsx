import { Link2 } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { stills } from "../lib/stills";
import { tmdbImageUrl } from "../lib/tmdb-image";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";
import { PublicFooter } from "./PublicFooter";
import { PublicFrame } from "./PublicFrame";
import { ScreenState } from "./ScreenState";
import { SkipLink } from "./SkipLink";
import { Wordmark } from "./Wordmark";

export type InviteProblem = {
  title: string;
  body: string;
  retry?: () => void;
};

export type InviteAside = {
  kicker: string;
  line: string;
};

type InvitePageProps =
  | { state: "pending" }
  | { state: "invalid"; problem: InviteProblem }
  | { state: "ready"; card: ReactNode; aside: InviteAside };

export function InvitePage(props: InvitePageProps) {
  if (props.state === "pending") return <PendingInvite />;
  if (props.state === "invalid") return <InvalidInvite problem={props.problem} />;
  return <ReadyInvite card={props.card} aside={props.aside} />;
}

function PendingInvite() {
  return (
    <PublicFrame>
      <h1 className="display closed-room-title">You're invited.</h1>
      <ScreenState state="loading" label="Opening the invite…" />
    </PublicFrame>
  );
}

function InvalidInvite({ problem }: { problem: InviteProblem }) {
  const navigate = useNavigate();

  return (
    <div className="join-page">
      <SkipLink />
      <header className="join-top">
        <Wordmark />
        <Link to="/" className="text-link">
          Back home
        </Link>
      </header>
      <main className="join-main" id="main-content" tabIndex={-1}>
        <div className="join-invalid">
          <EmptyState
            icon={<Link2 size={24} />}
            title={problem.title}
            body={problem.body}
            action={
              <div className="empty-actions">
                {problem.retry ? <Button onClick={problem.retry}>Try again</Button> : null}
                <Button variant="ghost" onClick={() => navigate("/")}>
                  Back home
                </Button>
              </div>
            }
          />
        </div>
      </main>
      <PublicFooter className="join-legal" />
    </div>
  );
}

function ReadyInvite({ card, aside }: { card: ReactNode; aside: InviteAside }) {
  return (
    <div className="join-page">
      <SkipLink />
      <header className="join-top">
        <Wordmark />
        <Link to="/" className="text-link">
          Back home
        </Link>
      </header>
      <main className="join-main" id="main-content" tabIndex={-1}>
        <div className="join-layout">
          <section className="join-card">{card}</section>
          <aside className="join-visual" aria-hidden="true">
            <img
              className="join-visual-image"
              src={tmdbImageUrl(stills.pastLives.backdrop, "w1280") ?? undefined}
              alt=""
              width={1600}
              height={900}
              loading="lazy"
              decoding="async"
              fetchPriority="low"
            />
            <div className="join-visual-scrim" />
            <div className="join-visual-copy">
              <span className="section-kicker">{aside.kicker}</span>
              <p className="display">{aside.line}</p>
              <span className="join-visual-note">
                No group chat. No spreadsheet. Just the room.
              </span>
            </div>
            <div className="join-visual-poster">
              <img
                src={tmdbImageUrl(stills.pastLives.poster, "w342") ?? undefined}
                alt=""
                width={84}
                height={126}
                loading="lazy"
                decoding="async"
                fetchPriority="low"
              />
            </div>
          </aside>
        </div>
      </main>
      <PublicFooter className="join-legal" />
    </div>
  );
}
