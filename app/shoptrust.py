"""Shop-Vertrauens-Score für Shops außerhalb der großen Plattformen.

Signale (alle regelkonform):
- Domain-Alter über RDAP (offizielles Registry-Protokoll; .de gibt das Datum nicht heraus)
- Impressum vorhanden (Seite wird nur geladen, wenn robots.txt es erlaubt)
- Zahlungsarten: nur Vorkasse/Überweisung = Warnsignal
- Bewertungen (Trustpilot, Erfahrungsberichte) über Google-Ergebnisse via SerpApi – keine direkte Trustpilot-Abfrage
- Fakeshop-Listen (Watchlist Internet, Verbraucherzentrale, fakeshop.at) über Google site:-Suche via SerpApi
- pro Artikel zusätzlich: verdächtig niedriger Preis, dasselbe Foto auf vielen Domains
Ergebnis pro Shop wird 30 Tage gespeichert.
"""
import json
import logging
import re
import time
from urllib.parse import urljoin

import httpx

from . import db, ratelimit
from . import config
from .config import USER_AGENT

log = logging.getLogger("shoptrust")
MAX_AGE = 30 * 24 * 3600
TWO_LEVEL = ("co.uk", "com.au", "co.jp", "com.br", "co.nz", "com.cn", "com.tw", "co.kr")

db.SCHEMA += "\nCREATE TABLE IF NOT EXISTS shops (domain TEXT PRIMARY KEY, data TEXT, ts REAL);"


def registrable(domain: str) -> str:
    parts = domain.lower().split(".")
    n = 3 if ".".join(parts[-2:]) in TWO_LEVEL else 2
    return ".".join(parts[-n:])


def get(domain: str) -> dict | None:
    with db.conn() as c:
        r = c.execute("SELECT data, ts FROM shops WHERE domain=?", (registrable(domain),)).fetchone()
    return json.loads(r["data"]) if r else None


def fresh(domain: str) -> bool:
    with db.conn() as c:
        r = c.execute("SELECT ts FROM shops WHERE domain=?", (registrable(domain),)).fetchone()
    return bool(r and time.time() - r["ts"] < MAX_AGE)


# ---------- einzelne Signale ----------
async def domain_age(client, dom) -> dict:
    try:
        r = await client.get(f"https://rdap.org/domain/{dom}", timeout=20, follow_redirects=True)
        if r.status_code != 200:
            return {"ok": False, "why": f"RDAP: keine Daten (HTTP {r.status_code})"}
        for ev in r.json().get("events", []):
            if ev.get("eventAction") == "registration":
                y = int(ev["eventDate"][:4])
                age = time.gmtime().tm_year - y
                return {"ok": True, "registered": ev["eventDate"][:10], "years": age}
        return {"ok": False, "why": "Registrierungsdatum nicht öffentlich (bei .de üblich)"}
    except Exception as e:
        return {"ok": False, "why": f"RDAP nicht erreichbar: {str(e)[:60]}"}


IMPRINT = re.compile(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>([^<]{0,60})</a>', re.I)
PAY_LINK = re.compile(r"zahlung|payment|versand|shipping|agb|faq", re.I)


async def _page(client, url):
    if not await ratelimit.robots_allowed(client, url):
        return None, "robots.txt verbietet"
    await ratelimit.wait_turn("shop:" + registrable(httpx.URL(url).host), 3)
    try:
        r = await client.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        return (r.text[:800_000] if r.status_code == 200 else None), f"HTTP {r.status_code}"
    except Exception as e:
        return None, str(e)[:60]


async def site_signals(client, dom) -> dict:
    home, why = await _page(client, f"https://{dom}/")
    out = {"https": home is not None}
    if home is None:
        return {**out, "ok": False, "why": f"Startseite nicht geladen ({why})"}
    links = IMPRINT.findall(home)
    imp_url = next((urljoin(f"https://{dom}/", h) for h, t in links if re.search(r"impressum|imprint|legal|mentions|note-legali", h + t, re.I)), None)
    imp = {"found": False}
    if imp_url:
        txt, _ = await _page(client, imp_url)
        if txt:
            plain = re.sub(r"<[^>]+>", " ", txt)
            imp = {"found": True, "url": imp_url,
                   "address": bool(re.search(r"\b\d{4,5}\s+[A-ZÄÖÜ][a-zäöüß]+", plain)),
                   "register": bool(re.search(r"Handelsregister|HRB|HRA|USt-?Id|VAT|Registergericht|Steuernummer|Firmenbuch", plain, re.I)),
                   "person": bool(re.search(r"Geschäftsführ|Inhaber|Vertreten durch|Owner|Managing Director", plain, re.I))}
    pay_text = home
    pay_url = next((urljoin(f"https://{dom}/", h) for h, t in links if PAY_LINK.search(h + t)), None)
    if pay_url:
        t, _ = await _page(client, pay_url)
        pay_text += t or ""
    methods = {m for m, rx in {"PayPal": r"paypal", "Klarna": r"klarna|sofort", "Kreditkarte": r"visa|mastercard|kreditkarte|credit card",
                                "Rechnung": r"kauf auf rechnung|rechnungskauf|invoice", "Vorkasse": r"vorkasse|überweisung|bank transfer|prepayment",
                                "Apple Pay": r"apple ?pay", "Google Pay": r"google ?pay"}.items() if re.search(rx, pay_text, re.I)}
    return {**out, "ok": True, "imprint": imp, "payments": sorted(methods)}


async def serp(client, q) -> dict:
    await ratelimit.wait_turn("google_web", 10)
    ratelimit.serp_take()
    r = await client.get("https://serpapi.com/search.json", timeout=60,
                         params={"engine": "google", "q": q, "hl": "de", "gl": "de", "num": 10, "api_key": config.SERPAPI_KEY})
    return r.json() if r.status_code == 200 else {}


async def reviews(client, dom) -> dict:
    if not config.SERPAPI_KEY:
        return {"ok": False, "why": "SERPAPI_KEY fehlt"}
    j = await serp(client, f'"{dom}" trustpilot OR erfahrungen OR bewertungen')
    tp, snippets = None, []
    for it in j.get("organic_results", []) or []:
        link = it.get("link", "")
        ext = ((it.get("rich_snippet") or {}).get("top") or {}).get("detected_extensions") or {}
        if "trustpilot." in link and tp is None:
            tp = {"rating": ext.get("rating"), "reviews": ext.get("reviews"), "url": link}
        if dom.split(".")[0] in (it.get("title", "") + it.get("snippet", "") + link).lower():
            snippets.append({"title": it.get("title"), "snippet": it.get("snippet"), "link": link})
    summary = _summarize(dom, snippets[:6]) if snippets else "Keine Bewertungen/Erfahrungsberichte gefunden."
    return {"ok": True, "trustpilot": tp, "snippets": snippets[:6], "summary": summary}


def _summarize(dom, snippets) -> str:
    if not config.ANTHROPIC_API_KEY:
        return " | ".join((s.get("snippet") or "")[:140] for s in snippets[:3])
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
        txt = "\n".join(f"- {s['title']}: {s['snippet']}" for s in snippets)
        resp = client.messages.create(model=config.CLAUDE_MODEL, max_tokens=1500, output_config={"effort": "low"},
                                      messages=[{"role": "user", "content":
                                                 f"Fasse in 2 Sätzen auf Deutsch zusammen, was diese Suchergebnisse über den Online-Shop {dom} "
                                                 f"aussagen (Seriosität, Erfahrungen, Warnungen). Nur was dasteht, nichts erfinden.\n{txt}"}])
        return next((b.text for b in resp.content if b.type == "text"), "").strip()
    except Exception as e:
        log.warning("Zusammenfassung fehlgeschlagen: %s", e)
        return " | ".join((s.get("snippet") or "")[:140] for s in snippets[:3])


async def fakeshop_lists(client, dom) -> dict:
    if not config.SERPAPI_KEY:
        return {"ok": False, "why": "SERPAPI_KEY fehlt"}
    j = await serp(client, f'"{dom}" (site:watchlist-internet.at OR site:verbraucherzentrale.de OR site:fakeshop.at)')
    hits = [{"title": it.get("title"), "link": it.get("link")} for it in j.get("organic_results", []) or []
            if dom.lower() in (it.get("title", "") + it.get("snippet", "")).lower()]
    return {"ok": True, "hits": hits}


async def check(client, domain: str) -> dict:
    dom = registrable(domain)
    left = ratelimit.serp_left()
    if config.SERPAPI_KEY and left is not None and left < 2:
        # Halbe Prüfung nicht 30 Tage speichern – lieber nächsten Monat vollständig prüfen.
        raise ratelimit.SourceBlocked("SerpApi-Monatslimit erreicht – Shop-Prüfung verschoben")
    data = {"domain": dom, "checked": time.time(),
            "age": await domain_age(client, dom),
            "site": await site_signals(client, dom),
            "reviews": await reviews(client, dom),
            "fakeshop": await fakeshop_lists(client, dom)}
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO shops VALUES(?,?,?)", (dom, json.dumps(data), time.time()))
    return data


# ---------- Bewertung ----------
def score(shop: dict | None, item: dict, median_eur: float | None, photo_domains: int) -> dict:
    """Ampel + Score + Begründung für einen Artikel auf einem Shop."""
    if not shop:
        return {"value": None, "light": "grau", "why": "noch nicht geprüft"}
    s, why = 60, []
    fk = shop.get("fakeshop") or {}
    if fk.get("hits"):
        return {"value": 3, "light": "rot", "why": "Auf einer Fakeshop-/Warnliste erwähnt: " + fk["hits"][0]["title"]}
    age = shop.get("age") or {}
    if age.get("ok"):
        y = age["years"]
        s += 15 if y >= 5 else 5 if y >= 1 else -25
        why.append(f"Domain seit {age['registered'][:4]} ({y} J.)")
    else:
        why.append("Domain-Alter unbekannt")
    site = shop.get("site") or {}
    if not site.get("https"):
        s -= 10
        why.append("Startseite nicht abrufbar")
    imp = site.get("imprint") or {}
    if site.get("ok"):
        if imp.get("found") and imp.get("address"):
            s += 10 + (5 if imp.get("register") else 0)
            why.append("Impressum mit Adresse" + (" + Register/USt-Id" if imp.get("register") else ""))
        else:
            s -= 20 if shop["domain"].endswith((".de", ".at", ".ch")) else 8
            why.append("kein Impressum gefunden")
        pays = site.get("payments") or []
        if pays and set(pays) <= {"Vorkasse"}:
            s -= 20
            why.append("nur Vorkasse/Überweisung")
        elif any(p in pays for p in ("PayPal", "Klarna", "Rechnung", "Kreditkarte")):
            s += 5
            why.append("Zahlung: " + ", ".join(pays))
    rv = shop.get("reviews") or {}
    tp = rv.get("trustpilot") or {}
    if tp.get("rating") is not None:
        r, n = float(tp["rating"]), tp.get("reviews") or 0
        s += 10 if r >= 4 and n >= 30 else -15 if r < 3 else 0
        why.append(f"Trustpilot {r}/5 ({n})")
    price = item.get("_eur")
    if price and median_eur and price < 0.35 * median_eur:
        s -= 15
        why.append(f"Preis verdächtig niedrig ({price:.0f} € vs. Median {median_eur:.0f} €)")
    if photo_domains >= 3:
        s -= 10
        why.append(f"gleiches Foto auf {photo_domains} anderen Websites")
    s = max(0, min(100, s))
    light = "grün" if s >= 70 else "gelb" if s >= 45 else "rot"
    return {"value": s, "light": light, "why": "; ".join(why), "reviews": rv.get("summary")}
