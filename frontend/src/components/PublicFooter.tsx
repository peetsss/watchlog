import { LegalLinks } from "./LegalLinks";

export function PublicFooter({ className }: { className?: string }) {
  return (
    <footer className={["public-foot", className].filter(Boolean).join(" ")}>
      <span className="foot-brand">
        watchlog<span>.</span>
      </span>
      <span>For the people who stay for the credits.</span>
      <LegalLinks className="public-foot-legal" />
    </footer>
  );
}
