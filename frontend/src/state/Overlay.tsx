import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

type OverlayContextValue = {
  open: boolean;
  register: () => () => void;
};

const OverlayContext = createContext<OverlayContextValue>({
  open: false,
  register: () => () => undefined,
});

export function OverlayProvider({ children }: { children: ReactNode }) {
  const [count, setCount] = useState(0);

  const register = useCallback(() => {
    setCount((value) => value + 1);
    let active = true;
    return () => {
      if (!active) return;
      active = false;
      setCount((value) => Math.max(0, value - 1));
    };
  }, []);

  const open = count > 0;

  useEffect(() => {
    document.body.classList.toggle("has-open-overlay", open);
    return () => document.body.classList.remove("has-open-overlay");
  }, [open]);

  const value = useMemo(() => ({ open, register }), [open, register]);

  return <OverlayContext.Provider value={value}>{children}</OverlayContext.Provider>;
}

export function useOverlayOpen(): boolean {
  return useContext(OverlayContext).open;
}

export function useOverlayRegistration(open: boolean): void {
  const { register } = useContext(OverlayContext);

  useEffect(() => {
    if (!open) return;
    return register();
  }, [open, register]);
}
