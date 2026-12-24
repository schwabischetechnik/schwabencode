"""Echte Fälle auslesen (docs/spec/11-messung-m0.md Abschnitt 4 und 8).

Getestet nur mit künstlichen Dateien unter `tests/hilfen/protokolle/`: direkte Antwort, spätere
Benachrichtigung, Aufruf ohne Ergebnis, dazu eine Datei eines Belegordners.
"""

import json
import tomllib
from pathlib import Path

import pytest

from schwabencode_kern.messung.auslesen import AuslesenVerweigert, auslesen, bericht_text
from schwabencode_kern.messung.korpus import laden

WURZEL = Path(__file__).resolve().parents[2]
PROTOKOLLE = WURZEL / "tests" / "hilfen" / "protokolle"


def _faelle(ziel: Path) -> dict[str, tuple[dict, dict, str]]:
    """Je Aufruf (`tool_use_id` bzw. Belegdatei): Kopf, Erwartung, Eingabe."""
    ergebnis = {}
    for toml in sorted(ziel.glob("faelle/*/*/fall.toml")):
        kopf = tomllib.loads(toml.read_text(encoding="utf-8"))
        erwartet = json.loads((toml.parent / "erwartet.json").read_text(encoding="utf-8"))
        eingabe = (toml.parent / "eingabe" / "auftrag.md").read_text(encoding="utf-8")
        ergebnis[kopf["aufruf"]] = (kopf, erwartet, eingabe)
    return ergebnis


@pytest.fixture
def ziel(tmp_path: Path) -> Path:
    return tmp_path / "privat"


def test_drei_protokolle_ergeben_die_erwarteten_faelle(ziel: Path) -> None:
    auslesen(PROTOKOLLE, ziel)
    faelle = _faelle(ziel)
    assert set(faelle) == {
        "toolu_m2direkt01",
        "toolu_m2direkt02",
        "toolu_m2spaet01",
        "toolu_m2spaet02",
        "cg-diff-reviewer-review-01.md",
    }
    kopf, erwartet, eingabe = faelle["toolu_m2direkt01"]
    assert (kopf["pruefart"], kopf["quelle"], kopf["geprueft"]) == ("diff-review", "echt", False)
    assert kopf["zuordnung"] == "direkt"
    assert erwartet["befunde"] == [
        {
            "datei": "src/kasse.php",
            "zeile_von": 42,
            "zeile_bis": 42,
            "art": "sonstiges",
            "schwere": "kritisch",
            "stichwort": "Rabatt rechnet mit ganzen Euro",
        }
    ]
    assert eingabe.startswith("Lies den folgenden Diff kalt")

    kopf, erwartet, _ = faelle["toolu_m2direkt02"]
    assert (kopf["pruefart"], kopf["kategorie"], erwartet) == (
        "plan-review",
        "sauber",
        {"befunde": []},
    )

    kopf, erwartet, _ = faelle["toolu_m2spaet01"]
    assert (kopf["pruefart"], kopf["zuordnung"]) == ("audit-security", "benachrichtigung")
    assert [(b["datei"], b["zeile_von"]) for b in erwartet["befunde"]] == [("src/eingabe.php", 15)]

    kopf, erwartet, _ = faelle["toolu_m2spaet02"]
    assert (kopf["pruefart"], kopf["zuordnung"]) == ("diff-review", "ersatzregel")
    assert erwartet["befunde"][0]["stichwort"] == "Index läuft über das Listenende"
    assert erwartet["befunde"][0]["schwere"] == "warnung"

    kopf, erwartet, eingabe = faelle["cg-diff-reviewer-review-01.md"]
    assert (kopf["pruefart"], kopf["zuordnung"]) == ("diff-review", "belegordner")
    assert [(b["datei"], b["zeile_von"]) for b in erwartet["befunde"]] == [
        ("buecherei/ausleihe.py", 63)
    ]
    assert "1111111..2222222" in eingabe and "## Befunde" not in eingabe


def test_bericht(ziel: Path) -> None:
    bericht = auslesen(PROTOKOLLE, ziel)
    assert bericht.je_agent == {
        "cg-audit-layer": {
            "gefunden": 1,
            "mit_ergebnis": 1,
            "mit_befunden": 1,
            "sauber": 0,
            "nicht_zuordenbar": 0,
        },
        "cg-diff-leser": {
            "gefunden": 1,
            "mit_ergebnis": 1,
            "mit_befunden": 1,
            "sauber": 0,
            "nicht_zuordenbar": 0,
        },
        "cg-diff-reviewer": {
            "gefunden": 2,
            "mit_ergebnis": 1,
            "mit_befunden": 1,
            "sauber": 0,
            "nicht_zuordenbar": 1,
        },
        "cg-plan-reviewer": {
            "gefunden": 1,
            "mit_ergebnis": 1,
            "mit_befunden": 0,
            "sauber": 1,
            "nicht_zuordenbar": 0,
        },
    }
    assert bericht.belegdateien == {"gefunden": 1, "mit_befunden": 1, "sauber": 0}
    assert [a for _, a in bericht.ersatzregel] == ["toolu_m2spaet02"]
    text = bericht_text(bericht)
    assert "Ersatzregel" in text and "toolu_m2spaet02" in text
    assert "privat" in text and "interne Namen" in text


def test_geheimnisse_werden_geschwaerzt(ziel: Path) -> None:
    auslesen(PROTOKOLLE, ziel)
    _, _, eingabe = _faelle(ziel)["toolu_m2direkt01"]
    assert "Wq8rTz3mK1vb" not in eingabe
    assert "[geschwärzt]" in eingabe
    alles = "".join(p.read_text(encoding="utf-8") for p in ziel.rglob("*") if p.is_file())
    assert "Wq8rTz3mK1vb" not in alles


def test_ausgelesene_faelle_misst_das_programm_nicht(ziel: Path) -> None:
    auslesen(PROTOKOLLE, ziel)
    assert laden([ziel]) == []


def test_verweigert_ziel_im_repo(tmp_path: Path) -> None:
    with pytest.raises(AuslesenVerweigert):
        auslesen(PROTOKOLLE, WURZEL / "korpus" / "privat")
    repo = tmp_path / "anderes"
    (repo / ".git").mkdir(parents=True)
    (repo / "korpus").mkdir()
    with pytest.raises(AuslesenVerweigert):
        auslesen(PROTOKOLLE, repo / "unter" / "ziel")
    assert not (repo / "unter").exists()


def test_ziel_in_fremdem_repo_ohne_korpus_ist_erlaubt(tmp_path: Path) -> None:
    (tmp_path / "notizen" / ".git").mkdir(parents=True)
    auslesen(PROTOKOLLE, tmp_path / "notizen" / "faelle-privat")
    assert any((tmp_path / "notizen" / "faelle-privat").rglob("fall.toml"))


def test_zweiter_lauf_ueberschreibt_nicht_doppelt(ziel: Path) -> None:
    auslesen(PROTOKOLLE, ziel)
    vorher = sorted(p.relative_to(ziel) for p in ziel.rglob("*"))
    auslesen(PROTOKOLLE, ziel)
    assert sorted(p.relative_to(ziel) for p in ziel.rglob("*")) == vorher
