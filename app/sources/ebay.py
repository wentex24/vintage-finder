"""eBay – offizielle Browse API (Text- und Bildsuche). Kein Scraping.

Doku: https://developer.ebay.com/api-docs/buy/browse/overview.html
Hinweis: Verkaufte Artikel liefert die Browse API nicht (das wäre die eingeschränkte
Marketplace Insights API). Der Deal-Score nutzt deshalb den Median der eigenen Treffer.
"""
import base64
import io
import time

from PIL import Image

from .. import ratelimit
from .. import config
from .base import Ctx, Hit, Source, parse_size

API = "https://api.ebay.com"
_token = {"value": "", "exp": 0.0}


class Ebay(Source):
    name = "ebay"
    label = "eBay (Browse API)"
    per_minute = 20
    needs = ("EBAY_CLIENT_ID",)
    supports_image = True

    async def _auth(self, client) -> str:
        if _token["value"] and _token["exp"] > time.time() + 60:
            return _token["value"]
        basic = base64.b64encode(f"{config.EBAY_CLIENT_ID}:{config.EBAY_CLIENT_SECRET}".encode()).decode()
        r = await client.post(f"{API}/identity/v1/oauth2/token", timeout=30,
                              headers={"Authorization": f"Basic {basic}",
                                       "Content-Type": "application/x-www-form-urlencoded"},
                              data={"grant_type": "client_credentials",
                                    "scope": "https://api.ebay.com/oauth/api_scope"})
        if r.status_code != 200:
            ratelimit.mark_error(self.name, f"OAuth fehlgeschlagen: HTTP {r.status_code} {r.text[:120]}")
            raise RuntimeError("eBay OAuth fehlgeschlagen – Keys prüfen")
        j = r.json()
        _token.update(value=j["access_token"], exp=time.time() + int(j.get("expires_in", 7200)))
        return _token["value"]

    async def _headers(self, client, ctx: Ctx):
        return {"Authorization": f"Bearer {await self._auth(client)}",
                "X-EBAY-C-MARKETPLACE-ID": config.EBAY_MARKETPLACE,
                "X-EBAY-C-ENDUSERCTX": f"contextualLocation=country={ctx.country.upper()}"}

    def _filter(self, ctx: Ctx) -> str:
        f = []
        if ctx.max_price:
            f.append(f"price:[..{ctx.max_price:.0f}]")
            f.append("priceCurrency:EUR")
        return ",".join(f)

    def _parse(self, data) -> list[Hit]:
        out = []
        for it in data.get("itemSummaries", []) or []:
            imgs = [(it.get("image") or {}).get("imageUrl")]
            imgs += [a.get("imageUrl") for a in it.get("additionalImages", []) or []]
            ship = None
            for so in it.get("shippingOptions", []) or []:
                v = (so.get("shippingCost") or {}).get("value")
                if v is not None:
                    ship = float(v)
                    break
            price = it.get("price") or {}
            seller = it.get("seller") or {}
            out.append(Hit(
                source=self.name, title=it.get("title", ""), url=it.get("itemWebUrl", ""),
                price=float(price["value"]) if price.get("value") else None,
                currency=price.get("currency", "EUR"), shipping=ship,
                images=[i.replace("s-l225", "s-l1600") for i in imgs if i],
                size=parse_size(it.get("title", "")), condition=it.get("condition", ""),
                seller={"name": seller.get("username"),
                        "feedback_pct": float(seller["feedbackPercentage"]) if seller.get("feedbackPercentage") else None,
                        "feedback_count": seller.get("feedbackScore")},
                extra={"location": (it.get("itemLocation") or {}).get("country"),
                       "buying": it.get("buyingOptions")}))
        return out

    async def search_text(self, client, query, ctx):
        params = {"q": query, "limit": 50}
        if f := self._filter(ctx):
            params["filter"] = f
        r = await self.get(client, f"{API}/buy/browse/v1/item_summary/search", params=params,
                           headers=await self._headers(client, ctx))
        if r.status_code != 200:
            raise RuntimeError(f"eBay HTTP {r.status_code}: {r.text[:200]}")
        return self._parse(r.json())

    async def search_image(self, client, image_path, image_url, ctx):
        if not image_path:
            return []
        im = Image.open(image_path).convert("RGB")
        im.thumbnail((800, 800))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        params = {"limit": 50}
        if f := self._filter(ctx):
            params["filter"] = f
        r = await self.post(client, f"{API}/buy/browse/v1/item_summary/search_by_image", params=params,
                            json={"image": base64.b64encode(buf.getvalue()).decode()},
                            headers=await self._headers(client, ctx))
        if r.status_code != 200:
            raise RuntimeError(f"eBay Bildsuche HTTP {r.status_code}: {r.text[:200]}")
        hits = self._parse(r.json())
        for h in hits:
            h.extra["via"] = "Bildsuche"
        return hits
