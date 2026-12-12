import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { BrandMark, Icon } from "../components/icons";
import { ErrorNote, Field, Loading } from "../components/ui";

export function SignInPage() {
  const { phase, user, signIn, startError } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const state = location.state as { from?: string; notice?: string } | null;
  const from = state?.from && state.from.startsWith("/") && !state.from.startsWith("//") ? state.from : "/";

  if (phase === "loading") return <Loading what="Checking your sign-in" />;
  if (phase === "in" && user) return <Navigate to={user.must_change_password ? "/change-password" : from} replace />;

  function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    signIn(username.trim(), password)
      .then((u) => navigate(u.must_change_password ? "/change-password" : from, { replace: true }))
      .catch((err: unknown) => {
        setError(err);
        setBusy(false);
      });
  }

  return (
    <main className="signin" id="main">
      <section className="signin-brand" aria-label="About this system">
        <div>
          <BrandMark />
          <h1>ALIP</h1>
          <p>Charge sheet analysis, version 3. It breaks a charge sheet into its parts, reads the seizure list and compares what the police wrote with what they supplied.</p>
        </div>
        <ul className="signin-points">
          <li>
            <Icon name="check" /> Every value is tied to its file and page.
          </li>
          <li>
            <Icon name="check" /> A machine suggests; a named person confirms.
          </li>
          <li>
            <Icon name="check" /> Every change is written to a record that cannot be edited.
          </li>
        </ul>
      </section>
      <section className="signin-form">
        <form className="card signin-card stack" onSubmit={submit} aria-labelledby="signin-title">
          <div>
            <h2 id="signin-title">Sign in</h2>
            <p className="muted">Use the user name and password your administrator gave you.</p>
          </div>
          {state?.notice && <p className="notice">{state.notice}</p>}
          {state?.from && !state.notice && !error && <p className="muted small">Sign in to continue to the screen you asked for.</p>}
          <Field label="User name">
            {(id) => <input id={id} autoComplete="username" required maxLength={80} value={username} onChange={(e) => setUsername(e.target.value)} autoFocus />}
          </Field>
          <Field label="Password">
            {(id) => (
              <span className="password-wrap">
                <input id={id} type={show ? "text" : "password"} autoComplete="current-password" required maxLength={256} value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" className="btn btn-small btn-quiet" aria-pressed={show} aria-label={show ? "Hide the password" : "Show the password"} onClick={() => setShow((s) => !s)}>
                  {show ? "Hide" : "Show"}
                </button>
              </span>
            )}
          </Field>
          <ErrorNote error={error ?? startError} />
          <button type="submit" className="btn btn-primary" disabled={busy || !username.trim() || !password}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <p className="muted small">Forgotten your password? An administrator can reset it; there is no reset by e-mail.</p>
        </form>
      </section>
    </main>
  );
}
