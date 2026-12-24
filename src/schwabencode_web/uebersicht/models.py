# SPDX-License-Identifier: EUPL-1.2
"""02 §5 Übersicht: Benachrichtigung (zugleich Eingangsliste), Herzschlag, Definitionsvorschlag."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from schwabencode_web.grundmodelle import AUSWAHL_LAENGE, Zeitstempel, auswahl_regel


class Ereignis(models.TextChoices):
    STOERUNG = "stoerung"
    HANDARBEIT_OFFEN = "handarbeit_offen"
    ANNAHME_OFFEN = "annahme_offen"
    FREIGABE_OFFEN = "freigabe_offen"
    ENTSCHEIDUNG_OFFEN = "entscheidung_offen"
    LAUF_FEHLGESCHLAGEN = "lauf_fehlgeschlagen"
    MERGE_OFFEN = "merge_offen"
    DEPLOY_BEREIT = "deploy_bereit"
    LIVE_BEREIT = "live_bereit"
    ABGESCHLOSSEN = "abgeschlossen"


class Benachrichtigung(Zeitstempel):
    nutzer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="benachrichtigungen"
    )
    projekt = models.ForeignKey(
        "projekte.Projekt", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    aufgabe = models.ForeignKey(
        "aufgaben.Aufgabe", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    ereignis = models.CharField(max_length=AUSWAHL_LAENGE, choices=Ereignis.choices)
    schritt = models.TextField(blank=True, default="")
    text = models.TextField()
    erledigt_am = models.DateTimeField(null=True, blank=True)
    gesendet = models.JSONField(blank=True, default=dict)

    class Meta:
        verbose_name_plural = "Benachrichtigungen"
        constraints = [
            # NULL-Werte gelten als verschieden: offene Störungen ohne Aufgabe dürfen sich
            # wiederholen (A408).
            models.UniqueConstraint(
                fields=["nutzer", "aufgabe", "schritt", "ereignis"],
                condition=Q(erledigt_am__isnull=True),
                name="benachrichtigung_offen_eindeutig",
            ),
            auswahl_regel("benachrichtigung", "ereignis", Ereignis),
        ]


class Herzschlag(Zeitstempel):
    """Eine Zeile (`id = 1`), die der Worker alle 30 Sekunden aktualisiert (02 §5, `/gesund`)."""

    zuletzt_am = models.DateTimeField()

    class Meta:
        verbose_name_plural = "Herzschlag"
        constraints = [models.CheckConstraint(condition=Q(id=1), name="herzschlag_eine_zeile")]


class VorschlagStatus(models.TextChoices):
    OFFEN = "offen"
    UEBERNOMMEN = "uebernommen"
    VERWORFEN = "verworfen"


class Definitionsvorschlag(Zeitstempel):
    aufgabe = models.ForeignKey(
        "aufgaben.Aufgabe", on_delete=models.PROTECT, related_name="vorschlaege"
    )
    schritt = models.TextField()
    begruendung = models.TextField()
    aenderung = models.TextField()
    status = models.CharField(max_length=AUSWAHL_LAENGE, choices=VorschlagStatus.choices)
    entschieden_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name_plural = "Definitionsvorschläge"
        constraints = [auswahl_regel("definitionsvorschlag", "status", VorschlagStatus)]
