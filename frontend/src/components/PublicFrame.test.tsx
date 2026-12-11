import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderWithProviders } from "../test/render";
import { PublicFrame } from "./PublicFrame";

describe("PublicFrame", () => {
  it("provides the skip link, wordmark, main landmark and footer", () => {
    renderWithProviders(
      <PublicFrame>
        <p>Body</p>
      </PublicFrame>,
    );

    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(main).toContainElement(screen.getByText("Body"));
    expect(screen.getByRole("link", { name: "watchlog home" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute(
      "href",
      "#main-content",
    );
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("can omit the footer", () => {
    renderWithProviders(
      <PublicFrame footer={false}>
        <p>Body</p>
      </PublicFrame>,
    );

    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });
});
