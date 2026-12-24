"""Das Sandbox-Testabbild (docs/spec/12 Abschnitt 3) installiert pytest und ruff mit denselben
Versionen und Hashes wie `requirements/dev.txt`; keine Abhängigkeit kommt neu hinzu."""

import re

from tests.hilfen.spec_tabelle import WURZEL

ANFORDERUNGEN = WURZEL / "werkzeuge" / "testabbild" / "anforderungen.txt"
DEV = WURZEL / "requirements" / "dev.txt"


def bloecke(text: str) -> dict[str, list[str]]:
    """Paketname → [Kopfzeile, Hashzeilen …], ohne Kommentare."""
    ergebnis: dict[str, list[str]] = {}
    aktuell: list[str] | None = None
    for zeile in text.splitlines():
        if re.match(r"^[a-z0-9]", zeile):
            aktuell = ergebnis.setdefault(zeile.split("==")[0], [zeile.rstrip(" \\")])
        elif aktuell is not None and zeile.strip().startswith("--hash="):
            aktuell.append(zeile.strip().rstrip(" \\"))
    return ergebnis


def test_pakete_gleich_wie_in_den_entwicklungsabhaengigkeiten() -> None:
    eigen = bloecke(ANFORDERUNGEN.read_text(encoding="utf-8"))
    dev = bloecke(DEV.read_text(encoding="utf-8"))
    assert {"pytest", "ruff"} <= set(eigen)
    for name, block in eigen.items():
        assert dev.get(name) == block, f"{name} weicht von requirements/dev.txt ab"


def test_abbild_installiert_nur_mit_hashes() -> None:
    dockerfile = (WURZEL / "werkzeuge" / "testabbild" / "Dockerfile").read_text(encoding="utf-8")
    assert "--require-hashes --no-deps" in dockerfile
    assert re.search(r"^FROM python:3\.13-slim$", dockerfile, re.M)
    assert "install -y --no-install-recommends git" in dockerfile
