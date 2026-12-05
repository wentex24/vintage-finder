"""Registry aller Quellen. Neue Quelle = neue Klasse + Eintrag hier."""
from .base import Ctx, Hit, Source
from .doppelfit import Doppelfit
from .ebay import Ebay
from .etsy import EtsyApi
from .serp import GoogleLens, GoogleShopping, GoogleWeb, site_source

Vinted = site_source("vinted", "Vinted (via Google)", "Vinted",
                     ["vinted.de", "vinted.fr", "vinted.it", "vinted.nl", "vinted.pl", "vinted.es",
                      "vinted.be", "vinted.at", "vinted.co.uk"])
Kleinanzeigen = site_source("kleinanzeigen", "Kleinanzeigen (via Google)", "Kleinanzeigen", ["kleinanzeigen.de"])
Depop = site_source("depop", "Depop (via Google)", "Depop", ["depop.com"])
Grailed = site_source("grailed", "Grailed (via Google)", "Grailed", ["grailed.com"])
Vestiaire = site_source("vestiaire", "Vestiaire Collective (via Google)", "Vestiaire",
                        ["vestiairecollective.com", "vestiairecollective.de"], enabled=False)
EtsyIdx = site_source("etsy", "Etsy (via Google)", "Etsy", ["etsy.com"], enabled=False)
EtsyIdx.note = "Nur nötig ohne Etsy-API-Key – die offizielle API ist besser."

REGISTRY: dict[str, Source] = {s.name: s for s in [
    GoogleLens(), GoogleShopping(), Ebay(), Vinted(), GoogleWeb(),
    EtsyApi(), Kleinanzeigen(), Depop(), Grailed(), Vestiaire(), EtsyIdx(), Doppelfit(),
]}

# Große Plattformen: kein Shop-Vertrauens-Check nötig, Seiten werden nicht direkt geladen.
PLATFORM_DOMAINS = ("ebay.", "vinted.", "kleinanzeigen.de", "depop.com", "grailed.com",
                    "vestiairecollective.", "etsy.com", "amazon.", "zalando.", "google.")
