import { useRef, useState } from "react";
import { downloadCsv, errorMessage, inviteLink, type ExportView, type RoomSettings, type Run } from "./api";

export function Status({ status }: { status: Run["status"] | "open" | "closed" }) {
  return <span className={`admin-status is-${status}`}><i aria-hidden="true" />{status === "running" ? "Live" : status}</span>;
}

export function ErrorNotice({ message }: { message: string | null }) {
  return message ? <p className="admin-error" role="alert">{message}</p> : null;
}

export function dateTime(timestamp: number): string {
  return new Date(timestamp).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function Settings({ settings }: { settings: RoomSettings }) {
  return <dl className="admin-settings">
    <div><dt>People</dt><dd>{settings.humans}</dd></div>
    <div><dt>Bots</dt><dd>{settings.ai}</dd></div>
    <div><dt>Discussion</dt><dd>{settings.chat_seconds}<small>s</small></dd></div>
    <div><dt>Voting</dt><dd>{settings.vote_seconds}<small>s</small></dd></div>
  </dl>;
}

export function CopyInvite({ code }: { code: string }) {
  const [message, setMessage] = useState("");
  const [fallback, setFallback] = useState(false);
  const link = inviteLink(code);
  async function copy() {
    try { await navigator.clipboard.writeText(link); setMessage("Invite link copied"); setFallback(false); }
    catch { setFallback(true); setMessage("Select and copy the invite link below."); }
  }
  return <div className="admin-invite">
    <button className="btn btn-secondary" onClick={() => void copy()}>Copy invite link</button>
    {message && <small role="status">{message}</small>}
    {fallback && <input aria-label="Invite link" readOnly value={link} onFocus={event => event.currentTarget.select()} />}
  </div>;
}

export function ExportControls({
  label,
  roomId,
  onError,
}: {
  label: string;
  roomId?: string;
  onError: (message: string | null) => void;
}) {
  const [busy, setBusy] = useState<ExportView | null>(null);
  const lock = useRef(false);
  async function start(view: ExportView) {
    if (lock.current) return;
    lock.current = true;
    setBusy(view);
    onError(null);
    try {
      await downloadCsv(view, roomId);
    } catch (reason) {
      onError(errorMessage(reason));
    } finally {
      lock.current = false;
      setBusy(null);
    }
  }
  const scope = roomId ? "this room's" : "all rooms'";
  return <div className="admin-export" role="group" aria-label={label}>
    <span className="admin-export-label">{label}</span>
    <div className="admin-export-buttons">
      <button
        type="button"
        className="btn btn-secondary"
        disabled={busy !== null}
        aria-busy={busy === "events"}
        aria-label={`Download ${scope} event log as CSV`}
        onClick={() => void start("events")}
      >
        {busy === "events" ? "Downloading…" : "Event log CSV"}
      </button>
      <button
        type="button"
        className="btn btn-secondary"
        disabled={busy !== null}
        aria-busy={busy === "runs"}
        aria-label={`Download ${scope} run summary as CSV`}
        onClick={() => void start("runs")}
      >
        {busy === "runs" ? "Downloading…" : "Run summary CSV"}
      </button>
    </div>
  </div>;
}
