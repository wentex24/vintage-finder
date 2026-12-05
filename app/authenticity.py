"""Echtheitsprüfung per Claude-Bildanalyse gegen authenticity_rules.md.

Kosten (claude-opus-5-5, ca.): 6 Fotos + Regeln ≈ 10–14k Eingabe-Token + ~1k Ausgabe ≈ 6–8 Cent pro Prüfung.
"""
import base64
import json
import logging
from typing import Literal

from pydantic import BaseModel

from . import db
from . import config
from .config import IMG_DIR, ROOT

log = logging.getLogger("authenticity")
RULES = ROOT / "authenticity_rules.md"


class Finding(BaseModel):
    feature: str          # z. B. "Nacken-Tag", "Logo-Stickerei", "Waschzettel"
    observation: str      # was auf den Fotos zu sehen ist
    assessment: Literal["spricht für echt", "spricht für Fälschung", "neutral", "nicht sichtbar"]


class AuthResult(BaseModel):
    score: int                                   # 0 = sicher Fälschung, 100 = sicher echt
    confidence: Literal["hoch", "mittel", "niedrig"]
    tag_photos_present: bool                     # Nacken-Tag oder Waschzettel gut lesbar fotografiert?
    era_fit: str                                 # passt der Stil zu ca. 2000–2012?
    findings: list[Finding]
    summary: str                                 # 1–2 Sätze auf Deutsch


SYSTEM = """Du prüfst Fotos von Second-Hand-Kleidung (Hollister / Abercrombie & Fitch, Ära ca. 2000–2012) auf Echtheit.
Arbeite nur mit dem, was auf den Fotos wirklich zu sehen ist, und mit den Merkmalen aus der Regeldatei unten.
Regeln:
- Erfinde keine Merkmale. Was in der Regeldatei als "nicht belegt" steht, ist kein Beweis.
- Kein gut lesbares Tag- oder Waschzettel-Foto → tag_photos_present=false, confidence="niedrig" und score zwischen 35 und 65,
  außer es gibt eindeutige Fälschungs-Zeichen (z. B. Rechtschreibfehler im Logo).
- Hohe Scores (>80) nur bei mehreren gut sichtbaren, stimmigen Merkmalen. Klare Fälschungszeichen → <25.
- Herstellungsland allein entscheidet nichts. Stockfotos/Katalogbilder statt echter Fotos: in summary erwähnen.
- Antworte auf Deutsch.

=== Regeldatei authenticity_rules.md ===
{rules}"""


def _image_blocks(local_urls: list[str], limit: int = 8):
    blocks = []
    for u in local_urls[:limit]:
        p = IMG_DIR / u.rsplit("/", 1)[-1]
        if p.exists():
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                       "data": base64.standard_b64encode(p.read_bytes()).decode()}})
    return blocks


def check(item: dict) -> dict:
    """Prüft einen Artikel. Gibt den Score-Eintrag {value, why, uncertain, details} zurück."""
    if item.get("replica"):
        return {"value": 0, "why": "Replika – kein Original"}
    if not config.ANTHROPIC_API_KEY:
        return {"value": None, "why": "ANTHROPIC_API_KEY fehlt in .env", "uncertain": True}
    imgs = _image_blocks(item.get("images") or [])
    if not imgs:
        return {"value": None, "why": "keine Fotos lokal vorhanden", "uncertain": True}
    import anthropic
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    text = (f"Angebot: {item.get('title')}\nQuelle: {item.get('domain')}\n"
            f"Zustand laut Verkäufer: {item.get('condition_text') or '–'}\n"
            f"Beschreibung: {(item.get('extra') or {}).get('snippet') or '–'}\n"
            f"Es folgen {len(imgs)} Fotos des Angebots. Prüfe die Echtheit.")
    try:
        resp = client.messages.parse(
            model=config.CLAUDE_MODEL, max_tokens=6000, output_config={"effort": "medium"},
            system=[{"type": "text", "text": SYSTEM.format(rules=RULES.read_text(encoding="utf-8")),
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": imgs + [{"type": "text", "text": text}]}],
            output_format=AuthResult)
    except Exception as e:
        log.warning("Echtheitsprüfung fehlgeschlagen: %s", e)
        return {"value": None, "why": f"Prüfung fehlgeschlagen: {str(e)[:120]}", "uncertain": True}
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return {"value": None, "why": "KI hat die Prüfung abgelehnt", "uncertain": True}
    r = resp.parsed_output
    uncertain = (not r.tag_photos_present) or r.confidence == "niedrig"
    why = r.summary
    if not r.tag_photos_present:
        why = "UNSICHER – keine lesbaren Tag-/Etikett-Fotos. " + why
    return {"value": max(0, min(100, r.score)), "why": why, "uncertain": uncertain,
            "details": {"confidence": r.confidence, "era_fit": r.era_fit,
                        "findings": [f.model_dump() for f in r.findings]}}


def check_and_store(item_id: int) -> dict:
    with db.conn() as c:
        row = c.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if not row:
        return {}
    item = db.row_to_item(row)
    res = check(item)
    sc = item["scores"] or {}
    sc["authenticity"] = res
    with db.conn() as c:
        c.execute("UPDATE items SET scores=? WHERE id=?", (json.dumps(sc), item_id))
    return res
