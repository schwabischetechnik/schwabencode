# SPDX-License-Identifier: EUPL-1.2
"""Arbeitsplatz-Fabriken des Workers (07 §1 und §4, Kern `Dienst(fabriken=...)`).

Nur der Arbeitsort `sandbox`; `dev_ssh` ist zurückgestellt (Verfahren des Eigentümers vom 20.12.).
Eine Fabrik öffnet je Arbeitsplatz eine SSH-Sitzung zum Sandbox-Rechner des Projekts, bereitet das
Abbild vor (Hauptzweig aus dem Spiegel, der Code-Schlüssel bleibt im Worker) und gibt einen
Arbeitsplatz zurück, der beim Abbauen auch die Sitzung schließt: Der Sitzungsschlüssel liegt nur
so lange im Datenverzeichnis, wie der Arbeitsplatz lebt (ssh.sitzung).
"""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from pathlib import Path

from django.conf import settings

from schwabencode_kern import git, ssh
from schwabencode_kern.arbeitsplatz import (
    Arbeitsplatz,
    ArbeitsplatzFehler,
    SandboxArbeitsplatz,
    SandboxEinstellung,
    abbild_vorbereiten,
    container_entfernen,
    laufcontainer,
)
from schwabencode_kern.dienst import ArbeitsplatzFabrik, Arbeitsplatzwahl
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Treffer
from schwabencode_web.aufgaben import models as m
from schwabencode_web.projekte import einrichtung, verbindungen
from schwabencode_web.projekte.models import Projekt, Verbindung

logger = logging.getLogger(__name__)


class MitSitzung:
    """Ein Sandbox-Arbeitsplatz samt seiner SSH-Sitzung; `abbauen` schließt beide."""

    def __init__(self, platz: SandboxArbeitsplatz, stapel: ExitStack) -> None:
        self._platz = platz
        self._stapel = stapel

    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        self._platz.aufbauen(buendel, zweig, commit)

    def lesen(self, pfad: str) -> bytes:
        return self._platz.lesen(pfad)

    def schreiben(self, pfad: str, inhalt: bytes) -> None:
        self._platz.schreiben(pfad, inhalt)

    def loeschen(self, pfad: str) -> None:
        self._platz.loeschen(pfad)

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        return self._platz.suchen(muster, pfad)

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        return self._platz.ausfuehren(befehl, argumente, zeitlimit_s)

    def git(self, *argumente: str) -> Befehlsergebnis:
        return self._platz.git(*argumente)

    def buendel_holen(self, zweig: str, basis: str) -> bytes:
        return self._platz.buendel_holen(zweig, basis)

    def abbauen(self) -> None:
        try:
            self._platz.abbauen()
        finally:
            self._stapel.close()


def einstellung_aus(projekt: Projekt, wahl: Arbeitsplatzwahl) -> SandboxEinstellung:
    """`Projekt.sandbox_laufzeit` und `[sandbox]` samt Befehl `einrichten` (07 §4)."""
    s = wahl.sandbox
    return SandboxEinstellung(
        laufzeit=projekt.sandbox_laufzeit,
        abbild=s.abbild,
        einrichten=wahl.befehle.get("einrichten", ""),
        netz_beim_einrichten=s.netz_beim_einrichten,
        speicher_mb=s.speicher_mb,
        cpus=s.cpus,
        zeitlimit_befehl_s=s.zeitlimit_befehl_s,
    )


# Austauschbar für Tests ohne Sandbox-Rechner (wie `verbindungen.werkzeuge`).
sitzung_oeffnen: Callable[[ssh.SshVerbindung, Path], AbstractContextManager[ssh.SshSitzung]] = (
    ssh.sitzung
)


def sandbox_fabrik(projekt: Projekt) -> ArbeitsplatzFabrik:
    def oeffnen(wahl: Arbeitsplatzwahl) -> Arbeitsplatz:
        if wahl.arbeitsort != "sandbox" or projekt.sandbox is None:
            raise ArbeitsplatzFehler("Kein Sandbox-Rechner für dieses Projekt")
        einstellung = einstellung_aus(projekt, wahl)
        zugang = einrichtung.git_zugang(projekt)
        buendel = git.hauptzweig_buendel(zugang)
        dateien = git.abbild_dateien(zugang)
        stapel = ExitStack()
        try:
            sitzung = stapel.enter_context(
                sitzung_oeffnen(
                    verbindungen.ssh_verbindung(projekt.sandbox),
                    Path(settings.SC_DATENVERZEICHNIS),
                )
            )
            abbild = abbild_vorbereiten(
                sitzung, einstellung, wahl.projekt_kennung, projekt.hauptzweig, buendel, dateien
            )
            platz = SandboxArbeitsplatz(sitzung, einstellung, abbild, wahl.container, wahl.befehle)
        except BaseException:
            stapel.close()
            raise
        return MitSitzung(platz, stapel)

    return oeffnen


def fabriken(projekt: Projekt) -> dict[str, ArbeitsplatzFabrik]:
    """Die Fabriken je Arbeitsort für `Dienst(fabriken=...)`; ohne Sandbox-Rechner keine."""
    if projekt.sandbox_id is None:
        return {}
    return {"sandbox": sandbox_fabrik(projekt)}


def aufraeumen() -> int:
    """07 Z.111: je Sandbox-Rechner (und Laufzeit) die Laufcontainer entfernen, deren Lauf nicht
    mehr `laeuft`. Ein Rechner, der nicht antwortet, hält die anderen nicht auf. Gibt die Zahl der
    entfernten Container zurück."""
    entfernt = 0
    paare = set(
        Projekt.objects.filter(sandbox__isnull=False).values_list("sandbox_id", "sandbox_laufzeit")
    )
    for sandbox_id, laufzeit in sorted(paare):
        try:
            verbindung = verbindungen.ssh_verbindung(Verbindung.objects.get(pk=sandbox_id))
            with sitzung_oeffnen(verbindung, Path(settings.SC_DATENVERZEICHNIS)) as sitzung:
                for c in laufcontainer(sitzung, laufzeit):
                    if not Projekt.objects.filter(kurz=c.projekt).exists():
                        continue  # ein geteilter Sandbox-Rechner: fremde Container bleiben
                    laeuft = m.Schrittlauf.objects.filter(
                        aufgabe_id=c.aufgabe_id,
                        aufgabe__projekt__kurz=c.projekt,
                        nummer=c.lauf_nummer,
                        zustand=m.LaufZustand.LAEUFT,
                    ).exists()
                    if not laeuft:
                        container_entfernen(sitzung, laufzeit, c)
                        entfernt += 1
        except Exception as e:
            logger.error("Aufräumen auf Sandbox %s gescheitert: %s", sandbox_id, schwaerzen(str(e)))
    return entfernt
