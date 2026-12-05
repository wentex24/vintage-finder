"""Kurze Kauf-Empfehlung pro Suche: was sich am meisten lohnt, mit kleiner Abwägung.

Ohne KI, nur aus den Scores – nachvollziehbar und kostenlos. Grundlage sind nur die Funde, die der strenge Filter
durchlässt (also wirklich gleich aussehen).
  - „Beste Wahl“: höchste Gesamtnote unter den Funden mit bekanntem Preis
  - „Günstigste“: niedrigster Endpreis (inkl. Versand), wenn er nicht schon die beste Wahl ist
  - „Replika-Alternative“: günstigste verfügbare Replika, falls es welche gibt
"""
import statistics
import time

from . import scoring


def _eur(it) -> float | None:
    if it.get("replica"):
        return ((it.get("extra") or {}).get("cost") or {}).get("total_eur")
    return scoring.total_eur(it)


def _fmt(x: float) -> str:
    return f"{x:,.0f} €".replace(",", ".") if x >= 100 else f"{x:.0f} €"


def _sc(it, k):
    return ((it.get("scores") or {}).get(k) or {}).get("value")


def _reason(it, med) -> str:
    bits = []
    m = _sc(it, "match")
    if m is not None:
        bits.append("sieht fast identisch aus" if m >= 85 else "sieht sehr ähnlich aus")
    p = _eur(it)
    if p is not None and med:
        d = round((p - med) / med * 100)
        if d <= -10:
            bits.append(f"{-d} % unter dem üblichen Preis")
        elif d >= 10:
            bits.append(f"{d} % über dem üblichen Preis")
        else:
            bits.append("fairer Preis")
    s = _sc(it, "seller")
    if s is not None and s >= 70:
        bits.append("guter Verkäufer")
    c = _sc(it, "condition")
    if c is not None and c >= 75:
        bits.append("guter Zustand")
    sh = ((it.get("scores") or {}).get("shop") or {})
    if sh.get("light") == "rot":
        bits.append("Achtung: Shop wirkt unseriös")
    return ", ".join(bits[:3]).capitalize() or "Höchste Gesamtnote"


def build(items: list[dict], search: dict) -> dict | None:
    if not items:
        return None
    orig = [i for i in items if not i.get("replica")]
    reps = [i for i in items if i.get("replica") and (i.get("extra") or {}).get("available") is not False]
    priced = [i for i in orig if _eur(i) is not None]
    prices = [_eur(i) for i in priced]
    med = statistics.median(prices) if len(prices) >= 3 else None
    picks, text = [], []

    best_pool = priced or orig
    best = max(best_pool, key=lambda i: i.get("total") or 0) if best_pool else None
    if best:
        picks.append({"id": best["id"], "tag": "Beste Wahl", "why": _reason(best, med)})
    cheap = min(priced, key=_eur) if priced else None
    if cheap and best and cheap["id"] != best["id"]:
        diff = _eur(best) - _eur(cheap) if _eur(best) is not None else None
        why = "Günstigster passender Fund" + (f" – {_fmt(diff)} weniger als die beste Wahl" if diff and diff > 0 else "")
        sh = ((cheap.get("scores") or {}).get("shop") or {})
        if sh.get("light") == "rot":
            why += ", aber der Shop wirkt unseriös"
        picks.append({"id": cheap["id"], "tag": "Günstigste", "why": why})
    rep = min(reps, key=lambda i: _eur(i) or 1e9) if reps else None
    if rep:
        rp = _eur(rep)
        picks.append({"id": rep["id"], "tag": "Replika-Alternative",
                      "why": (f"ca. {_fmt(rp)} bis zu dir" if rp else "Preis beim Supplier") + " – kein Original, nur für dich"})

    # Abwägung in ganzen Sätzen
    text.append(f"{len(items)} Fund{'e' if len(items) != 1 else ''} sehen wirklich gleich aus"
                + (f" ({len(reps)} davon Replikas)" if reps else "") + ".")
    if len(prices) == 1:
        text.append(f"Nur ein Fund hat einen Preis in der Vorschau: {_fmt(prices[0])}.")
    elif prices:
        text.append(f"Preise der Originale: {_fmt(min(prices))} bis {_fmt(max(prices))}"
                    + (f", üblich sind etwa {_fmt(med)}" if med else "") + " (inkl. Versand, soweit bekannt).")
    no_price = len(orig) - len(priced)
    if no_price:
        text.append(f"Bei {no_price} Fund{'en' if no_price != 1 else ''} (Vinted, Kleinanzeigen, Depop, Grailed) zeigt Google keinen Preis – "
                    "den siehst du erst im Inserat. Darum zählt dort vor allem, wie gleich es aussieht.")
        # Ohne Preise: die am besten passenden Funde ohne Preis als Tipp dazunehmen
        top_np = sorted([i for i in orig if _eur(i) is None], key=lambda i: -(i.get("total") or 0))[:2]
        for i in top_np:
            if all(p["id"] != i["id"] for p in picks):
                picks.append({"id": i["id"], "tag": "Am ähnlichsten", "why": _reason(i, None) + " – Preis im Inserat prüfen"})
    if best and cheap and best["id"] != cheap["id"] and _eur(best) and _eur(cheap):
        text.append(f"Abwägung: Die beste Wahl kostet {_fmt(_eur(best) - _eur(cheap))} mehr als die günstigste, "
                    f"ist aber insgesamt besser bewertet ({round(best.get('total') or 0)} statt {round(cheap.get('total') or 0)} Punkte).")
    if rep and prices and _eur(rep):
        d = min(prices) - _eur(rep)
        if d > 0:
            text.append(f"Die Replika wäre {_fmt(d)} billiger als das günstigste Original – dafür eben kein Original.")
    new = [i for i in items if time.time() - (i.get("first_seen") or 0) < 26 * 3600]
    if new and len(new) < len(items):
        text.append(f"{len(new)} davon neu seit dem letzten Lauf.")

    head = "Lohnt sich am meisten" if best else "Zusammenfassung"
    return {"headline": head, "text": text, "picks": picks}
