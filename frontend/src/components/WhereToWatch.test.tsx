import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { watchToView } from "../lib/model";
import { watchAvailability } from "../test/fixtures";
import { WhereToWatch } from "./WhereToWatch";

describe("WhereToWatch", () => {
  it("loads provider logos lazily with low fetch priority", () => {
    const { container } = render(<WhereToWatch watch={watchToView(watchAvailability())} compact />);
    const image = container.querySelector(".watch-provider img");

    expect(image).toHaveAttribute("loading", "lazy");
    expect(image).toHaveAttribute("fetchpriority", "low");
  });
});
