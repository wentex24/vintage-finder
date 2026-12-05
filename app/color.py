"""Farbe erkennen und streng vergleichen.

Ziel: Wer einen blauen Hoodie sucht (per Suchwort „blau“ oder per Vorbildfoto), bekommt keinen grauen angezeigt.

Woher die Zielfarbe kommt (in dieser Reihenfolge):
  1. Farbwort in der Suche („Hollister Hoodie blau“)
  2. Vorbildfoto – Farbe per CLIP erkannt
Farbe eines Treffers:
  1. Farbwort im Titel (sicherer als das Foto, wenn vorhanden)
  2. Foto – CLIP vergleicht das Bild mit „ein blauer Hoodie“, „ein grauer Hoodie“ … und nimmt die beste Farbe

Ausgeblendet wird nur, wenn die Farbe des Treffers klar erkannt ist und nicht zur Zielfarbe passt.
Unklare Fälle (Farbe nicht sicher erkennbar) bleiben drin, bekommen aber den Hinweis „Farbe unsicher“.
"""
import re

import numpy as np

from . import images

# Familie -> (Anzeige, englischer Name für CLIP, Wörter in Titeln/Suchen)
COLORS = {
    "schwarz": ("Schwarz", "black", "schwarz black noir nero czarn zwart svart negro"),
    "weiss": ("Weiß", "white", "weiß weiss white blanc bianco biał wit vit blanco cream creme ecru offwhite off-white"),
    "grau": ("Grau", "grey", "grau grey gray gris grigio szar grijs heather anthrazit anthracite charcoal meliert"),
    "blau": ("Blau", "light blue", "blau blue bleu blu niebiesk blauw blå azul hellblau lightblue skyblue babyblue royal"),
    "navy": ("Dunkelblau", "navy blue", "navy dunkelblau marine darkblue dark-blue granat"),
    "rot": ("Rot", "red", "rot red rouge rosso czerwon rood röd rojo burgundy bordeaux weinrot maroon"),
    "gruen": ("Grün", "green", "grün gruen green vert verde zielon groen grön olive oliv khaki mint sage"),
    "gelb": ("Gelb", "yellow", "gelb yellow jaune giallo żółt geel gul amarillo mustard senf"),
    "orange": ("Orange", "orange", "orange arancione pomarańcz oranje naranja"),
    "rosa": ("Rosa", "pink", "rosa pink rose różow roze"),
    "lila": ("Lila", "purple", "lila purple violett violet viola fiolet paars lavender flieder"),
    "braun": ("Braun", "brown", "braun brown marron marrone brąz bruin brun mocha chocolate camel"),
    "beige": ("Beige", "beige", "beige sand taupe tan stone oatmeal hafer"),
}
# Familien, die man als „gleich“ durchgehen lässt
NEAR = {frozenset(p) for p in (("blau", "navy"), ("beige", "braun"), ("beige", "weiss"))}

_WORD = {}
for fam, (_, _, words) in COLORS.items():
    for w in words.split():
        _WORD[w] = fam

GARMENTS = {
    "hoodie": "hoodie", "kapuzenpullover": "hoodie", "kapuzenjacke": "zip-up hoodie", "zip": "zip-up hoodie",
    "pullover": "sweater", "sweater": "sweater", "sweatshirt": "sweatshirt", "pulli": "sweater", "strick": "knit sweater",
    "jacke": "jacket", "jacket": "jacket", "bomber": "bomber jacket", "weste": "vest", "mantel": "coat",
    "shirt": "t-shirt", "t-shirt": "t-shirt", "tshirt": "t-shirt", "polo": "polo shirt", "hemd": "shirt",
    "jeans": "jeans", "hose": "pants", "jogger": "sweatpants", "shorts": "shorts", "cap": "cap", "mütze": "beanie",
}

_PROMPT_CACHE: dict[str, np.ndarray] = {}


def same(a: str, b: str) -> bool:
    return a == b or frozenset((a, b)) in NEAR


def label(fam: str | None) -> str:
    return COLORS[fam][0] if fam in COLORS else ""


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zäöüßąćęłńóśźż\-]+", (text or "").lower())


# Chinesische Farbnamen (Doppelfit/Weidian-Varianten wie „天蓝色“ = himmelblau). Längere zuerst prüfen.
ZH = [("橘", "orange"), ("燕麦", "beige"), ("深蓝", "navy"), ("藏青", "navy"), ("藏蓝", "navy"), ("天蓝", "blau"), ("浅蓝", "blau"), ("宝蓝", "blau"),
      ("雾霾蓝", "blau"), ("蓝", "blau"), ("黑", "schwarz"), ("白", "weiss"), ("米白", "weiss"), ("杏", "beige"),
      ("米", "beige"), ("卡其", "beige"), ("灰", "grau"), ("红", "rot"), ("酒红", "rot"), ("绿", "gruen"),
      ("军绿", "gruen"), ("黄", "gelb"), ("橙", "orange"), ("粉", "rosa"), ("紫", "lila"), ("棕", "braun"),
      ("咖", "braun"), ("驼", "braun")]


def from_zh(text: str) -> str | None:
    """Erste Farbe im chinesischen Variantennamen (vor einer Klammer = Hauptfarbe, „【深蓝标“ = nur das Etikett)."""
    main = re.split(r"[【\[(（]", text or "")[0]
    for src in (main, text or ""):
        best = None
        for zh, fam in sorted(ZH, key=lambda x: -len(x[0])):
            i = src.find(zh)
            if i >= 0 and (best is None or i < best[0]):
                best = (i, fam)
        if best:
            return best[1]
    return None


def from_text(text: str) -> str | None:
    """Farbe aus Suchwort oder Titel. Mehrere verschiedene Farben im Titel -> unklar (None)."""
    if re.search(r"[一-鿿]", text or ""):
        return from_zh(text)
    fams = set()
    for w in _words(text):
        f = _WORD.get(w) or next((fam for k, fam in _WORD.items() if len(k) >= 5 and w.startswith(k)), None)             or next((fam for k, fam in _WORD.items() if len(k) >= 4 and len(w) > len(k) + 2 and w.endswith(k)), None)  # dunkelgrau, weinrot
        if f:
            fams.add(f)
    if len(fams) == 1:
        return fams.pop()
    if len(fams) == 2 and frozenset(fams) in NEAR:
        return sorted(fams)[0]
    return None


def garment(text: str) -> str:
    for w in _words(text):
        if w in GARMENTS:
            return GARMENTS[w]
    return "piece of clothing"


def strip_colors(text: str) -> str:
    return " ".join(w for w in (text or "").split() if not from_text(w))


def _prompts(garm: str) -> np.ndarray | None:
    if garm not in _PROMPT_CACHE:
        vecs = [images.embed_text(f"a photo of a {en} {garm}") for _, en, _ in COLORS.values()]
        if any(v is None for v in vecs):
            return None
        _PROMPT_CACHE[garm] = np.stack(vecs)
    return _PROMPT_CACHE[garm]


def from_image(vec, garm: str) -> tuple[str | None, float]:
    """(Familie, Sicherheit 0..1) per CLIP-Zero-Shot. None, wenn kein Bild/Modell."""
    if vec is None:
        return None, 0.0
    P = _prompts(garm)
    if P is None:
        return None, 0.0
    logits = 100.0 * (P @ np.asarray(vec, dtype=np.float32))
    p = np.exp(logits - logits.max())
    p /= p.sum()
    fams = list(COLORS)
    # nahe Familien zusammenzählen (blau+navy usw.), damit sie sich nicht gegenseitig die Sicherheit klauen
    i = int(p.argmax())
    best = fams[i]
    conf = float(sum(p[j] for j, f in enumerate(fams) if same(f, best)))
    return best, conf


# Auf Fotos kaum unterscheidbar (Licht, Handyfotos) – bei reiner Bild-Erkennung als „gleich“ werten
FUZZY = NEAR | {frozenset(p) for p in (("schwarz", "navy"), ("grau", "schwarz"), ("grau", "weiss"), ("grau", "navy"))}


def fuzzy(a: str, b: str) -> bool:
    return a == b or frozenset((a, b)) in FUZZY


def from_photo(vec, path, garm: str) -> str | None:
    """Farbe aus dem Foto nur, wenn Pixel-Analyse UND CLIP sich (unscharf) einig sind."""
    p, share = from_pixels(path) if path else (None, 0.0)
    f, conf = from_image(vec, garm)
    if p and f and fuzzy(p, f) and share >= 0.4:
        return p if p == f else (f if conf >= 0.6 else p)
    return None


def target(query: str, ref_vec, ref_path=None) -> tuple[str | None, str]:
    """Zielfarbe der Suche + woher sie kommt."""
    t = from_text(query)
    if t:
        return t, "Suchwort"
    if ref_vec is not None or ref_path:
        f = from_photo(ref_vec, ref_path, garment(query))
        if f:
            return f, "Vorbildfoto"
    return None, ""


def check(target_fam: str | None, title: str, vec, path, query: str, variants: list[str] | None = None) -> dict:
    res = _check(target_fam, title, vec, path, query, variants)
    res["target"] = target_fam
    return res


def _check(target_fam, title, vec, path, query, variants=None) -> dict:
    """{"color", "label", "ok", "why", "variants"}.
    ok=False -> klar andere Farbe (ausblenden). ok=None -> nicht sicher. ok=True -> passt.
    variants: Farbnamen der Varianten (z. B. Doppelfit), dann zählt, ob eine passende Variante existiert."""
    if variants:
        fams = [from_text(v) for v in variants]
        if target_fam:
            hit = [v for v, f in zip(variants, fams) if f and same(f, target_fam)]
            if hit:
                return {"color": target_fam, "label": label(target_fam), "ok": True, "variants": hit,
                        "why": f"Gibt es in {label(target_fam)} ({len(hit)} passende Variante(n))"}
            if any(fams):
                have = sorted({label(f) for f in fams if f})
                return {"color": None, "label": "", "ok": False, "variants": [],
                        "why": f"Nicht in {label(target_fam)} – nur: {', '.join(have)}"}
        have = sorted({label(f) for f in fams if f})
        return {"color": None, "label": " / ".join(have[:4]), "ok": True if have else None, "variants": [],
                "why": "Farben: " + ", ".join(have) if have else "Farbe nicht erkennbar"}
    t_fam = from_text(title)
    if t_fam:
        fam, src, strict = t_fam, "Titel", True
    else:
        fam, src, strict = from_photo(vec, path, garment(query)), "Foto", False
    if not fam:
        return {"color": None, "label": "", "ok": None, "why": "Farbe nicht sicher erkennbar"}
    res = {"color": fam, "label": label(fam), "why": f"Farbe laut {src}: {label(fam)}"}
    if not target_fam:
        res["ok"] = True
    elif (same if strict else fuzzy)(fam, target_fam):
        res["ok"] = True
    else:
        res["ok"] = False
        res["why"] += f" – gesucht ist {label(target_fam)}"
    return res


# ---------- Pixel-Analyse (zuverlässiger als CLIP bei Schwarz/Navy/Grau) ----------
def _family_of_rgb(rgb) -> str:
    import colorsys
    r, g, b = [x / 255 for x in rgb]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.20:
        return "navy" if (200 <= h <= 260 and s > 0.35 and v > 0.12) else "schwarz"
    if s < 0.16 or (s < 0.24 and v < 0.45):
        if v > 0.84:
            return "weiss"
        return "schwarz" if v < 0.28 else "grau"
    if v > 0.8 and s < 0.3 and 20 <= h <= 60:
        return "beige"
    if h < 12 or h >= 340:
        return "rosa" if (s < 0.5 and v > 0.7) else "rot"
    if h < 40:
        if v < 0.55:
            return "braun"
        return "beige" if s < 0.45 else "orange"
    if h < 68:
        return "beige" if s < 0.4 else ("braun" if v < 0.5 else "gelb")
    if h < 170:
        return "gruen"
    if h < 200:
        return "blau" if v > 0.35 else "navy"
    if h < 255:
        return "navy" if v < 0.42 else "blau"
    if h < 290:
        return "lila"
    return "rosa" if v > 0.6 else "lila"


def from_pixels(path) -> tuple[str | None, float]:
    """Hauptfarbe des Kleidungsstücks: Bildmitte, Hintergrund (Farbe am Rand) rausrechnen, größter Farbcluster.
    Rückgabe (Familie, Anteil 0..1 des größten Clusters an der Fläche ohne Hintergrund)."""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB").resize((96, 96))
    except Exception:
        return None, 0.0
    a = np.asarray(im, dtype=np.float32)
    border = np.concatenate([a[:6].reshape(-1, 3), a[-6:].reshape(-1, 3), a[:, :6].reshape(-1, 3), a[:, -6:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    c = a[19:77, 24:72].reshape(-1, 3)  # Bildmitte
    fg = c[np.linalg.norm(c - bg, axis=1) > 38]
    if len(fg) < len(c) * 0.15:  # Kleidungsstück hat fast dieselbe Farbe wie der Hintergrund
        fg = c
    # kleines k-means (k=3) auf den Vordergrund-Pixeln
    rng = np.random.default_rng(0)
    cent = fg[rng.choice(len(fg), 3, replace=False)] if len(fg) >= 3 else fg
    for _ in range(8):
        lab = np.argmin(((fg[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
        cent = np.array([fg[lab == k].mean(0) if (lab == k).any() else cent[k] for k in range(len(cent))])
    counts = np.bincount(lab, minlength=len(cent))
    fams: dict[str, float] = {}
    for k in range(len(cent)):
        f = _family_of_rgb(cent[k])
        fams[f] = fams.get(f, 0) + counts[k] / len(fg)
    best = max(fams, key=fams.get)
    return best, float(fams[best])
