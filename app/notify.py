"""Push über ntfy.sh (kostenlos). Thema = geheimer Name, den nur du kennst."""
import logging

import httpx

from . import db
from . import config

log = logging.getLogger("notify")


async def send(title: str, message: str, click: str = "", image: str = "", priority: str = "default"):
    if not config.NTFY_TOPIC:
        return False
    headers = {"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Priority": priority, "Tags": "shirt"}
    if click:
        headers["Click"] = click
    if image.startswith("http"):
        headers["Attach"] = image
    try:
        async with httpx.AsyncClient() as c:
            r = await c.post(f"{config.NTFY_SERVER}/{config.NTFY_TOPIC}", content=message.encode("utf-8"), headers=headers, timeout=20)
        return r.status_code == 200
    except Exception as e:
        log.warning("ntfy fehlgeschlagen: %s", e)
        return False


async def new_top_hits(sid, new_ids, search):
    if not new_ids or not config.NTFY_TOPIC:
        return
    thr = float(db.get_setting("notify_threshold") or 75)
    with db.conn() as c:
        q = "SELECT * FROM items WHERE id IN (%s) AND total>=? AND replica=0 ORDER BY total DESC LIMIT 5" % ",".join("?" * len(new_ids))
        rows = [db.row_to_item(r) for r in c.execute(q, (*new_ids, thr))]
    for it in rows:
        price = f"{it['price']:.2f} {it['currency']}" if it["price"] is not None else "Preis ?"
        img = (it["remote_images"] or [""])[0]
        await send(f"Top-Treffer {it['total']:.0f}/100 – {search['name'] or search['query']}",
                   f"{it['title']}\n{price} · {it['domain']}", click=it["url"], image=img, priority="high")
