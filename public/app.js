// ParcelSentinel resident dashboard. Plain JS, no framework. All data comes from /api/* after login.
(() => {
  const $ = (sel) => document.querySelector(sel);
  const views = ["login", "setup", "list", "detail"];
  const LABELS = {
    delivery: "Delivery",
    authorized_retrieval: "Authorized retrieval",
    potentially_suspicious: "Potentially suspicious",
    no_relevant_event: "No relevant event",
  };
  let oldest = null;

  function show(name) {
    for (const v of views) $(`#view-${v}`).hidden = v !== name;
  }

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (v !== null && v !== undefined) node.setAttribute(k, v);
    }
    for (const c of children.flat()) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return node;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, { credentials: "same-origin", ...options });
    if (res.status === 401) {
      setUser(null);
      show("login");
      throw new Error("login_required");
    }
    if (res.status === 503) {
      show("setup");
      throw new Error("storage_not_configured");
    }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.message || body.error || `HTTP ${res.status}`);
    return body;
  }

  const fmtTime = (t) => new Date(t * 1000).toLocaleString();
  const fmtDur = (a, b) => `${Math.max(0, Math.round(b - a))} s`;
  // Media can be missing (upload still queued on the box, or a link that just expired).
  const hideBroken = (e) => e.target.replaceWith(el("div", { class: "thumb placeholder" }, "no image"));
  const badge = (cls) => el("span", { class: `badge ${cls}` }, LABELS[cls] || cls);

  function setUser(user) {
    $("#nav").hidden = !user;
    $("#who").textContent = user ? user.email : "";
  }

  function summaryText(s) {
    const parts = [];
    if (s.package_before !== null) {
      parts.push(`package ${s.package_before ? "present" : "absent"} → ${s.package_after ? "present" : "absent"}`);
    }
    if (s.lid_openings) parts.push(`lid opened ${s.lid_openings}×`);
    if (s.delivery_key) parts.push("delivery key");
    if (s.pin_valid) parts.push("valid PIN");
    if (s.pin_failed) parts.push(`${s.pin_failed} failed PIN`);
    return parts.join(" · ") || "no box changes";
  }

  // ---- list view ----
  async function loadList(append = false) {
    const params = new URLSearchParams({ limit: "50" });
    const cls = $("#filter").value;
    if (cls) params.set("class", cls);
    if (append && oldest !== null) params.set("before", String(oldest));
    const { events } = await api(`/api/events?${params}`);
    const list = $("#event-list");
    if (!append) list.replaceChildren();
    for (const e of events) {
      list.append(
        el(
          "li",
          { class: `event ${e.event_class}` },
          el(
            "a",
            { href: `#/events/${e.event_id}` },
            e.thumbnail_url
              ? el("img", { src: e.thumbnail_url, alt: "", loading: "lazy", class: "thumb", onerror: hideBroken })
              : el("div", { class: "thumb placeholder" }, "no image"),
            el(
              "div",
              { class: "meta" },
              el("div", {}, badge(e.event_class), " ", el("time", {}, fmtTime(e.t_start))),
              el("div", { class: "muted" }, summaryText(e.summary)),
              e.vision_status && e.vision_status !== "ok"
                ? el("div", { class: "muted small" }, `vision ${e.vision_status}: classified from sensors`)
                : "",
            ),
          ),
        ),
      );
    }
    if (events.length) oldest = events[events.length - 1].t_start;
    $("#list-empty").hidden = list.children.length > 0;
    $("#more").hidden = events.length < 50;
  }

  // ---- detail view ----
  async function loadDetail(id) {
    const { event: ev, media } = await api(`/api/events/${encodeURIComponent(id)}`);
    const box = $("#detail");
    const clipKey = ev.media_keys.find((k) => k.endsWith(".mp4"));
    const frameKeys = ev.media_keys.filter((k) => /frame_\d+\.jpg$/.test(k)).sort();
    const obsByFrame = {};
    for (const o of ev.observations) (obsByFrame[o.frame_index] ||= []).push(o.label);
    const t0 = ev.t_start;
    const rel = (t) => {
      if (t === null || t === undefined) return "";
      const d = t - t0;
      return `${d < 0 ? "−" : "+"}${Math.abs(d).toFixed(1)} s`;
    };

    box.replaceChildren(
      el("h1", {}, badge(ev.event_class), " ", fmtTime(ev.t_start)),
      el(
        "p",
        { class: "muted" },
        `Trigger: ${ev.trigger} · duration ${fmtDur(ev.t_start, ev.t_end)}`,
        ev.vision ? ` · vision ${ev.vision.status}` : "",
      ),
      clipKey
        ? el("video", { src: media[clipKey], controls: "", preload: "metadata", class: "clip" })
        : el("p", { class: "muted" }, "No clip for this event."),
      frameKeys.length ? el("h2", {}, "Frames") : "",
      el(
        "div",
        { class: "frames" },
        frameKeys.map((k, i) =>
          el(
            "figure",
            {},
            el("img", { src: media[k], alt: `frame ${i}`, loading: "lazy", onerror: hideBroken }),
            el("figcaption", {}, `#${i} `, (obsByFrame[i] || []).join(", ")),
          ),
        ),
      ),
      el("h2", {}, "Why this class"),
      el("ol", { class: "trace" }, ev.classification_trace.map((line) => el("li", {}, line))),
      el("h2", {}, "Timeline"),
      el(
        "table",
        { class: "timeline" },
        el("thead", {}, el("tr", {}, el("th", {}, "time"), el("th", {}, "source"), el("th", {}, "what"))),
        el(
          "tbody",
          {},
          [
            ...ev.state_log.map((e) => ({ t: e.t, src: "sensor/keypad", what: `${e.kind} ${e.value}` })),
            ...ev.observations.map((o) => ({ t: o.t, src: "camera model", what: `${o.label} (frame ${o.frame_index})` })),
          ]
            .sort((a, b) => (a.t ?? Infinity) - (b.t ?? Infinity))
            .map((r) => el("tr", {}, el("td", {}, rel(r.t)), el("td", {}, r.src), el("td", {}, r.what))),
        ),
      ),
    );
  }

  // ---- routing ----
  async function router() {
    const m = location.hash.match(/^#\/events\/([A-Za-z0-9-]+)$/);
    try {
      if (m) {
        show("detail");
        await loadDetail(m[1]);
      } else {
        show("list");
        oldest = null;
        await loadList(false);
      }
    } catch (err) {
      if (!["login_required", "storage_not_configured"].includes(err.message)) console.error(err);
    }
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    $("#login-error").textContent = "";
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.status === 503) return show("setup");
      if (!res.ok) throw new Error(body.message || "Sign-in failed");
      e.target.reset();
      setUser(body.user);
      router();
    } catch (err) {
      $("#login-error").textContent = err.message;
    }
  });

  $("#logout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    setUser(null);
    show("login");
  });
  $("#refresh").addEventListener("click", () => router());
  $("#filter").addEventListener("change", () => router());
  $("#more").addEventListener("click", () => loadList(true).catch(console.error));
  window.addEventListener("hashchange", router);
  setInterval(() => {
    if (!$("#view-list").hidden && document.visibilityState === "visible") router();
  }, 60_000);

  (async () => {
    try {
      const { user } = await api("/api/auth/me");
      setUser(user);
      router();
    } catch {
      /* api() already switched to the login or setup view */
    }
  })();
})();
