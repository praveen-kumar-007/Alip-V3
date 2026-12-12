import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import * as ep from "../api/endpoints";
import { useAuth } from "../auth";
import { PageHeader } from "../components/kit";
import { ErrorNote, Field } from "../components/ui";

export function ChangePasswordPage() {
  const { user, forget } = useAuth();
  const navigate = useNavigate();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const mismatch = again !== "" && next !== again;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (mismatch || !next) return;
    setBusy(true);
    setError(null);
    ep.changePassword(current, next)
      .then(() => {
        // the server has ended every session of this user; sign in again with the new password
        forget();
        navigate("/signin", { replace: true, state: { notice: "Password changed. Sign in again with the new password." } });
      })
      .catch((err: unknown) => {
        setError(err);
        setBusy(false);
      });
  }

  return (
    <div className="narrow">
      <PageHeader title="Change password" sub="After the change you are signed out everywhere and sign in again with the new password." />
      {user?.must_change_password && (
        <p className="notice" role="status">
          You must change your password before doing anything else.
        </p>
      )}
      <form className="card stack" onSubmit={submit}>
        <Field label="Current password">
          {(id) => <input id={id} type="password" autoComplete="current-password" required maxLength={256} value={current} onChange={(e) => setCurrent(e.target.value)} />}
        </Field>
        <Field label="New password" hint="The server checks the length and refuses a password that contains your user name.">
          {(id) => <input id={id} type="password" autoComplete="new-password" required maxLength={256} value={next} onChange={(e) => setNext(e.target.value)} />}
        </Field>
        <Field label="New password, again">
          {(id) => (
            <input id={id} type="password" autoComplete="new-password" required maxLength={256} value={again} aria-invalid={mismatch} onChange={(e) => setAgain(e.target.value)} />
          )}
        </Field>
        {mismatch && (
          <p className="error-inline" role="alert">
            The two new passwords are not the same.
          </p>
        )}
        <ErrorNote error={error} />
        <div className="row">
          <button type="submit" className="btn btn-primary" disabled={busy || mismatch || !current || !next || !again}>
            {busy ? "Changing…" : "Change password"}
          </button>
        </div>
      </form>
    </div>
  );
}
