// Run with Node 24+: node --test src/admin/api.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  AUTH_CHANGED,
  ApiError,
  DEFAULT_BOT_SETTINGS,
  downloadCsv,
  filenameFromDisposition,
  filterRooms,
  getToken,
  inviteLink,
  login,
  normalizeBotSettings,
  request,
  sameBotSettings,
} from "./api.ts";

test("admin HTTP contract and session boundary", async t => {
  const saved = new Map(["window", "sessionStorage", "fetch"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const storage = new Map();
  const browser = Object.assign(new EventTarget(), { location: { origin: "https://experiment.example" } });
  Object.defineProperty(globalThis, "window", { configurable: true, value: browser });
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    getItem: key => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  } });
  t.after(() => {
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  });
  const authenticate = async (token = "test-token") => {
    globalThis.fetch = async () => Response.json({ token, expires_at: Date.now() + 60_000 });
    await login("test-password");
  };

  await t.test("login stores the token for this tab and protected calls attach it", async () => {
    globalThis.fetch = async (url, init) => {
      assert.equal(url, "/api/admin/login");
      assert.equal(init.method, "POST");
      assert.equal(init.headers.get("Content-Type"), "application/json");
      assert.deepEqual(JSON.parse(init.body), { password: "test-password" });
      return Response.json({ token: "token-one", expires_at: Date.now() + 60_000 });
    };
    await login("test-password");
    assert.equal(getToken(), "token-one");
    globalThis.fetch = async (url, init) => {
      assert.equal(url, "/api/admin/rooms");
      assert.equal(init.headers.get("Authorization"), "Bearer token-one");
      assert.equal(init.cache, "no-store");
      return Response.json({ rooms: [] });
    };
    assert.deepEqual(await request("/rooms"), { rooms: [] });
  });

  await t.test("204 controls do not attempt to decode an empty response", async () => {
    globalThis.fetch = async (url, init) => {
      assert.equal(url, "/api/admin/sessions/run-one/end-phase");
      assert.equal(init.method, "POST");
      return new Response(null, { status: 204 });
    };
    assert.equal(await request("/sessions/run-one/end-phase", { method: "POST" }), undefined);
  });

  await t.test("401 clears the session and notifies the login screen", async () => {
    await authenticate();
    let changes = 0;
    const changed = () => changes++;
    browser.addEventListener(AUTH_CHANGED, changed);
    globalThis.fetch = async () => Response.json({ detail: "unauthorized" }, { status: 401 });
    await assert.rejects(request("/rooms"), error => error instanceof ApiError && error.status === 401);
    assert.equal(getToken(), null);
    assert.equal(changes, 1);
    browser.removeEventListener(AUTH_CHANGED, changed);
  });

  await t.test("an older request cannot sign out a newly authenticated session", async () => {
    await authenticate("old-token");
    let finish;
    globalThis.fetch = () => new Promise(resolve => { finish = resolve; });
    const oldRequest = request("/rooms");
    await authenticate("new-token");
    finish(Response.json({ detail: "unauthorized" }, { status: 401 }));
    await assert.rejects(oldRequest, ApiError);
    assert.equal(getToken(), "new-token");
  });

  await t.test("a token that expires during a request still returns to login on 401", async () => {
    await authenticate();
    let changes = 0;
    const changed = () => changes++;
    browser.addEventListener(AUTH_CHANGED, changed);
    globalThis.fetch = async () => {
      storage.set("experiment.admin", JSON.stringify({ token: "test-token", expires_at: Date.now() - 1 }));
      return Response.json({ detail: "unauthorized" }, { status: 401 });
    };
    await assert.rejects(request("/rooms"), ApiError);
    assert.equal(changes, 1);
    assert.equal(storage.has("experiment.admin"), false);
    browser.removeEventListener(AUTH_CHANGED, changed);
  });

  await t.test("validation text is preserved; disabled, limited and conflicting actions are readable", async () => {
    for (const [status, detail, expected] of [
      [422, "At least 3 seats are required", "At least 3 seats are required"],
      [503, "admin_disabled", /switched off/],
      [429, "too_many_attempts", /Wait a minute/],
      [409, "not_running", /no longer running/],
    ]) {
      globalThis.fetch = async () => Response.json({ detail }, { status });
      await assert.rejects(request("/rooms"), error => {
        assert.equal(error.status, status);
        if (typeof expected === "string") assert.equal(error.message, expected);
        else assert.match(error.message, expected);
        return true;
      });
    }
  });

  await t.test("request cancellation reaches fetch", async () => {
    const controller = new AbortController();
    controller.abort();
    globalThis.fetch = async (_url, init) => { assert.equal(init.signal, controller.signal); init.signal.throwIfAborted(); };
    await assert.rejects(request("/rooms", { signal: controller.signal }), { name: "AbortError" });
  });

  await t.test("expired and malformed credentials are rejected; invite links use the origin", () => {
    storage.set("experiment.admin", JSON.stringify({ token: "expired", expires_at: Date.now() - 1 }));
    assert.equal(getToken(), null);
    storage.set("experiment.admin", "not JSON");
    assert.equal(getToken(), null);
    assert.equal(inviteLink("ABC234"), "https://experiment.example/?code=ABC234");
  });

  await t.test("CSV download sends bearer token, uses Content-Disposition filename and cleans up blob link", async () => {
    await authenticate("csv-token");
    const savedDoc = Object.getOwnPropertyDescriptor(globalThis, "document");
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    let clicked = null;
    let removed = false;
    let createdBlob = null;
    let revokedUrl = null;
    const fakeBody = {
      children: [],
      appendChild(el) { this.children.push(el); return el; },
    };
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: {
        body: fakeBody,
        createElement(tag) {
          assert.equal(tag, "a");
          return {
            href: "",
            download: "",
            style: {},
            click() { clicked = { href: this.href, download: this.download }; },
            remove() { removed = true; },
          };
        },
      },
    });
    URL.createObjectURL = blob => { createdBlob = blob; return "blob:test-csv"; };
    URL.revokeObjectURL = url => { revokedUrl = url; };

    try {
      globalThis.fetch = async (url, init) => {
        assert.equal(url, "/api/admin/export.csv?view=events");
        assert.equal(init.headers.get("Authorization"), "Bearer csv-token");
        assert.equal(init.cache, "no-store");
        return new Response("\ufeffroom_name\nAlpha\n", {
          status: 200,
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="all-events-2026.csv"',
          },
        });
      };
      const name = await downloadCsv("events");
      assert.equal(name, "all-events-2026.csv");
      assert.deepEqual(clicked, { href: "blob:test-csv", download: "all-events-2026.csv" });
      assert.equal(removed, true);
      assert.deepEqual([...new Uint8Array(await createdBlob.arrayBuffer()).slice(0, 3)], [0xef, 0xbb, 0xbf]);
      assert.equal(await createdBlob.text(), "room_name\nAlpha\n");
      await new Promise(resolve => setTimeout(resolve, 10));
      assert.equal(revokedUrl, "blob:test-csv");

      // Single room export URL & fallback filename
      globalThis.fetch = async (url, init) => {
        assert.equal(url, "/api/admin/rooms/room-42/export.csv?view=runs");
        assert.equal(init.headers.get("Authorization"), "Bearer csv-token");
        return new Response("run_id\n1\n", { status: 200 });
      };
      const fallbackName = await downloadCsv("runs", "room-42");
      assert.equal(fallbackName, "room-runs.csv");
      assert.equal(clicked.download, "room-runs.csv");
    } finally {
      if (savedDoc) Object.defineProperty(globalThis, "document", savedDoc);
      else delete globalThis.document;
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });

  await t.test("CSV download handles 401, 404 and 422 cleanly", async () => {
    await authenticate("csv-token-2");
    globalThis.fetch = async () => Response.json({ detail: "Not Found" }, { status: 404 });
    await assert.rejects(downloadCsv("events"), error => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 404);
      assert.match(error.message, /not available/i);
      return true;
    });

    globalThis.fetch = async () => Response.json({ detail: "Invalid view" }, { status: 422 });
    await assert.rejects(downloadCsv("events", "room-1"), error => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 422);
      assert.equal(error.message, "Invalid view");
      return true;
    });

    let changes = 0;
    const changed = () => changes++;
    browser.addEventListener(AUTH_CHANGED, changed);
    globalThis.fetch = async () => Response.json({ detail: "unauthorized" }, { status: 401 });
    await assert.rejects(downloadCsv("runs"), error => error instanceof ApiError && error.status === 401);
    assert.equal(getToken(), null);
    assert.equal(changes, 1);
    browser.removeEventListener(AUTH_CHANGED, changed);
  });
});

test("bot settings normalization and comparison", () => {
  assert.deepEqual(normalizeBotSettings(undefined), DEFAULT_BOT_SETTINGS);
  assert.deepEqual(normalizeBotSettings(null), DEFAULT_BOT_SETTINGS);
  assert.deepEqual(
    normalizeBotSettings({
      talkativeness: "chatty",
      tone: "invalid_tone",
      typos: true,
      custom_instruction: "a".repeat(350),
    }),
    {
      ...DEFAULT_BOT_SETTINGS,
      talkativeness: "chatty",
      tone: "casual",
      typos: true,
      custom_instruction: "a".repeat(300),
    },
  );
  assert.equal(sameBotSettings(DEFAULT_BOT_SETTINGS, { ...DEFAULT_BOT_SETTINGS }), true);
  assert.equal(sameBotSettings(DEFAULT_BOT_SETTINGS, { ...DEFAULT_BOT_SETTINGS, typos: true }), false);
  assert.equal(sameBotSettings(DEFAULT_BOT_SETTINGS, { ...DEFAULT_BOT_SETTINGS, custom_instruction: " " }), false);
});

test("Content-Disposition filename extraction", () => {
  assert.equal(filenameFromDisposition('attachment; filename="events.csv"', "fallback.csv"), "events.csv");
  assert.equal(filenameFromDisposition("attachment; filename=runs-1.csv", "fallback.csv"), "runs-1.csv");
  assert.equal(
    filenameFromDisposition("attachment; filename=\"old.csv\"; filename*=UTF-8''Big%20Room%20-%20events.csv", "fallback.csv"),
    "Big Room - events.csv",
  );
  assert.equal(filenameFromDisposition('attachment; filename="../bad/path.csv"', "fallback.csv"), "..badpath.csv");
  assert.equal(filenameFromDisposition(null, "fallback.csv"), "fallback.csv");
});

test("room search and status filtering preserve newest-first order", () => {
  const rooms = [
    { id: "3", code: "WF9987", name: "Pilot Alpha", humans: 2, ai: 1, chat_seconds: 60, vote_seconds: 20, is_open: true, created_at: 300, run_count: 1, live_run_id: "run-9", waiting_humans: 0 },
    { id: "2", code: "3ATQVG", name: "Closed Study", humans: 2, ai: 1, chat_seconds: 60, vote_seconds: 20, is_open: false, created_at: 200, run_count: 1, live_run_id: null, waiting_humans: 0 },
    { id: "1", code: "2ADQSU", name: "Big Room", humans: 2, ai: 10, chat_seconds: 10, vote_seconds: 8, is_open: true, created_at: 100, run_count: 1, live_run_id: null, waiting_humans: 1 },
  ];
  assert.deepEqual(filterRooms(rooms, "", "all").map(r => r.id), ["3", "2", "1"]);
  assert.deepEqual(filterRooms(rooms, "", "open").map(r => r.id), ["3", "1"]);
  assert.deepEqual(filterRooms(rooms, "", "closed").map(r => r.id), ["2"]);
  assert.deepEqual(filterRooms(rooms, "", "live").map(r => r.id), ["3"]);
  assert.deepEqual(filterRooms(rooms, "big", "all").map(r => r.id), ["1"]);
  assert.deepEqual(filterRooms(rooms, "wf 99 87", "all").map(r => r.id), ["3"]);
  assert.deepEqual(filterRooms(rooms, "3at qvg", "closed").map(r => r.id), ["2"]);
  assert.deepEqual(filterRooms(rooms, "3at qvg", "open").map(r => r.id), []);
});
