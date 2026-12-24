import type { components } from "../lib/api-types";

type Schemas = components["schemas"];
type MovieSummary = Schemas["MovieSummary"];
type MovieDetail = Schemas["MovieDetail"];
type LobbyState = Schemas["LobbyState"];
type PlayerRef = Schemas["PlayerRef"];
type BallotEntry = Schemas["BallotEntry"];
type FinalistRef = Schemas["FinalistRef"];
type WinnerRef = Schemas["WinnerRef"];
type WatchAvailability = Schemas["WatchAvailability"];
type WatchProviderRef = Schemas["WatchProviderRef"];
type HomeResponse = Schemas["HomeResponse"];
type GroupFilm = Schemas["GroupFilm"];
type GroupCard = Schemas["GroupCard"];
type MovieSearchResult = Schemas["MovieSearchResult"];
type MemberScore = Schemas["MemberScore"];
type GroupMember = Schemas["GroupMember"];
type HomeLogEntry = Schemas["HomeLogEntry"];
type PersonalEntry = Schemas["PersonalEntry"];

export function movieSummary(overrides: Partial<MovieSummary> = {}): MovieSummary {
  return {
    id: 1,
    tmdb_id: 27205,
    title: "Inception",
    media_type: "movie",
    release_date: "2010-07-15",
    runtime: 148,
    genres: "Action, Science Fiction",
    director: "Christopher Nolan",
    description: "A thief steals secrets from dreams.",
    poster_path: "https://image.tmdb.org/t/p/w500/inception.jpg",
    backdrop_path: "https://image.tmdb.org/t/p/w780/inception.jpg",
    ...overrides,
  };
}

export function movieDetail(overrides: Partial<MovieDetail> = {}): MovieDetail {
  return {
    id: 1,
    tmdb_id: 27205,
    imdb_id: "tt1375666",
    title: "Inception",
    original_title: "Inception",
    media_type: "movie",
    description: "A thief steals secrets from dreams.",
    tagline: "Your mind is the scene of the crime.",
    status: "Released",
    runtime: 148,
    release_date: "2010-07-15",
    adult: false,
    genres: "Action, Science Fiction",
    keywords: "dream, heist",
    director: "Christopher Nolan",
    writers: "Christopher Nolan",
    actors: "Leonardo DiCaprio, Joseph Gordon-Levitt",
    country: "US",
    original_language: "en",
    spoken_languages: "English",
    production_companies: "Warner Bros.",
    poster_path: "https://image.tmdb.org/t/p/w500/inception.jpg",
    backdrop_path: "https://image.tmdb.org/t/p/w780/inception.jpg",
    awards: "Won 4 Oscars.",
    revenue: 836800000,
    budget: 160000000,
    tmdb_score: 8.4,
    vote_count: 36000,
    popularity: 100,
    imdb_score: 8.8,
    rottentomato_score: "87%",
    metacritic_score: "74",
    filmweb_score: 8.2,
    imdb_url: "https://www.imdb.com/title/tt1375666/",
    rottentomato_url: null,
    metacritic_url: null,
    filmweb_url: null,
    homepage: null,
    created_at: "2024-01-01T00:00:00Z",
    updated_at: "2024-01-01T00:00:00Z",
    watch: null,
    ...overrides,
  };
}

export function watchProvider(overrides: Partial<WatchProviderRef> = {}): WatchProviderRef {
  return {
    provider_id: 8,
    name: "Netflix",
    logo_url: "https://image.tmdb.org/t/p/w92/netflix.jpg",
    priority: 1,
    ...overrides,
  };
}

export function watchAvailability(overrides: Partial<WatchAvailability> = {}): WatchAvailability {
  return {
    region: "PL",
    link: "https://www.themoviedb.org/movie/27205/watch?locale=PL",
    fetched_at: "2024-01-01T00:00:00Z",
    stale: false,
    offers: {
      flatrate: [watchProvider()],
      free: [],
      ads: [],
      rent: [],
      buy: [],
    },
    ...overrides,
  };
}

export function playerRef(overrides: Partial<PlayerRef> = {}): PlayerRef {
  return {
    id: "player-1",
    name: "Alice",
    initials: "AL",
    color: "#123456",
    is_host: true,
    is_guest: false,
    is_ready: true,
    ...overrides,
  };
}

export function ballotEntry(overrides: Partial<BallotEntry> = {}): BallotEntry {
  return {
    participant_id: "player-1",
    name: "Alice",
    choice: "interested",
    ...overrides,
  };
}

export function finalistRef(overrides: Partial<FinalistRef> = {}): FinalistRef {
  return {
    movie: movieSummary(),
    pick_count: 2,
    viewer_picked: false,
    watch: null,
    ...overrides,
  };
}

export function winnerRef(overrides: Partial<WinnerRef> = {}): WinnerRef {
  return {
    movie: movieSummary(),
    pick_count: 2,
    watch: null,
    ...overrides,
  };
}

export function lobbyState(overrides: Partial<LobbyState> = {}): LobbyState {
  return {
    uuid: "00000000-0000-4000-8000-000000000001",
    type: "group",
    status: "playing",
    version: 3,
    host_id: "player-1",
    group_uuid: "00000000-0000-4000-8000-000000000002",
    group_name: "Friday Film Club",
    created_at: "2024-01-01T00:00:00Z",
    started_at: "2024-01-01T00:01:00Z",
    finished_at: null,
    viewer_id: "player-1",
    viewer_is_host: true,
    viewer_ready: true,
    players: [playerRef()],
    player_count: 1,
    ready_count: 1,
    pool_strategy: "random",
    use_group_taste: true,
    use_member_taste: true,
    viewer_ideas: [],
    word_cloud: [],
    idea_count: 0,
    pool_size: 3,
    pool_index: 1,
    round_number: 2,
    remaining_count: 1,
    current_movie: movieSummary(),
    submitted_count: 1,
    viewer_vote: "interested",
    revealed: false,
    shortlisted: false,
    vote_tally: null,
    ballot: [ballotEntry()],
    finalists: [finalistRef()],
    picks_revealed: false,
    viewer_picks: [],
    winners: [],
    capabilities: {
      can_start: false,
      can_unready: true,
      can_advance: true,
      can_next_round: false,
      can_finalize: false,
      can_end: true,
      can_leave: true,
      can_restart: false,
      can_change_taste: false,
    },
    ...overrides,
  };
}

export function homeResponse(overrides: Partial<HomeResponse> = {}): HomeResponse {
  return {
    active_lobby: null,
    crews: { count: 0, film_count: 0, watched_count: 0 },
    featured_group: null,
    log: [],
    ...overrides,
  };
}

export function groupFilm(overrides: Partial<GroupFilm> = {}): GroupFilm {
  return {
    id: 10,
    movie: movieSummary(),
    status: "up_next",
    source: "member",
    added_at: "2024-01-01T00:00:00Z",
    added_by: { id: 1, username: "alice", initials: "AL", color: "#123456" },
    club_score: null,
    score_count: 0,
    your_score: null,
    ...overrides,
  };
}

export function groupCard(overrides: Partial<GroupCard> = {}): GroupCard {
  return {
    id: "group-1",
    name: "Friday Film Club",
    description: "Weekly picks",
    member_count: 1,
    film_count: 1,
    members: [],
    active_lobby: null,
    created_at: "2024-01-01T00:00:00Z",
    posters: [movieSummary()],
    last_watched: movieSummary(),
    ...overrides,
  };
}

export function movieSearchResult(overrides: Partial<MovieSearchResult> = {}): MovieSearchResult {
  return {
    tmdb_id: 27205,
    title: "Inception",
    year: "2010",
    poster_url: "https://image.tmdb.org/t/p/w500/inception.jpg",
    media_type: "movie",
    movie_id: 1,
    overview: "A thief steals secrets from dreams.",
    tmdb_score: 8.4,
    ...overrides,
  };
}

export function groupMember(overrides: Partial<GroupMember> = {}): GroupMember {
  return {
    id: 1,
    username: "alice",
    initials: "AL",
    color: "#123456",
    ...overrides,
  };
}

export function homeLogEntry(overrides: Partial<HomeLogEntry> = {}): HomeLogEntry {
  return {
    film_id: 10,
    group_id: "00000000-0000-4000-8000-000000000002",
    group_name: "Friday Film Club",
    movie: movieSummary(),
    watched_at: "2024-01-01T00:00:00Z",
    club_score: 8.5,
    score_count: 2,
    ...overrides,
  };
}

export function memberScore(overrides: Partial<MemberScore> = {}): MemberScore {
  return {
    user_id: 1,
    username: "alice",
    initials: "AL",
    color: "#123456",
    score: 8.5,
    ...overrides,
  };
}

export function personalEntry(overrides: Partial<PersonalEntry> = {}): PersonalEntry {
  return {
    id: 5,
    movie: movieSummary(),
    status: "want_to_watch",
    score: null,
    created_at: "2024-01-01T00:00:00Z",
    updated_at: "2024-01-02T00:00:00Z",
    ...overrides,
  };
}
