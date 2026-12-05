"""Startet das Dashboard mit einem Test-Datenordner: demo_server.py <VF_DATA-Ordner> <port>"""
import os
import sys
from pathlib import Path

os.environ["VF_DATA"] = sys.argv[1]
os.environ["PORT"] = sys.argv[2] if len(sys.argv) > 2 else "8010"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import uvicorn  # noqa: E402

uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ["PORT"]))
