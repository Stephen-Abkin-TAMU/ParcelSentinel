// D1 data access for event records. The full record is stored as JSON; a few columns are
// broken out for listing and filtering.

export async function insertEvent(db, record, now = Date.now()) {
  const result = await db
    .prepare(
      `INSERT INTO events (event_id, device_id, t_start, t_end, event_class, trigger, record_json, received_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(event_id) DO NOTHING`,
    )
    .bind(
      record.event_id,
      record.device_id ?? null,
      record.t_start,
      record.t_end,
      record.event_class,
      record.trigger,
      JSON.stringify(record),
      now,
    )
    .run();
  return result.meta.changes > 0;
}

export async function markNotified(db, eventId, now = Date.now()) {
  await db.prepare("UPDATE events SET notified_at = ? WHERE event_id = ?").bind(now, eventId).run();
}

export async function listEvents(db, { limit = 50, before = null, eventClass = null } = {}) {
  const where = [];
  const args = [];
  if (before != null) {
    where.push("t_start < ?");
    args.push(before);
  }
  if (eventClass) {
    where.push("event_class = ?");
    args.push(eventClass);
  }
  const sql = `SELECT record_json FROM events ${where.length ? "WHERE " + where.join(" AND ") : ""}
               ORDER BY t_start DESC LIMIT ?`;
  const { results } = await db
    .prepare(sql)
    .bind(...args, limit)
    .all();
  return results.map((r) => JSON.parse(r.record_json));
}

export async function getEvent(db, eventId) {
  const row = await db.prepare("SELECT record_json FROM events WHERE event_id = ?").bind(eventId).first();
  return row ? JSON.parse(row.record_json) : null;
}
