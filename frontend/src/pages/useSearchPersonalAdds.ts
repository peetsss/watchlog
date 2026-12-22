import { useRef, useState } from "react";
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
  const dialogMovieKeyRef = useRef<string | null>(null);
  const pendingToastsRef = useRef<string[]>([]);
  const [dialogNotice, setDialogNotice] = useState<string | null>(null);

  const recordPersonalAdd = (movie: MovieSearchView, position?: number): boolean => {
    if (recordedRef.current.has(movie.key)) return false;
    recordedRef.current.add(movie.key);
    recordAdd(movie, position);
    return true;
  };

  const notifyOrDefer = (movieKey: string, message: string) => {
    if (dialogMovieKeyRef.current === movieKey) {
      setDialogNotice(message);
      return;
    }
    if (dialogMovieKeyRef.current) {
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

  const handleDialogAdded = (movie: MovieSearchView, position?: number) => {
    recordPersonalAdd(movie, position);
    setError(null);
    notifyOrDefer(movie.key, `Added ${movie.title} to Want to watch.`);
  };

  const handleDialogError = (message: string, movieKey: string) => {
    if (dialogMovieKeyRef.current === movieKey) return;
    setError(message);
  };

  const openDialog = (movieKey: string) => {
    dialogMovieKeyRef.current = movieKey;
    setDialogNotice(null);
  };

  const closeDialog = () => {
    dialogMovieKeyRef.current = null;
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
