"""Suchablauf: Erweitern → Quellen parallel → Anreichern → Bilder → CLIP → Dubletten → Scores → Push."""
import asyncio
import json
import logging
import re
import time
from pathlib import Path

import httpx

from . import ai, authenticity, china, color, db, images, notify, ratelimit, scoring, shoptrust
from . import config
from .config import ROOT, USER_AGENT
from .sources import PLATFORM_DOMAINS, REGISTRY, Ctx, Hit
from .sources.base import norm_currency

NO_SHOPCHECK = PLATFORM_DOMAINS + china.REPLICA_DOMAINS

log = logging.getLogger("pipeline")
RUNS: dict[int, dict] = {}   # Fortschritt für das Dashboard


IMAGE_URLS: dict[int, str] = {}  # öffentliche Bild-Links von Vorbildfotos (z. B. aus GitHub-Formular) – für Google Lens


def _log(sid, msg):
    RUNS.setdefault(sid, {"log": []})["log"].append(f"{time.strftime('%H:%M:%S')}  {msg}")
    log.info("[%s] %s", sid, msg)


def resolve_image(image: str | None) -> Path | None:
    if not image:
        return None
    p = (ROOT / image).resolve()
    return p if p.exists() and ROOT in p.parents else None


def source_enabled(name) -> bool:
    return bool(ratelimit.state(name)["enabled"])


# ---------- Anreichern unbekannter Shops (nur wenn robots.txt es erlaubt) ----------
_LD = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
_OG = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I)


def _walk_products(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk_products(n)
    elif isinstance(node, dict):
        t = node.get("@type")
        if t == "Product" or (isinstance(t, list) and "Product" in t):
            yield node
        for v in node.values():
            if isinstance(v, (dict, list)):
                yield from _walk_products(v)


async def enrich(client, hit: Hit):
    if any(p in hit.domain for p in PLATFORM_DOMAINS):
        return
    if not await ratelimit.robots_allowed(client, hit.url):
        hit.extra["robots"] = "robots.txt verbietet Abruf – nur Google-Daten"
        return
    await ratelimit.wait_turn("shop:" + hit.domain, 3)
    try:
        r = await client.get(hit.url, timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    except Exception:
        return
    if r.status_code != 200:
        return
    html = r.text[:600_000]
    imgs = []
    for block in _LD.findall(html):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        for prod in _walk_products(data):
            im = prod.get("image")
            imgs += [im] if isinstance(im, str) else [i if isinstance(i, str) else (i or {}).get("url") for i in (im or [])]
            offers = prod.get("offers") or {}
            offers = offers[0] if isinstance(offers, list) and offers else offers
            if isinstance(offers, dict) and hit.price is None and offers.get("price"):
                try:
                    hit.price = float(str(offers["price"]).replace(",", "."))
                    hit.currency = norm_currency(offers.get("priceCurrency", hit.currency))
                except ValueError:
                    pass
            if isinstance(offers, dict) and offers.get("availability"):
                hit.extra["availability"] = str(offers["availability"]).rsplit("/", 1)[-1]
    imgs += _OG.findall(html)[:1]
    imgs = [i for i in imgs if i and i.startswith("http")]
    if imgs:
        hit.images = list(dict.fromkeys(imgs + hit.images))[:10]
    hit.extra["enriched"] = True


# ---------- Hauptablauf ----------
async def run_search(sid: int):
    if RUNS.get(sid, {}).get("state") == "running":
        return
    RUNS[sid] = {"state": "running", "log": [], "started": time.time()}
    try:
        await _run(sid)
        RUNS[sid]["state"] = "done"
    except Exception as e:
        log.exception("Suche %s fehlgeschlagen", sid)
        _log(sid, f"FEHLER: {e}")
        RUNS[sid]["state"] = "error"


async def _run(sid: int):
    with db.conn() as c:
        s = dict(c.execute("SELECT * FROM searches WHERE id=?", (sid,)).fetchone())
    ctx = Ctx(max_price=s["max_price"], size=(s["size"] or "").upper(), country=(s["country"] or "de").lower())
    ref = resolve_image(s["image"])
    settings = db.all_settings()
    max_q = int(settings.get("max_queries_per_source", 3))

    _log(sid, f"Suche: „{s['query']}“" + (f" + Bild {ref.name}" if ref else ""))
    exp = await asyncio.to_thread(ai.expand, s["query"])
    queries = exp.variants[:max_q]
    if exp.typos:
        queries.append(exp.typos[0])
    _log(sid, "Varianten: " + " | ".join(queries))

    status: dict[str, dict] = {}
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
        async def run_source(src):
            ok, why = src.available()
            if not source_enabled(src.name):
                return []
            if not ok:
                status[src.name] = {"n": 0, "error": why}
                return []
            hits, errs = [], []
            if src.supports_image and ref:
                try:
                    hits += await src.search_image(client, ref, IMAGE_URLS.get(sid), ctx)
                except Exception as e:
                    errs.append(str(e))
            if src.supports_text:
                for q in queries:
                    try:
                        hits += await src.search_text(client, q, ctx)
                    except ratelimit.SourceBlocked as e:
                        errs.append(str(e))
                        break
                    except Exception as e:
                        errs.append(str(e))
            if errs and not hits:
                ratelimit.mark_error(src.name, errs[0])
            elif hits:
                ratelimit.mark_ok(src.name)
            status[src.name] = {"n": len(hits), "error": errs[0] if errs else None}
            _log(sid, f"{src.label}: {len(hits)} Treffer" + (f" ({errs[0][:120]})" if errs else ""))
            return hits

        results = await asyncio.gather(*(run_source(s_) for s_ in REGISTRY.values()))
        hits = _filter([h for r in results for h in r], ctx)
        _log(sid, f"{len(hits)} Treffer nach Filter/URL-Dubletten")

        to_enrich = [h for h in hits if h.extra.get("needs_enrich")][:20]
        if to_enrich:
            await asyncio.gather(*(enrich(client, h) for h in to_enrich))

        sem = asyncio.Semaphore(12)

        async def grab(h):
            async with sem:
                return await images.fetch_many(client, h.images, limit=8)
        got = await asyncio.gather(*(grab(h) for h in hits))

    # CLIP (CPU, im Thread)
    mains = [g[0][1] if g else None for g in got]
    idx = [i for i, p in enumerate(mains) if p]
    vecs = await asyncio.to_thread(images.embed_images, [mains[i] for i in idx])
    vec_of = {i: v for i, v in zip(idx, vecs)}
    ref_vec = (await asyncio.to_thread(images.embed_images, [ref]))[0] if ref else None
    text_vec = await asyncio.to_thread(images.embed_text, f"a photo of a {s['query']}")

    # Farbe: Zielfarbe aus Suchwort/Vorbildfoto, dann jeden Treffer prüfen (strenger Filter, siehe strict.py)
    tgt, tgt_src = await asyncio.to_thread(color.target, s["query"], ref_vec, ref)
    if tgt:
        _log(sid, f"Zielfarbe: {color.label(tgt)} (aus {tgt_src}) – andere Farben werden ausgeblendet")
    for i, h in enumerate(hits):
        variants = [st.get("label", "") for st in h.extra.get("styles", [])] or None
        h.extra["color"] = await asyncio.to_thread(color.check, tgt, h.title, vec_of.get(i), mains[i], s["query"], variants)
    if images.CLIP_ERROR:
        _log(sid, images.CLIP_ERROR)

    new_ids = []
    for i, h in enumerate(hits):
        local = [images.local_url(p) for _, p in got[i]]
        dh = images.dhash(mains[i]) if mains[i] else ""
        nid = _merge(sid, h, local, dh, vec_of.get(i))
        if nid:
            new_ids.append(nid)

    await check_shops(sid, settings)
    rescore(sid, ref_vec, text_vec, s["query"])
    n_auth = await auto_authenticity(sid, new_ids, settings)
    if n_auth:
        _log(sid, f"Echtheit per KI geprüft: {n_auth} Artikel")
        rescore(sid, compute_match=False)
    with db.conn() as c:
        c.execute("UPDATE searches SET last_run=?, last_status=? WHERE id=?",
                  (time.time(), json.dumps(status), sid))
    _log(sid, f"Fertig: {len(new_ids)} neue Artikel")
    await notify.new_top_hits(sid, new_ids, s)


async def check_shops(sid, settings, force_domain: str | None = None):
    """Prüft neue Shops (nicht Plattformen, nicht Replika-Quellen), begrenzt pro Lauf."""
    with db.conn() as c:
        doms = [r["domain"] for r in c.execute("SELECT DISTINCT domain FROM items WHERE search_id=? AND replica=0", (sid,))]
    todo = [d for d in doms if d and not any(p in d for p in NO_SHOPCHECK) and not shoptrust.fresh(d)]
    if force_domain:
        todo = [force_domain]
    todo = todo[: int(settings.get("shop_checks_per_run", 5))] if not force_domain else todo
    if not todo:
        return 0
    _log(sid, f"Shop-Prüfung: {', '.join(todo)}")
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}) as client:
        for d in todo:
            try:
                await shoptrust.check(client, d)
            except Exception as e:
                log.warning("Shop-Check %s fehlgeschlagen: %s", d, e)
    return len(todo)


async def auto_authenticity(sid, new_ids, settings) -> int:
    n = int(settings.get("auth_checks_per_run", 0) or 0)
    if not n or not new_ids:
        return 0
    from . import config
    if not config.ANTHROPIC_API_KEY:
        return 0
    min_match = float(settings.get("auth_min_match", 60))
    with db.conn() as c:
        rows = [db.row_to_item(r) for r in c.execute(
            "SELECT * FROM items WHERE id IN (%s) AND replica=0 ORDER BY total DESC" % ",".join("?" * len(new_ids)), new_ids)]
    cand = [it for it in rows if ((it["scores"].get("match") or {}).get("value") or 0) >= min_match
            and "details" not in (it["scores"].get("authenticity") or {})][:n]
    for it in cand:
        await asyncio.to_thread(authenticity.check_and_store, it["id"])
    return len(cand)


def _filter(hits: list[Hit], ctx: Ctx) -> list[Hit]:
    seen, out = set(), []
    for h in hits:
        if not h.url or not h.title:
            continue
        key = re.sub(r"[?#].*$", "", h.url) if "ebay." not in h.url else h.url.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        if ctx.max_price:
            p = scoring.total_eur({"price": h.price, "currency": h.currency, "shipping": h.shipping})
            if p is not None and p > ctx.max_price * 1.15:
                continue
        if ctx.size and h.size and h.size != ctx.size:
            continue
        if china.is_replica_domain(h.domain) or h.replica:
            h.replica = True
            sup = china.parse_supplier(h.url)
            h.extra.update({"label": china.REPLICA_LABEL, "supplier": sup})
            if h.currency == "CNY":
                h.extra["price_cny"] = h.price
        out.append(h)
    return out


def _merge(sid, h: Hit, local_imgs, dh, vec) -> int | None:
    """Gleicher Link oder (fast) gleiches Bild = ein Artikel mit mehreren Fundorten. Gibt neue ID zurück."""
    now = time.time()
    url = h.url.split("?")[0] if "ebay." in h.url else h.url
    with db.conn() as c:
        row = c.execute("SELECT i.* FROM locations l JOIN items i ON i.id=l.item_id WHERE l.url=? AND i.search_id=?",
                        (url, sid)).fetchone()
        if not row and dh:
            for r in c.execute("SELECT id, dhash FROM items WHERE search_id=? AND dhash!=''", (sid,)):
                if images.hamming(dh, r["dhash"]) <= 5:
                    row = c.execute("SELECT * FROM items WHERE id=?", (r["id"],)).fetchone()
                    break
        if row:
            iid = row["id"]
            imgs = json.loads(row["images"] or "[]")
            merged = list(dict.fromkeys(imgs + local_imgs))[:16]
            upd = {"last_seen": now, "images": json.dumps(merged)}
            if h.extra:  # z. B. neue Farbprüfung / Verfügbarkeit übernehmen
                upd["extra"] = json.dumps({**json.loads(row["extra"] or "{}"), **h.extra})
            if h.price is not None and row["url"] == url and row["price"] != h.price:
                upd["price"] = h.price
            if not row["clip"] and vec is not None:
                upd["clip"] = images.to_blob(vec)
            c.execute("UPDATE items SET " + ",".join(f"{k}=?" for k in upd) + " WHERE id=?", (*upd.values(), iid))
            existed = c.execute("SELECT price FROM locations WHERE url=?", (url,)).fetchone()
            if not existed:
                c.execute("INSERT OR IGNORE INTO locations(item_id,source,domain,url,price,currency,seen) VALUES(?,?,?,?,?,?,?)",
                          (iid, h.source, h.domain, url, h.price, h.currency, now))
            elif h.price is not None and existed["price"] != h.price:
                c.execute("UPDATE locations SET price=?, seen=? WHERE url=?", (h.price, now, url))
                c.execute("INSERT INTO price_history VALUES(?,?,?,?,?)", (iid, h.price, h.currency, h.source, now))
            return None
        cur = c.execute(
            """INSERT INTO items(search_id,title,price,currency,shipping,url,source,domain,size,condition_text,
               seller,images,remote_images,dhash,clip,scores,first_seen,last_seen,is_new,replica,extra)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
            (sid, h.title, h.price, h.currency, h.shipping, url, h.source, h.domain, h.size, h.condition,
             json.dumps(h.seller), json.dumps(local_imgs), json.dumps(h.images[:16]), dh, images.to_blob(vec),
             "{}", now, now, int(h.replica), json.dumps(h.extra)))
        iid = cur.lastrowid
        c.execute("INSERT OR IGNORE INTO locations(item_id,source,domain,url,price,currency,seen) VALUES(?,?,?,?,?,?,?)",
                  (iid, h.source, h.domain, url, h.price, h.currency, now))
        if h.price is not None:
            c.execute("INSERT INTO price_history VALUES(?,?,?,?,?)", (iid, h.price, h.currency, h.source, now))
        return iid


def rescore(sid, ref_vec=None, text_vec=None, query=None, compute_match=True):
    weights = db.get_setting("weights")
    with db.conn() as c:
        rows = c.execute("SELECT * FROM items WHERE search_id=?", (sid,)).fetchall()
        if query is None:
            query = c.execute("SELECT query FROM searches WHERE id=?", (sid,)).fetchone()["query"]
    items_ = [(db.row_to_item(r), images.from_blob(r["clip"])) for r in rows]
    peers = [scoring.total_eur(it) for it, _ in items_ if not it["replica"]]
    rep_peers = [(it["extra"].get("cost") or {}).get("total_eur") for it, _ in items_ if it["replica"]]
    import statistics
    med = statistics.median([p for p in peers if p]) if len([p for p in peers if p]) >= 4 else None
    with db.conn() as c:
        loc_doms = {}
        for l in c.execute("SELECT item_id, domain FROM locations"):
            loc_doms.setdefault(l["item_id"], set()).add(l["domain"])
    for it, vec in items_:
        old = it.get("scores") or {}
        sc = {}
        if compute_match:
            v, why = scoring.match(vec, ref_vec, text_vec, query, it["title"])
        else:  # Neuberechnung nur der Gewichte: alten Match behalten
            v, why = (old.get("match") or {}).get("value"), (old.get("match") or {}).get("why", "")
        sc["match"] = {"value": v, "why": why}
        sc["seller"] = dict(zip(("value", "why"), scoring.seller(it)))
        sc["condition"] = dict(zip(("value", "why"), scoring.condition(it)))
        extra_upd = None
        if it["replica"]:
            ex = it["extra"]
            fx = float(db.get_setting("china")["fx_cny_eur"])
            if ex.get("price_cny") is not None:
                cny = ex["price_cny"]
            elif it["price"] is not None and it["currency"] == "CNY":
                cny = it["price"]
            elif it["price"] is not None and it["currency"] == "EUR":  # z. B. Doppelfit zeigt Euro
                cny = round(it["price"] / fx, 2)
            else:
                cny = None
            cost = china.costs(cny)
            ex.update({"label": china.REPLICA_LABEL, "cost": cost, "agent_links": china.agent_links(ex.get("supplier"))})
            extra_upd = ex
            sc["authenticity"] = {"value": 0, "why": "Replika – kein Original (fest)"}
            sc["quality"] = dict(zip(("value", "why"), china.quality(it, sc["match"]["value"])))
            dp = cost.get("total_eur") if cost else None
            sc["deal"] = dict(zip(("value", "why"), scoring.deal({"price": dp, "currency": "EUR"}, [p for p in rep_peers if p])))
            sc["shop"] = {"value": None, "light": "grau", "why": "Replika-Supplier – kein Shop-Check"}
            w = {**weights, "quality": weights.get("authenticity", 20)}
            w.pop("authenticity", None)
            w.pop("shop", None)
            tot = scoring.total(sc, w)
        else:
            sc["deal"] = dict(zip(("value", "why"), scoring.deal(it, [p for p in peers if p is not None])))
            sc["authenticity"] = old.get("authenticity") or {"value": None, "why": "noch nicht geprüft", "uncertain": True}
            if any(p in (it["domain"] or "") for p in PLATFORM_DOMAINS):
                sc["shop"] = {"value": None, "light": "plattform", "why": "große Plattform – Verkäufer-Score zählt"}
            else:
                it["_eur"] = scoring.total_eur(it)
                doms = loc_doms.get(it["id"], set())
                sc["shop"] = shoptrust.score(shoptrust.get(it["domain"]), it, med, max(0, len(doms) - 1))
            tot = scoring.total(sc, weights)
        with db.conn() as c:
            if extra_upd is not None:
                c.execute("UPDATE items SET scores=?, total=?, extra=? WHERE id=?", (json.dumps(sc), tot, json.dumps(extra_upd), it["id"]))
            else:
                c.execute("UPDATE items SET scores=?, total=? WHERE id=?", (json.dumps(sc), tot, it["id"]))


async def rescore_full(sid):
    """Neu bewerten inkl. Match (Referenzbild + Suchtext neu einbetten)."""
    with db.conn() as c:
        s = dict(c.execute("SELECT * FROM searches WHERE id=?", (sid,)).fetchone())
    ref = resolve_image(s["image"])
    ref_vec = (await asyncio.to_thread(images.embed_images, [ref]))[0] if ref else None
    text_vec = await asyncio.to_thread(images.embed_text, f"a photo of a {s['query']}")
    rescore(sid, ref_vec, text_vec, s["query"])


def rescore_all_weights():
    with db.conn() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM searches")]
    for sid in ids:
        rescore(sid, compute_match=False)
