(() => {
  "use strict";
  const data = window.ParcelDemo;
  const app = document.getElementById("app");
  const dialog = document.getElementById("event-dialog");
  const icons = {
    package: '<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8M7.5 5.5l9 5v4"/>',
    shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z"/><path d="m8 12 3 3 5-6"/>',
    lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
    lid: '<rect x="3" y="9" width="18" height="11" rx="2"/><path d="M2 9h20M7 5h10M10 13h4"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
    home: '<path d="m3 10 9-7 9 7M5 9v12h14V9M9 21v-8h6v8"/>',
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    video: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m10 9 5 3-5 3z"/>',
    report: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6M8 13h8M8 17h5"/>',
    sparkle: '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5zM20 2v4M18 4h4"/>',
    logout: '<path d="M9 4H5v16h4M10 12h11m-4-4 4 4-4 4"/>',
    eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12"/><circle cx="12" cy="12" r="3"/>',
    eyeOff: '<path d="m3 3 18 18M10 5c7-1 12 7 12 7a23 23 0 0 1-4 4M6 6c-3 2-4 6-4 6s4 7 10 7c2 0 3-1 4-1M10 10a3 3 0 0 0 4 4"/>',
    key: '<circle cx="8" cy="8" r="5"/><path d="m12 12 9 9m-4-4 3-3m-6 0 3-3"/>',
    play: '<path d="m9 5 11 7-11 7z"/>', pause: '<path d="M8 5v14M16 5v14"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    print: '<path d="M7 8V3h10v5M7 17H4V8h16v9h-3M7 14h10v7H7zM17 11h.01"/>',
    menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
    walk: '<circle cx="14" cy="4" r="2"/><path d="m7 21 3-7 2-6 4 5h4M4 12l5-3 3-1M10 14l6 7"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
    leaf: '<path d="M20 3C7 1 2 8 6 15s14 3 14-12ZM4 21 15 10"/>'
  };
  const icon = name => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24">${icons[name] || icons.package}</svg>`;
  const brand = () => `<div class="brand"><span class="brand-symbol">${icon("package")}</span>ParcelSentinel</div>`;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[char]));
  const duration = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2,"0")}`;
  const typeFor = event => data.types[event.type] || { label:event.type, color:"gray", icon:"info" };
  const badge = event => { const type = typeFor(event); return `<span class="badge ${type.color}"><span class="dot"></span>${escape(type.label)}</span>`; };
  let authenticated = false;
  try { authenticated = sessionStorage.getItem("parcel-demo-session") === "user1"; } catch { /* In-memory session works when browser storage is disabled. */ }
  let currentEvent = null;
  let elapsed = 0;
  let timer = null;
  let sceneId = 0;
  let toastTimer;
  let search = "";
  let filter = "all";

  // Repo-native illustration: a fictional camera scene, not recorded footage.
  function scene(event = null, step = null) {
    const id = `scene-${++sceneId}`;
    const open = step?.lid === "open";
    const packagePresent = step?.package ?? false;
    const person = event?.person;
    const position = step?.position ?? 1;
    const x = position === 0 ? 92 : position === 2 ? 88 : person === "passerby" ? 140 : 261;
    const clothing = {courier:"#b78c59",passerby:"#748b92",visitor:"#59685e",resident:"#8a9e74"}[person] || "#788771";
    const carrying = event?.type === "delivery" ? !packagePresent : event?.type === "retrieval" && !packagePresent;
    return `<svg class="scene" viewBox="0 0 640 360" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${escape(event ? `Illustrated sample: ${event.title}, ${step?.label || "event preview"}` : "Illustration of a secured ParcelSentinel box at a home entrance")}">
      <defs><linearGradient id="${id}-wall" x2="0" y2="1"><stop stop-color="#d6dbcc"/><stop offset="1" stop-color="#e5e5d9"/></linearGradient><linearGradient id="${id}-floor" x2="1" y2="1"><stop stop-color="#c4c9bb"/><stop offset="1" stop-color="#a4b3a0"/></linearGradient><linearGradient id="${id}-box" x2="0" y2="1"><stop stop-color="#405e4e"/><stop offset="1" stop-color="#2b493b"/></linearGradient></defs>
      <path fill="url(#${id}-wall)" d="M0 0h640v290H0z"/>
      <g stroke="#bfc8b955" stroke-width="2">${Array.from({length:9},(_,i)=>`<path d="M0 ${i*30+12}h640"/>`).join("")}</g>
      <path fill="#c7cdbf" d="M0 0h31v287H0zM602 0h38v287h-38z"/>
      <path fill="#c8cdbe" d="M348 16h195v283H348z"/><path fill="#f2eee0" d="M358 17h176v280H358z"/>
      <rect x="370" y="27" width="151" height="267" rx="2" fill="#3b594b"/>
      <rect x="383" y="41" width="125" height="100" rx="2" fill="#8faaa1"/>
      <path d="M445 41v100M383 91h125" stroke="#3d5b4a" stroke-width="7"/>
      <path d="m388 47 110 90M408 43l96 79" stroke="#a7bcb0" stroke-width="11" opacity=".6"/>
      <rect x="386" y="158" width="119" height="116" rx="2" fill="none" stroke="#284638" stroke-width="3"/>
      <circle cx="500" cy="151" r="4" fill="#ceb681"/><rect x="558" y="64" width="17" height="31" rx="3" fill="#647163"/><path d="M562 67h9v17h-9z" fill="#eedcb2"/>
      <path fill="url(#${id}-floor)" d="M0 285h640v75H0z"/><path d="M0 290h640M0 317h640M0 346h640M145 285l-34 75M344 285l10 75M551 285l55 75" stroke="#a1ac9a" stroke-width="1"/>
      <path d="m353 297 179 0 28 21-224 0z" fill="#a6ac96"/><text x="447" y="312" fill="#717e68" text-anchor="middle" font-size="9" font-family="sans-serif" letter-spacing="3">WELCOME</text>
      <ellipse cx="193" cy="302" rx="112" ry="14" fill="#536d5040"/><path d="M122 218h169v78H122z" fill="url(#${id}-box)"/><path d="M291 218l28-14v78l-28 14z" fill="#294335"/>
      <g stroke="#587461" stroke-width="1" opacity=".8"><path d="M135 235h143M135 248h143M135 261h143M135 274h143M135 287h143"/></g>
      ${open ? '<path d="M122 218 143 159h169l-21 59z" fill="#456a50"/><path d="M125 218h164l25-13H150z" fill="#1d3529"/>' : '<path d="M115 217h183l27-16H143z" fill="#62816a"/><path d="M115 217h183v8H115z" fill="#355240"/>'}
      ${open && packagePresent ? '<path d="m172 207 45 0v17h-45z" fill="#c4a36d"/><path d="M191 207h7v17h-7z" fill="#e0c594"/>' : ''}
      <rect x="187" y="230" width="35" height="19" rx="3" fill="#a8b59b"/><circle cx="214" cy="235" r="2" fill="${event?.type === "suspicious" ? '#d5a65f' : '#d4e9b6'}"/>
      <text x="204" y="243" fill="#304a32" font-family="sans-serif" font-size="4" text-anchor="middle" letter-spacing=".6">PARCELSENTINEL</text>
      <path d="M30 271h53l-8 42H39z" fill="#9a8e72"/><path d="M57 282v-98M56 238 38 215M57 254l22-30" stroke="#718665" stroke-width="3"/>
      <g fill="#6e8a60"><ellipse cx="57" cy="193" rx="15" ry="26"/><ellipse cx="38" cy="217" rx="13" ry="22" transform="rotate(-32 38 217)"/><ellipse cx="78" cy="229" rx="14" ry="24" transform="rotate(30 78 229)"/></g>
      <path d="M565 266h48l-7 36h-35z" fill="#a4977e"/><g fill="#829879"><ellipse cx="588" cy="247" rx="25" ry="22"/><ellipse cx="570" cy="258" rx="14" ry="15"/><ellipse cx="608" cy="256" rx="13" ry="15"/></g>
      ${person ? `<g transform="translate(${x} ${person === "passerby" ? 10 : 0})"><ellipse cx="7" cy="318" rx="27" ry="8" fill="#4f604630"/><path d="M-8 252l-5 62M14 252l14 62" stroke="#4d574c" stroke-width="12" stroke-linecap="round"/><path d="M-19 313h13M23 313h13" stroke="#344237" stroke-width="7" stroke-linecap="round"/><path d="M-13 190h34l5 71h-44z" fill="${clothing}"/><path d="M-10 197l-13 43M19 198l19 34" stroke="${clothing}" stroke-width="12" stroke-linecap="round"/><path d="M38 232l-8 10" stroke="#bd9c7b" stroke-width="8" stroke-linecap="round"/><rect x="-2" y="178" width="14" height="16" rx="5" fill="#bd9c7b"/><ellipse cx="5" cy="168" rx="15" ry="19" fill="#c3a581"/><path d="M-10 162c-3-24 30-26 31 0l-18-6z" fill="#485343"/>${carrying ? '<path d="M-27 219h41v30h-41z" fill="#c4a16b"/><path d="M-11 219h7v30h-7z" fill="#e0c89d"/>' : ''}</g>` : ''}
      <path d="M0 0h640v360H0z" fill="#6f856d" opacity=".04"/>
    </svg>`;
  }

  function login() {
    app.innerHTML = `<main class="login"><section class="login-story">${brand()}<div class="login-story-copy"><div class="eyebrow">A little peace of mind, delivered.</div><h1>Your deliveries,<br>understood.</h1><p>From the first drop-off to the final pickup. A clearer picture of what happens at your doorstep.</p><div class="login-scene">${scene()}<div class="scene-caption"><span><span class="dot"></span>Your entrance, protected</span><span>Illustrated demo preview</span></div></div><div class="login-benefits"><span>${icon("lock")}Secure by design</span><span>${icon("video")}See the evidence</span><span>${icon("sparkle")}Connect the story</span></div></div><div class="story-footer"><span>Team GateKeepers · Texas A&M</span><span>CSCE 483 Capstone</span></div></section><section class="login-form-side"><div class="login-form-wrap">${brand()}<div class="login-emblem">${icon("home")}</div><div class="eyebrow muted">Your home. Your peace of mind.</div><h2>Welcome home.</h2><p class="muted">Sign in to see how your deliveries are doing.</p><form id="login-form"><div class="field"><label for="username">Username</label><input id="username" name="username" autocomplete="username" placeholder="Enter your username" required /></div><div class="field"><label for="password">Password</label><div class="password-wrap"><input id="password" name="password" type="password" autocomplete="current-password" placeholder="Enter your password" required aria-describedby="login-error" /><button class="password-toggle" type="button" data-action="password" aria-label="Show password" aria-pressed="false">${icon("eye")}</button></div></div><button class="btn primary login-submit" type="submit"><span>Sign in</span>${icon("arrow")}</button><p id="login-error" class="login-error" role="alert" aria-live="polite"></p></form><div class="demo-credentials"><strong>${icon("info")}Take a look around</strong><p>Demo login: <code>user1</code> / <code>example</code></p></div><p class="login-footnote">Capstone prototype · All activity is sample data</p><p class="login-footnote"><a href="/live/">Open private camera workspace →</a></p></div><div class="login-page-footer"><span>ParcelSentinel</span><span>·</span><span>Residential package security</span></div></section></main>`;
    document.getElementById("login-form").addEventListener("submit", event => {
      event.preventDefault();
      const username = document.getElementById("username");
      const password = document.getElementById("password");
      if (username.value.trim() === "user1" && password.value === "example") {
        authenticated = true;
        try { sessionStorage.setItem("parcel-demo-session", "user1"); } catch { /* Optional persistence. */ }
        if (!["#overview", "#videos", "#master"].includes(location.hash)) history.replaceState(null, "", "#overview");
        render();
      } else {
        document.getElementById("login-error").textContent = "That login didn't match. Use user1 and example for the demo.";
        password.setAttribute("aria-invalid", "true");
        password.focus();
      }
    });
    document.getElementById("password").addEventListener("input", event => {
      event.target.removeAttribute("aria-invalid");
      document.getElementById("login-error").textContent = "";
    });
  }

  function clipCard(event) {
    return `<article class="clip-card"><button class="clip-image" data-event="${event.id}" aria-label="Open sample clip and report: ${escape(event.title)}">${scene(event,event.steps[1])}<span class="sample-label">Sample clip</span><span class="play-overlay">${icon("play")}</span><time class="clip-time" datetime="${event.timestamp}">${event.time}</time><span class="clip-length">${duration(event.duration)}</span></button><div class="clip-body">${badge(event)}<h3>${escape(event.title)}</h3><p>${escape(event.summary)}</p><div class="clip-card-footer"><button class="text-btn" data-event="${event.id}">View report ${icon("arrow")}</button><span>${event.id}</span></div></div></article>`;
  }

  function heading(eyebrow, title, subtitle, actions="") {
    return `<header class="page-heading"><div><div class="eyebrow">${eyebrow}</div><h1 tabindex="-1" id="page-title">${title}</h1><p>${subtitle}</p></div><div class="heading-actions">${actions}</div></header>`;
  }

  function overview() {
    const s = data.status;
    const stats = [
      {label:"Box security",value:s.lock,note:"Lid closed · access secured",icon:"lock"},
      {label:"Your package",value:s.package,note:"Picked up at 2:32 PM · box empty",icon:"package"},
      {label:"Recorded events",value:String(data.events.length).padStart(2,"0"),note:"Four moments. One complete story.",icon:"video"},
      {label:"Flagged interactions",value:String(data.events.filter(event=>event.type==="suspicious").length).padStart(2,"0"),note:"Access denied · package protected",icon:"shield",alert:true}
    ];
    return `${heading("Your home at a glance", "Looking good, user1.", "Your box is secured and today's delivery has been collected.", `<a class="btn" href="#master" aria-label="View today's master report">${icon("report")}Today's report</a>`)}<section class="status-grid" aria-label="Current sample status">${stats.map(item=>`<article class="status-card ${item.alert ? "alert" : ""}"><div class="status-card-top">${item.label}<span class="status-icon">${icon(item.icon)}</span></div><strong>${item.value}</strong><small><span class="dot"></span>${item.note}</small></article>`).join("")}</section><div class="overview-grid"><section class="panel box-panel"><div class="panel-head"><div><h2>Your ParcelSentinel</h2><p>${s.location} · Box 01</p></div><span class="badge green"><span class="dot"></span>Secured</span></div><div class="box-scene">${scene()}<span class="camera-overlay"><span class="dot"></span>CAM 01 · ILLUSTRATED PREVIEW</span><span class="camera-timestamp">12 OCT 2026 · 14:32:21</span></div><div class="box-footer">${icon("check")}<div><strong>Ready for your next delivery</strong><span>Last activity: ${s.lastActivity}</span></div><span class="badge gray">Sample state</span></div></section><section class="panel master-teaser"><div><div class="master-label">${icon("sparkle")}Master report</div><h2>More than a clip.<br>The complete picture.</h2><p>A delivery, a passerby, an access attempt, and a pickup. See how today's four moments connect.</p><div class="teaser-facts"><span>${icon("video")}4 linked events</span><span>${icon("clock")}10:24 AM – 2:32 PM</span></div></div><div class="teaser-footer"><a class="btn" href="#master">Read the master report ${icon("arrow")}</a><span>Illustrative intelligence</span></div></section></div><section aria-labelledby="recent-title"><div class="section-heading"><div><h2 id="recent-title">Today's moments</h2><p>A little context for everything that happened.</p></div><a class="text-btn" href="#videos">View video library ${icon("arrow")}</a></div><div class="clip-grid">${data.events.map(clipCard).join("")}</div></section>`;
  }

  function videos() {
    return `${heading("The evidence, all in one place", "Video library", "Four sample clips. Open any moment to explore its report and sensor timeline.")}<div class="library-toolbar"><label class="search-wrap" for="event-search">${icon("search")}<input type="search" id="event-search" placeholder="Search moments or reports…" value="${escape(search)}" aria-label="Search sample clips" /></label><select id="event-filter" aria-label="Filter by event type"><option value="all">All event types</option>${Object.entries(data.types).map(([key,type])=>`<option value="${key}" ${filter===key ? "selected" : ""}>${type.label}</option>`).join("")}</select><span id="results-count" class="results-count" role="status"></span></div><section class="clip-grid library-grid" id="library-results" aria-label="Sample video clips"></section><aside class="panel library-explainer">${icon("sparkle")}<div><h3>Each moment is evidence. Together, they tell a story.</h3><p>Individual reports explain one interaction. The master report connects the sequence to show what changed, what stayed secure, and how the delivery ended.</p><a class="text-btn" href="#master">Explore the master report ${icon("arrow")}</a></div></aside>`;
  }

  function updateLibrary() {
    const query = search.trim().toLowerCase();
    const events = data.events.filter(event => (filter === "all" || event.type === filter) && [event.title,event.summary,event.report,event.id,typeFor(event).label].join(" ").toLowerCase().includes(query));
    document.getElementById("library-results").innerHTML = events.length ? events.map(clipCard).join("") : `<div class="panel empty-state">${icon("search")}<h3>No matching moments</h3><p>Try a different search or choose all event types.</p><button class="text-btn" data-action="clear-filters">Clear filters ${icon("arrow")}</button></div>`;
    document.getElementById("results-count").textContent = `${events.length} of ${data.events.length} clips`;
  }

  function master() {
    return `${heading("Intelligence across the timeline", "The master report", "A connected account of today's delivery, built from all four sample events.", `<button class="btn" data-action="print" aria-label="Print master report">${icon("print")}Print</button><button class="btn primary" data-action="download-master" aria-label="Download master report">${icon("download")}Download report</button>`)}<section class="panel master-summary"><div class="master-label">${icon("sparkle")}Daily intelligence · Sample report</div><h2>${data.master.title}</h2><p>${data.master.summary}</p><div class="master-summary-meta"><span>${icon("video")}4 events reviewed</span><span>${icon("clock")}10:24 AM – 2:32 PM CDT</span><span>${icon("home")}${data.status.location}</span><span>${icon("check")}Delivery journey completed</span></div></section><div class="report-layout"><section class="panel report-panel"><div class="section-heading"><div><h2>The connected timeline</h2><p>Ordered evidence, from placement to pickup.</p></div><span class="badge gray">${data.shortDate}</span></div><ol class="timeline">${data.events.map(event=>`<li class="timeline-item"><span class="timeline-marker ${typeFor(event).color}">${icon(typeFor(event).icon)}</span><div><div class="timeline-item-top"><strong>${event.title}</strong><time datetime="${event.timestamp}">${event.time}</time></div><p>${event.summary}</p><span class="transition">Package ${event.before ? "present" : "empty"} ${icon("arrow")} ${event.after ? "present" : "empty"}</span><button class="text-btn" data-event="${event.id}">See evidence ${icon("arrow")}</button></div></li>`).join("")}</ol></section><section class="panel report-panel"><div class="section-heading"><div><h2>What the sequence tells us</h2><p>Connections an isolated clip would miss.</p></div></div>${data.master.insights.map(insight=>`<article class="insight"><div class="insight-heading">${icon(insight.icon)}${insight.title}</div><p>${insight.text}</p><div class="references" aria-label="Supporting events">${insight.references.map(id=>`<button class="reference" data-event="${id}" aria-label="Open supporting report ${id}">${id}</button>`).join("")}</div></article>`).join("")}<div class="report-end-state"><div class="eyebrow">Final recorded state · 2:32 PM</div><div class="end-state-row"><span>${icon("lock")}Locked</span><span>${icon("lid")}Lid closed</span><span>${icon("package")}Box empty</span></div></div><p class="sample-disclaimer">This report is written sample content that demonstrates the intended reasoning experience. It uses fictional camera, sensor, and access records. No AI model is connected.</p></section></div>`;
  }

  function render() {
    if (dialog.open) dialog.close();
    stopPlayback();
    if (!authenticated) { document.title = "Sign in · ParcelSentinel"; login(); return; }
    const route = location.hash === "#videos" ? "videos" : location.hash === "#master" ? "master" : "overview";
    const titles = {overview:"Overview", videos:"Video library", master:"Master report"};
    document.title = `${titles[route]} · ParcelSentinel`;
    app.innerHTML = `<div class="shell"><button class="menu-scrim" data-action="menu-close" aria-label="Close navigation" tabindex="-1"></button><aside class="sidebar" id="main-navigation">${brand()}<p class="sidebar-subtitle">RESIDENTIAL PACKAGE SECURITY</p><div class="workspace">${icon("home")}<div><strong>My home</strong><span>Home entrance</span></div><span class="badge">DEMO</span></div><div class="nav-label">YOUR WORKSPACE</div><nav class="nav" aria-label="Main navigation">${[["overview","grid","Overview"],["videos","video","Video library"],["master","sparkle","Master report"]].map(([key,glyph,label])=>`<a href="#${key}" class="${route===key ? "active" : ""}" ${route===key ? 'aria-current="page"' : ""}>${icon(glyph)}${label}${key==="videos" ? '<span class="nav-count">4</span>' : ""}</a>`).join("")}<a href="/live/">${icon("video")}Camera events</a></nav><div class="sidebar-bottom"><div class="prototype-note">${icon("leaf")}<strong>A vision in the making.</strong><p>Capstone prototype with sample activity. Built to make every delivery understandable.</p></div><div class="sidebar-user"><div class="avatar">U1</div><div class="user-info"><strong>user1</strong><span>Demo resident</span></div><button class="logout" data-action="logout" aria-label="Sign out" title="Sign out">${icon("logout")}</button></div></div></aside><main class="app-main"><header class="topbar"><div class="topbar-left"><button class="icon-btn mobile-menu" data-action="menu" aria-controls="main-navigation" aria-expanded="false" aria-label="Open navigation">${icon("menu")}</button><div class="breadcrumb">${icon("home")}<span>My home</span><span>/</span><strong>${titles[route]}</strong></div></div><div class="topbar-right"><span class="date">${data.date}</span><span class="demo-pill"><span class="dot"></span>Demo workspace · Sample data</span><div class="avatar" aria-label="Demo user user1">U1</div></div></header><div class="content">${route==="videos" ? videos() : route==="master" ? master() : overview()}<footer class="page-footer"><span>${icon("package")}ParcelSentinel · Team GateKeepers</span><span>Texas A&M University · CSCE 483</span></footer></div></main></div>`;
    if (route === "videos") {
      updateLibrary();
      document.getElementById("event-search").addEventListener("input",event=>{ search=event.target.value; updateLibrary(); });
      document.getElementById("event-filter").addEventListener("change",event=>{ filter=event.target.value; updateLibrary(); });
    }
    syncSidebar();
  }

  function stopPlayback() { if (timer !== null) clearInterval(timer); timer = null; }
  function currentStep() { return currentEvent.steps.filter(step=>step.at<=elapsed).at(-1) || currentEvent.steps[0]; }

  function updatePlayer() {
    if (!currentEvent || !dialog.open) return;
    const step = currentStep();
    document.getElementById("player-scene").innerHTML = scene(currentEvent,step);
    document.getElementById("video-step-label").textContent = step.label;
    document.getElementById("player-seek").value = elapsed;
    document.getElementById("player-time").textContent = `${duration(elapsed)} / ${duration(currentEvent.duration)}`;
    const play = document.getElementById("player-play");
    play.innerHTML = icon(timer === null ? "play" : "pause");
    play.setAttribute("aria-label",timer === null ? "Play simulated clip" : "Pause simulated clip");
    document.getElementById("sensor-lid").textContent = step.lid;
    document.getElementById("sensor-package").textContent = step.package ? "Present" : "Empty";
    document.getElementById("sensor-lock").textContent = step.lock;
    dialog.querySelectorAll(".evidence-step").forEach(button=>{
      const active = Number(button.dataset.seek) === step.at;
      button.classList.toggle("active",active);
      if (active) button.setAttribute("aria-current","step"); else button.removeAttribute("aria-current");
    });
  }

  function openEvent(id) {
    const event = data.events.find(event=>event.id===id);
    if (!event || !authenticated) return;
    stopPlayback(); currentEvent=event; elapsed=0;
    dialog.innerHTML = `<header class="dialog-header"><div><div class="eyebrow">Event report · ${event.id} · ${data.shortDate}</div><h2 id="dialog-title">${event.title}</h2></div><button class="icon-btn" data-action="close-dialog" aria-label="Close event report">${icon("close")}</button></header><div class="dialog-body"><section class="dialog-media" aria-label="Simulated clip and sensor evidence"><div class="video-stage"><div id="player-scene"></div><span class="camera-overlay"><span class="dot"></span>CAM 01 · SIMULATED CLIP</span><span class="video-step-label" id="video-step-label"></span></div><div class="player-controls"><button class="icon-btn" id="player-play" data-action="play" aria-label="Play simulated clip">${icon("play")}</button><input type="range" id="player-seek" aria-label="Simulated clip position in seconds" min="0" max="${event.duration}" step="1" value="0" /><span class="player-time" id="player-time"></span></div><p class="simulated-notice">${icon("info")}Illustrated sequence · Placeholder for future video footage</p><div class="sensor-snapshot"><div class="eyebrow">Sample sensors at this moment</div><div class="sensor-row"><span>Lid</span><strong id="sensor-lid"></strong></div><div class="sensor-row"><span>Package</span><strong id="sensor-package"></strong></div><div class="sensor-row"><span>Lock / access</span><strong id="sensor-lock"></strong></div><div class="sensor-row"><span>Event access record</span><strong>${event.authentication}</strong></div></div></section><section class="dialog-report" aria-label="Sample event analysis"><div class="dialog-report-meta">${badge(event)}<time datetime="${event.timestamp}">${event.time} CDT</time></div><h3>What happened</h3><p>${event.report}</p><h3>Key observations</h3><ul class="findings">${event.findings.map(text=>`<li>${icon("check")}<span>${text}</span></li>`).join("")}</ul><h3>The ordered evidence</h3><ol class="event-evidence">${event.steps.map(step=>`<li><button class="evidence-step" data-seek="${step.at}"><span class="evidence-time">${duration(step.at)}</span><span><strong>${step.label}</strong><small>${step.detail}</small></span></button></li>`).join("")}</ol></section></div><footer class="dialog-footer"><span>${icon("info")}Sample report · No AI model connected</span><button class="btn" data-action="download-event">${icon("download")}Download report</button></footer>`;
    dialog.showModal();
    updatePlayer();
    document.getElementById("player-seek").addEventListener("input",event=>{ elapsed=Number(event.target.value); if(elapsed>=currentEvent.duration) stopPlayback(); updatePlayer(); });
  }

  function toast(message) {
    clearTimeout(toastTimer);
    const element = document.getElementById("toast");
    element.textContent=message; element.classList.add("visible");
    toastTimer=setTimeout(()=>element.classList.remove("visible"),3000);
  }

  function eventText(event) {
    return `${event.id} — ${event.title}\n${data.shortDate} · ${event.time} CDT\nClassification: ${typeFor(event).label}\nAccess: ${event.authentication}\nOutcome: ${event.outcome}\n\n${event.report}\n\nKEY OBSERVATIONS\n${event.findings.map(text=>`- ${text}`).join("\n")}\n\nORDERED EVIDENCE\n${event.steps.map(step=>`${duration(step.at)} ${step.label}: ${step.detail} [lid: ${step.lid}; package: ${step.package ? "present" : "empty"}; lock/access: ${step.lock}]`).join("\n")}`;
  }

  function downloadReport(event=null) {
    const text = event ? eventText(event) : `MASTER REPORT — ${data.shortDate}\n${data.master.title}\n\n${data.master.summary}\n\nCROSS-EVENT INSIGHTS\n${data.master.insights.map(insight=>`${insight.title}\n${insight.text}\nSupporting events: ${insight.references.join(", ")}`).join("\n\n")}\n\nEVENT REPORTS\n\n${data.events.map(eventText).join("\n\n--------------------\n\n")}`;
    const blob = new Blob([`PARCELSENTINEL\nCAPSTONE DEMO — Fictional sample data, simulated clips, and handwritten reports. No AI model or hardware connected.\n\n${text}\n`],{type:"text/plain;charset=utf-8"});
    const url=URL.createObjectURL(blob);
    const link=document.createElement("a");
    link.href=url; link.download=`ParcelSentinel-${event ? event.id : "master-report"}-2026-10-12.txt`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    toast("Your sample report has been downloaded.");
  }

  document.addEventListener("click",event=>{
    if (event.target.closest(".nav a")) closeMenu();
    const target=event.target.closest("[data-action], [data-event], [data-seek]");
    if (!target) return;
    if (target.dataset.event) { openEvent(target.dataset.event); return; }
    if (target.dataset.seek !== undefined && currentEvent) { elapsed=Number(target.dataset.seek); updatePlayer(); return; }
    switch(target.dataset.action) {
      case "password": {
        const input=document.getElementById("password");
        const show=input.type === "password";
        input.type=show ? "text" : "password";
        target.innerHTML=icon(show ? "eyeOff" : "eye");
        target.setAttribute("aria-label",show ? "Hide password" : "Show password");
        target.setAttribute("aria-pressed",String(show)); break;
      }
      case "logout":
        authenticated=false; search=""; filter="all";
        try { sessionStorage.removeItem("parcel-demo-session"); } catch { /* Optional persistence. */ }
        history.replaceState(null,"",location.pathname+location.search); render(); break;
      case "menu": {
        const shell=document.querySelector(".shell");
        const open=shell.classList.toggle("menu-open");
        target.setAttribute("aria-expanded",String(open));
        syncSidebar();
        if (open) document.querySelector(".nav a.active").focus(); break;
      }
      case "menu-close": closeMenu(); break;
      case "close-dialog": dialog.close(); break;
      case "play":
        if (timer !== null) stopPlayback();
        else { if (elapsed>=currentEvent.duration) elapsed=0; timer=setInterval(()=>{elapsed++; if(elapsed>=currentEvent.duration) stopPlayback(); updatePlayer();},1000); }
        updatePlayer(); break;
      case "clear-filters":
        search=""; filter="all";
        document.getElementById("event-search").value=""; document.getElementById("event-filter").value="all"; updateLibrary(); break;
      case "print": window.print(); break;
      case "download-master": downloadReport(); break;
      case "download-event": if (currentEvent) downloadReport(currentEvent); break;
    }
  });

  function closeMenu() {
    document.querySelector(".shell")?.classList.remove("menu-open");
    const button=document.querySelector(".mobile-menu");
    button?.setAttribute("aria-expanded","false");
    syncSidebar();
    button?.focus();
  }

  function syncSidebar() {
    const sidebar=document.getElementById("main-navigation");
    if (sidebar) sidebar.inert=window.matchMedia("(max-width: 650px)").matches && !document.querySelector(".menu-open");
  }
  window.matchMedia("(max-width: 650px)").addEventListener("change",syncSidebar);

  dialog.addEventListener("close",()=>{stopPlayback();currentEvent=null;});
  dialog.addEventListener("click",event=>{
    if(event.target!==dialog) return;
    const rect=dialog.getBoundingClientRect();
    if(event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom) dialog.close();
  });
  document.addEventListener("keydown",event=>{
    if(event.key==="Escape" && document.querySelector(".menu-open")) closeMenu();
  });
  window.addEventListener("hashchange",()=>{render();window.scrollTo(0,0);document.getElementById("page-title")?.focus({preventScroll:true});});
  render();
})();
