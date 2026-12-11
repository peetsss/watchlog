import type { Person } from "../../lib/person";
import { stills } from "../../lib/stills";

export type Film = {
  id: string;
  title: string;
  year: string;
  meta: string;
  poster: string;
};

export type Stage = "ready" | "vote" | "pick";
export type Vote = "in" | "seen" | "out";

export const FILMS: Film[] = [
  {
    id: "past-lives",
    title: "Past Lives",
    year: "2023",
    meta: "2023 · 105 min · Drama, Romance",
    poster: stills.pastLives.poster,
  },
  {
    id: "grand-budapest",
    title: "The Grand Budapest Hotel",
    year: "2014",
    meta: "2014 · 99 min · Comedy, Adventure",
    poster: stills.grandBudapest.poster,
  },
  {
    id: "paddington-2",
    title: "Paddington 2",
    year: "2017",
    meta: "2017 · 103 min · Family, Comedy",
    poster: stills.paddington2.poster,
  },
];

export const PEOPLE: Person[] = [
  { id: "alice", name: "Alice", short: "AL", color: "#e7b45a" },
  { id: "ben", name: "Ben", short: "BE", color: "#9bb39a" },
  { id: "cleo", name: "Cleo", short: "CL", color: "#8fa6bf" },
  { id: "dev", name: "Dev", short: "DE", color: "#d09a83" },
];
