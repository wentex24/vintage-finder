"""Offline-Selbsttest der Pipeline (ohne API-Keys, ohne echte Websites).

Startet einen lokalen Bild-Server, speist eine Test-Quelle mit erfundenen Treffern ein und prüft:
Bild-Cache, CLIP, Dubletten-Zusammenführung, Filter, Scores, Preisverlauf.

    .venv\\Scripts\\python.exe tests\\selftest.py [ref-bild]
"""
import asyncio
import functools
import http.server
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="vf-test-"))
os.environ["VF_DATA"] = str(TMP)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

from app import db, pipeline  # noqa: E402
from app.config import ROOT  # noqa: E402
from app.sources import REGISTRY, Hit, Source  # noqa: E402

IMG = TMP / "srv"
IMG.mkdir()


def hoodie(name, body=(150, 150, 155), lining=(235, 228, 210), shift=0):
    im = Image.new("RGB", (600, 750), (245, 245, 245))
    d = ImageDraw.Draw(im)
    d.rectangle([150 + shift, 220, 450 + shift, 680], fill=body)                       # Körper
    d.polygon([(150 + shift, 230), (60 + shift, 600), (120 + shift, 610), (180 + shift, 330)], fill=body)
    d.polygon([(450 + shift, 230), (540 + shift, 600), (480 + shift, 610), (420 + shift, 330)], fill=body)
    d.ellipse([200 + shift, 90, 400 + shift, 300], fill=body)                         # Kapuze
    d.ellipse([235 + shift, 130, 365 + shift, 280], fill=lining)                      # Sherpa-Futter
    d.line([300 + shift, 280, 300 + shift, 680], fill=(60, 60, 60), width=6)          # Zipper
    im.save(IMG / name)


def tee(name):
    im = Image.new("RGB", (600, 750), (30, 60, 140))
    ImageDraw.Draw(im).rectangle([100, 100, 500, 650], fill=(200, 40, 40))
    im.save(IMG / name)


hoodie("a.jpg")
hoodie("a_dup.jpg", shift=3)                    # fast gleiches Foto, anderer Shop
hoodie("b.jpg", body=(40, 50, 90))              # anderer Hoodie
hoodie("tag.jpg", body=(250, 250, 250), lining=(200, 30, 30))
tee("c.jpg")
hoodie("rep.jpg", body=(140, 140, 150), shift=-20)

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(IMG))
handler.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}/"

PRICE = {"v": 39.0}


class FakeSource(Source):
    name = "fake"
    label = "Testquelle"
    per_minute = 600

    async def search_text(self, client, query, ctx):
        return [
            Hit("fake", "Hollister Vintage Sherpa Zip Hoodie Gr. M", "https://shop-a.example/p/1", PRICE["v"], shipping=4.5,
                images=[BASE + "a.jpg", BASE + "tag.jpg"], size="M", condition="Sehr gut"),
            Hit("fake", "Hollister sherpa hoodie M", "https://shop-b.example/item/9", 45.0,
                images=[BASE + "a_dup.jpg"], size="M"),
            Hit("fake", "Abercrombie teddy hoodie navy L", "https://shop-c.example/x", 30.0, images=[BASE + "b.jpg"], size="L"),
            Hit("fake", "Abercrombie fur lined hoodie", "https://shop-d.example/y", 55.0, images=[BASE + "b.jpg?v=2"]),
            Hit("fake", "Rotes T-Shirt", "https://shop-e.example/z", 12.0, images=[BASE + "c.jpg"]),
            Hit("fake", "Hollister Hoodie mit Flecken", "https://shop-f.example/w", 20.0, images=[BASE + "tag.jpg"]),
            Hit("fake", "Teuer Hoodie", "https://shop-g.example/t", 400.0, images=[BASE + "b.jpg"]),
            Hit("fake", "加绒 sherpa hoodie 100% cotton 450g", "https://weidian.com/item.html?itemID=555777", 199.0,
                currency="CNY", images=[BASE + "rep.jpg"]),
        ]


def check(cond, msg):
    print(("  OK  " if cond else "  FEHLER  ") + msg)
    if not cond:
        check.failed = True


check.failed = False


async def main():
    db.init()
    db.set_setting("shop_checks_per_run", 0)   # keine echten Netz-Abfragen im Test
    db.set_setting("agent_templates", {"LitBuy": "https://agent.test/p?pf={platform}&id={id}", "HipoBuy": ""})
    REGISTRY.clear()
    REGISTRY["fake"] = FakeSource()
    ref = sys.argv[1] if len(sys.argv) > 1 else None
    if ref:
        dst = ROOT / "referenzen" / Path(ref).name
        ref_rel = f"referenzen/{dst.name}"
    else:
        shutil.copy(IMG / "a.jpg", TMP / "uploads" / "ref.jpg")
        ref_rel = None
    with db.conn() as c:
        cur = c.execute("INSERT INTO searches(name,query,image,max_price,country,interval_min,active,created) VALUES(?,?,?,?,?,?,?,0)",
                        ("Test", "Hollister sherpa hoodie", ref_rel, 100, "de", 60, 0))
        sid = cur.lastrowid
    if not ref_rel:  # Upload-Pfad simulieren
        pipeline.resolve_image = lambda _i: TMP / "uploads" / "ref.jpg"
    await pipeline.run_search(sid)
    print("\n".join(pipeline.RUNS[sid]["log"]))
    with db.conn() as c:
        items = [db.row_to_item(r) for r in c.execute("SELECT * FROM items WHERE search_id=? ORDER BY total DESC", (sid,))]
        locs = {r["item_id"]: r["n"] for r in c.execute("SELECT item_id, COUNT(*) n FROM locations GROUP BY item_id")}
    print()
    for it in items:
        s = it["scores"]
        print(f"  {it['total']!s:>5}  match={s['match']['value']!s:>4} deal={s['deal']['value']!s:>4} "
              f"zust={s['condition']['value']!s:>4}  orte={locs.get(it['id'])}  bilder={len(it['images'])}  {it['title']}")
    check(pipeline.RUNS[sid]["state"] == "done", "Lauf beendet ohne Fehler")
    check(not any(i["price"] == 400 for i in items), "Max-Preis-Filter wirft 400-€-Artikel raus")
    reps = [i for i in items if i["replica"]]
    items = [i for i in items if not i["replica"]]
    check(len(items) == 4, f"Dubletten zusammengeführt (7 Treffer -> 1 gefiltert -> 4 Artikel, ist {len(items)})")
    check(len(reps) == 1, "Weidian-Treffer automatisch als Replika erkannt")
    r = reps[0]
    check(r["extra"]["label"].startswith("REPLIKA"), "Replika-Label gesetzt")
    check(r["scores"]["authenticity"]["value"] == 0, "Replika: Echtheit fest 0")
    q = r["scores"]["quality"]
    check((q["value"] or 0) >= 60, f"Qualitäts-Score aus Baumwolle/Grammatur/Sherpa ({q['value']}: {q['why']})")
    check(r["extra"]["agent_links"]["LitBuy"] == "https://agent.test/p?pf=weidian&id=555777", "LitBuy-Link aus Vorlage gebaut")
    check(r["extra"]["agent_links"]["HipoBuy"] is None, "HipoBuy ohne Vorlage: kein geratener Link")
    exp = 199 * .13 * 1.05 + 12 * .13 + 20
    check(abs(r["extra"]["cost"]["total_eur"] - exp) < 0.1, f"Kosten nach DE geschätzt ({r['extra']['cost']['total_eur']} €)")
    top = max(items, key=lambda i: i["scores"]["match"]["value"] or 0)
    check("Sherpa" in top["title"], "Bestes Match ist der Sherpa-Hoodie wie im Referenzbild")
    check(locs.get(top["id"]) == 2, "Top-Artikel hat 2 Fundorte (gleiches Bild auf 2 Shops)")
    check(len(top["images"]) >= 2, "Mehrere Bilder (inkl. Tag-Foto) lokal gecacht")
    check(all((TMP / "img" / Path(u).name).exists() for u in top["images"]), "Thumbnails liegen lokal")
    tshirt = next(i for i in items if "T-Shirt" in i["title"])
    check((tshirt["scores"]["match"]["value"] or 0) < (top["scores"]["match"]["value"] or 0), "T-Shirt matcht schlechter")
    check(next(i for i in items if "Flecken" in i["title"])["scores"]["condition"]["value"] == 30, "Zustand: 'Flecken' erkannt")

    PRICE["v"] = 33.0  # zweiter Lauf mit Preissenkung
    await pipeline.run_search(sid)
    with db.conn() as c:
        n = c.execute("SELECT COUNT(*) FROM price_history WHERE item_id=?", (top["id"],)).fetchone()[0]
        cnt = c.execute("SELECT COUNT(*) FROM items WHERE search_id=?", (sid,)).fetchone()[0]
    check(cnt == 5, "Zweiter Lauf erzeugt keine neuen Dubletten (4 Originale + 1 Replika)")
    check(n >= 2, "Preisänderung im Verlauf gespeichert")
    print("\nTestdaten:", TMP)
    # --- Shop-Ampel ---
    import json as _j, time as _t
    shops = {
        "shop-a.example": {"age": {"ok": True, "registered": "2011-03-01", "years": 15},
                           "site": {"ok": True, "https": True, "imprint": {"found": True, "address": True, "register": True},
                                    "payments": ["PayPal", "Klarna"]},
                           "reviews": {"ok": True, "trustpilot": {"rating": 4.6, "reviews": 812}, "summary": "überwiegend positiv"},
                           "fakeshop": {"ok": True, "hits": []}},
        "shop-f.example": {"age": {"ok": True, "registered": "2026-10-01", "years": 0},
                           "site": {"ok": True, "https": True, "imprint": {"found": False}, "payments": ["Vorkasse"]},
                           "reviews": {"ok": True}, "fakeshop": {"ok": True, "hits": [{"title": "Fake-Shop shop-f.example", "link": "x"}]}},
        "shop-c.example": {"age": {"ok": True, "registered": "2026-09-01", "years": 0},
                           "site": {"ok": True, "https": True, "imprint": {"found": False}, "payments": ["Vorkasse"]},
                           "reviews": {"ok": True}, "fakeshop": {"ok": True, "hits": []}},
    }
    with db.conn() as c:
        for d, data in shops.items():
            c.execute("INSERT OR REPLACE INTO shops VALUES(?,?,?)", (d, _j.dumps({"domain": d, **data}), _t.time()))
    pipeline.rescore(sid, compute_match=False)
    with db.conn() as c:
        sh = {r["domain"]: _j.loads(r["scores"])["shop"] for r in c.execute("SELECT domain, scores FROM items WHERE search_id=?", (sid,))}
    print("  Shop:", {k: (v.get("light"), v.get("value")) for k, v in sh.items()})
    check(sh["shop-a.example"]["light"] == "grün", "Alter Shop mit Impressum/PayPal/Trustpilot = grün")
    check(sh["shop-f.example"]["light"] == "rot", "Shop auf Fakeshop-Liste = rot")
    check(sh["shop-c.example"]["light"] == "rot", f"Neue Domain, kein Impressum, nur Vorkasse = rot ({sh['shop-c.example']['why']})")

    # --- Echtheitsprüfung (Claude simuliert, kein echter API-Aufruf) ---
    from app import authenticity

    class FakeResp:
        stop_reason = "end_turn"
        parsed_output = authenticity.AuthResult(
            score=82, confidence="mittel", tag_photos_present=False, era_fit="passt zu 2005–2010",
            findings=[authenticity.Finding(feature="Logo-Stickerei", observation="saubere Stiche", assessment="spricht für echt")],
            summary="Wirkt stimmig.")
    sent = {}

    class FakeClient:
        def __init__(self, **kw):
            self.messages = self

        def parse(self, **kw):
            sent.update(kw)
            return FakeResp()
    import anthropic
    anthropic.Anthropic = FakeClient
    from app import config as _cfg
    _cfg.ANTHROPIC_API_KEY = "test"
    res = authenticity.check_and_store(top["id"])
    imgs = [b for b in sent["messages"][0]["content"] if b["type"] == "image"]
    check(len(imgs) >= 2, f"{len(imgs)} lokale Fotos an die KI geschickt")
    check("Moose Creek" in sent["system"][0]["text"], "authenticity_rules.md im Prompt")
    check(res["uncertain"] and res["why"].startswith("UNSICHER"), "Ohne Tag-Fotos als UNSICHER markiert")
    sys.exit(1 if check.failed else 0)


asyncio.run(main())
