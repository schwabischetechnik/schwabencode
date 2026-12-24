# SPDX-License-Identifier: EUPL-1.2
"""Gemeinsame Datentypen der mechanischen Prüfungen (docs/spec/08 Abschnitte 1 und 11).

Die Typen liegen hier und nicht in `arbeitsplatz.py`, damit `pruefungen/` rein bleibt: ein
Arbeitsplatz liefert Treffer und Befehlsergebnisse, die Prüfungen importieren ihn nie.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Treffer:
    """Eine Fundstelle. `datei` ist leer, wenn der Text keiner Datei zugeordnet ist."""

    datei: str
    zeile: int
    text: str
    regel: str


@dataclass(frozen=True)
class Befehlsergebnis:
    exit_code: int
    ausgabe: str
    dauer_ms: int
    zeitlimit_erreicht: bool


@dataclass(frozen=True)
class Planschritt:
    """Vom Plan (05 Abschnitt 7) braucht Schritt 9 nur Art und Dateien."""

    art: str
    dateien: tuple[str, ...]


@dataclass(frozen=True)
class Dateiaenderung:
    """Eine geänderte Datei mit alter und neuer Fassung (`None` = gab es nicht)."""

    pfad: str
    alt: str | None
    neu: str | None


@dataclass(frozen=True)
class Pruefeingabe:
    """Alles, was Schritt 9 liest (08 Abschnitt 11).

    `suche` und `lesen` stellt die Brücke bereit: Wortsuche und Dateiinhalt im neuen Stand des
    ganzen Repos. Die Prüfungen selbst führen nichts aus.
    """

    plan: tuple[Planschritt, ...]
    aufgabentext: str
    diff: str
    dateien: tuple[Dateiaenderung, ...]
    commit_nachrichten: tuple[str, ...]
    befehlsergebnisse: Mapping[str, Befehlsergebnis]
    sperrend: tuple[str, ...]
    zusatz: tuple[str, ...]
    sperrliste_pfade: tuple[str, ...]
    suche: Callable[[str], list[Treffer]]
    lesen: Callable[[str], str | None]
    # Die bekannten Geheimnisse des Projekts: geschwärzt wird vor dem Kürzen (A760).
    bekannt: tuple[str, ...] = ()


@dataclass(frozen=True)
class Pruefung:
    """Ergebnis einer Prüfung. `werkzeug` sind Kandidaten für das Audit als (Ebene, Treffer)."""

    name: str
    art: str
    sperrend: bool
    bestanden: bool
    exit_code: int
    ausgabe: str
    treffer: tuple[Treffer, ...] = ()
    werkzeug: tuple[tuple[str, Treffer], ...] = field(default=())


@dataclass(frozen=True)
class Pruefbericht:
    pruefungen: tuple[Pruefung, ...]
    sperrliste: tuple[str, ...]
    bestanden: bool
    werkzeug_treffer: Mapping[str, tuple[Treffer, ...]]
