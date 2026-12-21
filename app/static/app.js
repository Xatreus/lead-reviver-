"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const paths = {
  queue: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  book: "M12 6Q8 3 2 5v15q6-2 10 1 4-3 10-1V5Q16 3 12 6v15",
  sliders:
    "M3 7h5m5 0h8M3 17h10m5 0h3M8 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0m5 10a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
  upload: "M12 15V3M7 8l5-5 5 5M4 15v5h16v-5",
  download: "M12 3v12M7 10l5 5 5-5M4 16v5h16v-5",
  plus: "M12 5v14M5 12h14",
  users:
    "M3 20v-2q0-4 4-4h5q4 0 4 4v2M6 7a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0M17 4q5 3 0 6M18 14q4 1 3 6",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  chart: "M3 17l6-6 4 4 8-9M14 6h7v7",
  draft: "M12 4H5q-2 0-2 2v13q0 2 2 2h13q2 0 2-2v-6M10 11l9-9 3 3-9 9-4 1z",
  email: "M3 5h18v14H3zM3 6l9 7 9-7",
  sms: "M3 4h18v13H9l-6 4z",
  linkedin: "M5 9v11M5 4v.1M10 20V9m0 5a5 5 0 0 1 10 0v6",
  refresh: "M19 9a8 8 0 1 0 0 7M19 4v5h-5",
  search: "M18 10a7.5 7.5 0 1 0-15 0 7.5 7.5 0 1 0 15 0m-2 6 5 5",
  shield: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6",
  spark: "M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9M19 2v6M16 5h6",
  copy: "M8 8h13v13H8zM4 16H3V3h13v1",
};
const icon = (id) => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[id]}"/></svg>`;
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[x],
  );
const title = (s) => s.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase());
const stages = [
  "new",
  "contacted",
  "engaged",
  "proposal",
  "negotiation",
  "won",
  "lost",
  "unqualified",
  "do_not_contact",
];
const options = (list, selected) =>
  list
    .map(
      (x) => `<option value="${esc(x)}" ${x === selected ? "selected" : ""}>${esc(title(x))}</option>`,
    )
    .join("");
const formValues = (f) => Object.fromEntries(new FormData(f));
const date = (s) =>
  s
    ? new Date(s).toLocaleDateString(undefined, {
        timeZone: "UTC",
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    : "Not set";
const number = (x) => Number(x).toLocaleString(undefined, { maximumFractionDigits: 2 });
const $modal = $("#modal");
let token = "",
  settings,
  leads = [],
  selected,
  view = "all",
  offset = 0,
  revision = 0,
  tab = "compose",
  channel = "email",
  pageSize = 10,
  toastTimer,
  debounce;
const admin = () => settings.role === "admin";
const write = () => settings.role !== "viewer";
const ready = (id) => settings.providers.some((p) => p.ready && p.id === id);
const providerName = (id) => settings.providers.find((p) => p.id === id)?.label || "Local";
function notify(message) {
  if ($modal.open && $("#error")) {
    $("#error").textContent = message;
    return;
  }
  const el = $("#toast");
  clearTimeout(toastTimer);
  el.textContent = message;
  el.hidden = false;
  toastTimer = setTimeout(() => (el.hidden = true), 5000);
}
function action(fn) {
  return async (event) => {
    event?.preventDefault();
    const button = event?.submitter || event?.target?.closest?.("button");
    if (button?.disabled) return;
    if (button) button.disabled = true;
    try {
      await fn(event);
    } catch (error) {
      notify(error.message);
    } finally {
      if (button?.isConnected && !button.dataset.fixed) button.disabled = false;
    }
  };
}
async function api(path, method = "GET", data, headers = {}) {
  if (token) headers.Authorization = "Bearer " + token;
  if (data && !(data instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    data = JSON.stringify(data);
  }
  const response = await fetch("/api/" + path, {
    method,
    headers,
    body: data,
    cache: "no-store",
    redirect: "error",
  });
  if (response.status === 401) {
    if (settings) {
      location.reload();
      throw Error("Workspace locked.");
    }
    login();
    throw Error("Enter a valid workspace key.");
  }
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw Error(detail.detail || "Request failed. Please try again.");
  }
  if (response.status === 204) return;
  if (path === "leads/export.csv") return response.blob();
  const result = await response.json();
  if (Array.isArray(result)) result.total = Number(response.headers.get("x-total-count"));
  return result;
}
function modal(heading, html, locked = false) {
  if ($modal.open) $modal.close();
  $("#inside").innerHTML =
    `<div class="line"><h2 id="dialogTitle">${esc(heading)}</h2>${locked ? "" : '<button type="button" aria-label="Close" id="close">×</button>'}</div>${html}<p role="status" id="error"></p>`;
  if (!locked) $("#close").onclick = () => $modal.close();
  $modal.oncancel = (e) => {
    if (locked) e.preventDefault();
  };
  $modal.showModal();
}
function login() {
  token = "";
  $("#content").hidden = true;
  $("#workspace").textContent = "";
  modal(
    "Unlock Lead Reviver",
    `<form><label>Workspace key<input name="key" type="password" required autocomplete="off" autofocus></label><small>Your key stays in memory until you lock or reload the page.</small><button class="primary">Unlock</button></form>`,
    true,
  );
  $("#inside form").onsubmit = action(async (e) => {
    token = formValues(e.target).key.trim();
    e.target.reset();
    await start();
  });
}
async function configure() {
  settings = await api("providers");
  $("#workspace").textContent = settings.authenticated
    ? settings.workspace + " · " + title(settings.role)
    : "Local workspace";
  $("#logout").hidden = !settings.authenticated;
  $$("[data-admin]").forEach((el) => (el.hidden = !admin()));
  $$("[data-write]").forEach((el) => (el.hidden = !write()));
  $$("[data-semantic]").forEach((el) => (el.hidden = !ready("gemini") || !write()));
}
async function start() {
  await configure();
  $modal.close();
  $("#content").hidden = false;
  await load();
}
function stat(iconId, label, count) {
  return `<div class="stat"><i>${icon(iconId)}</i><div><small>${label}</small><b>${number(count)}</b></div></div>`;
}
function initials(name) {
  return esc(
    name
      .split(/\s+/)
      .slice(0, 2)
      .map((x) => x[0])
      .join("")
      .toUpperCase(),
  );
}
const avatar = (l) =>
  `<i class="avatar ${["violet", "blue", "green", "amber", "rose"][l.id % 5]}">${initials(l.name)}</i>`;
const status = (l) =>
  `<span class="pill ${l.opted_out ? "rose" : { proposal: "violet", negotiation: "amber", engaged: "green", contacted: "blue", do_not_contact: "rose" }[l.status] || "neutral"}">${l.opted_out ? "Opted out" : title(l.status)}</span>`;
function lastContact(s) {
  if (!s) return "Never";
  const days = Math.floor((Date.now() - Date.parse(s)) / 86400000);
  return days < 0 ? "Future date" : days === 0 ? "Today" : days === 1 ? "Yesterday" : days + " days ago";
}
const empty = (id, heading, copy, extra = "") =>
  `<div class="empty"><i>${icon(id)}</i><h2>${heading}</h2><p>${copy}</p>${extra}</div>`;
async function load(id = selected?.id) {
  const run = ++revision;
  $("#detail").inert = true;
  try {
    const params = new URLSearchParams({ q: $("#query").value, view, offset, limit: pageSize });
    if ($("#filter").value) params.set("status", $("#filter").value);
    const [data, m] = await Promise.all([api("leads?" + params), api("metrics")]);
    if (run !== revision) return;
    if (!data.length && offset) {
      offset = Math.max(0, offset - pageSize);
      return load(id);
    }
    leads = data;
    $("#metrics").innerHTML =
      stat("users", "Total leads", m.total_leads) +
      stat("clock", "Due now", m.due) +
      stat("chart", "Active leads", m.active) +
      stat("draft", "Saved drafts", m.drafts);
    $("#leads").innerHTML =
      data
        .map(
          (l) =>
            `<button class="row" data-lead="${l.id}"><span class="person">${avatar(l)}<span><b>${esc(l.name)}</b><small>${esc(l.company || l.email || "Independent")}</small></span></span>${status(l)}<span>${lastContact(l.last_contact_at)}${l.due ? '<small class="due">Follow-up due</small>' : ""}</span><span class="score">${l.priority.score}<meter min="0" max="100" value="${l.priority.score}" aria-label="Revival score"></meter></span></button>`,
        )
        .join("") ||
      (m.total_leads
        ? empty(
            "search",
            "No matches",
            "Try a different name, stage or queue filter.",
            '<button id="clear">Clear filters</button>',
          )
        : empty(
            "users",
            "Start your queue",
            "Add a lead, import your CSV or try fictional contacts to explore the workspace.",
            admin() ? '<button id="sample">Load sample leads</button>' : "",
          ));
    $("#count").textContent = data.length
      ? `${offset + 1}–${offset + data.length} of ${data.total} leads`
      : "0 leads";
    $("#prev").disabled = !offset;
    $("#next").disabled = offset + data.length >= data.total;
    if ($("#sample")) $("#sample").onclick = action(sample);
    if ($("#clear")) $("#clear").onclick = action(reset);
    await choose(data.find((l) => l.id === id) || data[0]);
  } finally {
    if (run === revision) $("#detail").inert = false;
  }
}
async function reset(id) {
  $("#query").value = "";
  $("#filter").value = "";
  view = "all";
  offset = 0;
  $$("[data-view]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.view === view));
  await load(typeof id === "number" ? id : undefined);
}
async function choose(l) {
  if (selected?.id !== l?.id) {
    tab = "compose";
    channel = "email";
  }
  selected = l;
  $$("[data-lead]").forEach((b) => b.setAttribute("aria-pressed", Number(b.dataset.lead) === l?.id));
  const pane = $("#detail");
  if (!l) {
    pane.innerHTML = empty(
      "draft",
      "Review a follow-up",
      "Choose a lead to see their score, prepare a message and check its sources.",
    );
    return;
  }
  pane.innerHTML = `<div class="head"><div class="identity">${avatar(l)}<div><h2>${esc(l.name)}</h2><p>${esc(l.company || "Independent")} · ${title(l.status)}</p></div></div>${write() ? '<button id="edit">' + icon("draft") + "Edit</button>" : ""}</div>
  <div class="summary">
    <div class="details"><div><small>Deal value</small><b>${number(l.deal_value)}</b></div><div><small>Last contact</small><b>${date(l.last_contact_at)}</b></div><div><small>Follow-up</small><b class="${l.due ? "due" : ""}">${date(l.next_follow_up_at)}</b></div></div>
    <details class="hint"><summary>Revival score · ${l.priority.score} / 100</summary>${l.priority.reasons.map((x) => `<p>${esc(x)}</p>`).join("")}</details>
    ${l.notes ? `<p class="notes">${esc(l.notes)}</p>` : ""}
    <details class="contact"><summary>Contact details &amp; full notes</summary><p>${esc(l.email || "No email")} · ${esc(l.phone || "No phone")}<br>Source · ${esc(l.source || "Unspecified")}<br>${esc(l.notes)}</p></details>
  </div>
  <div class="tabs"><button data-tab="compose">${icon("draft")}New draft</button><button data-tab="history">${icon("clock")}Saved drafts</button></div>
  <div class="compose"></div>`;
  if ($("#edit")) $("#edit").onclick = () => leadForm(l);
  $$("[data-tab]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        tab = b.dataset.tab;
        await showTab(l);
      })),
  );
  if (!write()) tab = "history";
  await showTab(l);
}
async function showTab(l) {
  const root = $(".compose");
  root.replaceChildren();
  $$("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.tab === tab));
  if (tab === "history") return historyList(l, root);
  if (!l.active || !write()) {
    root.innerHTML = empty(
      "shield",
      "Drafting unavailable",
      write() ? "Closed or blocked contacts cannot receive a new draft." : "Your access is read-only.",
    );
    return;
  }
  root.innerHTML = `<form id="composer">
    <div><div class="legend">Channel</div><div class="segment">${["email", "sms", "linkedin"].map((id, i) => `<button type="button" data-channel="${id}" aria-pressed="${id === channel}">${icon(id)}${["Email", "SMS", "LinkedIn"][i]}</button>`).join("")}</div></div>
    <div class="formgrid"><label>Draft with<select name="provider"><option value="local">Local template</option>${settings.providers
      .filter((p) => p.ready)
      .map((p) => `<option value="${p.id}">${esc(p.label)}</option>`)
      .join("")}</select></label>
    <label>Tone<select name="tone">${options(["friendly", "professional", "concise"])}</select></label></div>
    <label>Goal<input name="goal" required maxlength="500" value="Restart the conversation" list="goals"></label>
    <datalist id="goals"><option>Restart the conversation</option><option>Schedule a short call</option><option>Share more details</option></datalist>
    <div id="remote" hidden><label>Additional context<textarea name="extra_context" maxlength="3000"></textarea></label>
    <label class="check"><input type="checkbox" name="use_draft_history">Share up to 3 recent unsent drafts for this lead and channel with the selected model and allowed backups</label>
    <p id="disclosure"></p><label id="backups" class="check"><input type="checkbox" name="allow_fallback"><span></span></label>
    <label class="check" ${ready("gemini") ? "" : "hidden"}><input type="checkbox" name="semantic">Send query context to Gemini for semantic search</label></div>
    <small id="localHelp">Offline template for a check-in, call or overview. It can include a matching sentence from Knowledge.</small>
    <button class="primary" id="create">${icon("spark")}Create draft</button><small class="review">${icon("shield")}Saved for review. Nothing is sent automatically.</small>
  </form>`;
  $$("[data-channel]").forEach(
    (b) =>
      (b.onclick = () => {
        channel = b.dataset.channel;
        $$("[data-channel]").forEach((x) => x.setAttribute("aria-pressed", x === b));
      }),
  );
  const f = $("#composer");
  f.elements.provider.onchange = () => {
    const id = f.elements.provider.value,
      local = id === "local";
    $("#remote").hidden = local;
    $("#localHelp").hidden = !local;
    const backups = settings.fallback_order.filter((p) => p !== id && ready(p));
    $("#backups").hidden = !backups.length;
    $("#backups span").textContent = "Allow backups in order · " + backups.map(providerName).join(", ");
    f.elements.allow_fallback.checked = false;
    f.elements.use_draft_history.checked = false;
    f.elements.semantic.checked = false;
    $("#disclosure").textContent =
      providerName(id) +
      " receives name, company, stage, last contact, notes, instructions and matching passages.";
  };
  f.onsubmit = action(async (e) => {
    const data = formValues(f);
    data.channel = channel;
    if (data.provider === "local") delete data.extra_context;
    $("#create", f).textContent = "Preparing draft…";
    try {
      await api("leads/" + l.id + "/draft", "POST", data);
      if (f.isConnected) {
        tab = "history";
        await load(l.id);
      }
      notify("Draft saved for review.");
    } finally {
      if (f.isConnected) $("#create", f).textContent = "Create draft";
    }
  });
}
function sources(refs) {
  return refs
    .map(
      (s) =>
        `<div class="item"><b>${esc(s.title)}</b><small>${esc(s.source || "Workspace")} · ${esc(s.method)} ${Number(s.score).toFixed(2)}</small><p>${esc(s.content)}</p></div>`,
    )
    .join("");
}
async function historyList(l, root, skip = 0) {
  const marker = document.createElement("div");
  root.append(marker);
  const drafts = await api(`leads/${l.id}/drafts?limit=10&offset=${skip}`);
  if (!marker.isConnected) return;
  marker.innerHTML =
    drafts
      .map(
        (
          d,
        ) => `<div class="draft"><div class="line"><b>${esc(title(d.channel))} · ${esc(providerName(d.provider))}</b><small>${date(d.created_at)}</small></div>
    <small>${esc(d.model)}${d.attempts.length > 1 ? " · " + d.attempts.map(providerName).join(" → ") : ""}</small>
    <p>${d.subject ? `<strong>${esc(d.subject)}</strong><br><br>` : ""}${esc(d.body)}</p>
    ${d.knowledge_sources.length ? `<details><summary>Review sources (${d.knowledge_sources.length})</summary>${sources(d.knowledge_sources)}</details>` : "<small>No retrieved passages saved.</small>"}
    <div class="message-actions">${l.active && write() ? `<button data-copy="${d.id}">${icon("copy")}Copy draft</button>` : ""}${admin() ? `<button class="danger" data-drop="${d.id}">Delete</button>` : ""}</div></div>`,
      )
      .join("") ||
    (!skip
      ? empty("draft", "No saved drafts", "Drafts and their reference passages will appear here.")
      : "");
  $$("[data-copy]", marker).forEach(
    (b) =>
      (b.onclick = action(async () => {
        const d = drafts.find((x) => x.id === Number(b.dataset.copy));
        const current = await api("leads/" + l.id);
        if (!current.active) throw Error("Contact is blocked or closed.");
        await navigator.clipboard.writeText([d.subject, d.body].filter(Boolean).join("\n\n"));
        notify("Copied to clipboard.");
      })),
  );
  $$("[data-drop]", marker).forEach(
    (b) =>
      (b.onclick = action(async () => {
        if (confirm("Delete this draft and its source snapshots?")) {
          await api(`leads/${l.id}/drafts/${b.dataset.drop}`, "DELETE");
          await load(l.id);
        }
      })),
  );
  if (drafts.length === 10) {
    const more = document.createElement("button");
    more.textContent = "Older drafts";
    marker.append(more);
    more.onclick = action(async () => {
      await historyList(l, root, skip + 10);
      more.remove();
    });
  }
}

function leadForm(l = {}) {
  const input = (label, name, type = "text", attrs = "") =>
    `<label>${label}<input type="${type}" name="${name}" ${attrs} value="${esc(l[name])}"></label>`;
  const when = (key, label) =>
    `<label>${label} (UTC)<input type="datetime-local" name="${key}" value="${l[key] ? new Date(l[key]).toISOString().slice(0, 16) : ""}"></label>`;
  modal(
    l.id ? "Edit lead" : "Add lead",
    `<form><div class="formgrid">
    ${input("Name", "name", "text", "required maxlength=160 autofocus")}${input("Company", "company", "text", "maxlength=160")}
    ${input("Email", "email", "email", "maxlength=254")}${input("Phone", "phone", "tel", "maxlength=40")}
    ${input("Source", "source", "text", "maxlength=120")}${input("Deal value", "deal_value", "number", "min=0 max=1000000000 step=0.01")}
    ${when("last_contact_at", "Last contact")}${when("next_follow_up_at", "Next follow-up")}</div>
    <label>Stage<select name="status">${options(stages, l.status)}</select></label>
    <label>Conversation notes<textarea name="notes" maxlength="10000">${esc(l.notes)}</textarea></label>
    <label class="check"><input type="checkbox" name="opted_out" ${l.opted_out ? "checked" : ""}>Opted out of follow-ups</label>
    <div class="actions">${l.id && admin() ? '<button type="button" class="danger" id="delete">Delete lead</button>' : ""}<button class="primary">Save lead</button></div></form>`,
  );
  if ($("#delete"))
    $("#delete").onclick = action(async () => {
      if (!confirm("Delete " + l.name + " and all their drafts?")) return;
      await api("leads/" + l.id, "DELETE");
      $modal.close();
      await load();
      notify("Lead deleted.");
    });
  $("#inside form").onsubmit = action(async (e) => {
    const data = formValues(e.target);
    data.opted_out = !!data.opted_out;
    data.deal_value = Number(data.deal_value);
    for (const k of ["email", "company", "phone", "source", "last_contact_at", "next_follow_up_at"])
      if (!data[k]) data[k] = null;
    for (const k of ["last_contact_at", "next_follow_up_at"])
      if (l[k] && data[k] === new Date(l[k]).toISOString().slice(0, 16)) delete data[k];
    const saved = await api(
      l.id ? "leads/" + l.id : "leads",
      l.id ? "PATCH" : "POST",
      data,
      l.id ? { "If-Match": '"' + l.updated_at + '"' } : {},
    );
    if (l.id) await load(l.id);
    else await reset(saved.id);
    $modal.close();
    notify("Lead saved.");
  });
}
async function sample() {
  const days = (n) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
  const rows = [
    [
      "Maya Chen",
      "Northstar Studio",
      "proposal",
      18000,
      36,
      3,
      "Asked about onboarding for the design team. Interested in a short pilot.",
    ],
    ["Eli Brooks", "Fieldwork", "engaged", 3200, 23, 2, "Asked about reporting and custom exports."],
    [
      "Amara Okafor",
      "Saffron Labs",
      "negotiation",
      9000,
      19,
      1,
      "Would like a demo of the approval process.",
    ],
    ["Noah Singh", "Meridian", "contacted", 6000, 15, -2, "Exploring a trial for the support team."],
    ["Sofia Reyes", "Mosaic", "proposal", 12000, 10, -1, "Needs a timeline for onboarding."],
    ["Lucas Martin", "Banyan", "engaged", 800, 9, -4, "Looking for training resources."],
    ["Zara Ali", "Orbit Health", "new", 4500, null, null, "Requested a product overview."],
    ["Owen Park", "Studio Form", "contacted", 1850, 1, -3, "Met at a conference."],
    ["June Davis", "Arc Supply", "do_not_contact", 7500, 90, 4, "No further contact requested."],
  ].map(([n, c, s, v, last, due, t]) =>
    [n, c, s, v, last ? days(last) : "", due ? days(due) : "", t].join(","),
  );
  const file = new File(
    [["name,company,status,deal_value,last_contact_at,next_follow_up_at,notes", ...rows].join("\n")],
    "sample.csv",
  );
  const data = new FormData();
  data.append("file", file);
  await api("leads/import", "POST", data);
  await reset();
  notify("Nine fictional leads added.");
}
function importForm() {
  modal(
    "Import leads",
    `<form><p>Use a UTF-8 CSV with a name column, up to 5,000 rows and 2 MB. Each row adds a new lead. Check for duplicates and carry over opt-outs.</p><a href="/static/example.csv" download>Download example CSV</a><label>CSV file<input type="file" name="file" accept=".csv" required></label><button class="primary">Import leads</button></form>`,
  );
  $("#inside form").onsubmit = action(async (e) => {
    const result = await api("leads/import", "POST", new FormData(e.target));
    $modal.close();
    await reset();
    notify(result.imported + " leads added.");
  });
}
async function exportFile() {
  const url = URL.createObjectURL(await api("leads/export.csv"));
  const a = document.createElement("a");
  a.href = url;
  a.download = "lead-reviver.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
async function documents(skip = 0) {
  const docs = await api("knowledge?offset=" + skip);
  if (!skip) $("#docs").replaceChildren();
  $("#docs").insertAdjacentHTML(
    "beforeend",
    docs
      .map(
        (doc) =>
          `<div class="item line"><div><b>${esc(doc.title)}</b><small>${esc(doc.source)} · ${doc.chunk_count} passages · ${doc.embedding_model ? "Semantic + keyword" : "Keyword"}</small></div>${admin() ? `<button class="danger" data-doc="${doc.id}">Delete</button>` : ""}</div>`,
      )
      .join("") ||
      (!skip
        ? empty(
            "book",
            "No documents yet",
            "Add a product guide, FAQ or sales playbook to ground your drafts.",
          )
        : ""),
  );
  $$("[data-doc]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        if (!confirm("Remove this document from search? Already saved draft excerpts will remain."))
          return;
        await api("knowledge/" + b.dataset.doc, "DELETE");
        $("#results").replaceChildren();
        await documents();
      })),
  );
  $("#moreDocs").hidden = docs.length < 100;
  $("#moreDocs").onclick = action(() => documents(skip + 100));
}
function docForm() {
  modal(
    "Add approved material",
    `<form><label>Title<input name="title" maxlength="240" required autofocus></label><label>Source<input name="source" maxlength="500" placeholder="Product handbook, page 12"></label><label>Approved text<textarea name="content" rows="7" maxlength="100000" required></textarea></label>
    <label class="check" ${ready("gemini") ? "" : "hidden"}><input name="semantic" type="checkbox">Send this text to Gemini for semantic indexing</label><div class="actions"><button type="button" id="example">Use sample</button><button class="primary">Add document</button></div></form>`,
  );
  const f = $("#inside form");
  $("#example").onclick = () => {
    f.elements.title.value = "Pilot onboarding";
    f.elements.source.value = "Fictional product guide";
    f.elements.content.value = "The pilot includes a 30-minute onboarding session for the whole team.";
  };
  f.onsubmit = action(async () => {
    await api("knowledge", "POST", formValues(f));
    $modal.close();
    await documents();
    notify("Document indexed.");
  });
}
function models() {
  $("#providers").innerHTML = settings.providers
    .map(
      (p) => `<article class="panel padded">
    <div class="line"><h2>${esc(p.label)}</h2><span class="pill ${p.ready ? "green" : "neutral"}">${p.source === "missing" ? "Not set up" : esc(title(p.source))}</span></div>
    <p>${esc(p.model)}</p>${admin() ? `<button data-provider="${p.id}">${p.ready ? "Manage" : "Set up"}</button>` : ""}</article>`,
    )
    .join("");
  const order = settings.fallback_order.filter(ready).map(providerName);
  $("#fallback").textContent = order.length
    ? "Configured order · " + order.join(" → ")
    : "No backup providers configured.";
  $("#storage").textContent = settings.storage
    ? "An administrator can save encrypted keys for this workspace. A saved key takes precedence over a server key."
    : "Set keys in the server environment or configure CREDENTIAL_KEY to enable encrypted key storage.";
  $$("[data-provider]").forEach(
    (b) => (b.onclick = () => providerForm(settings.providers.find((p) => p.id === b.dataset.provider))),
  );
}
function providerForm(p) {
  modal(
    p.label,
    `<form><p>${esc(p.model)}</p><label>API key<input name="api_key" type="password" autocomplete="off" maxlength="1024" placeholder="${p.ready ? "Leave blank to test current key" : "Paste key to test"}"></label>
  ${p.id === "cloudflare" ? '<label>Account ID<input name="account_id" type="password" maxlength="32" autocomplete="off"></label>' : ""}
  <small>Server variable · ${p.id.toUpperCase()}_API_KEY${p.id === "cloudflare" ? " + CLOUDFLARE_ACCOUNT_ID" : ""}</small>
  <p>A test sends only a fictional lead to this service. ${settings.storage ? "Save to use the key for this workspace." : "Saving requires CREDENTIAL_KEY on the server."}</p>
  <div class="actions">${["saved", "locked"].includes(p.source) ? '<button id="remove" type="button" class="danger">Remove saved key</button>' : ""}<button value="test">Test connection</button>${settings.storage ? '<button value="save" class="primary">Save key</button>' : ""}</div></form>`,
  );
  const path = "providers/" + p.id;
  async function done() {
    $modal.close();
    await configure();
    models();
    notify("Provider updated.");
  }
  if ($("#remove"))
    $("#remove").onclick = action(async () => {
      if (confirm("Remove the saved key? A server key may still be available.")) {
        await api(path, "DELETE");
        await done();
      }
    });
  $("#inside form").onsubmit = action(async (e) => {
    const data = formValues(e.target);
    if (e.submitter?.value === "save") {
      await api(path, "PUT", data);
      await done();
    } else {
      await api(path + "/test", "POST", data.api_key || data.account_id ? data : undefined);
      notify("Connection successful.");
    }
  });
}
$$("[data-icon]").forEach((b) => b.insertAdjacentHTML("afterbegin", icon(b.dataset.icon)));
$(".search").insertAdjacentHTML("afterbegin", icon("search"));
$("#filter").insertAdjacentHTML("beforeend", options(stages));
$("#logout").onclick = () => location.reload();
$modal.addEventListener("close", () => {
  if (!$modal.open) $("#inside").replaceChildren();
});
$$("[data-page]").forEach(
  (b) =>
    (b.onclick = action(async () => {
      const page = b.dataset.page;
      $$("[data-page]").forEach((x) =>
        x === b ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current"),
      );
      $$("main>section").forEach((s) => (s.hidden = s.id !== page));
      if (page === "queue") await load();
      if (page === "library") await documents();
      if (page === "models") {
        await configure();
        models();
      }
    })),
);
$("#add").onclick = () => leadForm();
$("#import").onclick = importForm;
$("#export").onclick = action(exportFile);
$("#newDoc").onclick = docForm;
$("#searchDoc").onsubmit = action(async (e) => {
  const data = formValues(e.target);
  $("#results").replaceChildren();
  const matches = await api("knowledge/search?" + new URLSearchParams(data));
  $("#results").innerHTML = sources(matches) || "<p>No matching passage. Try another phrase.</p>";
});
$("#refresh").onclick = action(() => load());
$("#leads").onclick = action(async (e) => {
  const b = e.target.closest("[data-lead]");
  if (!b) return;
  await choose(leads.find((x) => x.id === Number(b.dataset.lead)));
  if (matchMedia("(max-width:860px)").matches) $("#detail").scrollIntoView();
});
$("#filter").onchange = action(async () => {
  offset = 0;
  await load();
});
$("#query").oninput = () => {
  revision++;
  $("#detail").inert = true;
  clearTimeout(debounce);
  debounce = setTimeout(
    action(async () => {
      offset = 0;
      await load();
    }),
    240,
  );
};
$$("[data-view]").forEach(
  (b) =>
    (b.onclick = action(async () => {
      view = b.dataset.view;
      offset = 0;
      $$("[data-view]").forEach((x) => x.setAttribute("aria-pressed", b === x));
      await load();
    })),
);
for (const [id, step] of [
  ["prev", -1],
  ["next", 1],
])
  $("#" + id).onclick = async () => {
    offset = Math.max(0, offset + step * pageSize);
    await action(() => load())();
  };
if (document.body.hasAttribute("data-key-required")) login();
else start().catch((e) => notify(e.message));
