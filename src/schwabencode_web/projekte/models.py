# SPDX-License-Identifier: EUPL-1.2
"""02 §2 Projekte: Verbindung, Modellprofil, Projekt, Umgebung, Rolle."""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from schwabencode_web.grundmodelle import AUSWAHL_LAENGE, Zeitstempel, auswahl_regel

KURZ_MUSTER = r"^[a-z0-9-]{2,30}$"


class VerbindungArt(models.TextChoices):
    FORGEJO = "forgejo"
    SSH = "ssh"
    LLM = "llm"


class Verbindung(Zeitstempel):
    name = models.TextField(unique=True)
    art = models.CharField(max_length=AUSWAHL_LAENGE, choices=VerbindungArt.choices)
    # Inhalt je Art: 02 §2, Tabelle „Inhalt je Art“ (geprüft im Formular, A411).
    einstellungen = models.JSONField()
    geheimnisse = models.BinaryField()
    zuletzt_geprueft_am = models.DateTimeField(null=True, blank=True)
    zuletzt_geprueft_ergebnis = models.TextField(blank=True, default="")

    class Meta:
        verbose_name_plural = "Verbindungen"
        constraints = [auswahl_regel("verbindung", "art", VerbindungArt)]

    def __str__(self) -> str:
        return self.name


BESTANDEN = "bestanden"  # erstes Wort jeder bestandenen Zeile von `zuletzt_geprueft_ergebnis`


def zuletzt_bestanden(v: Verbindung) -> bool:
    """Ob der zuletzt gespeicherte Test bestanden hat: jede Zeile, mindestens eine
    (`verbindungen.pruefung_speichern` schreibt sie)."""
    zeilen = [z for z in v.zuletzt_geprueft_ergebnis.splitlines() if z.strip()]
    return bool(zeilen) and all(z.startswith(f"{BESTANDEN}:") for z in zeilen)


def art_pruefen(fehler: dict[str, str], feld: str, verbindung: Verbindung | None, art: str) -> None:
    """Ein FS auf Verbindung verlangt eine bestimmte Art (A410: nur in `clean()`)."""
    if verbindung is not None and verbindung.art != art:
        fehler[feld] = f"{feld}: Verbindung der Art {art} erwartet, nicht {verbindung.art}"


class Profilname(models.TextChoices):
    KLEIN = "klein"
    PRUEFER = "pruefer"
    SCHREIBER = "schreiber"
    CHAT = "chat"


class Modellprofil(Zeitstempel):
    name = models.CharField(max_length=AUSWAHL_LAENGE, choices=Profilname.choices)
    projekt = models.ForeignKey(
        "projekte.Projekt", on_delete=models.PROTECT, null=True, blank=True, related_name="profile"
    )
    verbindung = models.ForeignKey(
        Verbindung,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"art": VerbindungArt.LLM},
        related_name="+",
    )
    modell = models.TextField(blank=True, default="")
    kontextfenster = models.IntegerField(default=32000)
    eingabe_budget = models.IntegerField(default=16000)
    ausgabe_budget = models.IntegerField(default=4000)
    zeichen_je_token = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("3.0"))

    class Meta:
        constraints = [
            # Eindeutig auch für das leere Projekt: genau ein Instanz-Profil je Name (A405).
            models.UniqueConstraint(
                fields=["name", "projekt"], name="modellprofil_eindeutig", nulls_distinct=False
            ),
            auswahl_regel("modellprofil", "name", Profilname),
        ]

    def clean(self) -> None:
        fehler: dict[str, str] = {}
        art_pruefen(fehler, "verbindung", self.verbindung, VerbindungArt.LLM)
        if fehler:
            raise ValidationError(fehler)


class Arbeitsort(models.TextChoices):
    SANDBOX = "sandbox"
    DEV_SSH = "dev_ssh"


class SandboxLaufzeit(models.TextChoices):
    PODMAN = "podman"
    DOCKER = "docker"


class Projekt(Zeitstempel):
    name = models.TextField(unique=True)
    kurz = models.CharField(max_length=30, unique=True)
    forgejo = models.ForeignKey(
        Verbindung,
        on_delete=models.PROTECT,
        limit_choices_to={"art": VerbindungArt.FORGEJO},
        related_name="+",
    )
    repo_besitzer = models.TextField()
    repo_name = models.TextField()
    hauptzweig = models.TextField(default="main")
    arbeitsort = models.CharField(
        max_length=AUSWAHL_LAENGE, choices=Arbeitsort.choices, default=Arbeitsort.SANDBOX
    )
    sandbox = models.ForeignKey(
        Verbindung,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"art": VerbindungArt.SSH},
        related_name="+",
    )
    sandbox_laufzeit = models.CharField(
        max_length=AUSWAHL_LAENGE, choices=SandboxLaufzeit.choices, default=SandboxLaufzeit.PODMAN
    )
    chat_darf_lesen = models.BooleanField(default=True)
    integration_automatisch = models.BooleanField(default=False)
    vier_augen = models.BooleanField(default=False)
    aktiv = models.BooleanField(default=True)
    eingerichtet_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "Projekte"
        constraints = [
            models.UniqueConstraint(
                fields=["forgejo", "repo_besitzer", "repo_name"], name="projekt_repo_eindeutig"
            ),
            models.CheckConstraint(
                condition=Q(kurz__regex=KURZ_MUSTER), name="projekt_kurz_muster"
            ),
            models.CheckConstraint(
                condition=~Q(arbeitsort=Arbeitsort.SANDBOX) | Q(sandbox__isnull=False),
                name="projekt_sandbox_pflicht",
            ),
            auswahl_regel("projekt", "arbeitsort", Arbeitsort),
            auswahl_regel("projekt", "sandbox_laufzeit", SandboxLaufzeit),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        fehler: dict[str, str] = {}
        if self.forgejo_id is not None:
            art_pruefen(fehler, "forgejo", self.forgejo, VerbindungArt.FORGEJO)
        art_pruefen(fehler, "sandbox", self.sandbox, VerbindungArt.SSH)
        if self.sandbox_id is not None:
            live_ssh_pruefen(fehler, "sandbox", self.sandbox_id, umgebung_pk=None)
        if fehler:
            raise ValidationError(fehler)


class UmgebungArt(models.TextChoices):
    DEV = "dev"
    INT = "int"
    LIVE = "live"


class Umgebung(Zeitstempel):
    projekt = models.ForeignKey(Projekt, on_delete=models.PROTECT, related_name="umgebungen")
    art = models.CharField(max_length=AUSWAHL_LAENGE, choices=UmgebungArt.choices)
    ssh = models.ForeignKey(
        Verbindung,
        on_delete=models.PROTECT,
        limit_choices_to={"art": VerbindungArt.SSH},
        related_name="+",
    )
    arbeitsverzeichnis = models.TextField()
    erlaubte_befehle = models.JSONField(blank=True, default=list)
    stand_commit = models.TextField(blank=True, default="")
    stand_am = models.DateTimeField(null=True, blank=True)
    smoke_gescheitert = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Umgebungen"
        constraints = [
            models.UniqueConstraint(fields=["projekt", "art"], name="umgebung_eindeutig"),
            models.CheckConstraint(
                condition=Q(arbeitsverzeichnis__startswith="/"), name="umgebung_pfad_absolut"
            ),
            # 02 Umgebung: eine gefüllte Liste muss `test` und `lint` enthalten (nur bei dev).
            models.CheckConstraint(
                condition=~Q(art=UmgebungArt.DEV)
                | Q(erlaubte_befehle=[])
                | Q(erlaubte_befehle__contains=["test", "lint"]),
                name="umgebung_befehle_test_lint",
            ),
            auswahl_regel("umgebung", "art", UmgebungArt),
        ]

    def clean(self) -> None:
        fehler: dict[str, str] = {}
        if self.ssh_id is not None:
            art_pruefen(fehler, "ssh", self.ssh, VerbindungArt.SSH)
            live_ssh_pruefen(
                fehler, "ssh", self.ssh_id, umgebung_pk=self.pk, live=self.art == UmgebungArt.LIVE
            )
        if fehler:
            raise ValidationError(fehler)


LIVE_SSH_GETEILT = (
    "Diese SSH-Verbindung führt zu einer Live-Umgebung und gilt nur für diese eine Umgebung "
    "(A1695). Legt für andere Zwecke eine eigene Verbindung an."
)


def live_ssh_pruefen(
    fehler: dict[str, str],
    feld: str,
    ssh_pk: int,
    *,
    umgebung_pk: int | None,
    live: bool = False,
) -> None:
    """Eine SSH-Verbindung einer Live-Umgebung dient nur dieser einen Umgebung (A1695): sonst
    könnte der Admin eines anderen Projekts sie als Sandbox oder Umgebung wählen und auf dem
    Live-Host arbeiten, ohne Leitung dieses Projekts zu sein („Live nur durch Leitung“).
    `umgebung_pk` ist die Umgebung, die gerade gespeichert wird (None: die Sandbox)."""
    andere = Umgebung.objects.filter(ssh_id=ssh_pk)
    if umgebung_pk is not None:
        andere = andere.exclude(pk=umgebung_pk)
    if andere.filter(art=UmgebungArt.LIVE).exists():
        fehler[feld] = LIVE_SSH_GETEILT
    elif live and (andere.exists() or Projekt.objects.filter(sandbox_id=ssh_pk).exists()):
        fehler[feld] = LIVE_SSH_GETEILT


class RolleName(models.TextChoices):
    ADMIN = "admin"
    LEITUNG = "leitung"
    ENTWICKLER = "entwickler"
    LESER = "leser"


class Rolle(Zeitstempel):
    projekt = models.ForeignKey(Projekt, on_delete=models.PROTECT, related_name="rollen")
    nutzer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="rollen"
    )
    rolle = models.CharField(max_length=AUSWAHL_LAENGE, choices=RolleName.choices)

    class Meta:
        verbose_name_plural = "Rollen"
        constraints = [
            models.UniqueConstraint(fields=["projekt", "nutzer"], name="rolle_eindeutig"),
            auswahl_regel("rolle", "rolle", RolleName),
        ]


class EinrichtungZustand(models.TextChoices):
    WARTET = "wartet"
    LAEUFT = "laeuft"
    BEENDET = "beendet"


class Einrichtungslauf(Zeitstempel):
    """Der letzte Lauf von „Projekt einrichten“ je Projekt (04 §8, A455). Keine Tabelle aus 02:
    Fortschritt eines Jobs, nach jedem Schritt gespeichert, damit er den Neustart des Workers
    übersteht. `projektdatei` und `schrittdateien` stehen nur hier, wenn `repo_inhalte`."""

    projekt = models.OneToOneField(
        Projekt, on_delete=models.CASCADE, related_name="einrichtungslauf"
    )
    gestartet_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    gestartet_am = models.DateTimeField()
    beendet_am = models.DateTimeField(null=True, blank=True)
    zustand = models.CharField(max_length=AUSWAHL_LAENGE, choices=EinrichtungZustand.choices)
    job_id = models.BigIntegerField(null=True, blank=True)  # Procrastinate-Job des Laufs
    repo_inhalte = models.BooleanField(default=False)  # Sicht des Starters, VOR dem Lauf (A472)
    zeilen = models.JSONField(default=list)  # je Zeile {"schritt", "ok", "meldung"}
    eingerichtet = models.BooleanField(default=False)
    vorlage = models.BooleanField(default=False)  # projekt.toml fehlte: Vorlage zeigen
    projektdatei = models.TextField(blank=True, default="")
    schrittdateien = models.JSONField(default=dict)

    class Meta:
        verbose_name_plural = "Einrichtungsläufe"
        constraints = [auswahl_regel("einrichtungslauf", "zustand", EinrichtungZustand)]
