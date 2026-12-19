import assert from "node:assert/strict";
import { test } from "node:test";
import { appPath } from "./urls.ts";

test("default paths preserve development URLs", () => {
  assert.equal(appPath("/api/join"), "/api/join");
  assert.equal(appPath("/?code=ABC234"), "/?code=ABC234");
  assert.equal(appPath("/api/ws?token=a%2Fb"), "/api/ws?token=a%2Fb");
});

test("base paths prefix APIs, exports, invites and hash routes once", () => {
  for (const base of ["/humanaiexperiment", "/humanaiexperiment/"]) {
    for (const path of ["/api/join", "/api/admin/login", "/api/admin/export.csv?view=events",
      "/api/admin/rooms/room-1/export.csv?view=runs", "/api/ws?token=a%2Fb", "/?code=ABC234", "/#/admin"]) {
      assert.equal(appPath(path, base), `/humanaiexperiment${path}`);
    }
    assert.equal(appPath("", base), "/humanaiexperiment/");
    assert.equal(appPath("api/health", base), "/humanaiexperiment/api/health");
  }
});
