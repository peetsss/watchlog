import { Film } from "lucide-react";
import { Component, type ReactNode } from "react";
import { ScreenState } from "./ScreenState";

type Props = {
  children: ReactNode;
  title?: string;
};

type State = {
  error: Error | null;
};

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  render() {
    if (this.state.error !== null) {
      return (
        <div className="page-inner">
          <ScreenState
            state="problem"
            icon={<Film size={24} />}
            title={this.props.title ?? "This page didn't load."}
            body={this.state.error.message || "Try again in a moment."}
            retry={() => this.setState({ error: null })}
          />
        </div>
      );
    }
    return this.props.children;
  }
}
