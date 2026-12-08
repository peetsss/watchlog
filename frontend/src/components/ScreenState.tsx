import { Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";

type ScreenStateProps =
  | { state: "loading"; label: string }
  | {
      state: "problem";
      icon: ReactNode;
      title: string;
      body: string;
      retry?: () => void;
      action?: ReactNode;
    };

export function ScreenState(props: ScreenStateProps) {
  if (props.state === "loading") {
    return (
      <p className="session-loading" role="status">
        <Loader2 className="spin" size={17} aria-hidden="true" />
        <span>{props.label}</span>
      </p>
    );
  }
  return (
    <EmptyState
      icon={props.icon}
      title={props.title}
      body={props.body}
      action={<ScreenAction retry={props.retry} action={props.action} />}
    />
  );
}

function ScreenAction({ retry, action }: { retry?: () => void; action?: ReactNode }) {
  if (retry && action) {
    return (
      <div className="empty-actions">
        <Button onClick={retry}>Try again</Button>
        {action}
      </div>
    );
  }
  if (retry) return <Button onClick={retry}>Try again</Button>;
  return <>{action}</>;
}
