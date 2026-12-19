import { ArrowLeft, Link2 } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { PublicFooter } from "../components/PublicFooter";
import { SkipLink } from "../components/SkipLink";
import { Wordmark } from "../components/Wordmark";
import { ROUTE_METADATA } from "../lib/page-metadata";
import { usePageMetadata } from "../lib/usePageMetadata";
import "./legal.css";

const CONTACT_EMAIL = "hello@watchlog.org";

type LegalSection = {
  id: string;
  title: string;
  content: ReactNode;
};

function useHashScroll() {
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash) return;
    let id = hash.slice(1);
    try {
      id = decodeURIComponent(id);
    } catch {
      id = hash.slice(1);
    }
    if (!id) return;
    document.getElementById(id)?.scrollIntoView();
  }, [hash]);
}

function LegalLayout({
  eyebrow,
  title,
  intro,
  sections,
}: {
  eyebrow: string;
  title: string;
  intro: string;
  sections: LegalSection[];
}) {
  useHashScroll();

  return (
    <div className="legal-page">
      <SkipLink />
      <header className="legal-top">
        <Wordmark />
        <Link to="/" className="text-link legal-back">
          <ArrowLeft size={15} aria-hidden="true" /> Back home
        </Link>
      </header>
      <main className="legal-main" id="main-content" tabIndex={-1}>
        <div className="legal-layout">
          <div className="legal-rail">
            <p className="eyebrow">{eyebrow}</p>
            <h1 className="display legal-title">{title}</h1>
            <p className="legal-intro">{intro}</p>
            <nav className="legal-toc" aria-label="On this page">
              <p className="legal-toc-title">On this page</p>
              <ol>
                {sections.map((section) => (
                  <li key={section.id}>
                    <a href={`#${section.id}`}>{section.title}</a>
                  </li>
                ))}
              </ol>
            </nav>
          </div>
          <div className="legal-body">
            {sections.map((section) => (
              <section className="legal-section" key={section.id}>
                <h2 id={section.id}>
                  <span>{section.title}</span>
                  <a
                    className="legal-anchor"
                    href={`#${section.id}`}
                    aria-label={`Link to ${section.title}`}
                  >
                    <Link2 size={14} aria-hidden="true" />
                  </a>
                </h2>
                {section.content}
              </section>
            ))}
          </div>
        </div>
      </main>
      <PublicFooter className="legal-foot" />
    </div>
  );
}

export function AboutPage() {
  usePageMetadata(ROUTE_METADATA.about);

  return (
    <LegalLayout
      eyebrow="About watchlog"
      title="A quieter place for movie people."
      intro="watchlog is a shared watchlist, a club scoreboard and a real-time movie-night lobby. It is built for the people who stay for the credits, not for another endless group chat."
      sections={[
        {
          id: "how-it-works",
          title: "How it works",
          content: (
            <p>
              Create a group, add movies, score what you watch and open a room when it is time to
              choose. A room asks everyone to ready up, votes movie by movie, then lets the
              finalists settle it with one pick each.
            </p>
          ),
        },
        {
          id: "data-and-credits",
          title: "Data & credits",
          content: (
            <>
              <div className="legal-credit">
                <img
                  className="legal-credit-logo"
                  src="/brand/tmdb-logo.svg"
                  alt="TMDB"
                  loading="lazy"
                  decoding="async"
                  fetchPriority="low"
                />
                <div>
                  <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
                  <p>
                    Movie metadata, posters and backdrops come from{" "}
                    <a href="https://www.themoviedb.org" target="_blank" rel="noopener">
                      The Movie Database (TMDB)
                    </a>
                    .
                  </p>
                </div>
              </div>
              <p>
                Watch availability data, when shown, is provided by{" "}
                <a href="https://www.justwatch.com/pl" target="_blank" rel="noopener">
                  JustWatch
                </a>
                . Availability varies by country and can change.
              </p>
            </>
          ),
        },
        {
          id: "contact",
          title: "Contact",
          content: (
            <p>
              Questions, corrections or a broken invite? Write to{" "}
              <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
            </p>
          ),
        },
      ]}
    />
  );
}

export function PrivacyPage() {
  usePageMetadata(ROUTE_METADATA.privacy);

  return (
    <LegalLayout
      eyebrow="Privacy"
      title="What we keep, and why."
      intro="This page explains the information watchlog needs to run the product, in plain language."
      sections={[
        {
          id: "what-we-collect",
          title: "What we collect",
          content: (
            <ul>
              <li>Account details: username, email address and password hash.</li>
              <li>
                Product activity: groups, watchlists, scores, lobby votes, picks and invitations.
              </li>
              <li>
                Technical data: request logs, IP address and error reports used to keep the service
                secure and working.
              </li>
            </ul>
          ),
        },
        {
          id: "how-we-use-it",
          title: "How we use it",
          content: (
            <ul>
              <li>To sign you in, run your groups and show the right room to the right people.</li>
              <li>To send transactional email such as verification and password resets.</li>
              <li>To prevent abuse, investigate errors and keep the service available.</li>
            </ul>
          ),
        },
        {
          id: "who-processes-it",
          title: "Who processes it",
          content: (
            <p>
              We use service providers for hosting, database and Redis infrastructure, and
              transactional email delivery. Movie metadata and images come from TMDB. Watch
              availability, when shown, comes from JustWatch via TMDB. We do not sell personal data.
            </p>
          ),
        },
        {
          id: "cookies",
          title: "Cookies",
          content: (
            <p>
              watchlog uses essential session and CSRF cookies. We do not use advertising cookies or
              third-party tracking cookies.
            </p>
          ),
        },
        {
          id: "your-choices",
          title: "Your choices",
          content: (
            <p>
              You can export your account data from account settings. To request deletion or
              correction, contact <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>. Guest
              sessions and abandoned rooms expire automatically.
            </p>
          ),
        },
        {
          id: "retention",
          title: "Retention",
          content: (
            <p>
              Account data is kept while your account is active. Guest sessions, invite tokens and
              operational logs are kept only as long as needed for security and normal operation.
            </p>
          ),
        },
      ]}
    />
  );
}

export function TermsPage() {
  usePageMetadata(ROUTE_METADATA.terms);

  return (
    <LegalLayout
      eyebrow="Terms"
      title="The house rules."
      intro="These are the basic rules for using watchlog."
      sections={[
        {
          id: "your-account",
          title: "Your account",
          content: (
            <p>
              Keep your credentials private and use an email address you control. You are
              responsible for activity under your account. Do not impersonate another person or
              create accounts to abuse the service.
            </p>
          ),
        },
        {
          id: "your-groups",
          title: "Your groups",
          content: (
            <p>
              Group names, watchlists, scores and invitations are created by members. Only share an
              invite with people you want in the group. Do not use watchlog to harass people or
              publish content you do not have the right to share.
            </p>
          ),
        },
        {
          id: "movie-data-and-availability",
          title: "Movie data and availability",
          content: (
            <p>
              Movie data and imagery are provided by TMDB. Watch availability, when shown, is
              provided by JustWatch and can change. watchlog does not guarantee that a title is
              available on a particular service or in a particular country.
            </p>
          ),
        },
        {
          id: "availability-of-the-service",
          title: "Availability of the service",
          content: (
            <p>
              watchlog is provided as-is while it is being built and operated. Features may change,
              and rooms or guest sessions may expire. We may suspend accounts that abuse the service
              or break these rules.
            </p>
          ),
        },
        {
          id: "contact",
          title: "Contact",
          content: (
            <p>
              Questions about these terms? Write to{" "}
              <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
            </p>
          ),
        },
      ]}
    />
  );
}
