import { useState, type FormEvent } from "react";
import {
  errorMessage,
  filterRooms,
  normalizeBotSettings,
  request,
  sameBotSettings,
  type BotModel,
  type BotSettings,
  type Room,
  type RoomFilter,
  type RoomsResponse,
} from "./api";
import { BotSettingsFields } from "./BotSettings";
import { CopyInvite, ErrorNotice, ExportControls, Settings, Status } from "./shared";
import { useAdminData } from "./useAdminData";

const FILTERS: readonly { value: RoomFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "open", label: "Open" },
  { value: "closed", label: "Closed" },
  { value: "live", label: "Live" },
];

function CreateRoom({
  defaults,
  botDefaults,
  limits,
  models,
  defaultModel,
}: Pick<RoomsResponse, "defaults" | "limits"> & {
  botDefaults: BotSettings; models?: BotModel[]; defaultModel?: string | null;
}) {
  const [values, setValues] = useState({ name: "", ...defaults });
  const [bot, setBot] = useState<BotSettings>(() => ({ ...botDefaults }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const botCustomised = !sameBotSettings(bot, botDefaults);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const name = values.name.trim();
    if (!name) { setError("Give this room a name."); return; }
    if (values.humans + values.ai < limits.min_seats) {
      setError(`Add at least ${limits.min_seats} seats in total.`); return;
    }
    setBusy(true); setError(null);
    try {
      const room = await request<Room>("/rooms", {
        method: "POST",
        body: JSON.stringify({
          ...values,
          name,
          bot: { ...bot, custom_instruction: bot.custom_instruction.trim() },
        }),
      });
      window.location.hash = `/admin/rooms/${room.id}`;
    } catch (reason) { setError(errorMessage(reason)); }
    finally { setBusy(false); }
  }
  const fields = [
    { key: "humans", title: "People", min: 1, max: limits.max_humans },
    { key: "ai", title: "Bots", min: 0, max: limits.max_ai },
    { key: "chat_seconds", title: "Discussion · seconds", min: 5, max: 600 },
    { key: "vote_seconds", title: "Voting · seconds", min: 5, max: 300 },
  ] as const;
  return <section className="card admin-panel admin-create">
    <h2>New room</h2>
    <form className="admin-form" onSubmit={event => void submit(event)}>
      <fieldset disabled={busy}>
        <label>Room name<input value={values.name} maxLength={60} required onChange={event => setValues({ ...values, name: event.target.value })} /></label>
        <div className="admin-fields">
          {fields.map(field => <label key={field.key}>{field.title}
            <input type="number" min={field.min} max={field.max} step={1} required value={Number.isNaN(values[field.key]) ? "" : values[field.key]} onChange={event => setValues({ ...values, [field.key]: event.target.valueAsNumber })} />
          </label>)}
        </div>
        <details className="admin-bot-details">
          <summary>
            <span>Bot behaviour</span>
            <span className={`admin-bot-pill${botCustomised ? " is-custom" : ""}`}>{botCustomised ? "Customised" : "Defaults"}</span>
          </summary>
          <div className="admin-bot-details-body">
            {values.ai === 0 && <p className="admin-muted">This room has 0 bots.</p>}
            <BotSettingsFields value={bot} onChange={setBot} disabled={busy} layout="stack" models={models} defaultModel={defaultModel} />
          </div>
        </details>
        <p className="admin-muted">At least {limits.min_seats} seats. Each invite starts or joins a run.</p>
        <ErrorNotice message={error} />
        <button className="btn btn-primary" disabled={busy}>{busy ? "Creating…" : "Create room"}</button>
      </fieldset>
    </form>
  </section>;
}

export function Rooms() {
  const { snapshot, error, loading, refresh } = useAdminData<RoomsResponse>("/rooms", 5000);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<RoomFilter>("all");
  const [exportError, setExportError] = useState<string | null>(null);
  const data = snapshot?.data;
  const filtered = data ? filterRooms(data.rooms, query, filter) : [];
  const hasFilter = query.trim() !== "" || filter !== "all";
  return <div className="stage-enter">
    <div className="admin-page-head">
      <div><span className="admin-eyebrow">Experiment control</span><h1>Rooms</h1></div>
      <div className="admin-head-actions">
        <ExportControls label="Download everything" onError={setExportError} />
        <button className="btn btn-secondary" onClick={() => { setExportError(null); refresh(); }} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button>
      </div>
    </div>
    <ErrorNotice message={error || exportError} />
    {!data ? <p className="admin-empty" role="status">{loading ? "Loading rooms…" : "Use Refresh to try loading rooms again."}</p> : <div className="admin-dashboard">
      <CreateRoom defaults={data.defaults} botDefaults={normalizeBotSettings(data.bot_defaults)} limits={data.limits} models={data.bot_models} defaultModel={data.bot_default_model} />
      <section className="admin-room-list" aria-label="Rooms">
        <div className="admin-section-head">
          <h2>Your rooms</h2>
          <span className="admin-muted" role="status" aria-live="polite">
            {hasFilter
              ? `${filtered.length} of ${data.rooms.length} ${data.rooms.length === 1 ? "room" : "rooms"}`
              : `${data.rooms.length} total`}
          </span>
        </div>
        {data.rooms.length > 0 && <div className="admin-room-toolbar">
          <div className="admin-search">
            <input
              type="search"
              aria-label="Search rooms by name or invite code"
              placeholder="Search by name or invite code…"
              value={query}
              onChange={event => setQuery(event.target.value)}
            />
            {query && <button type="button" className="admin-search-clear" onClick={() => setQuery("")}>Clear</button>}
          </div>
          <div className="admin-filter-group" role="group" aria-label="Filter rooms">
            {FILTERS.map(item => (
              <button
                key={item.value}
                type="button"
                className={`admin-filter-pill${filter === item.value ? " is-active" : ""}`}
                aria-pressed={filter === item.value}
                onClick={() => setFilter(item.value)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>}
        {data.rooms.length === 0 && <div className="card admin-panel admin-empty">No rooms yet. Create a room, then share its invite link with your participants.</div>}
        {data.rooms.length > 0 && filtered.length === 0 && <div className="card admin-panel admin-empty admin-empty-search">
          <p>No rooms match {query.trim() ? `“${query.trim()}”` : "this filter"}. Clear the search or switch the filter to All to see every room.</p>
          <button type="button" className="btn btn-secondary" onClick={() => { setQuery(""); setFilter("all"); }}>Clear search & filter</button>
        </div>}
        {filtered.map(room => <article className="card admin-panel admin-room-card" key={room.id}>
          <div className="admin-section-head">
            <h2><a href={`#/admin/rooms/${room.id}`}>{room.name}</a></h2>
            <Status status={room.is_open ? "open" : "closed"} />
          </div>
          <div className="admin-room-meta"><code className="admin-code">{room.code}</code><span>{room.run_count} {room.run_count === 1 ? "run" : "runs"}</span>
            {room.live_run_id && <a className="admin-live-link" href={`#/admin/runs/${room.live_run_id}`}><Status status="running" /> Watch run →</a>}
          </div>
          <Settings settings={room} />
          <div className="admin-card-foot"><span className="admin-muted">{room.waiting_humans} / {room.humans} people waiting</span><CopyInvite code={room.code} /></div>
        </article>)}
      </section>
    </div>}
  </div>;
}
