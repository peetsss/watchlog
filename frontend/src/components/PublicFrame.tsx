import type { ReactNode } from "react";
import { PublicFooter } from "./PublicFooter";
import { SkipLink } from "./SkipLink";
import { Wordmark } from "./Wordmark";

export function PublicFrame({
  children,
  footer = true,
}: {
  children: ReactNode;
  footer?: boolean;
}) {
  return (
    <div className="closed-room">
      <SkipLink />
      <div className="closed-room-top">
        <Wordmark />
      </div>
      <main className="closed-room-main" id="main-content" tabIndex={-1}>
        {children}
      </main>
      {footer ? <PublicFooter className="closed-room-foot" /> : null}
    </div>
  );
}
