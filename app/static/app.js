"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (url, opt = {}) => {
  const r = await fetch(url, { headers: opt.body && !(opt.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...opt });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
const SCORE_LABELS = { match: "Match", authenticity: "Echtheit", deal: "Deal", seller: "Verkäufer", condition: "Zustand", shop: "Shop" };
const REP_LABELS = { match: "Match", quality: "Qualität", deal: "Deal", condition: "Zustand" };
const aiOn = () => !!state.status?.keys?.ANTHROPIC_API_KEY;
const labelsFor = (it) => {
  if (it.replica) return REP_LABELS;
  if (aiOn() || it.scores?.authenticity?.details) return SCORE_LABELS;
  const { authenticity, ...rest } = SCORE_LABELS; return rest;
};
const scoreColor = (v) => v == null ? "#3a3a3f" : `hsl(${Math.round(v * 1.2)}, 48%, 52%)`;
const fmtPrice = (p, c) => {
  if (p == null) return "Preis ?";
  try { return new Intl.NumberFormat("de-DE", { style: "currency", currency: c || "EUR", maximumFractionDigits: p % 1 ? 2 : 0 }).format(p); }
  catch { return `${p} ${c || ""}`.trim(); }  // unbekannte Währung: nicht die ganze Liste abstürzen lassen
};
const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 60 ? `vor ${m} min` : m < 1440 ? `vor ${Math.round(m / 60)} h` : `vor ${Math.round(m / 1440)} Tg.`; };

const state = { view: "search", status: null, searches: [], items: [], image: null, mode: "grid", compare: new Set(), currentSearch: "", openWhy: new Set() };

/* ---------- Navigation ---------- */
function show(view) {
  state.view = view;
  $$("#nav button, #tabbar button[data-view]").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  $("#moreBtn").classList.toggle("on", ["setup", "replica", "settings"].includes(view));
  closeSheets();
  window.scrollTo(0, 0);
  const sec = ["results", "favorites", "replica"].includes(view) ? "results" : view;
  $$(".view").forEach((v) => v.classList.toggle("on", v.id === "view-" + sec));
  if (sec === "results") loadItems();
  if (view === "saved") loadSaved();
  if (view === "settings") loadSettings();
  if (view === "setup") loadSetup();
  history.replaceState(null, "", "#" + view);
}
$$("#nav button, #tabbar button[data-view], #moreSheet button[data-view]").forEach((b) => (b.onclick = () => show(b.dataset.view)));

/* ---------- Handy: Blätter (Sheets) ---------- */
const isMobile = () => matchMedia("(max-width: 760px)").matches;
let sheetGen = 0;
function showScrim() { const sc = $("#scrim"); sc.hidden = false; void sc.offsetWidth; sc.classList.add("open"); }
function openSheet(el) {
  closeSheets(true);
  el.hidden = false; showScrim();
  void el.offsetWidth; el.classList.add("open");  // Reflow erzwingen, dann Animation
  document.body.classList.add("locked");
}
function closeSheets(instant = false) {
  const gen = ++sheetGen;
  document.body.classList.remove("filters", "locked");
  const els = [...$$(".sheet.open"), $("#scrim")].filter(Boolean);
  els.forEach((el) => el.classList.remove("open"));
  const hide = () => { if (gen === sheetGen) els.forEach((el) => (el.hidden = true)); };
  instant ? hide() : setTimeout(hide, 320);
}
$("#moreBtn").onclick = () => openSheet($("#moreSheet"));
$("#scrim").onclick = closeSheets;
// Nach unten wischen schließt ein Blatt
$$(".sheet, #toolbar").forEach((el) => {
  let y0 = null;
  el.addEventListener("touchstart", (e) => { y0 = (el.scrollTop <= 0) ? e.touches[0].clientY : null; }, { passive: true });
  el.addEventListener("touchend", (e) => { if (y0 != null && e.changedTouches[0].clientY - y0 > 90) closeSheets(); y0 = null; }, { passive: true });
});

/* ---------- Suche ---------- */
async function setImage(path, url) {
  state.image = path;
  const img = $("#dropImg");
  img.hidden = !url; if (url) img.src = url;
  $("#dropHint").hidden = !!url;
  $("#clearImg").hidden = !url;
  $$("#refGrid img").forEach((i) => i.classList.toggle("sel", i.dataset.path === path));
}
async function uploadFile(file) {
  if (!file || !file.type.startsWith("image")) return;
  const fd = new FormData(); fd.append("file", file);
  const r = await api("/api/upload", { method: "POST", body: fd });
  setImage(r.path, r.url);
}
const drop = $("#drop");
drop.onclick = () => $("#fileIn").click();
$("#fileIn").onchange = (e) => uploadFile(e.target.files[0]);
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); uploadFile(e.dataTransfer.files[0]); };
document.addEventListener("paste", (e) => {
  if (state.view !== "search") return;
  const f = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image"));
  if (f) { e.preventDefault(); uploadFile(f.getAsFile()); }
});
$("#clearImg").onclick = () => setImage(null, null);

async function loadRefs() {
  const refs = await api("/api/references");
  $("#refGrid").innerHTML = refs.length ? refs.map((r) => `<img src="${r.url}" data-path="${esc(r.path)}" title="${esc(r.name)}" alt="${esc(r.name)}">`).join("")
    : `<div class="muted">Noch keine Bilder im Ordner.</div>`;
  $$("#refGrid img").forEach((i) => (i.onclick = () => setImage(i.dataset.path, i.src)));
}

$("#searchForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = {
    query: f.get("query"), image: state.image, size: f.get("size"), country: f.get("country"),
    max_price: f.get("max_price") ? Number(f.get("max_price")) : null,
    save: !!f.get("save"), interval_min: Number(f.get("interval_min") || 60),
  };
  const r = await api("/api/searches", { method: "POST", body: JSON.stringify(body) });
  state.currentSearch = String(r.id);
  await loadSearches();
  show("results");
  watchRun(r.id);
};

/* ---------- Laufender Suchlauf ---------- */
let runTimer;
function watchRun(sid) {
  clearInterval(runTimer);
  $("#runBox").hidden = false;
  const tick = async () => {
    const r = await api(`/api/runs/${sid}`);
    $("#runLog").textContent = r.log.join("\n");
    $("#runLog").scrollTop = 1e9;
    const st = { running: "Suche läuft …", done: "Suche abgeschlossen", error: "Suche mit Fehler beendet", idle: "" }[r.state];
    $("#runState").textContent = st + (r.log.length ? " · " + r.log[r.log.length - 1].slice(10) : "");
    if (r.state !== "running") { clearInterval(runTimer); loadItems(); loadSearches(); }
    else if (r.log.length % 3 === 0) loadItems();
  };
  tick(); runTimer = setInterval(tick, 2000);
}
$("#runToggle").onclick = () => ($("#runLog").hidden = !$("#runLog").hidden);

/* ---------- Ergebnisse ---------- */
async function loadSearches() {
  state.searches = await api("/api/searches");
  const sel = $("#fSearch");
  sel.innerHTML = `<option value="">Alle Suchen</option>` + state.searches.map((s) => `<option value="${s.id}">${esc(s.name || s.query)}${s.n_new ? ` (${s.n_new} neu)` : ""}</option>`).join("");
  sel.value = state.currentSearch;
}
async function loadItems() {
  const fav = state.view === "favorites";
  const q = new URLSearchParams();
  if (state.currentSearch && !fav) q.set("search_id", state.currentSearch);
  if (fav) q.set("favorites", "true");
  state.items = await api("/api/items?" + q);
  const srcs = [...new Set(state.items.flatMap((i) => i.locations.map((l) => l.source)).concat(state.items.map((i) => i.source)))];
  const fs = $("#fSource"), cur = fs.value;
  fs.innerHTML = `<option value="">Alle Quellen</option>` + srcs.map((s) => `<option>${esc(s)}</option>`).join("");
  fs.value = cur;
  $("#resTitle").textContent = { favorites: "Merkliste", replica: "Replika" }[state.view] || "Ergebnisse";
  $("#replicaNote").hidden = state.view !== "replica";
  $("#repImport").hidden = state.view !== "replica";
  if (state.view === "replica") fillRepSearch();
  render();
}
const sv = (it, k) => it.scores?.[k]?.value;
function filtered() {
  const src = $("#fSource").value, dom = $("#fDomain").value.trim().toLowerCase(), size = $("#fSize").value;
  const max = Number($("#fMax").value) || null, minK = $("#fMinKey").value, min = Number($("#fMin").value), onlyNew = $("#fNew").checked;
  let list = state.items.filter((it) => {
    if ((state.view === "replica") !== !!it.replica) return false;
    if (src && it.source !== src && !it.locations.some((l) => l.source === src)) return false;
    if (dom && !(it.domain || "").includes(dom)) return false;
    if (size && it.size && it.size !== size) return false;
    if (max && it.price != null && it.price + (it.shipping || 0) > max) return false;
    if (min > 0) { const v = minK === "total" ? it.total : sv(it, minK); if (v == null || v < min) return false; }
    if (onlyNew && !it.is_new) return false;
    return true;
  });
  const s = $("#fSort").value;
  const num = (v) => (v == null ? -1 : v);
  const sorters = {
    total: (a, b) => num(b.total) - num(a.total),
    price_asc: (a, b) => (a.price ?? 1e9) - (b.price ?? 1e9),
    price_desc: (a, b) => (b.price ?? -1) - (a.price ?? -1),
    date: (a, b) => b.first_seen - a.first_seen,
  };
  list.sort(sorters[s] || ((a, b) => num(sv(b, s)) - num(sv(a, s))));
  return list;
}
function favicon(domain) { return domain ? `<img src="/favicon/${encodeURIComponent(domain)}" alt="" loading="lazy" onerror="this.style.visibility='hidden'">` : ""; }
function srcLabel(it) {
  const s = state.status?.sources.find((x) => x.name === it.source);
  return s ? s.label.replace(/\s*\(.*\)/, "") : it.source;
}
function scoreRows(it) {
  return Object.entries(labelsFor(it)).map(([k, l]) => {
    const sc = it.scores?.[k] || {}; const v = sc.value;
    let txt = v == null ? (sc.uncertain ? "?" : "–") : v;
    if (k === "authenticity" && v != null && sc.uncertain) txt = v + "?";
    if (k === "shop" && sc.light === "plattform") return `<span class="lbl">${l}</span><span class="muted" style="font-size:11px">Plattform</span><span></span>`;
    return `<span class="lbl">${l}</span><span class="bar"><i style="width:${v ?? 0}%;background:${scoreColor(v)}"></i></span><span class="val ${v == null ? "na" : ""}">${txt}</span>`;
  }).join("");
}
function whyHtml(it) {
  const rows = Object.entries(labelsFor(it)).map(([k, l]) => `<div><b>${l}:</b> ${esc(it.scores?.[k]?.why || "–")}</div>`).join("");
  const au = it.scores?.authenticity?.details;
  const auth = au ? `<div style="margin-top:6px"><b>Echtheit im Detail</b> (Sicherheit: ${esc(au.confidence)}; Ära: ${esc(au.era_fit)})<ul class="finds">${au.findings.map((f) => `<li><span class="as ${f.assessment.includes("echt") ? "pos" : f.assessment.includes("Fälschung") ? "neg" : ""}">${esc(f.assessment)}</span> ${esc(f.feature)}: ${esc(f.observation)}</li>`).join("")}</ul></div>` : "";
  const rv = it.scores?.shop?.reviews ? `<div><b>Bewertungen:</b> ${esc(it.scores.shop.reviews)}</div>` : "";
  const locs = it.locations.length > 1 ? `<div style="margin-top:6px"><b>Fundorte (${it.locations.length}):</b> ${it.locations.map((l) => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.domain)}</a> ${l.price != null ? fmtPrice(l.price, l.currency) : ""}`).join(" · ")}</div>` : "";
  const hist = it.price_changes ? `<div><b>Preisverlauf:</b> <a href="#" data-hist="${it.id}">${it.price_changes} Änderung(en) anzeigen</a></div>` : "";
  const ex = it.extra || {};
  const notes = [ex.via && `gefunden via ${ex.via}`, ex.robots, ex.availability && `Verfügbarkeit: ${ex.availability}`, ex.shop && `Shop: ${ex.shop}`].filter(Boolean).map(esc).join(" · ");
  return rows + auth + rv + locs + hist + (notes ? `<div style="margin-top:6px">${notes}</div>` : "");
}
function shopLight(it) {
  const sh = it.scores?.shop;
  if (!sh || it.replica || sh.light === "plattform") return "";
  if (sh.light === "grau") return `<div class="shopline"><span class="light grau">Shop ungeprüft</span><button class="icon-btn" data-shop>Shop prüfen</button></div>`;
  return `<div class="shopline"><span class="light ${sh.light}">Shop ${sh.light} · ${sh.value}</span><span class="muted">${esc((sh.why || "").split(";")[0])}</span></div>`;
}
function replicaBlock(it) {
  const ex = it.extra || {}, c = ex.cost || {}, sup = ex.supplier;
  const ag = Object.entries(ex.agent_links || {}).map(([n, u]) => u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(n)} ↗</a>` : `<span class="muted" title="Link-Vorlage in Einstellungen eintragen">${esc(n)}: Vorlage fehlt</span>`).join(" · ");
  return `<div class="repblock"><div class="replabel">${esc(ex.label || "REPLIKA")}</div>
    ${c.price_cny != null ? `<div><b>¥${c.price_cny.toFixed(0)}</b> ≈ ${fmtPrice(c.goods_eur)} · gesamt nach DE ca. <b>${fmtPrice(c.total_eur)}</b> <span class="muted" title="${esc(`China-Versand ${c.domestic_eur} €, Agent ${c.agent_fee_eur} €, Versand ${c.shipping_eur} € – ${c.note}`)}">(Schätzung)</span></div>` : ""}
    <div class="replinks">${sup ? `<a href="${esc(sup.url)}" target="_blank" rel="noopener">Supplier (${esc(sup.platform)}) ↗</a>` : "<span class=muted>kein Supplier-Link erkannt</span>"}${ag ? " · " + ag : ""}</div>
    ${(ex.qc_images || []).length ? `<div class="muted">${ex.qc_images.length} QC-Fotos in der Galerie</div>` : ""}</div>`;
}
function cardHtml(it, full = false) {
  const imgs = it.images.length ? it.images : it.remote_images.slice(0, 1);
  const main = imgs[0];
  const media = full
    ? `<div class="gallery">${imgs.length ? imgs.map((u, i) => `<img src="${esc(u)}" data-i="${i}" alt="">`).join("") : `<div class="noimg">kein Bild</div>`}</div>
       ${imgs.length > 1 ? `<div class="dots">${imgs.map((_, i) => `<i class="${i ? "" : "on"}"></i>`).join("")}</div>` : ""}`
    : `<div class="main" data-i="0">${main ? `<img src="${esc(main)}" alt="" loading="lazy">` : `<div class="noimg">kein Bild</div>`}
      ${it.is_new ? `<span class="badge">Neu</span>` : ""}${it.replica ? `<span class="badge rep">Replika</span>` : ""}
      ${it.total != null ? `<span class="tot">${Math.round(it.total)}</span>` : ""}
      <button class="qfav ${it.favorite ? "on" : ""}" data-fav aria-label="Merken"><svg viewBox="0 0 24 24"><path d="M12 20.5s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 7.5 2.7c0 5.6-7.5 10.2-7.5 10.2Z"/></svg></button></div>
    ${imgs.length > 1 ? `<div class="thumbs">${imgs.map((u, i) => `<img src="${esc(u)}" data-i="${i}" alt="" loading="lazy" class="${i ? "" : "on"}">`).join("")}</div>` : ""}`;
  return `<article class="card ${full ? "full" : ""}" data-id="${it.id}">
    ${media}
    <div class="body">
      <div class="title" title="${esc(it.title)}">${esc(it.title)}</div>
      <div class="priceRow"><span class="price">${fmtPrice(it.price, it.currency)}</span>
        <span class="ship">${it.shipping != null ? (it.shipping ? "+ " + fmtPrice(it.shipping, it.currency) + " Versand" : "Versand frei") : ""}${it.price_changes ? " · Preis geändert" : ""}</span></div>
      <div class="srcRow">${favicon(it.domain)}<span class="dom">${esc(it.domain)}</span><span>· ${esc(srcLabel(it))}</span>${it.size ? `<span>· Gr. ${esc(it.size)}</span>` : ""}${it.locations.length > 1 ? `<span>· ${it.locations.length} Fundorte</span>` : ""}</div>
      ${shopLight(it)}${it.replica ? replicaBlock(it) : ""}
      <div class="scores" title="Klicken für Begründungen">${scoreRows(it)}</div>
      ${full ? `<div class="sumrow"><span class="big-tot" style="color:${scoreColor(it.total)}">${it.total != null ? Math.round(it.total) : "–"}</span><span class="muted">Gesamt-Score · tippe auf die Balken für Begründungen</span></div>` : ""}
      <div class="why ${state.openWhy.has(it.id) ? "on" : ""}">${whyHtml(it)}</div>
      <div class="actions">
        <button class="icon-btn ${it.favorite ? "on" : ""}" data-fav>${it.favorite ? "Gemerkt" : "Merken"}</button>
        <button class="icon-btn ${state.compare.has(it.id) ? "on" : ""}" data-cmp>Vergleich</button>
        ${!it.replica && aiOn() && !it.scores?.authenticity?.details ? `<button class="icon-btn" data-auth title="Claude prüft die Fotos (ca. 6–8 Cent)">Echtheit prüfen</button>` : ""}
        <span class="meta">${ago(it.first_seen)}</span>
        <a class="open" href="${esc(it.url)}" target="_blank" rel="noopener">Angebot ↗</a>
      </div>
    </div></article>`;
}
function tableHtml(list) {
  const sc = (it, k) => { const v = sv(it, k); return v == null ? "–" : v; };
  const L = state.view === "replica" ? REP_LABELS : SCORE_LABELS;
  return `<table><thead><tr><th></th><th>Titel</th><th>Preis</th><th>Quelle</th><th>Website</th><th>Gr.</th><th>Gesamt</th>${Object.values(L).map((l) => `<th>${l}</th>`).join("")}<th>Gefunden</th><th></th></tr></thead><tbody>
  ${list.map((it) => `<tr data-id="${it.id}"><td>${it.images[0] ? `<img src="${esc(it.images[0])}" data-lb alt="">` : ""}</td><td>${it.is_new ? "<b>Neu</b> · " : ""}${esc(it.title)}</td>
    <td class="num">${fmtPrice(it.price, it.currency)}</td><td>${esc(srcLabel(it))}</td><td>${esc(it.domain)}</td><td>${esc(it.size)}</td>
    <td class="num"><b>${it.total != null ? Math.round(it.total) : "–"}</b></td>${Object.keys(L).map((k) => `<td class="num" style="color:${scoreColor(sv(it, k))}">${sc(it, k)}</td>`).join("")}
    <td>${ago(it.first_seen)}</td><td><a href="${esc(it.url)}" target="_blank" rel="noopener">↗</a></td></tr>`).join("")}</tbody></table>`;
}
function render() {
  const list = filtered();
  $("#count").textContent = `${list.length} von ${state.items.filter((i) => (state.view === "replica") === !!i.replica).length} Treffern`;
  const grid = state.mode === "grid";
  $("#grid").hidden = !grid; $("#table").hidden = grid;
  if (grid) $("#grid").innerHTML = list.length ? list.map((it) => cardHtml(it)).join("") : `<p class="muted">${state.view === "replica" ? "Noch keine Replika-Quellen angebunden." : "Noch keine Treffer."}</p>`;
  else $("#table").innerHTML = tableHtml(list);
  $("#compareBtn").textContent = `Vergleichen (${state.compare.size})`;
  $("#compareBtn").disabled = state.compare.size < 2;
  $("#mCompare").hidden = state.compare.size < 2; $("#mCompare").textContent = `Vergleichen (${state.compare.size})`;
  const nf = [$("#fSource").value, $("#fDomain").value, $("#fSize").value, $("#fMax").value, Number($("#fMin").value) > 0, $("#fNew").checked].filter(Boolean).length;
  $("#mFilter").textContent = nf ? `Filter · ${nf}` : "Filter"; $("#mFilter").classList.toggle("strong", !!nf);
  $("#mSort").value = [...$("#mSort").options].some((o) => o.value === $("#fSort").value) ? $("#fSort").value : $("#mSort").value;
}
const byId = (id) => state.items.find((i) => i.id === Number(id));
function cardImgs(it) { return it.images.length ? it.images : it.remote_images.slice(0, 1); }

$("#grid").addEventListener("mouseover", (e) => {
  const t = e.target.closest(".thumbs img"); if (!t) return;
  const card = t.closest(".card"), main = $(".main", card), img = $(".main img", card);
  if (img) img.src = t.src; main.dataset.i = t.dataset.i;
  $$(".thumbs img", card).forEach((x) => x.classList.toggle("on", x === t));
});
async function cardClick(e) {
  const card = e.target.closest(".card"); if (!card) return;
  const it = byId(card.dataset.id); if (!it) return;
  if (e.target.closest("[data-fav]")) { it.favorite = it.favorite ? 0 : 1; await api(`/api/items/${it.id}/favorite`, { method: "POST", body: JSON.stringify({ favorite: !!it.favorite }) }); if (state.view === "favorites") await loadItems(); else render(); refreshDetail(); return; }
  if (isMobile() && !card.classList.contains("full")) return openDetail(it);
  const g = e.target.closest(".gallery img"); if (g) return openLb(cardImgs(it), Number(g.dataset.i), it.title);
  if (e.target.closest(".main")) return openLb(cardImgs(it), Number($(".main", card).dataset.i), it.title);
  const th = e.target.closest(".thumbs img"); if (th) return openLb(cardImgs(it), Number(th.dataset.i), it.title);
  if (e.target.closest(".scores")) { $(".why", card).classList.toggle("on"); state.openWhy.has(it.id) ? state.openWhy.delete(it.id) : state.openWhy.add(it.id); return; }
  if (e.target.closest("[data-auth]")) {
    const b = e.target.closest("[data-auth]"); b.textContent = "prüft …"; b.disabled = true;
    try { await api(`/api/items/${it.id}/authenticity`, { method: "POST" }); state.openWhy.add(it.id); } catch (err) { alert(err.message); }
    await loadItems(); return refreshDetail();
  }
  if (e.target.closest("[data-shop]")) {
    const b = e.target.closest("[data-shop]"); b.textContent = "prüft …"; b.disabled = true;
    try { await api("/api/shops/check", { method: "POST", body: JSON.stringify({ domain: it.domain, search_id: it.search_id }) }); } catch (err) { alert(err.message); }
    await loadItems(); return refreshDetail();
  }
  if (e.target.closest("[data-cmp]")) { state.compare.has(it.id) ? state.compare.delete(it.id) : state.compare.size < 4 && state.compare.add(it.id); render(); refreshDetail(); return; }
  const h = e.target.closest("[data-hist]");
  if (h) { e.preventDefault(); const rows = await api(`/api/items/${h.dataset.hist}/history`); h.outerHTML = rows.map((r) => `${new Date(r.seen * 1000).toLocaleDateString("de-DE")}: ${fmtPrice(r.price, r.currency)} (${esc(r.source)})`).join(" → "); }
}
$("#grid").addEventListener("click", cardClick);
$("#detailBody").addEventListener("click", cardClick);

/* ---------- Handy: Detailblatt ---------- */
let detailId = null;
function openDetail(it) {
  detailId = it.id; state.openWhy.add(it.id);
  $("#detailBody").innerHTML = cardHtml(it, true);
  bindGallery(); openSheet($("#detail")); $("#detail").scrollTop = 0;
}
function refreshDetail() {
  if (detailId == null || $("#detail").hidden) return;
  const it = byId(detailId); if (!it) return closeSheets();
  const sc = $("#detail").scrollTop; $("#detailBody").innerHTML = cardHtml(it, true); bindGallery(); $("#detail").scrollTop = sc;
}
function bindGallery() {
  const g = $("#detailBody .gallery"), dots = $$("#detailBody .dots i"); if (!g || !dots.length) return;
  g.onscroll = () => { const i = Math.round(g.scrollLeft / g.clientWidth); dots.forEach((d, k) => d.classList.toggle("on", k === i)); };
}
$("#detailClose").onclick = closeSheets;

/* ---------- Handy: Filterblatt ---------- */
$("#mFilter").onclick = () => {
  closeSheets(true); document.body.classList.add("filters", "locked"); showScrim();
};
$("#filterDone").onclick = closeSheets;
$("#mSort").onchange = () => { const v = $("#mSort").value; if ([...$("#fSort").options].some((o) => o.value === v)) $("#fSort").value = v; render(); };
$("#mCompare").onclick = () => $("#compareBtn").click();
$("#table").addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-id]"); if (!tr || !e.target.matches("[data-lb]")) return;
  const it = byId(tr.dataset.id); openLb(cardImgs(it), 0, it.title);
});
["#fSort", "#fSource", "#fSize", "#fMinKey", "#fNew"].forEach((s) => ($(s).onchange = render));
["#fDomain", "#fMax"].forEach((s) => ($(s).oninput = render));
$("#fMin").oninput = () => { $("#fMinOut").textContent = $("#fMin").value; render(); };
$("#fSearch").onchange = () => { state.currentSearch = $("#fSearch").value; loadItems(); };
$$(".seg button").forEach((b) => (b.onclick = () => { state.mode = b.dataset.mode; $$(".seg button").forEach((x) => x.classList.toggle("on", x === b)); render(); }));
$("#markSeen").onclick = async () => { await api("/api/items/seen", { method: "POST", body: JSON.stringify({ search_id: state.currentSearch || null }) }); loadItems(); loadSearches(); };

/* ---------- Lightbox ---------- */
const lb = { imgs: [], i: 0, zoom: false };
function openLb(imgs, i, cap) { if (!imgs.length) return; Object.assign(lb, { imgs, i, zoom: false }); $("#lbCap").textContent = cap || ""; $("#lb").hidden = false; drawLb(); }
function drawLb() {
  const img = $("#lbImg"); img.src = lb.imgs[lb.i]; img.style.transform = ""; $("#lbStage").classList.remove("zoom"); lb.zoom = false;
  $("#lbIdx").textContent = `${lb.i + 1} / ${lb.imgs.length}`;
  $("#lbPrev").hidden = $("#lbNext").hidden = lb.imgs.length < 2;
}
const lbStep = (d) => { lb.i = (lb.i + d + lb.imgs.length) % lb.imgs.length; drawLb(); };
$("#lbPrev").onclick = () => lbStep(-1); $("#lbNext").onclick = () => lbStep(1);
$("#lbClose").onclick = () => ($("#lb").hidden = true);
$("#lb").onclick = (e) => { if (e.target.id === "lb") $("#lb").hidden = true; };
function zoomAt(e, scale) {
  const r = $("#lbImg").getBoundingClientRect();
  $("#lbImg").style.transformOrigin = `${((e.clientX - r.left) / r.width) * 100}% ${((e.clientY - r.top) / r.height) * 100}%`;
  $("#lbImg").style.transform = scale > 1 ? `scale(${scale})` : "";
}
{ let x0 = null;
  $("#lbStage").addEventListener("touchstart", (e) => { x0 = e.touches.length === 1 && !lb.zoom ? e.touches[0].clientX : null; }, { passive: true });
  $("#lbStage").addEventListener("touchend", (e) => { if (x0 == null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 50) { lb.swiped = true; lbStep(dx < 0 ? 1 : -1); } x0 = null; }, { passive: true }); }
$("#lbStage").onclick = (e) => { if (lb.swiped) { lb.swiped = false; return; } lbZoom(e); };
const lbZoom = (e) => { lb.zoom = !lb.zoom; lb.scale = 2.5; $("#lbStage").classList.toggle("zoom", lb.zoom); zoomAt(e, lb.zoom ? 2.5 : 1); };
$("#lbStage").onmousemove = (e) => { if (lb.zoom) zoomAt(e, lb.scale); };
$("#lbStage").onwheel = (e) => { e.preventDefault(); lb.scale = Math.min(6, Math.max(1, (lb.scale || 1) * (e.deltaY < 0 ? 1.2 : 0.83))); lb.zoom = lb.scale > 1.01; $("#lbStage").classList.toggle("zoom", lb.zoom); zoomAt(e, lb.scale); };
document.addEventListener("keydown", (e) => {
  if (!$("#lb").hidden) { if (e.key === "ArrowLeft") lbStep(-1); if (e.key === "ArrowRight") lbStep(1); if (e.key === "Escape") $("#lb").hidden = true; return; }
  if (!$("#cmp").hidden && e.key === "Escape") $("#cmp").hidden = true;
});

/* ---------- Vergleich ---------- */
$("#compareBtn").onclick = () => {
  const its = [...state.compare].map(byId).filter(Boolean);
  const sids = new Set(its.map((i) => i.search_id));
  const s = state.searches.find((x) => sids.has(x.id) && x.image_url);
  const ref = s ? `<div class="cmp-col"><div class="ref-label">Dein Referenzbild</div><img class="big" src="${s.image_url}" data-lbsrc alt=""><div class="body"><div class="title">${esc(s.query)}</div></div></div>` : "";
  $("#cmpBody").innerHTML = ref + its.map((it) => `<div class="cmp-col" data-id="${it.id}">
    <img class="big" src="${esc(cardImgs(it)[0] || "")}" alt="">
    ${cardImgs(it).length > 1 ? `<div class="thumbs">${cardImgs(it).map((u, i) => `<img src="${esc(u)}" data-i="${i}" alt="">`).join("")}</div>` : ""}
    <div class="body"><div class="title">${esc(it.title)}</div>
    <div class="priceRow"><span class="price">${fmtPrice(it.price, it.currency)}</span><span class="ship">${it.shipping ? "+ " + fmtPrice(it.shipping, it.currency) : ""}</span></div>
    <div class="srcRow">${favicon(it.domain)}<span class="dom">${esc(it.domain)}</span>${it.size ? `<span>· Gr. ${esc(it.size)}</span>` : ""}</div>
    <div class="scores">${scoreRows(it)}<span class="lbl">Gesamt</span><span class="bar"><i style="width:${it.total ?? 0}%;background:${scoreColor(it.total)}"></i></span><span class="val">${it.total != null ? Math.round(it.total) : "–"}</span></div>
    <div class="why on">${whyHtml(it)}</div>
    <a class="open small ghost" href="${esc(it.url)}" target="_blank" rel="noopener">Angebot ↗</a></div></div>`).join("");
  $("#cmp").hidden = false;
};
$("#cmpBody").addEventListener("click", (e) => {
  const col = e.target.closest(".cmp-col"); if (!col) return;
  if (e.target.matches("[data-lbsrc]")) return openLb([e.target.src], 0, "Referenzbild");
  const it = byId(col.dataset.id); if (!it) return;
  if (e.target.matches("img.big")) openLb(cardImgs(it), 0, it.title);
  if (e.target.matches(".thumbs img")) openLb(cardImgs(it), Number(e.target.dataset.i), it.title);
});
$("#cmpClose").onclick = () => ($("#cmp").hidden = true);

/* ---------- Suchaufträge ---------- */
async function loadSaved() {
  await loadSearches();
  const list = state.searches.filter((s) => s.active || s.interval_min);
  $("#savedList").innerHTML = state.searches.length ? state.searches.map((s) => {
    // Quellen, die nur noch nicht eingerichtet sind, sind kein Fehler – die blenden wir aus.
    const lbl = (k) => { const x = state.status?.sources.find((q) => q.name === k); return x ? x.label.replace(/\s*\(.*\)/, "") : k; };
    const st = Object.entries(s.last_status || {})
      .filter(([, v]) => !(v.error && /nicht eingerichtet|Link fehlt|Key fehlt/.test(v.error)))
      .map(([k, v]) => v.error ? `<span class="err">${esc(lbl(k))}: ${esc(v.error.slice(0, 80))}</span>` : `${esc(lbl(k))}: ${v.n}`).join(" · ");
    return `<div class="saved" data-id="${s.id}">
      ${s.image_url ? `<img src="${s.image_url}" alt="">` : `<div class="ph"></div>`}
      <div><div class="q">${esc(s.name || s.query)}</div>
        <div class="st">${esc(s.query)}${s.size ? " · Gr. " + esc(s.size) : ""}${s.max_price ? " · bis " + s.max_price + " €" : ""} · ${s.n_items} Artikel${s.n_new ? `, <b>${s.n_new} neu</b>` : ""}
        · ${s.running ? "läuft gerade" : s.last_run ? "zuletzt " + ago(s.last_run) : "noch nie gelaufen"}</div>
        <div class="st">${st}</div></div>
      <div class="ctrl">
        <label class="check"><input type="checkbox" class="switch" data-active ${s.active ? "checked" : ""}> automatisch</label>
        <label class="check">alle <input type="number" min="10" value="${s.interval_min}" data-interval> min</label>
        <button class="ghost small" data-run>Jetzt suchen</button>
        <button class="ghost small" data-show>Ergebnisse</button>
        <button class="ghost small" data-del>Löschen</button>
      </div></div>`;
  }).join("") : `<p class="muted">Noch keine Suchaufträge. Setze bei „Suche starten“ das Häkchen „Als Suchauftrag speichern“.</p>`;
}
$("#savedList").addEventListener("click", async (e) => {
  const row = e.target.closest(".saved"); if (!row) return; const id = row.dataset.id;
  if (e.target.matches("[data-run]")) { await api(`/api/searches/${id}/run`, { method: "POST" }); state.currentSearch = id; show("results"); watchRun(id); }
  if (e.target.matches("[data-show]")) { state.currentSearch = id; await loadSearches(); show("results"); }
  if (e.target.matches("[data-del]") && confirm("Suchauftrag und alle nicht gemerkten Treffer löschen?")) { await api(`/api/searches/${id}`, { method: "DELETE" }); loadSaved(); }
});
$("#savedList").addEventListener("change", async (e) => {
  const id = e.target.closest(".saved")?.dataset.id; if (!id) return;
  if (e.target.matches("[data-active]")) await api(`/api/searches/${id}`, { method: "PATCH", body: JSON.stringify({ active: e.target.checked ? 1 : 0 }) });
  if (e.target.matches("[data-interval]")) await api(`/api/searches/${id}`, { method: "PATCH", body: JSON.stringify({ interval_min: Math.max(10, Number(e.target.value)) }) });
});

/* ---------- Einstellungen ---------- */
async function loadStatus() {
  state.status = await api("/api/status");
  const k = state.status.keys;
  const missing = [!k.SERPAPI_KEY && "Google-Suche", !k.EBAY_CLIENT_ID && "eBay"].filter(Boolean);
  $("#keyWarn").innerHTML = missing.length ? `Noch nicht eingerichtet: ${missing.join(", ")} – siehe <a href="#setup" data-goto="setup">Einrichtung</a>.` : "";
}
async function loadSettings() {
  await loadStatus();
  const s = state.status;
  $("#srcList").innerHTML = s.sources.map((x) => {
    let cls = "ok", txt = "bereit";
    if (!x.enabled) { cls = "off"; txt = "aus"; }
    else if (x.paused) { cls = "bad"; txt = "Quelle pausiert"; }
    else if (!x.available) { cls = "warn"; txt = x.reason; }
    else if (x.last_error) { cls = "warn"; txt = "letzter Fehler"; }
    return `<div class="src"><input type="checkbox" class="switch" data-src="${x.name}" ${x.enabled ? "checked" : ""}>
      <div><span class="nm">${esc(x.label)}</span> <span class="muted">${[x.text && "Text", x.image && "Bild"].filter(Boolean).join(" + ")}</span></div>
      <span class="state ${cls}">${esc(txt)}${x.paused ? ` <button class="ghost small" data-unpause="${x.name}">fortsetzen</button>` : ""}</span>
      <div class="info">${esc(x.note || "")}${x.last_error ? `<br>Fehler: ${esc(x.last_error)}` : ""}${x.requests ? `<br>${x.requests} erfolgreiche Läufe` + (x.last_ok ? `, zuletzt ${ago(x.last_ok)}` : "") : ""}</div></div>`;
  }).join("") + (s.clip_error ? `<p class="muted">${esc(s.clip_error)}</p>` : "")
    ;
  const w = s.settings.weights;
  $("#weights").innerHTML = Object.entries({ ...SCORE_LABELS, shop: "Shop-Vertrauen" }).map(([k, l]) => `<div class="wrow"><span>${l}</span><input type="range" min="0" max="100" value="${w[k] ?? 0}" data-w="${k}"><output>${w[k] ?? 0}</output></div>`).join("");
  $$("#weights input").forEach((i) => (i.oninput = () => (i.nextElementSibling.textContent = i.value)));
  $("#notifyThr").value = s.settings.notify_threshold;
  $("#authN").value = s.settings.auth_checks_per_run; $("#authMin").value = s.settings.auth_min_match;
  $("#shopN").value = s.settings.shop_checks_per_run;
  const ch = s.settings.china; $("#cnFx").value = ch.fx_cny_eur; $("#cnFee").value = ch.agent_fee_pct; $("#cnDom").value = ch.domestic_cny; $("#cnShip").value = ch.shipping_eur;
  const at = s.settings.agent_templates; $("#tplLit").value = at.LitBuy || ""; $("#tplHipo").value = at.HipoBuy || "";
  $("#maxQ").value = s.settings.max_queries_per_source;
  $("#serpBudget").value = s.settings.serp_monthly_budget;
  const su = s.settings.serp_usage || {}, used = su.month === new Date().toISOString().slice(0, 7) ? su.count : 0;
  $("#serpUsed").textContent = `Diesen Monat verbraucht: ${used}${s.settings.serp_monthly_budget ? " von " + s.settings.serp_monthly_budget : ""} Google-Suchen.`;
  const names = { SERPAPI_KEY: "Google-Suche (SerpApi)", EBAY_CLIENT_ID: "eBay", ANTHROPIC_API_KEY: "KI-Echtheitsprüfung (kostet Geld, aus)", NTFY_TOPIC: "Handy-Benachrichtigung", ETSY_API_KEY: "Etsy", DOPPELFIT_URL: "Doppelfit-Link" };
  $("#keys").innerHTML = Object.entries(s.keys).map(([k, ok]) => `<div class="keyrow"><span>${names[k] || k}</span><span class="state ${ok ? "ok" : "off"}">${ok ? "eingerichtet" : "nicht eingerichtet"}</span></div>`).join("");
}
$("#srcList").addEventListener("change", async (e) => {
  if (e.target.dataset.src) { await api(`/api/sources/${e.target.dataset.src}`, { method: "POST", body: JSON.stringify({ enabled: e.target.checked }) }); loadSettings(); }
});
$("#srcList").addEventListener("click", async (e) => {
  if (e.target.dataset.unpause) { await api(`/api/sources/${e.target.dataset.unpause}`, { method: "POST", body: JSON.stringify({ unpause: true }) }); loadSettings(); }
});
$("#saveSettings").onclick = async () => {
  const weights = Object.fromEntries($$("#weights input").map((i) => [i.dataset.w, Number(i.value)]));
  await api("/api/settings", { method: "POST", body: JSON.stringify({
    weights, notify_threshold: Number($("#notifyThr").value), max_queries_per_source: Number($("#maxQ").value), serp_monthly_budget: Number($("#serpBudget").value),
    auth_checks_per_run: Number($("#authN").value), auth_min_match: Number($("#authMin").value), shop_checks_per_run: Number($("#shopN").value),
    china: { fx_cny_eur: Number($("#cnFx").value), agent_fee_pct: Number($("#cnFee").value), domestic_cny: Number($("#cnDom").value), shipping_eur: Number($("#cnShip").value) },
    agent_templates: { LitBuy: $("#tplLit").value.trim(), HipoBuy: $("#tplHipo").value.trim() },
  }) });
  $("#saveSettings").textContent = "Gespeichert"; setTimeout(() => ($("#saveSettings").textContent = "Speichern"), 1500);
};
$("#ntfyTest").onclick = async () => { const r = await api("/api/notify/test", { method: "POST" }); $("#ntfyTest").textContent = r.ok ? "Gesendet" : "Fehlgeschlagen (NTFY_TOPIC?)"; };

/* ---------- Replika-Import ---------- */
const rep = { photos: [], qc: [] };
function fillRepSearch() {
  const sel = $("#repSearch"), cur = sel.value;
  sel.innerHTML = `<option value="">ohne Referenz</option>` + state.searches.filter((s) => s.image_url).map((s) => `<option value="${s.id}">${esc(s.name || s.query)}</option>`).join("");
  sel.value = cur;
}
function repDrop(el, key) {
  const input = $("input[type=file]", el);
  const add = async (files) => {
    for (const f of files) {
      if (!f.type.startsWith("image")) continue;
      const fd = new FormData(); fd.append("file", f);
      const r = await api("/api/upload", { method: "POST", body: fd });
      rep[key].push(r.path); $(".pv", el).insertAdjacentHTML("beforeend", `<img src="${r.url}" alt="">`);
    }
  };
  el.onclick = (e) => { if (e.target === el || e.target.classList.contains("hint")) input.click(); };
  input.onchange = () => add(input.files);
  el.ondragover = (e) => { e.preventDefault(); el.classList.add("over"); };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = (e) => { e.preventDefault(); el.classList.remove("over"); add(e.dataTransfer.files); };
}
repDrop($("#repPhotos"), "photos"); repDrop($("#repQc"), "qc");
$("#repForm").onsubmit = async (e) => {
  e.preventDefault();
  const f = new FormData(e.target), lines = (k) => (f.get(k) || "").split(/\s+/).filter((u) => u.startsWith("http"));
  const body = { url: f.get("url"), title: f.get("title"), price_cny: f.get("price_cny") ? Number(f.get("price_cny")) : null,
    description: f.get("description"), image_urls: lines("image_urls"), qc_urls: lines("qc_urls"),
    image_paths: rep.photos, qc_paths: rep.qc, search_id: f.get("search_id") ? Number(f.get("search_id")) : null,
    supplier_rating: f.get("rating") ? Number(f.get("rating")) : null, supplier_sales: f.get("sales") ? Number(f.get("sales")) : null };
  try {
    await api("/api/replica/import", { method: "POST", body: JSON.stringify(body) });
    e.target.reset(); rep.photos = []; rep.qc = []; $$("#repImport .pv").forEach((p) => (p.innerHTML = ""));
    state.currentSearch = ""; await loadSearches(); loadItems();
  } catch (err) { alert(err.message); }
};

/* ---------- Einrichtung ---------- */
let setupOpened = false;
async function loadSetup() {
  await loadStatus();
  const k = state.status.keys;
  const refs = await api("/api/references");
  const done = { serp: k.SERPAPI_KEY, ebay: k.EBAY_CLIENT_ID, refs: refs.length > 0, ntfy: k.NTFY_TOPIC, etsy: k.ETSY_API_KEY };
  $$("#view-setup [data-step]").forEach((el) => {
    const d = !!done[el.dataset.step], st = $(".st", el);
    st.textContent = d ? "Erledigt" : el.dataset.opt ? "Freiwillig" : "Fehlt noch";
    st.className = "st " + (d ? "ok" : el.dataset.opt ? "off" : "warn");
    el.classList.toggle("done", d);
    if (!setupOpened) el.open = !d && !el.dataset.opt;
  });
  setupOpened = true;
  $$("#view-setup input[data-key]").forEach((i) => (i.placeholder = k[i.dataset.status] ? "Schon eingetragen – zum Ändern neu einfügen" : i.dataset.ph));
  const n = ["serp", "ebay", "refs"].filter((s) => done[s]).length;
  $("#setupProgress").textContent = n === 3 ? "Alles Wichtige ist eingerichtet. Du kannst loslegen: oben auf „Suche starten“."
    : `${n} von 3 wichtigen Schritten erledigt.`;
  $("#refCount").textContent = refs.length ? `${refs.length} Foto(s) im Ordner.` : "Noch keine Fotos im Ordner.";
}
$("#view-setup").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-save]");
  if (!b) return;
  const step = b.closest(".step"), msg = $(".msg", step), vals = {};
  $$("input[data-key]", step).forEach((i) => { if (i.value.trim()) vals[i.dataset.key] = i.value.trim(); });
  b.disabled = true; msg.className = "msg"; msg.textContent = "Moment …";
  try {
    if (Object.keys(vals).length) await api("/api/setup/keys", { method: "POST", body: JSON.stringify(vals) });
    const r = await api(`/api/setup/test/${b.dataset.save}`, { method: "POST" });
    msg.textContent = r.msg; msg.className = "msg " + (r.ok ? "ok" : "bad");
    if (r.ok) $$("input[data-key]", step).forEach((i) => (i.value = ""));
    await loadSetup();
  } catch (err) { msg.textContent = err.message; msg.className = "msg bad"; }
  b.disabled = false;
});
$("#genTopic").onclick = () => {
  const a = new Uint8Array(8); crypto.getRandomValues(a);
  $("#view-setup input[data-key=NTFY_TOPIC]").value = "vf-" + [...a].map((x) => "abcdefghijkmnpqrstuvwxyz23456789"[x % 32]).join("");
};
$("#openRefs").onclick = async () => {
  try { await api("/api/setup/open-folder", { method: "POST" }); $("#refCount").textContent = "Ordner ist offen. Fotos hineinlegen, dann hier neu laden."; }
  catch (err) { $("#refCount").textContent = err.message; }
};
document.addEventListener("click", (e) => { const a = e.target.closest("[data-goto]"); if (a) { e.preventDefault(); show(a.dataset.goto); } });

/* ---------- Start ---------- */
(async () => {
  await Promise.all([loadStatus(), loadRefs(), loadSearches()]);
  const v = location.hash.slice(1);
  const ks = state.status.keys, ready = ks.SERPAPI_KEY || ks.EBAY_CLIENT_ID;
  show(["setup", "search", "results", "saved", "favorites", "replica", "settings"].includes(v) ? v : ready ? "search" : "setup");
  const running = state.searches.find((s) => s.running);
  if (running) { state.currentSearch = String(running.id); watchRun(running.id); }
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
