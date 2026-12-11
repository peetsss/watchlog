import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Info, Link2, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "../lib/api";
import { useGroupList } from "../lib/api-groups";
import { createLobby, joinLobby, type PoolStrategy } from "../lib/api-lobby";
import { cx } from "../lib/cx";
import { nightAction } from "../lib/night-view";
import { invalidateNightEntry, invalidateNightStarted } from "../lib/query-policy";
import { Button } from "./Button";
import { Modal } from "./Modal";

export function StartNightDialog({
  open,
  onOpenChange,
  initialGroupId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialGroupId?: string;
}) {
  const groups = useGroupList().data ?? [];
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [mode, setMode] = useState<"group" | "open">("group");
  const [groupId, setGroupId] = useState(initialGroupId ?? "");
  const [poolStrategy, setPoolStrategy] = useState<PoolStrategy>("taste");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seededRef = useRef(false);
  const modeTouchedRef = useRef(false);
  const userPickedGroupRef = useRef(false);
  const submittingRef = useRef(false);

  useEffect(() => {
    if (!open) {
      seededRef.current = false;
      modeTouchedRef.current = false;
      userPickedGroupRef.current = false;
      setPoolStrategy("taste");
      return;
    }
    if (!seededRef.current) {
      seededRef.current = true;
      userPickedGroupRef.current = false;
      setError(null);
      setBusy(false);
      setPoolStrategy("taste");
      setMode(initialGroupId ? "group" : groups.length ? "group" : "open");
      setGroupId(
        initialGroupId && groups.some((group) => group.id === initialGroupId)
          ? initialGroupId
          : (groups[0]?.id ?? ""),
      );
      return;
    }
    setGroupId((current) => {
      if (
        !userPickedGroupRef.current &&
        initialGroupId &&
        groups.some((group) => group.id === initialGroupId)
      ) {
        return initialGroupId;
      }
      if (current && groups.some((group) => group.id === current)) return current;
      return initialGroupId && groups.some((group) => group.id === initialGroupId)
        ? initialGroupId
        : (groups[0]?.id ?? "");
    });
  }, [groups, initialGroupId, open]);

  useEffect(() => {
    if (!open || modeTouchedRef.current) return;
    setMode(initialGroupId ? "group" : groups.length ? "group" : "open");
  }, [groups, initialGroupId, open]);

  useEffect(() => {
    if (!open) return;
    invalidateNightEntry(queryClient);
  }, [open, queryClient]);

  const selectedGroup = groups.find((group) => group.id === groupId) ?? null;
  const activeLobby = mode === "group" ? (selectedGroup?.activeLobby ?? null) : null;
  const canJoinActive = Boolean(activeLobby && (activeLobby.isParticipant || activeLobby.canJoin));
  const canStart =
    !busy && (mode === "open" || (Boolean(selectedGroup) && (!activeLobby || canJoinActive)));
  const primaryLabel = nightAction(activeLobby).label;

  useEffect(() => {
    if (activeLobby && error?.startsWith("That group already has an active room.")) setError(null);
  }, [activeLobby, error]);

  const chooseMode = (nextMode: "group" | "open") => {
    modeTouchedRef.current = true;
    setMode(nextMode);
  };

  const openLobby = (uuid: string) => {
    onOpenChange(false);
    navigate(`/lobby/${uuid}`);
  };

  const handleStart = async () => {
    if (!canStart || submittingRef.current) return;
    submittingRef.current = true;
    setBusy(true);
    setError(null);
    try {
      if (activeLobby) {
        if (activeLobby.isParticipant) {
          openLobby(activeLobby.uuid);
          return;
        }
        if (activeLobby.canJoin) {
          await joinLobby(activeLobby.uuid);
          invalidateNightStarted(queryClient);
          openLobby(activeLobby.uuid);
          return;
        }
      }
      const lobby = await createLobby(
        mode === "group" ? selectedGroup?.id : undefined,
        mode === "group" ? poolStrategy : "random",
      );
      invalidateNightStarted(queryClient);
      openLobby(lobby.uuid);
    } catch (startError) {
      if (startError instanceof ApiError && startError.code === "already_active") {
        setError("That group already has an active room. Refreshing the room…");
        invalidateNightEntry(queryClient);
      } else if (startError instanceof ApiError && startError.code === "rate_limited") {
        const minutes = startError.retryAfter
          ? Math.max(1, Math.ceil(startError.retryAfter / 60))
          : null;
        setError(
          minutes
            ? `Too many room attempts. Try again in ${minutes} ${minutes === 1 ? "minute" : "minutes"}.`
            : "Too many room attempts. Try again shortly.",
        );
      } else {
        setError(
          startError instanceof ApiError
            ? startError.message
            : "Couldn't start the room. Try again.",
        );
      }
    } finally {
      submittingRef.current = false;
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
      title="Start a movie night"
      description="Pick a crew, or open the door. You can share the link once the room is up."
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button onClick={handleStart} disabled={!canStart}>
            {busy ? (
              <>
                <Loader2 className="spin" size={16} /> Starting…
              </>
            ) : (
              <>
                {primaryLabel} <ArrowRight size={16} />
              </>
            )}
          </Button>
        </>
      }
    >
      <div className="choice-label">With a group</div>
      <fieldset className="choice-list" aria-label="Choose a group">
        {groups.map((group) => {
          const selected = mode === "group" && group.id === groupId;
          return (
            <button
              key={group.id}
              type="button"
              className={cx("choice", selected && "is-selected")}
              aria-pressed={selected}
              onClick={() => {
                userPickedGroupRef.current = true;
                chooseMode("group");
                setGroupId(group.id);
              }}
            >
              <span className="choice-icon" aria-hidden="true">
                {group.name.slice(0, 2).toUpperCase()}
              </span>
              <span className="choice-copy">
                <strong>{group.name}</strong>
                <span>
                  {group.memberCount} {group.memberCount === 1 ? "member" : "members"} ·{" "}
                  {group.filmCount} {group.filmCount === 1 ? "movie" : "movies"}
                </span>
              </span>
              <span className="choice-check" aria-hidden="true">
                {selected ? <Check size={15} strokeWidth={2.6} /> : null}
              </span>
            </button>
          );
        })}
        {!groups.length ? (
          <p className="field-help">No groups yet — open the door and start with a link.</p>
        ) : null}
      </fieldset>

      {mode === "group" && selectedGroup && !activeLobby ? (
        <div className="choice-strategy">
          <div className="choice-label">How should we pick?</div>
          <fieldset className="choice-list" aria-label="How should we pick?">
            <button
              type="button"
              className={cx("choice", poolStrategy === "taste" && "is-selected")}
              aria-pressed={poolStrategy === "taste"}
              onClick={() => setPoolStrategy("taste")}
            >
              <span className="choice-copy">
                <strong>Surprise us</strong>
                <span>
                  Picks from what your group rates highly. New groups start with popular picks.
                </span>
              </span>
              <span className="choice-check" aria-hidden="true">
                {poolStrategy === "taste" ? <Check size={15} strokeWidth={2.6} /> : null}
              </span>
            </button>
            <button
              type="button"
              className={cx("choice", poolStrategy === "random" && "is-selected")}
              aria-pressed={poolStrategy === "random"}
              onClick={() => setPoolStrategy("random")}
            >
              <span className="choice-copy">
                <strong>Random</strong>
                <span>A blind shuffle from the catalogue.</span>
              </span>
              <span className="choice-check" aria-hidden="true">
                {poolStrategy === "random" ? <Check size={15} strokeWidth={2.6} /> : null}
              </span>
            </button>
          </fieldset>
        </div>
      ) : null}

      <div className="choice-divider">
        <span>or</span>
      </div>

      <button
        type="button"
        className={cx("choice choice-open", mode === "open" && "is-selected")}
        aria-pressed={mode === "open"}
        onClick={() => chooseMode("open")}
      >
        <span className="choice-icon" aria-hidden="true">
          <Link2 size={19} />
        </span>
        <span className="choice-copy">
          <strong>Open lobby</strong>
          <span>Anyone with the link can join. Not listed publicly.</span>
        </span>
        <span className="choice-check" aria-hidden="true">
          {mode === "open" ? <Check size={15} strokeWidth={2.6} /> : null}
        </span>
      </button>

      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}

      <div className="dialog-note">
        <Info size={15} aria-hidden="true" />
        <span>
          {mode === "open"
            ? "The link is the only key. The room never appears in a public list."
            : selectedGroup
              ? activeLobby
                ? `${activeLobby.playerCount} ${
                    activeLobby.playerCount === 1 ? "person is" : "people are"
                  } already in the room.`
                : `Only ${selectedGroup.name} members can join this room.`
              : "Choose a group or an open lobby to continue."}
        </span>
      </div>
    </Modal>
  );
}
