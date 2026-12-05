"""Doppelfit (Finder-Seite für Replika-Supplier).

Status: wartet auf den Link. Sobald DOPPELFIT_URL in .env steht, muss die Seite einmal geprüft werden
(robots.txt, Nutzungsbedingungen, ob die Daten öffentlich ohne Login lesbar sind). Erst dann wird hier ein Parser
gebaut. Bis dahin liefert das Modul nichts – es wird nichts geraten oder umgangen.
"""
from .. import config
from .base import Source


class Doppelfit(Source):
    name = "doppelfit"
    label = "Doppelfit (Replika-Finder)"
    category = "replica"
    needs = ("DOPPELFIT_URL",)
    default_enabled = False
    note = "Wartet auf den Link (DOPPELFIT_URL in .env). Danach Prüfung von robots.txt/AGB, dann Parser."

    def available(self):
        if not config.DOPPELFIT_URL:
            return False, "Link fehlt: Doppelfit-Link fehlt"
        return False, "Parser noch nicht gebaut – Seite muss erst geprüft werden"
