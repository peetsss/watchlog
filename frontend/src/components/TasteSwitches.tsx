import { cx } from "../lib/cx";

export type TasteSwitchFlags = {
  use_group_taste: boolean;
  use_member_taste: boolean;
};

export function TasteSwitches({
  roomType = "group",
  useGroupTaste,
  useMemberTaste,
  canChange,
  disabled = false,
  onChange,
}: {
  roomType?: "group" | "open";
  useGroupTaste: boolean;
  useMemberTaste: boolean;
  canChange: boolean;
  disabled?: boolean;
  onChange?: (next: TasteSwitchFlags) => void;
}) {
  const isOpen = roomType === "open";
  const title = isOpen ? "Taste source" : "Taste sources";

  if (!canChange) {
    return (
      <fieldset className="taste-switches is-readonly" aria-label={title}>
        <legend className="taste-switches-title">{title}</legend>
        <dl className="taste-switch-list">
          {isOpen ? (
            <div className="taste-switch-row">
              <dt>Players' taste</dt>
              <dd>{useMemberTaste ? "On" : "Off"}</dd>
            </div>
          ) : (
            <>
              <div className="taste-switch-row">
                <dt>Group taste</dt>
                <dd>{useGroupTaste ? "On" : "Off"}</dd>
              </div>
              <div className="taste-switch-row">
                <dt>Member taste</dt>
                <dd>{useMemberTaste ? "On" : "Off"}</dd>
              </div>
            </>
          )}
        </dl>
      </fieldset>
    );
  }

  return (
    <fieldset className="taste-switches" aria-label={title}>
      <legend className="taste-switches-title">{title}</legend>
      <div className="taste-switch-list">
        {isOpen ? (
          <button
            type="button"
            role="switch"
            aria-checked={useMemberTaste}
            aria-label="Players' taste"
            className={cx("taste-switch", useMemberTaste && "is-on")}
            disabled={disabled}
            onClick={() =>
              onChange?.({
                use_group_taste: false,
                use_member_taste: !useMemberTaste,
              })
            }
          >
            <span className="taste-switch-copy" aria-hidden="true">
              <span className="taste-switch-label">Players' taste</span>
              <span className="taste-switch-state">{useMemberTaste ? "On" : "Off"}</span>
            </span>
            <span className="taste-switch-track" aria-hidden="true">
              <span className="taste-switch-thumb" />
            </span>
          </button>
        ) : (
          <>
            <button
              type="button"
              role="switch"
              aria-checked={useGroupTaste}
              aria-label="Group taste"
              className={cx("taste-switch", useGroupTaste && "is-on")}
              disabled={disabled}
              onClick={() =>
                onChange?.({
                  use_group_taste: !useGroupTaste,
                  use_member_taste: useMemberTaste,
                })
              }
            >
              <span className="taste-switch-copy" aria-hidden="true">
                <span className="taste-switch-label">Group taste</span>
                <span className="taste-switch-state">{useGroupTaste ? "On" : "Off"}</span>
              </span>
              <span className="taste-switch-track" aria-hidden="true">
                <span className="taste-switch-thumb" />
              </span>
            </button>
            <button
              type="button"
              role="switch"
              aria-checked={useMemberTaste}
              aria-label="Member taste"
              className={cx("taste-switch", useMemberTaste && "is-on")}
              disabled={disabled}
              onClick={() =>
                onChange?.({
                  use_group_taste: useGroupTaste,
                  use_member_taste: !useMemberTaste,
                })
              }
            >
              <span className="taste-switch-copy" aria-hidden="true">
                <span className="taste-switch-label">Member taste</span>
                <span className="taste-switch-state">{useMemberTaste ? "On" : "Off"}</span>
              </span>
              <span className="taste-switch-track" aria-hidden="true">
                <span className="taste-switch-thumb" />
              </span>
            </button>
          </>
        )}
      </div>
    </fieldset>
  );
}
