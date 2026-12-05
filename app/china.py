"""China-Agent-Bereich: Supplier-Links erkennen, Agent-Links bauen, Kosten schätzen, Qualitäts-Score.

Alles hier ist REPLIKA. Fester Hinweis auf jedem Treffer, Echtheits-Score immer 0.

Agent-Links (LitBuy, HipoBuy): Deren Link-Format ist nirgends öffentlich dokumentiert. Statt zu raten, trägst du
in den Einstellungen eine Vorlage ein, z. B. aus einem echten LitBuy-Link abgeleitet:
    https://<agent-domain>/<pfad>?id={id}&platform={platform}
Platzhalter: {platform} (weidian | taobao | 1688), {id} (Artikelnummer), {url} (Supplier-Link, URL-kodiert).
"""
import re
from urllib.parse import parse_qs, quote, urlparse

from . import db

REPLICA_LABEL = "REPLIKA – kein Original, nicht als Original weiterverkaufbar"
REPLICA_DOMAINS = ("weidian.com", "youshop10.com", "taobao.com", "tmall.com", "1688.com", "litbuy.com",
                   "hipobuy.com", "yupoo.com", "doppelfit")


def is_replica_domain(domain: str) -> bool:
    return any(d in (domain or "") for d in REPLICA_DOMAINS)


def parse_supplier(url: str) -> dict | None:
    """Erkennt Weidian-, Taobao/Tmall- und 1688-Artikellinks."""
    try:
        u = urlparse(url.strip())
    except Exception:
        return None
    host, q = u.netloc.lower(), {k.lower(): v[0] for k, v in parse_qs(u.query).items()}
    if "weidian.com" in host or "youshop10.com" in host:
        iid = q.get("itemid")
        if iid and iid.isdigit():
            return {"platform": "weidian", "id": iid, "url": f"https://weidian.com/item.html?itemID={iid}"}
    if "taobao.com" in host or "tmall.com" in host:
        iid = q.get("id")
        if iid and iid.isdigit():
            return {"platform": "taobao", "id": iid, "url": f"https://item.taobao.com/item.htm?id={iid}"}
    if "1688.com" in host:
        m = re.search(r"/offer/(\d+)\.html", u.path)
        if m:
            return {"platform": "1688", "id": m.group(1), "url": f"https://detail.1688.com/offer/{m.group(1)}.html"}
    return None


def agent_links(sup: dict | None) -> dict:
    if not sup:
        return {}
    out = {}
    for name, tpl in (db.get_setting("agent_templates") or {}).items():
        if tpl:
            out[name] = tpl.replace("{platform}", sup["platform"]).replace("{id}", sup["id"]).replace("{url}", quote(sup["url"], safe=""))
        else:
            out[name] = None  # Vorlage fehlt -> Dashboard zeigt Hinweis
    return out


def costs(price_cny: float | None) -> dict:
    """Geschätzte Gesamtkosten nach Deutschland (Ware + China-Versand + Agent-Gebühr + internationaler Versand)."""
    if price_cny is None:
        return {}
    c = db.get_setting("china")
    fx = float(c["fx_cny_eur"])
    goods = price_cny * fx
    domestic = float(c["domestic_cny"]) * fx
    fee = goods * float(c["agent_fee_pct"]) / 100
    ship = float(c["shipping_eur"])
    return {"price_cny": price_cny, "goods_eur": round(goods, 2), "domestic_eur": round(domestic, 2),
            "agent_fee_eur": round(fee, 2), "shipping_eur": ship, "total_eur": round(goods + domestic + fee + ship, 2),
            "note": "Schätzung; Zoll/Einfuhrumsatzsteuer nicht enthalten"}


def quality(item: dict, match_value) -> tuple[int | None, str]:
    """Qualitäts-Score für Replikas: Material laut Beschreibung, Detailtreue (Bildvergleich), QC-Fotos, Supplier-Angaben."""
    ex = item.get("extra") or {}
    text = f"{item.get('title') or ''} {ex.get('snippet') or ''} {ex.get('description') or ''}".lower()
    s, why = 40, []
    if re.search(r"100\s*%\s*(cotton|baumwolle)|纯棉|全棉", text):
        s += 15; why.append("100 % Baumwolle laut Beschreibung")
    elif re.search(r"cotton|baumwolle|棉", text):
        s += 6; why.append("Baumwollanteil erwähnt")
    m = re.search(r"(\d{3})\s*(g|gsm|克)", text)
    if m:
        g = int(m.group(1))
        s += 15 if g >= 400 else 8 if g >= 320 else 0
        why.append(f"Grammatur {g} g")
    if re.search(r"sherpa|teddy|lamb|羊羔|加绒|fur", text):
        s += 8; why.append("Sherpa/Fell-Futter erwähnt")
    qc = len(ex.get("qc_images") or [])
    if qc >= 3:
        s += 10; why.append(f"{qc} QC-Fotos")
    elif qc:
        s += 4; why.append(f"{qc} QC-Foto(s)")
    else:
        why.append("keine QC-Fotos")
    if match_value is not None and item.get("images"):
        s += (match_value - 50) / 2.5
        why.append(f"Detailtreue zum Referenzbild (Match {match_value})")
    sup = ex.get("supplier_info") or {}
    if sup.get("rating"):
        s += 5 if float(sup["rating"]) >= 4.7 else 0; why.append(f"Supplier-Bewertung {sup['rating']}")
    if sup.get("sales"):
        s += 5 if int(sup["sales"]) >= 100 else 0; why.append(f"{sup['sales']} Verkäufe")
    return int(max(0, min(100, round(s)))), "; ".join(why)
