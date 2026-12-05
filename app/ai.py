"""Claude-API: Query-Erweiterung. Ohne ANTHROPIC_API_KEY greift eine eingebaute Synonymliste."""
import logging

from pydantic import BaseModel

from . import db
from . import config

log = logging.getLogger("ai")


class Expansion(BaseModel):
    variants: list[str]          # sortiert nach Erfolgsaussicht, Englisch/Deutsch zuerst
    typos: list[str]             # typische Verkäufer-Tippfehler
    chinese: list[str]           # Suchbegriffe für chinesische Plattformen


FALLBACK = {
    "sherpa": ["fur lined", "teddy", "fleece lined", "gefüttert", "fourré", "foderato", "ocieplana"],
    "hoodie": ["zip hoodie", "kapuzenjacke", "sweat à capuche", "felpa", "bluza z kapturem"],
    "hollister": ["hollister vintage", "hollister möwe", "hollister seagull", "holister"],
    "abercrombie": ["abercrombie & fitch vintage", "a&f vintage", "abercrombie moose", "abercombie"],
}


def _fallback(query: str) -> Expansion:
    q = query.lower()
    variants = [query]
    for key, alts in FALLBACK.items():
        if key in q:
            for a in alts:
                variants.append(q.replace(key, a) if " " not in a or key in a else f"{q} {a}")
    seen, out = set(), []
    for v in variants:
        if v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return Expansion(variants=out[:12], typos=[], chinese=[])


PROMPT = """Du hilfst einer Suchmaschine für Vintage-Kleidung (vor allem Hollister und Abercrombie & Fitch, ca. 2000–2012).
Suchanfrage des Nutzers: "{q}"

Erzeuge Suchvarianten, mit denen Verkäufer solche Teile tatsächlich inserieren:
- variants: 10–14 kurze Suchanfragen (2–6 Wörter) auf Englisch, Deutsch, Französisch, Italienisch und Polnisch,
  mit Synonymen (z. B. sherpa / fur lined / teddy / fleece lined, zip hoodie / Kapuzenjacke) und Ära-Begriffen
  (y2k, 2000s, vintage). Die besten zuerst. Markenname immer drin lassen.
- typos: 3–6 realistische Tippfehler von Verkäufern (z. B. "holister", "abercombie", "abercrombie and fitch").
- chinese: 3–5 Suchbegriffe auf Chinesisch für Taobao/Weidian.
Nur Suchbegriffe, keine Erklärungen."""


def expand(query: str) -> Expansion:
    key = "expand:" + query.strip().lower()
    if cached := db.cache_get(key, 7 * 24 * 3600):
        return Expansion(**cached)
    if not config.ANTHROPIC_API_KEY:
        return _fallback(query)
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)  # explizit: nur der Key aus .env
        kwargs = dict(model=config.CLAUDE_MODEL, max_tokens=4000,
                      output_config={"effort": "low"},
                      messages=[{"role": "user", "content": PROMPT.format(q=query)}],
                      output_format=Expansion)
        resp = client.messages.parse(**kwargs)
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return _fallback(query)
        exp = resp.parsed_output
        if query not in exp.variants:
            exp.variants.insert(0, query)
        db.cache_set(key, exp.model_dump())
        return exp
    except Exception as e:
        log.warning("Claude-Erweiterung fehlgeschlagen, nutze Fallback: %s", e)
        return _fallback(query)
