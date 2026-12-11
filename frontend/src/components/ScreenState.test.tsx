import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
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

  it("renders an action without a retry", () => {
    render(
      <ScreenState
        state="problem"
        icon={<span />}
        title="Start with a title."
        body="Search for a movie."
        action={<a href="/groups">Back to groups</a>}
      />,
    );

    expect(screen.getByRole("link", { name: "Back to groups" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("renders a retry beside an extra action", () => {
    render(
      <ScreenState
        state="problem"
        icon={<span />}
        title="The group didn't load."
        body="Try again in a moment."
        retry={vi.fn()}
        action={<a href="/groups">Back to groups</a>}
      />,
    );

    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to groups" })).toBeInTheDocument();
  });

  it("renders no action container when there is nothing to do", () => {
    const { container } = render(
      <ScreenState
        state="problem"
        icon={<span />}
        title="Start with a title."
        body="Search for a movie."
      />,
    );

    expect(container.querySelector(".empty-state-action")).not.toBeInTheDocument();
  });
});
