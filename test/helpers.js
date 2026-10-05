import { env } from "cloudflare:workers";
import { hashPassword } from "../src/lib/crypto.js";
import { createUser } from "../src/storage/users.js";

export const BASE = "https://ps.test";
export const DEVICE = { authorization: "Bearer test-device-token" };

let counter = 0;
export function uniqueId(prefix = "evt") {
  counter += 1;
  return `${prefix}-${Date.now().toString(36)}-${counter}-abcdef`.slice(0, 60);
}

export async function makeUser(password = "correct horse battery") {
  const email = `resident${uniqueId("u")}@example.com`;
  await createUser(env.DB, email, await hashPassword(password));
  return { email, password };
}

export async function login(SELF, user) {
  const res = await SELF.fetch(`${BASE}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(user),
  });
  const cookie = (res.headers.get("set-cookie") || "").split(";")[0];
  return { res, cookie };
}

export function record(eventId, overrides = {}) {
  const t = 1760000000;
  return {
    schema_version: 1,
    event_id: eventId,
    device_id: "pi-01",
    t_start: t,
    t_end: t + 12,
    trigger: "motion",
    initial_state: { package_present: false, lid_closed: true },
    final_state: { package_present: true, lid_closed: true },
    state_log: [
      { t, kind: "delivery_key", value: "accepted" },
      { t, kind: "latch", value: "released" },
      { t: t + 1, kind: "lid", value: "open" },
      { t: t + 2, kind: "package", value: "present" },
      { t: t + 4, kind: "lid", value: "closed" },
    ],
    observations: [{ label: "place_package", frame_index: 1, t: t + 2 }],
    vision: { status: "ok", provider: "stub", model: "stub-v1", attempts: 1, error: null },
    event_class: "delivery",
    classification_trace: ["rule delivery: test"],
    media_keys: [`events/${eventId}/frame_00.jpg`],
    ...overrides,
  };
}
