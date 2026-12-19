import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Countdown } from "../experiment/Countdown";
import { PlayerChip } from "../ui/PlayerChip";
import { errorMessage, request, type RunDetail } from "./api";
import { BotSettingsSummary } from "./BotSettings";
import { dateTime, ErrorNotice, Settings, Status } from "./shared";
import { useAdminData } from "./useAdminData";

const isLive = (run: RunDetail) => run.status === "waiting" || run.status === "running";
const DECISIONS = { vote2: "Decided by round 2 votes", vote1: "Decided by round 1 votes", random: "Decided by a random tie-break" };

type Role = "human" | "ai";
// Every place a player is named on this page also says whether that seat is a
// person or a bot, so the admin never has to look it up in the seat list.
const Roles = createContext<Record<string, Role>>({});

function RoleBadge({ role }: { role: Role }) {
  return <span className={`admin-role is-${role}`}>{role === "ai" ? "Bot" : "Person"}</span>;
}

function Player({ label }: { label: string }) {
  const role = useContext(Roles)[label];
  return <span className="admin-player"><PlayerChip label={label} /><span>{label}</span>{role && <RoleBadge role={role} />}</span>;
}

function Chat({ messages, live }: { messages: RunDetail["messages"]; live: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [following, setFollowing] = useState(true);
  const last = messages.at(-1)?.number;
  useLayoutEffect(() => {
    if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [last, messages.length]);
  function toLatest() {
    follow.current = true; setFollowing(true);
    if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }
  const rounds = [...new Set(messages.map(message => message.round))].sort((a, b) => a - b);
  return <section className="card admin-chat">
    <div className="admin-section-head"><h2>Conversation <span className="admin-count">{messages.length}</span></h2><span className="admin-muted">{live ? "Live feed" : "Transcript"}</span></div>
    <div className="admin-chat-scroll" ref={viewport} tabIndex={0} role="region" aria-label="Conversation by round" onScroll={event => {
      const element = event.currentTarget;
      follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 48;
      setFollowing(follow.current);
    }}>
      {messages.length === 0 && <p className="admin-empty">{live ? "Messages will appear when participants begin the discussion." : "No messages were recorded in this run. Open another run from the room history."}</p>}
      {rounds.map(round => <section key={round} className="admin-chat-round" aria-label={`Round ${round}`}>
        <h3 className="admin-round-divider">Round {round}</h3>
        {messages.filter(message => message.round === round).map(message => <article className={`admin-message is-${message.role}`} key={message.number}>
          <div className="admin-message-head"><Player label={message.author} />
            {message.role === "ai" && <span className="admin-bot-tag" title={message.source === "scripted" ? "Scripted fallback line" : "Written by the language model"}>{message.source === "scripted" ? "scripted line" : "model reply"}</span>}
            <time dateTime={new Date(message.ts).toISOString()} title={dateTime(message.ts)}>{new Date(message.ts).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>
          </div>
          <p>{message.text}</p>
        </article>)}
      </section>)}
    </div>
    {!following && <button className="admin-chat-jump" onClick={toLatest}>Jump to latest message ↓</button>}
  </section>;
}

function Ballots({ run }: { run: RunDetail }) {
  const seats = run.config.humans + run.config.ai;
  return <section className="card admin-panel admin-ballots">
    <h2>Ballots & totals</h2>
    {[1, 2].map(round => {
      const votes = run.votes.filter(vote => vote.round === round);
      const active = votes.filter(vote => !vote.voided);
      const totals = round === 1 ? run.totals.round1 : run.totals.round2;
      return <section className="admin-ballot-round" key={round} aria-label={`Round ${round} ballots`}>
        <div className="admin-section-head"><h3>Round {round}</h3><span className="admin-muted">{active.length} / {seats} voted</span></div>
        {votes.length === 0 ? <p className="admin-muted">{isLive(run) ? "Ballots will appear as players vote." : "No ballots recorded."}</p> : <ul className="admin-ballot-list">
          {votes.map((vote, index) => <li className={vote.voided ? "is-voided" : ""} key={`${vote.voter}-${vote.ts}-${index}`}>
            <span className="admin-ballot-pair"><Player label={vote.voter} /><span className="admin-vote-arrow" aria-label="voted for">→</span><Player label={vote.target} /></span>
            {vote.voided && <small>Voided</small>}
          </li>)}
        </ul>}
        {totals !== null ? <div className="admin-totals" aria-label={`Round ${round} totals`}>
          {Object.entries(totals).map(([label, total]) => <div className="admin-total" key={label}>
            <Player label={label} /><meter min={0} max={seats} value={total} aria-label={`${label}: ${total} votes`} /><strong>{total}</strong>
          </div>)}
        </div> : <p className="admin-total-note">{isLive(run) ? "Totals available after voting closes." : "Voting did not close in this round."}</p>}
      </section>;
    })}
  </section>;
}

export function RunPage({ id }: { id: string }) {
  const [action, setAction] = useState<"end-phase" | "restart-round" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [restartTarget, setRestartTarget] = useState<string | null>(null);
  const actionLock = useRef(false);
  const path = `/sessions/${encodeURIComponent(id)}`;
  const { snapshot, error, loading, refresh } = useAdminData<RunDetail>(path, 1000, isLive, action !== null);
  const run = snapshot?.data;
  const phaseKey = run ? `${run.phase_seq}:${run.round}:${run.deadline}:${run.status}` : "";
  useEffect(() => { setRestartTarget(null); }, [phaseKey]);

  async function control(command: "end-phase" | "restart-round") {
    if (!run?.can_control || run.status !== "running" || actionLock.current || error || loading) return;
    if (command === "restart-round" && restartTarget !== phaseKey) return;
    actionLock.current = true; setAction(command); setActionError(null); setRestartTarget(null);
    try { await request<void>(`${path}/${command}`, { method: "POST" }); }
    catch (reason) { setActionError(errorMessage(reason)); }
    finally { actionLock.current = false; setAction(null); refresh(); }
  }

  if (!run || !snapshot) return <div className="stage-enter">
    <a className="admin-back" href="#/admin">← Rooms</a><ErrorNotice message={error} />
    <div className="card admin-panel"><p role="status">{loading ? "Loading run…" : "The run could not be loaded."}</p><button className="btn btn-secondary" onClick={refresh} disabled={loading}>Retry</button></div>
  </div>;

  const live = isLive(run);
  const controllable = run.can_control && run.status === "running" && ["discussion", "voting"].includes(run.phase);
  const connected = run.participants.filter(participant => participant.role === "human" && participant.connected).length;
  const joined = run.participants.filter(participant => participant.role === "human" && participant.claimed).length;
  const offset = run.server_time - (snapshot.startedAt + snapshot.receivedAt) / 2;
  const roles: Record<string, Role> = Object.fromEntries(run.participants.map(participant => [participant.label, participant.role]));
  const duration = run.phase === "discussion" ? run.config.chat_seconds * 1000 : run.phase === "voting" ? run.config.vote_seconds * 1000 : null;

  return <Roles.Provider value={roles}><div className="stage-enter">
    <a className="admin-back" href={run.room ? `#/admin/rooms/${run.room.id}` : "#/admin"}>← {run.room?.name ?? "Rooms"}</a>
    <div className="admin-page-head"><div><span className="admin-eyebrow">{run.room?.name ?? "Run history"} <span className="admin-run-id">/ {run.id.slice(0, 8)}</span></span><h1>Run monitor</h1></div><Status status={run.status} /></div>
    <ErrorNotice message={error ? `${error} Showing the last received state.` : null} />
    <ErrorNotice message={actionError} />
    <section className="card admin-panel admin-run-bar">
      <div className="admin-phase"><span className="admin-eyebrow">{run.round !== null ? `Round ${run.round} of 2` : run.status === "waiting" ? "Before the first round" : "Run outcome"}</span><h2 className="admin-capitalize">{run.phase}</h2><span className="admin-muted">{run.status === "waiting" ? `${joined} / ${run.config.humans} people joined` : `${connected} / ${run.config.humans} people connected`}</span></div>
      {live && run.deadline !== null && <Countdown key={`${id}:${phaseKey}`} deadline={run.deadline} offset={offset} length={duration} size="sm" />}
      <div className="admin-run-controls">
        {controllable && <div className="admin-actions">
          <button className="btn btn-primary" disabled={action !== null || loading || !!error || restartTarget !== null} onClick={() => void control("end-phase")}>{action === "end-phase" ? "Ending phase…" : "End phase now"}</button>
          <button className="btn btn-secondary" disabled={action !== null || loading || !!error} onClick={() => setRestartTarget(phaseKey)}>{action === "restart-round" ? "Restarting…" : "Restart round"}</button>
        </div>}
        <div className="admin-sync"><span>{live ? "Updated" : "Loaded"} {new Date(snapshot.receivedAt).toLocaleTimeString()}</span><button className="admin-text-button" onClick={() => { setActionError(null); refresh(); }} disabled={loading || action !== null}>Refresh</button></div>
      </div>
      {restartTarget !== null && controllable && <div className="admin-confirm" role="group" aria-label="Confirm restart">
        <div><strong>Restart round {run.round}?</strong><p>This returns to discussion and voids this round’s ballots. Existing chat stays visible.</p></div>
        <div className="admin-actions"><button className="btn btn-secondary" autoFocus onClick={() => setRestartTarget(null)}>Cancel</button><button className="btn btn-primary" disabled={action !== null || loading || !!error || restartTarget !== phaseKey} onClick={() => void control("restart-round")}>Yes, restart round</button></div>
      </div>}
    </section>
    {run.winner && <section className="card admin-winner"><PlayerChip label={run.winner} size="lg" /><div><span className="admin-eyebrow">Winner</span><h2>{run.winner} {roles[run.winner] && <RoleBadge role={roles[run.winner]} />}</h2></div><p>{run.decided_by ? DECISIONS[run.decided_by] : "Winner recorded"}</p></section>}
    {run.status === "waiting" && <p className="admin-state-note">Waiting for all human seats to be claimed. {run.room ? "Share the room’s invite link to bring in participants." : "Participants can join using this room’s invite code."}</p>}
    {run.status === "abandoned" && <p className="admin-state-note">This run was abandoned. Its recorded activity is below; open the room to start or monitor another run.</p>}
    <section className="card admin-panel admin-seats">
      <div className="admin-section-head"><h2>Seats <span className="admin-count">{run.config.humans + run.config.ai}</span></h2><span className="admin-role-legend"><RoleBadge role="human" /> {run.config.humans} <RoleBadge role="ai" /> {run.config.ai}</span></div>
      <div className="admin-seat-grid">{run.participants.map(participant => <div className={`admin-seat is-${participant.role}`} key={participant.label}>
        <Player label={participant.label} />
        <span className={`admin-connection${participant.connected ? " is-connected" : ""}`}><i aria-hidden="true" />{participant.connected ? "Connected" : participant.role === "ai" ? "No socket" : participant.claimed ? "Disconnected" : "Unclaimed"}</span>
      </div>)}</div>
      {run.participants.length === 0 && <p className="admin-muted">Seats will appear when the run is initialized.</p>}
    </section>
    <div className="admin-monitor-grid"><Chat messages={run.messages} live={live} /><Ballots run={run} /></div>
    <details className="card admin-panel admin-run-details"><summary>Run settings & timing</summary><Settings settings={run.config} /><BotSettingsSummary bot={run.config.bot} /><p className="admin-muted">Self-voting {run.config.allow_self_vote ? "allowed" : "disabled"} · Created {dateTime(run.created_at)}{run.completed_at !== null && ` · Ended ${dateTime(run.completed_at)}`}</p></details>
  </div></Roles.Provider>;
}
