import { useCallback, useEffect, useReducer, useRef } from "react";
import {
  ApiError,
  clearToken,
  join,
  leave,
  readRoomCode,
  readToken,
  releaseSeat,
  rememberSeat,
} from "../session/api";
import { openSocket, type Socket } from "../realtime/socket";
import { rememberPhaseLength } from "./phaseClock";
import { initialState, reduce } from "./reducer";

function friendlyJoinError(err: unknown): { code: string | null; message: string } {
  if (err instanceof ApiError) {
    if (err.detail === "room_not_found") {
      return {
        code: "room_not_found",
        message: "No open room matches that invite code. Check the code or ask if the room is closed.",
      };
    }
    if (err.detail === "code_required") {
      return {
        code: "code_required",
        message: "Enter an invite code to join a room.",
      };
    }
    if (err.detail === "room_busy") {
      return { code: "room_busy", message: "This room is full right now. Try again in a few minutes." };
    }
    if (err.status === 429) {
      return { code: "too_many_attempts", message: "Too many attempts. Wait a minute and try again." };
    }
    return { code: err.detail, message: err.message };
  }
  return {
    code: null,
    message: err instanceof Error ? err.message : "Could not connect to the server.",
  };
}

export function useExperiment(code: string | null) {
  const [state, dispatch] = useReducer(reduce, initialState);
  const socket = useRef<Socket | null>(null);
  const mounted = useRef(true);
  const joinAttempt = useRef(0);
  const phaseSeq = useRef(0);
  const currentPhaseSeq = state.session?.phaseSeq ?? 0;
  phaseSeq.current = currentPhaseSeq;

  const phaseLength = state.session?.phaseLength ?? null;
  useEffect(() => {
    if (phaseLength !== null) rememberPhaseLength(currentPhaseSeq, phaseLength);
  }, [phaseLength, currentPhaseSeq]);

  const claim = useCallback(
    async (explicitCode?: string | null) => {
      const targetCode = explicitCode !== undefined ? explicitCode : code;
      const hadToken = readToken() !== null;
      if (!targetCode && !hadToken) {
        dispatch({ type: "idle" });
        return;
      }
      dispatch({ type: "joining" });
      const attempt = ++joinAttempt.current;
      try {
        const result = await join(targetCode);
        if (!mounted.current || attempt !== joinAttempt.current) {
          // Nobody is waiting for this answer any more: hand back a seat it created.
          if (!result.reclaimed) releaseSeat(result.seat.seat_token);
          return;
        }
        rememberSeat(result);
        const seat = result.seat;
        socket.current?.close();
        socket.current = openSocket(seat.seat_token, {
          onMessage: (message) => dispatch({ type: "server", message }),
          onSeatGone: () => {
            clearToken();
            dispatch({ type: "ended" });
          },
        });
        dispatch({ type: "joined" });
      } catch (err) {
        if (!mounted.current || attempt !== joinAttempt.current) return;
        if (err instanceof ApiError && err.detail === "code_required" && hadToken && !targetCode) {
          clearToken();
          dispatch({ type: "ended" });
          return;
        }
        const { code: errorCode, message } = friendlyJoinError(err);
        dispatch({ type: "error", code: errorCode, message });
      }
    },
    [code],
  );

  // No StrictMode in main.tsx: every socket open and close is a logged
  // connection event, so effects must not run twice. Never auto-join without
  // an invite code or a saved seat token.
  useEffect(() => {
    mounted.current = true;
    if (code || readToken()) {
      void claim(code);
    }
    return () => {
      mounted.current = false;
      socket.current?.close();
      socket.current = null;
    };
  }, [code, claim]);

  const rejoin = useCallback(async () => {
    // The stored code is the room this tab's seat really came from; a code in the
    // URL is ignored by the server whenever an existing seat is reclaimed.
    const targetCode = readRoomCode() ?? code;
    await claim(targetCode);
  }, [code, claim]);

  const leaveWaitingRoom = useCallback(async () => {
    socket.current?.mute(); // the server closes it when the seat is released
    try {
      await leave();
      socket.current?.close();
      socket.current = null;
      dispatch({ type: "left" });
    } catch (err) {
      dispatch({ type: "error", message: (err as Error).message });
    }
  }, []);

  const sendMessage = useCallback((text: string) => {
    socket.current?.send({ type: "message.send", text, expected_phase_seq: phaseSeq.current });
  }, []);

  const sendVote = useCallback((target: string) => {
    socket.current?.send({ type: "vote.submit", target, expected_phase_seq: phaseSeq.current });
  }, []);

  return { state, claim: rejoin, leaveWaitingRoom, sendMessage, sendVote };
}
