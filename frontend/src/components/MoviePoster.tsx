import { useEffect, useState } from "react";
import { cx } from "../lib/cx";
import { tmdbImageUrl } from "../lib/tmdb-image";

const TONES = ["amber", "sage", "rose", "blue"] as const;

function toneFor(title: string) {
  let hash = 0;
  for (const character of title) hash = (hash + (character.codePointAt(0) ?? 0)) % TONES.length;
  return TONES[hash];
}

export function MoviePoster({
  src,
  title,
  className,
  priority = false,
}: {
  src: string | null | undefined;
  title: string;
  className?: string;
  priority?: boolean;
}) {
  const [failed, setFailed] = useState(!src);
  const imageSrc = tmdbImageUrl(src, "w342");

  useEffect(() => {
    setFailed(!src);
  }, [src]);

  if (failed || !imageSrc) {
    return (
      <span
        className={cx("movie-poster-fallback", "is-typographic", `is-${toneFor(title)}`, className)}
        aria-hidden="true"
      >
        <span className="movie-poster-fallback-mark">{title.slice(0, 1)}</span>
        <span className="movie-poster-fallback-title">{title}</span>
      </span>
    );
  }

  return (
    <img
      className={cx("movie-poster", className)}
      src={imageSrc}
      alt={`${title} poster`}
      width={300}
      height={450}
      loading={priority ? "eager" : "lazy"}
      fetchPriority={priority ? "high" : "low"}
      decoding="async"
      onError={() => setFailed(true)}
    />
  );
}
