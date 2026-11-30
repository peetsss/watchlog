import { describe, expect, it } from "vitest";

import {
  formatDate,
  groupFilmToView,
  homeToView,
  lobbyToView,
  movieDetailToView,
  movieSearchToView,
} from "./adapters";
import {
  ballotEntry,
  finalistRef,
  groupFilm,
  homeLogEntry,
  homeResponse,
  lobbyState,
  movieDetail,
  movieRef,
  movieSearchResult,
  movieSummary,
  playerRef,
  watchAvailability,
} from "../test/fixtures";

describe("formatDate", () => {
  it("formats a valid date", () => {
    expect(formatDate("2024-01-01T12:00:00Z")).toBe("1 Jan 2024");
  });

  it("returns an empty string for an invalid date", () => {
    expect(formatDate("not-a-date")).toBe("");
  });
});

describe("movieDetailToView", () => {
  it("maps series, split lists and watch offers", () => {
    const view = movieDetailToView(
      movieDetail({
        media_type: "series",
        writers: "Christopher Nolan, Jonathan Nolan",
        actors: "Leonardo DiCaprio, Joseph Gordon-Levitt",
        spoken_languages: null,
        original_language: "fr",
        watch: watchAvailability(),
      }),
    );

    expect(view.mediaType).toBe("series");
    expect(view.writers).toEqual(["Christopher Nolan", "Jonathan Nolan"]);
    expect(view.cast).toEqual(["Leonardo DiCaprio", "Joseph Gordon-Levitt"]);
    expect(view.language).toBe("fr");
    expect(view.watch?.offers.flatrate[0]?.name).toBe("Netflix");
    expect(Object.keys(view.watch?.offers ?? {})).toEqual([
      "flatrate",
      "free",
      "ads",
      "rent",
      "buy",
    ]);
  });

  it("keeps a missing watch availability null", () => {
    expect(movieDetailToView(movieDetail({ watch: null })).watch).toBeNull();
  });
});

describe("lobbyToView", () => {
  it.each([
    ["ready", "waiting"],
    ["playing", "playing"],
    ["final_round", "final"],
    ["finished", "winner"],
  ] as const)("maps status %s to stage %s", (status, stage) => {
    expect(lobbyToView(lobbyState({ status })).stage).toBe(stage);
  });

  it("maps votes and player ballot entries", () => {
    const view = lobbyToView(
      lobbyState({
        viewer_vote: "not_interested",
        ballot: [ballotEntry({ choice: "watched" })],
      }),
    );

    expect(view.viewerVote).toBe("out");
    expect(view.ballot[0]?.choice).toBe("seen");
    expect(view.ballot[0]?.person.name).toBe("Alice");
  });

  it("falls back to the ballot name when the participant is missing", () => {
    const view = lobbyToView(
      lobbyState({
        players: [playerRef({ id: "other" })],
        ballot: [ballotEntry({ participant_id: "missing", name: "riley" })],
      }),
    );

    expect(view.ballot[0]?.person).toMatchObject({
      id: "missing",
      name: "riley",
      short: "RI",
      color: "#8d8880",
    });
  });

  it("maps an unknown vote to null and an unknown ballot choice to out", () => {
    const view = lobbyToView(
      lobbyState({
        viewer_vote: "mystery",
        ballot: [ballotEntry({ choice: "mystery" })],
      }),
    );

    expect(view.viewerVote).toBeNull();
    expect(view.ballot[0]?.choice).toBe("out");
  });

  it("marks the current movie as shortlisted only after reveal", () => {
    const current = movieRef({ id: 7 });
    const hidden = lobbyToView(
      lobbyState({
        current_movie: current,
        finalists: [finalistRef({ movie: current })],
        revealed: false,
      }),
    );
    const revealed = lobbyToView(
      lobbyState({
        current_movie: current,
        finalists: [finalistRef({ movie: current })],
        revealed: true,
      }),
    );

    expect(hidden.shortlisted).toBe(false);
    expect(revealed.shortlisted).toBe(true);
  });

  it("detects a tie between the top two revealed pick counts", () => {
    const tied = lobbyToView(
      lobbyState({
        finalists: [
          finalistRef({ pick_count: 2 }),
          finalistRef({ pick_count: 2 }),
        ],
        picks_revealed: true,
      }),
    );
    const notTied = lobbyToView(
      lobbyState({
        finalists: [
          finalistRef({ pick_count: 2 }),
          finalistRef({ pick_count: 1 }),
        ],
        picks_revealed: true,
      }),
    );
    const noPicks = lobbyToView(
      lobbyState({
        finalists: [
          finalistRef({ pick_count: 0 }),
          finalistRef({ pick_count: 0 }),
        ],
        picks_revealed: true,
      }),
    );

    expect(tied.tie).toBe(true);
    expect(notTied.tie).toBe(false);
    expect(noPicks.tie).toBe(false);
  });

  it("maps winner watch availability and capabilities", () => {
    const view = lobbyToView(
      lobbyState({
        winner: movieRef({ title: "The Winner" }),
        winner_watch: watchAvailability(),
      }),
    );

    expect(view.winner?.title).toBe("The Winner");
    expect(view.winnerWatch?.offers.flatrate[0]?.name).toBe("Netflix");
    expect(view.capabilities).toEqual({
      canStart: false,
      canUnready: true,
      canAdvance: true,
      canNextRound: false,
      canFinalize: false,
      canEnd: true,
      canLeave: true,
      canRestart: false,
    });
  });
});

describe("homeToView", () => {
  it("handles an empty home", () => {
    const view = homeToView(homeResponse());

    expect(view.featuredGroup).toBeNull();
    expect(view.activeLobby).toBeNull();
    expect(view.log).toEqual([]);
  });

  it("maps the featured group, up next and log", () => {
    const logged = homeLogEntry();
    const view = homeToView(
      homeResponse({
        crews: { count: 1, film_count: 2, watched_count: 1 },
        featured_group: {
          id: "00000000-0000-4000-8000-000000000002",
          name: "Friday Film Club",
          description: null,
          member_count: 1,
          film_count: 2,
          members: [],
          active_lobby: null,
          up_next_count: 1,
          up_next: [movieSummary()],
          last_watched: logged,
        },
        log: [logged],
      }),
    );

    expect(view.crews).toEqual({ count: 1, filmCount: 2, watchedCount: 1 });
    expect(view.featuredGroup?.upNext[0]?.title).toBe("Inception");
    expect(view.featuredGroup?.lastWatched?.groupName).toBe("Friday Film Club");
    expect(view.log[0]?.movie.title).toBe("Inception");
  });
});

describe("movie summary media type", () => {
  it("preserves a series through group and home summaries", () => {
    const series = movieSummary({ media_type: "series", title: "Shared Series" });
    const film = groupFilmToView(groupFilm({ movie: series }));
    const home = homeToView(
      homeResponse({
        featured_group: {
          id: "00000000-0000-4000-8000-000000000002",
          name: "Friday Film Club",
          description: null,
          member_count: 1,
          film_count: 1,
          members: [],
          active_lobby: null,
          up_next_count: 1,
          up_next: [series],
          last_watched: null,
        },
      }),
    );

    expect(film.movie.mediaType).toBe("series");
    expect(home.featuredGroup?.upNext[0]?.mediaType).toBe("series");
  });

  it("preserves a series through lobby movie refs", () => {
    const series = movieRef({ media_type: "series", title: "Shared Series" });
    const view = lobbyToView(
      lobbyState({
        current_movie: series,
        finalists: [finalistRef({ movie: series })],
        winner: series,
      }),
    );

    expect(view.currentMovie?.mediaType).toBe("series");
    expect(view.finalists[0]?.movie.mediaType).toBe("series");
    expect(view.winner?.mediaType).toBe("series");
  });
});

describe("groupFilmToView", () => {
  it("defaults also_in_groups to an empty list", () => {
    expect(groupFilmToView(groupFilm()).alsoInGroups).toEqual([]);
  });

  it("maps also_in_groups", () => {
    const view = groupFilmToView(
      groupFilm({
        also_in_groups: [
          {
            id: "00000000-0000-4000-8000-000000000003",
            name: "Second Club",
            status: "watched",
          },
        ],
      }),
    );

    expect(view.alsoInGroups).toEqual([
      {
        id: "00000000-0000-4000-8000-000000000003",
        name: "Second Club",
        status: "watched",
      },
    ]);
  });
});

describe("movieSearchToView", () => {
  it("maps the search key and nullable fields", () => {
    const view = movieSearchToView(
      movieSearchResult({
        movie_id: null,
        overview: null,
        tmdb_score: null,
      }),
    );

    expect(view.key).toBe("movie:27205");
    expect(view.movieId).toBeNull();
    expect(view.overview).toBe("");
    expect(view.tmdbScore).toBeNull();
  });
});
