import { appPath } from "../urls.ts";

export type RoomSettings = {
  humans: number; ai: number; chat_seconds: number; vote_seconds: number;
};

export type BotTalkativeness = "quiet" | "normal" | "chatty";
export type BotTone = "casual" | "plain" | "polite";
export type BotMessageLength = "short" | "mixed" | "long";
export type BotReplySpeed = "slow" | "normal" | "fast";
export type BotStance = "neutral" | "pushes_self" | "backs_others";

export type BotSettings = {
  talkativeness: BotTalkativeness;
  tone: BotTone;
  message_length: BotMessageLength;
  reply_speed: BotReplySpeed;
  typos: boolean;
  stance: BotStance;
  custom_instruction: string;
  /** "" = server default model, "scripted" = no model, else a model id. */
  model: string;
};

export type BotModel = { id: string; label: string; provider: string; available: boolean; custom?: boolean };

export type AiSettings = {
  providers: { id: string; label: string; key_set: boolean; source: "saved" | "server" | null; hint: string }[];
  models: BotModel[];
  default_model: string;
};

export const BOT_INSTRUCTION_MAX = 300;

export const DEFAULT_BOT_SETTINGS: BotSettings = {
  talkativeness: "normal",
  tone: "casual",
  message_length: "short",
  reply_speed: "normal",
  typos: false,
  stance: "neutral",
  custom_instruction: "",
  model: "",
};

const TALKATIVENESS_VALUES: readonly BotTalkativeness[] = ["quiet", "normal", "chatty"];
const TONE_VALUES: readonly BotTone[] = ["casual", "plain", "polite"];
const MESSAGE_LENGTH_VALUES: readonly BotMessageLength[] = ["short", "mixed", "long"];
const REPLY_SPEED_VALUES: readonly BotReplySpeed[] = ["slow", "normal", "fast"];
const STANCE_VALUES: readonly BotStance[] = ["neutral", "pushes_self", "backs_others"];

function pickOption<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === "string" && (allowed as readonly string[]).includes(value) ? value as T : fallback;
}

export function normalizeBotSettings(
  raw?: Partial<Record<keyof BotSettings, unknown>> | null,
  fallback: BotSettings = DEFAULT_BOT_SETTINGS,
): BotSettings {
  if (!raw || typeof raw !== "object") return { ...fallback };
  const custom = typeof raw.custom_instruction === "string"
    ? clampInstruction(raw.custom_instruction)
    : fallback.custom_instruction;
  return {
    talkativeness: pickOption(raw.talkativeness, TALKATIVENESS_VALUES, fallback.talkativeness),
    tone: pickOption(raw.tone, TONE_VALUES, fallback.tone),
    message_length: pickOption(raw.message_length, MESSAGE_LENGTH_VALUES, fallback.message_length),
    reply_speed: pickOption(raw.reply_speed, REPLY_SPEED_VALUES, fallback.reply_speed),
    typos: typeof raw.typos === "boolean" ? raw.typos : fallback.typos,
    stance: pickOption(raw.stance, STANCE_VALUES, fallback.stance),
    custom_instruction: custom,
    model: typeof raw.model === "string" && raw.model.length <= 100 ? raw.model : fallback.model,
  };
}

export function sameBotSettings(a: BotSettings, b: BotSettings): boolean {
  return a.talkativeness === b.talkativeness
    && a.tone === b.tone
    && a.message_length === b.message_length
    && a.reply_speed === b.reply_speed
    && a.typos === b.typos
    && a.stance === b.stance
    && a.custom_instruction === b.custom_instruction
    && a.model === b.model;
}

export type Room = RoomSettings & {
  id: string; code: string; name: string; is_open: boolean; created_at: number;
  run_count: number; live_run_id: string | null; waiting_humans: number;
  bot?: BotSettings;
};

export type RoomFilter = "all" | "open" | "closed" | "live";

export function filterRooms(rooms: readonly Room[], query: string, filter: RoomFilter): Room[] {
  const trimmed = query.trim().toLowerCase();
  const codeQuery = trimmed.replace(/\s+/g, "");
  return rooms.filter(room => {
    if (filter === "open" && !room.is_open) return false;
    if (filter === "closed" && room.is_open) return false;
    if (filter === "live" && room.live_run_id === null) return false;
    if (!trimmed) return true;
    if (room.name.toLowerCase().includes(trimmed)) return true;
    return codeQuery.length > 0 && room.code.replace(/\s+/g, "").toLowerCase().includes(codeQuery);
  });
}

export type Run = {
  id: string; status: "waiting" | "running" | "completed" | "abandoned";
  phase: string; round: number | null; created_at: number; completed_at: number | null;
  humans: number; ai: number; humans_joined: number; winner: string | null;
};

export type RunDetail = {
  id: string; room: { id: string; name: string; code: string } | null;
  status: Run["status"]; phase: string; round: number | null; phase_seq: number;
  server_time: number; deadline: number | null;
  config: RoomSettings & { allow_self_vote: boolean; bot?: BotSettings };
  created_at: number; completed_at: number | null;
  winner: string | null; decided_by: "vote2" | "vote1" | "random" | null;
  can_control: boolean;
  participants: { label: string; role: "human" | "ai"; claimed: boolean; connected: boolean }[];
  messages: { number: number; author: string; role: "human" | "ai"; round: number; text: string; ts: number; source: "human" | "llm" | "scripted" }[];
  votes: { round: number; voter: string; target: string; ts: number; voided: boolean }[];
  totals: { round1: Record<string, number> | null; round2: Record<string, number> | null };
};

export type RoomsResponse = {
  defaults: RoomSettings;
  limits: { max_humans: number; max_ai: number; min_seats: number };
  bot_defaults?: BotSettings;
  bot_models?: BotModel[];
  bot_default_model?: string | null;
  rooms: Room[];
};
export type RoomResponse = {
  room: Room; runs: Run[]; bot_models?: BotModel[]; bot_default_model?: string | null;
};
export type ExportView = "events" | "runs";
type Credentials = { token: string; expires_at: number };
const TOKEN_KEY = "experiment.admin";
export const AUTH_CHANGED = "experiment:admin-auth";

export function getToken(): string | null {
  try {
    const stored = JSON.parse(sessionStorage.getItem(TOKEN_KEY) ?? "null") as Credentials | null;
    return stored && typeof stored.token === "string" && stored.expires_at > Date.now() ? stored.token : null;
  } catch {
    return null;
  }
}

export function logout() {
  try { sessionStorage.removeItem(TOKEN_KEY); } finally {
    window.dispatchEvent(new Event(AUTH_CHANGED));
  }
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

const ERRORS: Record<string, string> = {
  wrong_password: "That password is not correct.",
  unauthorized: "Your admin session has expired. Sign in again.",
  admin_disabled: "Admin access is switched off. Set ADMIN_PASSWORD on the server to enable it.",
  too_many_attempts: "Too many attempts. Wait a minute before trying again.",
  not_running: "This run is no longer running. Its latest state will appear below.",
};

async function readErrorDetail(response: Response): Promise<string> {
  const body = await response.json().catch(() => null) as { detail?: unknown } | null;
  return typeof body?.detail === "string" ? body.detail : "";
}

function handleUnauthorized(status: number, sentToken: string | null) {
  const currentToken = getToken();
  if (status === 401 && (currentToken === sentToken || currentToken === null)) logout();
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(appPath(`/api/admin${path}`), { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    handleUnauthorized(response.status, token);
    const detail = await readErrorDetail(response);
    throw new ApiError(response.status, ERRORS[detail] ?? (response.status === 404
      ? "This room or run could not be found. Return to Rooms to choose another."
      : detail || `Request failed (${response.status}). Please try again.`));
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

function cleanFilename(name: string): string {
  return name.replace(/[\\/\r\n\0]/g, "").trim();
}

export function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const extended = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)/i.exec(header);
  if (extended) {
    try {
      const decoded = cleanFilename(decodeURIComponent(extended[1].trim().replace(/^"(.*)"$/, "$1")));
      if (decoded) return decoded;
    } catch { /* fall through to plain filename */ }
  }
  const quoted = /filename\s*=\s*"((?:\\.|[^"\\])*)"/i.exec(header);
  if (quoted) {
    const cleaned = cleanFilename(quoted[1].replace(/\\(.)/g, "$1"));
    if (cleaned) return cleaned;
  }
  const plain = /filename\s*=\s*([^;\s]+)/i.exec(header);
  if (plain) {
    const cleaned = cleanFilename(plain[1]);
    if (cleaned) return cleaned;
  }
  return fallback;
}

export async function downloadCsv(view: ExportView, roomId?: string): Promise<string> {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const path = roomId
    ? `/rooms/${encodeURIComponent(roomId)}/export.csv?view=${encodeURIComponent(view)}`
    : `/export.csv?view=${encodeURIComponent(view)}`;
  const response = await fetch(appPath(`/api/admin${path}`), { headers, cache: "no-store" });
  if (!response.ok) {
    handleUnauthorized(response.status, token);
    const detail = await readErrorDetail(response);
    const notFoundMessage = roomId
      ? (detail === "room_not_found"
        ? "This room could not be found. Return to Rooms to choose another."
        : "Could not download CSV (404). This room may not exist or export is not available on the server.")
      : "CSV export is not available on this server (404).";
    throw new ApiError(response.status, ERRORS[detail] ?? (response.status === 404
      ? notFoundMessage
      : detail || `Download failed (${response.status}). Please try again.`));
  }
  const fallback = roomId ? `room-${view}.csv` : `experiment-${view}.csv`;
  const filename = filenameFromDisposition(response.headers.get("Content-Disposition"), fallback);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  return filename;
}

export async function login(password: string) {
  const credentials = await request<Credentials>("/login", { method: "POST", body: JSON.stringify({ password }) });
  sessionStorage.setItem(TOKEN_KEY, JSON.stringify(credentials));
  window.dispatchEvent(new Event(AUTH_CHANGED));
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Could not reach the server. Check your connection and try again.";
}

export function inviteLink(code: string): string {
  return `${window.location.origin}${appPath(`/?code=${encodeURIComponent(code)}`)}`;
}

// The server limits the instruction by characters (code points), so count and cut
// the same way here; cutting by UTF-16 units could split an emoji in half.
export function instructionLength(text: string): number {
  return Array.from(text).length;
}

export function clampInstruction(text: string): string {
  const chars = Array.from(text);
  return chars.length > BOT_INSTRUCTION_MAX ? chars.slice(0, BOT_INSTRUCTION_MAX).join("") : text;
}
