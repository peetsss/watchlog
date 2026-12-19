import { ArrowRight, Eye, EyeOff, Loader2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { Button } from "../components/Button";
import { PublicFooter } from "../components/PublicFooter";
import { SessionError, SessionLoading } from "../components/RequireMember";
import { SkipLink } from "../components/SkipLink";
import { Wordmark } from "../components/Wordmark";
import { authMessage } from "../lib/auth-messages";
import { validateAuth } from "../lib/auth-validation";
import { cx } from "../lib/cx";
import { ROUTE_METADATA } from "../lib/page-metadata";
import { readNext } from "../lib/redirect";
import { stills } from "../lib/stills";
import { tmdbImageUrl } from "../lib/tmdb-image";
import { usePageMetadata } from "../lib/usePageMetadata";
import { useSession } from "../state/Session";
import { useToast } from "../state/Toast";
import "./auth.css";

type Mode = "signin" | "register";

export function AuthPage() {
  usePageMetadata(ROUTE_METADATA.auth);
  const { status, signIn, register, signingOut } = useSession();
  const { showToast } = useToast();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const next = readNext(params.get("next"));

  const [mode, setMode] = useState<Mode>("signin");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (status === "loading") return <SessionLoading />;
  if (status === "error") return <SessionError />;
  if (signingOut) return <SessionLoading label="Signing out…" />;
  if (status === "member") return <Navigate to={next} replace />;

  const switchMode = (nextMode: Mode) => {
    if (busy || nextMode === mode) return;
    if (nextMode === "register") {
      const identifier = username.trim();
      if (!email.trim() && identifier.includes("@")) {
        setEmail(identifier);
        setUsername("");
      }
    } else if (!username.trim() && email.trim()) {
      setUsername(email.trim());
      setEmail("");
    }
    setMode(nextMode);
    setPassword("");
    setConfirm("");
    setError(null);
    setShowPassword(false);
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;

    const problem = validateAuth({ mode, username, email, password, confirm });
    if (problem) {
      setError(problem);
      return;
    }

    setError(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        await signIn(username.trim(), password);
      } else {
        await register(username.trim(), email.trim(), password);
        showToast("Check your inbox to confirm your watchlog email.");
      }
      navigate(next, { replace: true });
    } catch (submitError) {
      setError(authMessage(submitError));
    } finally {
      setBusy(false);
    }
  };

  const isRegister = mode === "register";

  return (
    <div className="auth-page">
      <SkipLink />
      <header className="auth-top">
        <Wordmark />
        <span className="auth-top-note">Members' entrance</span>
      </header>
      <main className="auth-main" id="main-content" tabIndex={-1}>
        <div className="auth-layout">
          <section className="auth-card" aria-labelledby="auth-title">
            <p className="eyebrow">A quieter place for movie people</p>
            <h1 className="display auth-title" id="auth-title">
              {isRegister ? (
                <>
                  Pull up a <em>chair</em>.
                </>
              ) : (
                <>
                  Your seat is <em>waiting</em>.
                </>
              )}
            </h1>
            <p className="lede auth-lede">
              {isRegister
                ? "One account keeps every club, score and late-night pick in one place."
                : "Sign in to your clubs, watchlists and tonight's pick."}
            </p>

            <div className="auth-tabs" role="tablist" aria-label="Account">
              <button
                type="button"
                role="tab"
                aria-selected={!isRegister}
                className={cx("auth-tab", !isRegister && "is-active")}
                onClick={() => switchMode("signin")}
              >
                Sign in
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={isRegister}
                className={cx("auth-tab", isRegister && "is-active")}
                onClick={() => switchMode("register")}
              >
                Create account
              </button>
            </div>

            <form className="auth-form" onSubmit={handleSubmit} noValidate>
              <label className="field-label" htmlFor="auth-username">
                {isRegister ? "Username" : "Username or email"}
              </label>
              <input
                id="auth-username"
                className="text-input"
                type="text"
                autoComplete="username"
                aria-label={isRegister ? "Username" : "Username or email"}
                autoCapitalize="none"
                spellCheck={false}
                value={username}
                aria-invalid={Boolean(error) && !username.trim()}
                onChange={(event) => {
                  setUsername(event.target.value);
                  if (error) setError(null);
                }}
              />
              {isRegister ? (
                <p className="field-help">
                  3+ characters: letters, numbers, dots, dashes or underscores. This is what your
                  clubs will see.
                </p>
              ) : null}

              {isRegister ? (
                <>
                  <label className="field-label field-label-spaced" htmlFor="auth-email">
                    Email
                  </label>
                  <input
                    id="auth-email"
                    className="text-input"
                    type="email"
                    autoComplete="email"
                    aria-label="Email"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={email}
                    aria-invalid={Boolean(error) && !email.trim()}
                    onChange={(event) => {
                      setEmail(event.target.value);
                      if (error) setError(null);
                    }}
                  />
                  <p className="field-help">We'll send one confirmation link. No newsletters.</p>
                </>
              ) : null}

              <label className="field-label field-label-spaced" htmlFor="auth-password">
                Password
              </label>
              <div className="auth-password">
                <input
                  id="auth-password"
                  className="text-input"
                  type={showPassword ? "text" : "password"}
                  autoComplete={isRegister ? "new-password" : "current-password"}
                  aria-label="Password"
                  value={password}
                  aria-invalid={Boolean(error) && !password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    if (error) setError(null);
                  }}
                />
                <button
                  type="button"
                  className="auth-reveal"
                  onClick={() => setShowPassword((shown) => !shown)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                >
                  {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                </button>
              </div>
              {isRegister ? (
                <p className="field-help">At least 8 characters.</p>
              ) : (
                <p className="auth-forgot">
                  <Link to="/forgot-password" className="text-link">
                    Forgot password?
                  </Link>
                </p>
              )}

              {isRegister ? (
                <>
                  <label className="field-label field-label-spaced" htmlFor="auth-confirm">
                    Confirm password
                  </label>
                  <input
                    id="auth-confirm"
                    className="text-input"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    aria-label="Confirm password"
                    value={confirm}
                    aria-invalid={Boolean(error) && password !== confirm}
                    onChange={(event) => {
                      setConfirm(event.target.value);
                      if (error) setError(null);
                    }}
                  />
                </>
              ) : null}

              {error ? (
                <p className="field-error auth-error" role="alert">
                  {error}
                </p>
              ) : null}

              <Button type="submit" size="lg" className="auth-submit" disabled={busy}>
                {busy ? (
                  <>
                    <Loader2 className="spin" size={17} aria-hidden="true" />
                    {isRegister ? "Creating your account…" : "Signing in…"}
                  </>
                ) : (
                  <>
                    {isRegister ? "Create account" : "Sign in"}
                    <ArrowRight size={17} aria-hidden="true" />
                  </>
                )}
              </Button>
            </form>

            <p className="auth-note">
              {isRegister ? "Already have an account? " : "New to watchlog? "}
              <button
                type="button"
                className="text-button auth-switch"
                onClick={() => switchMode(isRegister ? "signin" : "register")}
              >
                {isRegister ? "Sign in instead" : "Create an account"}
              </button>
            </p>

            <p className="auth-guest-note">
              Just here for tonight?{" "}
              <Link to="/start" className="text-link">
                Start a movie night as a guest
              </Link>
              .
            </p>
          </section>

          <aside className="auth-visual" aria-hidden="true">
            <img
              className="auth-visual-image"
              src={tmdbImageUrl(stills.pastLives.backdrop, "w1280") ?? undefined}
              alt=""
              width={1600}
              height={900}
              loading="lazy"
              decoding="async"
              fetchPriority="low"
            />
            <div className="auth-visual-scrim" />
            <div className="auth-visual-copy">
              <span className="section-kicker">Tonight's plan</span>
              <p className="display">
                One room.
                <br />
                One shortlist.
                <br />
                <em>One pick.</em>
              </p>
              <span className="auth-visual-note">
                No group chat. No spreadsheet. Just the room.
              </span>
            </div>
            <div className="auth-visual-poster">
              <img
                src={tmdbImageUrl(stills.pastLives.poster, "w342") ?? undefined}
                alt=""
                width={96}
                height={144}
                loading="lazy"
                decoding="async"
                fetchPriority="low"
              />
              <span className="auth-visual-poster-caption">Past Lives · 2023</span>
            </div>
          </aside>
        </div>
      </main>
      <PublicFooter className="auth-foot" />
    </div>
  );
}
