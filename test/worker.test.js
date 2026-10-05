import { env } from "cloudflare:workers";
import { SELF } from "cloudflare:test";
import { describe, expect, it } from "vitest";
import worker from "../src/index.js";
import { BASE, DEVICE, login, makeUser, record, uniqueId } from "./helpers.js";

const post = (path, body, headers = {}) =>
  SELF.fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });

describe("health and static assets", () => {
  it("reports storage configured without exposing data", async () => {
    const res = await SELF.fetch(`${BASE}/api/health`);
    expect(await res.json()).toEqual({ ok: true, storage: true });
  });

  it("serves the dashboard from public/", async () => {
    const res = await SELF.fetch(`${BASE}/`);
    expect(res.status).toBe(200);
    expect(await res.text()).toContain("ParcelSentinel");
  });

  it("returns 503 instead of crashing when bindings are missing", async () => {
    const res = await worker.fetch(new Request(`${BASE}/api/events`), { ASSETS: { fetch: () => new Response("") } }, {});
    expect(res.status).toBe(503);
    expect((await res.json()).error).toBe("storage_not_configured");
  });

  it("unknown API routes are 404 JSON", async () => {
    const user = await makeUser();
    const { cookie } = await login(SELF, user);
    const res = await SELF.fetch(`${BASE}/api/nope`, { headers: { cookie } });
    expect(res.status).toBe(404);
  });
});

describe("resident login", () => {
  it("requires login before any event data", async () => {
    expect((await SELF.fetch(`${BASE}/api/events`)).status).toBe(401);
    expect((await SELF.fetch(`${BASE}/api/events/${uniqueId()}`)).status).toBe(401);
    expect((await SELF.fetch(`${BASE}/api/auth/me`)).status).toBe(401);
  });

  it("logs in, reads, and logs out", async () => {
    const user = await makeUser();
    expect((await login(SELF, { ...user, password: "wrong" })).res.status).toBe(401);
    const { res, cookie } = await login(SELF, user);
    expect(res.status).toBe(200);
    const setCookie = res.headers.get("set-cookie");
    expect(setCookie).toMatch(/HttpOnly/);
    expect(setCookie).toMatch(/SameSite=Strict/);
    expect(setCookie).toMatch(/Secure/);
    expect((await SELF.fetch(`${BASE}/api/auth/me`, { headers: { cookie } })).status).toBe(200);
    expect((await SELF.fetch(`${BASE}/api/events`, { headers: { cookie } })).status).toBe(200);
    expect((await SELF.fetch(`${BASE}/api/events?before=abc`, { headers: { cookie } })).status).toBe(200);
    await post("/api/auth/logout", {}, { cookie });
    expect((await SELF.fetch(`${BASE}/api/auth/me`, { headers: { cookie } })).status).toBe(401);
  });

  it("stores only a PBKDF2 hash", async () => {
    const user = await makeUser("pw-not-in-db");
    const row = await env.DB.prepare("SELECT password_hash FROM users WHERE email = ?").bind(user.email).first();
    expect(row.password_hash.startsWith("pbkdf2$100000$")).toBe(true);
    expect(row.password_hash).not.toContain("pw-not-in-db");
  });

  it("locks the account after repeated failures", async () => {
    const user = await makeUser();
    for (let i = 0; i < 5; i++) await login(SELF, { ...user, password: "nope" });
    expect((await login(SELF, user)).res.status).toBe(429);
  });

  it("unknown user gets the same answer as a wrong password", async () => {
    const res = (await login(SELF, { email: "nobody@example.com", password: "x" })).res;
    expect(res.status).toBe(401);
    expect((await res.json()).error).toBe("invalid_credentials");
  });
});

describe("device ingest", () => {
  it("rejects missing or wrong device token", async () => {
    const r = record(uniqueId());
    expect((await post("/api/device/events", r)).status).toBe(401);
    expect((await post("/api/device/events", r, { authorization: "Bearer nope" })).status).toBe(401);
  });

  it("rejects records that fail the shared schema", async () => {
    const res = await post("/api/device/events", record(uniqueId(), { event_class: "thief" }), DEVICE);
    expect(res.status).toBe(422);
  });

  it("rejects media keys that belong to another event", async () => {
    const id = uniqueId();
    const res = await post("/api/device/events", record(id, { media_keys: ["events/other-event-123/clip.mp4"] }), DEVICE);
    expect(res.status).toBe(422);
  });

  it("stores once, is idempotent, notifies for deliveries, and lists for residents", async () => {
    const id = uniqueId();
    const first = await post("/api/device/events", record(id), DEVICE);
    expect(first.status).toBe(201);
    const again = await post("/api/device/events", record(id), DEVICE);
    expect((await again.json()).duplicate).toBe(true);

    const user = await makeUser();
    const { cookie } = await login(SELF, user);
    const list = await (await SELF.fetch(`${BASE}/api/events?limit=200`, { headers: { cookie } })).json();
    const item = list.events.find((e) => e.event_id === id);
    expect(item.event_class).toBe("delivery");
    expect(item.summary).toMatchObject({ delivery_key: 1, lid_openings: 1, package_before: false, package_after: true });
    expect(item.thumbnail_url).toMatch(/^\/api\/media\/events\/.+\/frame_00\.jpg\?exp=\d+&sig=/);

    const detail = await (await SELF.fetch(`${BASE}/api/events/${id}`, { headers: { cookie } })).json();
    expect(detail.event.classification_trace).toEqual(["rule delivery: test"]);
    expect(Object.keys(detail.media)).toEqual([`events/${id}/frame_00.jpg`]);
  });

  it("does not notify for retrievals", async () => {
    const id = uniqueId();
    await post("/api/device/events", record(id, { event_class: "authorized_retrieval" }), DEVICE);
    const row = await env.DB.prepare("SELECT notified_at FROM events WHERE event_id = ?").bind(id).first();
    expect(row.notified_at).toBeNull();
  });
});

describe("media", () => {
  async function uploadFrame(id) {
    return SELF.fetch(`${BASE}/api/device/media/${id}/frame_00.jpg`, {
      method: "PUT",
      headers: DEVICE,
      body: new Uint8Array([0xff, 0xd8, 0xff, 1, 2, 3, 4, 5]),
    });
  }

  it("device uploads, resident downloads with a signed link, links expire and need login", async () => {
    const id = uniqueId();
    expect((await uploadFrame(id)).status).toBe(201);
    await SELF.fetch(`${BASE}/api/device/events`, {
      method: "POST",
      headers: { "content-type": "application/json", ...DEVICE },
      body: JSON.stringify(record(id)),
    });
    const user = await makeUser();
    const { cookie } = await login(SELF, user);
    const detail = await (await SELF.fetch(`${BASE}/api/events/${id}`, { headers: { cookie } })).json();
    const link = detail.media[`events/${id}/frame_00.jpg`];

    const ok = await SELF.fetch(`${BASE}${link}`, { headers: { cookie } });
    expect(ok.status).toBe(200);
    expect(ok.headers.get("content-type")).toBe("image/jpeg");
    expect(new Uint8Array(await ok.arrayBuffer()).length).toBe(8);

    const ranged = await SELF.fetch(`${BASE}${link}`, { headers: { cookie, range: "bytes=2-5" } });
    expect(ranged.status).toBe(206);
    expect(ranged.headers.get("content-range")).toBe("bytes 2-5/8");

    expect((await SELF.fetch(`${BASE}${link}`)).status).toBe(401);
    expect((await SELF.fetch(`${BASE}${link.replace(/sig=.*/, "sig=forged")}`, { headers: { cookie } })).status).toBe(403);
    expect((await SELF.fetch(`${BASE}${link.replace(/exp=\d+/, "exp=1000")}`, { headers: { cookie } })).status).toBe(403);
  });

  it("rejects unsafe names and types", async () => {
    const id = uniqueId();
    const bad = (name) => SELF.fetch(`${BASE}/api/device/media/${id}/${name}`, { method: "PUT", headers: DEVICE, body: "x" });
    expect((await bad("evil.html")).status).toBe(415);
    expect((await bad(".hidden.jpg")).status).toBe(400);
    expect((await bad("..%2Fescape.jpg")).status).toBe(400);
  });
});
