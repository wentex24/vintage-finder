// Vintage Finder – Handy-Seite (nur Anzeige). Daten kommen aus data.json, das GitHub bei jedem Suchlauf neu baut.
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const FAV_KEY = "vf-favs";
const PLAT_KEY = "vf-plattformen";
// Plattform-Filter (Reihenfolge = Anzeige). Vinted zuerst, dort liegt der Fokus.
const PLATFORMS = [
  ["vinted", "Vinted", (i) => /vinted/i.test(i.source + i.domain)],
  ["kleinanzeigen", "Kleinanzeigen", (i) => /kleinanzeigen/i.test(i.source + i.domain)],
  ["depop", "Depop", (i) => /depop/i.test(i.source + i.domain)],
  ["grailed", "Grailed", (i) => /grailed/i.test(i.source + i.domain)],
  ["ebay", "eBay", (i) => /ebay/i.test(i.source + i.domain)],
  ["replika", "Replikas", (i) => i.replica],
];
const platOf = (i) => (PLATFORMS.find(([k, , f]) => k !== "shops" && f(i)) || ["shops"])[0];
PLATFORMS.push(["shops", "Shops", (i) => platOf(i) === "shops"]);
const state = { data: null, search: "all", sort: "best", tab: "results", showHidden: false, favs: new Set(JSON.parse(localStorage.getItem(FAV_KEY) || "[]")),
  plats: new Set(JSON.parse(localStorage.getItem(PLAT_KEY) || "[]")),  // leer = alle
  pending: JSON.parse(localStorage.getItem("vf-laufend") || "null") };

const COLOR_HEX = { "Schwarz": "#111", "Weiß": "#f4f4f0", "Grau": "#8d8f94", "Blau": "#5b8fd8", "Dunkelblau": "#1f2f5c",
  "Rot": "#c4363a", "Grün": "#4f8a4f", "Gelb": "#e6c84a", "Orange": "#e48a3a", "Rosa": "#eaa1b8", "Lila": "#8a5ac8",
  "Braun": "#7a5236", "Beige": "#d8c4a0" };
const SCORE_LABELS = { match: "Sieht gleich aus", deal: "Preis", seller: "Verkäufer", condition: "Zustand",
  shop: "Shop", authenticity: "Echtheit", quality: "Qualität (Replika)" };

// Repo-Link aus der Adresse ableiten: <name>.github.io/<repo>/
const owner = location.hostname.split(".")[0];
const repo = location.pathname.split("/").filter(Boolean)[0] || "vintage-finder";
const API = "https://vintage-finder-api.schul-tycoon.workers.dev";  // kostenloser Such-Helfer (Cloudflare)
const PENDING_KEY = "vf-laufend";

function fmtPrice(p, cur = "EUR") {
  if (p == null) return "Preis ?";
  try { return new Intl.NumberFormat("de-DE", { style: "currency", currency: cur || "EUR", maximumFractionDigits: p % 1 ? 2 : 0 }).format(p); }
  catch { return `${p} ${cur}`; }
}
const scoreCls = (v) => (v >= 70 ? "s-good" : v >= 45 ? "s-mid" : "s-bad");
const ago = (t) => {
  if (!t) return "noch nie";
  const m = Math.round((Date.now() / 1000 - t) / 60);
  if (m < 60) return `vor ${m} Min.`;
  if (m < 60 * 36) return `vor ${Math.round(m / 60)} Std.`;
  return `vor ${Math.round(m / 1440)} Tagen`;
};
const img = (u, alt = "") => u ? `<img src="${esc(u)}" alt="${esc(alt)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.visibility='hidden'">` : "";
const heartSvg = '<svg viewBox="0 0 24 24"><path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/></svg>';

function cardHtml(it) {
  const fav = state.favs.has(it.id);
  return `<article class="card" data-id="${it.id}">
    <div class="ph">${img(it.images[0], it.title)}
      <div class="badges">${it.new ? '<span class="badge new">NEU</span>' : ""}${it.replica ? '<span class="badge rep">REPLIKA</span>' : ""}</div>
      <button class="heart ${fav ? "on" : ""}" data-fav="${it.id}" aria-label="Favorit">${heartSvg}</button>
      ${it.total != null ? `<span class="score ${scoreCls(it.total)}">${Math.round(it.total)}</span>` : ""}
    </div>
    <div class="meta">
      <div class="price">${fmtPrice(it.price, it.currency)}</div>
      <div class="t">${esc(it.title)}</div>
      <div class="src">${it.color ? `<i class="dot" style="background:${COLOR_HEX[it.color.split(" / ")[0]] || "#555"}"></i>` : ""}${esc(it.source)}${it.size ? " · " + esc(it.size) : ""}</div>
      ${it.hidden ? `<div class="why-hidden">${esc(it.hidden)}</div>` : ""}
    </div>
  </article>`;
}

function sorted(list) {
  const l = [...list];
  if (state.sort === "cheap") l.sort((a, b) => (a.cost_eur ?? a.price ?? 1e9) - (b.cost_eur ?? b.price ?? 1e9));
  else if (state.sort === "new") l.sort((a, b) => (b.new - a.new) || (b.id - a.id));
  else l.sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
  return l;
}

function render() {
  const d = state.data;
  if (!d) return;
  if (state.search === "pending" && !state.pending) state.search = "all";
  const inSearch = state.search === "pending" ? [] : d.items.filter((i) => state.search === "all" || i.search_id === state.search);
  const items = inSearch.filter((i) => !state.plats.size || state.plats.has(platOf(i)));
  const counts = {};
  inSearch.filter((i) => !i.hidden).forEach((i) => (counts[platOf(i)] = (counts[platOf(i)] || 0) + 1));
  $("#plats").innerHTML = `<button class="chip sm ${state.plats.size ? "" : "on"}" data-p="all">Alle</button>` +
    PLATFORMS.filter(([k]) => counts[k] || state.plats.has(k)).map(([k, label]) =>
      `<button class="chip sm ${state.plats.has(k) ? "on" : ""}" data-p="${k}">${label}<small>${counts[k] || 0}</small></button>`).join("");
  const shown = sorted(items.filter((i) => !i.hidden));
  const hidden = items.filter((i) => i.hidden);

  $("#chips").innerHTML = (state.pending ? `<button class="chip ${state.search === "pending" ? "on" : ""}" data-s="pending">Neu: ${esc(state.pending.query)}<small>${state.pending.hits.length}</small></button>` : "") + [`<button class="chip ${state.search === "all" ? "on" : ""}" data-s="all">Alle<small>${d.items.filter((i) => !i.hidden).length}</small></button>`]
    .concat(d.searches.map((s) => `<button class="chip ${state.search === s.id ? "on" : ""}" data-s="${s.id}">${esc(s.query)}${s.size ? " · " + esc(s.size) : ""}<small>${s.shown}</small></button>`)).join("");

  const s = d.searches.find((x) => x.id === state.search);
  $("#summary").innerHTML = state.plats.size ? "" : s ? summaryHtml(s) : (d.searches.length === 1 ? summaryHtml(d.searches[0]) : "");
  if (state.search === "pending" && state.pending) {
    const p = state.pending;
    const hits = p.hits.filter((h) => !state.plats.size || state.plats.has(platOf({ source: h.source, domain: h.domain, replica: false })));
    $("#banner").hidden = false;
    $("#banner").innerHTML = p.started
      ? `<i class="spin"></i><span><b>${hits.length} schnelle Treffer.</b> Die genaue Prüfung (gleiche Farbe, wirklich gleich) läuft – in ca. 3–5 Min. siehst du hier nur noch die passenden.</span>`
      : `<span><b>${hits.length} schnelle Treffer.</b> Die genaue Prüfung konnte nicht gestartet werden.</span>`;
    $("#summary").innerHTML = "";
    $("#grid").innerHTML = hits.map(instantCard).join("");
    $("#empty").hidden = hits.length > 0; $("#empty").textContent = "Keine schnellen Treffer – warte auf die genaue Prüfung.";
    $("#hiddenToggle").hidden = true; $("#hiddenGrid").hidden = true;
  } else {
  if (!state.pending || state.search !== "pending") $("#banner").hidden = !$("#banner").textContent.startsWith("Genaue Prüfung fertig");
  $("#grid").innerHTML = shown.map(cardHtml).join("");
  $("#empty").hidden = shown.length > 0;
  $("#empty").textContent = d.searches.length ? "Noch keine Funde, die wirklich gleich aussehen." : "Noch keine Suche. Leg im Tab „Suchen“ eine an.";
  $("#hiddenToggle").hidden = !hidden.length;
  $("#hiddenToggle").textContent = state.showHidden ? "Ausgeblendete wieder verstecken" : `${hidden.length} ausgeblendete Funde anzeigen (andere Farbe / sieht nicht gleich aus)`;
  $("#hiddenGrid").hidden = !state.showHidden;
  $("#hiddenGrid").innerHTML = state.showHidden ? hidden.map(cardHtml).join("") : "";
  }

  const favs = d.items.filter((i) => state.favs.has(i.id));
  $("#favGrid").innerHTML = favs.map(cardHtml).join("");
  $("#favEmpty").hidden = favs.length > 0;

  $("#searchList").innerHTML = d.searches.map((x) => `<div class="srow"><div><b>${esc(x.query)}</b>
    <span>${[x.size && "Größe " + x.size, x.max_price && "bis " + fmtPrice(x.max_price), x.color && "nur " + colorName(x.color), x.image_url && "mit Vorbildfoto"].filter(Boolean).map(esc).join(" · ") || "ohne Filter"}</span><br>
    <span>Zuletzt gesucht ${ago(x.last_run)}</span><br><button class="del" data-del="${esc(x.query)}">Suche löschen</button></div>
    <div class="n"><b>${x.shown}</b><span>passend</span></div></div>`).join("") || '<p class="empty">Noch keine gespeicherte Suche.</p>';
  $("#budget").textContent = d.serp ? `Google-Suchen diesen Monat: ${d.serp.used} von ${d.serp.budget} (kostenlos)` : "";
  $("#updated").textContent = `Aktualisiert ${ago(d.updated)} · ${shown.length} passende Funde` + (state.plats.size ? " (gefiltert)" : "");
  $("#sortBtn").textContent = "↕ " + { best: "Beste zuerst", cheap: "Günstigste zuerst", new: "Neueste zuerst" }[state.sort];
}

const colorName = (fam) => ({ schwarz: "Schwarz", weiss: "Weiß", grau: "Grau", blau: "Blau", navy: "Dunkelblau", rot: "Rot",
  gruen: "Grün", gelb: "Gelb", orange: "Orange", rosa: "Rosa", lila: "Lila", braun: "Braun", beige: "Beige" }[fam] || fam);

function summaryHtml(s) {
  const sm = s.summary;
  if (!sm) return "";
  const byId = Object.fromEntries(state.data.items.map((i) => [i.id, i]));
  return `<div class="summary"><h2>${esc(sm.headline)}</h2>${(sm.text || []).map((p) => `<p>${esc(p)}</p>`).join("")}
    <div class="picks">${(sm.picks || []).map((p) => { const it = byId[p.id]; return it ? `<button class="pick" data-id="${it.id}">${img(it.images[0])}
      <div><span class="tag">${esc(p.tag)}</span><b>${fmtPrice(it.price, it.currency)} · ${esc(it.source)}</b><span>${esc(p.why)}</span></div></button>` : ""; }).join("")}</div></div>`;
}

function openDetail(id) {
  const it = state.data.items.find((i) => i.id === id);
  if (!it) return;
  const bars = Object.entries(it.scores).filter(([k]) => SCORE_LABELS[k]).map(([k, v]) => `<div><div class="bar-l"><b>${SCORE_LABELS[k]}</b><span>${Math.round(v.value)}</span></div>
    <div class="bar"><i style="width:${v.value}%;background:var(--${v.value >= 70 ? "good" : v.value >= 45 ? "mid" : "bad"})"></i></div>
    <div class="bar-why">${esc(v.why)}</div></div>`).join("");
  const pills = [it.replica && '<span class="pill rep">Replika – kein Original</span>', it.color && `<span class="pill">Farbe: ${esc(it.color)}</span>`,
    it.size && `<span class="pill">Größe ${esc(it.size)}</span>`, it.condition && `<span class="pill">${esc(it.condition)}</span>`,
    it.available === true && '<span class="pill ok">Verfügbar</span>', it.available === false && '<span class="pill no">Ausverkauft</span>',
    it.hidden && `<span class="pill no">${esc(it.hidden)}</span>`].filter(Boolean).join("");
  $("#sheetBody").innerHTML = `<div class="gallery">${it.images.map((u) => img(u, it.title)).join("") || '<p class="empty">Kein Bild</p>'}</div>
    <div class="d-title">${esc(it.title)}</div>
    <div class="d-price">${fmtPrice(it.price, it.currency)} ${it.cost_eur ? `<small>· ca. ${fmtPrice(it.cost_eur)} bis zu dir</small>` : it.shipping ? `<small>+ ${fmtPrice(it.shipping)} Versand</small>` : ""}</div>
    <div class="pills">${pills}</div>
    ${it.variants?.length ? `<div class="hint">Passende Varianten: ${esc(it.variants.join(", "))}</div>` : ""}
    <div class="bars">${bars}</div>
    <div class="d-actions">
      <a class="btn-primary" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">Bei ${esc(it.source)} ansehen</a>
      ${it.litbuy ? `<a class="btn-ghost" href="${esc(it.litbuy)}" target="_blank" rel="noopener noreferrer">Bei LitBuy ansehen</a>` : ""}
      <button class="btn-ghost" data-fav="${it.id}">${state.favs.has(it.id) ? "Aus Favoriten entfernen" : "Zu Favoriten"}</button>
    </div>
    ${it.replica ? '<p class="note-rep">Replika: nur für dich selbst, nicht als Original weiterverkaufen. Die App kauft nichts – du entscheidest selbst.</p>' : ""}
    ${it.locations.length > 1 ? `<div class="locs"><b>Auch gefunden bei</b>${it.locations.map((l) => `<a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer"><span>${esc(l.domain)}</span><span>${fmtPrice(l.price, l.currency)}</span></a>`).join("")}</div>` : ""}`;
  $("#scrim").hidden = false; $("#sheet").hidden = false;
  void $("#sheet").offsetWidth;
  $("#scrim").classList.add("open"); $("#sheet").classList.add("open"); document.body.classList.add("locked");
}
function closeDetail() {
  $("#scrim").classList.remove("open"); $("#sheet").classList.remove("open"); document.body.classList.remove("locked");
  setTimeout(() => { if (!$("#sheet").classList.contains("open")) { $("#scrim").hidden = true; $("#sheet").hidden = true; } }, 340);
}

function toggleFav(id) {
  state.favs.has(id) ? state.favs.delete(id) : state.favs.add(id);
  localStorage.setItem(FAV_KEY, JSON.stringify([...state.favs]));
  render();
  if (!$("#sheet").hidden) openDetail(id);
}

document.addEventListener("click", (e) => {
  const f = e.target.closest("[data-fav]");
  if (f) { e.stopPropagation(); toggleFav(+f.dataset.fav); return; }
  const c = e.target.closest(".card, .pick");
  if (c) { openDetail(+c.dataset.id); return; }
  const dl = e.target.closest("[data-del]");
  if (dl) { deleteSearch(dl.dataset.del); return; }
  const pc = e.target.closest("[data-p]");
  if (pc) {
    const k = pc.dataset.p;
    if (k === "all") state.plats.clear(); else state.plats.has(k) ? state.plats.delete(k) : state.plats.add(k);
    localStorage.setItem(PLAT_KEY, JSON.stringify([...state.plats]));
    render(); return;
  }
  const ch = e.target.closest(".chip");
  if (ch) { state.search = ["all", "pending"].includes(ch.dataset.s) ? ch.dataset.s : +ch.dataset.s; state.showHidden = false; render(); scrollTo({ top: 0, behavior: "smooth" }); return; }
  const t = e.target.closest("[data-tab]");
  if (t) {
    state.tab = t.dataset.tab;
    document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("on", b === t));
    ["results", "favs", "searches"].forEach((k) => ($("#v-" + k).hidden = k !== state.tab));
    $("#title").textContent = { results: "Funde", favs: "Favoriten", searches: "Suchen" }[state.tab];
    $("#chips").hidden = state.tab !== "results"; $("#plats").hidden = state.tab !== "results"; $("#sortBtn").hidden = state.tab !== "results";
    scrollTo(0, 0);
  }
});
$("#sortBtn").onclick = () => { state.sort = { best: "cheap", cheap: "new", new: "best" }[state.sort]; render(); };
$("#hiddenToggle").onclick = () => { state.showHidden = !state.showHidden; render(); };
$("#scrim").onclick = closeDetail;
$("#sheetClose").onclick = closeDetail;
let y0 = null;
$("#sheet").addEventListener("touchstart", (e) => { y0 = $("#sheet").scrollTop <= 0 ? e.touches[0].clientY : null; }, { passive: true });
$("#sheet").addEventListener("touchend", (e) => { if (y0 != null && e.changedTouches[0].clientY - y0 > 90) closeDetail(); y0 = null; });
// ---------- Suchen direkt in der App ----------
let photoData = "";
function shrink(file) {  // Foto verkleinern (max. 1024 px), damit es schnell hochlädt
  return new Promise((ok, bad) => {
    const im = new Image();
    im.onload = () => {
      const k = Math.min(1, 1024 / Math.max(im.width, im.height));
      const c = document.createElement("canvas");
      c.width = Math.round(im.width * k); c.height = Math.round(im.height * k);
      c.getContext("2d").drawImage(im, 0, 0, c.width, c.height);
      ok(c.toDataURL("image/jpeg", 0.85)); URL.revokeObjectURL(im.src);
    };
    im.onerror = bad;
    im.src = URL.createObjectURL(file);
  });
}
$("#fPhoto").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  photoData = await shrink(f);
  $("#photoPrev").src = photoData; $("#photoPrev").hidden = false; $("#photoX").hidden = false;
  document.querySelector(".photo").classList.add("has");
};
$("#photoX").onclick = (e) => {
  e.preventDefault(); photoData = ""; $("#fPhoto").value = "";
  $("#photoPrev").hidden = true; $("#photoX").hidden = true; document.querySelector(".photo").classList.remove("has");
};

$("#searchForm").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("#fQuery").value.trim();
  if (!query && !photoData) { $("#fMsg").textContent = "Bitte einen Suchbegriff eingeben oder ein Foto wählen."; return; }
  $("#fGo").disabled = true; $("#fGo").textContent = "Suche läuft …";
  $("#fMsg").textContent = "Dauert ca. 10 Sekunden.";
  try {
    const r = await fetch(API + "/search", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, size: $("#fSize").value, max_price: $("#fMax").value, image: photoData || undefined }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "Fehler");
    const pend = { query: j.query, hits: j.hits, started: j.started, at: Date.now() / 1000, image: photoData ? j.image : "" };
    localStorage.setItem(PENDING_KEY, JSON.stringify(pend));
    state.pending = pend; state.search = "pending"; state.plats.clear();
    $("#fQuery").value = ""; $("#photoX").click();
    document.querySelector('[data-tab="results"]').click();
    render(); pollLater();
  } catch (err) {
    $("#fMsg").textContent = "Hat nicht geklappt: " + err.message;
  } finally {
    $("#fGo").disabled = false; $("#fGo").textContent = "Suchen";
  }
};

function instantCard(h) {
  return `<a class="card" href="${esc(h.url)}" target="_blank" rel="noopener noreferrer">
    <div class="ph">${img(h.image, h.title)}<div class="badges"><span class="badge">${h.via === "Lens" ? "FOTO-TREFFER" : "SCHNELL"}</span></div></div>
    <div class="meta"><div class="price">${fmtPrice(h.price, h.currency)}</div><div class="t">${esc(h.title)}</div>
      <div class="src">${h.color ? `<i class="dot" style="background:${COLOR_HEX[colorName(h.color)] || "#555"}"></i>` : ""}${esc(h.source)}</div></div></a>`;
}

// Warten auf die genaue Prüfung: data.json neu laden, bis die Suche dort mit neuem Stand auftaucht
let pollTimer = null;
function pollLater() { clearTimeout(pollTimer); if (state.pending) pollTimer = setTimeout(checkPending, 30000); }
async function checkPending() {
  const p = state.pending;
  if (!p) return;
  try {
    const d = await (await fetch("data.json?t=" + Date.now(), { cache: "no-store" })).json();
    const s = d.searches.find((x) => x.query.toLowerCase() === p.query.toLowerCase() && (x.last_run || 0) > p.at - 60);
    state.data = d;
    if (s) {
      state.pending = null; localStorage.removeItem(PENDING_KEY);
      state.search = s.id; render();
      $("#banner").hidden = false; $("#banner").innerHTML = `Genaue Prüfung fertig: ${s.shown} Funde sehen wirklich gleich aus.`;
      setTimeout(() => ($("#banner").hidden = true), 8000);
      return;
    }
    if (Date.now() / 1000 - p.at > 20 * 60) { $("#banner").innerHTML = "Die genaue Prüfung dauert ungewöhnlich lange. Die schnellen Treffer bleiben hier stehen."; return; }
  } catch {}
  render(); pollLater();
}

async function deleteSearch(q) {
  if (!confirm(`Suche „${q}“ löschen?`)) return;
  try {
    const r = await fetch(API + "/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: q }) });
    alert(r.ok ? "Wird gelöscht – beim nächsten Update in ein paar Minuten ist sie weg." : "Löschen hat nicht geklappt.");
  } catch { alert("Keine Verbindung."); }
}

fetch("data.json", { cache: "no-store" }).then((r) => r.json()).then((d) => {
  state.data = d;
  if (state.pending) { state.search = "pending"; render(); checkPending(); return; }
  if (d.searches.length === 1) state.search = d.searches[0].id;
  render();
}).catch(() => { $("#updated").textContent = "Noch keine Daten – der erste Suchlauf bei GitHub läuft noch."; });

if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
