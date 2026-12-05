"""Strenger Filter: nur Treffer zeigen, die fast 1:1 dem Gesuchten entsprechen.

Ausgeblendet wird, wenn
  - die Farbe klar eine andere ist (siehe color.py), oder
  - die Übereinstimmung zu niedrig ist (mit Vorbildfoto strenger, weil der Bildvergleich dann verlässlich ist), oder
  - bei Replika-Artikeln (Doppelfit) keine Variante in der gesuchten Farbe/Größe verfügbar ist.
Ausgeblendetes wird nicht gelöscht – im Dashboard/auf der Handy-Seite unter „Ausgeblendet“ einsehbar.
"""
from . import db
from .color import label

DEFAULT = {"on": True, "min_match_text": 65, "min_match_image": 72}


def settings() -> dict:
    return {**DEFAULT, **(db.get_setting("strict") or {})}


def hidden_reason(it: dict, has_ref: bool, size: str = "", cfg: dict | None = None) -> str:
    cfg = cfg or settings()
    if not cfg.get("on", True):
        return ""
    ex = it.get("extra") or {}
    col = ex.get("color") or {}
    if col.get("ok") is False:
        return col.get("why") or "andere Farbe"
    if col.get("ok") is None and col.get("target"):
        return f"Farbe nicht sicher erkennbar – gesucht ist {label(col['target'])}"
    m = ((it.get("scores") or {}).get("match") or {}).get("value")
    need = cfg["min_match_image"] if has_ref else cfg["min_match_text"]
    if m is None or m < need:
        return f"Sieht nicht gleich genug aus (Übereinstimmung {m if m is not None else '–'} von mind. {need})"
    if it.get("replica") and ex.get("available") is False:
        return "Beim Supplier gerade nicht verfügbar"
    if it.get("replica") and size and ex.get("styles"):
        ok_styles = [s for s in ex["styles"] if s.get("label") in (col.get("variants") or [s.get("label")])]
        if ok_styles and not any(size.upper() in [z.upper() for z in s.get("sizes", [])] for s in ok_styles):
            return f"Größe {size} in dieser Farbe nicht verfügbar"
    return ""
