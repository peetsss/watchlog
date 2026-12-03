import { ArrowRight, Film, Link2, Loader2, Lock, Users } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button } from "../components/Button";
import { EmptyState } from "../components/EmptyState";
import { LegalLinks } from "../components/LegalLinks";
import { PublicFooter } from "../components/PublicFooter";
import { SkipLink } from "../components/SkipLink";
import { Wordmark } from "../components/Wordmark";
import { ApiError } from "../lib/api";
import { useGroupInvitePreview, useJoinGroupInvite } from "../lib/api-groups";
import { stills } from "../lib/stills";
import { usePageTitle } from "../lib/usePageTitle";

export function GroupJoinPage() {
  const { token } = useParams<{ token: string }>();
  const preview = useGroupInvitePreview(token);
  const joinGroup = useJoinGroupInvite();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  const group = preview.data ?? null;
  usePageTitle(
    group ? `Join ${group.name}` : "Join a group",
    "You're invited to a watchlog group. Open the link to see the crew and its watchlist.",
    { canonical: false },
  );

  if (preview.isPending) {
    return (
      <div className="closed-room">
        <SkipLink />
        <div className="closed-room-top">
          <Wordmark />
        </div>
        <main className="closed-room-main" id="main-content" tabIndex={-1}>
          <h1 className="display closed-room-title">You're invited.</h1>
          <p className="session-loading" role="status">
            <Loader2 className="spin" size={17} aria-hidden="true" />
            <span>Opening the invite…</span>
          </p>
        </main>
        <PublicFooter className="closed-room-foot" />
      </div>
    );
  }

  if (preview.isError || !group) {
    const missing = preview.error instanceof ApiError && [404, 422].includes(preview.error.status);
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
              title={missing ? "This invite has expired." : "The invite didn't load."}
              body={
                missing
                  ? "Group invites are unique to the group. Ask for a fresh link, or start a crew of your own."
                  : preview.error instanceof Error
                    ? preview.error.message
                    : "Try again in a moment."
              }
              action={
                <div className="empty-actions">
                  {!missing ? (
                    <Button onClick={() => void preview.refetch()}>Try again</Button>
                  ) : null}
                  <Button variant="ghost" onClick={() => navigate("/")}>
                    Back home
                  </Button>
                </div>
              }
            />
          </div>
        </main>
      </div>
    );
  }

  const handleJoin = async () => {
    setError(null);
    try {
      await joinGroup.mutateAsync(token as string);
      navigate(`/groups/${group.id}`, { replace: true });
    } catch (joinError) {
      setError(
        joinError instanceof ApiError ? joinError.message : "Couldn't join the group. Try again.",
      );
    }
  };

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
          <section className="join-card">
            <p className="eyebrow">You're invited</p>
            <h1 className="display join-title">A seat in {group.name}.</h1>
            <p className="lede join-lede">
              {group.description || "A group for the movies you keep between you."}
            </p>

            <div className="join-rows">
              <div className="join-row">
                <Film size={17} aria-hidden="true" />
                <span>Group</span>
                <strong>{group.name}</strong>
              </div>
              <div className="join-row">
                <Users size={17} aria-hidden="true" />
                <span>Members</span>
                <strong>
                  {group.memberCount} {group.memberCount === 1 ? "person" : "people"}
                </strong>
              </div>
              <div className="join-row">
                <Link2 size={17} aria-hidden="true" />
                <span>Watchlist</span>
                <strong>
                  {group.filmCount} {group.filmCount === 1 ? "movie" : "movies"}
                </strong>
              </div>
            </div>

            {error ? (
              <p className="field-error" role="alert">
                {error}
              </p>
            ) : null}

            <div className="join-actions">
              {group.isMember ? (
                <Button size="lg" onClick={() => navigate(`/groups/${group.id}`)}>
                  Open the group <ArrowRight size={17} />
                </Button>
              ) : (
                <Button size="lg" onClick={handleJoin} disabled={joinGroup.isPending}>
                  {joinGroup.isPending ? (
                    <>
                      <Loader2 className="spin" size={17} /> Joining…
                    </>
                  ) : (
                    <>
                      Join {group.name} <ArrowRight size={17} />
                    </>
                  )}
                </Button>
              )}
              <button type="button" className="text-button" onClick={() => navigate("/")}>
                Not tonight
              </button>
            </div>

            <p className="join-privacy">
              <Lock size={14} aria-hidden="true" />
              The link is the only key. This group never appears in a public list.
            </p>
          </section>

          <aside className="join-visual" aria-hidden="true">
            <img
              className="join-visual-image"
              src={stills.pastLives.backdrop}
              alt=""
              width={1600}
              height={900}
              loading="lazy"
              decoding="async"
            />
            <div className="join-visual-scrim" />
            <div className="join-visual-copy">
              <span className="section-kicker">The crew</span>
              <p className="display">One link. Your people. One pick.</p>
              <span className="join-visual-note">
                No group chat. No spreadsheet. Just the room.
              </span>
            </div>
            <div className="join-visual-poster">
              <img src={stills.pastLives.poster} alt="" width={84} height={126} />
            </div>
          </aside>
        </div>
      </main>
      <LegalLinks className="join-legal" />
    </div>
  );
}
