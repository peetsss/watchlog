import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ROUTE_METADATA } from "../lib/page-metadata";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { LandingPage } from "./LandingPage";

const HERO_LEDE =
  "Open a room, send one link, and let the room settle tonight's movie. Everyone readies up, votes movie by movie, and lands on one pick.";

describe("LandingPage", () => {
  it("sets indexable landing metadata", () => {
    resetPageMetadata("/");
    renderWithProviders(<LandingPage />);

    expect(document.title).toBe(`${ROUTE_METADATA.landing.title} · watchlog`);
    expect(metaContent("name", "description")).toBe(ROUTE_METADATA.landing.description);
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/");
    resetPageMetadata();
  });

  it("renders the lobby-first landing with its primary routes", () => {
    renderWithProviders(<LandingPage />);

    expect(
      screen.getByRole("heading", { level: 1, name: "The lobby is open." }),
    ).toBeInTheDocument();
    expect(screen.getByText(HERO_LEDE)).toBeInTheDocument();

    const startLinks = screen.getAllByRole("link", { name: /Start a movie night/i });
    expect(startLinks).toHaveLength(2);
    for (const link of startLinks) {
      expect(link).toHaveAttribute("href", "/start");
    }
    expect(screen.getByRole("link", { name: "Start a night" })).toHaveAttribute("href", "/start");
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/auth");
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      "/auth",
    );
  });

  it("exposes the page landmarks and section anchors", () => {
    renderWithProviders(<LandingPage />);

    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute(
      "href",
      "#landing-main",
    );
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "landing-main");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();

    const landingNav = screen.getByRole("navigation", { name: "Landing" });
    expect(within(landingNav).getByRole("link", { name: "The room" })).toHaveAttribute(
      "href",
      "#the-room",
    );
    expect(within(landingNav).getByRole("link", { name: "The night" })).toHaveAttribute(
      "href",
      "#the-night",
    );
    expect(within(landingNav).getByRole("link", { name: "The log" })).toHaveAttribute(
      "href",
      "#the-log",
    );
    expect(document.querySelector("#the-room")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Built for the room." })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "The night ends. The log stays." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Start tonight's movie." })).toBeInTheDocument();
    expect(document.querySelector("#the-night")).toBeInTheDocument();
    expect(document.querySelector("#the-log")).toBeInTheDocument();
  });

  it("keeps the legal links in the footer", () => {
    renderWithProviders(<LandingPage />);

    const legal = within(screen.getByRole("contentinfo")).getByRole("navigation", {
      name: /legal and credits/i,
    });
    expect(within(legal).getByRole("link", { name: /about & credits/i })).toHaveAttribute(
      "href",
      "/about",
    );
    expect(within(legal).getByRole("link", { name: "Privacy" })).toHaveAttribute(
      "href",
      "/privacy",
    );
    expect(within(legal).getByRole("link", { name: "Terms" })).toHaveAttribute("href", "/terms");
  });

  it("runs the room preview from ready up to the pick", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LandingPage />);

    expect(
      screen.getByRole("region", { name: "Preview of a watchlog movie night" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Movie night stages" })).toBeInTheDocument();
    expect(screen.getByText("The room is filling up.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ready up" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "Start the night" }));
    expect(screen.getByText("Are you in?")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Past Lives" })).toHaveFocus();

    const iAmIn = screen.getByRole("button", { name: /I'm in/ });
    const seenIt = screen.getByRole("button", { name: /Seen it/ });
    const notForMe = screen.getByRole("button", { name: /Not for me/ });
    await user.click(iAmIn);
    expect(iAmIn).toHaveAttribute("aria-pressed", "true");
    expect(seenIt).toHaveAttribute("aria-pressed", "false");
    expect(notForMe).toHaveAttribute("aria-pressed", "false");

    await user.click(seenIt);
    expect(seenIt).toHaveAttribute("aria-pressed", "true");
    expect(iAmIn).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText(/You chose “Seen it”/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "The pick" }));
    await user.click(screen.getByRole("button", { name: "Vote" }));
    expect(screen.getByText(/You chose “Seen it”/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "The pick" }));
    expect(screen.getByText("3 movies. One stage.")).toBeInTheDocument();
    expect(screen.getByText("Pick a movie to begin.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick a movie" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "The pick" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Vote" })).toHaveAttribute("aria-pressed", "false");

    const pastLives = screen.getByRole("button", { name: "Select Past Lives" });
    const grandBudapest = screen.getByRole("button", {
      name: "Select The Grand Budapest Hotel",
    });
    await user.click(grandBudapest);
    expect(grandBudapest).toHaveAttribute("aria-pressed", "true");
    expect(pastLives).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("Lock it in when you're ready.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lock in The Grand Budapest Hotel" }));
    expect(screen.getByText("Locked in. 3 of 4 picks are in.")).toBeInTheDocument();
    for (const name of [
      "Select Past Lives",
      "Select The Grand Budapest Hotel",
      "Select Paddington 2",
    ]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }

    await user.click(screen.getByRole("button", { name: "Ready up" }));
    expect(screen.getByText("The room is filling up.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ready up" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "The pick" }));
    expect(screen.getByText("Locked in. 3 of 4 picks are in.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Select The Grand Budapest Hotel" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Roll the pick" }));
    expect(screen.getByText("Tonight's pick")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The Grand Budapest Hotel" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The Grand Budapest Hotel" })).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Ready up" }));
    await user.click(screen.getByRole("button", { name: "The pick" }));
    expect(screen.getByText("Tonight's pick")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The Grand Budapest Hotel" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Start another night" }));
    expect(screen.getByText("The room is filling up.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The room is filling up." })).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Vote" }));
    expect(
      screen.getByText("A unanimous yes puts it on the shortlist. Votes reveal together."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Vote" })).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: "The pick" }));
    expect(screen.getByText("Pick a movie to begin.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick a movie" })).toBeDisabled();
    expect(screen.queryByText("Tonight's pick")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Select The Grand Budapest Hotel" }));
    expect(screen.getByText("Lock it in when you're ready.")).toBeInTheDocument();
    expect(screen.queryByText("Tonight's pick")).not.toBeInTheDocument();
  });

  it("keeps the room controls reachable and operable from the keyboard", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LandingPage />);

    const readyTab = screen.getByRole("button", { name: "Ready up" });
    readyTab.focus();

    await user.tab();
    expect(screen.getByRole("button", { name: "Vote" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "The pick" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Start the night" })).toHaveFocus();

    await user.keyboard("{Enter}");
    expect(screen.getByText("Are you in?")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Past Lives" })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("button", { name: /I'm in/ })).toHaveFocus();
    await user.tab();
    const seenIt = screen.getByRole("button", { name: /Seen it/ });
    expect(seenIt).toHaveFocus();
    await user.keyboard(" ");
    expect(seenIt).toHaveAttribute("aria-pressed", "true");
  });

  it("opens and closes the join dialog from both triggers", async () => {
    const user = userEvent.setup();
    renderWithProviders(<LandingPage />);

    const triggers = screen.getAllByRole("button", { name: /Join with a link/ });
    expect(triggers).toHaveLength(2);

    for (const trigger of triggers) {
      await user.click(trigger);
      expect(await screen.findByRole("dialog", {}, { timeout: 3000 })).toBeInTheDocument();
      expect(screen.getByText("Join a movie night")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Close dialog" }));
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      });
    }
  });
});
