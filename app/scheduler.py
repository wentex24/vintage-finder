"""Hintergrund-Scheduler: startet gespeicherte Suchaufträge, wenn ihr Intervall abgelaufen ist."""
import asyncio
import logging
import time

from . import db, pipeline

log = logging.getLogger("scheduler")


async def loop():
    await asyncio.sleep(10)
    while True:
        try:
            with db.conn() as c:
                due = [r["id"] for r in c.execute(
                    "SELECT id, last_run, interval_min FROM searches WHERE active=1 AND interval_min>0")
                    if (time.time() - (r["last_run"] or 0)) >= r["interval_min"] * 60]
            for sid in due:  # nacheinander, damit Rate-Limits greifen
                await pipeline.run_search(sid)
        except Exception:
            log.exception("Scheduler-Fehler")
        await asyncio.sleep(60)
