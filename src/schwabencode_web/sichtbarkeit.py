# SPDX-License-Identifier: EUPL-1.2
"""Sichtbarkeit von Projekten (09 §2, E4, E27).

Ein Nutzer sieht ein Projekt nur, wenn beides gilt:
1. Er hat eine Rolle im Projekt oder ist Instanz-Admin.
2. Er hat im Forgejo-Repo mindestens Leserecht (`permissions.pull`).

Bedingung 2 entfällt, wenn das Projekt auf einer anderen Forgejo-Instanz liegt als die Anmeldung
(E27). Ihr Ergebnis steht im Django-Cache unter `sicht:<nutzer>:<projekt>` (10 Minuten) und
`sicht-zuletzt:<nutzer>:<projekt>` (24 Stunden). Scheitert die Abfrage, gilt der zweite Eintrag,
danach ist das Projekt unsichtbar.

Die Anfrage an Forgejo selbst stellt dieses Modul nicht: `anschluss.leserecht` und
`anschluss.anmelde_instanz` sind austauschbare Funktionen (A473). Angeschlossen sind sie an den
Client der Anmeldung (`konten/anmeldung.py`); Tests setzen Scheine ein.
"""

from collections.abc import Callable
from dataclasses import dataclass

from django.core.cache import cache

from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Projekt, Rolle
from schwabencode_web.rechte import ist_aktiv

ZEIT_SICHT_S = 10 * 60
ZEIT_ZULETZT_S = 24 * 60 * 60


class AbfrageFehler(Exception):
    """Die Repo-Abfrage ist gescheitert: Netz, 5xx oder gesperrte Anmeldung (04 §7)."""


class TokenUngueltig(Exception):
    """Forgejo lehnt das Token des Nutzers ab (401). Der Nutzer wird abgemeldet (09 §1)."""


def _leserecht_ueber_forgejo(nutzer: Nutzer, projekt: Projekt) -> bool:
    # Später Import: `konten.anmeldung` braucht dieses Modul für seine Fehlerarten.
    from schwabencode_web.konten.anmeldung import leserecht_ueber_forgejo

    return leserecht_ueber_forgejo(nutzer, projekt)


def _anmelde_instanz(projekt: Projekt) -> bool:
    from schwabencode_web.konten.anmeldung import anmelde_instanz

    return anmelde_instanz(projekt)


@dataclass
class Anschluss:
    """Die Stellen, an denen die Sichtbarkeit Forgejo braucht.

    - `leserecht(nutzer, projekt)`: `GET /repos/{o}/{r}` mit dem Token des Nutzers, liefert
      `permissions.pull`. Wirft `AbfrageFehler` oder `TokenUngueltig`.
    - `anmelde_instanz(projekt)`: Liegt das Projekt auf der Forgejo-Instanz der Anmeldung?
    """

    leserecht: Callable[[Nutzer, Projekt], bool]
    anmelde_instanz: Callable[[Projekt], bool]


anschluss = Anschluss(leserecht=_leserecht_ueber_forgejo, anmelde_instanz=_anmelde_instanz)


def hat_rolle_oder_ist_instanz_admin(nutzer: Nutzer, projekt: Projekt) -> bool:
    """Bedingung 1."""
    if not ist_aktiv(nutzer):
        return False
    return nutzer.ist_instanz_admin or Rolle.objects.filter(projekt=projekt, nutzer=nutzer).exists()


def nur_ueber_rollen(projekt: Projekt) -> bool:
    """Ersatzregel E27: Das Projekt liegt auf einer anderen Instanz als die Anmeldung."""
    return not anschluss.anmelde_instanz(projekt)


def leserecht(nutzer: Nutzer, projekt: Projekt) -> bool:
    """Bedingung 2 mit Cache und Fehlerregel."""
    kurz = f"sicht:{nutzer.pk}:{projekt.pk}"
    lang = f"sicht-zuletzt:{nutzer.pk}:{projekt.pk}"
    gemerkt = cache.get(kurz)
    if gemerkt is not None:
        return bool(gemerkt)
    try:
        ergebnis = bool(anschluss.leserecht(nutzer, projekt))
    except AbfrageFehler:
        return bool(cache.get(lang, False))
    cache.set(kurz, ergebnis, timeout=ZEIT_SICHT_S)
    cache.set(lang, ergebnis, timeout=ZEIT_ZULETZT_S)
    return ergebnis


def sichtbar(nutzer: Nutzer, projekt: Projekt) -> bool:
    if not hat_rolle_oder_ist_instanz_admin(nutzer, projekt):
        return False
    return nur_ueber_rollen(projekt) or leserecht(nutzer, projekt)


def sichtbare_projekte(nutzer: Nutzer) -> list[Projekt]:
    """Alle Projekte, die der Nutzer sieht, nach Anlage geordnet."""
    if not ist_aktiv(nutzer):
        return []
    kandidaten = Projekt.objects.order_by("pk")
    if not nutzer.ist_instanz_admin:
        kandidaten = kandidaten.filter(rollen__nutzer=nutzer)
    return [p for p in kandidaten if sichtbar(nutzer, p)]
