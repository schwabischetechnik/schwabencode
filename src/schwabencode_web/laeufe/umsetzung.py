# SPDX-License-Identifier: EUPL-1.2
"""Ein KI-Unterlauf `umsetzung:<n>` im Arbeitsplatz (06 §4 und §6, 07 §1, 05 §10.8).

Ablauf: Spiegel abrufen (mit Ratenmarken), Projektdatei des Hauptzweigs lesen, Arbeitsplatz über
die Fabrik öffnen und aus dem Bündel des Start-Commits aufbauen, Arbeitsschleife, festschreiben.
Bei Änderung: Bündel aus dem Arbeitsplatz in den Spiegel, Arbeitszweig per CAS vorwärts, Push
nach Forgejo. Jede Ausnahme setzt den Arbeitsplatz zurück; abgebaut wird er immer. Den Ausgang
(`lauf_ergebnis` oder `fehlgeschlagen`) setzt die Brücke.
"""

import logging
from collections.abc import Sequence
from typing import Any

from schwabencode_kern import arbeitsschleife, forgejo, git
from schwabencode_kern.arbeitsplatz import Arbeitsplatz
from schwabencode_kern.ausfuehrer import Laufergebnis, Modellprofil, arbeiten
from schwabencode_kern.definition import Definition, Frage, Projektdatei
from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.paket import Rohdaten, datei_text
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import platz
from schwabencode_web.projekte.einrichtung import erlaubte_befehle
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.projekte.verbindungen import projektgeheimnisse

logger = logging.getLogger(__name__)


class _Quelle:
    """Die Quellen eines Unterlaufs; `umsetzung` hat keine Zerlegung, also nichts nachzuladen."""

    def __init__(self, roh: Rohdaten) -> None:
        self._roh = roh

    def holen(self) -> Rohdaten:
        return self._roh

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        return {}


class Werkzeugmelder:
    """Jeder Werkzeugaufruf als `Werkzeugaufruf` (06 §4); Argumente und Ergebnis kommen
    geschwärzt aus der Schleife, NUL fällt heraus (PostgreSQL)."""

    def __init__(self, lauf_id: int) -> None:
        self._lauf_id = lauf_id

    def werkzeug(
        self,
        nummer: int,
        werkzeug: str,
        argumente: Any,
        ergebnis: str,
        erfolg: bool,
        dauer_ms: int,
    ) -> None:
        from schwabencode_web.laeufe.bruecke import _ohne_nul

        m.Werkzeugaufruf.objects.create(
            lauf_id=self._lauf_id,
            nummer=nummer,
            werkzeug=werkzeug,
            argumente=_ohne_nul(argumente),
            ergebnis=ergebnis.replace("\x00", ""),
            erfolg=erfolg,
            dauer_ms=dauer_ms,
        )


def spiegel_bereit(
    projekt: Projekt, a: KernAufgabe
) -> tuple[git.GitZugang, forgejo.Forgejo, Projektdatei]:
    """Spiegel abrufen (der Aufgabenzweig mit), über die Ratenmarken von Forgejo, dann die
    Projektdatei des Hauptzweigs. Wie die Handumsetzung, deren Nähte Tests setzen."""
    zugang = handumsetzung.zugang_fuer(projekt)
    f = handumsetzung.forgejo_fuer(projekt.forgejo)
    f.git_zugriff(
        lambda: git.spiegel_aktualisieren(zugang, laufende_zweige=(a.zweig,)), (git.GitAblehnung,)
    )
    return zugang, f, handumsetzung.projektdatei(projekt, zugang)


def platz_aufbauen(
    dienst: Dienst,
    x: m.Schrittlauf,
    a: KernAufgabe,
    zugang: git.GitZugang,
    datei: Projektdatei,
    commit: str,
) -> tuple[Arbeitsplatz, str]:
    """Arbeitsplatz des Laufs, aufgebaut aus genau `commit` (Hilfszweig `<zweig>.pruefung`).
    Scheitert der Aufbau, ist er schon wieder abgebaut. Gibt Platz und Zweignamen zurück."""
    projekt: Projekt = x.aufgabe.projekt
    ort = dienst.laufplatz(
        a.id,
        x.pk,
        arbeitsort=projekt.arbeitsort,
        projektdatei=datei,
        erlaubte_befehle=erlaubte_befehle(projekt),
    )
    try:
        name, buendel = git.stand_buendel(zugang, a.zweig, commit)
        ort.aufbauen(buendel, name, commit)
    except BaseException:
        abbauen(ort, x.pk)
        raise
    return ort, name


def abbauen(ort: Arbeitsplatz, lauf_id: int, geheim: Sequence[str] = ()) -> None:
    try:
        ort.abbauen()
    except Exception as e:  # Aufräumen; ein liegen gebliebener Container geht an den Aufräumjob
        text = schwaerzen(str(e), bekannt=geheim)
        logger.error("Lauf %s: Arbeitsplatz nicht abgebaut: %s", lauf_id, text)


def laeuft_noch(lauf_id: int) -> None:
    """Vor jeder Wirkung nach außen: Wurde der Lauf inzwischen beendet (Pause, Abbruch,
    Worker-Abbruch), bricht der Unterlauf ab, statt einen Commit stehen zu lassen (06 §4)."""
    if not m.Schrittlauf.objects.filter(pk=lauf_id, zustand=m.LaufZustand.LAEUFT).exists():
        raise Abgelehnt("Der Lauf läuft nicht mehr")


def restzeit_s(x: m.Schrittlauf, zeitlimit_s: int, uhr: Uhr) -> int:
    """Was vom Zeitlimit des Laufs seit `begonnen_am` übrig ist, mindestens 1 Sekunde. So endet
    ein Lauf vor der Schwelle des Wiederanlaufs (Zeitlimit plus 120 s, 03 Z.248)."""
    if x.begonnen_am is None:
        return zeitlimit_s
    verbraucht = (uhr.jetzt() - x.begonnen_am).total_seconds()
    return max(1, int(zeitlimit_s - verbraucht))


def _gegenpruefen(zugang: git.GitZugang, name: str, start: str, neu: str) -> list[str]:
    """Was aus dem Arbeitsplatz kommt, prüft der Spiegel selbst, bevor der Arbeitszweig sich
    bewegt: das Bündel trägt genau `neu`, `neu` folgt auf `start`, und kein Commit dazwischen
    ändert `.schwabencode/` (06 Z.126; Code im Arbeitsplatz kann selbst committen). Gibt die
    geänderten Dateien zurück."""
    if git.commit_aufloesen(zugang, f"refs/heads/{name}") != neu:
        raise Abgelehnt("Das Bündel des Arbeitsplatzes trägt einen anderen Commit")
    if not git.ist_vorfahre(zugang, start, neu):
        raise Abgelehnt("Der Commit des Arbeitsplatzes folgt nicht auf den Start")
    dateien = [pfad for _, pfad in git.geaenderte_dateien(zugang, start, neu)]
    # Jeder Commit einzeln: alle gehen nach Forgejo, auch einer, den ein späterer zurücknimmt.
    beruehrt = git.dateien_je_commit(zugang, start, neu)
    geschuetzt = [d for d in beruehrt if d.casefold().split("/", 1)[0] == ".schwabencode"]
    if geschuetzt:
        raise Abgelehnt("Der Arbeitsplatz hat .schwabencode/ geändert: " + ", ".join(geschuetzt))
    return dateien


def ist_unterlauf(schritt: str) -> bool:
    """`umsetzung:<n>` oder `umsetzung:n<n>`, nie `umsetzung:hand`."""
    return platz.UMSETZUNG.fullmatch(schritt) is not None


def _dateien_aus_plan(
    zugang: git.GitZugang, commit: str, planschritt: Any, geheim: Sequence[str]
) -> list[str]:
    """`dateien_aus_plan`: nur die Dateien dieses Planschritts, wie sie am Start-Commit stehen."""
    texte = []
    for pfad in planschritt.get("dateien") or ():
        if isinstance(pfad, str) and git.ist_datei(zugang, commit, pfad):
            inhalt = git.datei_lesen(zugang, commit, pfad).decode("utf-8", errors="replace")
            texte.append(datei_text(pfad, schwaerzen(inhalt, bekannt=geheim)))
    return texte


def ausfuehren(
    dienst: Dienst,
    x: m.Schrittlauf,
    a: KernAufgabe,
    definition: Definition,
    profil: Modellprofil,
    gateway: Any,
    uhr: Uhr,
    *,
    rahmen: str,
) -> Laufergebnis:
    projekt: Projekt = x.aufgabe.projekt
    geheim = projektgeheimnisse(projekt)
    eingabe = dienst.rohdaten_umsetzung(a.id, x.schritt)
    zugang, f, datei = spiegel_bereit(projekt, a)
    roh: dict[str, str | Sequence[str]] = dict(eingabe.rohdaten)
    roh["dateien_aus_plan"] = _dateien_aus_plan(zugang, eingabe.start, eingabe.planschritt, geheim)
    ort, name = platz_aufbauen(dienst, x, a, zugang, datei, eingabe.start)
    try:
        try:
            ergebnis = arbeiten(
                definition,
                profil,
                _Quelle(roh),
                gateway,
                uhr,
                Werkzeugmelder(x.pk),
                ort,
                beweis=arbeitsschleife.beweis_aus(eingabe.planschritt),
                erlaubt=frozenset(datei.befehle),
                zeitlimit_befehl_s=datei.sandbox.zeitlimit_befehl_s,
                rahmen=rahmen,
                projektname=projekt.name,
                runde=x.runde,
                bekannt=geheim,
                restzeit_s=restzeit_s(x, definition.lauf.zeitlimit_s, uhr),
            )
            nachricht = arbeitsschleife.commit_nachricht(
                eingabe.planschritt.get("nr", "?"),
                str(eingabe.planschritt.get("ziel", "")),
                a.issue_nr,
                x.nummer,
            )
            neu = arbeitsschleife.festschreiben(ort, nachricht)
        except BaseException:
            try:  # nichts von einem gescheiterten Unterlauf bleibt stehen (06 §4)
                arbeitsschleife.zuruecksetzen(ort, eingabe.start)
            except Exception as e:
                logger.error(
                    "Lauf %s: Zurücksetzen gescheitert: %s",
                    x.pk,
                    schwaerzen(str(e), bekannt=geheim),
                )
            raise
        dateien: list[str] = []
        if neu is not None:
            git.buendel_einspielen(zugang, ort.buendel_holen(name, eingabe.start), name)
            dateien = _gegenpruefen(zugang, name, eingabe.start, neu)
            laeuft_noch(x.pk)
            if not git.zweig_setzen(zugang, a.zweig, neu, eingabe.start):
                raise Abgelehnt("Der Arbeitszweig hat sich während der Umsetzung geändert")
            try:
                laeuft_noch(x.pk)
                f.git_zugriff(lambda: git.hochladen(zugang, a.zweig), (git.GitAblehnung,))
            except BaseException:
                # Der Spiegel bleibt nicht vor Forgejo: sonst scheitert jeder Folgelauf am CAS.
                if not git.zweig_setzen(zugang, a.zweig, eingabe.start, neu):
                    logger.error("Lauf %s: Arbeitszweig nicht zurückgesetzt", x.pk)
                raise
    finally:
        abbauen(ort, x.pk, geheim)
    ausgabe = {
        **ergebnis.ausgabe,
        "commit": neu or eingabe.start,  # keine Änderung: der unveränderte Kopf (05 §10.8)
        "geaenderte_dateien": dateien,
    }
    return Laufergebnis(
        ausgabe=ausgabe,
        eingabe=ergebnis.eingabe,
        rohausgaben=ergebnis.rohausgaben,
        token_eingabe=ergebnis.token_eingabe,
        token_ausgabe=ergebnis.token_ausgabe,
        dauer_ms=ergebnis.dauer_ms,
        gekuerzt=ergebnis.gekuerzt,
        modell=ergebnis.modell,
    )
