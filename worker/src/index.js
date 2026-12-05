// Vintage Finder – Such-Helfer für die Handy-App (Cloudflare Worker).
//
// POST /search  {query, size, max_price, image (data-URL, optional)}
//   1. Sofort-Ergebnisse (ca. 10 s) über Google (SerpApi): Lens (mit Foto), Google Bilder auf Vinted/Kleinanzeigen/Depop/Grailed, Shopping
//   2. startet die genaue Prüfung auf GitHub (gleiche Farbe, sieht wirklich gleich aus) – Ergebnis nach ca. 3–5 Min. in der App
// POST /delete  {query}         gespeicherte Suche löschen
// GET  /status                   läuft gerade eine genaue Prüfung?
// GET  /img/<id>                 hochgeladenes Vorbildfoto (öffentlicher Link, den Google Lens braucht)
//
// Regeln: liest nur öffentliche Suchergebnisse, kauft nichts, schreibt niemandem, loggt sich nirgends ein.
// Schlüssel nur als Cloudflare-Secrets (SERPAPI_KEY, GH_TOKEN), nie im Code.

const COLORS = {
  schwarz: "schwarz black noir nero", weiss: "weiß weiss white blanc creme cream ecru", grau: "grau grey gray gris anthrazit charcoal meliert heather",
  blau: "blau blue bleu hellblau lightblue royal", navy: "navy dunkelblau marine", rot: "rot red rouge weinrot bordeaux burgundy maroon",
  gruen: "grün gruen green olive oliv khaki mint", gelb: "gelb yellow mustard senf", orange: "orange", rosa: "rosa pink rose",
  lila: "lila purple violett lavender flieder", braun: "braun brown camel mocha", beige: "beige sand taupe tan oatmeal",
};
const NEAR = new Set(["blau|navy", "navy|blau", "beige|braun", "braun|beige", "beige|weiss", "weiss|beige"]);
const WORD = {};
for (const [fam, ws] of Object.entries(COLORS)) for (const w of ws.split(" ")) WORD[w] = fam;

function colorOf(text) {
  const fams = new Set();
  for (const w of (text || "").toLowerCase().match(/[a-zäöüß]+/g) || []) {
    const f = WORD[w] || Object.entries(WORD).find(([k]) => k.length >= 4 && ((w.length > k.length + 2 && w.endsWith(k)) || (w.length <= k.length + 3 && w.startsWith(k) && /^(e|er|es|en|em)$/.test(w.slice(k.length)))))?.[1];
    if (f) fams.add(f);
  }
  return fams.size === 1 ? [...fams][0] : null;
}
const sameColor = (a, b) => a === b || NEAR.has(`${a}|${b}`);

function cors(req, env) {
  const o = req.headers.get("Origin") || "";
  const ok = env.ALLOWED_ORIGINS.split(",").includes(o);
  return { "Access-Control-Allow-Origin": ok ? o : env.ALLOWED_ORIGINS.split(",")[0], "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type", "Vary": "Origin" };
}
const json = (data, status, h) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json", ...h } });

async function serp(env, params) {
  const u = new URL("https://serpapi.com/search.json");
  for (const [k, v] of Object.entries({ ...params, api_key: env.SERPAPI_KEY })) u.searchParams.set(k, v);
  const r = await fetch(u, { cf: { cacheTtl: 0 } });
  if (!r.ok) throw new Error(`Google-Suche: Fehler ${r.status}`);
  return r.json();
}

function domainOf(url) { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; } }
function platformLabel(d) {
  if (/vinted\./.test(d)) return "Vinted";
  if (/kleinanzeigen\./.test(d)) return "Kleinanzeigen";
  if (/depop\./.test(d)) return "Depop";
  if (/grailed\./.test(d)) return "Grailed";
  if (/ebay\./.test(d)) return "eBay";
  return d || "Shop";
}
const SITES = ["vinted.de", "vinted.fr", "vinted.it", "vinted.nl", "kleinanzeigen.de", "depop.com", "grailed.com"];

async function instant(env, query, imgUrl) {
  const jobs = [];
  if (imgUrl) jobs.push(serp(env, { engine: "google_lens", url: imgUrl, hl: "de", country: "de" }).then((j) => ({ lens: j })));
  if (query) {
    const q = `${query} (${SITES.map((s) => "site:" + s).join(" OR ")})`;
    jobs.push(serp(env, { engine: "google_images", q, gl: "de", hl: "de" }).then((j) => ({ images: j })));
    jobs.push(serp(env, { engine: "google_shopping", q: query, gl: "de", hl: "de" }).then((j) => ({ shopping: j })));
  }
  const res = await Promise.allSettled(jobs);
  const hits = [];
  let lensName = "";
  for (const r of res) {
    if (r.status !== "fulfilled") continue;
    const v = r.value;
    if (v.lens) {
      lensName = v.lens.knowledge_graph?.[0]?.title || "";
      for (const m of v.lens.visual_matches || []) {
        hits.push({ title: m.title, url: m.link, image: m.thumbnail || m.image, price: m.price?.extracted_value ?? null,
          currency: { "€": "EUR", "$": "USD", "£": "GBP" }[m.price?.currency] || "EUR", via: "Lens" });
      }
    }
    if (v.images) for (const m of v.images.images_results || []) {
      if (!SITES.some((s) => domainOf(m.link).endsWith(s))) continue;
      hits.push({ title: m.title, url: m.link, image: m.thumbnail || m.original, price: null, currency: "EUR", via: "Bilder" });
    }
    if (v.shopping) for (const m of v.shopping.shopping_results || []) {
      hits.push({ title: m.title, url: m.product_link || m.link, image: m.thumbnail, price: m.extracted_price ?? null,
        currency: "EUR", via: "Shopping", shop: m.source });
    }
  }
  return { hits, lensName, errors: res.filter((r) => r.status === "rejected").map((r) => String(r.reason?.message || r.reason)) };
}

function filterHits(hits, query, maxPrice) {
  const target = colorOf(query);
  const words = (query || "").toLowerCase().match(/[a-zäöüß0-9]+/g)?.filter((w) => w.length > 2 && !WORD[w]) || [];
  const seen = new Set();
  const out = [];
  for (const h of hits) {
    const tk = (h.title || "").toLowerCase().replace(/\s+/g, " ").trim();
    if (!h.url || seen.has(h.url) || (tk && seen.has(tk))) continue;
    seen.add(h.url); if (tk) seen.add(tk);
    const t = (h.title || "").toLowerCase();
    const c = colorOf(h.title);
    if (target && c && !sameColor(c, target)) continue;                       // andere Farbe laut Titel -> weg
    if (maxPrice && h.price != null && h.price > maxPrice) continue;
    const hit = words.filter((w) => t.includes(w)).length;
    if (h.via !== "Lens" && words.length && hit < Math.max(1, Math.round(words.length * 0.6))) continue; // Titel muss passen (Lens: Bild passt schon)
    const d = domainOf(h.url);
    out.push({ ...h, domain: d, source: h.shop && h.via === "Shopping" ? h.shop : platformLabel(d), color: c,
      score: (h.via === "Lens" ? 30 : 0) + (words.length ? Math.round(hit / words.length * 60) : 40) + (c && target && sameColor(c, target) ? 10 : 0) });
  }
  out.sort((a, b) => b.score - a.score);
  return out.slice(0, 40);
}

async function dispatch(env, inputs) {
  const r = await fetch(`https://api.github.com/repos/${env.REPO}/actions/workflows/search.yml/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "vintage-finder-app",
      "Content-Type": "application/json" },
    body: JSON.stringify({ ref: "main", inputs }),
  });
  return r.status === 204;
}

async function serpLeft(env) {
  try {
    const r = await fetch(`https://serpapi.com/account.json?api_key=${env.SERPAPI_KEY}`); // kostet keine Suche
    const j = await r.json();
    return j.total_searches_left ?? j.plan_searches_left ?? null;
  } catch { return null; }
}

export default {
  async fetch(req, env) {
    const h = cors(req, env);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: h });
    const url = new URL(req.url);
    try {
      if (req.method === "GET" && url.pathname.startsWith("/img/")) {
        const id = url.pathname.slice(5).replace(/[^a-z0-9]/gi, "");
        const buf = await env.VF_KV.get("img:" + id, "arrayBuffer");
        if (!buf) return new Response("nicht gefunden", { status: 404 });
        return new Response(buf, { headers: { "Content-Type": "image/jpeg", "Cache-Control": "public, max-age=86400" } });
      }
      if (req.method === "GET" && url.pathname === "/status") {
        const r = await fetch(`https://api.github.com/repos/${env.REPO}/actions/workflows/search.yml/runs?per_page=1`, {
          headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "vintage-finder-app" } });
        const run = (await r.json()).workflow_runs?.[0];
        return json({ status: run?.status, conclusion: run?.conclusion, started: run?.created_at, left: await serpLeft(env) }, 200, h);
      }
      if (req.method === "POST" && url.pathname === "/delete") {
        const b = await req.json();
        const ok = await dispatch(env, { aktion: "loeschen", suchbegriff: String(b.query || "").slice(0, 120) });
        return json({ ok }, ok ? 200 : 502, h);
      }
      if (req.method === "POST" && url.pathname === "/search") {
        const b = await req.json();
        let query = String(b.query || "").trim().slice(0, 120);
        const size = String(b.size || "").trim().toUpperCase().slice(0, 6);
        const maxPrice = parseFloat(String(b.max_price || "").replace(",", ".")) || null;
        if (!query && !b.image) return json({ error: "Bitte Suchbegriff oder Foto angeben." }, 400, h);

        // Tageslimit (schützt das Gratis-Kontingent vor Missbrauch, die Seite ist öffentlich)
        const day = new Date().toISOString().slice(0, 10);
        const n = parseInt((await env.VF_KV.get("count:" + day)) || "0", 10);
        if (n >= parseInt(env.DAILY_LIMIT, 10)) return json({ error: "Tageslimit erreicht – morgen geht's weiter." }, 429, h);
        const left = await serpLeft(env);
        if (left !== null && left < 12) return json({ error: `Nur noch ${left} Google-Suchen diesen Monat übrig – neue Suchen pausiert bis Monatsanfang.` }, 429, h);
        await env.VF_KV.put("count:" + day, String(n + 1), { expirationTtl: 172800 });

        let imgUrl = "";
        if (b.image) {
          const m = String(b.image).match(/^data:image\/(jpeg|jpg|png|webp);base64,(.+)$/);
          if (!m) return json({ error: "Foto-Format nicht erkannt." }, 400, h);
          const bytes = Uint8Array.from(atob(m[2]), (c) => c.charCodeAt(0));
          if (bytes.length > 3_000_000) return json({ error: "Foto zu groß." }, 413, h);
          const id = crypto.randomUUID().replace(/-/g, "");
          await env.VF_KV.put("img:" + id, bytes, { expirationTtl: 60 * 86400 });
          imgUrl = `${url.origin}/img/${id}`;
        }
        const r = await instant(env, query, imgUrl);
        if (!query) query = (r.lensName || r.hits[0]?.title || "Foto-Suche").split(/\s+/).slice(0, 6).join(" ");
        const hits = filterHits(r.hits, query, maxPrice);
        const started = await dispatch(env, { aktion: "suchen", suchbegriff: query, groesse: size,
          max_preis: maxPrice ? String(maxPrice) : "", bild_link: imgUrl });
        return json({ query, hits, started, image: imgUrl, errors: r.errors, raw: r.hits.length }, 200, h);
      }
      return json({ error: "unbekannt" }, 404, h);
    } catch (e) {
      return json({ error: String(e.message || e) }, 500, h);
    }
  },
};
