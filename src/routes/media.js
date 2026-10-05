// Media upload from the device, and signed + logged-in media download for residents.
import { requireDevice, requireUser } from "../auth.js";
import { error, json } from "../lib/http.js";
import { contentTypeFor, putMedia, serveMedia, verifyMediaSignature } from "../storage/media.js";

const MAX_MEDIA_BYTES = 80 * 1024 * 1024;
const EVENT_ID = /^[A-Za-z0-9-]{8,64}$/;
const NAME = /^[A-Za-z0-9_.-]{1,64}$/;

export async function upload(request, env, eventId, name) {
  await requireDevice(env, request);
  if (!EVENT_ID.test(eventId) || !NAME.test(name) || name.startsWith(".")) return error(400, "bad_media_key");
  const type = contentTypeFor(name);
  if (!type) return error(415, "unsupported_media_type");
  const length = Number(request.headers.get("content-length") || 0);
  if (length > MAX_MEDIA_BYTES) return error(413, "payload_too_large");
  const body = await request.arrayBuffer();
  if (body.byteLength === 0 || body.byteLength > MAX_MEDIA_BYTES) return error(400, "bad_body");
  const key = `events/${eventId}/${name}`;
  await putMedia(env.MEDIA, key, body, type);
  return json({ stored: true, key }, 201);
}

export async function download(request, env, key) {
  await requireUser(env, request);
  const url = new URL(request.url);
  const ok = await verifyMediaSignature(env, key, url.searchParams.get("exp"), url.searchParams.get("sig"));
  if (!ok) return error(403, "link_expired_or_invalid");
  return (await serveMedia(env.MEDIA, key, request)) || error(404, "not_found");
}
