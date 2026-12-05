"""Zentrale Konfiguration. Alle Schlüssel kommen aus .env – nie aus dem Code."""
from pathlib import Path
import os
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
# Bewusst NUR aus .env lesen – nicht aus Windows-Umgebungsvariablen, damit nie ein
# fremder/alter Key unbemerkt benutzt (und abgerechnet) wird.
_ENV = {k: v or "" for k, v in dotenv_values(ROOT / ".env").items()}

DATA = Path(os.getenv("VF_DATA") or ROOT / "data")  # VF_DATA nur für Tests
IMG_DIR = DATA / "img"
UPLOAD_DIR = DATA / "uploads"
DB_PATH = DATA / "vintage.db"
REF_DIR = ROOT / "referenzen"
STATIC = Path(__file__).resolve().parent / "static"

for d in (DATA, IMG_DIR, UPLOAD_DIR, REF_DIR):
    d.mkdir(parents=True, exist_ok=True)


def env(name: str, default: str = "") -> str:
    # Test-Overrides (PORT/HOST) dürfen aus der Prozess-Umgebung kommen, Keys nie.
    if name in ("PORT", "HOST") and os.getenv(name):
        return os.environ[name]
    # Auf GitHub gibt es keine .env – dort kommen die Keys verschlüsselt aus „Secrets“ als Umgebungsvariable.
    return (_ENV.get(name) or (os.getenv(name) if os.getenv("GITHUB_ACTIONS") == "true" else "") or default).strip()


EDITABLE = ("SERPAPI_KEY", "EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "ANTHROPIC_API_KEY", "ETSY_API_KEY",
            "ETSY_SHARED_SECRET", "NTFY_TOPIC", "DOPPELFIT_URL")


def reload():
    """Liest .env neu ein – so wirken Schlüssel, die im Dashboard gespeichert wurden, sofort."""
    global _ENV, SERPAPI_KEY, EBAY_CLIENT_ID, EBAY_CLIENT_SECRET, EBAY_MARKETPLACE, ANTHROPIC_API_KEY, CLAUDE_MODEL
    global ETSY_API_KEY, ETSY_SHARED_SECRET, DOPPELFIT_URL, NTFY_TOPIC, NTFY_SERVER, LENS_TEMP_UPLOAD
    _ENV = {k: v or "" for k, v in dotenv_values(ROOT / ".env").items()}
    SERPAPI_KEY = env("SERPAPI_KEY")
    EBAY_CLIENT_ID = env("EBAY_CLIENT_ID")
    EBAY_CLIENT_SECRET = env("EBAY_CLIENT_SECRET")
    EBAY_MARKETPLACE = env("EBAY_MARKETPLACE", "EBAY_DE")
    ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
    CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-opus-5-5")
    ETSY_API_KEY = env("ETSY_API_KEY")
    ETSY_SHARED_SECRET = env("ETSY_SHARED_SECRET")
    DOPPELFIT_URL = env("DOPPELFIT_URL")
    NTFY_TOPIC = env("NTFY_TOPIC")
    NTFY_SERVER = env("NTFY_SERVER", "https://ntfy.sh")
    # Google Lens braucht eine öffentlich erreichbare Bild-URL. Lokale Bilder werden dafür
    # kurz (1 Stunde, danach automatisch gelöscht) bei litterbox.catbox.moe hochgeladen.
    # Auf "0" setzen, wenn du das nicht willst – dann läuft Lens nur mit Bild-URLs.
    LENS_TEMP_UPLOAD = env("LENS_TEMP_UPLOAD", "1") == "1"


def save_keys(values: dict) -> None:
    """Schreibt Schlüssel in .env (bestehende Zeilen werden ersetzt, Rest bleibt unverändert)."""
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    todo = {}
    for k, v in values.items():
        if k not in EDITABLE:
            continue
        v = "".join(ch for ch in str(v or "") if ch.isprintable()).strip().replace('"', "")
        todo[k] = v
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if name in todo:
            lines[i] = f"{name}={todo.pop(name)}"
    lines += [f"{k}={v}" for k, v in todo.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    reload()


reload()
HOST = env("HOST", "127.0.0.1")
PORT = int(env("PORT", "8000") or 8000)

USER_AGENT = "VintageFinder/0.1 (privates, nicht-kommerzielles Such-Tool; liest nur oeffentliche Daten)"


def key_status() -> dict:
    return {
        "SERPAPI_KEY": bool(SERPAPI_KEY),
        "EBAY_CLIENT_ID": bool(EBAY_CLIENT_ID and EBAY_CLIENT_SECRET),
        "ANTHROPIC_API_KEY": bool(ANTHROPIC_API_KEY),
        "NTFY_TOPIC": bool(NTFY_TOPIC),
        "ETSY_API_KEY": bool(ETSY_API_KEY and ETSY_SHARED_SECRET),
        "DOPPELFIT_URL": bool(DOPPELFIT_URL),
    }
