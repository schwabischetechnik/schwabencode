# SPDX-License-Identifier: EUPL-1.2
"""02 §4 Forgejo: Outbox, Abgleichstand, Ratenstand."""

from django.db import models
from django.db.models import Q

from schwabencode_web.grundmodelle import AUSWAHL_LAENGE, NieLoeschen, Zeitstempel, auswahl_regel


class Aktion(models.TextChoices):
    ISSUE_ANLEGEN = "issue_anlegen"
    ISSUE_AENDERN = "issue_aendern"
    KOMMENTAR_ANLEGEN = "kommentar_anlegen"
    KOMMENTAR_AENDERN = "kommentar_aendern"
    ETIKETTEN_SETZEN = "etiketten_setzen"
    ISSUE_SCHLIESSEN = "issue_schliessen"
    ISSUE_OEFFNEN = "issue_oeffnen"


class OutboxZustand(models.TextChoices):
    OFFEN = "offen"
    GESENDET = "gesendet"
    GESCHEITERT = "gescheitert"


class Outbox(NieLoeschen, Zeitstempel):
    projekt = models.ForeignKey("projekte.Projekt", on_delete=models.PROTECT, related_name="+")
    aufgabe = models.ForeignKey(
        "aufgaben.Aufgabe", on_delete=models.PROTECT, null=True, blank=True, related_name="outbox"
    )
    epic = models.ForeignKey(
        "aufgaben.Epic", on_delete=models.PROTECT, null=True, blank=True, related_name="outbox"
    )
    aktion = models.CharField(max_length=AUSWAHL_LAENGE, choices=Aktion.choices)
    nutzlast = models.JSONField()
    # Idempotenzschlüssel: eine zweite Zeile mit demselben Schlüssel lehnt die Datenbank ab.
    schluessel = models.TextField(unique=True)
    folge = models.IntegerField()
    zustand = models.CharField(
        max_length=AUSWAHL_LAENGE, choices=OutboxZustand.choices, default=OutboxZustand.OFFEN
    )
    versuche = models.IntegerField(default=0)
    naechster_versuch_am = models.DateTimeField()
    letzter_fehler = models.TextField(blank=True, default="")
    antwort = models.JSONField(null=True, blank=True)
    lauf = models.ForeignKey(
        "aufgaben.Schrittlauf", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name_plural = "Outbox"
        constraints = [
            models.CheckConstraint(
                condition=Q(aufgabe__isnull=False, epic__isnull=True)
                | Q(aufgabe__isnull=True, epic__isnull=False),
                name="outbox_aufgabe_oder_epic",
            ),
            models.UniqueConstraint(
                fields=["aufgabe", "folge"],
                condition=Q(aufgabe__isnull=False),
                name="outbox_folge_je_aufgabe",
            ),
            models.UniqueConstraint(
                fields=["epic", "folge"],
                condition=Q(epic__isnull=False),
                name="outbox_folge_je_epic",
            ),
            auswahl_regel("outbox", "aktion", Aktion),
            auswahl_regel("outbox", "zustand", OutboxZustand),
        ]


class Abgleichstand(Zeitstempel):
    projekt = models.OneToOneField(
        "projekte.Projekt", on_delete=models.PROTECT, related_name="abgleichstand"
    )
    zuletzt_am = models.DateTimeField(null=True, blank=True)
    letzter_fehler = models.TextField(blank=True, default="")
    fehler_in_folge = models.IntegerField(default=0)
    gesperrt_bis = models.DateTimeField(null=True, blank=True)
    # Ereignisse an den Kern, die noch nicht zugestellt sind (A451): Liste von
    # {aufgabe_id, ereignis, daten, versuche, letzter_fehler}; schreibt nur `dienste.abgleich`.
    offene_ereignisse = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name_plural = "Abgleichstände"


class Ratenstand(Zeitstempel):
    # Leer = die Zeile der Anmeldung (04 §1); angelegt in der ersten Migration.
    verbindung = models.ForeignKey(
        "projekte.Verbindung", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    marken = models.DecimalField(max_digits=12, decimal_places=4)
    zuletzt_am = models.DateTimeField()
    ablehnungen_in_folge = models.IntegerField(default=0)
    sperrstufe = models.IntegerField(default=0)
    gesperrt_bis = models.DateTimeField(null=True, blank=True)
    letzte_ablehnung_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "Ratenstände"
        constraints = [
            models.UniqueConstraint(
                fields=["verbindung"], name="ratenstand_eindeutig", nulls_distinct=False
            ),
        ]
