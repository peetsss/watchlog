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
  const dialogOpenRef = useRef(false);
  const [dialogNotice, setDialogNotice] = useState<string | null>(null);

  const recordPersonalAdd = (movie: MovieSearchView, position?: number): boolean => {
    if (recordedRef.current.has(movie.key)) return false;
    recordedRef.current.add(movie.key);
    recordAdd(movie, position);
    return true;
  };

  const handleCardAdded = (movie: MovieSearchView, position?: number) => {
    if (!recordPersonalAdd(movie, position)) return;
    setError(null);
    if (!dialogOpenRef.current) notify(`Added ${movie.title} to Want to watch.`);
  };

  const handleDialogAdded = (movie: MovieSearchView, position?: number) => {
    recordPersonalAdd(movie, position);
    setError(null);
    if (dialogOpenRef.current) {
      setDialogNotice(`Added ${movie.title} to Want to watch.`);
    } else {
      notify(`Added ${movie.title} to Want to watch.`);
    }
  };

  const handleDialogError = (message: string) => {
    if (!dialogOpenRef.current) setError(message);
  };

  const openDialog = () => {
    dialogOpenRef.current = true;
  };

  const closeDialog = () => {
    dialogOpenRef.current = false;
    setDialogNotice(null);
  };

  return {
    dialogNotice,
    clearDialogNotice: () => setDialogNotice(null),
    handleCardAdded,
    handleDialogAdded,
    handleDialogError,
    openDialog,
    closeDialog,
  };
}
