"""SerpApi-Quellen: Google Shopping, Google-Websuche, Google Lens und Plattform-Suche (site:).

SerpApi ist ein offizieller, bezahlter Dienst, der Google-Ergebnisse als JSON liefert.
Jede Anfrage kostet 1 Suche aus deinem Kontingent. Deshalb ist die Zahl der Varianten
pro Quelle begrenzt (Einstellungen -> max_queries_per_source).

Plattformen wie Vinted, Kleinanzeigen, Depop, Grailed, Vestiaire verbieten in ihren
Nutzungsbedingungen automatisiertes Auslesen und haben keine offene API. Darum fragt der Bot
sie NICHT direkt ab, sondern findet ihre Angebote über Google (site:-Suche via SerpApi).
Folge: Neue Angebote tauchen erst auf, wenn Google sie indexiert hat (Stunden bis Tage).
"""
import hashlib
import time

from .. import db, ratelimit
from .. import config
from .base import Ctx, Hit, Source, domain_of, parse_price, parse_size

SERP = "https://serpapi.com/search.json"


class SerpSource(Source):
    needs = ("SERPAPI_KEY",)
    per_minute = 10

    async def serp(self, client, params: dict) -> dict:
        params = {**params, "api_key": config.SERPAPI_KEY}
        ratelimit.serp_take()
        r = await self.get(client, SERP, params=params, timeout=90)
        j = r.json()
        if r.status_code != 200 or j.get("error"):
            err = j.get("error", f"HTTP {r.status_code}")
            if "hasn't returned any results" in err or "no results" in err.lower():
                return {}
            raise RuntimeError(f"SerpApi: {err}")
        return j


def _gl(ctx: Ctx):
    return {"gl": ctx.country or "de", "hl": "de"}


class GoogleShopping(SerpSource):
    name = "google_shopping"
    label = "Google Shopping"

    async def search_text(self, client, query, ctx):
        j = await self.serp(client, {"engine": "google_shopping", "q": query, **_gl(ctx)})
        out = []
        for it in j.get("shopping_results", []) or []:
            url = it.get("link") or it.get("product_link") or ""
            price = it.get("extracted_price")
            if price is None:
                price, _ = parse_price(it.get("price"))
            imgs = [it.get("thumbnail")] + (it.get("thumbnails") or [])
            ship, _ = parse_price(it.get("delivery"))
            out.append(Hit(source=self.name, title=it.get("title", ""), url=url, price=price,
                           shipping=0.0 if "kostenlos" in (it.get("delivery") or "").lower() else ship,
                           images=[i for i in imgs if i], size=parse_size(it.get("title", "")),
                           condition=it.get("second_hand_condition", ""),
                           extra={"shop": it.get("source"), "rating": it.get("rating"),
                                  "reviews": it.get("reviews")}))
        return out


class GoogleWeb(SerpSource):
    name = "google_web"
    label = "Google-Websuche (unbekannte Shops)"
    note = "Findet kleine Shops/Archiv-Shops. Produktbilder werden – wo robots.txt es erlaubt – von der Seite nachgeladen."

    async def search_text(self, client, query, ctx):
        j = await self.serp(client, {"engine": "google", "q": query + " kaufen", "num": 20, **_gl(ctx)})
        out = []
        for it in j.get("organic_results", []) or []:
            ext = ((it.get("rich_snippet") or {}).get("top") or {}).get("detected_extensions") or {}
            price = ext.get("price")
            cur = ext.get("currency", "EUR")
            if price is None:
                price, cur = parse_price(it.get("snippet"))
            out.append(Hit(source=self.name, title=it.get("title", ""), url=it.get("link", ""),
                           price=price, currency=cur or "EUR",
                           images=[x for x in [it.get("thumbnail")] if x],
                           size=parse_size(it.get("title", "") + " " + (it.get("snippet") or "")),
                           extra={"snippet": it.get("snippet"), "needs_enrich": True}))
        return out


async def temp_public_url(client, image_path) -> str | None:
    """Lädt das Suchbild für max. 1 Stunde bei litterbox.catbox.moe hoch (löscht sich selbst)."""
    if not config.LENS_TEMP_UPLOAD or not image_path:
        return None
    data = open(image_path, "rb").read()
    key = "lensurl:" + hashlib.sha1(data).hexdigest()
    if cached := db.cache_get(key, 50 * 60):
        return cached
    r = await client.post("https://litterbox.catbox.moe/resources/internals/api.php", timeout=60,
                          data={"reqtype": "fileupload", "time": "1h"},
                          files={"fileToUpload": ("ref.jpg", data, "image/jpeg")})
    url = r.text.strip()
    if r.status_code == 200 and url.startswith("http"):
        db.cache_set(key, url)
        return url
    return None


class GoogleLens(SerpSource):
    name = "google_lens"
    label = "Google Lens (Bild-Rückwärtssuche)"
    supports_text = False
    supports_image = True
    note = "Braucht eine öffentliche Bild-URL: dein Bild wird dafür 1 h bei litterbox.catbox.moe abgelegt (abschaltbar in .env)."

    async def search_image(self, client, image_path, image_url, ctx):
        url = image_url or await temp_public_url(client, image_path)
        if not url:
            raise RuntimeError("Keine öffentliche Bild-URL für Lens (LENS_TEMP_UPLOAD=0 oder Upload fehlgeschlagen)")
        j = await self.serp(client, {"engine": "google_lens", "url": url, "hl": "de",
                                     "country": ctx.country or "de"})
        out = []
        for it in j.get("visual_matches", []) or []:
            p = it.get("price") or {}
            price = p.get("extracted_value")
            cur = {"€": "EUR", "$": "USD", "£": "GBP"}.get(p.get("currency", "€"), p.get("currency") or "EUR")
            imgs = [it.get("image"), it.get("thumbnail")]
            out.append(Hit(source=self.name, title=it.get("title", ""), url=it.get("link", ""),
                           price=price, currency=cur, images=[i for i in imgs if i],
                           size=parse_size(it.get("title", "")),
                           extra={"shop": it.get("source"), "via": "Lens",
                                  "in_stock": it.get("in_stock"), "needs_enrich": price is None}))
        return out


class SiteSearch(SerpSource):
    """Plattform-Angebote über Google Bilder mit site:-Filter (keine direkte Abfrage der Plattform)."""
    sites: tuple[str, ...] = ()
    platform = ""

    async def search_text(self, client, query, ctx):
        q = query + " (" + " OR ".join(f"site:{s}" for s in self.sites) + ")"
        j = await self.serp(client, {"engine": "google_images", "q": q, **_gl(ctx)})
        out = []
        for it in j.get("images_results", []) or []:
            link = it.get("link", "")
            if not any(domain_of(link).endswith(s) for s in self.sites):
                continue
            title = it.get("title", "")
            price, cur = parse_price(title)
            out.append(Hit(source=self.name, title=title, url=link, price=price, currency=cur,
                           images=[i for i in [it.get("original"), it.get("thumbnail")] if i],
                           size=parse_size(title),
                           extra={"platform": self.platform, "via": "Google-Index",
                                  "indexed": time.strftime("%Y-%m-%d")}))
        return out


def site_source(name, label, platform, sites, enabled=True):
    return type(name, (SiteSearch,), {
        "name": name, "label": label, "platform": platform, "sites": tuple(sites),
        "default_enabled": enabled,
        "note": f"{platform} hat keine offene API und verbietet Scraping – Angebote kommen über den Google-Index (verzögert, Preis nicht immer sichtbar)."})
