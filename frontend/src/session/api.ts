import { appPath } from "../urls.ts";

export type Seat = { seat_token: string; phase: string };

export class ApiError extends Error {
  status: number;
  detail: string | null;

  constructor(status: number, detail: string | null) {
    super(detail ?? `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

const TOKEN_KEY = "seatToken";
const ROOM_CODE_KEY = "roomCode";

// Per-tab seat token: sessionStorage is separate for every tab and survives refresh.
export function readToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function saveToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage unavailable: the seat just cannot be reclaimed after a refresh.
  }
}

export function clearToken(): void {
  saveToken(null);
}

// Remember the tab's room code so "Join again" / "Join a new run" still works after a refresh.
export function readRoomCode(): string | null {
  try {
    return sessionStorage.getItem(ROOM_CODE_KEY);
  } catch {
    return null;
  }
}

function saveRoomCode(code: string | null): void {
  try {
    if (code) sessionStorage.setItem(ROOM_CODE_KEY, code);
    else sessionStorage.removeItem(ROOM_CODE_KEY);
  } catch {
    // Storage unavailable.
  }
}

export function clearRoomCode(): void {
  saveRoomCode(null);
}

async function post(path: string, body: unknown): Promise<Response> {
  const res = await fetch(appPath(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail: string | null = null;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data?.detail === "string") detail = data.detail;
    } catch {
      // Response had no JSON body.
    }
    throw new ApiError(res.status, detail);
  }
  return res;
}

export type JoinResult = {
  seat: Seat;
  /** The code that was sent, normalized; null when only a token was sent. */
  code: string | null;
  /** True when the server gave back the seat this tab already held. */
  reclaimed: boolean;
};

const inflight = new Map<string, Promise<JoinResult>>();

// Claims a seat in the room for `code`, or reclaims this tab's seat when its token is
// still valid. Nothing is stored here: the caller decides with `rememberSeat` whether
// the answer is still wanted, so an abandoned request cannot change this tab's seat.
// Identical concurrent requests share one call.
export function join(code: string | null = null): Promise<JoinResult> {
  const normalized = code?.trim() ? code.trim().toUpperCase() : null;
  const sentToken = readToken();
  const key = `${sentToken ?? ""}|${normalized ?? ""}`;
  let request = inflight.get(key);
  if (!request) {
    request = post("/api/join", { seat_token: sentToken, code: normalized })
      .then((res) => res.json() as Promise<Seat>)
      .then((seat) => ({ seat, code: normalized, reclaimed: seat.seat_token === sentToken }))
      .finally(() => {
        inflight.delete(key);
      });
    inflight.set(key, request);
  }
  return request;
}

// A reclaimed seat keeps the room code it was issued with: the server ignored
// whatever code came with the request.
export function rememberSeat(result: JoinResult): void {
  saveToken(result.seat.seat_token);
  if (!result.reclaimed && result.code) saveRoomCode(result.code);
}

/** Best-effort release of a waiting seat by its token, without touching storage. */
export function releaseSeat(token: string): void {
  void post("/api/leave", { seat_token: token }).catch(() => undefined);
}

export async function leave(): Promise<void> {
  const token = readToken();
  if (token) await post("/api/leave", { seat_token: token });
  saveToken(null);
}
