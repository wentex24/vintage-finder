"""Bild-Cache, Dubletten-Hash (dHash) und lokale CLIP-Embeddings (ONNX über fastembed)."""
import asyncio
import hashlib
import io
import logging
import threading
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageOps

from .config import IMG_DIR, USER_AGENT

log = logging.getLogger("images")
MAX_SIDE = 900


def _name(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg"


def local_url(path: Path) -> str:
    return "/img/" + path.name


async def fetch(client: httpx.AsyncClient, url: str) -> Path | None:
    """Lädt ein Bild einmal herunter und speichert eine verkleinerte Kopie lokal."""
    if not url or not url.startswith("http"):
        return None
    out = IMG_DIR / _name(url)
    if out.exists():
        return out
    try:
        r = await client.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
            return None
        save_bytes(r.content, out)
        return out
    except Exception as e:  # Bild nicht ladbar -> Treffer bleibt, nur ohne lokales Bild
        log.debug("img fail %s %s", url, e)
        return None


def save_bytes(data: bytes, out: Path) -> Path:
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    im.save(out, "JPEG", quality=85)
    return out


async def fetch_many(client, urls: list[str], limit: int = 8) -> list[tuple[str, Path]]:
    urls = [u for u in dict.fromkeys(urls) if u][:limit]
    paths = await asyncio.gather(*(fetch(client, u) for u in urls))
    return [(u, p) for u, p in zip(urls, paths) if p]


def dhash(path: Path, size: int = 8) -> str:
    im = Image.open(path).convert("L").resize((size + 1, size), Image.LANCZOS)
    a = np.asarray(im, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return "%016x" % int("".join("1" if b else "0" for b in bits), 2)


def hamming(a: str, b: str) -> int:
    if not a or not b:
        return 64
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ---------- CLIP ----------
_clip_lock = threading.Lock()
_img_model = None
_txt_model = None
CLIP_ERROR = ""


def _models():
    global _img_model, _txt_model, CLIP_ERROR
    with _clip_lock:
        if _img_model is None and not CLIP_ERROR:
            try:
                from fastembed import ImageEmbedding, TextEmbedding
                _img_model = ImageEmbedding("Qdrant/clip-ViT-B-32-vision")
                _txt_model = TextEmbedding("Qdrant/clip-ViT-B-32-text")
            except Exception as e:
                CLIP_ERROR = f"CLIP nicht verfügbar: {e}"
                log.warning(CLIP_ERROR)
    return _img_model, _txt_model


def _norm(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def embed_images(paths: list[Path]) -> list[np.ndarray | None]:
    m, _ = _models()
    if not m or not paths:
        return [None] * len(paths)
    try:
        return [_norm(v) for v in m.embed([str(p) for p in paths])]
    except Exception as e:
        log.warning("embed fail %s", e)
        return [None] * len(paths)


def embed_text(text: str) -> np.ndarray | None:
    _, t = _models()
    if not t:
        return None
    return _norm(next(iter(t.embed([text]))))


def to_blob(v):
    return None if v is None else np.asarray(v, dtype=np.float32).tobytes()


def from_blob(b):
    return None if not b else np.frombuffer(b, dtype=np.float32)
