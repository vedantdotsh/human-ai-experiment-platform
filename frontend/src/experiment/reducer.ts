import type { ChatMessage, Results, ServerMessage, Totals } from "../realtime/socket";

export type Session = {
  phase: string;
  round: number | null;
  phaseSeq: number;
  deadline: number | null;
  ownLabel: string | null;
  /** Every seat label in slot order; empty until the run starts. */
  players: string[];
  messages: ChatMessage[];
  voteOptions: string[];
  /** Ballots cast so far in the active voting round; null outside voting. */
  ballotsCast: number | null;
  ownVote: string | null;
  vote1Totals: Totals | null;
  results: Results | null;
  /** Full length of the current phase in ms, known when this tab saw it start. */
  phaseLength: number | null;
  /** Increments on admin restarts so same-phase restarts re-trigger entry/timer state. */
  restartCount: number;
};

export type State = {
  status: "idle" | "joining" | "joined" | "left" | "ended" | "error";
  error: string | null;
  errorCode: string | null;
  session: Session | null;
  /** Server clock minus browser clock, refreshed with every server update. */
  clockOffset: number;
  notice: string | null;
};

export type Action =
  | { type: "idle" }
  | { type: "joining" }
  | { type: "joined" }
  | { type: "left" }
  | { type: "ended" }
  | { type: "error"; message: string; code?: string | null }
  | { type: "server"; message: ServerMessage };

export const initialState: State = {
  status: "idle",
  error: null,
  errorCode: null,
  session: null,
  clockOffset: 0,
  notice: null,
};

const REASONS: Record<string, string> = {
  chat_closed: "Chat is closed right now.",
  stale_phase: "That phase just ended.",
  too_late: "Time is up for this phase.",
  invalid_message: "Messages must be 1 to 500 characters.",
  voting_closed: "Voting is not open right now.",
  already_voted: "Your ballot is final; you have already voted.",
  invalid_vote: "That is not a valid vote.",
  self_vote_not_allowed: "You cannot vote for yourself.",
  too_fast: "You are sending messages too quickly. Wait a moment.",
};

export function reduce(state: State, action: Action): State {
  switch (action.type) {
    case "idle":
      return { ...initialState };
    case "joining":
      return { ...initialState, status: "joining" };
    case "joined":
      return { ...state, status: "joined", error: null, errorCode: null };
    case "left":
      return { ...initialState, status: "left" };
    case "ended":
      return { ...state, status: "ended", error: null, errorCode: null };
    case "error":
      return { ...state, status: "error", error: action.message, errorCode: action.code ?? null };
    case "server":
      return applyServer(state, action.message);
  }
}

function applyServer(state: State, message: ServerMessage): State {
  const clockOffset = "server_time" in message ? message.server_time - Date.now() : state.clockOffset;
  switch (message.type) {
    case "session.snapshot": {
      const samePhaseWindow =
        state.session?.phaseSeq === message.phase_seq &&
        state.session?.deadline === message.deadline;
      return {
        ...state,
        clockOffset,
        notice: null,
        session: {
          phase: message.phase,
          round: message.round,
          phaseSeq: message.phase_seq,
          deadline: message.deadline,
          ownLabel: message.own_label,
          players: message.players ?? [],
          messages: message.messages,
          voteOptions: message.vote_options ?? [],
          ballotsCast: message.ballots_cast,
          ownVote: message.own_vote,
          vote1Totals: message.vote1_totals,
          results: message.results,
          // A snapshot carries only the deadline, so keep the length seen at phase start.
          phaseLength: samePhaseWindow ? state.session!.phaseLength : null,
          restartCount: state.session?.restartCount ?? 0,
        },
      };
    }
    case "phase.changed": {
      if (!state.session) return state;
      const isRestart = message.restart === true;
      if (!isRestart && message.phase_seq <= state.session.phaseSeq) return state;
      return {
        ...state,
        clockOffset,
        notice: null,
        session: {
          ...state.session,
          phase: message.phase,
          round: message.round,
          phaseSeq: message.phase_seq,
          deadline: message.deadline,
          phaseLength:
            message.deadline === null ? null : Math.max(0, message.deadline - message.server_time),
          // Each voting round starts with no ballots; other phases show none.
          ballotsCast: message.phase === "voting" ? 0 : null,
          ownVote: null,
          // Going back to round 1 clears round 1 totals; restarting round 2 keeps them.
          vote1Totals: isRestart && message.phase_seq <= 2 ? null : state.session.vote1Totals,
          results: isRestart ? null : state.session.results,
          restartCount: isRestart ? state.session.restartCount + 1 : state.session.restartCount,
        },
      };
    }
    case "vote.recorded":
      return state.session ? { ...state, session: { ...state.session, ownVote: message.target } } : state;
    case "vote.progress":
      return state.session
        ? { ...state, session: { ...state.session, ballotsCast: message.ballots_cast } }
        : state;
    case "vote.summary":
      return state.session ? { ...state, session: { ...state.session, vote1Totals: message.totals } } : state;
    case "results.ready":
      return state.session
        ? {
            ...state,
            session: {
              ...state.session,
              results: { winner: message.winner, totals: message.totals },
            },
          }
        : state;
    case "message.created": {
      if (!state.session || state.session.messages.some((m) => m.number === message.number)) return state;
      const { type: _type, ...chat } = message;
      return { ...state, session: { ...state.session, messages: [...state.session.messages, chat] } };
    }
    case "action.rejected":
      return { ...state, notice: REASONS[message.reason] ?? "That action was not accepted." };
  }
}
