import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import indexHtml from "../../index.html?raw";
import { type BootData, bootReady, readBootData } from "./boot-data";
import type { SessionEnvelope } from "./session-cache";

type BootWindow = Window & {
  __watchlogBoot?: BootData;
  __watchlogBootDone?: boolean;
  __watchlogBootSuperseded?: boolean;
};

const memberSession: SessionEnvelope = {
  mode: "member",
  viewer: {
    id: "1",
    name: "alice",
    initials: "AL",
    color: "#123456",
    mode: "member",
    is_guest: false,
    email_verified: true,
  },
  stats: null,
  email: "alice@example.com",
};

function addBootScript() {
  const script = document.createElement("script");
  script.setAttribute("src", "/boot-preload.js");
  document.head.appendChild(script);
  return script;
}

describe("bootReady handshake", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    window.history.replaceState({}, "", "/");
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  afterEach(() => {
    vi.useRealTimers();
    document.head.innerHTML = "";
    window.history.replaceState({}, "", "/");
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  it("waits for the boot script declared by index.html on lobby paths", async () => {
    const shell = new DOMParser().parseFromString(indexHtml, "text/html");
    const source = shell.querySelector("script[async][src]")?.getAttribute("src");
    if (!source) throw new Error("index.html boot script not found");
    window.history.replaceState({}, "", "/lobby/lobby-1");
    const script = document.createElement("script");
    script.setAttribute("src", source);
    document.head.appendChild(script);
    let settled = false;
    const ready = bootReady().then((boot) => {
      settled = true;
      return boot;
    });
    await Promise.resolve();

    expect(settled).toBe(false);
    script.dispatchEvent(new Event("load"));
    await expect(ready).resolves.toBeNull();
  });

  it("resolves immediately without boot on non-lobby paths while the script is pending", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/about");
    addBootScript();
    let settled = false;
    const ready = bootReady().then((boot) => {
      settled = true;
      return boot;
    });

    await Promise.resolve();

    expect(settled).toBe(true);
    await expect(ready).resolves.toBeNull();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("resolves immediately without boot on lobby paths when no script tag is pending", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    let settled = false;
    const ready = bootReady().then((boot) => {
      settled = true;
      return boot;
    });

    await Promise.resolve();

    expect(settled).toBe(true);
    await expect(ready).resolves.toBeNull();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("waits for a delayed boot script load and its ready promise", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    const script = addBootScript();
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    let settled = false;
    const loading = bootReady().then((boot) => {
      settled = true;
      return boot;
    });
    await Promise.resolve();
    expect(settled).toBe(false);

    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: memberSession,
      ready,
    };
    (window as BootWindow).__watchlogBootDone = true;
    script.dispatchEvent(new Event("load"));
    await Promise.resolve();
    expect(settled).toBe(false);

    resolveReady();
    const boot = await loading;

    expect(settled).toBe(true);
    expect(boot?.session).toEqual(memberSession);
    expect(boot?.lobby).toBeNull();
  });

  it("times out a stalled boot ready promise, resolves null and ignores its late data", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: memberSession,
      ready,
    };
    let settled = false;
    const loading = bootReady().then((boot) => {
      settled = true;
      return boot;
    });
    await Promise.resolve();
    expect(settled).toBe(false);

    await vi.advanceTimersByTimeAsync(5_000);

    await expect(loading).resolves.toBeNull();
    expect(settled).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
    expect(readBootData()).toBeNull();

    resolveReady();
    await Promise.resolve();
    expect(readBootData()).toBeNull();
    await expect(bootReady()).resolves.toBeNull();
  });

  it("clears the boot ready timeout when the boot promise resolves in time", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: memberSession,
      ready,
    };
    const loading = bootReady();
    resolveReady();
    const boot = await loading;

    expect(boot?.session).toEqual(memberSession);
    expect(vi.getTimerCount()).toBe(0);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(readBootData()?.session).toEqual(memberSession);
  });

  it("resolves null when the pending boot script fails to load", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    const script = addBootScript();
    let settled = false;
    const ready = bootReady().then((boot) => {
      settled = true;
      return boot;
    });
    await Promise.resolve();
    expect(settled).toBe(false);

    script.dispatchEvent(new Event("error"));
    await expect(ready).resolves.toBeNull();
    expect(settled).toBe(true);
  });

  it("falls back to null when the pending boot script never settles", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    addBootScript();
    let settled = false;
    const ready = bootReady().then((boot) => {
      settled = true;
      return boot;
    });
    await Promise.resolve();
    expect(settled).toBe(false);

    await vi.advanceTimersByTimeAsync(5_000);

    await expect(ready).resolves.toBeNull();
    expect(settled).toBe(true);
  });

  it("ignores boot data that arrives after the pending script timed out", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    const script = addBootScript();
    const ready = bootReady();
    await vi.advanceTimersByTimeAsync(5_000);
    await expect(ready).resolves.toBeNull();

    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: memberSession,
      ready: null,
    };
    (window as BootWindow).__watchlogBootDone = true;
    script.dispatchEvent(new Event("load"));

    expect(readBootData()).toBeNull();
    await expect(bootReady()).resolves.toBeNull();
  });

  it("ignores boot data that arrives after a script load error", async () => {
    vi.useFakeTimers();
    window.history.replaceState({}, "", "/lobby/lobby-1");
    const script = addBootScript();
    const ready = bootReady();
    script.dispatchEvent(new Event("error"));
    await expect(ready).resolves.toBeNull();

    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: memberSession,
      ready: null,
    };

    expect(readBootData()).toBeNull();
    await expect(bootReady()).resolves.toBeNull();
  });

  it.each(["/lobby/lobby-1", "/about"])(
    "ignores late boot data after resolving without boot on %s",
    async (path) => {
      window.history.replaceState({}, "", path);
      await expect(bootReady()).resolves.toBeNull();

      (window as BootWindow).__watchlogBoot = {
        lobbyId: "lobby-1",
        lobby: null,
        session: memberSession,
        ready: null,
      };

      expect(readBootData()).toBeNull();
      await expect(bootReady()).resolves.toBeNull();
    },
  );
});
