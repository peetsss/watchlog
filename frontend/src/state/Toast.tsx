import { ArrowUpRight, Check, Clapperboard, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { Toaster, toast } from "sonner";
import { useOverlayOpen } from "./Overlay";

type ToastAction = { label: string; kicker?: string } & (
  | { href: string; onClick?: undefined }
  | { onClick: () => void; href?: undefined }
);

export function ToastProvider({ children }: { children: ReactNode }) {
  const overlayOpen = useOverlayOpen();

  useEffect(() => {
    if (overlayOpen) toast.dismiss();
  }, [overlayOpen]);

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
            "href" in action && action.href ? (
              <Link className="toast-action" to={action.href}>
                {action.label}
                <ArrowUpRight size={12} aria-hidden="true" />
              </Link>
            ) : (
              <button
                type="button"
                className="toast-action"
                onClick={() => {
                  action.onClick?.();
                  toast.dismiss(id);
                }}
              >
                {action.label}
                <ArrowUpRight size={12} aria-hidden="true" />
              </button>
            )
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
