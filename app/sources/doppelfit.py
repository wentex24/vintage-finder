"""Doppelfit (doppel-fit.fit) – Katalog für China-Supplier-Artikel (Weidian/Taobao) mit QC-Fotos.

Geprüft am 2026-12-05:
  - robots.txt erlaubt /search und /item/… ; gesperrt sind /api/, /go/, /s/, /admin -> die rufen wir NIE auf.
  - Nutzungsbedingungen: Scrapen nur verboten, wenn es den Dienst stört -> wenige, langsame Anfragen.
  - Kein Login nötig, alles öffentlich.
Was wir lesen: Suchergebnis-Seite (Name, Bild, Preis) und die Artikelseite (Farben, Größen, verfügbar ja/nein).
Der LitBuy-Knopf ist nur ein Link für dich (doppel-fit.fit/go/…?agent=litbuy) – der Bot folgt ihm nicht.
"""
import json
import re
from urllib.parse import quote

from .. import config
from .base import Hit, Source, parse_price

BASE = "https://doppel-fit.fit"
_CARD = re.compile(r'<a aria-label="([^"]+)"[^>]*href="/item/([0-9a-f]{6,12})".*?<img src="([^"]+)".*?'
                   r'data-testid="price-display"[^>]*><span[^>]*>([^<]+)</span>', re.S)


def _unescape_html(s: str) -> str:
    return s.replace("&amp;", "&").replace("&quot;", '"').replace("&#x27;", "'").replace("&#39;", "'")


def _json_after(s: str, key: str, open_ch: str):
    """Liest das JSON-Array/-Objekt direkt nach "key": aus dem eingebetteten Next.js-Datenstrom."""
    i = s.find(f'"{key}":{open_ch}')
    if i < 0:
        return None
    i += len(key) + 3
    close_ch = "]" if open_ch == "[" else "}"
    depth, j, in_str, esc = 0, i, False, False
    while j < len(s):
        c = s[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[i:j + 1])
                except ValueError:
                    return None
        j += 1
    return None


def parse_item(html: str) -> dict:
    # Next.js schickt die Daten als JS-Strings in Stücken: Escapes und Stückgrenzen entfernen
    s = re.sub(r'"\]\)</script><script>self\.__next_f\.push\(\[1,"', "", html)
    s = s.replace('\\"', '"').replace("\\\\", "\\")
    styles = _json_after(s, "skuStyles", "[") or []
    sizes = _json_after(s, "sizes", "[") or []
    matrix = _json_after(s, "skuMatrix", "[") or []
    gallery = _json_after(s, "galleryImages", "[") or []
    m = re.search(r'"qcCount":(\d+)', s)
    avail: dict[str, list[str]] = {}
    for row in matrix:
        if row.get("available"):
            avail.setdefault(row.get("styleId", ""), []).append(row.get("size", ""))
    out_styles = []
    for st in styles:
        if not isinstance(st, dict):
            continue
        out_styles.append({"id": st.get("id"), "label": st.get("label", ""), "hex": st.get("hex", ""),
                           "image": st.get("imageUrl", ""), "sizes": avail.get(st.get("id"), []) if matrix else sizes})
    return {"styles": out_styles, "sizes": sizes, "gallery": [g for g in gallery if isinstance(g, str)],
            "qc_count": int(m.group(1)) if m else 0, "has_matrix": bool(matrix)}


class Doppelfit(Source):
    name = "doppelfit"
    label = "Doppelfit (China-Replikas)"
    category = "replica"
    per_minute = 12
    needs = ()
    default_enabled = True
    note = "Liest doppel-fit.fit (Suche + Artikelseite). Zeigt Farben, Größen und ob verfügbar. LitBuy-Link zum Selbst-Öffnen."
    max_items = 6  # Artikelseiten pro Suchwort – schont die Seite

    def base(self) -> str:
        return (config.DOPPELFIT_URL or BASE).rstrip("/")

    async def search_text(self, client, query: str, ctx) -> list[Hit]:
        r = await self.get(client, f"{self.base()}/search?q={quote(query)}")
        if r.status_code != 200 or "No matching finds" in r.text:
            return []
        cards, seen = [], set()
        for name, code, img, price in _CARD.findall(r.text):
            if code not in seen:
                seen.add(code)
                cards.append((_unescape_html(name), code, _unescape_html(img), price))
        hits = []
        for name, code, img, price_txt in cards[: self.max_items]:
            p, cur = parse_price(price_txt.replace("�", "€"))
            info = {}
            try:
                ri = await self.get(client, f"{self.base()}/item/{code}")
                if ri.status_code == 200:
                    info = parse_item(ri.text)
            except Exception:
                pass
            imgs = info.get("gallery") or [img]
            in_stock = [s for s in info.get("styles", []) if s["sizes"]]
            hits.append(Hit(
                source=self.name, title=name, url=f"{self.base()}/item/{code}", price=p, currency=cur,
                images=imgs[:6], replica=True,
                extra={"styles": info.get("styles", []), "sizes": info.get("sizes", []), "qc_count": info.get("qc_count", 0),
                       "available": bool(in_stock) if info.get("has_matrix") else None,
                       "litbuy": f"{self.base()}/go/{code}?agent=litbuy", "doppelfit_code": code,
                       "price_eur_shown": p},
            ))
        return hits
