import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { lazy, Suspense } from "react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary, RouteBoundary } from "./ErrorBoundary";

let shouldThrow = true;

function Bomb() {
  if (shouldThrow) throw new Error("Boom");
  return <div>Recovered</div>;
}

const BrokenChunk = lazy(() =>
  Promise.reject(new Error("Failed to fetch dynamically imported module")),
);

function Shell() {
  return (
    <nav>
      <Link to="/home">Home</Link>
      <Link to="/broken">Broken</Link>
    </nav>
  );
}

describe("ErrorBoundary", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("contains a render error, keeps it out of the copy, and retries", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    shouldThrow = true;

    render(
      <ErrorBoundary>
        <Bomb />
      </ErrorBoundary>,
    );

    expect(screen.getByRole("heading", { name: "This page didn't load." })).toBeInTheDocument();
    expect(screen.queryByText("Boom")).not.toBeInTheDocument();
    expect(log).toHaveBeenCalledWith(
      "Unhandled screen error",
      expect.objectContaining({ message: "Boom" }),
    );

    shouldThrow = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(screen.getByText("Recovered")).toBeInTheDocument();
  });

  it("offers a reload for a failed chunk instead of a retry that cannot work", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});

    render(
      <ErrorBoundary>
        <Suspense fallback={<p>Loading…</p>}>
          <BrokenChunk />
        </Suspense>
      </ErrorBoundary>,
    );

    expect(
      await screen.findByRole("heading", { name: "This page needs a refresh." }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("gives the page variant a landmark, an h1 and a way home", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    shouldThrow = true;

    render(
      <MemoryRouter>
        <ErrorBoundary variant="page" homeHref="/">
          <Bomb />
        </ErrorBoundary>
      </MemoryRouter>,
    );

    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("This page didn't load.");
    expect(screen.getByRole("link", { name: "Go home" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("clears the error when the route changes", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    shouldThrow = true;

    render(
      <MemoryRouter initialEntries={["/broken"]}>
        <Shell />
        <RouteBoundary>
          <Routes>
            <Route path="/broken" element={<Bomb />} />
            <Route path="/home" element={<div>home screen</div>} />
          </Routes>
        </RouteBoundary>
      </MemoryRouter>,
    );

    expect(await screen.findByText("This page didn't load.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "Home" }));

    expect(await screen.findByText("home screen")).toBeInTheDocument();
  });
});
