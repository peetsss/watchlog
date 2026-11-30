import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { Modal } from "./Modal";

it("renders its content in a dialog", () => {
  const onOpenChange = vi.fn();

  render(
    <Modal
      open
      onOpenChange={onOpenChange}
      title="Test dialog"
      description="Dialog description"
    >
      <p>Dialog body</p>
    </Modal>,
  );

  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(screen.getByText("Test dialog")).toBeInTheDocument();
  expect(screen.getByText("Dialog body")).toBeInTheDocument();
});
