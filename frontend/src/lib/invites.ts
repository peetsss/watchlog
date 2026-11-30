const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type Invite =
  | { kind: "group"; token: string }
  | { kind: "lobby"; id: string };

export function parseInvite(value: string): Invite | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (UUID.test(trimmed)) return { kind: "lobby", id: trimmed };

  try {
    const url = new URL(trimmed, window.location.origin);
    const parts = url.pathname.split("/").filter(Boolean);
    if (parts[0] === "join" && parts[1] === "group" && parts[2]) {
      return { kind: "group", token: parts[2] };
    }
    if (parts[0] === "lobby" && UUID.test(parts[1] ?? "")) {
      return { kind: "lobby", id: parts[1] };
    }
    if (parts[0] === "join" && UUID.test(parts[1] ?? "")) {
      return { kind: "lobby", id: parts[1] };
    }
  } catch {
    // Not a URL; fall through to the error.
  }
  return null;
}
