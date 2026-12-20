import { cx } from "../lib/cx";
import { ROOM_BACKDROP_SIZES, tmdbImageSrcSet, tmdbImageUrl } from "../lib/tmdb-image";

export function RoomBackdrop({ image, className }: { image?: string | null; className?: string }) {
  const src = tmdbImageUrl(image, "w1280");
  const srcSet = tmdbImageSrcSet(image, ROOM_BACKDROP_SIZES);

  return (
    <div className={cx("room-backdrop", className)} aria-hidden="true">
      {src ? (
        <img
          className="room-backdrop-image"
          src={src}
          srcSet={srcSet}
          sizes="100vw"
          alt=""
          width={1280}
          height={720}
          loading="eager"
          fetchPriority="high"
          decoding="async"
        />
      ) : null}
      <div className="room-backdrop-scrim" />
    </div>
  );
}
