import { useEffect, useRef, useState } from "react";
import type { MovieSearchView } from "../lib/adapters";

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
  const pendingToastsRef = useRef<string[]>([]);
  const notifyRef = useRef(notify);
  const [dialogNotice, setDialogNotice] = useState<string | null>(null);

  useEffect(() => {
    notifyRef.current = notify;
  }, [notify]);

  useEffect(
    () => () => {
      const pending = pendingToastsRef.current;
      pendingToastsRef.current = [];
      for (const message of pending) notifyRef.current(message);
    },
    [],
  );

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
    if (!recordPersonalAdd(movie, position)) return;
    setError(null);
    notifyOrDefer(movie.key, `Added ${movie.title} to Want to watch.`);
  };

  const handleDialogAdded = (
    movie: MovieSearchView,
    position: number | undefined,
    session: number,
  ) => {
    recordPersonalAdd(movie, position);
    setError(null);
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
    setError(message);
  };

  const openDialog = (session: number, movieKey: string) => {
    activeDialogRef.current = { session, movieKey };
    setDialogNotice(null);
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
    openDialog,
    closeDialog,
  };
}
