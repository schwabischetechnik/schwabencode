# SPDX-License-Identifier: EUPL-1.2
"""02 §1 Konten: Nutzer und Kanaleinstellung."""

from typing import Any, ClassVar

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from schwabencode_web.grundmodelle import AUSWAHL_LAENGE, Zeitstempel, auswahl_regel


class NutzerManager(UserManager["Nutzer"]):
    """Nutzer haben kein Passwort (02 §1): jede Anlage setzt ein unbrauchbares."""

    def create_user(
        self,
        username: str,
        email: str | None = None,
        password: str | None = None,
        **extra_fields: Any,
    ) -> "Nutzer":
        return super().create_user(username, email, None, **extra_fields)

    def create_superuser(
        self,
        username: str,
        email: str | None = None,
        password: str | None = None,
        **extra_fields: Any,
    ) -> "Nutzer":
        return super().create_superuser(username, email, None, **extra_fields)


class Nutzer(AbstractUser, Zeitstempel):
    forgejo_id = models.BigIntegerField(unique=True)
    anzeigename = models.TextField()
    email = models.EmailField(blank=True)
    ist_instanz_admin = models.BooleanField(default=False)
    oauth_token = models.BinaryField()
    oauth_token_ablauf = models.DateTimeField(null=True, blank=True)

    objects: ClassVar[NutzerManager] = NutzerManager()

    class Meta:
        verbose_name = "Nutzer"
        verbose_name_plural = "Nutzer"


class Kanal(models.TextChoices):
    EMAIL = "email"
    TELEGRAM = "telegram"
    WEBHOOK = "webhook"


class Kanaleinstellung(Zeitstempel):
    nutzer = models.ForeignKey(Nutzer, on_delete=models.PROTECT, related_name="kanaele")
    kanal = models.CharField(max_length=AUSWAHL_LAENGE, choices=Kanal.choices)
    ziel = models.BinaryField()
    aktiv = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["nutzer", "kanal"], name="kanaleinstellung_eindeutig"),
            auswahl_regel("kanaleinstellung", "kanal", Kanal),
        ]


class Anmeldeversuch(models.Model):
    """Ein Code-Tausch der Anmeldung, der noch nicht gelungen ist: der Zähler der Bremse vor dem
    Schutzschalter (`konten/bremse.py`, A490). Zeilen leben höchstens einen Zeitraum der Bremse.
    `adresse` ist ein HMAC der Client-Adresse, nie die Adresse selbst."""

    adresse = models.CharField(max_length=64)
    am = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "Anmeldeversuch"
        verbose_name_plural = "Anmeldeversuche"
