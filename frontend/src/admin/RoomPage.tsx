import { useState, type FormEvent } from "react";
import {
  errorMessage,
  inviteLink,
  normalizeBotSettings,
  request,
  sameBotSettings,
  type BotSettings,
  type Room,
  type RoomResponse,
} from "./api";
import { BotSettingsFields } from "./BotSettings";
import { CopyInvite, dateTime, ErrorNotice, ExportControls, Settings, Status } from "./shared";
import { useAdminData } from "./useAdminData";

export function RoomPage({ id }: { id: string }) {
  const [busy, setBusy] = useState(false);
  const [botBusy, setBotBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [botError, setBotError] = useState<string | null>(null);
  const [botSaved, setBotSaved] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [botDraft, setBotDraft] = useState<BotSettings | null>(null);
  const path = `/rooms/${encodeURIComponent(id)}`;
  const { snapshot, error, loading, refresh, update } = useAdminData<RoomResponse>(path, 3000, undefined, busy || botBusy);
  const data = snapshot?.data;
  const serverBot = normalizeBotSettings(data?.room.bot);
  const currentBot = botDraft ?? serverBot;
  const botDirty = botDraft !== null && !sameBotSettings(
    { ...botDraft, custom_instruction: botDraft.custom_instruction.trim() },
    { ...serverBot, custom_instruction: serverBot.custom_instruction.trim() },
  );

  async function toggle() {
    if (!data || busy || botBusy) return;
    setBusy(true); setActionError(null);
    try {
      const updated = await request<Room>(path, { method: "PATCH", body: JSON.stringify({ is_open: !data.room.is_open }) });
      update(current => ({ ...current, room: updated }));
    } catch (reason) { setActionError(errorMessage(reason)); }
    finally { setBusy(false); }
  }

  async function saveBot(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data || botBusy || busy || !botDirty) return;
    setBotBusy(true); setBotError(null); setBotSaved(false);
    try {
      const payload = { ...currentBot, custom_instruction: currentBot.custom_instruction.trim() };
      const updated = await request<Room>(path, { method: "PATCH", body: JSON.stringify({ bot: payload }) });
      update(current => ({ ...current, room: updated }));
      setBotDraft(null);
      setBotSaved(true);
    } catch (reason) {
      setBotError(errorMessage(reason));
    } finally {
      setBotBusy(false);
    }
  }

  return <div className="stage-enter">
    <a className="admin-back" href="#/admin">← Rooms</a>
    <ErrorNotice message={error || actionError} />
    {!data ? <div className="card admin-panel"><p role="status">{loading ? "Loading room…" : "The room could not be loaded."}</p><button className="btn btn-secondary" onClick={refresh} disabled={loading}>Retry</button></div> : <>
      <div className="admin-page-head"><div><span className="admin-eyebrow">Room</span><h1>{data.room.name}</h1></div><Status status={data.room.is_open ? "open" : "closed"} /></div>
      <section className="card admin-panel">
        <div className="admin-room-settings"><Settings settings={data.room} />
          <div className="admin-actions">
            {data.room.live_run_id && <a className="btn btn-primary" href={`#/admin/runs/${data.room.live_run_id}`}>Watch live run →</a>}
            <button className="btn btn-secondary" onClick={() => void toggle()} disabled={busy || botBusy || loading || !!error}>{busy ? "Updating…" : data.room.is_open ? "Close room" : "Reopen room"}</button>
          </div>
        </div>
        <div className="admin-invite-strip">
          <div><span className="admin-eyebrow">Invite code</span><code className="admin-code">{data.room.code}</code></div>
          <input aria-label="Invite link" readOnly value={inviteLink(data.room.code)} onFocus={event => event.currentTarget.select()} />
          <CopyInvite code={data.room.code} />
        </div>
        <p className="admin-muted">{data.room.is_open ? `${data.room.waiting_humans} / ${data.room.humans} people waiting. Closing the room prevents new joins.` : "This room is closed to new joins. Reopen it to use the invite code again."}</p>
      </section>
      <section className="card admin-panel admin-bot-card">
        <div className="admin-section-head">
          <h2>Bot behaviour</h2>
          {botDirty
            ? <span className="admin-bot-pill is-custom">Unsaved changes</span>
            : botSaved
              ? <span className="admin-bot-pill is-saved" role="status">Saved</span>
              : !data.room.bot && <span className="admin-muted">Defaults</span>}
        </div>
        <p className="admin-muted admin-bot-note">Changes apply to the next run created in this room, not to a run already waiting or running.{data.room.ai === 0 ? " This room has 0 bots." : ""}</p>
        <form className="admin-form" onSubmit={event => void saveBot(event)}>
          <fieldset disabled={botBusy}>
            <BotSettingsFields
              value={currentBot}
              disabled={botBusy}
              layout="grid"
              models={data.bot_models}
              defaultModel={data.bot_default_model}
              onChange={next => {
                setBotSaved(false);
                setBotError(null);
                setBotDraft(sameBotSettings(next, serverBot) ? null : next);
              }}
            />
            <ErrorNotice message={botError} />
            <div className="admin-actions">
              <button type="submit" className="btn btn-primary" disabled={!botDirty || botBusy || busy || loading || !!error}>{botBusy ? "Saving…" : "Save bot behaviour"}</button>
              {botDirty && <button type="button" className="btn btn-secondary" disabled={botBusy} onClick={() => { setBotDraft(null); setBotError(null); }}>Discard</button>}
            </div>
          </fieldset>
        </form>
      </section>
      <section className="card admin-panel admin-history">
        <div className="admin-section-head">
          <h2>Runs <span className="admin-count">{data.runs.length}</span></h2>
          <div className="admin-actions">
            <ExportControls label="Download room data" roomId={data.room.id} onError={setExportError} />
            <button className="admin-text-button" onClick={() => { setActionError(null); setExportError(null); refresh(); }} disabled={loading || busy || botBusy}>Refresh</button>
          </div>
        </div>
        <ErrorNotice message={exportError} />
        {data.runs.length === 0 ? <p className="admin-empty">No runs yet. {data.room.is_open ? "Share the invite link to bring in the first participants." : "Reopen this room and share its invite link to start a run."}</p> : (
          <div className="admin-table-wrap"><table className="admin-table">
            <caption className="sr-only">Run history for {data.room.name}</caption>
            <thead><tr><th scope="col">Started</th><th scope="col">Status</th><th scope="col">Phase</th><th scope="col">People</th><th scope="col">Winner</th></tr></thead>
            <tbody>{data.runs.map(run => <tr key={run.id}>
              <td><a href={`#/admin/runs/${run.id}`}><time dateTime={new Date(run.created_at).toISOString()}>{dateTime(run.created_at)}</time><span className="admin-run-id">{run.id.slice(0, 8)} →</span></a></td>
              <td><Status status={run.status} /></td>
              <td><span className="admin-capitalize">{run.phase}</span>{run.round !== null && <small className="admin-block">Round {run.round}</small>}</td>
              <td>{run.humans_joined} / {run.humans}</td><td>{run.winner ?? "—"}</td>
            </tr>)}</tbody>
          </table></div>
        )}
      </section>
    </>}
  </div>;
}
