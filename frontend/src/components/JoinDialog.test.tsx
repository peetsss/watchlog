import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "../test/render";
import { JoinDialog } from "./JoinDialog";

function Harness() {
  const [open, setOpen] = useState(true);
  return <JoinDialog open={open} onOpenChange={setOpen} />;
}

function renderDialog() {
  return renderWithProviders(
    <Routes>
      <Route path="/" element={<Harness />} />
      <Route path="/join/group/:token" element={<div>group join page</div>} />
      <Route path="/join/:lobbyId" element={<div>lobby join page</div>} />
    </Routes>,
  );
}

async function submit(value: string) {
  if (value) {
    await userEvent.type(screen.getByLabelText("Invite link or room UUID"), value);
  }
  await userEvent.click(screen.getByRole("button", { name: /Continue/ }));
}

describe("JoinDialog", () => {
  it("shows an error and stays put for invalid input", async () => {
    renderDialog();

    await submit("not an invite");

    expect(
      screen.getByText("Paste a watchlog invite link or a room UUID."),
    ).toBeInTheDocument();
    expect(screen.queryByText("lobby join page")).not.toBeInTheDocument();
  });

  it("opens a group invite token", async () => {
    renderDialog();

    await submit("/join/group/opaque-token");

    expect(await screen.findByText("group join page")).toBeInTheDocument();
  });

  it("opens a lobby invite from a full URL", async () => {
    renderDialog();

    await submit("https://watchlog.app/join/00000000-0000-4000-8000-000000000001");

    expect(await screen.findByText("lobby join page")).toBeInTheDocument();
  });
});
