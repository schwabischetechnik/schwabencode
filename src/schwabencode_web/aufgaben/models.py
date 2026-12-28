# SPDX-License-Identifier: EUPL-1.2
"""02 §3 Aufgaben: Epic, Aufgabe, Schrittlauf, Befund, Werkzeugaufruf, Chatnachricht, Notiz,
Deployprotokoll.

Zustände ändern nur die Dienstfunktionen (02 §6); die Fachregeln stehen im Kern.
"""

from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy

from schwabencode_web.grundmodelle import (
    AUSWAHL_LAENGE,
    NieLoeschen,
    Zeitstempel,
    auswahl_regel,
)

NUTZER = settings.AUTH_USER_MODEL


def _auswahl(choices: type[models.TextChoices], **werte: Any) -> "models.CharField[str, str]":
    return models.CharField(max_length=AUSWAHL_LAENGE, choices=choices.choices, **werte)


def _nutzer_oder_leer() -> "models.ForeignKey[Any, Any]":
    return models.ForeignKey(
        NUTZER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )


class Epic(Zeitstempel):
    projekt = models.ForeignKey("projekte.Projekt", on_delete=models.PROTECT, related_name="epics")
    titel = models.TextField()
    issue_nr = models.BigIntegerField(null=True, blank=True)


class Kette(models.TextChoices):
    HAUPT = "haupt"
    FEHLER = "fehler"


class AufgabeZustand(models.TextChoices):
    AKTIV = "aktiv"
    PAUSIERT = "pausiert"
    ABGESCHLOSSEN = "abgeschlossen"
    ABGEBROCHEN = "abgebrochen"


class PauseGrund(models.TextChoices):
    LEER = "", "leer"
    NUTZER = "nutzer"
    ISSUE_GESCHLOSSEN = "issue_geschlossen"
    PR_GESCHLOSSEN = "pr_geschlossen"
    MERGE_OHNE_PRUEFUNG = "merge_ohne_pruefung"
    ISSUE_ANLEGEN_GESCHEITERT = "issue_anlegen_gescheitert"


class Klasse(models.TextChoices):
    UNBESTIMMT = "unbestimmt"
    TRIVIAL = "trivial"
    NORMAL = "normal"
    GROSS = "gross"


class Aufgabe(NieLoeschen, Zeitstempel):
    projekt = models.ForeignKey(
        "projekte.Projekt", on_delete=models.PROTECT, related_name="aufgaben"
    )
    epic = models.ForeignKey(
        Epic, on_delete=models.PROTECT, null=True, blank=True, related_name="aufgaben"
    )
    kette = _auswahl(Kette)
    titel = models.TextField(blank=True, default="")
    beschreibung = models.TextField(blank=True, default="")
    issue_nr = models.BigIntegerField(null=True, blank=True)
    zustand = _auswahl(AufgabeZustand, default=AufgabeZustand.AKTIV)
    pause_grund = _auswahl(PauseGrund, blank=True, default=PauseGrund.LEER)
    schritt = models.TextField()
    klasse = _auswahl(Klasse, default=Klasse.UNBESTIMMT)
    sperrliste = models.JSONField(blank=True, default=list)
    plan = models.JSONField(null=True, blank=True)
    plan_entwurf = models.JSONField(null=True, blank=True)
    plan_runde = models.IntegerField(default=0)
    plan_grenze = models.IntegerField(default=3)
    pruef_runde = models.IntegerField(default=0)
    durchgang = models.IntegerField(default=0)
    nacharbeit = models.JSONField(blank=True, default=list)
    hand_paket = models.JSONField(null=True, blank=True)
    zweig = models.TextField(blank=True, default="")
    basis_commit = models.TextField(blank=True, default="")
    kopf_commit = models.TextField(blank=True, default="")
    pr_nr = models.BigIntegerField(null=True, blank=True)
    merge_commit = models.TextField(blank=True, default="")
    angelegt_von = models.ForeignKey(NUTZER, on_delete=models.PROTECT, related_name="+")
    version = models.IntegerField(default=1)

    class Meta:
        verbose_name_plural = "Aufgaben"
        constraints = [
            models.UniqueConstraint(
                fields=["projekt", "issue_nr"],
                condition=Q(issue_nr__isnull=False),
                name="aufgabe_issue_eindeutig",
            ),
            auswahl_regel("aufgabe", "kette", Kette),
            auswahl_regel("aufgabe", "zustand", AufgabeZustand),
            auswahl_regel("aufgabe", "pause_grund", PauseGrund),
            auswahl_regel("aufgabe", "klasse", Klasse),
        ]


class LaufArt(models.TextChoices):
    KI = "ki"
    MENSCH = "mensch"
    PROGRAMM = "programm"
    UEBERSPRUNGEN = "uebersprungen"


class LaufZustand(models.TextChoices):
    WARTEND = "wartend"
    LAEUFT = "laeuft"
    ERGEBNIS = "ergebnis"
    ANGENOMMEN = "angenommen"
    ZURUECKGEWIESEN = "zurueckgewiesen"
    FEHLGESCHLAGEN = "fehlgeschlagen"
    ABGEBROCHEN = "abgebrochen"


class DefinitionQuelle(models.TextChoices):
    ANWENDUNG = "anwendung"
    PROJEKT = "projekt"


class Schrittlauf(NieLoeschen, Zeitstempel):
    aufgabe = models.ForeignKey(Aufgabe, on_delete=models.PROTECT, related_name="laeufe")
    schritt = models.TextField()
    prioritaet = models.IntegerField(default=5)
    runde = models.IntegerField()
    nummer = models.IntegerField()
    art = _auswahl(LaufArt)
    zustand = _auswahl(LaufZustand)
    ausgeloest_von = _nutzer_oder_leer()
    ausgefuehrt_von = _nutzer_oder_leer()
    entschieden_von = _nutzer_oder_leer()
    grund = models.TextField(blank=True, default="")
    definition_hash = models.TextField(blank=True, default="")
    definition_quelle = _auswahl(DefinitionQuelle, blank=True, default="")
    modellprofil = models.TextField(blank=True, default="")
    modell = models.TextField(blank=True, default="")
    eingabe = models.JSONField()
    eingabe_hash = models.TextField(blank=True, default="")
    gekuerzt = models.BooleanField(default=False)
    ausgabe = models.JSONField(null=True, blank=True)
    rohausgaben = models.JSONField(blank=True, default=list)
    protokoll = models.JSONField(blank=True, default=list)
    fehler = models.TextField(blank=True, default="")
    begonnen_am = models.DateTimeField(null=True, blank=True)
    beendet_am = models.DateTimeField(null=True, blank=True)
    dauer_ms = models.IntegerField(null=True, blank=True)
    token_eingabe = models.IntegerField(null=True, blank=True)
    token_ausgabe = models.IntegerField(null=True, blank=True)
    kommentar_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "Schrittläufe"
        indexes = [models.Index(fields=["aufgabe", "schritt", "runde"], name="lauf_schritt_runde")]
        constraints = [
            models.UniqueConstraint(fields=["aufgabe", "nummer"], name="lauf_nummer_eindeutig"),
            # 02 Z.173: `grund` Pflicht bei `uebersprungen` und bei `zurueckgewiesen`. Seit A183
            # setzt der Kern den Grund auf jedem Weg, darum prüft ihn jetzt auch die Datenbank
            # (A443, überholt A407).
            models.CheckConstraint(
                condition=~Q(art=LaufArt.UEBERSPRUNGEN) | ~Q(grund=""),
                name="lauf_grund_pflicht",
            ),
            models.CheckConstraint(
                condition=~Q(zustand=LaufZustand.ZURUECKGEWIESEN) | ~Q(grund=""),
                name="lauf_grund_zurueckgewiesen",
            ),
            auswahl_regel("lauf", "art", LaufArt),
            auswahl_regel("lauf", "zustand", LaufZustand),
            auswahl_regel("lauf", "definition_quelle", DefinitionQuelle, leer=True),
        ]


class Schwere(models.TextChoices):
    KRITISCH = "kritisch"
    WARNUNG = "warnung"


class BefundStatus(models.TextChoices):
    VERMUTET = "vermutet"
    BELEGT = "belegt"
    WIDERLEGT = "widerlegt"
    GEWOLLT = "gewollt"
    UNENTSCHIEDEN = "unentschieden"
    BEHOBEN = "behoben"
    ANGENOMMEN = "angenommen"


class Befund(NieLoeschen, Zeitstempel):
    aufgabe = models.ForeignKey(Aufgabe, on_delete=models.PROTECT, related_name="befunde")
    lauf = models.ForeignKey(Schrittlauf, on_delete=models.PROTECT, related_name="befunde")
    weitere_laeufe = models.ManyToManyField(Schrittlauf, blank=True, related_name="+")
    fingerabdruck = models.TextField()
    runde = models.IntegerField()
    quelle = models.TextField()
    art = models.TextField()
    schwere = _auswahl(Schwere)
    datei = models.TextField(blank=True, default="")
    zeile = models.IntegerField(null=True, blank=True)
    titel = models.CharField(max_length=120)
    stelle = models.TextField()
    folge = models.TextField()
    vorschlag = models.TextField()
    beleg = models.JSONField(null=True, blank=True)
    status = _auswahl(BefundStatus, default=BefundStatus.VERMUTET)
    status_grund = models.TextField(blank=True, default="")
    entschieden_von = _nutzer_oder_leer()

    class Meta:
        verbose_name_plural = "Befunde"
        constraints = [
            models.UniqueConstraint(
                fields=["aufgabe", "fingerabdruck", "runde"], name="befund_eindeutig"
            ),
            models.CheckConstraint(
                condition=~Q(status__in=[BefundStatus.GEWOLLT, BefundStatus.ANGENOMMEN])
                | ~Q(status_grund=""),
                name="befund_status_grund_pflicht",
            ),
            auswahl_regel("befund", "schwere", Schwere),
            auswahl_regel("befund", "status", BefundStatus),
        ]


class Werkzeug(models.TextChoices):
    LESEN = "lesen"
    SUCHEN = "suchen"
    AENDERN = "aendern"
    AUSFUEHREN = "ausfuehren"
    FERTIG = "fertig"
    ANTWORTEN = "antworten"


class Werkzeugaufruf(Zeitstempel):
    lauf = models.ForeignKey(Schrittlauf, on_delete=models.PROTECT, related_name="werkzeugaufrufe")
    nummer = models.IntegerField()
    werkzeug = _auswahl(Werkzeug)
    argumente = models.JSONField()
    ergebnis = models.TextField()
    erfolg = models.BooleanField()
    dauer_ms = models.IntegerField()

    class Meta:
        verbose_name_plural = "Werkzeugaufrufe"
        constraints = [
            models.UniqueConstraint(fields=["lauf", "nummer"], name="werkzeugaufruf_eindeutig"),
            auswahl_regel("werkzeugaufruf", "werkzeug", Werkzeug),
        ]


class ChatRolle(models.TextChoices):
    NUTZER = "nutzer"
    KI = "ki"
    WERKZEUG = "werkzeug"


CHAT_ABSENDER = {
    ChatRolle.NUTZER.value: gettext_lazy("Nutzer"),
    ChatRolle.KI.value: gettext_lazy("KI"),
    ChatRolle.WERKZEUG.value: gettext_lazy("Werkzeug"),
}


class Chatnachricht(Zeitstempel):
    aufgabe = models.ForeignKey(Aufgabe, on_delete=models.PROTECT, related_name="chat")
    rolle = _auswahl(ChatRolle)
    nutzer = _nutzer_oder_leer()
    text = models.TextField()
    lauf = models.ForeignKey(
        Schrittlauf, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    @property
    def absender(self) -> str:
        """Name im Verlauf: der Nutzer, sonst die Rolle als Wort („KI“, nicht der Wert „ki“)."""
        if self.nutzer_id is not None:
            return str(self.nutzer.anzeigename)
        return str(CHAT_ABSENDER.get(self.rolle, self.rolle))

    class Meta:
        verbose_name_plural = "Chatnachrichten"
        constraints = [auswahl_regel("chatnachricht", "rolle", ChatRolle)]


class NotizQuelle(models.TextChoices):
    FORGEJO = "forgejo"
    ANWENDUNG = "anwendung"


class Notiz(Zeitstempel):
    aufgabe = models.ForeignKey(Aufgabe, on_delete=models.PROTECT, related_name="notizen")
    quelle = _auswahl(NotizQuelle)
    autor_name = models.TextField()
    text = models.TextField()
    forgejo_kommentar_id = models.BigIntegerField(null=True, blank=True, unique=True)

    class Meta:
        verbose_name_plural = "Notizen"
        constraints = [auswahl_regel("notiz", "quelle", NotizQuelle)]


class Skript(models.TextChoices):
    DEPLOY = "deploy"
    SMOKE = "smoke"


class Deployprotokoll(NieLoeschen, Zeitstempel):
    aufgabe = models.ForeignKey(Aufgabe, on_delete=models.PROTECT, related_name="deploys")
    lauf = models.ForeignKey(Schrittlauf, on_delete=models.PROTECT, related_name="deploys")
    umgebung = models.ForeignKey(
        "projekte.Umgebung", on_delete=models.PROTECT, related_name="deploys"
    )
    commit = models.TextField()
    skript = _auswahl(Skript)
    skript_hash = models.TextField()
    exit_code = models.IntegerField(null=True, blank=True)
    # Geschwärzt und gekürzt auf 200000 Zeichen (02 §3); das Kürzen macht, wer schreibt.
    ausgabe = models.TextField()
    begonnen_am = models.DateTimeField()
    beendet_am = models.DateTimeField()
    ausgeloest_von = _nutzer_oder_leer()

    class Meta:
        verbose_name_plural = "Deployprotokolle"
        constraints = [auswahl_regel("deployprotokoll", "skript", Skript)]
