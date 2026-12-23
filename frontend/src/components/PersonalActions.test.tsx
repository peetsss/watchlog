import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  entries: { current: [] as unknown[] },
  listError: { current: null as Error | null },
  listPending: { current: false },
  refetch: vi.fn(),
  setEntry: vi.fn(),
}));

vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => ({
    data: mocks.entries.current,
    isPending: mocks.listPending.current,
    isError: mocks.listError.current !== null,
    error: mocks.listError.current,
    refetch: mocks.refetch,
  }),
  useSetPersonalEntry: () => ({ mutateAsync: mocks.setEntry, isPending: false }),
  useDeletePersonalEntry: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

import { ApiError } from "../lib/api";
import { type PersonalEntryView, personalEntryToView } from "../lib/model/personal";
import { movieSummary, personalEntry } from "../test/fixtures";
import { PersonalActions } from "./PersonalActions";

const movie = {
  title: "Inception",
  movieId: 1,
  tmdbId: 27205,
  mediaType: "movie" as const,
};

function view(overrides: Parameters<typeof personalEntry>[0] = {}): PersonalEntryView {
  return personalEntryToView(personalEntry(overrides));
}

describe("PersonalActions", () => {
  beforeEach(() => {
    mocks.entries.current = [];
    mocks.listError.current = null;
    mocks.listPending.current = false;
    mocks.refetch.mockReset();
    mocks.setEntry.mockReset();
    mocks.setEntry.mockResolvedValue(undefined);
  });

  it("adds a movie to Want to watch", async () => {
    render(<PersonalActions movie={movie} />);

    const button = screen.getByRole("button", { name: "Add Inception to Want to watch" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(button);

    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
  });

  it("disables actions and shows the list error when the list query fails", async () => {
    mocks.listError.current = new Error("Your list is unavailable.");
    render(<PersonalActions movie={movie} />);

    expect(screen.getByRole("alert")).toHaveTextContent("Your list is unavailable.");
    for (const name of [
      "Add Inception to Want to watch",
      "Mark Inception as seen",
      "Score Inception",
    ]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(mocks.refetch).toHaveBeenCalledOnce();
    expect(mocks.setEntry).not.toHaveBeenCalled();
  });

  it("renders the current state as pressed and disabled", () => {
    mocks.entries.current = [view({ status: "seen" })];
    render(<PersonalActions movie={movie} />);

    const seen = screen.getByRole("button", { name: "Inception is marked seen" });
    expect(seen).toBeDisabled();
    expect(seen).toHaveAttribute("aria-pressed", "true");
  });

  it("scores a TMDB-only title through its TMDB identity", async () => {
    render(
      <PersonalActions
        variant="card"
        movie={{ title: "Remote Series", movieId: null, tmdbId: 99999, mediaType: "series" }}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Score Remote Series" }));
    fireEvent.change(screen.getByLabelText("Score for Remote Series"), {
      target: { value: "8.5" },
    });
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));

    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { tmdbId: 99999, mediaType: "series" },
        status: "watched",
        score: 8.5,
      }),
    );
    expect(screen.queryByLabelText("Score for Remote Series")).not.toBeInTheDocument();
  });

  it("edits an existing watched score", async () => {
    mocks.entries.current = [view({ status: "watched", score: 8.5 })];
    render(<PersonalActions movie={movie} />);

    expect(screen.getByRole("button", { name: "Edit score for Inception: 8.5" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Edit score for Inception/ }));
    const range = screen.getByLabelText("Score for Inception");
    expect(range).toHaveValue("8.5");
    fireEvent.change(range, { target: { value: "9.0" } });
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));

    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { movieId: 1 },
        status: "watched",
        score: 9,
      }),
    );
  });

  it("shows a mutation error when saving fails", async () => {
    mocks.setEntry.mockRejectedValue(new ApiError("Could not save.", "server_error", 500));
    render(<PersonalActions movie={movie} />);

    await userEvent.click(screen.getByRole("button", { name: "Mark Inception as seen" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not save.");
  });

  it("shows a score save error inside the editor", async () => {
    mocks.setEntry.mockRejectedValue(new ApiError("Try again.", "server_error", 500));
    render(
      <PersonalActions
        movie={{
          ...movie,
          movieId: 1,
        }}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Score Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
  });

  it("uses the TMDB identity when a search result is not local yet", () => {
    mocks.entries.current = [
      view({
        movie: movieSummary({ id: 8, tmdb_id: 99999, media_type: "series" }),
        status: "watched",
        score: 7,
      }),
    ];
    render(
      <PersonalActions
        movie={{ title: "Remote Series", movieId: null, tmdbId: 99999, mediaType: "series" }}
      />,
    );

    expect(screen.getByRole("button", { name: /Edit score for Remote Series/ })).toBeVisible();
  });

  it("adds from the list variant and notifies after a new Want add succeeds", async () => {
    const onWantAdded = vi.fn();
    render(<PersonalActions variant="list" movie={movie} onWantAdded={onWantAdded} />);

    const add = screen.getByRole("button", { name: "Add to Want to watch: Inception" });
    expect(add).toHaveClass("is-primary");
    expect(screen.getByRole("button", { name: "Mark seen: Inception" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Score Inception" })).not.toHaveClass("is-primary");
    await userEvent.click(add);

    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    expect(onWantAdded).toHaveBeenCalledOnce();
  });

  it("does not notify when adding to Want to watch fails and reports the error", async () => {
    const onWantAdded = vi.fn();
    const onActionError = vi.fn();
    mocks.setEntry.mockRejectedValue(new ApiError("Could not save.", "server_error", 500));
    render(
      <PersonalActions
        variant="list"
        movie={movie}
        onWantAdded={onWantAdded}
        onActionError={onActionError}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Add to Want to watch: Inception" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not save.");
    expect(onWantAdded).not.toHaveBeenCalled();
    expect(onActionError).toHaveBeenCalledWith("Could not save.");
    const add = screen.getByRole("button", { name: "Add to Want to watch: Inception" });
    expect(add).toHaveTextContent("Add to Want to watch");
    expect(add).toHaveAttribute("aria-disabled", "false");
  });

  it("shows the Want state with forward actions in the list variant", () => {
    mocks.entries.current = [view({ status: "want_to_watch" })];
    render(<PersonalActions variant="list" movie={movie} />);

    expect(screen.getByRole("button", { name: "In Want to watch: Inception" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(screen.getByRole("button", { name: "Mark seen: Inception" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Score Inception" })).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: "Add to Want to watch: Inception" }),
    ).not.toBeInTheDocument();
  });

  it("shows Seen as a sage status and Score as the primary action in the list variant", async () => {
    mocks.entries.current = [view({ status: "seen" })];
    render(<PersonalActions variant="list" movie={movie} />);

    const chip = screen.getByText("Seen").closest(".personal-status-chip");
    expect(chip).toHaveClass("is-seen");
    expect(
      screen.queryByRole("button", { name: "Add to Want to watch: Inception" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark seen: Inception" })).not.toBeInTheDocument();
    const score = screen.getByRole("button", { name: "Score Inception" });
    expect(score).toHaveClass("is-primary");
    await userEvent.click(score);
    expect(screen.getByLabelText("Score for Inception")).toBeInTheDocument();
  });

  it("protects a Watched entry by showing only status and Edit score in the list variant", async () => {
    mocks.entries.current = [view({ status: "watched", score: 8.5 })];
    render(<PersonalActions variant="list" movie={movie} />);

    expect(screen.getByText("Watched")).toBeInTheDocument();
    expect(screen.getByText("Watched").closest(".personal-status-chip")).toHaveClass("is-watched");
    expect(screen.getByText("8.5")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add to Want to watch: Inception" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark seen: Inception" })).not.toBeInTheDocument();
    const edit = screen.getByRole("button", { name: "Edit score for Inception: 8.5" });
    expect(edit).toHaveClass("is-primary");
    await userEvent.click(edit);
    expect(screen.getByLabelText("Score for Inception")).toHaveValue("8.5");
  });

  it("shows Adding… while pending and ignores repeat clicks", async () => {
    let resolveAdd: (() => void) | undefined;
    mocks.setEntry.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveAdd = resolve;
        }),
    );
    render(<PersonalActions variant="list" movie={movie} />);

    const add = screen.getByRole("button", { name: "Add to Want to watch: Inception" });
    await userEvent.click(add);
    await userEvent.click(add);

    expect(mocks.setEntry).toHaveBeenCalledTimes(1);
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(add).toHaveTextContent("Adding…");
    resolveAdd?.();
    await waitFor(() => expect(add).toHaveTextContent("Add to Want to watch"));
  });

  it("shows Saving… while marking a list-variant entry seen", async () => {
    let resolveSeen: (() => void) | undefined;
    mocks.setEntry.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveSeen = resolve;
        }),
    );
    render(<PersonalActions variant="list" movie={movie} />);

    await userEvent.click(screen.getByRole("button", { name: "Mark seen: Inception" }));

    const seen = screen.getByRole("button", { name: "Mark seen: Inception" });
    expect(seen).toBeDisabled();
    expect(seen).toHaveTextContent("Saving…");
    resolveSeen?.();
    await waitFor(() => expect(seen).toHaveTextContent("Mark seen"));
  });

  it("does not notify the Want-added callback for Seen actions", async () => {
    const onWantAdded = vi.fn();
    render(<PersonalActions variant="list" movie={movie} onWantAdded={onWantAdded} />);

    await userEvent.click(screen.getByRole("button", { name: "Mark seen: Inception" }));
    expect(mocks.setEntry).toHaveBeenLastCalledWith({
      target: { movieId: 1 },
      status: "seen",
    });
    expect(onWantAdded).not.toHaveBeenCalled();
  });

  it("does not notify the Want-added callback when saving a score", async () => {
    const onWantAdded = vi.fn();
    render(<PersonalActions variant="list" movie={movie} onWantAdded={onWantAdded} />);

    await userEvent.click(screen.getByRole("button", { name: "Score Inception" }));
    await userEvent.click(screen.getByRole("button", { name: "Save score" }));

    await waitFor(() =>
      expect(mocks.setEntry).toHaveBeenCalledWith({
        target: { movieId: 1 },
        status: "watched",
        score: 8,
      }),
    );
    expect(onWantAdded).not.toHaveBeenCalled();
  });

  it("notifies when a Seen entry moves to Want to watch on a group/panel action", async () => {
    const onWantAdded = vi.fn();
    mocks.entries.current = [view({ status: "seen" })];
    render(<PersonalActions variant="panel" movie={movie} onWantAdded={onWantAdded} />);

    await userEvent.click(screen.getByRole("button", { name: "Move Inception to Want to watch" }));

    expect(mocks.setEntry).toHaveBeenCalledWith({
      target: { movieId: 1 },
      status: "want_to_watch",
    });
    expect(onWantAdded).toHaveBeenCalledOnce();
  });

  it("labels destructive Seen and move actions explicitly for watched entries", () => {
    mocks.entries.current = [view({ status: "watched", score: 8.5 })];
    render(<PersonalActions variant="panel" movie={movie} />);

    expect(
      screen.getByRole("button", { name: "Clear score for Inception and mark seen" }),
    ).toHaveTextContent("Clear score");
    expect(
      screen.getByRole("button", { name: "Move Inception to Want to watch" }),
    ).toHaveTextContent("Want to watch");
  });

  it("suppresses the list query error when the page handles it", () => {
    mocks.listError.current = new Error("Your list is unavailable.");
    render(<PersonalActions variant="list" movie={movie} suppressListError />);

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add to Want to watch: Inception" })).toBeDisabled();
  });
});
