import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const vocabulary = vi.hoisted(() => ({
  current: {
    data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
  } as {
    data?: { genres: string[]; decades: string[] };
    isPending?: boolean;
    isError?: boolean;
  },
}));

const movieSearch = vi.hoisted(() => ({
  current: { data: [] as { title: string; year: string | null }[] },
}));

vi.mock("../../lib/api-movies", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api-movies")>();
  return {
    ...actual,
    useMovieSearch: () => movieSearch.current,
  };
});

vi.mock("../../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api-lobby")>();
  return {
    ...actual,
    useIdeaVocabulary: () => vocabulary.current,
  };
});

import { type LobbyIdeaKind, type LobbyView, lobbyToView } from "../../lib/adapters";
import type { LobbyIdeaInput } from "../../lib/api-lobby";
import { lobbyState, playerRef } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { WaitingRoom } from "./WaitingRoom";
import { serverKey } from "./word-cloud";

function readyLobby(overrides: Parameters<typeof lobbyState>[0] = {}) {
  return lobbyToView(
    lobbyState({
      status: "ready",
      started_at: null,
      current_movie: null,
      revealed: false,
      ballot: [],
      finalists: [],
      viewer_vote: null,
      submitted_count: 0,
      players: [playerRef({ is_ready: false })],
      ready_count: 0,
      viewer_ready: false,
      capabilities: {
        can_start: true,
        can_unready: false,
        can_advance: false,
        can_next_round: false,
        can_finalize: false,
        can_end: true,
        can_leave: false,
        can_restart: false,
        can_change_taste: true,
      },
      ...overrides,
    }),
  );
}

function roomElement(
  lobby: LobbyView,
  onUpdateIdeas: (ideas: LobbyIdeaInput[]) => Promise<string | null>,
  onTasteChange: (flags: { use_group_taste: boolean; use_member_taste: boolean }) => void = vi.fn(),
) {
  return (
    <WaitingRoom
      lobby={lobby}
      onReady={vi.fn()}
      onUnready={vi.fn()}
      onStart={vi.fn()}
      onUpdateIdeas={onUpdateIdeas}
      onTasteChange={onTasteChange}
      pendingAction={null}
    />
  );
}

function renderRoom(lobby = readyLobby(), onUpdateIdeas = vi.fn().mockResolvedValue(null)) {
  renderWithProviders(roomElement(lobby, onUpdateIdeas));
  return onUpdateIdeas;
}

function fakeServerKey(kind: string, value: string): string {
  return serverKey(kind as LobbyIdeaKind, value);
}

function StatefulRoom({
  initial,
  onUpdate,
}: {
  initial: LobbyView;
  onUpdate: (ideas: LobbyIdeaInput[]) => Promise<string | null>;
}) {
  const [lobby, setLobby] = useState(initial);
  const baseCounts = useRef(
    initial.wordCloud
      .map((word) => ({
        ...word,
        count:
          word.count -
          (initial.viewerIdeas.some((idea) => idea.normalized === word.normalized) ? 1 : 0),
      }))
      .filter((word) => word.count > 0),
  );
  const update = async (ideas: LobbyIdeaInput[]) => {
    const message = await onUpdate(ideas);
    if (message === null) {
      const cloud = new Map(baseCounts.current.map((word) => [word.normalized, { ...word }]));
      for (const idea of ideas) {
        const key = fakeServerKey(idea.kind, idea.value);
        const existing = cloud.get(key);
        if (existing) existing.count += 1;
        else cloud.set(key, { kind: idea.kind, label: idea.value, normalized: key, count: 1 });
      }
      const wordCloud = [...cloud.values()];
      setLobby({
        ...lobby,
        viewerIdeas: ideas.map((idea) => ({
          ...idea,
          normalized: fakeServerKey(idea.kind, idea.value),
        })),
        wordCloud,
        ideaCount: wordCloud.length,
      });
    }
    return message;
  };
  return roomElement(lobby, update);
}

const TITLE_LABEL = "Movie title or exact year";

function stubReducedMotion(initial: boolean) {
  let reduce = initial;
  let listener: (() => void) | null = null;
  const original = window.matchMedia;
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => {
      const list = {
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: (_event: string, callback: () => void) => {
          listener = callback;
        },
        removeEventListener: () => {},
        dispatchEvent: () => false,
      };
      Object.defineProperty(list, "matches", {
        get: () => (query.includes("prefers-reduced-motion") ? reduce : false),
      });
      return list as unknown as MediaQueryList;
    },
  });
  return {
    setReduce(value: boolean) {
      reduce = value;
      listener?.();
    },
    restore() {
      Object.defineProperty(window, "matchMedia", { writable: true, value: original });
    },
  };
}

async function expectGreyWordTabbable(name: RegExp) {
  const grey = await screen.findByRole("button", { name });
  expect(grey.tabIndex).toBe(0);
}

async function expectWordCloudStill(container: HTMLElement) {
  const positions = [...container.querySelectorAll<HTMLElement>(".word-pos")];
  if (!positions.length) throw new Error("Words not found");
  const before = positions.map((pos) => pos.style.transform);
  await new Promise((resolve) => setTimeout(resolve, 350));
  expect(positions.map((pos) => pos.style.transform)).toEqual(before);
}

describe("WaitingRoom heading order", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vocabulary.current = {
      data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
    };
    movieSearch.current = { data: [] };
  });

  it("puts the page H1 before any H2 and keeps the cloud label non-heading", () => {
    const { container } = renderWithProviders(
      roomElement(readyLobby(), vi.fn().mockResolvedValue(null)),
    );

    const h1 = screen.getByRole("heading", { level: 1, name: "What should we watch?" });
    expect(h1).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "From the room" })).not.toBeInTheDocument();
    expect(screen.getByText("From the room")).toBeInTheDocument();

    const headings = [...container.querySelectorAll("h1, h2, h3, h4, h5, h6")];
    expect(headings[0]?.tagName).toBe("H1");
    const h1Index = headings.indexOf(h1);
    const firstH2 = headings.findIndex((heading) => heading.tagName === "H2");
    if (firstH2 !== -1) expect(h1Index).toBeLessThan(firstH2);
  });
});

describe("WaitingRoom ideas", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vocabulary.current = {
      data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
    };
    movieSearch.current = { data: [] };
  });

  it("shows the room cloud, own ideas and the host hint", () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });

    const renderResult = renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));

    const { container } = renderResult;
    expect(container.querySelector(".cloud-count")?.textContent).toContain("2 ideas in the cloud");
    expect(container.querySelector(".cloud-count")?.textContent).toContain("grey to try");
    expect(screen.getByText("Top ideas lead the deck.")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Your ideas" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Everyone in the room" })).toBeInTheDocument();
    expect(screen.getByText("×3")).toBeInTheDocument();
  });

  it("adds a genre by tapping a grey word", async () => {
    vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s"] } };
    const onUpdateIdeas = renderRoom();

    await userEvent.click(
      screen.getByRole("button", { name: /Comedy, genre, not in the cloud yet/ }),
    );

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Comedy" }]),
    );
  });

  it("adopts a cloud word by tapping it", async () => {
    const lobby = readyLobby({
      word_cloud: [{ kind: "genre", label: "Horror", normalized: "genre:horror", count: 2 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", {
        name: /Horror×2, genre, suggested by 2 people\. Tap to adopt\./,
      }),
    );

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Horror" }]),
    );
  });

  it("removes own idea by tapping its cloud word again", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", {
        name: /Comedy×3, genre, suggested by 3 people, including you/,
      }),
    );

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("submits the full updated set across grey tap and title entry", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    renderWithProviders(<StatefulRoom initial={readyLobby()} onUpdate={onUpdateIdeas} />);

    await userEvent.click(
      screen.getByRole("button", { name: /Comedy, genre, not in the cloud yet/ }),
    );
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenLastCalledWith([{ kind: "genre", value: "Comedy" }]),
    );
    await screen.findByText("1 of 3 yours");

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "1990s{Enter}");
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenLastCalledWith([
        { kind: "genre", value: "Comedy" },
        { kind: "decade", value: "1990s" },
      ]),
    );
  });

  it("keeps title entry working while vocabulary is pending", async () => {
    vocabulary.current = { isPending: true };
    const onUpdateIdeas = renderRoom();

    expect(screen.getByLabelText(TITLE_LABEL)).toBeEnabled();
    expect(screen.queryByRole("button", { name: /not in the cloud yet/ })).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Heat{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("hides grey words on vocabulary error but still allows a title", async () => {
    vocabulary.current = { isError: true };
    const onUpdateIdeas = renderRoom();

    expect(screen.getByText(/Suggestions are unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /not in the cloud yet/ })).not.toBeInTheDocument();
    expect(screen.getByLabelText(TITLE_LABEL)).toBeEnabled();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Heat{Enter}");
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it.each(["2100s", "1990S"])(
    "rejects invalid decade-like text %s instead of sending a title",
    async (value) => {
      const onUpdateIdeas = renderRoom();

      await userEvent.type(screen.getByLabelText(TITLE_LABEL), `${value}{Enter}`);

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Use a decade like 1990s or an exact year like 1999.",
      );
      expect(onUpdateIdeas).not.toHaveBeenCalled();
    },
  );

  it("adds an exact year from the keyboard field", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "1999{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "decade", value: "1999" }]),
    );
  });

  it("removes one idea via its chip and keeps the rest", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(TITLE_LABEL)));
  });

  it("sizes cloud words by distinct people", () => {
    const lobby = readyLobby({
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const { container } = renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));

    const words = Array.from(container.querySelectorAll<HTMLElement>(".word"));
    const comedy = words.find((word) => word.textContent?.startsWith("Comedy"));
    const heat = words.find((word) => word.textContent?.startsWith("Heat"));
    if (!comedy || !heat) throw new Error("Cloud words not found");

    expect(Number.parseFloat(comedy.style.fontSize)).toBeGreaterThan(
      Number.parseFloat(heat.style.fontSize),
    );
  });

  it("marks only the viewer's own cloud words", () => {
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    renderRoom(lobby);

    expect(screen.getByRole("button", { name: /Comedy×3, genre/ })).toHaveClass("is-mine");
    expect(screen.getByRole("button", { name: /Heat×1, movie title/ })).not.toHaveClass("is-mine");
  });

  it("truncates long titles in the cloud but keeps full text in own list", () => {
    const longTitle = "The Lord of the Rings: The Fellowship of the Ring";
    const lobby = readyLobby({
      viewer_ideas: [
        {
          kind: "title",
          value: longTitle,
          normalized: "title:the lord of the rings: the fellowship of the ring",
        },
      ],
      word_cloud: [
        {
          kind: "title",
          label: longTitle,
          normalized: "title:the lord of the rings: the fellowship of the ring",
          count: 1,
        },
      ],
      idea_count: 1,
    });
    renderRoom(lobby);

    const cloudButton = screen.getByRole("button", {
      name: /^The Lord of the Rings: Th…×1, movie title /,
    });
    expect(cloudButton.textContent).toContain("…");
    expect(screen.getByText(longTitle)).toBeInTheDocument();
  });

  it("removes an idea chip with the keyboard", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });
    const onUpdateIdeas = renderRoom(lobby);

    const remove = screen.getByRole("button", { name: "Remove Comedy" });
    remove.focus();
    await userEvent.keyboard("{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("announces cloud changes politely", () => {
    const first = readyLobby({
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 }],
      idea_count: 1,
    });
    const { rerender } = renderWithProviders(roomElement(first, vi.fn().mockResolvedValue(null)));
    expect(screen.getByText(/The room has 1 idea/)).toBeInTheDocument();

    const second = readyLobby({
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 2 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    rerender(roomElement(second, vi.fn().mockResolvedValue(null)));

    const announcement = screen.getByText(/The room has 2 ideas/);
    expect(announcement).toBeInTheDocument();
    expect(announcement.closest('[role="status"]')).toHaveAttribute("aria-live", "polite");
  });

  it("does not drift under reduced motion and keeps grey words tabbable", async () => {
    const stub = stubReducedMotion(true);
    try {
      const lobby = readyLobby({
        word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 2 }],
        idea_count: 1,
      });
      const { container } = renderWithProviders(
        roomElement(lobby, vi.fn().mockResolvedValue(null)),
      );
      await expectGreyWordTabbable(/Horror, genre, not in the cloud yet/);
      await expectWordCloudStill(container);
    } finally {
      stub.restore();
    }
  });

  it("stops at three ideas", () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });

    renderRoom(lobby);

    expect(screen.getByLabelText(TITLE_LABEL)).toBeDisabled();
    expect(screen.getByPlaceholderText("Three ideas is the limit")).toBeInTheDocument();
  });

  it("shows the server error beside the input", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue("That genre is not in the list.");
    renderRoom(readyLobby(), onUpdateIdeas);

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Heat{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent("That genre is not in the list.");
  });

  it("explains the cap when tapping a grey word at three ideas", async () => {
    vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s"] } };
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Horror", normalized: "genre:horror" },
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", { name: /Comedy, genre, not in the cloud yet/ }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Three ideas is the limit. Remove one of yours first.",
    );
    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("marks server-keyed decade and exact-year ideas as mine and hides their grey twins", async () => {
    vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s", "2000s"] } };
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "decade", value: "1999", normalized: "year:1999" },
      ],
      word_cloud: [
        { kind: "decade", label: "1990s", normalized: "decade:1990", count: 2 },
        { kind: "decade", label: "1999", normalized: "year:1999", count: 1 },
      ],
      idea_count: 2,
    });
    const onUpdateIdeas = renderRoom(lobby);

    expect(
      screen.getByRole("button", {
        name: /1990s×2, decade or year, suggested by 2 people, including you/,
      }),
    ).toHaveClass("is-mine");
    expect(
      screen.getByRole("button", {
        name: /1999×1, decade or year, suggested by 1 person, including you/,
      }),
    ).toHaveClass("is-mine");
    expect(
      screen.queryByRole("button", { name: /1990s, decade or year, not in the cloud yet/ }),
    ).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", {
        name: /1999×1, decade or year, suggested by 1 person, including you/,
      }),
    );
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "decade", value: "1990s" }]),
    );
  });

  it("keeps overflow voted words behind the expand affordance until opened", async () => {
    const wordCloud = Array.from({ length: 13 }, (_, index) => ({
      kind: "genre" as const,
      label: `Word${String(index + 1).padStart(2, "0")}`,
      normalized: `genre:word${String(index + 1).padStart(2, "0")}`,
      count: 13 - index,
    }));
    const lobby = readyLobby({ word_cloud: wordCloud, idea_count: 13 });
    const onUpdateIdeas = renderRoom(lobby);

    expect(screen.getByRole("button", { name: "Show 1 more ideas" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Word13/ })).not.toBeInTheDocument();

    screen.getByRole("button", { name: "Show 1 more ideas" }).focus();
    await userEvent.keyboard("{Enter}");
    const overflow = await screen.findByRole("button", {
      name: /Word13, genre, 1 person\. Tap to adopt/,
    });
    await userEvent.click(overflow);

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Word13" }]),
    );
  });

  it("still toggles cloud words when vocabulary has failed", async () => {
    vocabulary.current = { isError: true };
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 2 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", { name: /Comedy×2, genre, suggested by 2 people, including you/ }),
    );

    await waitFor(() => expect(onUpdateIdeas).toHaveBeenCalledWith([]));
  });

  it("keeps focus on the word when it turns grey after removal", async () => {
    vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s"] } };
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [{ kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 }],
      idea_count: 1,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    const word = screen.getByRole("button", {
      name: /Horror×1, genre, suggested by 1 person, including you/,
    });
    await userEvent.click(word);

    const greyWord = await screen.findByRole("button", {
      name: /Horror, genre, not in the cloud yet/,
    });
    expect(document.activeElement).toBe(greyWord);
  });

  it("moves focus to the title field when the last word disappears", async () => {
    vocabulary.current = { isError: true };
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [{ kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 }],
      idea_count: 1,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    await userEvent.click(
      screen.getByRole("button", { name: /Horror×1, genre, suggested by 1 person, including you/ }),
    );

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /Horror/ })).not.toBeInTheDocument(),
    );
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText(TITLE_LABEL)));
  });

  it("keeps focus on the word while a removal is in flight and after rejection", async () => {
    vocabulary.current = { isError: true };
    let resolveUpdate: (value: string | null) => void = () => {};
    const onUpdate = vi.fn(
      () =>
        new Promise<string | null>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
      ],
      idea_count: 2,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdate} />);

    const word = screen.getByRole("button", {
      name: /Horror×1, genre, suggested by 1 person, including you/,
    });
    await userEvent.click(word);
    window.dispatchEvent(new Event("resize"));
    expect(document.activeElement).toBe(word);

    await act(async () => {
      resolveUpdate("Removing is not allowed right now.");
      await Promise.resolve();
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Removing is not allowed right now.",
    );
    expect(word).toHaveClass("is-mine");
    expect(document.activeElement).toBe(word);
  });

  it("keeps focus on the overflow button when its word survives removal", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const wordCloud = Array.from({ length: 13 }, (_, index) => ({
      kind: "genre" as const,
      label: `Word${String(index + 1).padStart(2, "0")}`,
      normalized: `genre:word${String(index + 1).padStart(2, "0")}`,
      count: index === 12 ? 2 : 13 - index,
    }));
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Word13", normalized: "genre:word13" }],
      word_cloud: wordCloud,
      idea_count: 13,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    await userEvent.click(screen.getByRole("button", { name: "Show 1 more ideas" }));
    const overflow = await screen.findByRole("button", {
      name: /Word13, genre, 2 people, yours\. Tap to remove/,
    });
    await userEvent.click(overflow);

    await waitFor(() => expect(onUpdateIdeas).toHaveBeenCalledWith([]));
    const survived = await screen.findByRole("button", {
      name: /Word13, genre, 1 person\. Tap to adopt/,
    });
    expect(document.activeElement).toBe(survived);
  });

  it("explains the cap when tapping a voted word at three ideas", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [{ kind: "genre", label: "Horror", normalized: "genre:horror", count: 2 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", { name: /Horror×2, genre, suggested by 2 people\. Tap to adopt/ }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Three ideas is the limit. Remove one of yours first.",
    );
    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("keeps grey words tabbable and still when reduced motion toggles on", async () => {
    const stub = stubReducedMotion(false);
    try {
      vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s"] } };
      const { container } = renderWithProviders(
        roomElement(readyLobby(), vi.fn().mockResolvedValue(null)),
      );
      await expectGreyWordTabbable(/Comedy, genre, not in the cloud yet/);

      act(() => {
        stub.setReduce(true);
      });
      await expectGreyWordTabbable(/Comedy, genre, not in the cloud yet/);
      await expectWordCloudStill(container);
    } finally {
      stub.restore();
    }
  });

  it("preserves the draft when the server rejects a title", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue("That title is not allowed.");
    renderRoom(readyLobby(), onUpdateIdeas);

    const input = screen.getByLabelText(TITLE_LABEL);
    await userEvent.type(input, "Heat{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent("That title is not allowed.");
    expect(input).toHaveValue("Heat");
  });

  it("clears the draft after a successful title submission", async () => {
    const onUpdateIdeas = renderRoom();
    const input = screen.getByLabelText(TITLE_LABEL);

    await userEvent.type(input, "Heat{Enter}");

    await waitFor(() => expect(onUpdateIdeas).toHaveBeenCalled());
    expect(input).toHaveValue("");
  });

  it("treats typed genre words as titles in the title field", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Comedy{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Comedy" }]),
    );
  });

  it("does not resubmit a duplicate title", async () => {
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "title", value: "Heat", normalized: "title:heat" }],
      word_cloud: [{ kind: "title", label: "Heat", normalized: "title:heat", count: 1 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Heat{Enter}");

    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("shows legend, empty note and ready pill states", () => {
    const lobby = readyLobby({
      players: [
        playerRef({ id: "p-ready", name: "Alice", is_ready: true }),
        playerRef({ id: "p-waiting", name: "Bob", is_ready: false }),
      ],
      ready_count: 1,
      viewer_ready: false,
    });
    const { container } = renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));

    expect(screen.getByText(/Tap a grey genre or decade to start the cloud/)).toBeInTheDocument();
    expect(screen.getByText("grey = tap to put forward")).toBeInTheDocument();
    expect(container.querySelectorAll(".person-check")).toHaveLength(1);
    expect(container.querySelectorAll(".waiting-dot")).toHaveLength(1);
  });

  it("moves focus to another word when the tapped word disappears", async () => {
    vocabulary.current = { isError: true };
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
      ],
      idea_count: 2,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    const comedyBefore = screen.getByRole("button", {
      name: /^Comedy×1, genre, suggested by 1 person\. Tap to adopt\.$/,
    });
    const focusSpy = vi.spyOn(comedyBefore, "focus").mockImplementationOnce(() => {});
    try {
      await userEvent.click(
        screen.getByRole("button", {
          name: /Horror×1, genre, suggested by 1 person, including you/,
        }),
      );

      const comedy = await screen.findByRole("button", {
        name: /^Comedy×1, genre, suggested by 1 person\. Tap to adopt\.$/,
      });
      await waitFor(() => expect(document.activeElement).toBe(comedy));
      expect(focusSpy.mock.calls.length).toBeGreaterThan(1);
    } finally {
      focusSpy.mockRestore();
    }
  });

  it("retries focusing the title field after chip removal at the cap", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    const input = screen.getByLabelText(TITLE_LABEL);
    const focusSpy = vi.spyOn(input, "focus").mockImplementationOnce(() => {});
    try {
      await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));
      await waitFor(() => expect(document.activeElement).toBe(input));
      expect(focusSpy.mock.calls.length).toBeGreaterThan(1);
    } finally {
      focusSpy.mockRestore();
    }
  });

  it("removes by tap when the server normalized key diverges from client computation", async () => {
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "title", value: "Heat", normalized: "title:custom-key" }],
      word_cloud: [{ kind: "title", label: "Heat", normalized: "title:custom-key", count: 1 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(
      screen.getByRole("button", {
        name: /Heat×1, movie title, suggested by 1 person, including you/,
      }),
    );

    await waitFor(() => expect(onUpdateIdeas).toHaveBeenCalledWith([]));
  });

  it("does not steal focus when the user deliberately moves it during a pending removal", async () => {
    vocabulary.current = { isError: true };
    let resolveUpdate: (value: string | null) => void = () => {};
    const onUpdate = vi.fn(
      () =>
        new Promise<string | null>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [
        { kind: "genre", label: "Aardvark", normalized: "genre:aardvark", count: 1 },
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
      ],
      idea_count: 3,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdate} />);

    await userEvent.click(
      screen.getByRole("button", { name: /Horror×1, genre, suggested by 1 person, including you/ }),
    );
    const comedy = screen.getByRole("button", {
      name: /^Comedy×1, genre, suggested by 1 person\. Tap to adopt\.$/,
    });
    await userEvent.click(comedy);
    expect(document.activeElement).toBe(comedy);

    await act(async () => {
      resolveUpdate(null);
      await Promise.resolve();
    });

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /Horror/ })).not.toBeInTheDocument(),
    );
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(document.activeElement).toBe(comedy);
  });

  it("focuses the expand button when a removed word survives in collapsed overflow", async () => {
    vocabulary.current = { isError: true };
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const fillers = Array.from({ length: 11 }, (_, index) => ({
      kind: "genre" as const,
      label: `Filler${String(index + 1).padStart(2, "0")}`,
      normalized: `genre:filler${String(index + 1).padStart(2, "0")}`,
      count: 5,
    }));
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Aardvark", normalized: "genre:aardvark" }],
      word_cloud: [
        ...fillers,
        { kind: "genre", label: "Aardvark", normalized: "genre:aardvark", count: 2 },
        { kind: "genre", label: "Zebra", normalized: "genre:zebra", count: 2 },
      ],
      idea_count: 13,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    await userEvent.click(
      screen.getByRole("button", {
        name: /Aardvark×2, genre, suggested by 2 people, including you/,
      }),
    );

    const expand = await screen.findByRole("button", { name: "Show 1 more ideas" });
    await waitFor(() => expect(document.activeElement).toBe(expand));
  });

  it("keeps focus restoration when the same own word is tapped again during removal", async () => {
    vocabulary.current = { isError: true };
    let resolveUpdate: (value: string | null) => void = () => {};
    const onUpdate = vi.fn(
      () =>
        new Promise<string | null>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
      ],
      idea_count: 2,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdate} />);

    const horror = screen.getByRole("button", {
      name: /Horror×1, genre, suggested by 1 person, including you/,
    });
    await userEvent.click(horror);
    await userEvent.click(horror);
    expect(onUpdate).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveUpdate(null);
      await Promise.resolve();
    });

    const comedy = await screen.findByRole("button", {
      name: /^Comedy×1, genre, suggested by 1 person\. Tap to adopt\.$/,
    });
    await waitFor(() => expect(document.activeElement).toBe(comedy));
  });

  it("does not fire stale pending focus after a rejected removal when the word later vanishes", async () => {
    vocabulary.current = { isError: true };
    const onUpdate = vi.fn().mockResolvedValue("Removing is not allowed right now.");
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Horror", normalized: "genre:horror" }],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "genre", label: "Horror", normalized: "genre:horror", count: 1 },
      ],
      idea_count: 2,
    });
    const { rerender } = renderWithProviders(roomElement(lobby, onUpdate));

    await userEvent.click(
      screen.getByRole("button", { name: /Horror×1, genre, suggested by 1 person, including you/ }),
    );
    expect(await screen.findByRole("alert")).toBeInTheDocument();

    const vanished = readyLobby({
      viewer_ideas: [],
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 }],
      idea_count: 1,
    });
    rerender(roomElement(vanished, onUpdate));

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /Horror/ })).not.toBeInTheDocument(),
    );
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(document.activeElement).toBe(document.body);
  });

  it("toggles the ideas panel from the dock bar", async () => {
    renderRoom();

    const toggle = screen.getByRole("button", { name: /Your ideas, 0 of 3\. Expand/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/Tap a word in the cloud, or add a title/)).toBeInTheDocument();
  });

  it("marks ready and not ready from the viewer's own player pill", async () => {
    const onReady = vi.fn();
    const onUnready = vi.fn();
    const renderPillRoom = (lobby: LobbyView) =>
      renderWithProviders(
        <WaitingRoom
          lobby={lobby}
          onReady={onReady}
          onUnready={onUnready}
          onStart={vi.fn()}
          onUpdateIdeas={vi.fn().mockResolvedValue(null)}
          onTasteChange={vi.fn()}
          pendingAction={null}
        />,
      );

    const first = renderPillRoom(readyLobby());
    await userEvent.click(
      screen.getByRole("button", { name: /Alice you, waiting. Activate to mark ready/ }),
    );
    expect(onReady).toHaveBeenCalledTimes(1);
    first.unmount();

    renderPillRoom(
      readyLobby({
        players: [playerRef({ is_ready: true })],
        ready_count: 1,
        viewer_ready: true,
      }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: /Alice you, ready. Activate to not ready/ }),
    );
    expect(onUnready).toHaveBeenCalledTimes(1);
  });

  it("adds a genre from autocomplete suggestions", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Com");
    await userEvent.click(await screen.findByRole("option", { name: /Comedy/ }));

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Comedy" }]),
    );
  });

  it("selects a suggestion with the keyboard", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Hor");
    await userEvent.keyboard("{ArrowDown}{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Horror" }]),
    );
  });

  it("wraps ArrowUp to the last suggestion", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "o");
    await screen.findByRole("option", { name: /Horror/ });
    await userEvent.keyboard("{ArrowUp}{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Science Fiction" }]),
    );
  });

  it("does not steal focus to the title field when focus moved during chip removal", async () => {
    let resolveUpdate: (message: string | null) => void = () => {};
    const onUpdateIdeas = vi.fn(
      () =>
        new Promise<string | null>((resolve) => {
          resolveUpdate = resolve;
        }),
    );
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));
    const ownPill = screen.getByRole("button", { name: /Alice you, waiting/ });
    ownPill.focus();
    expect(document.activeElement).toBe(ownPill);

    await act(async () => {
      resolveUpdate(null);
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
    });

    expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]);
    expect(document.activeElement).toBe(ownPill);
  });

  it("does not focus the title field when chip removal is rejected", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue("Server rejected that change.");
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
      word_cloud: [],
      idea_count: 0,
    });
    renderWithProviders(<StatefulRoom initial={lobby} onUpdate={onUpdateIdeas} />);

    await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Server rejected that change."),
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 60));
    });
    expect(document.activeElement).not.toBe(screen.getByLabelText(TITLE_LABEL));
  });

  it("closes suggestions on Escape without adding an idea", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Hor");
    await screen.findByRole("option", { name: /Horror/ });
    await userEvent.keyboard("{ArrowDown}{Escape}");

    expect(screen.queryByRole("listbox")).toBeNull();
    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("adds a movie title from search suggestions", async () => {
    movieSearch.current = { data: [{ title: "Inception", year: "2010" }] };
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText(TITLE_LABEL), "Incep");
    await userEvent.click(await screen.findByRole("option", { name: /Inception/ }));

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Inception" }]),
    );
  });
});

describe("WaitingRoom cloud lifecycle", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vocabulary.current = { data: { genres: ["Comedy", "Horror"], decades: ["1990s"] } };
    movieSearch.current = { data: [] };
  });

  function cloudLobby() {
    return readyLobby({
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 2 }],
      idea_count: 1,
    });
  }

  function controlledAnimationFrames() {
    let nextId = 1;
    const callbacks = new Map<number, FrameRequestCallback>();
    const pending = new Set<number>();
    const rafSpy = vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      const id = nextId++;
      callbacks.set(id, callback);
      pending.add(id);
      return id;
    });
    const cancelSpy = vi.spyOn(window, "cancelAnimationFrame").mockImplementation((id) => {
      pending.delete(id);
    });
    return {
      rafSpy,
      cancelSpy,
      pending,
      runFrame(id: number, timestamp: number) {
        const callback = callbacks.get(id);
        if (!callback) throw new Error(`No animation frame ${id}`);
        callbacks.delete(id);
        pending.delete(id);
        act(() => {
          callback(timestamp);
        });
      },
      restore() {
        rafSpy.mockRestore();
        cancelSpy.mockRestore();
      },
    };
  }

  function stubVisibility() {
    const original = Object.getOwnPropertyDescriptor(Document.prototype, "visibilityState");
    let visibility: DocumentVisibilityState = "visible";
    Object.defineProperty(Document.prototype, "visibilityState", {
      configurable: true,
      get: () => visibility,
    });
    return {
      hide() {
        visibility = "hidden";
        document.dispatchEvent(new Event("visibilitychange"));
      },
      show() {
        visibility = "visible";
        document.dispatchEvent(new Event("visibilitychange"));
      },
      restore() {
        if (original) {
          Object.defineProperty(Document.prototype, "visibilityState", original);
        } else {
          delete (Document.prototype as { visibilityState?: unknown }).visibilityState;
        }
      },
    };
  }

  function stubIntersectionObserver() {
    const original = globalThis.IntersectionObserver;
    let callback: IntersectionObserverCallback | null = null;
    let target: Element | null = null;
    let activeCount = 0;
    let disconnectCount = 0;
    class ControlledIntersectionObserver {
      readonly root = null;
      readonly rootMargin = "";
      readonly thresholds: number[] = [];
      private connected = true;
      constructor(next: IntersectionObserverCallback) {
        callback = next;
        activeCount++;
      }
      observe(element: Element) {
        target = element;
      }
      unobserve() {}
      disconnect() {
        if (!this.connected) return;
        this.connected = false;
        activeCount--;
        disconnectCount++;
      }
      takeRecords(): IntersectionObserverEntry[] {
        return [];
      }
    }
    globalThis.IntersectionObserver =
      ControlledIntersectionObserver as unknown as typeof IntersectionObserver;
    return {
      notify(isIntersecting: boolean) {
        if (!callback || !target) throw new Error("Cloud observer missing");
        callback(
          [{ isIntersecting, target } as IntersectionObserverEntry],
          {} as IntersectionObserver,
        );
      },
      activeCount: () => activeCount,
      disconnectCount: () => disconnectCount,
      restore() {
        globalThis.IntersectionObserver = original;
      },
    };
  }

  function stubResizeObserver() {
    const original = globalThis.ResizeObserver;
    const observed: Element[] = [];
    let callback: ResizeObserverCallback | null = null;
    let activeCount = 0;
    let disconnectCount = 0;
    class ControlledResizeObserver {
      private connected = true;
      constructor(next: ResizeObserverCallback) {
        callback = next;
        activeCount++;
      }
      observe(element: Element) {
        observed.push(element);
      }
      unobserve() {}
      disconnect() {
        if (!this.connected) return;
        this.connected = false;
        activeCount--;
        disconnectCount++;
      }
    }
    globalThis.ResizeObserver = ControlledResizeObserver as unknown as typeof ResizeObserver;
    return {
      observed,
      notify() {
        if (!callback) throw new Error("Resize observer missing");
        callback([], {} as ResizeObserver);
      },
      activeCount: () => activeCount,
      disconnectCount: () => disconnectCount,
      restore() {
        if (original === undefined) {
          delete (globalThis as { ResizeObserver?: unknown }).ResizeObserver;
        } else {
          globalThis.ResizeObserver = original;
        }
      },
    };
  }

  it("does not schedule the cloud animation loop while reduced motion is active", async () => {
    const stub = stubReducedMotion(true);
    const rafSpy = vi.spyOn(window, "requestAnimationFrame");
    try {
      const { container, unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await screen.findByRole("button", { name: /Comedy×2/ });
      await new Promise((resolve) => setTimeout(resolve, 120));

      expect(container.querySelectorAll(".word-pos").length).toBeGreaterThan(0);
      expect(rafSpy).not.toHaveBeenCalled();
      unmount();
      expect(rafSpy).not.toHaveBeenCalled();
    } finally {
      rafSpy.mockRestore();
      stub.restore();
    }
  });

  it("cancels a scheduled cloud frame when reduced motion turns on and on unmount", async () => {
    const stub = stubReducedMotion(false);
    let nextId = 1;
    const rafSpy = vi.spyOn(window, "requestAnimationFrame").mockImplementation(() => nextId++);
    const cancelSpy = vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {});
    try {
      const { unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() => expect(rafSpy).toHaveBeenCalledTimes(1));
      const scheduledId = rafSpy.mock.results[0]?.value;

      act(() => {
        stub.setReduce(true);
      });
      await waitFor(() => expect(cancelSpy).toHaveBeenCalledWith(scheduledId));
      const callsAfterReduce = rafSpy.mock.calls.length;
      await new Promise((resolve) => setTimeout(resolve, 80));
      expect(rafSpy.mock.calls.length).toBe(callsAfterReduce);

      act(() => {
        stub.setReduce(false);
      });
      await waitFor(() => expect(rafSpy).toHaveBeenCalledTimes(callsAfterReduce + 1));
      const rescheduledId = rafSpy.mock.results[callsAfterReduce]?.value;
      unmount();
      expect(cancelSpy).toHaveBeenCalledWith(rescheduledId);
      expect(rafSpy).toHaveBeenCalledTimes(callsAfterReduce + 1);
    } finally {
      cancelSpy.mockRestore();
      rafSpy.mockRestore();
      stub.restore();
    }
  });

  it("cancels a pending geometry frame when the animation starts so only one cloud frame remains", async () => {
    const stub = stubReducedMotion(true);
    const frames = controlledAnimationFrames();
    try {
      const { unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() => expect(document.querySelectorAll(".word-pos").length).toBeGreaterThan(0));
      expect(frames.pending.size).toBe(0);

      act(() => {
        window.dispatchEvent(new Event("scroll"));
      });
      expect(frames.pending.size).toBe(1);
      const geometryId = [...frames.pending][0];
      if (geometryId === undefined) throw new Error("Geometry frame not scheduled");

      act(() => {
        stub.setReduce(false);
      });
      expect(frames.cancelSpy).toHaveBeenCalledWith(geometryId);
      expect(frames.pending.size).toBe(1);
      expect(frames.pending.has(geometryId)).toBe(false);
      const stepId = [...frames.pending][0];
      if (stepId === undefined) throw new Error("Animation frame not scheduled");

      frames.runFrame(stepId, performance.now() + 16);
      expect(frames.pending.size).toBe(1);
      const pendingId = [...frames.pending][0];

      unmount();
      expect(frames.cancelSpy).toHaveBeenCalledWith(pendingId);
      expect(frames.pending.size).toBe(0);
    } finally {
      frames.restore();
      stub.restore();
    }
  });

  it("stops scheduling cloud frames when the cloud empties and resumes for a new idea", async () => {
    const stub = stubReducedMotion(false);
    const frames = controlledAnimationFrames();
    try {
      const { container, rerender, unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() =>
        expect(container.querySelectorAll(".word-pos").length).toBeGreaterThan(0),
      );
      await waitFor(() => expect(frames.pending.size).toBe(1));

      vocabulary.current = { data: { genres: [], decades: [] } };
      rerender(
        roomElement(readyLobby({ word_cloud: [], idea_count: 0 }), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() => expect(container.querySelectorAll(".word-pos")).toHaveLength(0));
      for (const frameId of [...frames.pending]) {
        frames.runFrame(frameId, performance.now());
      }
      const callsAfterEmpty = frames.rafSpy.mock.calls.length;
      expect(frames.pending.size).toBe(0);
      await new Promise((resolve) => setTimeout(resolve, 80));
      expect(frames.rafSpy.mock.calls.length).toBe(callsAfterEmpty);

      rerender(roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)));
      await waitFor(() => expect(frames.rafSpy.mock.calls.length).toBe(callsAfterEmpty + 1));
      const resumedId = frames.rafSpy.mock.results[callsAfterEmpty]?.value as number;
      expect(frames.pending).toEqual(new Set([resumedId]));
      unmount();
      expect(frames.pending.size).toBe(0);
    } finally {
      frames.restore();
      stub.restore();
    }
  });

  it("pauses the cloud loop while the page is hidden and resumes when visible", async () => {
    const visibility = stubVisibility();
    const frames = controlledAnimationFrames();
    try {
      const { unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() => expect(frames.rafSpy).toHaveBeenCalledTimes(1));
      const scheduledId = frames.rafSpy.mock.results[0]?.value as number;
      expect(frames.pending).toEqual(new Set([scheduledId]));

      act(() => visibility.hide());
      expect(frames.cancelSpy).toHaveBeenCalledWith(scheduledId);
      expect(frames.pending.size).toBe(0);
      frames.runFrame(scheduledId, performance.now());
      expect(frames.rafSpy).toHaveBeenCalledTimes(1);

      act(() => visibility.show());
      await waitFor(() => expect(frames.rafSpy).toHaveBeenCalledTimes(2));
      const resumedId = frames.rafSpy.mock.results[1]?.value as number;
      expect(frames.pending).toEqual(new Set([resumedId]));
      frames.runFrame(resumedId, performance.now() + 16);
      expect(frames.rafSpy).toHaveBeenCalledTimes(3);
      const nextId = frames.rafSpy.mock.results[2]?.value as number;

      unmount();
      expect(frames.cancelSpy).toHaveBeenCalledWith(nextId);
      expect(frames.pending.size).toBe(0);
      expect(frames.rafSpy).toHaveBeenCalledTimes(3);
    } finally {
      frames.restore();
      visibility.restore();
    }
  });

  it("pauses the cloud loop while the cloud is off-screen and resumes when visible", async () => {
    const observer = stubIntersectionObserver();
    const frames = controlledAnimationFrames();
    try {
      const { unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await waitFor(() => expect(frames.rafSpy).toHaveBeenCalledTimes(1));
      const scheduledId = frames.rafSpy.mock.results[0]?.value as number;

      act(() => observer.notify(false));
      expect(frames.cancelSpy).toHaveBeenCalledWith(scheduledId);
      expect(frames.pending.size).toBe(0);
      frames.runFrame(scheduledId, performance.now());
      expect(frames.rafSpy).toHaveBeenCalledTimes(1);

      act(() => observer.notify(true));
      await waitFor(() => expect(frames.rafSpy).toHaveBeenCalledTimes(2));
      const resumedId = frames.rafSpy.mock.results[1]?.value as number;
      expect(frames.pending).toEqual(new Set([resumedId]));
      frames.runFrame(resumedId, performance.now() + 16);
      expect(frames.rafSpy).toHaveBeenCalledTimes(3);

      unmount();
      expect(frames.pending.size).toBe(0);
      expect(observer.activeCount()).toBe(0);
      expect(observer.disconnectCount()).toBeGreaterThan(0);
    } finally {
      frames.restore();
      observer.restore();
    }
  });

  it("observes the cloud field and room chrome with ResizeObserver and disconnects on unmount", async () => {
    const stub = stubReducedMotion(true);
    const observer = stubResizeObserver();
    const frames = controlledAnimationFrames();
    try {
      const { container, unmount } = renderWithProviders(
        roomElement(cloudLobby(), vi.fn().mockResolvedValue(null)),
      );
      await screen.findByRole("button", { name: /Comedy×2/ });
      const field = container.querySelector(".cloud-field");
      if (!field) throw new Error("Cloud field not found");
      const header = container.querySelector(".side-head");
      if (!header) throw new Error("Waiting room header not found");
      expect(observer.observed).toContain(field);
      expect(observer.observed).toContain(header);
      expect(observer.observed.length).toBeGreaterThan(1);
      expect(observer.activeCount()).toBe(1);

      act(() => observer.notify());
      expect(frames.pending.size).toBe(1);
      const frameId = [...frames.pending][0];
      if (frameId === undefined) throw new Error("Resize frame not scheduled");
      frames.runFrame(frameId, performance.now());

      unmount();
      expect(observer.activeCount()).toBe(0);
      expect(observer.disconnectCount()).toBeGreaterThan(0);
    } finally {
      frames.restore();
      observer.restore();
      stub.restore();
    }
  });
});

describe("WaitingRoom taste switches", () => {
  const openTasteMenu = async (roomType: "group" | "open" = "group") => {
    const label = roomType === "open" ? "Taste source" : "Taste sources";
    await userEvent.click(screen.getByRole("button", { name: label }));
  };

  it("keeps taste controls behind a closed menu near the players and closes on Escape", async () => {
    renderWithProviders(roomElement(readyLobby(), vi.fn().mockResolvedValue(null)));

    const toggle = screen.getByRole("button", { name: "Taste sources" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle.closest(".players-head")).not.toBeNull();
    expect(screen.queryByRole("switch", { name: "Group taste" })).not.toBeInTheDocument();
    expect(screen.queryByText("Group taste")).not.toBeInTheDocument();

    await openTasteMenu();
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("switch", { name: "Group taste" })).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("switch", { name: "Group taste" })).not.toBeInTheDocument();
    expect(document.activeElement).toBe(toggle);

    await openTasteMenu();
    await userEvent.click(document.body);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("shows host group room switches on by default and sends the taste action", async () => {
    const onTasteChange = vi.fn();
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    const view = renderWithProviders(roomElement(readyLobby(), onUpdateIdeas, onTasteChange));

    await openTasteMenu();
    const groupTaste = screen.getByRole("switch", { name: "Group taste" });
    const memberTaste = screen.getByRole("switch", { name: "Member taste" });
    expect(groupTaste).toHaveAttribute("aria-checked", "true");
    expect(memberTaste).toHaveAttribute("aria-checked", "true");

    await userEvent.click(groupTaste);

    expect(onTasteChange).toHaveBeenCalledWith({
      use_group_taste: false,
      use_member_taste: true,
    });
    expect(groupTaste).toHaveAttribute("aria-checked", "true");

    view.rerender(
      roomElement(readyLobby({ use_group_taste: false }), onUpdateIdeas, onTasteChange),
    );
    expect(screen.getByRole("switch", { name: "Group taste" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(screen.getByRole("switch", { name: "Member taste" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("shows non-host group taste state without edit controls", async () => {
    const lobby = readyLobby({
      viewer_is_host: false,
      use_group_taste: false,
      use_member_taste: true,
      capabilities: {
        can_start: false,
        can_unready: false,
        can_advance: false,
        can_next_round: false,
        can_finalize: false,
        can_end: false,
        can_leave: true,
        can_restart: false,
        can_change_taste: false,
      },
    });

    renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));
    await openTasteMenu();

    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText("Group taste")).toBeInTheDocument();
    expect(screen.getByText("Member taste")).toBeInTheDocument();
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(screen.getByText("On")).toBeInTheDocument();
  });

  it("does not show edit controls when the host cannot change taste", async () => {
    const lobby = readyLobby({
      capabilities: {
        can_start: true,
        can_unready: false,
        can_advance: false,
        can_next_round: false,
        can_finalize: false,
        can_end: true,
        can_leave: false,
        can_restart: false,
        can_change_taste: false,
      },
    });

    renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));
    await openTasteMenu();

    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText("Group taste")).toBeInTheDocument();
  });

  it("shows host open room Players' taste switch on by default and sends the taste action", async () => {
    const onTasteChange = vi.fn();
    const view = renderWithProviders(
      roomElement(
        readyLobby({ type: "open", group_uuid: null, group_name: null }),
        vi.fn().mockResolvedValue(null),
        onTasteChange,
      ),
    );

    await openTasteMenu("open");
    const playersTaste = screen.getByRole("switch", { name: "Players' taste" });
    expect(playersTaste).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByRole("switch", { name: "Group taste" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Member taste" })).not.toBeInTheDocument();

    await userEvent.click(playersTaste);

    expect(onTasteChange).toHaveBeenCalledWith({
      use_group_taste: false,
      use_member_taste: false,
    });
    expect(playersTaste).toHaveAttribute("aria-checked", "true");

    view.rerender(
      roomElement(
        readyLobby({ type: "open", group_uuid: null, group_name: null, use_member_taste: false }),
        vi.fn().mockResolvedValue(null),
        onTasteChange,
      ),
    );
    expect(screen.getByRole("switch", { name: "Players' taste" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(screen.getByText("Off")).toBeInTheDocument();
  });

  it("shows non-host open room Players' taste state without edit controls", async () => {
    const lobby = readyLobby({
      type: "open",
      group_uuid: null,
      group_name: null,
      viewer_is_host: false,
      use_member_taste: true,
      capabilities: {
        can_start: false,
        can_unready: false,
        can_advance: false,
        can_next_round: false,
        can_finalize: false,
        can_end: false,
        can_leave: true,
        can_restart: false,
        can_change_taste: false,
      },
    });

    renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));
    await openTasteMenu("open");

    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.getByText("Players' taste")).toBeInTheDocument();
    expect(screen.getByText("On")).toBeInTheDocument();
    expect(screen.queryByText("Group taste")).not.toBeInTheDocument();
  });
});
