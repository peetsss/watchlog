import type { Ref } from "react";
import { cx } from "../lib/cx";

export type TasteSwitchFlags = {
  use_group_taste: boolean;
  use_member_taste: boolean;
};

type TasteSwitchItem = {
  key: string;
  label: string;
  checked: boolean;
  next: TasteSwitchFlags;
};

export function TasteSwitches({
  roomType = "group",
  useGroupTaste,
  useMemberTaste,
  canChange,
  disabled = false,
  onChange,
  containerRef,
}: {
  roomType?: "group" | "open";
  useGroupTaste: boolean;
  useMemberTaste: boolean;
  canChange: boolean;
  disabled?: boolean;
  onChange: (next: TasteSwitchFlags) => void;
  containerRef?: Ref<HTMLFieldSetElement>;
}) {
  const isOpen = roomType === "open";
  const title = isOpen ? "Taste source" : "Taste sources";
  const switches: TasteSwitchItem[] = isOpen
    ? [
        {
          key: "players",
          label: "Players' taste",
          checked: useMemberTaste,
          next: { use_group_taste: false, use_member_taste: !useMemberTaste },
        },
      ]
    : [
        {
          key: "group",
          label: "Group taste",
          checked: useGroupTaste,
          next: { use_group_taste: !useGroupTaste, use_member_taste: useMemberTaste },
        },
        {
          key: "member",
          label: "Member taste",
          checked: useMemberTaste,
          next: { use_group_taste: useGroupTaste, use_member_taste: !useMemberTaste },
        },
      ];

  if (!canChange) {
    return (
      <fieldset ref={containerRef} className="taste-switches is-readonly" aria-label={title}>
        <p className="taste-switches-title">{title}</p>
        <dl className="taste-switch-list">
          {switches.map((item) => (
            <div className="taste-switch-row" key={item.key}>
              <dt>{item.label}</dt>
              <dd>{item.checked ? "On" : "Off"}</dd>
            </div>
          ))}
        </dl>
      </fieldset>
    );
  }

  return (
    <fieldset ref={containerRef} className="taste-switches" aria-label={title}>
      <p className="taste-switches-title">{title}</p>
      <div className="taste-switch-list">
        {switches.map((item) => (
          <button
            key={item.key}
            type="button"
            role="switch"
            aria-checked={item.checked}
            aria-label={item.label}
            className={cx("taste-switch", item.checked && "is-on")}
            disabled={disabled}
            onClick={() => onChange(item.next)}
          >
            <span className="taste-switch-copy" aria-hidden="true">
              <span className="taste-switch-label">{item.label}</span>
              <span className="taste-switch-state">{item.checked ? "On" : "Off"}</span>
            </span>
            <span className="taste-switch-track" aria-hidden="true">
              <span className="taste-switch-thumb" />
            </span>
          </button>
        ))}
      </div>
    </fieldset>
  );
}
