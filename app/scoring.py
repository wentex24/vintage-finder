"""Scores 0–100, jeder mit kurzer Begründung. None = nicht bewertbar (zählt nicht in die Summe)."""
import math
import re
import statistics

import numpy as np

# grobe Umrechnung nur für den Preisvergleich (keine Live-Kurse)
FX = {"EUR": 1.0, "USD": 0.92, "GBP": 1.17, "PLN": 0.23, "CHF": 1.05, "CNY": 0.13, "SEK": 0.088, "DKK": 0.134}


def to_eur(price, cur):
    if price is None:
        return None
    return price * FX.get((cur or "EUR").upper(), 1.0)


def total_eur(item):
    p = to_eur(item.get("price"), item.get("currency"))
    if p is None:
        return None
    return p + (to_eur(item.get("shipping"), item.get("currency")) or 0)


def _clamp(x):
    return int(max(0, min(100, round(x))))


def _tokens(s):
    return {t for t in re.findall(r"[a-zäöüß0-9&]+", (s or "").lower()) if len(t) > 1}


def match(item_vec, ref_vec, text_vec, query, title):
    parts, why = [], []
    if item_vec is not None and ref_vec is not None:
        sim = float(np.dot(item_vec, ref_vec))
        s = _clamp((sim - 0.55) / (0.92 - 0.55) * 100)
        parts.append((0.7, s))
        why.append(f"Bildähnlichkeit zum Suchbild {sim:.2f} → {s}")
    if item_vec is not None and text_vec is not None:
        sim = float(np.dot(item_vec, text_vec))
        s = _clamp((sim - 0.22) / (0.44 - 0.22) * 100)  # an echten Suchergebnissen kalibriert: 0.27 = daneben, 0.34–0.41 = passt
        parts.append((0.3 if ref_vec is not None else 0.6, s))
        why.append(f"Bild passt zum Suchtext {sim:.2f} → {s}")
    q = _tokens(query)
    if q:
        hit = q & _tokens(title)
        s = _clamp(len(hit) / len(q) * 100)
        parts.append((0.2 if parts else 1.0, s))
        why.append(f"Titel enthält {len(hit)}/{len(q)} Suchwörter")
    if not parts:
        return None, "keine Daten"
    if item_vec is None:  # kein Bild: Titel allein ist ein schwaches Signal
        return _clamp(parts[0][1] * 0.6), "kein Bild – nur Titelvergleich (gedeckelt); " + "; ".join(why)
    w = sum(p[0] for p in parts)
    return _clamp(sum(a * b for a, b in parts) / w), "; ".join(why)


def deal(item, peers_eur: list[float]):
    p = total_eur(item)
    if p is None:
        return None, "Preis unbekannt"
    peers = [x for x in peers_eur if x and x > 0]
    if len(peers) < 4:
        return None, f"zu wenige Vergleichspreise ({len(peers)})"
    med = statistics.median(peers)
    s = _clamp(50 + (med - p) / med * 60)
    ship = " inkl. Versand" if item.get("shipping") else ""
    return s, f"{p:.0f} €{ship} vs. Median {med:.0f} € aus {len(peers)} Treffern"


def seller(item):
    sl = item.get("seller") or {}
    pct, cnt = sl.get("feedback_pct"), sl.get("feedback_count")
    if pct is None and cnt is None:
        return None, "nicht öffentlich sichtbar"
    pct = pct if pct is not None else 98
    cnt = cnt or 0
    base = _clamp((pct - 90) * 10)
    vol = min(1.0, math.log10(cnt + 1) / 2.5)
    s = _clamp(base * (0.4 + 0.6 * vol))
    return s, f"{pct:.1f} % positiv, {cnt} Bewertungen"


COND = [
    (r"neu mit etikett|new with tags|nwt|neuf avec étiquette|nuovo con cartellino", 95, "neu mit Etikett"),
    (r"\bneu\b|brand new|new without|neuf|nuovo", 88, "neu"),
    (r"wie neu|like new|sehr gut|very good|excellent|très bon|ottime", 80, "sehr gut"),
    (r"\bgut\b|good|bon état|buono", 65, "gut"),
    (r"getragen|used|pre-owned|gebraucht|occasion|usato", 58, "gebraucht"),
    (r"fleck|stain|loch|hole|defekt|damaged|abgenutzt|pilling|fusseln|tache|macchia|riss|tear", 30, "Mängel erwähnt"),
]


def condition(item):
    text = f"{item.get('condition_text') or ''} {item.get('title') or ''} {(item.get('extra') or {}).get('snippet') or ''}".lower()
    found = [(s, lbl) for rx, s, lbl in COND if re.search(rx, text)]
    if not found:
        return None, "keine Angabe"
    s, lbl = min(found)  # schlechteste Angabe zählt
    return s, f"aus Beschreibung: {lbl}"


def total(scores: dict, weights: dict):
    num = den = 0.0
    for k, w in weights.items():
        v = (scores.get(k) or {}).get("value")
        if v is not None and w:
            num += v * w
            den += w
    return round(num / den, 1) if den else None
