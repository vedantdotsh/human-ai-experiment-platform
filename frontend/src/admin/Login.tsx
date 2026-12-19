import { useState, type FormEvent } from "react";
import { errorMessage, login } from "./api";
import { ErrorNotice } from "./shared";

export function Login() {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(null);
    try { await login(password); }
    catch (reason) { setError(errorMessage(reason)); }
    finally { setBusy(false); }
  }
  return <section className="card admin-panel admin-login stage-enter">
    <span className="admin-eyebrow">Experiment control</span>
    <h1>Admin sign in</h1>
    <form onSubmit={event => void submit(event)} className="admin-form">
      <label>Password<input type="password" autoComplete="current-password" autoFocus required value={password} onChange={event => setPassword(event.target.value)} disabled={busy} /></label>
      <ErrorNotice message={error} />
      <button className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  </section>;
}
