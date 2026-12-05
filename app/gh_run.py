"""Lauf auf GitHub (GitHub Actions): Suchen ausführen und die Handy-Seite bauen.

Aufruf:  python -m app.gh_run
Steuerung über Umgebungsvariablen (kommen aus dem „Run workflow“-Formular auf GitHub):
  VF_ACTION     suchen | alle | loeschen      (leer = täglicher Automatik-Lauf)
  VF_QUERY      Suchbegriff, z. B. „Hollister Sherpa Hoodie blau“
  VF_SIZE       Größe, z. B. M
  VF_MAX_PRICE  Höchstpreis in Euro
  VF_IMAGE_URL  Link zu einem Vorbildfoto (optional)
Gespeicherte Suchen stehen in searches.json (wird vom Workflow zurück ins Projekt geschrieben).
Ergebnis: Ordner _site/ (Handy-Seite + data.json) für GitHub Pages.
"""
import asyncio
import hashlib
import json
import math
import re
import os
import shutil
import time
from pathlib import Path

import httpx

from . import config, db, pipeline, ratelimit, strict, summary
from .config import ROOT, USER_AGENT
from .sources import REGISTRY

SEARCHES = ROOT / "searches.json"
WEB = ROOT / "web"
OUT = ROOT / "_site"
REFS = config.DATA / "refs"
CALLS_PER_RUN = 7          # Google-Suchen (SerpApi) pro Suchlauf: Lens (nur mit Foto), Shopping, Web, Vinted, Kleinanzeigen, Depop, Grailed
RUN_NOW: set[int] = set()


def _env(k):
    return (os.environ.get(k) or "").strip()


def load_list() -> list[dict]:
    try:
        return json.loads(SEARCHES.read_text(encoding="utf-8"))
    except Exception:
        return []


def _key(e) -> tuple[str, str]:
    return (e.get("query", "").strip().lower(), (e.get("size") or "").strip().upper())


def apply_input(lst: list[dict]) -> tuple[list[dict], dict | None]:
    action, q = _env("VF_ACTION").lower(), _env("VF_QUERY")
    if action.startswith("l") and q:  # löschen
        return [e for e in lst if e.get("query", "").strip().lower() != q.lower()], None
    if not q:
        return lst, None
    try:
        mp = float(_env("VF_MAX_PRICE").replace(",", ".")) if _env("VF_MAX_PRICE") else None
    except ValueError:
        mp = None
    entry = {"query": q, "size": _env("VF_SIZE").upper(), "max_price": mp, "image_url": _env("VF_IMAGE_URL")}
    lst = [e for e in lst if _key(e) != _key(entry)] + [entry]
    return lst, entry


async def _ref_image(url: str) -> str | None:
    if not url:
        return None
    REFS.mkdir(parents=True, exist_ok=True)
    p = REFS / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".jpg")
    if not p.exists():
        try:
            async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as c:
                r = await c.get(url, timeout=30)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                p.write_bytes(r.content)
            else:
                return None
        except Exception:
            return None
    return str(p.relative_to(ROOT)).replace("\\", "/")


async def sync(lst: list[dict]) -> dict[tuple, int]:
    """searches.json -> Datenbank. Gibt {(query,size): search_id} zurück."""
    ids = {}
    with db.conn() as c:
        rows = {(r["query"].strip().lower(), (r["size"] or "").upper()): dict(r) for r in c.execute("SELECT * FROM searches")}
    for e in lst:
        k = _key(e)
        img = await _ref_image(e.get("image_url", ""))
        with db.conn() as c:
            if k in rows:
                sid = rows[k]["id"]
                c.execute("UPDATE searches SET image=?, max_price=?, active=1 WHERE id=?", (img, e.get("max_price"), sid))
            else:
                sid = c.execute("INSERT INTO searches(name,query,image,size,max_price,country,interval_min,active,created) "
                                "VALUES(?,?,?,?,?,?,?,?,?)",
                                (e["query"], e["query"], img, e.get("size", ""), e.get("max_price"), "de", 1440, 1, time.time())).lastrowid
        ids[k] = sid
        if e.get("image_url"):
            pipeline.IMAGE_URLS[sid] = e["image_url"]
    keep = set(ids.values())
    with db.conn() as c:
        for k, r in rows.items():
            if r["id"] not in keep:
                c.execute("UPDATE searches SET active=0 WHERE id=?", (r["id"],))
    return ids


def due(ids: dict, new_entry: dict | None) -> list[int]:
    action = _env("VF_ACTION").lower()
    if new_entry:
        return [ids[_key(new_entry)]]
    if action.startswith("a"):  # alle
        return list(ids.values())
    # Automatik: Abstand so wählen, dass das Gratis-Kontingent den Monat reicht
    budget = int(db.get_setting("serp_monthly_budget") or 240)
    days = max(1, math.ceil(len(ids) * CALLS_PER_RUN * 30 / budget))
    out = []
    with db.conn() as c:
        for sid in ids.values():
            r = c.execute("SELECT last_run FROM searches WHERE id=?", (sid,)).fetchone()
            if time.time() - (r["last_run"] or 0) >= days * 86400 - 3600:
                out.append(sid)
    return out


def export(ids: dict, lst: list[dict]):
    """Baut _site/: Handy-Seite + data.json (nur öffentliche Anzeigen-Daten, keine Schlüssel)."""
    from .main import items as api_items
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(WEB, OUT)
    for f in ("icon-180.png", "icon-192.png", "icon-512.png", "icon.svg"):
        shutil.copy(ROOT / "app" / "static" / f, OUT / f)
    by_key = {v: k for k, v in ids.items()}
    entries = {_key(e): e for e in lst}
    searches, items = [], []
    now = time.time()
    for sid in ids.values():
        with db.conn() as c:
            s = dict(c.execute("SELECT * FROM searches WHERE id=?", (sid,)).fetchone())
        all_ = api_items(search_id=sid, all=True)
        shown = [i for i in all_ if not i["hidden"]]
        hidden = [i for i in all_ if i["hidden"]][:60]
        tgt = next(((i.get("extra") or {}).get("color", {}).get("target") for i in all_
                    if (i.get("extra") or {}).get("color", {}).get("target")), None)
        e = entries.get(by_key[sid], {})
        searches.append({"id": sid, "query": s["query"], "size": s["size"] or "", "max_price": s["max_price"],
                         "image_url": e.get("image_url", ""), "last_run": s["last_run"],
                         "color": tgt, "shown": len(shown), "hidden": len(all_) - len(shown),
                         "summary": summary.build(shown, s)})
        for it in shown + hidden:
            items.append(_slim(it, now))
    data = {"updated": now, "serp": {"used": (db.get_setting("serp_usage") or {}).get("count", 0),
                                     "budget": db.get_setting("serp_monthly_budget")},
            "searches": searches, "items": items}
    (OUT / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _slim(it: dict, now: float) -> dict:
    ex = it.get("extra") or {}
    src = REGISTRY.get(it["source"])
    sc = {k: {"value": v.get("value"), "why": v.get("why", "")} for k, v in (it.get("scores") or {}).items()
          if isinstance(v, dict) and v.get("value") is not None}
    remote = it.get("remote_images") or []
    return {
        "id": it["id"], "search_id": it["search_id"], "title": it["title"], "url": it["url"],
        "price": it["price"], "currency": it["currency"], "shipping": it.get("shipping"),
        "source": re.sub(r"\s*\(.*\)", "", src.label if src else it["source"]), "domain": it["domain"],
        "images": [u for u in remote if isinstance(u, str) and u.startswith("http")][:6],
        "size": it.get("size") or "", "condition": it.get("condition_text") or "",
        "replica": bool(it["replica"]), "total": it.get("total"), "scores": sc,
        "color": (ex.get("color") or {}).get("label", ""), "hidden": it.get("hidden", ""),
        "new": (now - (it.get("first_seen") or 0)) < 26 * 3600,
        "locations": [{"domain": l["domain"], "url": l["url"], "price": l["price"], "currency": l["currency"]}
                      for l in it.get("locations", [])][:5],
        "litbuy": ex.get("litbuy"), "available": ex.get("available"),
        "variants": (ex.get("color") or {}).get("variants", []),
        "cost_eur": (ex.get("cost") or {}).get("total_eur"),
    }


async def main():
    db.init()
    # Auf GitHub gibt es keine Schalter-Oberfläche: Quellen immer auf ihre Standard-Einstellung setzen
    for name, src in REGISTRY.items():
        ratelimit.state(name)
        with db.conn() as c:
            c.execute("UPDATE source_state SET enabled=? WHERE name=?", (int(src.default_enabled), name))
    lst = load_list()
    lst, new_entry = apply_input(lst)
    ids = await sync(lst)
    todo = due(ids, new_entry)
    print(f"{len(ids)} gespeicherte Suche(n), jetzt dran: {len(todo)} – Google-Suchen übrig: {ratelimit.serp_left()}")
    for sid in todo:
        await pipeline.run_search(sid)
        for line in pipeline.RUNS.get(sid, {}).get("log", []):
            print("  ", line)
    SEARCHES.write_text(json.dumps(lst, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    export(ids, lst)
    print("Seite gebaut:", OUT)


if __name__ == "__main__":
    asyncio.run(main())
