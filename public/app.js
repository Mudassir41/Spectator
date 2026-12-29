"use strict";
const $ = (s) => document.querySelector(s);
const icon = (name, size = 18) =>
  `<svg width="${size}" height="${size}" aria-hidden="true"><use href="/icons.svg#${name}"/></svg>`;
const safe = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const labels = {
  pending: "Awaiting review",
  sent_back: "Sent back",
  false_alarm: "False alarm",
  incident: "Incident",
  inconclusive: "Unresolved",
  info: "Info",
  withheld: "Withheld",
  none: "None",
  unknown: "Unknown",
};
const title = (s) =>
  safe(
    labels[s] ||
      String(s)
        .replaceAll("_", " ")
        .replace(/^./, (c) => c.toUpperCase()),
  );
const color = (s) =>
  ["incident", "high", "impacted", "failed", "degraded", "rejected"].includes(s)
    ? "red"
    : ["sent_back", "medium", "unknown", "inconclusive", "missing"].includes(s)
      ? "amber"
      : ["healthy", "approved", "supported", "succeeded", "ok"].includes(s)
        ? "green"
        : ["low", "false_alarm", "pending", "review"].includes(s)
          ? "blue"
          : "gray";
const tag = (s) => `<span class="tag ${color(s)}">${title(s)}</span>`;
const when = (value) =>
  new Date(value).toLocaleString("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }) + " UTC";
const key = "spectator.lab.v1",
  roleKey = "spectator.role",
  modal = $("#modal"),
  main = $("#content");
const scenarios = {
  schema: "Column rename",
  monitor: "Shifted monitor window",
  throttle: "API rate limit",
  quality: "Invalid or duplicate rows",
  unknown: "Missing logs",
  healthy: "Healthy control",
};
const titles = {
  overview: "Overview",
  inbox: "Investigations",
  queue: "Review queue",
  history: "Decision history",
};
const homes = { engineer: "inbox", reviewer: "queue", admin: "overview" };
const allowed = {
  engineer: ["inbox"],
  reviewer: ["queue", "history"],
  admin: ["overview", "inbox", "history"],
};
const navs = {
  engineer: [["inbox", "Investigations", "Inbox"]],
  reviewer: [
    ["queue", "Review queue", "ListChecks"],
    ["history", "Decision history", "History"],
  ],
  admin: [
    ["overview", "Overview", "Gauge"],
    ["inbox", "Investigations", "Inbox"],
    ["history", "Decision history", "History"],
  ],
};
const roleCopy = {
  engineer: {
    name: "Engineer",
    blurb:
      "Investigate alerts, run the pipeline lab and leave notes for review.",
    icon: "FlaskConical",
  },
  reviewer: {
    name: "Reviewer",
    blurb: "Check evidence and approve, reject or send back proposals.",
    icon: "ClipboardCheck",
  },
  admin: {
    name: "Admin",
    blurb:
      "View model usage, permissions and decision history in read-only mode.",
    icon: "Gauge",
  },
};
const names = {
  "schema contract": "Missing query column",
  monitoring: "Monitor window mismatch",
  "API throttling": "Upstream rate limit",
  "data quality": "Invalid or duplicate rows",
  unknown: "Unexplained volume drop",
  none: "Healthy shipment batch",
};
const types = {
  incident: "Confirmed incidents",
  false_alarm: "False alarms",
  inconclusive: "Unresolved",
  healthy: "Healthy",
};
const caseTitle = (c) =>
  names[c.report.failure_domain] || title(c.report.failure_domain);
const code = (c) => "INV-" + String(c.number).padStart(3, "0");
const metric = (c) =>
  c.report.comparison.find((m) => m.field.endsWith(".row_count")) || {};
const stamp = (c) =>
  c.created || c.report.timeline.at(-1)?.time || c.report.evidence[0]?.time;
const mode = document.documentElement.dataset.mode;
let guidance =
  mode === "local"
    ? "New runs try local Ollama and fall back to rules when unavailable."
    : mode === "offline"
      ? "New runs use local diagnostic rules without inference."
      : "The server runs live AI tool selection and verifies each finding against SQL records.";
const recorded = (c) => !c.created;
const source = (c) => {
  if (recorded(c)) return "Qwen replay";
  const status = c.report.usage.status;
  if (status === "Gemini") return "Gemini Flash-Lite";
  if (status === "MiniLM") return "MiniLM";
  if (status === "local model") return "Live local model";
  return "Lab · rules only";
};
const asButton = (action, name, label, cls = "btn") =>
  `<button class="${cls}" data-act="${action}">${name ? icon(name, 17) : ""}${label}</button>`;
const risky = (text) =>
  /@|(?:password|token|secret|api.key)\s*[:=]|bearer\s|\d{9}/i.test(text);
let remote = false,
  refreshing = false,
  changeId = 0;
let ready = false,
  loaded = false,
  role = "",
  base = [],
  cases = [],
  scope = "inbox",
  filter = "",
  severity = "",
  review = "",
  query = "",
  sort = "default",
  reverse = false,
  selected = null,
  tab = "Overview",
  timer;
function notify(msg) {
  $("#toast").textContent = msg;
  $("#toast").classList.add("show");
  clearTimeout(timer);
  timer = setTimeout(() => $("#toast").classList.remove("show"), 4200);
}
function storeRead() {
  const data = localStorage.getItem(key);
  return data
    ? JSON.parse(data)
    : { runs: [], votes: {}, notes: {}, counter: base.length };
}
function attach(c, data) {
  const event = !remote && data.votes?.[c.case_id];
  const next = event
    ? { ...c, status: event.status, history: [event] }
    : { ...c };
  const note = data.notes?.[c.case_id];
  return note ? { ...next, handoff: note } : next;
}
function sync(data) {
  if (remote) {
    cases = base;
    return;
  }
  data ??= storeRead();
  cases = [...base.map((c, i) => ({ ...c, number: i + 1 })), ...data.runs].map(
    (c) => attach(c, data),
  );
}
async function update(change) {
  const write = () => {
    const data = storeRead();
    if (!data.notes) data.notes = {};
    change(data);
    localStorage.setItem(key, JSON.stringify(data));
    sync(data);
  };
  if (navigator.locks) await navigator.locks.request(key, write);
  else write();
}
function clearFilters() {
  query = severity = filter = review = "";
  sort = "default";
  reverse = false;
}
function storageNote() {
  return remote
    ? "Shared on Supabase. All visitors can see cases, notes and decisions."
    : "Cases, decisions and handoff notes stay in this browser.";
}
function canSee(c) {
  if (!c || !role) return false;
  if (role === "reviewer")
    return c.status === "pending" || c.history.length > 0;
  return true;
}
function home() {
  return homes[role] || "inbox";
}
function gate(on) {
  document.body.classList.toggle("gate", on);
  if (on) {
    document.body.classList.remove("open");
    $("#side").innerHTML = "";
    $("#crumbs").innerHTML = "";
  }
}
function welcome() {
  gate(true);
  selected = null;
  if (modal.open) modal.close();
  document.title = "Spectator · Choose a role";
  main.innerHTML = `<section class="welcome">
    <div class="welcomehead">
      <svg viewBox="0 0 40 40" width="42" height="42" aria-hidden="true"><circle cx="20" cy="20" r="17" stroke="#81acff" stroke-width="3"/><path d="M4 20Q20 -2 36 20Q20 42 4 20Z" fill="#6797ff" stroke="none"/><circle cx="20" cy="20" r="7" fill="#fff" stroke="none"/><circle cx="20" cy="20" r="3" fill="#143368" stroke="none"/></svg>
      <div class="wordmark">Spectator</div><span class="eyebrow">Shipment lab</span>
    </div>
    <h1>Choose your role</h1><p class="lead">Follow a shipment alert from investigation to human review.</p>
    <div class="roles">${Object.entries(roleCopy)
      .map(
        ([id, item]) =>
          `<button type="button" class="role" data-role="${id}"><span class="tile ${{ engineer: "blue", reviewer: "amber", admin: "green" }[id]}">${icon(item.icon, 22)}</span><span><b>${item.name}</b><small>${item.blurb}</small></span>${icon("ChevronRight", 18)}</button>`,
      )
      .join("")}</div>
    <div class="limits">${icon("ShieldCheck", 20)}<p><strong>Demo workspace</strong> · Anyone can switch roles. ${mode === "hosted" ? "Treat cases and notes as public." : "Records stay in this browser."} Use synthetic details only. Approval never changes a pipeline.</p></div>
  </section>`;
}
function denied(message) {
  gate(false);
  selected = null;
  scope = home();
  frame();
  document.title = "Unavailable · Spectator";
  main.innerHTML = `<div class="empty panel deny">${icon("ShieldCheck", 32)}<h1>View unavailable</h1><p>${safe(message)}</p><a class="btn primary" href="#${home()}">Go to ${titles[home()]}</a></div>`;
}
async function choose(next) {
  if (!Object.hasOwn(roleCopy, next) || !ready) return;
  role = next;
  sessionStorage.setItem(roleKey, role);
  if (modal.open) modal.close();
  clearFilters();
  try {
    if (mode === "hosted" && (!loaded || remote)) {
      gate(true);
      main.innerHTML = `<p class="boot">Loading the shared investigation workspace…</p>`;
      await loadWorkspace();
    }
    loaded = true;
    sync();
    if (!location.hash) history.replaceState(null, "", "#" + home());
    route();
  } catch {
    role = "";
    sessionStorage.removeItem(roleKey);
    gate(true);
    main.innerHTML =
      "<h1>Workspace unavailable</h1><p>Check the connection and enable site storage, then reload.</p>";
  }
}
function switchRole() {
  role = "";
  sessionStorage.removeItem(roleKey);
  selected = null;
  tab = "Overview";
  clearFilters();
  if (modal.open) modal.close();
  document.body.classList.remove("open");
  modal.replaceChildren();
  clearTimeout(timer);
  $("#toast").classList.remove("show");
  window.scrollTo(0, 0);
  if (location.hash)
    history.replaceState(null, "", location.pathname + location.search);
  welcome();
}
function frame() {
  const items = navs[role] || [];
  $("#side").innerHTML =
    `<a href="#${home()}" class="brand"><svg viewBox="0 0 40 40" width="35" height="35" aria-hidden="true"><circle cx="20" cy="20" r="17" stroke="#81acff" stroke-width="3"/><path d="M4 20Q20 -2 36 20Q20 42 4 20Z" fill="#6797ff" stroke="none"/><circle cx="20" cy="20" r="7" fill="#fff" stroke="none"/><circle cx="20" cy="20" r="3" fill="#143368" stroke="none"/></svg>Spectator</a>
 <small>Workspace</small>${items
   .map(
     ([s, label, ico]) =>
       `<a href="#${s}" class="nav ${scope === s ? "active" : ""}">${icon(ico)}${label}${s === "queue" ? `<b>${cases.filter((c) => c.status === "pending").length}</b>` : ""}</a>`,
   )
   .join("")}
 ${remote ? asButton("refresh", "RefreshCw", "Refresh cases", "nav") : ""}
 <small>Tools</small>${role === "engineer" ? asButton("run", "FlaskConical", "Pipeline lab", "nav") : ""}${asButton("help", "CircleHelp", "How it works", "nav")}
 <a href="https://github.com/Mudassir41/Spectator" class="nav" target="_blank" rel="noopener">${icon("BookOpen")}Documentation${icon("ExternalLink", 14)}</a>
 <div class="bottom"><div>${icon("ShieldCheck", 19)}${roleCopy[role].name} · demo role</div><p>${storageNote()} No pipeline writes.</p></div>`;
  $("#crumbs").innerHTML =
    `${asButton("menu", "Menu", "Menu", "menu")}<strong class="mobileName">Spectator</strong><span class="trail">Operations ${icon("ChevronRight", 14)}</span><a href="#${scope}">${titles[scope] || titles[home()]}</a>${selected ? icon("ChevronRight", 14) + code(selected) : ""}<span class="chip">${roleCopy[role].name}</span>${asButton("switch-role", "Users", "Switch role", "switch")}<span class="lab">${icon("Database", 15)}${remote ? "Shared demo" : "Shipment lab"}</span>${asButton("help", "CircleHelp", "Help", "help")}`;
}
function route() {
  if (!ready) return;
  if (modal.open) modal.close();
  document.body.classList.remove("open");
  if (!role) {
    welcome();
    return;
  }
  if (!loaded) return;
  gate(false);
  const raw = location.hash.slice(1);
  if (!raw) {
    location.replace("#" + home());
    return;
  }
  const [path, id, which] = raw.split("/");
  if (!Object.hasOwn(titles, path) || !(allowed[role] || []).includes(path)) {
    denied(
      Object.hasOwn(titles, path)
        ? titles[path] +
            " is not available for the " +
            roleCopy[role].name +
            " role."
        : "That link is not a Spectator view.",
    );
    return;
  }
  if (path !== scope) clearFilters();
  scope = path;
  selected = id ? cases.find((c) => c.case_id === id) : null;
  if (id && !selected) {
    denied("That investigation is not in this workspace.");
    return;
  }
  if (
    selected &&
    (scope === "overview" || (scope === "history" && !selected.history.length))
  ) {
    denied("That case is outside this view.");
    return;
  }
  if (selected && !canSee(selected)) {
    denied("This case is outside the Reviewer view.");
    return;
  }
  tab = which === "review" ? "Review" : "Overview";
  frame();
  if (selected) detail();
  else if (scope === "overview") overview();
  else inbox();
  document.title = (selected ? code(selected) : titles[scope]) + " · Spectator";
  window.scrollTo(0, 0);
}
function options(items, value) {
  return Object.entries(items)
    .map(
      ([id, label]) =>
        `<option value="${id}" ${id === value ? "selected" : ""}>${label}</option>`,
    )
    .join("");
}
function overview() {
  const pending = cases.filter((c) => c.status === "pending").length;
  const withheld = cases.filter((c) => c.status === "withheld").length;
  const outcomes = ["approved", "sent_back", "rejected"].map((status) => [
    status,
    cases.filter((c) => c.status === status).length,
  ]);
  const usage = {};
  for (const c of cases) usage[source(c)] = (usage[source(c)] || 0) + 1;
  const cards = [
    ["All investigations", cases.length, "Layers", "blue"],
    ["Awaiting review", pending, "ClipboardCheck", "amber"],
    [
      "Decisions recorded",
      outcomes.reduce((n, [, v]) => n + v, 0),
      "History",
      "green",
    ],
    ["Advice withheld", withheld, "ShieldCheck", "gray"],
  ];
  main.innerHTML = `<div class="pagehead"><div><h1>Admin overview</h1><p>Track investigations and review decisions in this workspace.</p></div></div>
 <div class="metrics">${cards.map(([label, n, ico, t]) => `<div class="metric"><span class="tile ${t}">${icon(ico, 21)}</span><span>${label}<strong>${n}</strong></span></div>`).join("")}</div>
 <div class="split">
  <section class="panel block"><h2>Decisions by outcome</h2>${
    outcomes.some(([, n]) => n)
      ? outcomes.map(([status, n]) => fact(title(status), n)).join("")
      : `<p class="muted">No decisions recorded yet.</p>`
  }${fact("Queue", pending + " pending")}${fact("Storage", remote ? "Shared Supabase demo" : "This browser")}</section>
  <section class="panel block"><h2>Model usage</h2>${
    Object.keys(usage).length
      ? Object.entries(usage)
          .map(([name, n]) => fact(safe(name), n))
          .join("")
      : `<p class="muted">No investigations loaded.</p>`
  }<p class="muted">Counts use the planner actually recorded on each case.</p></section>
 </div>
 <section class="panel block"><h2>Role permissions</h2>
  <div class="scroll"><table class="matrix"><thead><tr><th>Action</th><th>Engineer</th><th>Reviewer</th><th>Admin</th></tr></thead><tbody>
  ${[
    ["View all investigations", "Yes", "No", "Yes"],
    ["View withheld cases", "Yes", "No", "Yes"],
    ["Run pipeline lab", "Yes", "No", "No"],
    ["Add handoff note", "Yes", "No", "No"],
    ["Review queue and vote", "No", "Yes", "No"],
    ["Decision history", "On the case", "Yes", "Yes"],
    ["Admin overview", "No", "No", "Yes"],
  ]
    .map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join("")}</tr>`)
    .join("")}
  </tbody></table></div>
  <p class="muted">Each proposal accepts one decision. Approvals never apply changes.</p>
 </section>
 <div class="note">${icon("Cpu", 16)}<span>${guidance}</span></div>`;
}
function inbox() {
  const dashboard = scope === "inbox";
  const cards = [
    ["", "All investigations", "Layers", "blue"],
    ["incident", "Confirmed incidents", "TriangleAlert", "red"],
    ["pending", "Awaiting review", "ClipboardCheck", "amber"],
    ["withheld", "Advice withheld", "ShieldCheck", "gray"],
  ];
  const sub = {
    inbox:
      role === "admin"
        ? "Read-only record of every investigation, including withheld cases."
        : "Inspect evidence, run the lab and leave a handoff for review.",
    queue:
      "Inspect the evidence before recording a decision. Eligible cases are already queued.",
    history: remote
      ? "Decisions from all visitors to this shared demo."
      : "Decisions recorded in this browser. No changes were applied.",
  };
  main.innerHTML = `<div class="pagehead"><div><h1>${titles[scope]}</h1><p>${sub[scope]}</p></div>${role === "engineer" && dashboard ? asButton("run", "Plus", "Run investigation", "btn primary") : ""}</div>
 ${dashboard ? `<div class="metrics">${cards.map(([id, label, ico, t]) => `<button data-card="${id}"><span class="tile ${t}">${icon(ico, 21)}</span><span>${label}<strong>${cases.filter((c) => !id || c.report.disposition === id || c.status === id).length}</strong></span></button>`).join("")}</div>` : ""}
 <section class="panel list"><div class="toolbar"><label class="search">${icon("Search", 17)}<input id="search" aria-label="Search cases" type="search" placeholder="Search by ID, issue or pipeline" value="${safe(query)}"></label>
 <select id="verdict" aria-label="Finding">${options({ "": "All findings", ...types }, filter)}</select>
 <select id="severity" aria-label="Severity">${options({ "": "All severities", high: "High", medium: "Medium", low: "Low", info: "Info" }, severity)}</select>
 ${scope !== "queue" ? `<select id="review" aria-label="Review status">${options({ "": "All reviews", ...(dashboard ? { pending: "Awaiting review", withheld: "Withheld" } : {}), approved: "Approved", sent_back: "Sent back", rejected: "Rejected" }, review)}</select>` : ""}
 ${asButton("clear", "RotateCcw", "Clear filters", "reset")}</div>
 <div class="scroll"><table><thead><tr>${[
   ["number", "Case"],
   ["created", "Time"],
   ["severity", "Severity"],
   ["disposition", "Finding"],
   ["output", "Rows written"],
   ["status", "Review"],
 ]
   .map(
     ([k, v]) =>
       `<th><button data-sort="${k}">${v}${icon("ArrowUpDown", 13)}</button></th>`,
   )
   .join(
     "",
   )}<th aria-label="Open"></th></tr></thead><tbody id="rows"></tbody></table></div><div id="empty"></div>
 <footer><span id="count"></span><span>${icon("Database", 14)} Synthetic shipments</span></footer></section>
 <div class="note">${icon("Cpu", 16)}<span>${guidance}</span></div>`;
  $("#search").oninput = (e) => {
    query = e.target.value;
    listRows();
  };
  $("#verdict").onchange = (e) => {
    filter = e.target.value;
    listRows();
  };
  $("#severity").onchange = (e) => {
    severity = e.target.value;
    listRows();
  };
  if ($("#review"))
    $("#review").onchange = (e) => {
      review = e.target.value;
      listRows();
    };
  listRows();
}
function listRows() {
  const group = cases.filter((c) =>
    scope === "queue"
      ? c.status === "pending"
      : scope === "history"
        ? c.history.length
        : role === "reviewer"
          ? canSee(c)
          : true,
  );
  const rows = group.filter(
    (c) =>
      (!review || c.status === review) &&
      (!severity || severity === c.report.severity) &&
      (!filter || filter === c.report.disposition) &&
      [
        code(c),
        caseTitle(c),
        c.report.resource,
        c.report.failure_domain,
        c.report.summary,
        c.history[0]?.reviewer,
        c.handoff?.text,
        source(c),
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  const val = (c) =>
    sort === "default"
      ? scope === "history"
        ? -Date.parse(c.history[0].time)
        : recorded(c) || c.initial
          ? c.number
          : -c.number
      : sort === "output"
        ? Number(metric(c).after)
        : sort === "created"
          ? Date.parse(stamp(c) || 0)
          : sort === "severity"
            ? ["high", "medium", "low", "info"].indexOf(c.report.severity)
            : c[sort] || c.report[sort];
  rows.sort(
    (a, b) =>
      (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : 0) * (reverse ? -1 : 1),
  );
  $("#rows").innerHTML = rows
    .map((c) => {
      const r = c.report,
        m = metric(c),
        pct =
          Math.max(
            0,
            Math.min(100, (100 * Number(m.after)) / Number(m.before)),
          ) || 0;
      const time = stamp(c);
      return `<tr data-case="${c.case_id}"><td><a class="case" href="#${scope}/${c.case_id}${scope === "inbox" ? "" : "/review"}">${caseTitle(c)}</a><div class="muted id">${code(c)} <i>·</i> ${source(c)}${c.handoff ? " · Handoff" : ""}${!recorded(c) && !c.initial ? " · New run" : ""}</div></td>
 <td><div class="muted id">${time ? when(time) : "—"}</div></td>
 <td><span class="severity ${color(r.severity)}">${title(r.severity)}</span></td><td>${tag(r.disposition)}</td>
 <td><div class="output"><span><b>${safe(m.after)}</b> / ${safe(m.before)}</span><div class="track"><div style="width:${pct}%"></div></div></div></td>
 <td><span class="state ${color(c.status)}">${icon({ pending: "Clock3", withheld: "CircleDashed", approved: "CircleCheck", rejected: "X", sent_back: "RotateCcw" }[c.status], 16)}${title(c.status)}</span>${scope === "history" ? `<div class="muted id">${safe(c.history[0].reviewer)} · rev ${c.history[0].revision} · ${when(c.history[0].time)}</div>` : ""}${scope === "queue" && c.handoff ? `<div class="muted id preview">${safe(c.handoff.text)}</div>` : ""}</td><td>${icon("ChevronRight", 16)}</td></tr>`;
    })
    .join("");
  const empty =
    scope === "history"
      ? "No decisions yet"
      : scope === "queue"
        ? "No proposals awaiting review"
        : "No investigations";
  $("#empty").innerHTML = rows.length
    ? ""
    : `<div class="empty">${icon("Inbox", 32)}<h3>${group.length ? "No matching investigations" : empty}</h3>${group.length ? asButton("clear", "", "Clear filters") : `<a href="#${home()}">Back to ${titles[home()]}</a>`}</div>`;
  $("#count").textContent =
    rows.length + " of " + group.length + " investigations";
  $(".reset").disabled = !(
    query ||
    filter ||
    review ||
    severity ||
    sort !== "default"
  );
  document
    .querySelectorAll("[data-sort]")
    .forEach((b) =>
      b.parentNode.setAttribute(
        "aria-sort",
        sort === b.dataset.sort
          ? reverse
            ? "descending"
            : "ascending"
          : "none",
      ),
    );
  document
    .querySelectorAll("[data-card]")
    .forEach((b) =>
      b.classList.toggle(
        "chosen",
        !!b.dataset.card && [filter, review].includes(b.dataset.card),
      ),
    );
}

const refs = (o) =>
  (o.evidence_ids || [])
    .map(
      (id) =>
        `<button class="ref" data-ref="${safe(id)}">${safe(id.replace("ev_", "E"))}</button>`,
    )
    .join("");
const bullets = (a) =>
  a?.length ? `<ul>${a.map((v) => `<li>${safe(v)}</li>`).join("")}</ul>` : "";
const block = (head, body) =>
  `<section class="panel block"><h2>${head}</h2>${body}</section>`;
const fact = (key, value) =>
  `<div class="fact"><span>${key}</span><b>${value}</b></div>`;
function handoffBlock(c) {
  const note = c.handoff;
  const shown = note
    ? `<p>${safe(note.text)}</p><span class="muted">Engineer note · ${when(note.time)}</span>`
    : `<p class="muted">Leave context for the reviewer.</p>`;
  if (role === "engineer" && c.status === "pending")
    return block(
      "Engineer handoff",
      `${shown}<form id="handoff"><label>Handoff note<textarea rows="3" name="note" required maxlength="280" placeholder="Concise context for the reviewer">${note ? safe(note.text) : ""}</textarea></label>
 <p class="muted">${remote ? "Visible to every demo visitor." : "Already in the review queue."} Use synthetic details only.</p>
 <div class="buttons"><button class="btn primary">Save note</button></div></form>`,
    );
  if (note) return block("Engineer handoff", shown);
  return "";
}
function detail() {
  const c = selected,
    r = c.report,
    u = r.usage,
    p = c.proposal,
    m = metric(c);
  const tabs = [
    "Overview",
    "Timeline",
    "Evidence",
    "Hypotheses",
    "Tool calls",
    "Review",
  ];
  const chain = [
    ...r.impact.filter((x) => x.direction === "upstream").reverse(),
    ...r.impact.filter((x) => x.direction !== "upstream"),
  ];
  const planner = u.tools.length
    ? block(
        "AI tool selection",
        fact("Planner", source(c)) +
          fact("First check", title(u.tools[0])) +
          (u.observation ? "<p>" + safe(u.observation) + "</p>" : "") +
          (u.similarities
            ? "<details><summary>Tool similarity scores</summary>" +
              Object.entries(u.similarities)
                .sort((a, b) => b[1] - a[1])
                .map(([k, v]) => fact(title(k), Number(v).toFixed(3)))
                .join("") +
              '<p class="muted">Similarity ranks the reads. It does not measure confidence in the diagnosis.</p></details>'
            : "") +
          (u.fallback
            ? '<p class="muted">' +
              safe(u.fallback) +
              ". MiniLM ran on the server.</p>"
            : ""),
      )
    : "";
  let body = "";
  if (tab === "Overview") {
    body =
      block(
        "Diagnosis",
        `<p class="lead">${safe(r.root_cause || r.summary)}</p>
  <div class="numbers">${[
    ["Alert reading", r.signal.observed_value],
    ["Required", r.signal.threshold],
    ["Rows written", m.after],
    ["Prior average", m.before],
  ]
    .map(([k, v]) => `<div>${k}<b>${safe(v)}</b></div>`)
    .join("")}</div>
  ${r.missing.length ? "<h3>Missing evidence</h3>" + bullets(r.missing) : '<p class="muted">No evidence gaps recorded.</p>'}`,
      ) +
      planner +
      block(
        "Dependency path",
        chain
          .map(
            (a) =>
              `<div class="step"><div class="node ${color(a.status)}">${icon(a.direction === "target" ? "Workflow" : "Database", 17)}</div><div><b>${safe(a.resource)}</b><div class="muted">${title(a.direction)} ${refs(a)}</div></div>${tag(a.status)}</div>`,
          )
          .join(""),
      ) +
      block(
        "Supporting claims",
        r.claims
          .map((a) => `<p class="record">${safe(a.text)} ${refs(a)}</p>`)
          .join("") || "No supported claims.",
      );
  } else if (tab === "Review") {
    body = block(
      c.status === "withheld" ? "Why advice was withheld" : "Proposed change",
      `<p class="lead">${safe(p.change || p.reason)}</p>${refs(p)}${p.change ? "<h3>Basis</h3><p>" + safe(p.reason) + "</p><h3>Scope</h3>" + bullets(p.scope) + "<h3>Impact</h3><p>" + safe(p.impact) + "</p>" : ""}${p.missing.length ? "<h3>Missing proof</h3>" + bullets(p.missing) : ""}`,
    );
    if (p.eligible)
      body +=
        block(
          "Risks and prerequisites",
          bullets(p.risks) +
            "<h3>Before any change</h3>" +
            bullets(p.prerequisites),
        ) +
        block("Validation", bullets(p.validation)) +
        block(
          "Rollback",
          `<p>${safe(p.rollback_trigger)}</p>${bullets(p.rollback_steps)}`,
        );
  } else {
    const items =
      tab === "Evidence"
        ? r.evidence
        : tab === "Timeline"
          ? r.timeline
          : tab === "Hypotheses"
            ? r.hypotheses
            : r.trace;
    body = block(
      tab + " · " + items.length,
      items
        .map(
          (
            a,
            i,
          ) => `<article class="record"><b>${a.time ? when(a.time) : String(i + 1).padStart(2, "0") + " &nbsp; " + safe(a.title || a.tool)}</b> ${a.status ? tag(a.status) : ""}
  ${a.id ? `<h3>${safe(a.id)} · ${safe(a.source)}</h3><pre>${safe(a.excerpt)}</pre>` : `<p>${safe(a.event || a.reason || a.purpose)}</p>${refs(a)}`}</article>`,
        )
        .join(""),
    );
  }
  const vote = c.history[0];
  const controls = vote
    ? `<p>${safe(vote.note)}</p><span class="muted">${safe(vote.reviewer)} · revision ${safe(vote.revision)} · ${when(vote.time)}</span>`
    : c.status === "withheld"
      ? `<p>${safe(p.reason)}</p>`
      : role === "reviewer" && tab === "Review"
        ? `
 <form id="vote"><p class="muted">Recording as <b>Demo reviewer</b>. One decision per snapshot.</p><label>Decision note<textarea rows="3" name="note" required maxlength="500" placeholder="Explain your decision"></textarea></label>
 <p class="muted">${remote ? "This decision and note will be public. " : ""}Use synthetic details only.</p>
 <div class="buttons"><button class="btn primary" value="approve">Approve</button><button class="btn" value="send_back">Send back</button><button class="btn danger" value="reject">Reject</button></div></form>`
        : role === "reviewer"
          ? `<p>${safe(p.change)}</p>${asButton("review", "ClipboardCheck", "Review proposal", "btn primary")}`
          : `<p>${safe(p.change || p.reason)}</p><p class="muted">${role === "engineer" ? "Read-only. A reviewer records the decision." : "Read-only. Admin cannot vote or run the lab."}</p>`;
  main.innerHTML = `<a class="return" href="#${scope}">${icon("ArrowLeft", 15)}${titles[scope]}</a><div class="pagehead"><div><h1>${caseTitle(c)}</h1><p class="identity">${code(c)} · revision ${safe(c.revision)} · ${safe(r.resource)} ${tag(r.disposition)}</p></div><div class="buttons">${asButton("json", "FileJson", "JSON")}${asButton("text", "FileText", "Text")}${asButton("print", "Download", "Print / PDF")}</div></div>
 <nav class="tabs">${tabs.map((t) => `<button data-tab="${t}" class="${tab === t ? "current" : ""}">${t}</button>`).join("")}</nav>
 <div class="split"><div>${body}</div><div>
 ${handoffBlock(c)}
 ${block("Human review", tag(c.status) + controls + '<div class="note">' + icon("ShieldCheck") + "Approval never applies a change.</div>")}
 ${block("Investigation details", fact("Run type", source(c)) + fact("Severity", title(r.severity)) + fact("Confidence", title(r.confidence)) + fact("Domain", title(r.failure_domain)) + fact("Revision", safe(c.revision)) + (stamp(c) ? fact("Investigated", when(stamp(c))) : "") + (vote ? fact("Decided", when(vote.time)) : "") + "<details><summary>Model details</summary>" + fact("Planner", title(u.status)) + fact("Model", safe(u.model || "None")) + fact("Tool calls", u.tool_calls) + fact("Tokens in / out", (u.input_tokens ?? "—") + " / " + (u.output_tokens ?? "—")) + fact("Runtime", u.elapsed_ms + " ms") + "</details>" + '<p class="muted">Timeline events use the synthetic lab clock.</p>')}
 </div></div>`;
  if ($("#vote")) $("#vote").onsubmit = decide;
  if ($("#handoff")) $("#handoff").onsubmit = saveNote;
}
function dialog(head, content) {
  modal.innerHTML = `<div class="dialoghead"><h2>${head}</h2>${asButton("close", "X", "Close", "close")}</div>${content}`;
  modal.showModal();
}
function openLab() {
  if (role !== "engineer")
    return notify("Only the Engineer role can run the lab.");
  dialog(
    "Run investigation",
    `<p>Choose a condition for a new shipment batch. The lab runs SQL in a disposable SQLite database. Spectator receives only the alert and database.</p>
 <form id="run"><label>Lab condition<select name="scenario">${options(scenarios, "schema")}</select></label>
 <p class="note">${icon("Cpu")}${guidance}</p>
 <div class="buttons"><button class="btn primary">${icon("Play", 16)}Run now</button><span role="status" id="running"></span></div></form>`,
  );
  const form = $("#run");
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (role !== "engineer") return;
    const btn = form.querySelector("button"),
      status = $("#running");
    btn.disabled = true;
    status.textContent =
      mode === "local"
        ? "Running diagnostics and checking Ollama…"
        : "Investigating…";
    try {
      const response = await fetch("/api/lab", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Spectator-Role": role,
        },
        body: JSON.stringify({ scenario: form.scenario.value }),
      });
      if (response.status === 403) throw Error("role");
      if (response.status === 409) throw Error("full");
      if (!response.ok) throw Error();
      const result = await response.json();
      if (!result.report || !result.proposal) throw Error();
      if (remote) {
        await loadHosted();
      } else
        await update((data) => {
          if (data.runs.length >= 60) throw Error("limit");
          data.runs.push({
            ...result,
            number: ++data.counter,
            created: new Date().toISOString(),
          });
        });
      if (role === "engineer" && modal.contains(form) && modal.open) {
        modal.close();
        clearFilters();
        location.hash = "inbox/" + result.case_id;
      } else if (role && !selected) {
        route();
      }
      if (role !== "engineer") return;
      notify(
        !result.report.usage.tools.length
          ? "Inspection completed with rules. The model was unavailable."
          : "Investigation completed · " + source({ ...result, created: true }),
      );
    } catch (error) {
      status.textContent =
        error.message === "full"
          ? "The shared lab is full. Existing investigations remain available."
          : error.message === "limit"
            ? "Lab limit reached. Export your cases before clearing site data."
            : error.message === "role"
              ? "This role cannot run the lab."
              : "Run failed. Check your connection and browser storage.";
    } finally {
      btn.disabled = false;
    }
  };
}
async function saveNote(e) {
  e.preventDefault();
  if (role !== "engineer" || !selected || selected.status !== "pending") return;
  const text = new FormData(e.currentTarget).get("note").trim();
  if (!text) return notify("Enter a concise handoff note.");
  if (risky(text))
    return notify("Remove email addresses, credentials and long numbers.");
  const id = selected.case_id;
  try {
    if (remote) {
      const response = await fetch("/api/lab", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Spectator-Role": role,
        },
        body: JSON.stringify({
          case_id: id,
          handoff: text,
          note_version: selected.note_version,
        }),
      });
      if (response.status === 409) {
        await loadHosted();
        route();
        return notify(
          "The case changed. Check the latest handoff and decision.",
        );
      }
      if (!response.ok) throw Error("database");
      await loadHosted();
    } else
      await update((data) => {
        if (
          role !== "engineer" ||
          selected?.case_id !== id ||
          selected.status !== "pending" ||
          data.votes?.[id]
        )
          throw Error("closed");
        data.notes[id] = {
          text: text.slice(0, 280),
          time: new Date().toISOString(),
        };
      });
    if (role !== "engineer" || selected?.case_id !== id) return;
    selected = cases.find((c) => c.case_id === id);
    detail();
    notify("Handoff saved. Switch to Reviewer to see it in the queue.");
  } catch (err) {
    notify(
      err.message === "closed"
        ? "This case is no longer open."
        : "Unable to confirm save. Reload before trying again.",
    );
  }
}
async function decide(e) {
  e.preventDefault();
  if (role !== "reviewer")
    return notify("Only the Reviewer role can record a decision.");
  const form = e.currentTarget,
    c = selected,
    action = e.submitter?.value;
  const status = {
    approve: "approved",
    reject: "rejected",
    send_back: "sent_back",
  }[action];
  if (!status || c.status !== "pending") return;
  const reviewer = "Demo reviewer",
    note = new FormData(form).get("note").trim();
  if (!note) return notify("Enter a decision note.");
  if (risky(reviewer + " " + note))
    return notify("Remove email addresses, credentials and long numbers.");
  try {
    if (remote) {
      const res = await fetch("/api/lab", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Spectator-Role": role,
        },
        body: JSON.stringify({
          case_id: c.case_id,
          note_version: c.note_version,
          decision: { revision: c.revision, action, reviewer, note },
        }),
      });
      if (res.status === 409) {
        await loadHosted();
        throw Error("conflict");
      }
      if (res.status === 403) throw Error("role");
      if (!res.ok) throw Error("database");
      await loadHosted();
    } else
      await update((data) => {
        if (role !== "reviewer" || data.votes[c.case_id])
          throw Error("conflict");
        data.votes[c.case_id] = {
          action,
          status,
          revision: c.revision,
          reviewer,
          note,
          time: new Date().toISOString(),
        };
      });
    route();
    notify(
      remote
        ? "Decision saved to Supabase. No change applied."
        : "Decision recorded locally. No change applied.",
    );
  } catch (err) {
    sync();
    route();
    notify(
      err.message === "conflict"
        ? "The case changed. Check the latest handoff and decision."
        : err.message === "role"
          ? "This role cannot record a decision."
          : "Could not save the decision.",
    );
  }
}
function exportCase(format) {
  const c = selected,
    r = c.report;
  const payload = {
    ...c,
    advisory: "Browser demo. No changes applied.",
    decision_storage: remote ? "shared Supabase demo" : "local browser",
    source: source(c),
    citations: r.evidence,
    trace: r.trace,
    handoff_storage: c.handoff
      ? remote
        ? "shared Supabase demo"
        : "local browser"
      : undefined,
  };
  const lines = [
    "SPECTATOR  /  " + code(c),
    payload.advisory,
    "Decision storage: " + payload.decision_storage,
    c.case_id + " · revision " + c.revision + " · " + c.status,
    source(c),
    r.summary,
    r.root_cause || "",
    r.severity + " severity · " + r.confidence + " confidence",
  ];
  if (c.handoff)
    lines.push(
      "",
      remote ? "ENGINEER HANDOFF (SHARED)" : "ENGINEER HANDOFF (LOCAL)",
      "note: " + c.handoff.text,
      "time: " + c.handoff.time,
    );
  for (const [label, items] of Object.entries({
    Proposal: [c.proposal],
    "Decision history": c.history,
    Claims: r.claims,
    Timeline: r.timeline,
    Impact: r.impact,
    Hypotheses: r.hypotheses,
    "Tool calls": r.trace,
    Evidence: r.evidence,
    Usage: [r.usage],
  })) {
    lines.push("", label.toUpperCase());
    for (const item of items)
      for (const [k, v] of Object.entries(item))
        if (v != null && String(v))
          lines.push(
            k.replaceAll("_", " ") +
              ": " +
              (Array.isArray(v)
                ? v.join(" · ")
                : typeof v === "object"
                  ? JSON.stringify(v)
                  : v),
          );
  }
  const json = format === "json",
    a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([json ? JSON.stringify(payload, null, 2) : lines.join("\n")], {
      type: json ? "application/json" : "text/plain",
    }),
  );
  a.download = code(c) + "-approval." + (json ? "json" : "txt");
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function helpText() {
  const common =
    "<p>This is a public synthetic demo. Roles are self-selected and are not authentication. Approval never applies a change.</p>";
  if (role === "engineer")
    return (
      common +
      "<h3>Investigate</h3><p>Open a case, follow cited records and note any evidence gaps. Rows written compares actual output with prior average output.</p><h3>Run the pipeline</h3><p>The lab generates synthetic runs. " +
      guidance +
      " New runs appear at the top of Investigations with a timestamp.</p><h3>Handoff</h3><p>Eligible cases are already queued for review. You may add a handoff note. You cannot vote.</p>"
    );
  if (role === "reviewer")
    return (
      common +
      "<h3>Review queue</h3><p>You see pending proposals and decided history only. Withheld cases and the raw inbox stay out of this view.</p><h3>Record one decision</h3><p>Approve, send back or reject with a required reason. The alias is Demo reviewer. " +
      storageNote() +
      " Export JSON or text for a complete package.</p>"
    );
  return (
    common +
    "<h3>Overview</h3><p>Metrics come from the current cases: queue, decisions by outcome and the model recorded on each run.</p><h3>Read-only access</h3><p>Open any investigation or decision, including revision and UTC time. Admin cannot run the lab or vote. There are no accounts to manage.</p>"
  );
}
document.addEventListener("click", (e) => {
  const target = e.target.closest("button,a,tr[data-case]");
  if (!target) return;
  const d = target.dataset;
  if (d.role) {
    choose(d.role);
    return;
  }
  if (!role) return;
  if (target.matches("a")) {
    document.body.classList.remove("open");
    return;
  }
  if (d.case) {
    location.hash = target.querySelector("a").hash;
    return;
  }
  if (d.sort) {
    reverse = sort === d.sort ? !reverse : false;
    sort = d.sort;
    listRows();
    return;
  }
  if (d.card !== undefined) {
    if (role === "reviewer") return;
    clearFilters();
    if (d.card === "incident") filter = d.card;
    else review = d.card;
    inbox();
    return;
  }
  if (d.ref) {
    const ev = selected?.report.evidence.find((v) => v.id === d.ref);
    if (ev)
      dialog(
        safe(ev.id) + " · " + safe(ev.source),
        `<p>${when(ev.time)}</p><pre>${safe(ev.excerpt)}</pre>`,
      );
    return;
  }
  if (d.tab || d.act === "review") {
    if (d.act === "review" && role !== "reviewer") return;
    tab = d.tab || "Review";
    detail();
    window.scrollTo(0, 0);
    return;
  }
  switch (d.act) {
    case "menu":
      document.body.classList.toggle("open");
      break;
    case "run":
      openLab();
      break;
    case "refresh":
      refreshShared(true);
      break;
    case "switch-role":
      switchRole();
      break;
    case "close":
      modal.close();
      break;
    case "clear":
      clearFilters();
      inbox();
      break;
    case "print":
      window.print();
      break;
    case "json":
    case "text":
      exportCase(d.act);
      break;
    case "help":
      dialog("How Spectator works", helpText());
      break;
  }
});
$("#shade").onclick = () => document.body.classList.remove("open");
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("open");
});
window.onhashchange = route;
window.addEventListener("storage", (e) => {
  if (!remote && e.key === key) {
    if (!remote && mode === "hosted") base = storeRead().initial || base;
    sync();
    if (role && loaded) route();
  }
});
// Avoid replacing a draft or interrupting a lab run when another visitor saves.
function editing() {
  const note = $("textarea");
  return (
    modal.open ||
    (note && note.value !== note.defaultValue) ||
    document.activeElement?.matches("input, textarea, select")
  );
}
async function refreshShared(manual = false) {
  if (!remote || !role || refreshing || document.hidden) return;
  if (editing()) {
    if (manual)
      notify("Finish your note or close the dialog before refreshing.");
    return;
  }
  refreshing = true;
  try {
    const response = await fetch("/api/lab", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Spectator-Role": role },
      body: JSON.stringify({ inbox: "version" }),
    });
    if (!response.ok) throw Error();
    const version = (await response.json()).version;
    if (version > changeId && role && !editing()) {
      const previous = changeId;
      if (await loadHosted(true)) {
        if (selected) {
          const current = cases.find((c) => c.case_id === selected.case_id);
          if (current && current.change_id > previous) {
            selected = current;
            detail();
          }
        } else route();
        notify("Shared cases updated.");
      }
    } else if (manual) notify("Cases are up to date.");
  } catch {
    if (manual) notify("Could not refresh. Check your connection.");
  } finally {
    refreshing = false;
  }
}
setInterval(() => refreshShared(), 20000);
document.addEventListener("visibilitychange", () => refreshShared());
async function loadHosted(background = false) {
  const response = await fetch("/api/lab", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Spectator-Role": role,
    },
    body: JSON.stringify({ inbox: "new" }),
  });
  if (!response.ok) throw Error();
  const result = await response.json();
  if (result.storage === "supabase") {
    const latest = Math.max(0, ...result.cases.map((c) => c.change_id));
    if (latest < changeId || (background && (!role || editing()))) return false;
    remote = true;
    changeId = latest;
    base = result.cases.map((c, i) => ({
      ...c,
      number: i + 1,
      initial: i < 6,
    }));
    sync();
    return true;
  }
  if (!Array.isArray(result) || result.length !== 6) throw Error();
  if (remote) throw Error();
  const initial = result.map((c) => ({
    ...c,
    created: new Date().toISOString(),
    initial: true,
  }));
  await update((data) => {
    data.initial = initial;
    data.counter = Math.max(initial.length, data.counter);
  });
  base = initial;
}
async function loadWorkspace() {
  const stored = storeRead().initial;
  if (mode !== "hosted") return;
  const config = await (await fetch("/api/lab", { cache: "no-store" })).json();
  if (config.supabase || !stored) await loadHosted();
  else base = stored;
  guidance = config.gemini
    ? "New runs request Gemini 3.5 Flash-Lite. MiniLM handles the initial inbox and any fallback."
    : "MiniLM selects a diagnostic check on Vercel for each fresh investigation. Python verifies the evidence.";
}
async function start() {
  try {
    gate(true);
    main.innerHTML = `<p class="boot">Opening Spectator…</p>`;
    if (mode !== "hosted") {
      const result = await fetch("/cases.json");
      base = await result.json();
      guidance = "The first six cases replay recorded Qwen runs. " + guidance;
      loaded = true;
      sync();
    }
    ready = true;
    const saved = sessionStorage.getItem(roleKey);
    if (Object.hasOwn(roleCopy, saved)) await choose(saved);
    else welcome();
  } catch {
    gate(true);
    main.innerHTML =
      "<h1>Workspace unavailable</h1><p>Check the connection and enable site storage, then reload.</p>";
  }
}
start();
