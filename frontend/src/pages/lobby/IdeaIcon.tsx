import { CalendarDays, Clapperboard, Film } from "lucide-react";
import type { LobbyIdeaKind } from "../../lib/adapters";

export function IdeaIcon({ kind }: { kind: LobbyIdeaKind }) {
  if (kind === "genre") return <Clapperboard size={13} aria-hidden="true" />;
  if (kind === "decade") return <CalendarDays size={13} aria-hidden="true" />;
  return <Film size={13} aria-hidden="true" />;
}
