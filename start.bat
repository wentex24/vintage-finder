@echo off
chcp 65001 >nul
title Vintage Finder
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Erster Start: lege Python-Umgebung an ...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Python wurde nicht gefunden. Bitte Python 3.11 oder neuer von https://www.python.org/downloads/ installieren
    echo und beim Installieren "Add python.exe to PATH" anhaken. Danach start.bat erneut doppelklicken.
    pause
    exit /b 1
  )
  echo [2/3] Installiere Pakete ^(einmalig, dauert ein paar Minuten^) ...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip -q
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
  if errorlevel 1 ( echo Paket-Installation fehlgeschlagen. & pause & exit /b 1 )
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Habe eine leere .env angelegt. Trage dort deine Keys ein ^(siehe README.md^).
)

echo [3/3] Starte Vintage Finder auf http://localhost:8000  ^(Fenster offen lassen, Strg+C beendet^)
start "" /b cmd /c "timeout /t 3 >nul & start http://localhost:8000"
".venv\Scripts\python.exe" -m app
pause
