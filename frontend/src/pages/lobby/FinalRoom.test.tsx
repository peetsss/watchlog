import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { lobbyToView } from "../../lib/adapters";
import { finalistRef, lobbyState, watchAvailability } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { FinalRoom } from "./FinalRoom";

function renderFinal() {
  const lobby = lobbyToView(
    lobbyState({
      status: "final_round",
      finalists: [finalistRef({ watch: watchAvailability() })],
      viewer_pick: null,
      picks_revealed: false,
    }),
  );
  renderWithProviders(
    <FinalRoom
      lobby={lobby}
      send={vi.fn()}
      pendingAction={null}
      onOpenFilm={vi.fn()}
      onLeave={vi.fn()}
    />,
  );
}

describe("FinalRoom", () => {
  it("renders About before the watch row", () => {
    renderFinal();

    const about = screen.getByRole("button", { name: "About Inception" });
    const watch = screen.getByText("Where to watch").closest(".premiere-watch");

    expect(watch).not.toBeNull();
    if (!watch) throw new Error("watch row not found");
    expect(about.compareDocumentPosition(watch) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(about.parentElement).toBe(watch.parentElement);
    expect(about.parentElement).toHaveClass("premiere-actions");
    expect(screen.getByText("Netflix")).toBeInTheDocument();
  });
});
