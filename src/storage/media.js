// R2 access for clips and frames, plus short-lived signed URLs served through the Worker.
import { hmac, timingSafeEqual } from "../lib/crypto.js";

const TYPES = { mp4: "video/mp4", jpg: "image/jpeg", jpeg: "image/jpeg", ts: "video/mp2t" };

export function contentTypeFor(name) {
  return TYPES[name.split(".").pop().toLowerCase()] || null;
}

export async function putMedia(bucket, key, body, contentType) {
  await bucket.put(key, body, { httpMetadata: { contentType } });
}

export async function signMediaUrl(env, key, now = Date.now()) {
  const ttl = Number(env.MEDIA_URL_TTL_S || 300);
  const exp = Math.floor(now / 1000) + ttl;
  const sig = await hmac(env.MEDIA_SIGNING_KEY, `${key}:${exp}`);
  return `/api/media/${key}?exp=${exp}&sig=${sig}`;
}

export async function verifyMediaSignature(env, key, exp, sig, now = Date.now()) {
  if (!exp || !sig || Number(exp) < Math.floor(now / 1000)) return false;
  return timingSafeEqual(await hmac(env.MEDIA_SIGNING_KEY, `${key}:${exp}`), sig);
}

// Serves an R2 object, honouring Range requests so video seeking works.
export async function serveMedia(bucket, key, request) {
  const range = request.headers.get("range");
  const object = await bucket.get(key, range ? { range: request.headers } : {});
  if (!object) return null;
  const headers = new Headers();
  object.writeHttpMetadata(headers);
  headers.set("etag", object.httpEtag);
  headers.set("accept-ranges", "bytes");
  headers.set("cache-control", "private, max-age=60");
  if (range && object.range) {
    const { offset = 0, length = object.size - offset } = object.range;
    headers.set("content-range", `bytes ${offset}-${offset + length - 1}/${object.size}`);
    headers.set("content-length", String(length));
    return new Response(object.body, { status: 206, headers });
  }
  headers.set("content-length", String(object.size));
  return new Response(object.body, { status: 200, headers });
}
