import { useState, type FormEvent } from "react";
import { ArrowRight, Info } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { parseInvite } from "../lib/invites";
import { Button } from "./Button";
import { Modal } from "./Modal";

export function JoinDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      setValue("");
      setError(null);
    }
    onOpenChange(next);
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const invite = parseInvite(value);
    if (!invite) {
      setError("Paste a watchlog invite link or a room UUID.");
      return;
    }

    setError(null);
    setValue("");
    onOpenChange(false);
    navigate(
      invite.kind === "group" ? `/join/group/${invite.token}` : `/join/${invite.id}`,
    );
  };

  return (
    <Modal
      open={open}
      onOpenChange={handleOpenChange}
      title="Join a movie night"
      description="Paste the link the host sent you. The room stays link-only."
      footer={
        <>
          <Button variant="ghost" onClick={() => handleOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="join-night-form">
            Continue <ArrowRight size={16} />
          </Button>
        </>
      }
    >
      <form id="join-night-form" onSubmit={handleSubmit} noValidate>
        <label className="field-label" htmlFor="invite-link">
          Invite link or room UUID
        </label>
        <input
          id="invite-link"
          className="text-input"
          type="text"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          placeholder="watchlog.app/join/…"
          value={value}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? "invite-error" : "invite-help"}
          onChange={(event) => {
            setValue(event.target.value);
            if (error) setError(null);
          }}
        />
        {error ? (
          <p className="field-error" id="invite-error" role="alert">
            {error}
          </p>
        ) : (
          <p className="field-help" id="invite-help">
            Room links look like <span className="mono">/join/&lt;room-uuid&gt;</span>. Group
            links use <span className="mono">/join/group/&lt;invite-token&gt;</span>.
          </p>
        )}
      </form>

      <div className="dialog-note">
        <Info size={15} aria-hidden="true" />
        <span>Open rooms are link-only. The host decides who gets the link.</span>
      </div>
    </Modal>
  );
}
