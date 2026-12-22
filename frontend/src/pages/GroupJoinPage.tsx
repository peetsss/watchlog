import { ArrowRight, Film, Link2, Loader2, Lock, Users } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button } from "../components/Button";
import { InvitePage } from "../components/InvitePage";
import { ApiError } from "../lib/api";
import { useGroupInvitePreview, useJoinGroupInvite } from "../lib/api-groups";
import { ROUTE_METADATA } from "../lib/page-metadata";
import { usePageMetadata } from "../lib/usePageMetadata";

export function GroupJoinPage() {
  const { token } = useParams<{ token: string }>();
  const preview = useGroupInvitePreview(token);
  const joinGroup = useJoinGroupInvite();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  const group = preview.data ?? null;
  usePageMetadata({
    ...ROUTE_METADATA.groupJoin,
    title: group ? `Join ${group.name}` : ROUTE_METADATA.groupJoin.title,
  });

  if (preview.isPending) return <InvitePage state="pending" />;

  if (preview.isError || !group) {
    const missing = preview.error instanceof ApiError && [404, 422].includes(preview.error.status);
    return (
      <InvitePage
        state="invalid"
        problem={{
          title: missing ? "This invite has expired." : "The invite didn't load.",
          body: missing
            ? "Group invites are unique to the group. Ask for a fresh link, or start a crew of your own."
            : preview.error instanceof Error
              ? preview.error.message
              : "Try again in a moment.",
          retry: missing ? undefined : () => void preview.refetch(),
        }}
      />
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
    <InvitePage
      state="ready"
      aside={{ kicker: "The crew", line: "One link. Your people. One pick." }}
      card={
        <>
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
        </>
      }
    />
  );
}
