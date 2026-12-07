import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { OverlayProvider, useOverlayOpen, useOverlayRegistration } from "./Overlay";

function Probe({ open }: { open: boolean }) {
  useOverlayRegistration(open);
  return <span>{open ? "registered" : "inactive"}</span>;
}

function Status() {
  return <span>{useOverlayOpen() ? "open" : "closed"}</span>;
}

function Harness() {
  const [first, setFirst] = useState(true);
  const [second, setSecond] = useState(true);
  return (
    <OverlayProvider>
      <Status />
      <Probe open={first} />
      <Probe open={second} />
      <button type="button" onClick={() => setFirst(false)}>
        close first
      </button>
      <button type="button" onClick={() => setSecond(false)}>
        close second
      </button>
    </OverlayProvider>
  );
}

describe("OverlayProvider", () => {
  it("tracks nested overlays and the body class", async () => {
    render(<Harness />);

    expect(screen.getByText("open")).toBeInTheDocument();
    expect(document.body).toHaveClass("has-open-overlay");

    await userEvent.click(screen.getByRole("button", { name: "close first" }));
    expect(screen.getAllByText("registered")).toHaveLength(1);
    expect(screen.getByText("open")).toBeInTheDocument();
    expect(document.body).toHaveClass("has-open-overlay");

    await userEvent.click(screen.getByRole("button", { name: "close second" }));
    expect(screen.getAllByText("inactive")).toHaveLength(2);
    expect(screen.getByText("closed")).toBeInTheDocument();
    expect(document.body).not.toHaveClass("has-open-overlay");
  });
});
