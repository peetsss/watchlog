import type { components } from "./api-types";
import type { SessionEnvelope } from "./session-cache";
import { isLobbyPath as matchesLobbyPath } from "./spa-routes";

export type BootData = {
  lobbyId: string;
  lobby: components["schemas"]["LobbyState"] | null;
  session: SessionEnvelope | null;
  ready?: Promise<unknown> | null;
};

type BootWindow = typeof globalThis & {
  __watchlogBoot?: BootData;
  __watchlogBootDone?: boolean;
  __watchlogBootSuperseded?: boolean;
};

const BOOT_SCRIPT_SRC = "/boot-preload.js";
const BOOT_SCRIPT_TIMEOUT_MS = 1000;
const BOOT_READY_TIMEOUT_MS = 5000;

const pendingByBoot = new WeakMap<BootData, Promise<BootData | null>>();
const consumedSessions = new WeakSet<BootData>();
const consumedLobbies = new WeakSet<BootData>();
let pendingBootScript: { script: HTMLScriptElement; promise: Promise<void> } | null = null;

function isPromiseLike(value: unknown): value is PromiseLike<unknown> {
  return Boolean(value && typeof (value as PromiseLike<unknown>).then === "function");
}

function supersedeBootData(): void {
  (globalThis as BootWindow).__watchlogBootSuperseded = true;
}

function isBootSuperseded(): boolean {
  return Boolean((globalThis as BootWindow).__watchlogBootSuperseded);
}

function isLobbyPath(): boolean {
  return matchesLobbyPath(window.location.pathname);
}

function isBootPreloadScript(script: HTMLScriptElement): boolean {
  const src = script.getAttribute("src");
  if (!src) return false;
  try {
    return new URL(src, window.location.href).pathname === BOOT_SCRIPT_SRC;
  } catch {
    return src === BOOT_SCRIPT_SRC;
  }
}

function findBootScript(): HTMLScriptElement | null {
  for (const script of document.querySelectorAll<HTMLScriptElement>("script[src]")) {
    if (isBootPreloadScript(script)) return script;
  }
  return null;
}

function waitForBootScript(): Promise<void> | null {
  if (pendingBootScript) {
    if (pendingBootScript.script.isConnected) return pendingBootScript.promise;
    pendingBootScript = null;
  }
  const boots = globalThis as BootWindow;
  if (boots.__watchlogBootDone) return null;
  if (!isLobbyPath()) return null;
  const script = findBootScript();
  if (!script) return null;
  const promise = new Promise<void>((resolve) => {
    let settled = false;
    let timer = 0;
    const finish = (outcome: "load" | "error" | "timeout") => {
      if (settled) return;
      settled = true;
      if (outcome !== "load") supersedeBootData();
      script.removeEventListener("load", onLoad);
      script.removeEventListener("error", onError);
      window.clearTimeout(timer);
      if (pendingBootScript?.promise === promise) pendingBootScript = null;
      resolve();
    };
    const onLoad = () => finish("load");
    const onError = () => finish("error");
    timer = window.setTimeout(() => finish("timeout"), BOOT_SCRIPT_TIMEOUT_MS);
    script.addEventListener("load", onLoad);
    script.addEventListener("error", onError);
  });
  pendingBootScript = { script, promise };
  return promise;
}

function readyForBoot(boot: BootData): Promise<BootData | null> {
  if (!isPromiseLike(boot.ready)) return Promise.resolve(boot);
  const pending = pendingByBoot.get(boot);
  if (pending) return pending;
  const promise = new Promise<BootData | null>((resolve) => {
    let settled = false;
    let timer = 0;
    const finish = (value: BootData | null) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      resolve(value);
    };
    timer = window.setTimeout(() => {
      supersedeBootData();
      finish(null);
    }, BOOT_READY_TIMEOUT_MS);
    Promise.resolve(boot.ready)
      .catch(() => undefined)
      .then(() => finish(isBootSuperseded() ? null : boot));
  });
  pendingByBoot.set(boot, promise);
  return promise;
}

export function readBootData(): BootData | null {
  if (isBootSuperseded()) return null;
  return (globalThis as BootWindow).__watchlogBoot ?? null;
}

export function bootReady(): Promise<BootData | null> {
  if (isBootSuperseded()) return Promise.resolve(null);
  const boot = readBootData();
  if (boot) return readyForBoot(boot);
  const pending = waitForBootScript();
  if (!pending) {
    supersedeBootData();
    return Promise.resolve(null);
  }
  return pending.then(() => {
    const loaded = readBootData();
    if (!loaded) {
      supersedeBootData();
      return null;
    }
    return readyForBoot(loaded);
  });
}

export function takeBootSession(boot: BootData | null): SessionEnvelope | null {
  if (isBootSuperseded() || !boot?.session || consumedSessions.has(boot)) return null;
  consumedSessions.add(boot);
  return boot.session;
}

export function takeBootLobby(
  boot: BootData | null,
  lobbyId: string,
): components["schemas"]["LobbyState"] | null {
  if (isBootSuperseded() || !boot?.lobby || boot.lobbyId !== lobbyId) return null;
  if (consumedLobbies.has(boot)) return null;
  consumedLobbies.add(boot);
  return boot.lobby;
}
