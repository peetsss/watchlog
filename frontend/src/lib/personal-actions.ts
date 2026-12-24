import { ApiError } from "./api";

export type PersonalPendingAction = "want_to_watch" | "seen" | null;

export function personalActionErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

export function personalListErrorMessage(error: Error | null | undefined): string | null {
  if (!error) return null;
  return error.message || "Couldn't load your list. Try again.";
}

export function personalPendingLabel(action: PersonalPendingAction): string | null {
  if (action === "want_to_watch") return "Adding…";
  if (action === "seen") return "Saving…";
  return null;
}

export function personalActionAvailability({
  listPending,
  listError,
  hasTarget,
  mutationPending,
  pendingAction,
}: {
  listPending: boolean;
  listError: boolean;
  hasTarget: boolean;
  mutationPending: boolean;
  pendingAction: PersonalPendingAction;
}): { hardUnavailable: boolean; unavailable: boolean } {
  const hardUnavailable = listPending || listError || !hasTarget;
  return {
    hardUnavailable,
    unavailable: mutationPending || pendingAction !== null || hardUnavailable,
  };
}
