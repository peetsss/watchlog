import { useEffect, useRef, useState } from "react";
import type { MovieSearchView } from "../lib/adapters";
import type { PersonalStatus } from "../lib/model/personal";

export function useSearchPersonalAdds({
  recordAdd,
  notify,
  setError,
}: {
  recordAdd: (movie: MovieSearchView, position?: number) => void;
  notify: (message: string) => void;
  setError: (message: string | null) => void;
}) {
  const recordedRef = useRef<Set<string>>(new Set());
  const activeDialogRef = useRef<{ session: number; movieKey: string } | null>(null);
  const sessionCounterRef = useRef(0);
  const pendingToastsRef = useRef<string[]>([]);
  const notifyRef = useRef(notify);
  const mountedRef = useRef(true);
  const [dialogNotice, setDialogNotice] = useState<string | null>(null);

  useEffect(() => {
    notifyRef.current = notify;
  }, [notify]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeDialogRef.current = null;
      const pending = pendingToastsRef.current;
      pendingToastsRef.current = [];
      for (const message of pending) notifyRef.current(message);
    };
  }, []);

  const recordPersonalAdd = (movie: MovieSearchView, position?: number): boolean => {
    if (recordedRef.current.has(movie.key)) return false;
    recordedRef.current.add(movie.key);
    recordAdd(movie, position);
    return true;
  };

  const notifyOrDefer = (movieKey: string, message: string) => {
    const active = activeDialogRef.current;
    if (active?.movieKey === movieKey) {
      setDialogNotice(message);
      return;
    }
    if (active) {
      pendingToastsRef.current.push(message);
      return;
    }
    notify(message);
  };

  const handleCardAdded = (movie: MovieSearchView, position?: number) => {
    const recorded = recordPersonalAdd(movie, position);
    setError(null);
    if (!recorded) return;
    notifyOrDefer(movie.key, `Added ${movie.title} to Want to watch.`);
  };

  const handleDialogAdded = (
    movie: MovieSearchView,
    position: number | undefined,
    session: number,
  ) => {
    const recorded = recordPersonalAdd(movie, position);
    setError(null);
    if (!recorded) return;
    const message = `Added ${movie.title} to Want to watch.`;
    const active = activeDialogRef.current;
    if (active?.session === session) {
      setDialogNotice(message);
      return;
    }
    if (active) {
      pendingToastsRef.current.push(message);
      return;
    }
    notify(message);
  };

  const handleDialogError = (message: string, session: number) => {
    if (activeDialogRef.current?.session === session) return;
    if (!mountedRef.current) {
      notifyRef.current(message);
      return;
    }
    setError(message);
  };

  const handleStatusCommitted = (movieKey: string, status: PersonalStatus) => {
    if (status !== "want_to_watch") recordedRef.current.delete(movieKey);
  };

  const openDialog = (movieKey: string): number => {
    sessionCounterRef.current += 1;
    const session = sessionCounterRef.current;
    activeDialogRef.current = { session, movieKey };
    setDialogNotice(null);
    return session;
  };

  const closeDialog = () => {
    activeDialogRef.current = null;
    setDialogNotice(null);
    const pending = pendingToastsRef.current;
    pendingToastsRef.current = [];
    for (const message of pending) notify(message);
  };

  return {
    dialogNotice,
    handleCardAdded,
    handleDialogAdded,
    handleDialogError,
    handleStatusCommitted,
    openDialog,
    closeDialog,
  };
}
