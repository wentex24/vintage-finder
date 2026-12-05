# Vintage Finder

Lokaler Such-Bot mit Dashboard für Vintage-Kleidung, vor allem alte Hollister- und Abercrombie-&-Fitch-Teile
(Sherpa-/Fell-Hoodies, Zip-Hoodies, Sweater ca. 2000–2012). Er sucht plattformunabhängig über austauschbare Quellen-Module,
vergleicht jeden Treffer per Bild-KI mit deinem Referenzbild, führt Dubletten zusammen und bewertet alles mit Scores.

**Grundregeln, fest eingebaut:** Der Bot kauft nichts, schreibt niemandem und loggt sich nirgends ein. Er liest nur öffentliche
Daten, hält pro Quelle Pausen mit Zufall ein, respektiert robots.txt und pausiert eine Quelle, sobald sie blockt
(Dashboard zeigt dann „Quelle pausiert“). Wo es offizielle APIs gibt, werden sie benutzt.

---

## Starten unter Windows (Schritt für Schritt)

1. **Python installieren** (falls noch nicht da): <https://www.python.org/downloads/> → Python 3.11 oder neuer.
   Beim Installieren unbedingt **„Add python.exe to PATH“** anhaken.
2. **Referenzbilder ablegen:** Deine Beispielbilder in den Ordner `vintage-finder\referenzen` kopieren (JPG/PNG/WEBP).
3. **Doppelklick auf `start.bat`.**
   Beim ersten Mal wird eine Python-Umgebung angelegt und alles installiert (einige Minuten).
   Beim ersten Suchlauf lädt die App einmalig das lokale Bild-KI-Modell CLIP (~350 MB) herunter.
4. Der Browser öffnet sich auf **http://localhost:8000**. Das schwarze Fenster offen lassen – es *ist* der Server.
   Beenden mit `Strg+C` oder Fenster schließen.
5. **Keys eintragen:** Die Datei `.env` (liegt im Ordner `vintage-finder`) mit dem Editor öffnen, Keys eintragen (siehe unten),
   speichern, `start.bat` neu starten. Unter **Einstellungen → API-Keys** siehst du, welche erkannt wurden.

Ohne Keys startet alles, aber es gibt keine Treffer – jede echte Quelle braucht mindestens SerpApi oder eBay.

### Aufs Handy (PWA)

- Nur am PC: einfach `http://localhost:8000`.
- Handy im selben WLAN: in `.env` `HOST=0.0.0.0` setzen, neu starten, am Handy `http://<IP-deines-PCs>:8000` öffnen
  (IP: in PowerShell `ipconfig` → „IPv4-Adresse“). Dann im Browser-Menü „Zum Home-Bildschirm“.
  ⚠ Damit ist das Dashboard für jedes Gerät in deinem WLAN erreichbar (ohne Passwort). Nur in deinem eigenen WLAN machen.
  Ohne HTTPS gibt es am Handy keinen Offline-Modus – das Icon funktioniert trotzdem wie eine App.
- Für unterwegs sind die **ntfy-Pushs** (siehe unten) der eigentliche Handy-Kanal.

---

## Am einfachsten: Seite „Einrichtung“ in der App

Nach dem Start öffnet sich die App auf **Einrichtung**. Dort steht Schritt für Schritt und ohne Fachbegriffe, was du
wo anklicken musst. Die Zugangsschlüssel fügst du direkt dort ein; die App speichert sie in `.env` und prüft
sofort, ob sie funktionieren. Die Datei musst du nicht selbst bearbeiten. (Schlüssel lassen sich nur am PC selbst
eintragen, nicht vom Handy aus.) Der Rest dieses Abschnitts ist die ausführliche Fassung.

## Komplett kostenlos nutzen (Voreinstellung)

Die App ist so eingestellt, dass **nichts Geld kostet**:
- **SerpApi, eBay, Etsy und ntfy** haben kostenlose Pläne. Trag dort **nirgends Zahlungsdaten ein** und wähle immer
  den Free-Plan. Ist ein Kontingent aufgebraucht, kommt einfach keine Antwort mehr. Abgebucht wird nichts.
- **`ANTHROPIC_API_KEY` leer lassen.** Die Claude API wird nach Verbrauch bezahlt; ohne aufgeladenes Guthaben
  funktioniert sie nicht. Ein Claude-Abo (Pro/Max) oder Claude Code gilt dafür **nicht** – das ist getrennt.
  Ohne Key fehlen nur: KI-Suchvarianten (stattdessen eingebaute Synonymliste), die Foto-Echtheitsprüfung
  (Score „nicht geprüft“) und die Zusammenfassung von Shop-Bewertungen. Alles andere läuft.
- **SerpApi-Limit:** Die App zählt ihre SerpApi-Suchen selbst und hört bei **240 pro Monat** auf (Free-Plan ≈ 250).
  Danach pausieren die Google-Quellen bis zum Monatsersten; eBay und Etsy laufen weiter. Stand und Limit:
  Einstellungen → Kontingent.
- Voreinstellung dafür: 1 Suchvariante pro Quelle (≈ 7–8 SerpApi-Suchen pro Lauf), Suchaufträge 1× am Tag,
  keine automatischen Echtheitsprüfungen.

## API-Keys: wo du sie bekommst und was sie kosten

Alle Keys kommen **nur** in `.env` – nie in den Code, nie weitergeben. Die App liest Keys bewusst ausschließlich aus `.env`,
auch wenn in Windows schon Umgebungsvariablen gesetzt sind. Preise: Stand meiner Recherche, bitte vor dem Bezahlen auf der
jeweiligen Preisseite prüfen.

### 1. SerpApi – `SERPAPI_KEY` (wichtigster Key)
Liefert Google Lens (Bild-Rückwärtssuche über das ganze Web), Google Shopping, Google-Websuche (kleine/unbekannte Shops)
und die Plattform-Suche für Vinted, Kleinanzeigen, Depop, Grailed usw.
1. <https://serpapi.com/users/sign_up> → Konto anlegen (E-Mail + Telefon-Bestätigung).
2. Nach dem Login: <https://serpapi.com/manage-api-key> → Key kopieren → in `.env` hinter `SERPAPI_KEY=` einfügen.
3. **Kosten:** 0 € mit dem Free-Plan (ca. 250 Suchen/Monat). Keine Zahlungsdaten eintragen, nicht upgraden.
   Aktuell: <https://serpapi.com/pricing>.
   **Verbrauch:** Jede Suchvariante × jede Google-Quelle = 1 Suche, jeder neue Shop-Check 2 Suchen. Mit der
   Voreinstellung (1 Variante) ≈ 7–8 Suchen pro Lauf → ein täglicher Suchauftrag plus ein paar Handsuchen passen in
   den Monat. Die App stoppt selbst bei 240.

### 2. eBay Browse API – `EBAY_CLIENT_ID` + `EBAY_CLIENT_SECRET` (kostenlos)
Offizielle API: Textsuche und Bildsuche auf eBay, inkl. Verkäuferbewertungen, Versandkosten und allen Fotos.
1. <https://developer.ebay.com/signin> → „Join“ → Entwicklerkonto anlegen (kostenlos, Freischaltung kann bis zu 1 Werktag dauern).
2. Im Developer-Portal: **Hi <Name> → Application Keysets** → bei **Production** „Create a keyset“, App-Namen vergeben.
3. eBay fragt nach „Marketplace Account Deletion“: Da der Bot keine eBay-Nutzerdaten speichert, die Option
   **„I do not persist eBay data / Exemption“** wählen und kurz begründen („private search tool, read-only, no user data stored“).
4. Aus dem **Production**-Keyset kopieren: „App ID (Client ID)“ → `EBAY_CLIENT_ID`, „Cert ID (Client Secret)“ → `EBAY_CLIENT_SECRET`.
5. **Kosten:** 0 €. Limit standardmäßig 5.000 Aufrufe/Tag – reicht locker.

### 3. Claude API – `ANTHROPIC_API_KEY` (kostet Geld – für den kostenlosen Betrieb leer lassen)
Erzeugt Suchvarianten in DE/EN/FR/IT/PL, typische Verkäufer-Tippfehler und chinesische Suchbegriffe.
Ohne Key nutzt die App eine eingebaute Synonymliste. Außerdem prüft Claude die Fotos auf Echtheit und fasst
Shop-Bewertungen zusammen.
1. <https://console.anthropic.com> → Konto anlegen.
2. **Settings → Billing**: Guthaben aufladen (Prepaid, Minimum ca. 5 $).
3. **Settings → API Keys → Create Key** → in `.env` hinter `ANTHROPIC_API_KEY=` einfügen.
4. **Kosten:** Voreingestellt ist `CLAUDE_MODEL=claude-opus-5-5` (4 $ / 20 $ pro Mio. Eingabe-/Ausgabe-Token).
   Ungefähre Kosten:
   - Query-Erweiterung ≈ 1 Cent, 7 Tage zwischengespeichert.
   - **Echtheitsprüfung ≈ 6–8 Cent pro Artikel** (bis zu 8 Fotos), nur per Knopf „Echtheit prüfen“. Automatische
     Prüfungen sind aus (Einstellungen → Echtheit, 0).
   - Shop-Bewertungs-Zusammenfassung ≈ 0,5 Cent pro neuem Shop (30 Tage gespeichert).
   Wenn du es billiger willst, kannst du in `.env` ein kleineres Modell eintragen (z. B. `claude-haiku-5-5`) – deine Entscheidung.

### 5. Etsy Open API – `ETSY_API_KEY` + `ETSY_SHARED_SECRET` (kostenlos, optional)
Offizielle Etsy-Suche mit allen Fotos, Preisen und „wann hergestellt“ (z. B. „2000–2006“) – besser als der Google-Umweg.
1. Etsy-Konto anlegen bzw. einloggen, dann <https://www.etsy.com/developers/register> → App anlegen
   (Name, kurze Beschreibung „private, read-only search tool“).
2. Unter **Your Apps** stehen **Keystring** und **Shared Secret** → in `.env` hinter `ETSY_API_KEY=` und
   `ETSY_SHARED_SECRET=`. Seit Februar 2026 verlangt Etsy beide zusammen.
3. Neue Apps prüft Etsy teils erst; bis dahin kann die Quelle Fehler melden. Kosten: 0 €.
4. Danach in den Einstellungen die Quelle „Etsy (via Google)“ ausgeschaltet lassen.

### 6. Doppelfit – `DOPPELFIT_URL`
Kein Key, sondern der Link zur Finder-Seite. Wenn du ihn einträgst, ist das Modul noch nicht aktiv: Die Seite muss erst
geprüft werden (robots.txt, Nutzungsbedingungen, ohne Login lesbar?). Danach wird der Parser gebaut. Bis dahin liefert
es bewusst nichts.

### 4. ntfy – `NTFY_TOPIC` (kostenlos, kein Konto nötig)
Push aufs Handy bei neuen Top-Treffern, mit Vorschaubild und Link.
1. App „ntfy“ installieren (Android: Play Store/F-Droid, iPhone: App Store).
2. Einen **langen, zufälligen** Themennamen ausdenken, z. B. `vf-k39dj2-hoodies-x8`. Jeder, der den Namen kennt, kann
   mitlesen – deshalb nichts Erratbares.
3. In der App „+“ → Thema abonnieren → denselben Namen eingeben.
4. Namen in `.env` hinter `NTFY_TOPIC=` eintragen. Test: Einstellungen → „Test-Push senden“.
5. Ab welchem Gesamt-Score gepusht wird: Einstellungen → Benachrichtigung (Standard 75).

### Ohne Key: litterbox.catbox.moe (für Google Lens)
Google Lens kann nur Bilder durchsuchen, die eine öffentliche URL haben. Dein Suchbild wird dafür bei litterbox.catbox.moe
hochgeladen und **nach 1 Stunde automatisch gelöscht**. Wer das nicht will: `LENS_TEMP_UPLOAD=0` – dann läuft die
Bildsuche nur über eBay und CLIP.

---

## Bedienung

- **Suche starten:** Suchtext, optional Bild (hochladen, hineinziehen, `Strg+V` oder aus `./referenzen` anklicken),
  Größe, Max-Preis (inkl. Versand), Land. Häkchen „Als Suchauftrag speichern“ → läuft danach automatisch im Intervall.
- **Ergebnisse:** Bildraster oder Tabelle. Maus über ein Mini-Bild wechselt das Hauptbild, Klick öffnet die Vollbild-Galerie
  (Pfeiltasten, Klick = Zoom, Mausrad = stufenloser Zoom, `Esc` schließt). Klick auf die Score-Balken zeigt die Begründungen,
  alle Fundorte und den Preisverlauf.
- **Vergleich:** Bei 2–4 Karten „Vergleich“ anklicken → „Vergleichen“. Dein Referenzbild steht links daneben.
- **Merkliste:** „Merken“ auf der Karte. Gemerkte Artikel bleiben auch, wenn du den Suchauftrag löschst.
- **Echtheit prüfen:** Knopf auf jeder Karte (Original-Treffer). Klick auf die Score-Balken zeigt jedes geprüfte Merkmal
  einzeln. Ohne lesbare Tag-/Etikett-Fotos steht „UNSICHER“ dabei und der Score bleibt im Mittelfeld.
- **Shop-Ampel:** grün/gelb/rot unter der Quelle, mit dem wichtigsten Grund. Ungeprüfte Shops haben „Shop prüfen“.
- **Replika-Tab:** getrennt von den Originalen. Treffer von Weidian/Taobao/1688 & Co. landen automatisch hier.
  Über „Supplier-Link hinzufügen“ trägst du Funde selbst ein (z. B. aus Doppelfit): Link, Preis in ¥, Beschreibung,
  Produktfotos und QC-Fotos (URLs oder hineinziehen). Jede Karte zeigt Supplier-Link, LitBuy-/HipoBuy-Link, Preis in ¥ und €
  und die geschätzten Gesamtkosten nach Deutschland.
- **Einstellungen:** Quellen an/aus, pausierte Quellen fortsetzen, Gewichte, Push-Schwelle, Echtheits-/Shop-Prüfungen pro
  Lauf, China-Kosten (Kurs, Agent-Gebühr, Versand) und die Agent-Link-Vorlagen.

### Agent-Link-Vorlagen (LitBuy, HipoBuy)
Das Link-Format der Agents ist nirgends öffentlich dokumentiert, deshalb rät die App es nicht. Einmal einrichten:
1. Bei LitBuy einen beliebigen Weidian-Artikel öffnen und die Adresse aus der Adresszeile kopieren.
2. In der Adresse die Artikelnummer durch `{id}` und die Plattform (`weidian`/`taobao`/`1688`) durch `{platform}` ersetzen.
   Steht stattdessen der ganze Weidian-Link in der Adresse, ersetze ihn durch `{url}`.
3. In Einstellungen → China-Agent-Bereich → „LitBuy-Link-Vorlage“ einfügen, speichern. Dasselbe für HipoBuy.
Ohne Vorlage zeigt die Karte „Vorlage fehlt“ statt eines falschen Links.

## Scores (0–100, Begründung per Klick)

| Score | Stand | Wie |
|---|---|---|
| Match | ✅ | CLIP-Bildähnlichkeit zum Suchbild (lokal, ONNX) + Bild↔Suchtext + Titelwörter |
| Deal | ✅ | Preis inkl. Versand vs. Median der eigenen Treffer (mind. 4 Vergleichspreise) |
| Verkäufer | ✅ eBay | positive Bewertungen in % und Anzahl; andere Plattformen zeigen das über Google nicht |
| Zustand | ✅ | aus Zustandsfeld/Titel/Beschreibung („neu mit Etikett“ … „Flecken/Loch“) |
| Echtheit | ✅ | Claude-Bildanalyse gegen `authenticity_rules.md`; ohne Tag-Fotos „UNSICHER“. Replikas immer 0 |
| Shop-Vertrauen | ✅ | Ampel aus Domain-Alter (RDAP), Impressum, Zahlungsarten, Trustpilot/Erfahrungen (über Google), Fakeshop-Listen (Watchlist Internet, Verbraucherzentrale, fakeshop.at über Google), verdächtig niedrigem Preis, kopierten Fotos |
| Qualität (Replika) | ✅ | Baumwollanteil, Grammatur, Sherpa laut Beschreibung, QC-Fotos, Supplier-Bewertung/Verkäufe, Detailtreue zum Referenzbild |
| Gesamt | ✅ | gewichtete Summe der vorhandenen Scores (fehlende zählen nicht) |

---

## Quellen – und was ehrlich *nicht* geht

| Quelle | Weg | Hinweis |
|---|---|---|
| eBay | offizielle Browse API (Text + Bild) | Verkaufte Artikel gibt die Browse API nicht her (nur die gesperrte Marketplace Insights API) |
| Google Lens | SerpApi | findet Treffer auf beliebigen Websites |
| Google Shopping | SerpApi | |
| Google-Websuche | SerpApi + Produktseite | unbekannte Shops; Bilder/Preis werden von der Shopseite nachgeladen – **nur wenn deren robots.txt es erlaubt** |
| Vinted, Kleinanzeigen, Depop, Grailed, Vestiaire, Etsy | Google-Index über SerpApi (`site:`) | siehe unten |

**Vinted & andere Marktplätze:** Keine davon hat eine offene API, und ihre Nutzungsbedingungen verbieten automatisiertes
Auslesen (Vinted, Kleinanzeigen, Depop, Grailed, Vestiaire). Ein direktes Vinted-Modul würde gegen deine eigene Regel
verstoßen. Darum findet der Bot ihre Angebote über Google. Nachteile, die du kennen solltest:
neue Angebote erscheinen erst nach der Google-Indexierung (Stunden bis Tage), meist gibt es nur ein Foto, und der Preis steht
nicht immer dabei. Echtzeit-Alarme für brandneue Vinted-Angebote sind regelkonform nicht möglich.
**Etsy** läuft über die offizielle Open API v3 (Key nötig); ohne Key bleibt der Google-Umweg als Ersatz.

**Echtheits-Merkmale:** Für Hollister und A&F gibt es online kaum belastbare Legit-Check-Guides. In
`authenticity_rules.md` steht nur, was sich belegen ließ (mit Quelle), plus ein Abschnitt für deine eigenen Merkmale.
Die KI wertet diese Regeln als schwache Hinweise. Der Echtheits-Score ist eine Einschätzung, kein Gutachten.

**Shop-Bewertungen:** Trustpilot und die Fakeshop-Listen werden nicht direkt abgefragt (Trustpilot verbietet Scraping,
die Fakeshop-Datenbanken haben keine offene Daten-Schnittstelle). Stattdessen sucht der Bot über Google (SerpApi)
nach dem Shop auf diesen Seiten. Kostet 2 SerpApi-Suchen pro neuem Shop, Ergebnis wird 30 Tage gespeichert.
Bei .de-Domains gibt die Registry das Registrierungsdatum nicht heraus. Dann steht dort „Domain-Alter unbekannt“.

**China-Agent-Bereich:** Weidian, Taobao und 1688 verbieten Scraping, und LitBuy/HipoBuy haben keine öffentliche API.
Deshalb gibt es:
- automatische Erkennung, wenn Google Lens oder eine andere Quelle auf solche Seiten führt,
- manuellen Import per Supplier-Link mit Fotos und QC-Fotos,
- Agent-Links über deine Vorlagen.
Echte Agent-Preise und QC-Fotos lädt der Bot nicht automatisch von den Agents. Das ginge nur über deren interne
Schnittstellen, und die wären Scraping. Doppelfit wartet auf den Link.
Rechtlich: Replikas sind Markenfälschungen. Der Zoll kann sie beim Import beschlagnahmen, und weiterverkaufen ist
strafbar. Darum tragen alle diese Treffer das feste Label „REPLIKA – kein Original, nicht als Original weiterverkaufbar“
und haben Echtheit 0.

## Eine neue Quelle hinzufügen

1. Datei `app/sources/meine_quelle.py`, Klasse von `Source` ableiten, `name`, `label`, `per_minute`, `needs` setzen,
   `search_text()` und/oder `search_image()` implementieren, die `Hit`-Objekte zurückgeben.
2. In `app/sources/__init__.py` in `REGISTRY` eintragen.
   Für eine weitere Plattform über Google reicht eine Zeile: `site_source("name", "Label", "Plattform", ["domain.tld"])`.

Rate-Limit, Pausieren bei Blockade, Bild-Cache, Dubletten, Scores und Dashboard funktionieren dann automatisch.

## Technik

- Backend: Python, FastAPI, SQLite (`data/vintage.db`), Bilder-Cache in `data/img/` (bleibt, auch wenn ein Angebot gelöscht wird).
- Frontend: Vanilla-JS-Single-Page-App mit Service Worker (`app/static/`).
- Bild-KI: CLIP ViT-B/32 lokal über `fastembed`/ONNX – kein Bild verlässt dafür den PC.
- Dubletten: gleicher Link oder fast gleiches Bild (dHash) = ein Artikel mit allen Fundorten.
- Scheduler: prüft jede Minute, welche Suchaufträge fällig sind, und startet sie nacheinander.
- Selbsttest ohne Keys: `.venv\Scripts\python.exe tests\selftest.py`
