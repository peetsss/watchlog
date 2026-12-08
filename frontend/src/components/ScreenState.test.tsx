import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";
import { ScreenState } from "./ScreenState";

describe("ScreenState", () => {
  it("renders a labelled loading status", () => {
    render(<ScreenState state="loading" label="Opening your home…" />);

    expect(screen.getByRole("status")).toHaveTextContent("Opening your home…");
  });

  it("renders a problem with a working retry", async () => {
    const retry = vi.fn();
    render(
      <ScreenState
        state="problem"
        icon={<span />}
        title="Home didn't load."
        body="Try again in a moment."
        retry={retry}
      />,
    );

    expect(screen.getByRole("heading", { name: "Home didn't load." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(retry).toHaveBeenCalledOnce();
  });
});

let shouldThrow = true;

function Bomb() {
  if (shouldThrow) throw new Error("Boom");
  return <div>Recovered</div>;
}

describe("ErrorBoundary", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("contains a render error and retries", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    shouldThrow = true;

    render(
      <ErrorBoundary>
        <Bomb />
      </ErrorBoundary>,
    );

    expect(screen.getByRole("heading", { name: "This page didn't load." })).toBeInTheDocument();
    expect(screen.getByText("Boom")).toBeInTheDocument();

    shouldThrow = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(screen.getByText("Recovered")).toBeInTheDocument();
  });
});
