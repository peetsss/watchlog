import { describe, expect, it } from "vitest";
import { CLOUD_FRAME_PLAN, evaluateCloudFrameWork } from "./cloud-frame-work.mjs";

const LABEL = "desktop 1440x900";

const restored = {
  raf: true,
  cancel: true,
  createElement: true,
  setProperty: true,
  rect: true,
  clientRects: true,
  clientWidth: true,
  clientHeight: true,
  offsetWidth: true,
  offsetHeight: true,
  transforms: true,
  noteStyles: true,
  geometryStyles: true,
};

const frame = ({
  timestamp,
  injected = null,
  hasNote = false,
  layoutReads = 0,
  readsBeforeWrite = 0,
  noteWrites = 0,
  readAfterWrite = false,
  positions = 3,
  writeCounts = [1, 1, 1],
  commonWriteCounts = [1, 1, 1],
  maxWriteCount = 1,
  totalWrites = 3,
  unexpectedWrites = 0,
  nodesStable = true,
  ids = [1, 2, 3],
  startIds = ids,
  endIds = ids,
  commonIds = ids,
  newIds = [],
  newWriteCounts = [],
  transforms,
}) => ({
  timestamp,
  injected,
  hasNote,
  layoutReads,
  reads: { total: layoutReads, rect: 0, clientRects: 0, clientSize: 0, offsetSize: 0 },
  readsBeforeWrite,
  noteWrites,
  readAfterWrite,
  hasWritten: totalWrites > 0,
  positions,
  writeCounts,
  commonWriteCounts,
  maxWriteCount,
  totalWrites,
  unexpectedWrites,
  nodesStable,
  ids,
  startIds,
  endIds,
  commonIds,
  newIds,
  newWriteCounts,
  transforms,
});

const transformsAt = (frameIndex) =>
  [1, 2, 3].map((id) => `translate3d(${frameIndex * 10 + id}px, ${frameIndex * 5}px, 0)`);

const passingFrames = () =>
  Array.from({ length: CLOUD_FRAME_PLAN.cloudFrames }, (_, offset) => {
    const cloudFrame = offset + 1;
    const injected = CLOUD_FRAME_PLAN.injections[cloudFrame] ?? null;
    const injectedFrame = injected !== null;
    const reconcileFrame = injected?.startsWith("reconcile-") ?? false;
    const layoutReads = injectedFrame ? (reconcileFrame ? 5 : 4) : 0;
    return frame({
      timestamp: 100 + offset * 16,
      injected,
      hasNote: reconcileFrame,
      layoutReads,
      readsBeforeWrite: layoutReads,
      noteWrites: reconcileFrame ? 1 : 0,
      transforms: transformsAt(cloudFrame),
    });
  });

const movingTransforms = (frameNumber, ids) =>
  ids.map((id) => `translate3d(${frameNumber * 10 + id}px, ${frameNumber * 5}px, 0)`);

const nodeChangeFrames = () => {
  const frames = passingFrames();
  const unchangedWordTwo = frames[3].transforms[1];
  frames[4] = frame({
    timestamp: frames[4].timestamp,
    injected: frames[4].injected,
    layoutReads: frames[4].layoutReads,
    readsBeforeWrite: frames[4].readsBeforeWrite,
    positions: 3,
    startIds: [1, 2, 3],
    endIds: [1, 2, 4],
    ids: [1, 2, 4],
    commonIds: [1, 2],
    newIds: [4],
    newWriteCounts: [1],
    transforms: [movingTransforms(5, [1])[0], unchangedWordTwo, movingTransforms(5, [4])[0]],
    writeCounts: [1, 0, 0],
    commonWriteCounts: [1, 0],
    maxWriteCount: 1,
    totalWrites: 2,
    unexpectedWrites: 0,
    nodesStable: false,
  });
  for (let index = 5; index < frames.length; index += 1) {
    const frameNumber = index + 1;
    frames[index] = {
      ...frames[index],
      ids: [1, 2, 4],
      startIds: [1, 2, 4],
      endIds: [1, 2, 4],
      commonIds: [1, 2, 4],
      transforms: movingTransforms(frameNumber, [1, 2, 4]),
    };
  }
  return frames;
};

const evaluate = (result, label = LABEL) => evaluateCloudFrameWork(result, label);

const check = (result, suffix) => {
  const checks = evaluate(result).checks;
  const found = checks.find((entry) => entry.name === `${LABEL} ${suffix}`);
  if (!found) throw new Error(`Missing check: ${suffix}`);
  return found;
};

const expectOnlyFailed = (result, suffix) => {
  const checks = evaluate(result).checks;
  const failing = checks.filter((entry) => !entry.ok).map((entry) => entry.name);
  expect(failing).toEqual([`${LABEL} ${suffix}`]);
  return check(result, suffix);
};

describe("evaluateCloudFrameWork", () => {
  it("passes every check for equivalent cloud frame work", () => {
    const result = evaluate({ frames: passingFrames(), restored });

    expect(result.checks).toHaveLength(8);
    expect(result.checks.every((entry) => entry.ok)).toBe(true);
    expect(result.checks.map((entry) => entry.name)).toEqual([
      `${LABEL} frames without injected invalidation do zero layout reads`,
      `${LABEL} injected scroll invalidation frames read layout before writing`,
      `${LABEL} injected reconcile invalidation frames read geometry before note write or React commit`,
      `${LABEL} no rendering frame reads layout after any tracked style write`,
      `${LABEL} every rendering frame writes each observed word transform at most once`,
      `${LABEL} every cloud frame writes every observed word transform exactly once`,
      `${LABEL} every cloud word moves across consecutive physics cloud frames`,
      `${LABEL} cloud frame instrumentation is restored`,
    ]);
  });

  it("rejects a rendering frame that writes a word transform more than once", () => {
    const frames = passingFrames();
    frames[4] = { ...frames[4], maxWriteCount: 2 };
    const found = expectOnlyFailed(
      { frames, restored },
      "every rendering frame writes each observed word transform at most once",
    );
    expect(found.ok).toBe(false);
  });

  it("rejects a frame that reads layout after a tracked style write", () => {
    const frames = passingFrames();
    frames[0] = { ...frames[0], readAfterWrite: true };
    const found = expectOnlyFailed(
      { frames, restored },
      "no rendering frame reads layout after any tracked style write",
    );
    expect(found.ok).toBe(false);
  });

  it("rejects injected scroll and reconcile frames that perform zero layout reads", () => {
    const scrollFrames = passingFrames();
    const scrollIndex = scrollFrames.findIndex((entry) => entry.injected === "scroll-window");
    scrollFrames[scrollIndex] = {
      ...scrollFrames[scrollIndex],
      layoutReads: 0,
      reads: { total: 0, rect: 0, clientRects: 0, clientSize: 0, offsetSize: 0 },
      readsBeforeWrite: 0,
    };
    expectOnlyFailed(
      { frames: scrollFrames, restored },
      "injected scroll invalidation frames read layout before writing",
    );

    const reconcileFrames = passingFrames();
    const reconcileIndex = reconcileFrames.findIndex(
      (entry) => entry.injected === "reconcile-window",
    );
    reconcileFrames[reconcileIndex] = {
      ...reconcileFrames[reconcileIndex],
      layoutReads: 0,
      reads: { total: 0, rect: 0, clientRects: 0, clientSize: 0, offsetSize: 0 },
      readsBeforeWrite: 0,
    };
    expectOnlyFailed(
      { frames: reconcileFrames, restored },
      "injected reconcile invalidation frames read geometry before note write or React commit",
    );
  });

  it("rejects a non-injected frame that reads layout", () => {
    const frames = passingFrames();
    frames[0] = {
      ...frames[0],
      layoutReads: 1,
      reads: { total: 1, rect: 1, clientRects: 0, clientSize: 0, offsetSize: 0 },
    };
    expectOnlyFailed(
      { frames, restored },
      "frames without injected invalidation do zero layout reads",
    );
  });

  it("rejects cloud frames with missing, unexpected or repeated word writes", () => {
    const missing = passingFrames();
    missing[1] = { ...missing[1], commonWriteCounts: [1, 0, 1] };
    expectOnlyFailed(
      { frames: missing, restored },
      "every cloud frame writes every observed word transform exactly once",
    );

    const unexpected = passingFrames();
    unexpected[1] = { ...unexpected[1], unexpectedWrites: 1 };
    expectOnlyFailed(
      { frames: unexpected, restored },
      "every cloud frame writes every observed word transform exactly once",
    );

    const repeated = passingFrames();
    repeated[1] = { ...repeated[1], commonWriteCounts: [2, 1, 1] };
    expectOnlyFailed(
      { frames: repeated, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("allows zero writes for unchanged words on node membership-change frames", () => {
    const result = evaluate({ frames: nodeChangeFrames(), restored });

    expect(result.checks.every((entry) => entry.ok)).toBe(true);
    expect(
      check(
        { frames: nodeChangeFrames(), restored },
        "every cloud frame writes every observed word transform exactly once",
      ).ok,
    ).toBe(true);
  });

  it("allows zero writes for unchanged words on stable-node reconcile frames", () => {
    const frames = passingFrames();
    const reconcileIndex = frames.findIndex((entry) => entry.injected === "reconcile-window");
    const previousTransform = frames[reconcileIndex - 1].transforms[1];
    frames[reconcileIndex] = {
      ...frames[reconcileIndex],
      transforms: [
        frames[reconcileIndex].transforms[0],
        previousTransform,
        frames[reconcileIndex].transforms[2],
      ],
      commonWriteCounts: [1, 0, 1],
      writeCounts: [1, 0, 1],
      maxWriteCount: 1,
      totalWrites: 2,
    };

    const result = evaluate({ frames, restored });

    expect(result.checks.every((entry) => entry.ok)).toBe(true);
  });

  it("rejects an unwritten moved word on a stable-node reconcile frame", () => {
    const frames = passingFrames();
    const reconcileIndex = frames.findIndex((entry) => entry.injected === "reconcile-window");
    frames[reconcileIndex] = {
      ...frames[reconcileIndex],
      transforms: [
        frames[reconcileIndex].transforms[0],
        "translate3d(999px, 999px, 0)",
        frames[reconcileIndex].transforms[2],
      ],
      commonWriteCounts: [1, 0, 1],
      writeCounts: [1, 0, 1],
      maxWriteCount: 1,
      totalWrites: 2,
    };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects a first stable-node frame that leaves a changed word unwritten", () => {
    const frames = passingFrames();
    frames[0] = {
      ...frames[0],
      commonWriteCounts: [0, 1, 1],
      writeCounts: [0, 1, 1],
      maxWriteCount: 1,
      totalWrites: 2,
    };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects a stable-node frame that writes a word twice", () => {
    const frames = passingFrames();
    frames[4] = {
      ...frames[4],
      commonWriteCounts: [2, 1, 1],
      writeCounts: [2, 1, 1],
      maxWriteCount: 2,
      totalWrites: 4,
    };
    const checks = evaluate({ frames, restored }).checks;
    const failing = checks.filter((entry) => !entry.ok).map((entry) => entry.name);
    expect(failing).toEqual([
      `${LABEL} every rendering frame writes each observed word transform at most once`,
      `${LABEL} every cloud frame writes every observed word transform exactly once`,
    ]);
  });

  it("rejects mismatched newly entered word id and write lists", () => {
    const frames = nodeChangeFrames();
    frames[4] = { ...frames[4], newWriteCounts: [1, 1] };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects an unwritten moved word on a node membership-change frame", () => {
    const frames = nodeChangeFrames();
    frames[4] = {
      ...frames[4],
      transforms: [
        frames[4].transforms[0],
        "translate3d(999px, 999px, 0)",
        frames[4].transforms[2],
      ],
    };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects a newly entered word written zero times on a node membership-change frame", () => {
    const frames = nodeChangeFrames();
    frames[4] = { ...frames[4], newWriteCounts: [0] };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects a newly entered word writing more than once on a node membership-change frame", () => {
    const frames = nodeChangeFrames();
    frames[4] = { ...frames[4], newWriteCounts: [2] };
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects a missing list of newly entered word writes", () => {
    const frames = nodeChangeFrames();
    const { newIds: _newIds, newWriteCounts: _newWriteCounts, ...withoutNewWrites } = frames[4];
    frames[4] = withoutNewWrites;
    expectOnlyFailed(
      { frames, restored },
      "every cloud frame writes every observed word transform exactly once",
    );
  });

  it("rejects repeated writes tracked for newly entered node styles", () => {
    const frames = nodeChangeFrames();
    frames[4] = { ...frames[4], maxWriteCount: 2, totalWrites: 3 };
    expectOnlyFailed(
      { frames, restored },
      "every rendering frame writes each observed word transform at most once",
    );
  });

  it("rejects cloud frames whose physics movement stalls", () => {
    const frames = passingFrames();
    frames[8] = { ...frames[8], transforms: [...frames[7].transforms] };
    expectOnlyFailed(
      { frames, restored },
      "every cloud word moves across consecutive physics cloud frames",
    );
  });

  it("rejects failed frame instrumentation restoration", () => {
    expectOnlyFailed(
      { frames: passingFrames(), restored: { ...restored, geometryStyles: false } },
      "cloud frame instrumentation is restored",
    );
  });

  it("rejects vacuous or partial instrumentation restoration", () => {
    expectOnlyFailed(
      { frames: passingFrames(), restored: {} },
      "cloud frame instrumentation is restored",
    );
    const { noteStyles: _noteStyles, ...partial } = restored;
    expectOnlyFailed(
      { frames: passingFrames(), restored: partial },
      "cloud frame instrumentation is restored",
    );
    expectOnlyFailed(
      { frames: passingFrames(), restored: { ...restored, transforms: "true" } },
      "cloud frame instrumentation is restored",
    );
  });

  it("rejects too few sampled frames", () => {
    const checks = evaluate({ frames: passingFrames().slice(0, 2), restored }).checks;
    const failing = checks.filter((entry) => !entry.ok).map((entry) => entry.name);
    expect(failing).toEqual([
      `${LABEL} frames without injected invalidation do zero layout reads`,
      `${LABEL} injected scroll invalidation frames read layout before writing`,
      `${LABEL} injected reconcile invalidation frames read geometry before note write or React commit`,
      `${LABEL} no rendering frame reads layout after any tracked style write`,
      `${LABEL} every rendering frame writes each observed word transform at most once`,
      `${LABEL} every cloud frame writes every observed word transform exactly once`,
      `${LABEL} every cloud word moves across consecutive physics cloud frames`,
    ]);
  });
});
