import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const { customMock, dismissMock } = vi.hoisted(() => ({
  customMock: vi.fn(),
  dismissMock: vi.fn(),
}));

vi.mock("sonner", () => ({
  Toaster: () => null,
  toast: { custom: customMock, dismiss: dismissMock },
}));

import { renderWithProviders } from "../test/render";
import { useOverlayRegistration } from "./Overlay";
import { ToastProvider, useToast } from "./Toast";

function ToastTrigger() {
  const { showToast } = useToast();
  return (
    <button
      type="button"
      onClick={() =>
        showToast("Friday Film Club is live.", {
          label: "Join the room",
          href: "/lobby/lobby-1",
          kicker: "Movie night",
        })
      }
    >
      Show toast
    </button>
  );
}

function UndoToastTrigger({ onUndo }: { onUndo: () => void }) {
  const { showToast } = useToast();
  return (
    <button
      type="button"
      onClick={() => showToast("Removed a film.", { label: "Undo", onClick: onUndo })}
    >
      Show undo toast
    </button>
  );
}

function OverlayTrigger({ open }: { open: boolean }) {
  useOverlayRegistration(open);
  return null;
}

describe("Toast", () => {
  it("dismisses only the toast whose close button was pressed", async () => {
    renderWithProviders(
      <ToastProvider>
        <ToastTrigger />
      </ToastProvider>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Show toast" }));
    expect(customMock).toHaveBeenCalledOnce();
    const renderToast = customMock.mock.calls[0][0];
    const toastElement = renderToast("toast-1");

    renderWithProviders(toastElement);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));

    expect(dismissMock).toHaveBeenCalledWith("toast-1");
  });

  it("runs a callback action and dismisses the toast", async () => {
    const onUndo = vi.fn();
    renderWithProviders(
      <ToastProvider>
        <UndoToastTrigger onUndo={onUndo} />
      </ToastProvider>,
    );

    await userEvent.click(screen.getByRole("button", { name: "Show undo toast" }));
    expect(customMock).toHaveBeenCalledOnce();
    const renderToast = customMock.mock.calls[0][0];
    const toastElement = renderToast("toast-2");

    renderWithProviders(toastElement);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));

    expect(onUndo).toHaveBeenCalledOnce();
    expect(dismissMock).toHaveBeenCalledWith("toast-2");
  });

  it("hides open toasts while a dialog is registered", async () => {
    const view = renderWithProviders(
      <ToastProvider>
        <OverlayTrigger open />
      </ToastProvider>,
    );

    await waitFor(() => expect(document.body).toHaveClass("has-open-overlay"));
    expect(dismissMock).toHaveBeenCalled();

    view.rerender(
      <ToastProvider>
        <OverlayTrigger open={false} />
      </ToastProvider>,
    );
    await waitFor(() => expect(document.body).not.toHaveClass("has-open-overlay"));
  });
});
