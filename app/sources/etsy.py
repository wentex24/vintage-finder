"""Etsy – offizielle Open API v3 (statt Google-Umweg).

Doku: https://developer.etsy.com/documentation
Seit 09.02.2026 verlangt Etsy im Header x-api-key "keystring:shared_secret".
"""
from .. import config
from .base import Ctx, Hit, Source, parse_size

API = "https://api.etsy.com/v3/application"


class EtsyApi(Source):
    name = "etsy_api"
    label = "Etsy (offizielle API)"
    per_minute = 10
    needs = ("ETSY_API_KEY",)

    def _headers(self):
        return {"x-api-key": f"{config.ETSY_API_KEY}:{config.ETSY_SHARED_SECRET}" if config.ETSY_SHARED_SECRET else config.ETSY_API_KEY}

    async def search_text(self, client, query: str, ctx: Ctx):
        params = {"keywords": query, "limit": 50, "sort_on": "score"}
        if ctx.max_price:
            params["max_price"] = ctx.max_price
        r = await self.get(client, f"{API}/listings/active", params=params, headers=self._headers())
        if r.status_code != 200:
            raise RuntimeError(f"Etsy HTTP {r.status_code}: {r.text[:200]}")
        listings = r.json().get("results", [])
        if not listings:
            return []
        ids = ",".join(str(l["listing_id"]) for l in listings[:100])
        imgs: dict[int, list[str]] = {}
        r2 = await self.get(client, f"{API}/listings/batch", params={"listing_ids": ids, "includes": "Images"},
                            headers=self._headers())
        if r2.status_code == 200:
            for l in r2.json().get("results", []):
                imgs[l["listing_id"]] = [i.get("url_fullxfull") or i.get("url_570xN") for i in l.get("images") or []]
        out = []
        for l in listings:
            p = l.get("price") or {}
            price = p["amount"] / p["divisor"] if p.get("amount") is not None and p.get("divisor") else None
            title = l.get("title", "")
            out.append(Hit(source=self.name, title=title, url=l.get("url", "").split("?")[0], price=price,
                           currency=p.get("currency_code", "EUR"), images=[i for i in imgs.get(l["listing_id"], []) if i],
                           size=parse_size(title + " " + (l.get("description") or "")[:400]),
                           condition="", seller={"name": str(l.get("shop_id"))},
                           extra={"snippet": (l.get("description") or "")[:500], "who_made": l.get("who_made"),
                                  "when_made": l.get("when_made")}))
        return out
