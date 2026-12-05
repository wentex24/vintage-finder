"""FastAPI-Server: REST-API + Auslieferung des Dashboards (PWA)."""
import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import authenticity, china, config, db, images, notify, pipeline, ratelimit, scheduler, shoptrust, strict
from .config import IMG_DIR, REF_DIR, ROOT, STATIC, UPLOAD_DIR, key_status
from .sources import REGISTRY

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
_tasks: set = set()


def _bg(coro):
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


@asynccontextmanager
async def lifespan(app):
    db.init()
    for s in REGISTRY.values():  # Standard an/aus beim ersten Start
        with db.conn() as c:
            c.execute("INSERT OR IGNORE INTO source_state(name, enabled) VALUES(?,?)", (s.name, int(s.default_enabled)))
    _bg(scheduler.loop())
    yield


app = FastAPI(title="Vintage Finder", lifespan=lifespan)
app.mount("/img", StaticFiles(directory=IMG_DIR), name="img")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/sw.js")
def sw():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/file/{kind}/{name}")
def user_file(kind: str, name: str):
    base = {"ref": REF_DIR, "upload": UPLOAD_DIR}.get(kind)
    p = (base / name).resolve() if base else None
    if not p or base not in p.parents or not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


FAV_DIR = IMG_DIR.parent / "favicons"
FAV_DIR.mkdir(exist_ok=True)


@app.get("/favicon/{domain}")
async def favicon(domain: str):
    """Logo der Website (einmal geladen, dann lokal gecacht)."""
    import re
    import httpx
    if not re.fullmatch(r"[a-z0-9.-]{3,100}", domain.lower()):
        raise HTTPException(404)
    p = FAV_DIR / (domain.lower() + ".ico")
    miss = FAV_DIR / (domain.lower() + ".miss")
    if not p.exists() and not miss.exists():
        try:
            async with httpx.AsyncClient(follow_redirects=True) as c:
                r = await c.get(f"https://{domain}/favicon.ico", timeout=8)
            if r.status_code == 200 and len(r.content) > 50 and b"<html" not in r.content[:200].lower():
                p.write_bytes(r.content)
            else:
                miss.touch()
        except Exception:
            miss.touch()
    if p.exists():
        return FileResponse(p, media_type="image/x-icon", headers={"Cache-Control": "max-age=604800"})
    raise HTTPException(404)


# ---------- Status / Einstellungen ----------
@app.get("/api/status")
def status():
    srcs = []
    for s in REGISTRY.values():
        st = ratelimit.state(s.name)
        ok, why = s.available()
        srcs.append({"name": s.name, "label": s.label, "category": s.category, "note": s.note,
                     "enabled": bool(st["enabled"]), "available": ok, "reason": why,
                     "paused": bool(st["paused_until"] and st["paused_until"] > time.time()),
                     "last_error": st["last_error"], "last_ok": st["last_ok"], "requests": st["requests"],
                     "text": s.supports_text, "image": s.supports_image})
    return {"keys": key_status(), "sources": srcs, "settings": db.all_settings(),
            "clip_error": images.CLIP_ERROR}


class SourceUpd(BaseModel):
    enabled: bool | None = None
    unpause: bool = False


@app.post("/api/sources/{name}")
def upd_source(name: str, body: SourceUpd):
    if name not in REGISTRY:
        raise HTTPException(404)
    ratelimit.state(name)
    with db.conn() as c:
        if body.enabled is not None:
            c.execute("UPDATE source_state SET enabled=? WHERE name=?", (int(body.enabled), name))
        if body.unpause:
            c.execute("UPDATE source_state SET paused_until=0, last_error=NULL WHERE name=?", (name,))
    return {"ok": True}


@app.post("/api/settings")
def upd_settings(body: dict):
    for k in ("weights", "notify_threshold", "max_queries_per_source", "default_interval_min", "serp_monthly_budget",
              "auth_checks_per_run", "auth_min_match", "shop_checks_per_run", "china", "agent_templates"):
        if k in body:
            db.set_setting(k, body[k])
    if any(k in body for k in ("weights", "china", "agent_templates")):
        pipeline.rescore_all_weights()
    return db.all_settings()


@app.post("/api/notify/test")
async def notify_test():
    ok = await notify.send("Vintage Finder", "Test-Benachrichtigung – alles verbunden.")
    return {"ok": ok}


# ---------- Einrichtung (Schlüssel im Dashboard eintragen) ----------
def _local_only(request: Request):
    # Schlüssel nur vom PC selbst ändern lassen – nicht von anderen Geräten im WLAN.
    # Über Tailscale (Handy) kommen Anfragen scheinbar von 127.0.0.1, tragen aber Weiterleitungs-Header.
    forwarded = any(h in request.headers for h in ("x-forwarded-for", "tailscale-user-login", "forwarded"))
    if forwarded or (request.client.host if request.client else "") not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Schlüssel kann man nur direkt am PC eintragen.")


@app.post("/api/setup/keys")
def setup_keys(body: dict, request: Request):
    _local_only(request)
    config.save_keys({k: v for k, v in body.items() if k in config.EDITABLE})
    from .sources import ebay
    ebay._token.update(value="", exp=0.0)  # neuer eBay-Schlüssel -> neu anmelden
    return {"keys": key_status()}


@app.post("/api/setup/test/{service}")
async def setup_test(service: str):
    """Prüft, ob ein Schlüssel funktioniert – ohne Suchkontingent zu verbrauchen."""
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": config.USER_AGENT}) as client:
        try:
            if service == "serpapi":
                if not config.SERPAPI_KEY:
                    return {"ok": False, "msg": "Noch kein Schlüssel eingetragen."}
                r = await client.get("https://serpapi.com/account.json", params={"api_key": config.SERPAPI_KEY})
                j = r.json()
                if r.status_code != 200 or j.get("error"):
                    return {"ok": False, "msg": "Schlüssel wird nicht angenommen. Bitte noch einmal genau kopieren."}
                left = j.get("plan_searches_left", j.get("total_searches_left"))
                plan = j.get("plan_name") or "?"
                return {"ok": True, "msg": f"Funktioniert. Tarif: {plan}, noch {left} Suchen in diesem Monat."}
            if service == "ebay":
                if not (config.EBAY_CLIENT_ID and config.EBAY_CLIENT_SECRET):
                    return {"ok": False, "msg": "Es fehlen noch App ID und/oder Cert ID."}
                from .sources import ebay
                ebay._token.update(value="", exp=0.0)
                await REGISTRY["ebay"]._auth(client)
                return {"ok": True, "msg": "Funktioniert. eBay ist verbunden."}
            if service == "etsy":
                if not (config.ETSY_API_KEY and config.ETSY_SHARED_SECRET):
                    return {"ok": False, "msg": "Es fehlen noch Keystring und/oder Shared Secret."}
                r = await client.get("https://api.etsy.com/v3/application/openapi-ping",
                                     headers=REGISTRY["etsy_api"]._headers())
                if r.status_code == 200:
                    return {"ok": True, "msg": "Funktioniert. Etsy ist verbunden."}
                return {"ok": False, "msg": f"Etsy sagt Nein (HTTP {r.status_code}). Neue Apps müssen teils erst freigeschaltet werden."}
            if service == "ntfy":
                if not config.NTFY_TOPIC:
                    return {"ok": False, "msg": "Noch kein Name für die Benachrichtigungen eingetragen."}
                ok = await notify.send("Vintage Finder", "Test – wenn du das liest, klappt alles.")
                return {"ok": ok, "msg": "Test geschickt – schau aufs Handy." if ok else "Senden hat nicht geklappt."}
        except Exception as e:
            return {"ok": False, "msg": f"Hat nicht geklappt: {e}"}
    raise HTTPException(404)


@app.post("/api/setup/open-folder")
def open_folder(request: Request):
    _local_only(request)
    import os
    os.startfile(REF_DIR)  # öffnet den Ordner "referenzen" im Explorer
    return {"ok": True}


# ---------- Bilder ----------
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif", ".bmp"}


@app.get("/api/references")
def references():
    return [{"name": p.name, "path": f"referenzen/{p.name}", "url": f"/file/ref/{p.name}"}
            for p in sorted(REF_DIR.iterdir()) if p.suffix.lower() in IMG_EXT]


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "Bild zu groß")
    name = uuid.uuid4().hex[:12] + ".jpg"
    try:
        images.save_bytes(data, UPLOAD_DIR / name)
    except Exception:
        raise HTTPException(400, "Kein gültiges Bild")
    return {"path": f"data/uploads/{name}", "url": f"/file/upload/{name}"}


def image_url(path: str | None):
    if not path:
        return None
    if path.startswith("referenzen/"):
        return "/file/ref/" + path.split("/", 1)[1]
    if path.startswith("data/uploads/"):
        return "/file/upload/" + path.rsplit("/", 1)[1]
    return None


# ---------- Suchaufträge ----------
class SearchIn(BaseModel):
    query: str
    name: str = ""
    image: str | None = None
    size: str = ""
    max_price: float | None = None
    country: str = "de"
    interval_min: int = 60
    save: bool = False


def _search_out(r):
    d = dict(r)
    d["last_status"] = json.loads(d["last_status"]) if d.get("last_status") else {}
    d["image_url"] = image_url(d.get("image"))
    d["running"] = pipeline.RUNS.get(d["id"], {}).get("state") == "running"
    return d


@app.get("/api/searches")
def searches():
    with db.conn() as c:
        rows = c.execute("""SELECT s.*, (SELECT COUNT(*) FROM items i WHERE i.search_id=s.id) AS n_items,
                            (SELECT COUNT(*) FROM items i WHERE i.search_id=s.id AND i.is_new=1) AS n_new
                            FROM searches s ORDER BY s.created DESC""").fetchall()
    return [_search_out(r) for r in rows]


@app.post("/api/searches")
async def create_search(body: SearchIn):
    if not body.query.strip():
        raise HTTPException(400, "Suchtext fehlt")
    if body.image and not pipeline.resolve_image(body.image):
        raise HTTPException(400, "Bild nicht gefunden")
    with db.conn() as c:
        cur = c.execute("""INSERT INTO searches(name,query,image,size,max_price,country,interval_min,active,created)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (body.name or body.query, body.query.strip(), body.image, body.size, body.max_price,
                         body.country, body.interval_min, int(body.save), time.time()))
        sid = cur.lastrowid
    _bg(pipeline.run_search(sid))
    return {"id": sid}


@app.patch("/api/searches/{sid}")
def patch_search(sid: int, body: dict):
    allowed = {"name", "interval_min", "active", "max_price", "size"}
    upd = {k: v for k, v in body.items() if k in allowed}
    if upd:
        with db.conn() as c:
            c.execute("UPDATE searches SET " + ",".join(f"{k}=?" for k in upd) + " WHERE id=?", (*upd.values(), sid))
    return {"ok": True}


@app.delete("/api/searches/{sid}")
def delete_search(sid: int):
    with db.conn() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM items WHERE search_id=? AND favorite=0", (sid,))]
        for i in ids:
            c.execute("DELETE FROM locations WHERE item_id=?", (i,))
            c.execute("DELETE FROM price_history WHERE item_id=?", (i,))
        c.execute("DELETE FROM items WHERE search_id=? AND favorite=0", (sid,))
        c.execute("DELETE FROM searches WHERE id=?", (sid,))
    return {"ok": True}


@app.post("/api/searches/{sid}/run")
async def run_now(sid: int):
    _bg(pipeline.run_search(sid))
    return {"ok": True}


@app.get("/api/runs/{sid}")
def run_state(sid: int):
    return pipeline.RUNS.get(sid, {"state": "idle", "log": []})


# ---------- Treffer ----------
@app.get("/api/items")
def items(search_id: int | None = None, favorites: bool = False, all: bool = False):
    q, args = "SELECT * FROM items WHERE 1=1", []
    if search_id:
        q += " AND search_id=?"
        args.append(search_id)
    if favorites:
        q += " AND favorite=1"
    q += " ORDER BY total DESC NULLS LAST, first_seen DESC LIMIT 3000"
    with db.conn() as c:
        rows = [db.row_to_item(r) for r in c.execute(q, args)]
        locs = {}
        for l in c.execute("SELECT * FROM locations"):
            locs.setdefault(l["item_id"], []).append(dict(l))
        hist = {r["item_id"]: r["n"] for r in c.execute(
            "SELECT item_id, COUNT(DISTINCT price) n FROM price_history GROUP BY item_id")}
        srch = {r["id"]: (bool(r["image"]), (r["size"] or "")) for r in c.execute("SELECT id, image, size FROM searches")}
    cfg = strict.settings()
    out = []
    for it in rows:
        it["locations"] = locs.get(it["id"], [])
        it["price_changes"] = max(0, hist.get(it["id"], 1) - 1)
        has_ref, size = srch.get(it["search_id"], (False, ""))
        it["hidden"] = "" if it.get("favorite") else strict.hidden_reason(it, has_ref, size, cfg)
        if all or not it["hidden"]:
            out.append(it)
    return out


@app.get("/api/items/{iid}/history")
def history(iid: int):
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM price_history WHERE item_id=? ORDER BY seen", (iid,))]


@app.post("/api/items/{iid}/favorite")
def favorite(iid: int, body: dict):
    with db.conn() as c:
        c.execute("UPDATE items SET favorite=? WHERE id=?", (int(bool(body.get("favorite"))), iid))
    return {"ok": True}


@app.post("/api/items/seen")
def mark_seen(body: dict):
    with db.conn() as c:
        if body.get("search_id"):
            c.execute("UPDATE items SET is_new=0 WHERE search_id=?", (body["search_id"],))
        else:
            c.execute("UPDATE items SET is_new=0")
    return {"ok": True}


@app.post("/api/items/{iid}/authenticity")
async def run_authenticity(iid: int):
    """Echtheitsprüfung per Claude für einen Artikel (kostet ca. 6–8 Cent)."""
    res = await asyncio.to_thread(authenticity.check_and_store, iid)
    with db.conn() as c:
        r = c.execute("SELECT search_id FROM items WHERE id=?", (iid,)).fetchone()
    if r:
        pipeline.rescore(r["search_id"], compute_match=False)
    return res


@app.post("/api/shops/check")
async def run_shopcheck(body: dict):
    dom, sid = body.get("domain"), body.get("search_id")
    if not dom or not sid:
        raise HTTPException(400, "domain und search_id nötig")
    await pipeline.check_shops(int(sid), db.all_settings(), force_domain=dom)
    pipeline.rescore(int(sid), compute_match=False)
    return shoptrust.get(dom) or {}


@app.get("/api/shops/{domain}")
def shop_info(domain: str):
    return shoptrust.get(domain) or {}


# ---------- Replika: Supplier-Link importieren ----------
class ReplicaIn(BaseModel):
    url: str
    title: str = ""
    price_cny: float | None = None
    description: str = ""
    image_urls: list[str] = []
    image_paths: list[str] = []
    qc_urls: list[str] = []
    qc_paths: list[str] = []
    search_id: int | None = None
    supplier_rating: float | None = None
    supplier_sales: int | None = None


async def _collect_images(urls, paths):
    import httpx
    out = []
    async with httpx.AsyncClient() as client:
        for u, p in await images.fetch_many(client, urls, limit=20):
            out.append(images.local_url(p))
    for rel in paths:
        src = pipeline.resolve_image(rel)
        if src:
            dst = IMG_DIR / ("u_" + src.name)
            images.save_bytes(src.read_bytes(), dst)
            out.append(images.local_url(dst))
    return out


@app.post("/api/replica/import")
async def replica_import(body: ReplicaIn):
    sup = china.parse_supplier(body.url)
    if not sup:
        raise HTTPException(400, "Link nicht erkannt – unterstützt: Weidian, Taobao/Tmall, 1688")
    sid = body.search_id
    if not sid:
        with db.conn() as c:
            r = c.execute("SELECT id FROM searches WHERE name='Replika-Importe'").fetchone()
            sid = r["id"] if r else c.execute(
                "INSERT INTO searches(name,query,interval_min,active,created) VALUES('Replika-Importe','hoodie',0,0,?)",
                (time.time(),)).lastrowid
    photos = await _collect_images(body.image_urls, body.image_paths)
    qc = await _collect_images(body.qc_urls, body.qc_paths)
    main = IMG_DIR / photos[0].rsplit("/", 1)[-1] if photos else None
    vec = (await asyncio.to_thread(images.embed_images, [main]))[0] if main else None
    extra = {"label": china.REPLICA_LABEL, "supplier": sup, "price_cny": body.price_cny, "qc_images": qc,
             "description": body.description[:2000], "snippet": body.description[:500], "via": "manueller Import",
             "supplier_info": {"rating": body.supplier_rating, "sales": body.supplier_sales}}
    now = time.time()
    with db.conn() as c:
        c.execute("DELETE FROM items WHERE url=? AND search_id=?", (sup["url"], sid))
        iid = c.execute("""INSERT INTO items(search_id,title,price,currency,url,source,domain,images,remote_images,dhash,clip,
                           scores,first_seen,last_seen,is_new,replica,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,1,?)""",
                        (sid, body.title or f"{sup['platform']} {sup['id']}", body.price_cny, "CNY", sup["url"], "manual",
                         sup["platform"] + ".com", json.dumps(photos + qc), json.dumps(body.image_urls),
                         images.dhash(main) if main else "", images.to_blob(vec), "{}", now, now, json.dumps(extra))).lastrowid
        c.execute("INSERT OR IGNORE INTO locations(item_id,source,domain,url,price,currency,seen) VALUES(?,?,?,?,?,?,?)",
                  (iid, "manual", sup["platform"] + ".com", sup["url"], body.price_cny, "CNY", now))
    await pipeline.rescore_full(sid)
    return {"id": iid, "search_id": sid}
