// ParcelSentinel Worker: API under /api/*, dashboard static assets from public/ via ASSETS.
import { error, HttpError, json } from "./lib/http.js";
import * as auth from "./routes/auth.js";
import * as events from "./routes/events.js";
import * as media from "./routes/media.js";

function storageReady(env) {
  return Boolean(env.DB && env.MEDIA && env.MEDIA_SIGNING_KEY);
}

async function route(request, env, ctx) {
  const url = new URL(request.url);
  const path = url.pathname;
  const method = request.method;

  if (path === "/api/health") {
    return json({ ok: true, storage: storageReady(env) });
  }
  if (!storageReady(env)) {
    return error(503, "storage_not_configured", "D1/R2 bindings or MEDIA_SIGNING_KEY are not set up yet.");
  }

  if (path === "/api/auth/login" && method === "POST") return auth.login(request, env);
  if (path === "/api/auth/logout" && method === "POST") return auth.logout(request, env);
  if (path === "/api/auth/me" && method === "GET") return auth.me(request, env);

  if (path === "/api/events" && method === "GET") return events.list(request, env);
  let m = path.match(/^\/api\/events\/([A-Za-z0-9-]{8,64})$/);
  if (m && method === "GET") return events.detail(request, env, m[1]);

  if (path === "/api/device/events" && method === "POST") return events.ingestEvent(request, env, ctx);
  m = path.match(/^\/api\/device\/media\/([^/]+)\/([^/]+)$/);
  if (m && method === "PUT") return media.upload(request, env, m[1], m[2]);

  m = path.match(/^\/api\/media\/(events\/[A-Za-z0-9-]{8,64}\/[A-Za-z0-9_.-]{1,64})$/);
  if (m && (method === "GET" || method === "HEAD")) return media.download(request, env, m[1]);

  return error(404, "not_found");
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) return env.ASSETS.fetch(request);
    try {
      return await route(request, env, ctx);
    } catch (e) {
      if (e instanceof HttpError) return error(e.status, e.code, e.message);
      console.error("unhandled", e?.stack || e);
      return error(500, "internal_error");
    }
  },
};
