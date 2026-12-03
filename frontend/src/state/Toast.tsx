import { ArrowUpRight, Check, Clapperboard, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { Toaster, toast } from "sonner";

type ToastAction = {
  label: string;
  href: string;
  kicker?: string;
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const overlayOpen = useRef(false);

  useEffect(() => {
    const syncOverlay = () => {
      const open = Boolean(
        document.querySelector('[role="dialog"], .detail-sheet, .dialog-content, .dialog-overlay'),
      );
      if (open === overlayOpen.current) return;
      overlayOpen.current = open;
      document.body.classList.toggle("has-open-overlay", open);
      if (open) toast.dismiss();
    };

    syncOverlay();
    const observer = new MutationObserver(syncOverlay);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["role", "class"],
    });
    return () => {
      observer.disconnect();
      document.body.classList.remove("has-open-overlay");
    };
  }, []);

  return (
    <>
      {children}
      {createPortal(
        <div role="status" aria-live="polite" aria-atomic="true">
          <Toaster
            position="bottom-right"
            theme="dark"
            gap={8}
            offset={24}
            mobileOffset={{
              bottom: "calc(120px + env(safe-area-inset-bottom))",
              right: "max(16px, env(safe-area-inset-right))",
            }}
            toastOptions={{ unstyled: true, duration: 6000 }}
          />
        </div>,
        document.body,
      )}
    </>
  );
}

export function useToast() {
  const showToast = useCallback((message: string, action?: ToastAction) => {
    toast.custom(
      (id) => (
        <div className="toast">
          <div className="toast-main">
            <span className="toast-icon" aria-hidden="true">
              {action ? <Clapperboard size={16} /> : <Check size={14} strokeWidth={2.6} />}
            </span>
            <span className="toast-copy">
              {action?.kicker ? <span className="toast-kicker">{action.kicker}</span> : null}
              <span className="toast-message">{message}</span>
            </span>
          </div>
          {action ? (
            <Link className="toast-action" to={action.href}>
              {action.label}
              <ArrowUpRight size={12} aria-hidden="true" />
            </Link>
          ) : null}
          <button
            type="button"
            className="toast-close"
            aria-label="Dismiss notification"
            onClick={() => toast.dismiss(id)}
          >
            <X size={13} />
          </button>
          <span className="toast-progress" aria-hidden="true" />
        </div>
      ),
      { duration: 6000, unstyled: true },
    );
  }, []);

  return { showToast };
}
