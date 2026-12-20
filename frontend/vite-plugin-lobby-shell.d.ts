import type { Plugin } from "vite";

export const LOBBY_FONT_OVERRIDE: string;

export const LOBBY_ROBOTS_META: string;

export function buildLobbyHtml(html: string): string;

export function lobbyShellPlugin(): Plugin;
