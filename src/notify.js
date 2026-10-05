// Pluggable resident notifier. One function, several backends:
//   NOTIFIER=console (default)  logs a line, sends nothing (local dev and tests)
//   NOTIFIER=resend             HTTP email API (needs RESEND_API_KEY and NOTIFY_FROM)
// Recipients' addresses are never logged.

export const NOTIFY_CLASSES = new Set(["delivery", "potentially_suspicious"]);

const SUBJECTS = {
  delivery: "Package delivered and secured",
  potentially_suspicious: "Potentially suspicious activity at your lockbox",
};

export function buildMessage(record, baseUrl = "") {
  const when = new Date(record.t_start * 1000).toISOString().replace("T", " ").slice(0, 19) + " UTC";
  const lines = [
    `${SUBJECTS[record.event_class] || "ParcelSentinel event"} at ${when}.`,
    "",
    "Why:",
    ...record.classification_trace.slice(0, 8).map((l) => `  ${l}`),
    "",
    baseUrl ? `Details (login required): ${baseUrl}/#/events/${record.event_id}` : `Event ${record.event_id}`,
  ];
  return { subject: `ParcelSentinel: ${SUBJECTS[record.event_class] || record.event_class}`, text: lines.join("\n") };
}

export async function notify(env, record, recipients, fetchImpl = fetch) {
  if (!NOTIFY_CLASSES.has(record.event_class) || recipients.length === 0) return { sent: false };
  const message = buildMessage(record, env.PUBLIC_BASE_URL || "");
  const backend = env.NOTIFIER || "console";
  if (backend === "resend") {
    if (!env.RESEND_API_KEY || !env.NOTIFY_FROM) {
      console.warn("notify: resend selected but RESEND_API_KEY/NOTIFY_FROM missing");
      return { sent: false };
    }
    const res = await fetchImpl("https://api.resend.com/emails", {
      method: "POST",
      headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
      body: JSON.stringify({ from: env.NOTIFY_FROM, to: recipients, subject: message.subject, text: message.text }),
    });
    if (!res.ok) console.warn(`notify: resend responded ${res.status}`);
    return { sent: res.ok, backend };
  }
  console.log(`notify[console]: ${message.subject} event=${record.event_id} recipients=${recipients.length}`);
  return { sent: true, backend: "console", message };
}
