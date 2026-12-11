import type { ReactNode } from "react";

export function EmptyState({
  icon,
  title,
  body,
  action,
  titleAs: Title = "h2",
}: {
  icon: ReactNode;
  title: string;
  body: string;
  action?: ReactNode;
  titleAs?: "h1" | "h2";
}) {
  return (
    <div className="empty-state">
      <span className="empty-state-icon" aria-hidden="true">
        {icon}
      </span>
      <Title>{title}</Title>
      <p>{body}</p>
      {action ? <div className="empty-state-action">{action}</div> : null}
    </div>
  );
}
