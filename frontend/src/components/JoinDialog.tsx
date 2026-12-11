import { ArrowRight, Info } from "lucide-react";
import { type FormEvent, useState } from "react";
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
      setError("Paste the invite link you were sent.");
      return;
    }

    setError(null);
    setValue("");
    onOpenChange(false);
    navigate(invite.kind === "group" ? `/join/group/${invite.token}` : `/join/${invite.id}`);
  };

  return (
    <Modal
      open={open}
      onOpenChange={handleOpenChange}
      title="Join a movie night"
      description="Paste the invite link you were sent. The room stays link-only."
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
          Invite link
        </label>
        <input
          id="invite-link"
          className="text-input"
          type="text"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          placeholder="Paste the invite link"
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
            Room invites and group invites both work.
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
