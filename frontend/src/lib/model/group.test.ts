import { describe, expect, it } from "vitest";

import { groupCard, groupFilm, groupMember } from "../../test/fixtures";
import { groupCardToView, groupFilmProvenance, groupFilmToView, groupSummaryToView } from "./group";

describe("groupFilmToView", () => {
  it("maps the suggester to a person without a roster lookup", () => {
    const view = groupFilmToView(groupFilm());

    expect(view.source).toBe("member");
    expect(view.addedBy).toEqual({
      id: "1",
      name: "alice",
      short: "AL",
      color: "#123456",
    });
  });

  it("keeps an unknown suggester as null", () => {
    const view = groupFilmToView(groupFilm({ added_by: null }));

    expect(view.addedBy).toBeNull();
  });
});

describe("groupFilmProvenance", () => {
  it("credits a manual addition to its person", () => {
    const view = groupFilmToView(groupFilm());

    expect(groupFilmProvenance(view)).toBe("alice · 1 Jan 2024");
    expect(groupFilmProvenance(view, { prefixAddedBy: true })).toBe("Added by alice · 1 Jan 2024");
  });

  it("labels a movie-night winner without a person", () => {
    const view = groupFilmToView(groupFilm({ source: "movie_night", added_by: null }));

    expect(groupFilmProvenance(view)).toBe("Winner · 1 Jan 2024");
    expect(groupFilmProvenance(view, { prefixAddedBy: true })).toBe("Winner · 1 Jan 2024");
  });
});

describe("groupCardToView", () => {
  it("maps the card posters and last watched movie", () => {
    const view = groupCardToView(groupCard());

    expect(view.posters.map((movie) => movie.title)).toEqual(["Inception"]);
    expect(view.lastWatched?.title).toBe("Inception");
  });
});

describe("groupSummaryToView", () => {
  it("maps a member to a person without a role", () => {
    const view = groupSummaryToView({
      id: "group-1",
      name: "Friday Film Club",
      description: null,
      member_count: 1,
      film_count: 0,
      members: [groupMember()],
      active_lobby: null,
    });

    expect(view.members).toEqual([{ id: "1", name: "alice", short: "AL", color: "#123456" }]);
  });
});
