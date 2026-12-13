import { describe, expect, it } from "vitest";
import {
  type CloudWord,
  centralBounds,
  clampToBounds,
  displayLabel,
  edgeSpawn,
  fontSizeFor,
  greyExited,
  greyTargetFor,
  separatePair,
  serverKey,
  spawnPosition,
  topNFor,
} from "./word-cloud";

describe("serverKey", () => {
  it("mirrors server normalization for genres, decades, years and titles", () => {
    expect(serverKey("genre", "Comedy")).toBe("genre:comedy");
    expect(serverKey("decade", "1990s")).toBe("decade:1990");
    expect(serverKey("decade", "90s")).toBe("decade:1990");
    expect(serverKey("decade", "2000s")).toBe("decade:2000");
    expect(serverKey("decade", "1999")).toBe("year:1999");
    expect(serverKey("title", "  The   Matrix ")).toBe("title:the matrix");
    expect(serverKey("title", "Straße")).toBe("title:strasse");
    expect(serverKey("title", "ΟΔΟΣ")).toBe("title:οδοσ");
    expect(serverKey("title", "µ")).toBe("title:μ");
    expect(serverKey("title", "ϑϕ")).toBe("title:θφ");
    expect(serverKey("title", "ϰϱϵ")).toBe("title:κρε");
    expect(serverKey("title", "ﬀ")).toBe("title:ff");
    expect(serverKey("title", "ﬁ")).toBe("title:fi");
    expect(serverKey("title", "ﬂ")).toBe("title:fl");
    expect(serverKey("title", "ﬃ")).toBe("title:ffi");
    expect(serverKey("title", "ﬄ")).toBe("title:ffl");
    expect(serverKey("title", "ﬅ")).toBe("title:st");
    expect(serverKey("title", "ﬆ")).toBe("title:st");
    expect(serverKey("title", "ſ")).toBe("title:s");
  });
});

describe("greyExited", () => {
  const outsideLeft = { x: -100, y: 100, w: 80, h: 40 };

  it("does not exit a word that has not been inside yet (edge spawn)", () => {
    expect(greyExited(outsideLeft, 390, 844, false)).toBe(false);
  });

  it("exits a word that was inside and has fully left", () => {
    expect(greyExited(outsideLeft, 390, 844, true)).toBe(true);
    expect(greyExited({ x: 400, y: 100, w: 80, h: 40 }, 390, 844, true)).toBe(true);
    expect(greyExited({ x: 100, y: -60, w: 80, h: 40 }, 390, 844, true)).toBe(true);
    expect(greyExited({ x: 100, y: 860, w: 80, h: 40 }, 390, 844, true)).toBe(true);
    expect(greyExited({ x: 100, y: 860, w: 80, h: 40 }, 390, 844, false)).toBe(false);
  });

  it("keeps words that are inside or only partly out", () => {
    expect(greyExited({ x: 100, y: 100, w: 80, h: 40 }, 390, 844, true)).toBe(false);
    expect(greyExited({ x: -20, y: 100, w: 80, h: 40 }, 390, 844, true)).toBe(false);
  });
});

describe("greyTargetFor", () => {
  it("tapers grey count as picks accumulate", () => {
    expect(greyTargetFor(400, 740, 0)).toBe(12);
    expect(greyTargetFor(400, 740, 9)).toBe(8);
    expect(greyTargetFor(400, 740, 18)).toBe(3);
    expect(greyTargetFor(400, 740, 99)).toBe(3);
    expect(greyTargetFor(1440, 1000, 0)).toBe(20);
    expect(greyTargetFor(1440, 1000, 9)).toBe(13);
    expect(greyTargetFor(1440, 1000, 18)).toBe(5);
    expect(greyTargetFor(2560, 1080, 0)).toBe(31);
    expect(greyTargetFor(1920, 1080, 0)).toBe(23);
    expect(greyTargetFor(2560, 1080, 18)).toBe(5);
  });
});

describe("topNFor", () => {
  it("caps scattered voted words responsively", () => {
    expect(topNFor(360)).toBe(7);
    expect(topNFor(419)).toBe(7);
    expect(topNFor(420)).toBe(9);
    expect(topNFor(519)).toBe(9);
    expect(topNFor(520)).toBe(12);
    expect(topNFor(1440)).toBe(12);
    expect(topNFor(2200)).toBe(15);
    expect(topNFor(0)).toBe(12);
  });
});

describe("displayLabel", () => {
  const longTitle = "The Lord of the Rings: The Fellowship of the Ring";

  it("truncates titles adaptively by field width", () => {
    expect(displayLabel("title", longTitle, 400)).toBe("The Lord of the Ri…");
    expect(displayLabel("title", longTitle, 1440)).toBe("The Lord of the Rings: Th…");
    expect(displayLabel("title", "Heat", 400)).toBe("Heat");
    expect(displayLabel("genre", "Science Fiction", 400)).toBe("Science Fiction");
  });
});

describe("separatePair", () => {
  const rect = (x: number, y: number, vx = 0, vy = 0) => ({ x, y, w: 100, h: 100, vx, vy });

  it("pushes only the non-held word and keeps held velocity intact", () => {
    const held = rect(100, 100, 5, 5);
    const free = rect(150, 100, -5, -5);
    separatePair(held, free, true, false);
    expect(held.x).toBe(100);
    expect(held.y).toBe(100);
    expect(held.vx).toBe(5);
    expect(free.x).toBe(200);
    expect(free.vx).toBe(-5);

    const free2 = rect(100, 100, 5, 5);
    const held2 = rect(150, 100, -5, -5);
    separatePair(free2, held2, false, true);
    expect(free2.x).toBe(50);
    expect(held2.x).toBe(150);
    expect(free2.vx).toBe(5);
  });

  it("splits overlap and swaps velocity when neither word is held", () => {
    const a = rect(100, 100, 5, 1);
    const c = rect(150, 100, -5, 2);
    separatePair(a, c, false, false);
    expect(a.x).toBe(75);
    expect(c.x).toBe(175);
    expect(a.vx).toBe(-5);
    expect(c.vx).toBe(5);
  });

  it("does nothing when both words are held", () => {
    const a = rect(100, 100, 5, 5);
    const c = rect(150, 100, -5, -5);
    separatePair(a, c, true, true);
    expect(a.x).toBe(100);
    expect(c.x).toBe(150);
  });
});

describe("fontSizeFor", () => {
  const voted = (count: number): CloudWord =>
    ({ key: `genre:c${count}`, kind: "genre", label: "Comedy", count, grey: false }) as CloudWord;
  const grey: CloudWord = {
    key: "genre:grey",
    kind: "genre",
    label: "Comedy",
    count: 0,
    grey: true,
  };

  it("scales voted words on a diminishing curve, not ratio-to-max", () => {
    expect(fontSizeFor(voted(1), 1440)).toBeLessThan(32);
    expect(fontSizeFor(voted(1), 1440)).toBeGreaterThan(20);
    expect(fontSizeFor(voted(3), 1440)).toBeGreaterThan(fontSizeFor(voted(1), 1440));
    expect(fontSizeFor(voted(10), 1440)).toBeLessThanOrEqual(44);
  });

  it("raises PC tiers on wide fields and sizes grey words by tier", () => {
    expect(fontSizeFor(voted(10), 1300)).toBeGreaterThan(fontSizeFor(voted(10), 1299));
    expect(fontSizeFor(voted(10), 1800)).toBeGreaterThan(fontSizeFor(voted(10), 1799));
    expect(fontSizeFor(grey, 400)).toBe(15);
    expect(fontSizeFor(grey, 1440)).toBe(21);
    expect(fontSizeFor(grey, 2000)).toBe(28);
  });
});

describe("edgeSpawn", () => {
  it("never enters from the top edge", () => {
    const word: CloudWord = {
      key: "genre:comedy",
      kind: "genre",
      label: "Comedy",
      count: 0,
      grey: true,
    };
    const seen = new Set<string>();
    for (let seq = 0; seq < 30; seq++) {
      const spawned = edgeSpawn(word, 21, 1200, 800, seq);
      if (spawned.y < 0) seen.add("top");
      else if (spawned.x < 0) seen.add("left");
      else if (spawned.x > 1200) seen.add("right");
      else if (spawned.y > 800) seen.add("bottom");
      else seen.add("inside");
      expect(spawned.y).toBeGreaterThanOrEqual(0);
    }
    expect(seen).toEqual(new Set(["left", "right", "bottom"]));
  });
});

describe("clampToBounds", () => {
  it("pulls an off-screen rect back inside bounds (reduced-motion rescue)", () => {
    const rect = { x: -100, y: -50, w: 80, h: 40 };
    clampToBounds(rect, { minX: 6, minY: 6, maxX: 390, maxY: 844 });
    expect(rect.x).toBe(6);
    expect(rect.y).toBe(6);

    const lowRight = { x: 500, y: 900, w: 80, h: 40 };
    clampToBounds(lowRight, { minX: 6, minY: 6, maxX: 390, maxY: 844 });
    expect(lowRight.x).toBe(310);
    expect(lowRight.y).toBe(804);
  });
});

describe("centralBounds and spawnPosition", () => {
  it("insets bounds toward the centre", () => {
    const central = centralBounds({ minX: 0, minY: 0, maxX: 100, maxY: 100 });
    expect(central.minX).toBeCloseTo(14);
    expect(central.minY).toBeCloseTo(16);
    expect(central.maxX).toBeCloseTo(86);
    expect(central.maxY).toBeCloseTo(84);
  });

  it("relaxes insets on very wide fields", () => {
    const central = centralBounds({ minX: 0, minY: 0, maxX: 2000, maxY: 1000 });
    expect(central.minX).toBeCloseTo(80);
    expect(central.minY).toBeCloseTo(50);
    expect(central.maxX).toBeCloseTo(1920);
    expect(central.maxY).toBeCloseTo(950);
  });

  it("spawns wide fields uniformly inside the central bounds", () => {
    const bounds = { minX: 0, minY: 0, maxX: 1200, maxY: 800 };
    const central = centralBounds(bounds);
    const word: CloudWord = {
      key: "genre:comedy",
      kind: "genre",
      label: "Comedy",
      count: 1,
      grey: false,
    };
    const spawned = spawnPosition(word, [], bounds, 24, 1200, null);
    expect(spawned.x).toBeGreaterThanOrEqual(central.minX);
    expect(spawned.y).toBeGreaterThanOrEqual(central.minY);
    expect(spawned.x + spawned.w).toBeLessThanOrEqual(central.maxX + 1);
    expect(spawned.y + spawned.h).toBeLessThanOrEqual(central.maxY + 1);
  });

  it("spawns deterministically inside the central bounds and avoids obstacles", () => {
    const bounds = { minX: 0, minY: 0, maxX: 400, maxY: 300 };
    const central = centralBounds(bounds);
    const word = {
      key: "genre:comedy",
      kind: "genre" as const,
      label: "Comedy",
      count: 2,
      grey: false,
    };
    const first = spawnPosition(word, [], bounds, 24, 400, null);
    const second = spawnPosition(word, [], bounds, 24, 400, null);
    expect(first).toEqual(second);
    expect(first.x).toBeGreaterThanOrEqual(central.minX);
    expect(first.y).toBeGreaterThanOrEqual(central.minY);
    expect(first.x + first.w).toBeLessThanOrEqual(central.maxX + 1);
    expect(first.y + first.h).toBeLessThanOrEqual(central.maxY + 1);

    const obstacle = { x: central.minX + 40, y: central.minY + 30, w: 120, h: 60 };
    const avoided = spawnPosition(word, [], bounds, 24, 400, obstacle);
    const overlaps =
      avoided.x < obstacle.x + obstacle.w &&
      avoided.x + avoided.w > obstacle.x &&
      avoided.y < obstacle.y + obstacle.h &&
      avoided.y + avoided.h > obstacle.y;
    expect(overlaps).toBe(false);
  });
});
