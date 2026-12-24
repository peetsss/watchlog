import { describe, expect, it } from "vitest";
import {
  ballotEntry,
  finalistRef,
  groupFilm,
  homeLogEntry,
  homeResponse,
  lobbyState,
  movieDetail,
  movieSearchResult,
  movieSummary,
  playerRef,
  watchAvailability,
  winnerRef,
} from "../test/fixtures";
import { groupFilmToView, lobbyToView, movieDetailToView, movieSearchToView } from "./adapters";
import { homeToView } from "./model/home";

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

  it("rewrites TMDB posters and backdrops to bounded widths", () => {
    const view = movieDetailToView(
      movieDetail({
        poster_path: "https://image.tmdb.org/t/p/w500/inception.jpg",
        backdrop_path: "https://image.tmdb.org/t/p/original/inception.jpg",
      }),
    );

    expect(view.poster).toBe("https://image.tmdb.org/t/p/w342/inception.jpg");
    expect(view.backdrop).toBe("https://image.tmdb.org/t/p/w780/inception.jpg");
  });

  it("keeps non-TMDB image paths unchanged", () => {
    const view = movieDetailToView(
      movieDetail({ poster_path: "/media/posters/past-lives.jpg", backdrop_path: null }),
    );

    expect(view.poster).toBe("/media/posters/past-lives.jpg");
    expect(view.backdrop).toBeNull();
  });

  it("rewrites search result posters to a card-sized width", () => {
    const view = movieSearchToView(
      movieSearchResult({ poster_url: "https://image.tmdb.org/t/p/original/dune.jpg" }),
    );

    expect(view.poster).toBe("https://image.tmdb.org/t/p/w342/dune.jpg");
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

  it("maps the pool strategy", () => {
    expect(lobbyToView(lobbyState({ pool_strategy: "popular" })).poolStrategy).toBe("popular");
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

  it.each([{ shortlisted: true }, { shortlisted: false }])(
    "maps reveal-derived flags from the API: $shortlisted",
    (flags) => {
      const view = lobbyToView(lobbyState(flags));

      expect(view.shortlisted).toBe(flags.shortlisted);
    },
  );

  it("does not re-derive shortlisted when the server sent false", () => {
    const current = movieSummary({ id: 7 });
    const view = lobbyToView(
      lobbyState({
        current_movie: current,
        finalists: [
          finalistRef({ movie: current, pick_count: 2 }),
          finalistRef({ movie: movieSummary({ id: 8 }), pick_count: 2 }),
        ],
        revealed: true,
        picks_revealed: true,
        shortlisted: false,
      }),
    );

    expect(view.shortlisted).toBe(false);
  });

  it("maps viewer picks and finalist pick state", () => {
    const view = lobbyToView(
      lobbyState({
        viewer_picks: [8, 7],
        finalists: [
          finalistRef({
            movie: movieSummary({ id: 8 }),
            pick_count: 2,
            viewer_picked: true,
          }),
        ],
      }),
    );

    expect(view.viewerPicks).toEqual([8, 7]);
    expect(view.finalists[0]).toMatchObject({ pickCount: 2, viewerPicked: true });
  });

  it("maps an empty winners list to an empty list", () => {
    expect(lobbyToView(lobbyState({ winners: [] })).winners).toEqual([]);
  });

  it("maps one winner with its pick count and watch availability", () => {
    const view = lobbyToView(
      lobbyState({
        winners: [
          winnerRef({
            movie: movieSummary({ id: 7, title: "The Winner" }),
            pick_count: 3,
            watch: watchAvailability(),
          }),
        ],
      }),
    );

    expect(view.winners).toHaveLength(1);
    expect(view.winners[0]).toMatchObject({
      movie: { id: 7, title: "The Winner" },
      pickCount: 3,
      watch: { region: "PL" },
    });
    expect(view.winners[0]?.watch?.offers.flatrate[0]?.name).toBe("Netflix");
  });

  it("maps many winners in order with their pick counts and watch availability", () => {
    const view = lobbyToView(
      lobbyState({
        winners: [
          winnerRef({
            movie: movieSummary({ id: 7, title: "Dune", media_type: "series" }),
            pick_count: 4,
            watch: watchAvailability(),
          }),
          winnerRef({
            movie: movieSummary({ id: 8, title: "Arrival" }),
            pick_count: 2,
            watch: null,
          }),
        ],
      }),
    );

    expect(view.winners.map((winner) => winner.movie.id)).toEqual([7, 8]);
    expect(view.winners.map((winner) => winner.movie.title)).toEqual(["Dune", "Arrival"]);
    expect(view.winners.map((winner) => winner.pickCount)).toEqual([4, 2]);
    expect(view.winners[0]?.movie.mediaType).toBe("series");
    expect(view.winners[1]?.movie.mediaType).toBe("movie");
    expect(view.winners[0]?.watch?.offers.flatrate[0]?.name).toBe("Netflix");
    expect(view.winners[1]?.watch).toBeNull();
  });

  it("maps capabilities", () => {
    const view = lobbyToView(lobbyState());

    expect(view.capabilities).toEqual({
      canStart: false,
      canUnready: true,
      canAdvance: true,
      canNextRound: false,
      canFinalize: false,
      canEnd: true,
      canLeave: true,
      canRestart: false,
      canChangeTaste: false,
    });
  });

  it("maps group and member taste switches", () => {
    const view = lobbyToView(
      lobbyState({
        use_group_taste: false,
        use_member_taste: true,
        capabilities: {
          can_start: false,
          can_unready: true,
          can_advance: true,
          can_next_round: false,
          can_finalize: false,
          can_end: true,
          can_leave: true,
          can_restart: false,
          can_change_taste: true,
        },
      }),
    );

    expect(view.useGroupTaste).toBe(false);
    expect(view.useMemberTaste).toBe(true);
    expect(view.capabilities.canChangeTaste).toBe(true);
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
    const series = movieSummary({ media_type: "series", title: "Shared Series" });
    const view = lobbyToView(
      lobbyState({
        current_movie: series,
        finalists: [finalistRef({ movie: series })],
        winners: [winnerRef({ movie: series })],
      }),
    );

    expect(view.currentMovie?.mediaType).toBe("series");
    expect(view.finalists[0]?.movie.mediaType).toBe("series");
    expect(view.winners[0]?.movie.mediaType).toBe("series");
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
