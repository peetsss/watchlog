import { Bookmark, Eye, type LucideIcon, Star } from "lucide-react";
import type { PersonalStatus } from "../lib/model/personal";

export const PERSONAL_STATUS_BADGE: Record<
  PersonalStatus,
  { label: string; shortLabel: string; className: string; icon: LucideIcon }
> = {
  want_to_watch: {
    label: "Want to watch",
    shortLabel: "Want",
    className: "is-want",
    icon: Bookmark,
  },
  seen: { label: "Seen", shortLabel: "Seen", className: "is-seen", icon: Eye },
  watched: { label: "Watched", shortLabel: "Watched", className: "is-watched", icon: Star },
};
