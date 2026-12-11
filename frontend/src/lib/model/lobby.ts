export type LobbyVote = "in" | "seen" | "out";

export const VOTE_FROM_API: Record<string, LobbyVote> = {
  interested: "in",
  watched: "seen",
  not_interested: "out",
};

export const VOTE_TO_API: Record<LobbyVote, string> = {
  in: "interested",
  seen: "watched",
  out: "not_interested",
};
