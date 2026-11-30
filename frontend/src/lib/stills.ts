type Still = {
  id: string;
  title: string;
  poster: string;
  backdrop: string;
};

export const stills: Record<"pastLives" | "grandBudapest" | "paddington2", Still> = {
  pastLives: {
    id: "past-lives",
    title: "Past Lives",
    poster: "/media/posters/past-lives.jpg",
    backdrop: "/media/backdrops/past-lives.jpg",
  },
  grandBudapest: {
    id: "grand-budapest",
    title: "The Grand Budapest Hotel",
    poster: "/media/posters/grand-budapest.jpg",
    backdrop: "/media/backdrops/grand-budapest.jpg",
  },
  paddington2: {
    id: "paddington-2",
    title: "Paddington 2",
    poster: "/media/posters/paddington-2.jpg",
    backdrop: "/media/backdrops/paddington-2.jpg",
  },
};
