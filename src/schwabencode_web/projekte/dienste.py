# SPDX-License-Identifier: EUPL-1.2
"""Dienstfunktionen der Projekte: Anlegen, Einrichtung, Modellprofile (09 §4, 02 §2).

Jede Funktion prüft das Recht selbst über `rechte.verlangen`, auch wenn die Ansicht schon geprüft
hat (09 §3). Gespeichert wird erst nach `full_clean()`, also mit den Regeln aus 02 (A407, A410).
Ungültige Angaben ergeben `ValidationError`, ohne dass etwas geschrieben ist.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils.translation import gettext as _

from schwabencode_kern.rollen import Aktion
from schwabencode_web.aufgaben.models import Aufgabe, AufgabeZustand
from schwabencode_web.forgejo.models import Outbox, OutboxZustand
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import (
    Modellprofil,
    Profilname,
    Projekt,
    Rolle,
    RolleName,
    Umgebung,
    UmgebungArt,
)
from schwabencode_web.rechte import verlangen

ANLEGEN = (
    "name",
    "kurz",
    "forgejo",
    "repo_besitzer",
    "repo_name",
    "hauptzweig",
    "arbeitsort",
    "sandbox",
    "sandbox_laufzeit",
)
# `kurz` fehlt: Es steht in Adressen und ist die Projektkennung des Kerns (A475).
STAMMDATEN = (
    "name",
    "repo_besitzer",
    "repo_name",
    "hauptzweig",
    "chat_darf_lesen",
    "integration_automatisch",
    "vier_augen",
    "aktiv",
)
ARBEITSORT = ("arbeitsort", "sandbox", "sandbox_laufzeit")
# Diese Angaben prüft die Einrichtung (04 §8); ändert sich eine, gilt das Projekt als nicht
# eingerichtet (A476).
EINRICHTUNG_NEU = frozenset(
    {"repo_besitzer", "repo_name", "hauptzweig", "arbeitsort", "sandbox", "sandbox_laufzeit"}
    | {"forgejo"}  # Umhängen der Forgejo-Verbindung (A488)
)
# Abschnitt „Verbindungen“ der Einrichtung: die Forgejo-Verbindung umhängen (A488).
VERBINDUNGEN = ("forgejo",)
UMGEBUNG = ("ssh", "arbeitsverzeichnis", "erlaubte_befehle")
PROFIL = (
    "verbindung",
    "modell",
    "kontextfenster",
    "eingabe_budget",
    "ausgabe_budget",
    "zeichen_je_token",
)


def _uebernehmen(objekt: models.Model, daten: Mapping[str, Any], felder: Iterable[str]) -> set[str]:
    """Setzt die Felder aus `daten` und liefert die Namen der geänderten.

    Verglichen wird über `attname` (bei FS die Kennung), damit ein noch leerer Pflicht-FS einer
    neuen Zeile keinen Zugriffsfehler auslöst.
    """
    geaendert = set()
    for feld in felder:
        wert = daten[feld]
        modellfeld = objekt._meta.get_field(feld)
        # Die Listen oben nennen nur Spalten des Modells, keine Rückbeziehungen.
        assert isinstance(modellfeld, models.Field)
        neu = (wert.pk if wert is not None else None) if modellfeld.is_relation else wert
        if getattr(objekt, modellfeld.attname) != neu:
            geaendert.add(feld)
        setattr(objekt, feld, wert)
    return geaendert


def _speichern(objekt: models.Model) -> None:
    objekt.full_clean()
    if isinstance(objekt, Modellprofil):
        _profilgrenzen(objekt)
    try:
        # Eigener Sicherungspunkt: Legt eine zweite Anfrage dieselbe Zeile gleichzeitig an,
        # scheitert der INSERT an der Eindeutigkeit. Das wird ein Fehler am Formular, kein 500.
        with transaction.atomic():
            objekt.save()
    except IntegrityError as fehler:
        raise ValidationError(_("Gleichzeitig geändert, bitte neu laden.")) from fehler


def _profilgrenzen(profil: Modellprofil) -> None:
    """Untergrenzen der Zahlen eines Modellprofils (A483); der Kern teilt durch sie."""
    fehler = {
        feld: _("Muss größer als 0 sein.")
        for feld in ("kontextfenster", "eingabe_budget", "ausgabe_budget", "zeichen_je_token")
        if getattr(profil, feld) is None or getattr(profil, feld) <= 0
    }
    if fehler:
        raise ValidationError(fehler)


def projekt_anlegen(nutzer: Nutzer, daten: Mapping[str, Any]) -> Projekt:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    projekt = Projekt()
    _uebernehmen(projekt, daten, ANLEGEN)
    with transaction.atomic():
        _speichern(projekt)
    return projekt


def _neu_laden(projekt: Projekt) -> Projekt:
    return Projekt.objects.select_for_update().get(pk=projekt.pk)


def stammdaten_aendern(nutzer: Nutzer, projekt: Projekt, daten: Mapping[str, Any]) -> Projekt:
    return _projekt_aendern(nutzer, projekt, daten, STAMMDATEN)


def arbeitsort_aendern(nutzer: Nutzer, projekt: Projekt, daten: Mapping[str, Any]) -> Projekt:
    return _projekt_aendern(nutzer, projekt, daten, ARBEITSORT)


def verbindungen_aendern(nutzer: Nutzer, projekt: Projekt, daten: Mapping[str, Any]) -> Projekt:
    """Hängt die Forgejo-Verbindung um; danach gilt das Projekt als nicht eingerichtet (A488).
    Dasselbe Repo über dieselbe Verbindung ist ein Fehler am Feld, kein Fehler der Seite."""
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    if daten["forgejo"] != projekt.forgejo and _in_arbeit(projekt):
        # Issue- und Kommentarnummern offener Arbeit gehören zur alten Instanz; die Outbox
        # schickte sie sonst an die neue (A488).
        raise ValidationError(
            {"forgejo": _("Erst umhängen, wenn keine Aufgabe läuft und die Outbox leer ist.")}
        )
    doppelt = Projekt.objects.filter(
        forgejo=daten["forgejo"],
        repo_besitzer=projekt.repo_besitzer,
        repo_name=projekt.repo_name,
    ).exclude(pk=projekt.pk)
    if doppelt.exists():
        raise ValidationError(
            {
                "forgejo": _(
                    "Ein anderes Projekt nutzt dieses Repository über diese Verbindung schon."
                )
            }
        )
    return _projekt_aendern(nutzer, projekt, daten, VERBINDUNGEN)


def _in_arbeit(projekt: Projekt) -> bool:
    laufend = (AufgabeZustand.AKTIV, AufgabeZustand.PAUSIERT)
    return (
        Aufgabe.objects.filter(projekt=projekt, zustand__in=laufend).exists()
        or Outbox.objects.filter(projekt=projekt, zustand=OutboxZustand.OFFEN).exists()
    )


def _projekt_aendern(
    nutzer: Nutzer, projekt: Projekt, daten: Mapping[str, Any], felder: tuple[str, ...]
) -> Projekt:
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    with transaction.atomic():
        aktuell = _neu_laden(projekt)
        if _uebernehmen(aktuell, daten, felder) & EINRICHTUNG_NEU:
            aktuell.eingerichtet_am = None
        _speichern(aktuell)
    return aktuell


def umgebung_speichern(
    nutzer: Nutzer, projekt: Projekt, art: str, daten: Mapping[str, Any]
) -> Umgebung:
    """Legt die Umgebung der Art an oder ändert sie. `art` bleibt fest, gelöscht wird nie (A477)."""
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    if art not in UmgebungArt.values:
        raise ValidationError({"art": _("Unbekannte Umgebung: %(art)s") % {"art": art}})
    with transaction.atomic():
        umgebung = Umgebung.objects.select_for_update().filter(
            projekt=projekt, art=art
        ).first() or Umgebung(projekt=projekt, art=art)
        _uebernehmen(umgebung, daten, UMGEBUNG)
        _speichern(umgebung)
    return umgebung


def rolle_vergeben(nutzer: Nutzer, projekt: Projekt, ziel: Nutzer, rolle: str) -> Rolle:
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    if rolle not in RolleName.values:
        raise ValidationError({"rolle": _("Unbekannte Rolle: %(rolle)s") % {"rolle": rolle}})
    with transaction.atomic():
        eintrag = Rolle.objects.select_for_update().filter(projekt=projekt, nutzer=ziel).first()
        eintrag = eintrag or Rolle(projekt=projekt, nutzer=ziel)
        eintrag.rolle = rolle
        _speichern(eintrag)
    return eintrag


def rolle_entziehen(nutzer: Nutzer, projekt: Projekt, ziel: Nutzer) -> None:
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    Rolle.objects.filter(projekt=projekt, nutzer=ziel).delete()


def _profilname(name: str) -> None:
    if name not in Profilname.values:
        raise ValidationError({"name": _("Unbekanntes Modellprofil: %(name)s") % {"name": name}})


def projektprofil_speichern(
    nutzer: Nutzer, projekt: Projekt, name: str, daten: Mapping[str, Any]
) -> Modellprofil:
    """Eigenes Profil des Projekts; es geht dem Instanz-Profil gleichen Namens vor (02)."""
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    _profilname(name)
    with transaction.atomic():
        profil = Modellprofil.objects.select_for_update().filter(
            projekt=projekt, name=name
        ).first() or Modellprofil(projekt=projekt, name=name)
        _uebernehmen(profil, daten, PROFIL)
        _speichern(profil)
    return profil


def projektprofil_entfernen(nutzer: Nutzer, projekt: Projekt, name: str) -> None:
    """Danach gilt wieder das Instanz-Profil (A479)."""
    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    _profilname(name)
    Modellprofil.objects.filter(projekt=projekt, name=name).delete()


def instanzprofil_aendern(nutzer: Nutzer, name: str, daten: Mapping[str, Any]) -> Modellprofil:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    _profilname(name)
    with transaction.atomic():
        profil = Modellprofil.objects.select_for_update().get(projekt=None, name=name)
        _uebernehmen(profil, daten, PROFIL)
        _speichern(profil)
    return profil
