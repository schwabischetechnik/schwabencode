# SPDX-License-Identifier: EUPL-1.2
"""Korpus laden und den Stand eines Falls herstellen (docs/spec/11-messung-m0.md Abschnitt 3).

Den Patch wendet ein strenger Unified-Diff-Anwender in reinem Python an: Jede Kontext- und jede
entfernte Zeile muss genau an ihrer Stelle stehen, sonst scheitert der Fall. Im Kern darf nur
`arbeitsplatz.py`, `git.py` und `ssh.py` Programme starten (01 §6).
"""

import json
import re
import shutil
import tomllib
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PRUEFARTEN = ("plan-review", "audit-logik", "audit-security", "diff-review", "f-ursache")
# Prüfart → (Schrittdefinition, Ebene) nach 11 §2
SCHRITT = {
    "plan-review": ("plan-review", None),
    "audit-logik": ("audit", "logik"),
    "audit-security": ("audit", "security"),
    "diff-review": ("diff-review", None),
    "f-ursache": ("f-ursache", None),
}
TEILE = ("abstimmung", "zurueckgehalten")
_IGNORIEREN = shutil.ignore_patterns("__pycache__", ".pytest_cache", ".git")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class KorpusFehler(ValueError):
    """Ein Fall ist unvollständig, oder sein Patch passt nicht auf das Beispielprojekt."""


@dataclass(frozen=True)
class Fall:
    ordner: Path
    korpus: Path
    kopf: dict[str, Any]
    erwartet: dict[str, Any]

    @property
    def id(self) -> str:
        return str(self.kopf["id"])

    @property
    def pruefart(self) -> str:
        return str(self.kopf["pruefart"])

    @property
    def eingabe(self) -> Path:
        return self.ordner / "eingabe"

    @property
    def projekt(self) -> Path:
        """Stand des Beispielprojekts: `projekt_pfad` bei echten Fällen, sonst `projekte/`."""
        if "projekt_pfad" in self.kopf:
            return Path(str(self.kopf["projekt_pfad"]))
        return self.korpus / "projekte" / str(self.kopf["projekt"])


def fall_laden(ordner: Path, korpus: Path) -> Fall:
    try:
        kopf = tomllib.loads((ordner / "fall.toml").read_text(encoding="utf-8"))
        erwartet = json.loads((ordner / "erwartet.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as fehler:
        raise KorpusFehler(f"{ordner}: {fehler}") from fehler
    for feld in ("id", "pruefart", "kategorie", "teil", "schwierigkeit"):
        if feld not in kopf:
            raise KorpusFehler(f"{ordner / 'fall.toml'}: Feld {feld!r} fehlt")
    if kopf["pruefart"] not in SCHRITT:
        raise KorpusFehler(f"{ordner / 'fall.toml'}: Prüfart {kopf['pruefart']!r} unbekannt")
    return Fall(ordner, korpus, kopf, erwartet)


def laden(
    korpora: Sequence[Path], pruefarten: Collection[str] | None = None, teil: str = "abstimmung"
) -> list[Fall]:
    """Die Fälle aller Korpusordner für Prüfart und Teil, sortiert nach Prüfart und Kennung.

    Ausgelesene echte Fälle mit `geprueft = false` bleiben außen vor (11 §4 Punkt 6)."""
    faelle: dict[str, Fall] = {}
    for korpus in korpora:
        for toml in sorted((korpus / "faelle").glob("*/*/fall.toml")):
            fall = fall_laden(toml.parent, korpus)
            if fall.kopf.get("geprueft") is False or fall.kopf["teil"] != teil:
                continue
            if pruefarten and fall.pruefart not in pruefarten:
                continue
            if fall.id in faelle:
                raise KorpusFehler(f"Fall {fall.id} doppelt: {faelle[fall.id].ordner}, {toml}")
            faelle[fall.id] = fall
    return sorted(faelle.values(), key=lambda f: (PRUEFARTEN.index(f.pruefart), f.id))


def stand_herstellen(fall: Fall, ziel: Path) -> None:
    """Kopiert das Beispielprojekt nach `ziel` und wendet `eingabe/aenderung.patch` an."""
    shutil.copytree(fall.projekt, ziel, ignore=_IGNORIEREN, dirs_exist_ok=True)
    patch = fall.eingabe / "aenderung.patch"
    if patch.is_file():
        patch_anwenden(ziel, patch.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- Patch


@dataclass
class _Dateipatch:
    alt: str | None
    neu: str | None
    hunks: list[tuple[int, int, list[str]]]


def _pfad(kopf: str) -> str | None:
    pfad = kopf.split("\t")[0].strip()
    if pfad == "/dev/null":
        return None
    return pfad[2:] if pfad[:2] in ("a/", "b/") else pfad


def _zerlegen(patch: str) -> list[_Dateipatch]:
    dateien: list[_Dateipatch] = []
    zeilen = patch.split("\n")
    i = 0
    while i < len(zeilen):
        zeile = zeilen[i]
        if zeile.startswith("--- ") and i + 1 < len(zeilen) and zeilen[i + 1].startswith("+++ "):
            dateien.append(_Dateipatch(_pfad(zeile[4:]), _pfad(zeilen[i + 1][4:]), []))
            i += 2
            continue
        if (m := _HUNK.match(zeile)) and dateien:
            alt_n = int(m[2]) if m[2] is not None else 1
            neu_n = int(m[4]) if m[4] is not None else 1
            inhalt: list[str] = []
            i += 1
            while (alt_n > 0 or neu_n > 0) and i < len(zeilen):
                z = zeilen[i]
                art = z[:1] or " "  # eine ganz leere Zeile ist eine leere Kontextzeile
                if art not in " +-":
                    raise KorpusFehler(f"Hunk zu kurz vor Zeile {i + 1}: {z!r}")
                inhalt.append(art + z[1:])
                alt_n -= art != "+"
                neu_n -= art != "-"
                i += 1
            if i < len(zeilen) and zeilen[i].startswith("\\"):
                inhalt.append("\\")
                i += 1
            dateien[-1].hunks.append((int(m[1]), int(m[2]) if m[2] is not None else 1, inhalt))
            continue
        i += 1
    return dateien


def _anwenden(alt: list[str], d: _Dateipatch) -> list[str]:
    """`alt` und Ergebnis als Zeilen mit Zeilenende (letzte Zeile womöglich ohne)."""
    neu: list[str] = []
    pos = 0
    for start, anzahl, inhalt in d.hunks:
        ziel = start if anzahl == 0 else start - 1
        if ziel < pos or ziel > len(alt):
            raise KorpusFehler(f"{d.alt or d.neu}: Hunk bei Zeile {start} passt nicht")
        neu += alt[pos:ziel]
        pos = ziel
        for k, z in enumerate(inhalt):
            if z == "\\":
                continue
            text = z[1:] + ("" if k + 1 < len(inhalt) and inhalt[k + 1] == "\\" else "\n")
            if z[0] in " -":
                if pos >= len(alt) or alt[pos] != text:
                    raise KorpusFehler(f"{d.alt}: Zeile {pos + 1} weicht vom Patch ab")
                pos += 1
            if z[0] in " +":
                neu.append(text)
    return neu + alt[pos:]


def patch_anwenden(stand: Path, patch: str) -> list[str]:
    """Wendet einen Unified Diff (Pfade `a/…`, `b/…`) streng auf `stand` an.

    Gibt die Pfade des neuen Stands zurück. Ein Fehler lässt bereits geschriebene Dateien stehen:
    Der Stand ist ein Wegwerfordner."""
    geaendert = []
    for d in _zerlegen(patch):
        if d.alt is not None:
            alt_datei = stand / d.alt
            if not alt_datei.is_file():
                raise KorpusFehler(f"{d.alt}: Datei fehlt im Beispielprojekt")
            alt = alt_datei.read_text(encoding="utf-8").splitlines(keepends=True)
        else:
            alt = []
        ergebnis = _anwenden(alt, d)
        if d.neu is None:
            (stand / str(d.alt)).unlink()
            continue
        ziel = stand / d.neu
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_text("".join(ergebnis), encoding="utf-8")
        if d.alt is not None and d.alt != d.neu:
            (stand / d.alt).unlink()
        geaendert.append(d.neu)
    return geaendert
