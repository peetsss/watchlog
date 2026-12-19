import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RoomBackdrop } from "./RoomBackdrop";

describe("RoomBackdrop", () => {
  it("renders an eager, high-priority, bounded backdrop image", () => {
    const { container } = render(
      <RoomBackdrop image="https://image.tmdb.org/t/p/original/inception.jpg" />,
    );

    const image = container.querySelector(".room-backdrop-image");
    expect(image?.tagName).toBe("IMG");
    expect(image).toHaveAttribute("src", "https://image.tmdb.org/t/p/w1280/inception.jpg");
    expect(image).toHaveAttribute(
      "srcset",
      "https://image.tmdb.org/t/p/w780/inception.jpg 780w, https://image.tmdb.org/t/p/w1280/inception.jpg 1280w",
    );
    expect(image).toHaveAttribute("sizes", "100vw");
    expect(image).toHaveAttribute("loading", "eager");
    expect(image).toHaveAttribute("fetchpriority", "high");
    expect(image).toHaveAttribute("decoding", "async");
    expect(image).toHaveAttribute("alt", "");
  });

  it("renders only the scrim when no image is available", () => {
    const { container } = render(<RoomBackdrop />);

    expect(container.querySelector(".room-backdrop-image")).toBeNull();
    expect(container.querySelector(".room-backdrop-scrim")).not.toBeNull();
  });
});
