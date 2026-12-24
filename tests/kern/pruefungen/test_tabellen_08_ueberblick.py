"""Tabelle 08 Abschnitt 1 (Überblick): je Prüfung Nr 1 bis 10 ein Fall.

Name, Art und „Sperrend“ stammen zur Laufzeit aus der Spec-Zeile. Jede Prüfung bekommt eine Eingabe,
bei der sie anschlägt; erwartet wird, dass der Bericht sie unter diesem Namen, mit dieser Art, an
der in der Spec genannten Stelle der Reihenfolge und mit der behaupteten Wirkung führt (sperrt der
Lauf, setzt sie die Sperrliste, liefert sie Werkzeugtreffer).
"""

import re
from collections.abc import Callable

import pytest

from schwabencode_kern.pruefungen.lauf import alle_ausfuehren
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Planschritt, Pruefeingabe
from tests.hilfen.spec_tabelle import Zeile, faelle

DATEI = "08-mechanische-pruefungen.md"
UEBERSCHRIFT = "## 1. Überblick"

SCHLUESSEL = "-----BEGIN RSA PRIVATE KEY-----\n"
FEHLER = Befehlsergebnis(1, "kaputt", 1, False)

# Nr -> (Eingabe, erwartete Sperrlisten-Kategorie oder None). Eine Nr ohne Eintrag ist rot.
Bauen = Callable[..., Pruefeingabe]


def _eingaben(bauen: Bauen) -> dict[int, tuple[Pruefeingabe, str | None]]:
    return {
        1: (bauen(befehlsergebnisse={"test": FEHLER}, sperrend=("test",)), None),
        2: (bauen(befehlsergebnisse={"typen": FEHLER}, zusatz=("typen",)), None),
        3: (bauen({"a.txt": (None, SCHLUESSEL)}), None),
        4: (
            bauen(
                {
                    "a.py": ("def berechne(x):\n    return x\n", "def rechne(x):\n    return x\n"),
                    "b.py": ("y = berechne(2)\n", "y = berechne(2)\n"),
                }
            ),
            None,
        ),
        5: (
            bauen(
                {
                    "tests/test_a.py": (
                        "def test_a():\n    assert 1 == 1\n",
                        "def test_a():\n    pass\n",
                    )
                }
            ),
            None,
        ),
        6: (bauen({"db/migrations/001.sql": (None, "CREATE TABLE x (a int);\n")}), "datenbank"),
        7: (bauen({"requirements.txt": ("a==1\n", "a==2\n")}), "abhaengigkeiten"),
        8: (bauen({"Dockerfile": (None, "FROM scratch\n")}), "deploy"),
        9: (
            bauen(
                {"b.py": (None, "x = 1\n")},
                plan=(Planschritt("code", ("a.py",)),),
            ),
            None,
        ),
        10: (bauen({"a.py": (None, "x = 1  # TODO: später\n")}), None),
    }


def _name(zeile: Zeile) -> str:
    """Name der Prüfung: das erste Wort in Rückstrichen; bei 1 und 2 der Befehlsname im Test."""
    wort = re.search(r"`([^`]+)`", zeile.zellen[1])
    assert wort is not None, f"Zeile {zeile.nr} nennt keine Prüfung"
    name = wort.group(1)
    if name.startswith("[pruefungen]."):
        return {"sperrend": "test", "zusatz": "typen"}[name.removeprefix("[pruefungen].")]
    return name


@pytest.mark.parametrize("zeile", faelle(DATEI, UEBERSCHRIFT))
def test_ueberblick(zeile: Zeile, bauen: Bauen) -> None:
    nr, name_zelle, art_zelle, sperrend_zelle, _eingabe = zeile.zellen
    assert nr == str(zeile.nr), "die Nr der Tabelle läuft nicht lückenlos"
    zeilen_nr = int(nr)
    name = _name(zeile)
    eingabe, kategorie = _eingaben(bauen)[zeilen_nr]
    bericht = alle_ausfuehren(eingabe)

    namen = [p.name for p in bericht.pruefungen]
    assert name in namen, f"{name} fehlt im Bericht: {namen}"
    pruefung = bericht.pruefungen[namen.index(name)]

    assert pruefung.art == art_zelle.lower()
    soll_sperrend = sperrend_zelle.startswith("ja")
    assert pruefung.sperrend is soll_sperrend
    # Reihenfolge: 3 bis 10 zuerst und in dieser Folge, dann die Projektbefehle 1 und 2.
    if zeilen_nr >= 3:
        assert namen.index(name) == zeilen_nr - 3
    else:
        assert namen.index(name) >= 8

    if soll_sperrend:
        # Scheitert eine sperrende Prüfung, ist der ganze Lauf nicht bestanden.
        assert not pruefung.bestanden and not bericht.bestanden
    else:
        # Eine nicht sperrende Prüfung kann anschlagen, ohne den Lauf zurückzuweisen.
        assert bericht.bestanden
    if "setzt Sperrliste" in sperrend_zelle:
        assert kategorie in bericht.sperrliste
        assert pruefung.treffer
    if "werkzeug_treffer" in sperrend_zelle:
        assert bericht.werkzeug_treffer
    if zeilen_nr == 3:
        # Zweite Eingabe der Zeile: Commit-Nachrichten.
        nur_nachricht = alle_ausfuehren(bauen(commit_nachrichten=(SCHLUESSEL,)))
        assert not nur_nachricht.bestanden
    if zeilen_nr in (9, 10):
        assert pruefung.treffer and name_zelle
