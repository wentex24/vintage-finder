"""Gemeinsame Schnittstelle für alle Quellen.

Neue Quelle hinzufügen:
  1. Datei in app/sources/ anlegen, Klasse von `Source` ableiten.
  2. `name`, `label`, `per_minute`, `needs` setzen und `search_text` und/oder `search_image` implementieren.
  3. In app/sources/__init__.py in REGISTRY eintragen. Fertig – Dashboard, Rate-Limit,
     Pausieren und Scoring funktionieren automatisch.
"""
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

from .. import ratelimit
from ..config import key_status


_CUR = {"€": "EUR", "$": "USD", "US$": "USD", "£": "GBP", "¥": "CNY", "zł": "PLN", "kr": "SEK", "Fr.": "CHF", "CHF": "CHF"}


def norm_currency(cur) -> str:
    """Quellen liefern manchmal Symbole statt ISO-Codes ("€" statt "EUR")."""
    c = str(cur or "").strip()
    if len(c) == 3 and c.isalpha():
        return c.upper()
    return _CUR.get(c, "EUR")


@dataclass
class Hit:
    source: str
    title: str
    url: str
    price: float | None = None
    currency: str = "EUR"
    shipping: float | None = None
    images: list[str] = field(default_factory=list)
    size: str = ""
    condition: str = ""
    seller: dict = field(default_factory=dict)
    replica: bool = False
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        self.currency = norm_currency(self.currency)

    @property
    def domain(self) -> str:
        return domain_of(self.url)


@dataclass
class Ctx:
    """Suchparameter, die jede Quelle bekommt."""
    max_price: float | None = None
    size: str = ""
    country: str = "de"


class Source:
    name = "base"
    label = "Basis"
    category = "original"        # "original" | "replica"
    per_minute = 4               # höchstens so viele Anfragen pro Minute
    needs: tuple[str, ...] = ()  # benötigte Keys aus .env (siehe config.key_status)
    supports_text = True
    supports_image = False
    default_enabled = True
    note = ""                    # ehrlicher Hinweis fürs Dashboard

    def keys_ok(self) -> bool:
        ks = key_status()
        return all(ks.get(k) for k in self.needs)

    def available(self) -> tuple[bool, str]:
        if not self.keys_ok():
            names = {"SERPAPI_KEY": "Google-Suche", "EBAY_CLIENT_ID": "eBay", "ETSY_API_KEY": "Etsy",
                     "DOPPELFIT_URL": "Doppelfit-Link"}
            return False, "Noch nicht eingerichtet (" + ", ".join(names.get(k, k) for k in self.needs) + ") – siehe Einrichtung"
        return ratelimit.is_available(self.name)

    async def get(self, client: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
        await ratelimit.wait_turn(self.name, self.per_minute)
        r = await client.get(url, timeout=kw.pop("timeout", 40), **kw)
        ratelimit.check_response(self.name, r)
        return r

    async def post(self, client: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
        await ratelimit.wait_turn(self.name, self.per_minute)
        r = await client.post(url, timeout=kw.pop("timeout", 40), **kw)
        ratelimit.check_response(self.name, r)
        return r

    async def search_text(self, client, query: str, ctx: Ctx) -> list[Hit]:
        return []

    async def search_image(self, client, image_path, image_url: str | None, ctx: Ctx) -> list[Hit]:
        return []


# ---------- Helfer ----------
def domain_of(url: str) -> str:
    try:
        d = urlparse(url).netloc.lower()
        return d[4:] if d.startswith("www.") else d
    except Exception:
        return ""


_PRICE = re.compile(r"(?:(€|EUR|\$|USD|£|GBP|zł|PLN)\s*)?(\d{1,5}(?:[.,]\d{3})*(?:[.,]\d{1,2})?)\s*(€|EUR|\$|USD|£|GBP|zł|PLN)?", re.I)
_CUR = {"€": "EUR", "eur": "EUR", "$": "USD", "usd": "USD", "£": "GBP", "gbp": "GBP", "zł": "PLN", "pln": "PLN"}


def parse_price(text) -> tuple[float | None, str]:
    """'29,99 €' / '€29.99' / 29.99 -> (29.99, 'EUR'). Nur mit Währungszeichen, sonst None."""
    if text is None:
        return None, "EUR"
    if isinstance(text, (int, float)):
        return float(text), "EUR"
    for m in _PRICE.finditer(str(text)):
        cur = m.group(1) or m.group(3)
        if not cur:
            continue
        num = m.group(2)
        dec = re.search(r"[.,](\d{1,2})$", num)
        if dec:
            num = re.sub(r"[.,]", "", num[: dec.start()]) + "." + dec.group(1)
        else:
            num = re.sub(r"[.,]", "", num)
        try:
            return float(num), _CUR.get(cur.lower(), "EUR")
        except ValueError:
            continue
    return None, "EUR"


_SIZE = re.compile(r"\b(?:gr(?:ö|oe)(?:ss|ß)e|size|taille|taglia|rozmiar|gr\.?)\s*[:\-]?\s*(XXS|XS|S|M|L|XL|XXL|XXXL|\d{2})\b"
                   r"|\b(XXS|XS|XXL|XXXL|XL)\b|\b(S|M|L)\b(?=\s*(?:$|[|,/)\-]))", re.I)


def parse_size(text: str) -> str:
    m = _SIZE.search(text or "")
    if not m:
        return ""
    return (m.group(1) or m.group(2) or m.group(3) or "").upper()
