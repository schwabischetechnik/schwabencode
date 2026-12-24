# SPDX-License-Identifier: EUPL-1.2
"""Gemeinsame Bausteine der Modelle aus 02.

- `Zeitstempel`: `angelegt_am` und `geaendert_am` an jeder Tabelle (02 Vorspann).
- `auswahl_regel`: Die Datenbank lehnt Werte außerhalb einer Auswahl ab (A402).
- `NieLoeschen`: Für Tabellen, deren Zeilen nie gelöscht werden (02 §6, A401).
"""

from typing import Any, NoReturn

from django.db import models

AUSWAHL_LAENGE = 32


class Zeitstempel(models.Model):
    angelegt_am = models.DateTimeField(auto_now_add=True)
    geaendert_am = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def auswahl_regel(
    name: str, feld: str, werte: type[models.TextChoices], leer: bool = False
) -> models.CheckConstraint:
    """Nur Werte der Auswahl, mit `leer=True` zusätzlich der leere Text."""
    erlaubt = [*werte.values, *([""] if leer else [])]
    return models.CheckConstraint(
        condition=models.Q(**{f"{feld}__in": erlaubt}), name=f"{name}_{feld}_auswahl"
    )


class LoeschenVerboten(Exception):
    """Diese Tabelle wird nie gelöscht (02 §6)."""


class NieLoeschenQuerySet(models.QuerySet[Any]):
    def delete(self) -> NoReturn:
        raise LoeschenVerboten(f"{self.model.__name__}: Zeilen werden nie gelöscht (02 §6)")


class NieLoeschen(models.Model):
    objects = NieLoeschenQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise LoeschenVerboten(f"{type(self).__name__}: Zeilen werden nie gelöscht (02 §6)")
