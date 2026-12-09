import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { PublicFrame } from "./PublicFrame";

describe("PublicFrame", () => {
  it("provides the skip link, wordmark, main landmark and footer", () => {
    render(
      <MemoryRouter>
        <PublicFrame>
          <p>Body</p>
        </PublicFrame>
      </MemoryRouter>,
    );

    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByText("Body")).toBeInTheDocument();
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
    expect(screen.getByRole("link", { name: "Skip to content" })).toBeInTheDocument();
  });

  it("can omit the footer", () => {
    render(
      <MemoryRouter>
        <PublicFrame footer={false}>
          <p>Body</p>
        </PublicFrame>
      </MemoryRouter>,
    );

    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });
});
