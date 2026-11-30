/* EVE Distance Meter - Structures page: player-owned structures found through every registered character's assets,
   nearest to your own characters first. Filters are remembered in this browser (prefs cookie). */
"use strict";

const PAGE = 100;
const SPACE = { high: "high-sec", low: "low-sec", null: "null-sec", wormhole: "wormhole", unknown: "unknown space" };
const VIA_TEXT = { dock: "docking rights", mail: "an in-game mail", registry: "a public dataset" };
const STATUS = { ok: "readable", no_access: "structure details unavailable from ESI", unread: "not read yet" };
let offset = 0;

function secChip(security) {
  const chip = el("span", "sec", secText(security));
  chip.style.background = secColor(security);
  return chip;
}
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
function extLink(text, href) {
  if (!href) return el("span", null, text);
  const a = el("a", null, text);
  a.href = href; a.target = "_blank"; a.rel = "noopener";
  return a;
}
function fillSelect(sel, facets, keep, label = (x) => x) {
  sel.innerHTML = "";
  sel.append(new Option("all", ""));
  facets.forEach(([name, n]) => sel.append(new Option(`${label(name)} (${n})`, name)));
  if (keep && ![...sel.options].some((o) => o.value === keep)) sel.append(new Option(keep, keep));
  sel.value = keep || "";
}

function row(r, showSource = source) {
  const tr = el("tr");
  const jumps = el("td", "num jumps");
  jumps.append(el("b", null, r.jumps == null ? "—" : String(r.jumps)));
  if (r.nearest && r.nearest.characters.length) jumps.append(el("div", "small", r.nearest.characters[0]));
  else if (r.system.space === "wormhole") jumps.append(el("div", "small", "no gates"));
  const sys = el("td");
  if (r.system.space === "wormhole" || r.system.space === "unknown") {
    sys.append(el("span", "target-chip", r.system.name));
  } else {
    const a = el("a", "target-chip");
    a.href = `/?target=${encodeURIComponent(r.system.name)}`;
    a.title = `Rank my characters by jumps to ${r.system.name}`;
    a.append(secChip(r.system.security), document.createTextNode(` ${r.system.name}`));
    sys.append(a);
  }
  sys.append(el("div", "small", `${r.system.region} · ${SPACE[r.system.space] || r.system.space}`));
  const st = el("td");
  const prefix = `${r.system.name} - `;
  st.append(el("div", null, r.name.startsWith(prefix) ? r.name.slice(prefix.length) : r.name), el("div", "small", r.type));
  st.append(el("div", "small", `ID ${r.structure_id} · ${STATUS[r.status] || r.status}`));
  if (r.historical_source) {
    const date = r.historical_date ? " · last seen " + r.historical_date : "";
    st.append(el("div", "small", "Historical details: " + r.historical_source + date));
  }
  const owner = el("td");
  const line = el("div");
  line.append(extLink(r.owner, r.owner_zkill));
  owner.append(line);
  if (r.wars.length) {
    const w = el("div", "small");
    w.append(el("span", "badge state-fighting", "at war"), document.createTextNode(" "));
    r.wars.slice(0, 3).forEach((id, k) => {
      if (k) w.append(document.createTextNode(", "));
      w.append(extLink(`#${id}`, `https://zkillboard.com/war/${id}/`));
    });
    owner.append(w);
  }
  if (r.known_via) st.append(el("div", "small", "Known from: " + r.known_via.map((v) => VIA_TEXT[v] || v).join(", ")));
  if (r.mail) st.append(el("div", "small", `Named in a mail · ${r.mail.date}${r.mail.owner ? " · owner from the mail" : ""}`));
  const seen = el("td", "small");
  seen.append(el("div", null, r.last_seen == null ? "public dataset" : ago(r.last_seen)));
  if (r.seen_by || showSource === "assets") seen.append(el("div", null, `${r.seen_by} character${r.seen_by === 1 ? "" : "s"}`));
  // who may dock is shown as a count only, and only when the page also lists structures without assets
  if (r.dock_by && showSource !== "assets") seen.append(el("div", null, `${r.dock_by} can dock`));
  if (!r.access && r.status === "ok") seen.append(el("div", null, "structure details currently unavailable from ESI"));
  tr.append(jumps, sys, st, owner, seen);
  return tr;
}

let source = "assets"; // the Source filter: assets | dock | all
const DEFAULTS = { q: "", space: "", region: "", type: "", war: false, sort: "jumps", source: "assets", tab: "list" };
const prefs = Prefs.get("structures", DEFAULTS);

let loadSeq = 0;
async function load(append = false) {
  if (!append) offset = 0;
  const mine = ++loadSeq;
  const f = { q: $("#s-q").value.trim(), space: $("#s-space").value, region: $("#s-region").value,
    type: $("#s-type").value, war: $("#s-war").checked, sort: $("#s-sort").value, source: $("#s-source").value };
  source = f.source;
  Prefs.set("structures", f);
  const qs = new URLSearchParams({ q: f.q, space: f.space, region: f.region, type: f.type, at_war: f.war ? 1 : 0,
    source: f.source, sort: f.sort, limit: PAGE, offset });
  $("#s-info").textContent = "Loading…";
  const d = await api(`/api/structures?${qs}`);
  if (mine !== loadSeq) return;  // a newer load is under way (typing, then the clear button)
  fillSelect($("#s-region"), d.facets.regions, f.region);
  fillSelect($("#s-type"), d.facets.types, f.type);
  const body = $("#s-rows");
  if (!append) body.innerHTML = "";
  d.rows.forEach((r) => body.append(row(r)));
  offset += d.rows.length;
  $("#s-more").hidden = offset >= d.matched;
  const parts = [`${d.matched} of ${d.facets.total} structures`,
    ...(d.facets.source === "assets" ? [] : [d.facets.source === "dock" ? "that characters can dock at, without assets"
      : d.facets.source === "mail" ? "named in mails"
      : `${d.facets.sources.assets} with assets, ${d.facets.sources.dock} dockable only, ${d.facets.sources.mail} named in mails`]),
    `${d.scout.contributing_characters} character${d.scout.contributing_characters === 1 ? "" : "s"} sharing`];
  if (d.scout.last_run) parts.push(`scouted ${ago(d.scout.last_run.at)}`);
  else if (d.scout.running) parts.push("first scout run in progress");
  if (!d.characters) parts.push("add characters to see jumps");
  $("#s-info").textContent = parts.join(" · ");
}

$("#s-q").value = prefs.q || "";
$("#s-space").value = prefs.space || "";
["#s-region", "#s-type"].forEach((id, k) => {
  const v = [prefs.region, prefs.type][k];
  if (v) $(id).append(new Option(v, v));
  $(id).value = v || "";
});
$("#s-war").checked = Boolean(prefs.war);
if ([...$("#s-sort").options].some((o) => o.value === prefs.sort)) $("#s-sort").value = prefs.sort;
if ([...$("#s-source").options].some((o) => o.value === prefs.source)) $("#s-source").value = prefs.source;
source = $("#s-source").value;
let typing = null;
$("#s-q").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => load(), 300); });
$("#s-q").addEventListener("search", () => { clearTimeout(typing); load(); });  // the browser's own clear (x) button
["#s-space", "#s-region", "#s-type", "#s-war", "#s-sort", "#s-source"].forEach((id) => $(id).addEventListener("change", () => load()));
$("#s-reload").addEventListener("click", () => load());
// Resolve unknown is a background job on the server: the button starts it, this page polls its state every 5 s.
const num = (n) => Number(n || 0).toLocaleString("en-US").replace(/,/g, " ");
const STOPPED = { cancelled: "stopped on request", reauth: "no character with a valid token is left",
  esi_error: "ESI kept answering with errors, try again later", failed: "the job failed, see the server log" };
let polling = null, watched = false;

function jobLine(d) {
  const parts = [`${num(d.done)} of ${num(d.targets)} done — ${num(d.resolved)} resolved, ${num(d.no_access)} refused, ` +
    `${num(d.gone)} gone, ${num(d.skipped)} skipped`];
  let text = (d.running ? "Resolving: " : "Resolve unknown: ") + parts[0] + ".";
  if (d.running && d.paused_until) {
    text += ` Waiting ${Math.max(1, Math.round(d.paused_until - Date.now() / 1000))} s for ESI's error window.`;
  }
  if (!d.running && STOPPED[d.stopped]) text += ` Stopped: ${STOPPED[d.stopped]}.`;
  if (!d.running && d.stopped === "done") text += " Finished.";
  if (!d.running && d.remaining) text += ` ${num(d.remaining)} left.`;
  if (d.mails_read || d.mail_found) text += ` Mails: ${num(d.mails_read)} read, ${num(d.mail_found)} structures named.`;
  const h = d.history || {}, filled = Object.values(h).reduce((a, b) => a + b, 0);
  if (filled) text += ` Public datasets matched ${filled} (${Object.entries(h).map(([k, v]) => `${k} ${v}`).join(", ")}).`;
  return text;
}

function showJob(d) {
  $("#s-resolve").disabled = d.running;
  $("#s-resolve-stop").hidden = !d.running;
  if (d.running || watched) $("#s-resolve-info").textContent = jobLine(d);
}

async function poll() {
  clearTimeout(polling);
  let d;
  try {
    d = await api("/api/structures/resolve");
  } catch (err) {
    if (watched) polling = setTimeout(poll, 5000);  // a failed poll is retried while a job is being watched
    return;
  }
  showJob(d);
  if (d.running) {
    watched = true;
    polling = setTimeout(poll, 5000);
  } else if (watched) {
    watched = false;
    load();  // the job is over: the list has what it found
  }
}

async function jobRequest(url) {
  const resp = await fetch(url, { method: "POST", credentials: "same-origin", headers: { "X-EVEDM": "1" } });
  if (resp.status === 401) { location.href = "/login"; return null; }
  return { ok: resp.ok, status: resp.status, d: await resp.json() };
}

$("#s-resolve").addEventListener("click", async () => {
  const info = $("#s-resolve-info");
  $("#s-resolve").disabled = true;
  info.textContent = "Starting…";
  try {
    const r = await jobRequest("/api/structures/resolve");
    if (!r) return;
    if (!r.ok && r.status !== 409) { info.textContent = r.d.detail || r.d.error; $("#s-resolve").disabled = false; return; }
    watched = true;  // 409 busy: somebody else's job is running, shown the same way
    showJob(r.d);
    poll();
  } catch (err) {
    info.textContent = "Could not start: " + err.message;
    $("#s-resolve").disabled = false;
  }
});
$("#s-resolve-stop").addEventListener("click", async () => {
  $("#s-resolve-stop").disabled = true;
  try {
    await jobRequest("/api/structures/resolve/stop");
    await poll();
  } finally {
    $("#s-resolve-stop").disabled = false;
  }
});
$("#s-more").addEventListener("click", () => load(true));

// Known, no assets tab: structures known from docking rights, mails or public datasets where nobody here has assets.
const UNCLAIMED_DEFAULTS = { q: "", space: "", region: "", type: "", via: "", war: false, sort: "jumps" };
const uPrefs = Prefs.get("structures_unclaimed", UNCLAIMED_DEFAULTS);
let uOffset = 0, uSeq = 0;

async function loadUnclaimed(append = false) {
  if (!append) uOffset = 0;
  const mine = ++uSeq;
  const f = { q: $("#u-q").value.trim(), space: $("#u-space").value, region: $("#u-region").value, type: $("#u-type").value,
    via: $("#u-via").value, war: $("#u-war").checked, sort: $("#u-sort").value };
  Prefs.set("structures_unclaimed", f);
  const qs = new URLSearchParams({ q: f.q, space: f.space, region: f.region, type: f.type, via: f.via,
    at_war: f.war ? 1 : 0, sort: f.sort, limit: PAGE, offset: uOffset });
  $("#u-info").textContent = "Loading…";
  let d;
  try {
    d = await api(`/api/structures/unclaimed?${qs}`);
  } catch (err) {
    if (mine === uSeq) $("#u-info").textContent = "Could not load: " + err.message;
    return;
  }
  if (mine !== uSeq) return;  // a newer request is under way
  fillSelect($("#u-region"), d.facets.regions, f.region);
  fillSelect($("#u-type"), d.facets.types, f.type);
  const body = $("#u-rows");
  if (!append) body.innerHTML = "";
  d.rows.forEach((r) => body.append(row(r, "all")));
  uOffset += d.rows.length;
  $("#u-more").hidden = uOffset >= d.matched;
  const v = d.facets.via;
  const parts = [`${d.matched} of ${d.facets.total} structures without assets`,
    `${v.dock} dockable, ${v.mail} named in mails, ${v.registry} in public datasets`];
  if (!d.public_loaded) parts.push("public datasets not loaded yet");
  if (!d.characters) parts.push("add characters to see jumps");
  $("#u-info").textContent = parts.join(" · ");
}

$("#u-q").value = uPrefs.q || "";
$("#u-space").value = uPrefs.space || "";
["#u-region", "#u-type"].forEach((id, k) => {
  const v = [uPrefs.region, uPrefs.type][k];
  if (v) $(id).append(new Option(v, v));
  $(id).value = v || "";
});
$("#u-war").checked = Boolean(uPrefs.war);
if ([...$("#u-via").options].some((o) => o.value === uPrefs.via)) $("#u-via").value = uPrefs.via;
if ([...$("#u-sort").options].some((o) => o.value === uPrefs.sort)) $("#u-sort").value = uPrefs.sort;
let uTyping = null;
$("#u-q").addEventListener("input", () => { clearTimeout(uTyping); uTyping = setTimeout(() => loadUnclaimed(), 300); });
$("#u-q").addEventListener("search", () => { clearTimeout(uTyping); loadUnclaimed(); });
["#u-space", "#u-region", "#u-type", "#u-via", "#u-war", "#u-sort"].forEach((id) =>
  $(id).addEventListener("change", () => loadUnclaimed()));
$("#u-reload").addEventListener("click", () => loadUnclaimed());
$("#u-more").addEventListener("click", () => loadUnclaimed(true));

// Search tab: citadels by place and owner, known and unknown. It searches on every change of a chip or a select.
const SEARCH_DEFAULTS = { state: "all", sort: "jumps", chips: [] };
const MAX_STORED_CHIPS = 12;  // the prefs cookie holds 3.5 KB: more chips than this would make it drop the write
const searchPrefs = Prefs.get("structures_search", SEARCH_DEFAULTS);
let searchOffset = 0, searchSeq = 0;
const places = MultiSelect($("#q-places"), { kind: "place", placeholder: "Jita, The Forge, …", onChange: () => search() });
const owners = MultiSelect($("#q-owners"), { kind: "owner", placeholder: "corporation or alliance", onChange: () => search() });

function pickedIds(chips, kind) { return chips.filter((c) => c.kind === kind).map((c) => c.id).join(","); }

async function search(append = false) {
  if (!append) searchOffset = 0;
  const p = places.value(), o = owners.value(), all = [...p, ...o];
  const state = $("#q-state").value, sort = $("#q-sort").value;
  Prefs.set("structures_search", { state, sort, chips: all.slice(0, MAX_STORED_CHIPS) });
  const body = $("#q-rows");
  if (!append) body.innerHTML = "";
  if (!all.length) {
    searchSeq++;  // a search still in flight must not bring its rows back after the last chip is removed
    $("#q-more").hidden = true;
    $("#q-info").textContent = "Choose a system, region, corporation or alliance.";
    return;
  }
  const qs = new URLSearchParams({ systems: pickedIds(p, "system"), regions: pickedIds(p, "region"),
    corps: pickedIds(o, "corporation"), alliances: pickedIds(o, "alliance"), state, sort, limit: PAGE, offset: searchOffset });
  const seq = ++searchSeq;
  $("#q-info").textContent = "Searching…";
  let d;
  try {
    d = await api(`/api/structures/search?${qs}`);
  } catch (err) {
    if (seq === searchSeq) $("#q-info").textContent = "Search failed: " + err.message;
    return;
  }
  if (seq !== searchSeq) return;  // a newer search is under way
  d.rows.forEach((r) => body.append(row(r, "all")));
  searchOffset += d.rows.length;
  $("#q-more").hidden = searchOffset >= d.matched;
  const c = d.counts || { known: 0, unknown: 0 };
  const parts = [`${d.matched} citadel${d.matched === 1 ? "" : "s"}`, `${c.known} known, ${c.unknown} unknown`];
  if (!d.public_loaded) parts.push("public datasets not loaded yet");
  if ((d.unresolved_alliances || []).length) parts.push(`members of ${d.unresolved_alliances.length} alliance(s) could not be read`);
  if (!d.characters) parts.push("add characters to see jumps");
  $("#q-info").textContent = parts.join(" · ");
}

if ([...$("#q-state").options].some((x) => x.value === searchPrefs.state)) $("#q-state").value = searchPrefs.state;
if ([...$("#q-sort").options].some((x) => x.value === searchPrefs.sort)) $("#q-sort").value = searchPrefs.sort;
const stored = Array.isArray(searchPrefs.chips) ? searchPrefs.chips : [];
places.set(stored.filter((c) => c.kind === "system" || c.kind === "region"));
owners.set(stored.filter((c) => c.kind === "corporation" || c.kind === "alliance"));
["#q-state", "#q-sort"].forEach((id) => $(id).addEventListener("change", () => search()));
$("#q-more").addEventListener("click", () => search(true));

// Unanchoring tab: unanchoring notifications per weekday and hour (EVE time), one grid per chosen scope.
const UA_SCOPES = ["system", "region", "corporation", "alliance"];
const UA_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const uaSel = (kind) => $(`#ua-${kind}`);
let uaFacets = null;
let uaSeq = 0;

function uaFill(kind, items, keep) {
  const sel = uaSel(kind);
  sel.innerHTML = "";
  sel.append(new Option("any", ""));
  items.forEach((i) => sel.append(new Option(`${i.name} (${i.count})`, String(i.id))));
  if (keep && ![...sel.options].some((o) => o.value === keep)) sel.append(new Option(`ID ${keep}`, keep));
  sel.value = keep || "";
}

function uaGrid(scope) {
  const box = el("div", "card ua-scope");
  const label = { system: "System", region: "Region", corporation: "Corporation", alliance: "Alliance" }[scope.kind];
  box.append(el("h3", null, `${label}: ${scope.name}`));
  let note = `${scope.total} notification${scope.total === 1 ? "" : "s"} · ${scope.structures} structure entr${scope.structures === 1 ? "y" : "ies"}`;
  if (scope.kind === "alliance" && !scope.known_corporations) note += " · member corporations of this alliance are not known yet";
  box.append(el("div", "small", note));
  const table = el("table", "ua-grid");
  const head = el("tr");
  head.append(el("th"));
  for (let h = 0; h < 24; h++) head.append(el("th", "num", String(h).padStart(2, "0")));
  head.append(el("th", "num", "Day"));
  const thead = el("thead");
  thead.append(head);
  const body = el("tbody");
  const hours = new Array(24).fill(0);
  scope.grid.forEach((line, d) => {
    const tr = el("tr");
    tr.append(el("th", null, UA_DAYS[d]));
    line.forEach((n, h) => {
      const td = el("td", "num", n ? String(n) : "");
      td.style.background = n ? `color-mix(in srgb, var(--accent) ${Math.round(15 + 85 * n / scope.max)}%, transparent)` : "";
      td.title = `${UA_DAYS[d]} ${String(h).padStart(2, "0")}:00 EVE time: ${n}`;
      hours[h] += n;
      tr.append(td);
    });
    tr.append(el("td", "num total", String(line.reduce((a, b) => a + b, 0))));
    body.append(tr);
  });
  const foot = el("tr");
  foot.append(el("th", null, "Hour"));
  hours.forEach((n) => foot.append(el("td", "num total", n ? String(n) : "")));
  foot.append(el("td", "num total", String(scope.total)));
  body.append(foot);
  table.append(thead, body);
  box.append(table);
  return box;
}

async function loadUnanchor() {
  const mine = ++uaSeq;
  const chosen = {};
  UA_SCOPES.forEach((k) => { if (uaSel(k).value) chosen[k] = uaSel(k).value; });
  Prefs.set("structures", { ua_period: $("#ua-period").value, ua_types: $("#ua-types").value });
  const qs = new URLSearchParams({ period: $("#ua-period").value, types: $("#ua-types").value, ...chosen });
  $("#ua-info").textContent = "Loading…";
  try {
    const data = await api(`/api/unanchor/stats?${qs}`);
    if (mine !== uaSeq) return;
    const grids = $("#ua-grids");
    grids.innerHTML = "";
    data.scopes.forEach((sc) => {
      const opt = [...uaSel(sc.kind).options].find((o) => o.value === String(sc.id));
      if (opt && opt.text.startsWith("ID ")) opt.text = sc.name;
      grids.append(uaGrid(sc));
    });
    $("#ua-info").textContent = data.scopes.length
      ? "Notifications per weekday and hour, EVE time (UTC). Each filter is its own grid."
      : "Choose a system, region, corporation or alliance.";
  } catch (err) {
    if (mine === uaSeq) $("#ua-info").textContent = `Error: ${err.message}`;
  }
}

async function openUnanchor() {
  const url = new URLSearchParams(location.search);
  const keep = {};
  UA_SCOPES.forEach((k) => { keep[k] = (url.get(k) || "").replace(/\D/g, "") || uaSel(k).value; });
  if (["1m", "3m", "1y", "all"].includes(url.get("period"))) $("#ua-period").value = url.get("period");
  else if (["1m", "3m", "1y", "all"].includes(prefs.ua_period)) $("#ua-period").value = prefs.ua_period;
  if (["both", "unanchoring", "safety"].includes(prefs.ua_types)) $("#ua-types").value = prefs.ua_types;
  try {
    uaFacets = await api("/api/unanchor/facets");
  } catch (err) {
    $("#ua-info").textContent = `Error: ${err.message}`;
    return;
  }
  uaFill("system", uaFacets.systems, keep.system);
  uaFill("region", uaFacets.regions, keep.region);
  uaFill("corporation", uaFacets.corporations, keep.corporation);
  uaFill("alliance", uaFacets.alliances, keep.alliance);
  loadUnanchor();
}
["#ua-period", "#ua-types", ...UA_SCOPES.map((k) => `#ua-${k}`)].forEach((id) => $(id).addEventListener("change", loadUnanchor));
$("#ua-reload").addEventListener("click", () => openUnanchor());

const tabLoaded = new Set();
function showTab(name, save = true) {
  if (name !== "search" && name !== "unclaimed" && name !== "unanchor") name = "list";
  document.querySelectorAll(".tab").forEach((b) => {
    const on = b.dataset.tab === name;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", String(on));
  });
  document.querySelectorAll(".tab-panel").forEach((pn) => { pn.hidden = pn.id !== `tab-${name}`; });
  if (save) Prefs.set("structures", { tab: name });
  if (name === "search" && !tabLoaded.has(name)) { tabLoaded.add(name); search(); }
  if (name === "unclaimed" && !tabLoaded.has(name)) { tabLoaded.add(name); loadUnclaimed(); }
  if (name === "unanchor" && !tabLoaded.has(name)) { tabLoaded.add(name); openUnanchor(); }
}
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
showTab(new URLSearchParams(location.search).get("tab") === "unanchor" ? "unanchor" : prefs.tab, false);
load();
poll();  // a job that is already running (page reloaded, or started by another member) is shown at once
