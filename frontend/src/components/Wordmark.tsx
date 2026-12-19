import { Link, useLocation } from "react-router-dom";
import { cx } from "../lib/cx";
import { prefetchHome } from "../lib/prefetch";

export function Wordmark({
  className,
  prefetchOnIntent = false,
}: {
  className?: string;
  prefetchOnIntent?: boolean;
}) {
  const { pathname } = useLocation();
  const warmHome = prefetchOnIntent && pathname.startsWith("/lobby/") ? prefetchHome : undefined;

  return (
    <Link
      to="/"
      className={cx("wordmark", className)}
      aria-label="watchlog home"
      onFocus={warmHome}
      onMouseEnter={warmHome}
      onClick={() => {
        if (pathname === "/") window.scrollTo(0, 0);
      }}
    >
      <img
        className="wordmark-icon"
        src="/brand/watchlog-icon.svg?v=3"
        alt=""
        loading="lazy"
        decoding="async"
        fetchPriority="low"
      />
      <img
        className="wordmark-text"
        src="/brand/watchlog-wordmark.svg?v=3"
        alt=""
        loading="lazy"
        decoding="async"
        fetchPriority="low"
      />
    </Link>
  );
}
