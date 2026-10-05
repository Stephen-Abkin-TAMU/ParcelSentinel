// Resident-facing event list/detail (login required) and device ingest (device token required).
import { requireDevice, requireUser } from "../auth.js";
import { error, json, readJson } from "../lib/http.js";
import { validateEventRecord } from "../lib/validate.js";
import { notify, NOTIFY_CLASSES } from "../notify.js";
import { getEvent, insertEvent, listEvents, markNotified } from "../storage/events.js";
import { signMediaUrl } from "../storage/media.js";
import { notifyRecipients } from "../storage/users.js";

const CLASSES = new Set(["delivery", "authorized_retrieval", "potentially_suspicious", "no_relevant_event"]);

export async function ingestEvent(request, env, ctx) {
  await requireDevice(env, request);
  const record = await readJson(request);
  const { valid, errors } = validateEventRecord(record);
  if (!valid) return error(422, "invalid_event", errors.join("; "));

  const inserted = await insertEvent(env.DB, record);
  if (!inserted) return json({ stored: false, duplicate: true, event_id: record.event_id });

  if (NOTIFY_CLASSES.has(record.event_class)) {
    const work = notifyRecipients(env.DB)
      .then((to) => notify(env, record, to))
      .then((r) => (r.sent ? markNotified(env.DB, record.event_id) : null))
      .catch((e) => console.error("notify failed", e?.message));
    ctx?.waitUntil ? ctx.waitUntil(work) : await work;
  }
  return json({ stored: true, event_id: record.event_id }, 201);
}

// Short summary for the list view, derived from the state log.
export function summarize(record) {
  const log = record.state_log || [];
  const count = (kind, value) => log.filter((e) => e.kind === kind && e.value === value).length;
  const finalPkg = record.final_state?.package_present ?? null;
  return {
    package_before: record.initial_state?.package_present ?? null,
    package_after: finalPkg,
    lid_openings: count("lid", "open"),
    pin_valid: count("pin", "valid"),
    pin_failed: count("pin", "invalid") + count("pin", "rejected_locked_out"),
    delivery_key: count("delivery_key", "accepted"),
    latch_releases: count("latch", "released"),
  };
}

function thumbnailKey(record) {
  return record.media_keys.find((k) => k.endsWith("frame_00.jpg")) || record.media_keys.find((k) => k.endsWith(".jpg"));
}

export async function list(request, env) {
  await requireUser(env, request);
  const url = new URL(request.url);
  const limit = Math.min(Math.max(Number(url.searchParams.get("limit")) || 50, 1), 200);
  const beforeParam = Number(url.searchParams.get("before"));
  const before = url.searchParams.has("before") && Number.isFinite(beforeParam) ? beforeParam : null;
  const cls = url.searchParams.get("class");
  const records = await listEvents(env.DB, { limit, before, eventClass: CLASSES.has(cls) ? cls : null });
  const events = await Promise.all(
    records.map(async (r) => {
      const thumb = thumbnailKey(r);
      return {
        event_id: r.event_id,
        t_start: r.t_start,
        t_end: r.t_end,
        trigger: r.trigger,
        event_class: r.event_class,
        vision_status: r.vision?.status ?? null,
        summary: summarize(r),
        thumbnail_url: thumb ? await signMediaUrl(env, thumb) : null,
      };
    }),
  );
  return json({ events });
}

export async function detail(request, env, eventId) {
  await requireUser(env, request);
  const record = await getEvent(env.DB, eventId);
  if (!record) return error(404, "not_found");
  const media = {};
  for (const key of record.media_keys) media[key] = await signMediaUrl(env, key);
  return json({ event: record, summary: summarize(record), media });
}
