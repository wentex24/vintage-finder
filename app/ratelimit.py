"""Höfliches Rate-Limiting pro Quelle und robots.txt-Prüfung.

Regeln:
- Pro Quelle höchstens `per_minute` Anfragen, mit zufälligen Pausen dazwischen.
- Antwortet eine Seite mit 403/429/503 oder einer Captcha-Seite, wird die Quelle pausiert
  (nicht umgangen) und das Dashboard zeigt "Quelle pausiert".
"""
import asyncio
import random
import time
import urllib.robotparser
from urllib.parse import urlparse

import httpx

from . import db
from .config import USER_AGENT

_last: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}
PAUSE_SECONDS = 60 * 60


class SourceBlocked(Exception):
    pass


def state(name: str) -> dict:
    with db.conn() as c:
        r = c.execute("SELECT * FROM source_state WHERE name=?", (name,)).fetchone()
        if not r:
            from .sources import REGISTRY  # spät importieren (Kreis-Import)
            src = REGISTRY.get(name)
            c.execute("INSERT INTO source_state(name, enabled) VALUES(?, ?)",
                      (name, int(getattr(src, "default_enabled", True))))
            r = c.execute("SELECT * FROM source_state WHERE name=?", (name,)).fetchone()
    return dict(r)


def is_available(name: str) -> tuple[bool, str]:
    s = state(name)
    if not s["enabled"]:
        return False, "deaktiviert"
    if s["paused_until"] and s["paused_until"] > time.time():
        mins = int((s["paused_until"] - time.time()) / 60) + 1
        return False, f"pausiert (noch {mins} min): {s['last_error'] or ''}"
    return True, ""


def mark_ok(name: str):
    with db.conn() as c:
        c.execute("UPDATE source_state SET last_ok=?, requests=requests+1, last_error=NULL WHERE name=?",
                  (time.time(), name))


def mark_error(name: str, msg: str, pause: bool = False):
    with db.conn() as c:
        c.execute("UPDATE source_state SET last_error=?, paused_until=? WHERE name=?",
                  (msg[:300], time.time() + PAUSE_SECONDS if pause else 0, name))


async def wait_turn(name: str, per_minute: int):
    """Wartet, bis die Quelle wieder dran ist (Mindestabstand + Zufall)."""
    lock = _locks.setdefault(name, asyncio.Lock())
    async with lock:
        gap = 60.0 / max(per_minute, 1)
        wait = _last.get(name, 0) + gap * random.uniform(1.0, 1.6) - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        _last[name] = time.time()


def check_response(name: str, r: httpx.Response):
    """Wirft SourceBlocked bei Blockade-Signalen – und pausiert die Quelle."""
    if r.status_code in (403, 429, 503) or "captcha" in r.text[:4000].lower():
        msg = f"HTTP {r.status_code} – Seite blockt/limitiert. Wird nicht umgangen."
        mark_error(name, msg, pause=True)
        raise SourceBlocked(msg)


# ---------- SerpApi-Monatsbudget ----------
# Der Free-Plan hat ein kleines Monatskontingent. Die App zählt selbst mit und hört vorher auf,
# statt Suchen ins Leere zu schicken. 0 = kein Limit.

def serp_left() -> int | None:
    budget = int(db.get_setting("serp_monthly_budget") or 0)
    if not budget:
        return None
    u = db.get_setting("serp_usage") or {}
    used = u.get("count", 0) if u.get("month") == time.strftime("%Y-%m") else 0
    return max(0, budget - used)


def serp_take():
    """Vor jeder SerpApi-Suche aufrufen. Wirft SourceBlocked, wenn das Monatslimit erreicht ist."""
    left = serp_left()
    if left == 0:
        budget = int(db.get_setting("serp_monthly_budget") or 0)
        raise SourceBlocked(f"SerpApi-Monatslimit erreicht ({budget}/{budget}). Ab dem 1. des nächsten Monats geht es weiter.")
    month = time.strftime("%Y-%m")
    u = db.get_setting("serp_usage") or {}
    n = u.get("count", 0) if u.get("month") == month else 0
    db.set_setting("serp_usage", {"month": month, "count": n + 1})


# ---------- robots.txt ----------
_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None]] = {}


async def robots_allowed(client: httpx.AsyncClient, url: str) -> bool:
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    cached = _robots.get(base)
    if not cached or time.time() - cached[0] > 24 * 3600:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = await client.get(base + "/robots.txt", timeout=10, headers={"User-Agent": USER_AGENT})
            if r.status_code >= 400:
                rp = None  # keine robots.txt -> erlaubt
            else:
                rp.parse(r.text.splitlines())
        except Exception:
            rp = None
        _robots[base] = (time.time(), rp)
        cached = _robots[base]
    rp = cached[1]
    return True if rp is None else rp.can_fetch(USER_AGENT, url)
