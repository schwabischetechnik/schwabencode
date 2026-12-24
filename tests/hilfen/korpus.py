"""Hilfen für den Korpus-Selbsttest (11 Abschnitt 3 und 8).

Liest die Fälle unter `korpus/faelle/`, stellt den Stand eines Beispielprojekts in einem
temporären Verzeichnis her, wendet Patches an und führt Tests der Beispielprojekte aus.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
KORPUS = WURZEL / "korpus"
PROJEKTE = {"buecherei-py": "py", "kasse-php": "php"}

# Tabelle „Umfang des gebauten Korpus“ (11 Abschnitt 3): Prüfart → (mit Fehler, sauber, Kategorien).
MINDESTMENGEN: dict[str, tuple[int, int, frozenset[str]]] = {
    "plan-review": (
        12,
        6,
        frozenset(
            {
                "falsche_behauptung",
                "fehlender_konsument",
                "fehlendes_kriterium",
                "luecke_fehlerfall",
                "umgehung",
                "beispielwert_in_logik",
            }
        ),
    ),
    "audit-logik": (
        12,
        6,
        frozenset(
            {
                "logikfehler",
                "randfall",
                "fehlerbehandlung",
                "toter_code",
                "beispielwert_in_logik",
                "fehlende_pruefung",
            }
        ),
    ),
    "audit-security": (
        12,
        6,
        frozenset(
            {"injektion", "fehlende_berechtigung", "geheimnis", "fehlende_pruefung", "datenverlust"}
        ),
    ),
    "diff-review": (
        16,
        8,
        frozenset(
            {
                "logikfehler",
                "randfall",
                "fehlender_test",
                "abgeschwaechter_test",
                "umgehung",
                "doppelung",
                "fehlerbehandlung",
                "fehlende_berechtigung",
            }
        ),
    ),
    "f-ursache": (8, 4, frozenset()),
}

# 05 Abschnitt 6: Arten für Plan-Befunde und für Code-Befunde.
PLAN_ARTEN = frozenset(
    {
        "falsche_behauptung",
        "fehlender_konsument",
        "fehlendes_kriterium",
        "nicht_pruefbar",
        "luecke_fehlerfall",
        "beispielwert_in_logik",
        "umgehung",
        "sonstiges",
    }
)
CODE_ARTEN = frozenset(
    {
        "logikfehler",
        "randfall",
        "fehlende_pruefung",
        "fehlerbehandlung",
        "fehlender_test",
        "abgeschwaechter_test",
        "toter_code",
        "doppelung",
        "ineffizienz",
        "injektion",
        "fehlende_berechtigung",
        "geheimnis",
        "datenverlust",
        "schema_abweichung",
        "fehlender_index",
        "beispielwert_in_logik",
        "slop",
        "umgehung",
        "sonstiges",
    }
)
PLAN_ABSCHNITTE = frozenset(
    {"ziel", "behauptungen", "schritte", "akzeptanzkriterien", "offene_entscheidungen", "risiken"}
)
ABSICHTEN = frozenset({"defekt", "gewollt", "gewollt_aber_unsichtbar"})
SCHWEREN = frozenset({"kritisch", "warnung"})

# Abschließende Wortliste aus 11 Abschnitt 3, ohne Groß-/Kleinschreibung.
VERBOTENE_WOERTER = (
    "bug",
    "absichtlich",
    "eingebaut",
    "fehlerhaft",
    "korpus",
    "testfall für",
    "falsch hier",
    "hack",
)

FALL_FELDER = frozenset(
    {"id", "pruefart", "projekt", "kategorie", "teil", "quelle", "schwierigkeit", "beschreibung"}
)
# A301: optionales Feld für saubere Fälle mit verdächtig aussehender Stelle.
FALL_FELDER_OPTIONAL = frozenset({"verdaechtig"})
FEHLERBERICHT_FELDER = frozenset(
    {"titel", "erwartet", "beobachtet", "schritte", "protokollauszug", "umgebung"}
)


@dataclass(frozen=True)
class Fall:
    ordner: Path
    kopf: dict
    erwartet: dict

    @property
    def id(self) -> str:
        return str(self.kopf["id"])

    @property
    def pruefart(self) -> str:
        return str(self.kopf["pruefart"])

    @property
    def projekt(self) -> str:
        return str(self.kopf["projekt"])

    @property
    def sauber(self) -> bool:
        return self.kopf["kategorie"] == "sauber"

    @property
    def ist_code_fall(self) -> bool:
        return self.pruefart != "plan-review"

    @property
    def eingabe(self) -> Path:
        return self.ordner / "eingabe"


def fall_ordner() -> list[Path]:
    basis = KORPUS / "faelle"
    if not basis.is_dir():
        return []
    return sorted(p for p in basis.glob("*/*") if p.is_dir())


def fall_laden(ordner: Path) -> Fall:
    kopf = tomllib.loads((ordner / "fall.toml").read_text(encoding="utf-8"))
    erwartet = json.loads((ordner / "erwartet.json").read_text(encoding="utf-8"))
    return Fall(ordner, kopf, erwartet)


def alle_faelle() -> list[Fall]:
    return [fall_laden(o) for o in fall_ordner()]


def stand_herstellen(projekt: str, ziel: Path) -> Path:
    """Kopiert das Beispielprojekt nach `ziel/<projekt>` und gibt den Pfad zurück."""
    stand = ziel / projekt
    shutil.copytree(
        KORPUS / "projekte" / projekt,
        stand,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
    )
    return stand


def ausfuehren(befehl: list[str], ordner: Path, zeit: int = 120) -> subprocess.CompletedProcess:
    # Die Beispielprojekte brauchen nur pytest selbst. Die Plugins des Entwicklungsabbilds
    # (pytest-django, pytest-cov, hypothesis) würden jeden Lauf um Sekunden verlängern. Der
    # gemeinsame Bytecode-Ordner gilt für alle Läufe, auch wenn site-packages nicht schreibbar ist.
    umgebung = os.environ | {
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHONPYCACHEPREFIX": str(Path(tempfile.gettempdir()) / "schwabencode-korpus-pycache"),
    }
    return subprocess.run(
        befehl,
        cwd=ordner,
        capture_output=True,
        text=True,
        timeout=zeit,
        check=False,
        env=umgebung,
    )


def patch_anwenden(stand: Path, patch: Path) -> subprocess.CompletedProcess:
    """Wendet einen Patch (Pfade `a/…`, `b/…` relativ zur Projektwurzel) mit git an."""
    return ausfuehren(["git", "apply", "--whitespace=nowarn", str(patch)], stand)


def projekttests(stand: Path, projekt: str) -> subprocess.CompletedProcess:
    if PROJEKTE[projekt] == "py":
        return ausfuehren(["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"], stand)
    return ausfuehren(["php", "tests/lauf.php"], stand)


def belegtest(stand: Path, projekt: str, beleg: Path) -> subprocess.CompletedProcess:
    """Führt den Beleg-Test eines Falls im Stand aus (Python: mit den Fixtures des Projekts)."""
    if PROJEKTE[projekt] == "py":
        ziel = stand / "tests" / "test_beleg_fall.py"
        shutil.copyfile(beleg / "test.py", ziel)
        return ausfuehren(
            ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ziel)], stand
        )
    return ausfuehren(["php", "tests/lauf.php", str(beleg / "test.php")], stand)


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def geaenderte_zeilen(patch_text: str) -> dict[str, set[int]]:
    """Zeilennummern im neuen Stand, die der Patch hinzufügt, je Datei (Pfad ohne `b/`)."""
    ergebnis: dict[str, set[int]] = {}
    datei = ""
    zeile = 0
    for text in patch_text.splitlines():
        if text.startswith("+++ "):
            datei = text[4:].split("\t")[0].removeprefix("b/")
            ergebnis.setdefault(datei, set())
        elif treffer := _HUNK.match(text):
            zeile = int(treffer.group(1))
        elif text.startswith("+"):
            ergebnis[datei].add(zeile)
            zeile += 1
        elif text.startswith(" ") or text == "":
            # Leere Zeile im Hunk: git liest sie als leere Kontextzeile.
            zeile += 1
    return ergebnis


def hinzugefuegte_zeilen(patch_text: str) -> list[str]:
    return [z[1:] for z in patch_text.splitlines() if z.startswith("+") and not z.startswith("+++")]


def verbotene_woerter(text: str) -> list[str]:
    klein = text.lower()
    return [w for w in VERBOTENE_WOERTER if w in klein]


def befehle_des_projekts(projekt: str) -> set[str]:
    pfad = KORPUS / "projekte" / projekt / ".schwabencode" / "projekt.toml"
    return set(tomllib.loads(pfad.read_text(encoding="utf-8"))["befehle"])


class OrdnerZugriff:
    """Dateizugriff nach 05 Abschnitt 7 auf einen Ordner (Pfad oder Glob relativ zur Wurzel)."""

    def __init__(self, wurzel: Path) -> None:
        self.wurzel = wurzel

    def finde(self, muster: str) -> list[str]:
        return sorted(
            p.relative_to(self.wurzel).as_posix() for p in self.wurzel.glob(muster) if p.is_file()
        )

    def lies(self, pfad: str) -> str | None:
        datei = self.wurzel / pfad
        return datei.read_text(encoding="utf-8") if datei.is_file() else None
