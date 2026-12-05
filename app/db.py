"""SQLite-Zugriff. Bewusst simpel: eine Verbindung pro Aufruf, JSON-Felder als TEXT."""
import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from .config import DB_PATH

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, query TEXT NOT NULL, image TEXT,
  size TEXT, max_price REAL, country TEXT,
  interval_min INTEGER DEFAULT 60, active INTEGER DEFAULT 1,
  last_run REAL, last_status TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  search_id INTEGER, title TEXT, price REAL, currency TEXT, shipping REAL,
  url TEXT, source TEXT, domain TEXT, size TEXT, condition_text TEXT,
  seller TEXT, images TEXT, remote_images TEXT, dhash TEXT, clip BLOB,
  scores TEXT, total REAL, first_seen REAL, last_seen REAL,
  is_new INTEGER DEFAULT 1, favorite INTEGER DEFAULT 0, replica INTEGER DEFAULT 0,
  extra TEXT
);
CREATE INDEX IF NOT EXISTS ix_items_search ON items(search_id);
CREATE INDEX IF NOT EXISTS ix_items_url ON items(url);
CREATE TABLE IF NOT EXISTS locations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id INTEGER, source TEXT, domain TEXT, url TEXT UNIQUE,
  price REAL, currency TEXT, seen REAL
);
CREATE TABLE IF NOT EXISTS price_history (
  item_id INTEGER, price REAL, currency TEXT, source TEXT, seen REAL
);
CREATE TABLE IF NOT EXISTS source_state (
  name TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1, paused_until REAL DEFAULT 0,
  last_error TEXT, last_ok REAL, requests INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS shops (domain TEXT PRIMARY KEY, data TEXT, ts REAL);
"""

DEFAULT_SETTINGS = {
    "weights": {"match": 30, "authenticity": 20, "deal": 15, "seller": 10, "condition": 10, "shop": 15},
    "notify_threshold": 75,
    "max_queries_per_source": 1,   # schont das kostenlose SerpApi-Kontingent
    "default_interval_min": 1440,  # automatische Suchaufträge 1× am Tag
    "serp_monthly_budget": 240,    # Free-Plan ≈ 250 Suchen/Monat; 0 = kein Limit
    "serp_usage": {"month": "", "count": 0},
    "auth_checks_per_run": 0,      # 0 = keine automatischen Claude-Prüfungen (kostenlos-Modus)
    "auth_min_match": 60,          # nur Treffer ab diesem Match-Score automatisch prüfen
    "shop_checks_per_run": 5,      # neue Shops pro Lauf (je 2 SerpApi-Suchen)
    "china": {"fx_cny_eur": 0.13, "agent_fee_pct": 5, "domestic_cny": 12, "shipping_eur": 20},
    "agent_templates": {"LitBuy": "", "HipoBuy": ""},
}


@contextmanager
def conn():
    with _lock:
        c = sqlite3.connect(DB_PATH)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, json.dumps(v)))


def get_setting(key):
    with conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    v = json.loads(r["value"]) if r else DEFAULT_SETTINGS.get(key)
    d = DEFAULT_SETTINGS.get(key)
    if isinstance(d, dict) and isinstance(v, dict):  # neue Unterschlüssel aus Updates ergänzen
        v = {**d, **v}
    return v


def set_setting(key, value):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, json.dumps(value)))


def all_settings():
    with conn() as c:
        keys = [r["key"] for r in c.execute("SELECT key FROM settings")]
    return {k: get_setting(k) for k in set(keys) | set(DEFAULT_SETTINGS)}


def cache_get(key, max_age):
    with conn() as c:
        r = c.execute("SELECT value, ts FROM cache WHERE key=?", (key,)).fetchone()
    if r and time.time() - r["ts"] < max_age:
        return json.loads(r["value"])
    return None


def cache_set(key, value):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)", (key, json.dumps(value), time.time()))


def row_to_item(r) -> dict:
    d = dict(r)
    d.pop("clip", None)
    for k in ("seller", "images", "remote_images", "scores", "extra"):
        d[k] = json.loads(d[k]) if d.get(k) else ({} if k in ("seller", "scores", "extra") else [])
    return d
