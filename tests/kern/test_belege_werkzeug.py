"""Test des Belegwerkzeugs `werkzeuge/belege.py` mit passenden und nicht passenden Eingaben."""

import hashlib
import importlib.util
import re
from pathlib import Path

import pytest

_pfad = Path(__file__).resolve().parents[2] / "werkzeuge" / "belege.py"
_spec = importlib.util.spec_from_file_location("belege", _pfad)
assert _spec is not None and _spec.loader is not None
belege = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(belege)

TABELLE = """\
## 5. Abnahme je Baustufe

| Stufe | Inhalt | Abnahmekommandos |
|---|---|---|
| B0 | Gerüst | `make abbild` · `pytest tests/architektur` · `test -f LICENSE` |
| B1 | Kern | `pytest tests/kern/test_git.py` |

## 6. Abschlussprüfung
"""

SKRIPT = """\
b0() {
    # Kommentar
    make abbild
    ent pytest tests/architektur

    test -f LICENSE
}

b1() {
    ent pytest tests/kern/test_git.py
}
"""


def test_tabellenzeile_liest_nur_die_gewaehlte_stufe() -> None:
    assert belege.tabellenzeile(TABELLE, "B0") == [
        "make abbild",
        "pytest tests/architektur",
        "test -f LICENSE",
    ]
    assert belege.tabellenzeile(TABELLE, "B1") == ["pytest tests/kern/test_git.py"]


def test_tabellenzeile_unbekannte_stufe_ist_fehler() -> None:
    with pytest.raises(LookupError):
        belege.tabellenzeile(TABELLE, "B9")


def test_funktionskommandos_ohne_kommentar_leerzeile_und_praefix() -> None:
    assert belege.funktionskommandos(SKRIPT, "B0") == [
        "make abbild",
        "pytest tests/architektur",
        "test -f LICENSE",
    ]


def test_funktionskommandos_fehlende_funktion_ist_fehler() -> None:
    with pytest.raises(LookupError):
        belege.funktionskommandos(SKRIPT, "B5")


@pytest.mark.parametrize(
    ("zeile", "erwartet"),
    [
        ("35 passed in 4.02s", {"passed": 35}),
        ("=========== 18 passed in 0.30s ===========", {"passed": 18}),
        ("1 failed, 4 passed in 3.35s", {"failed": 1, "passed": 4}),
        ("5 passed, 2 warnings in 1.20s", {"passed": 5, "warnings": 2}),
        ("3 passed, 1 skipped in 0.10s", {"passed": 3, "skipped": 1}),
        ("2 passed, 1 xfailed in 0.10s", {"passed": 2, "xfailed": 1}),
        ("35 passed in 4.02s (0:00:04)", {"passed": 35}),
    ],
)
def test_zusammenfassung_wird_erkannt(zeile: str, erwartet: dict[str, int]) -> None:
    assert belege.pytest_zusammenfassungen(zeile) == [erwartet]


@pytest.mark.parametrize(
    "zeile",
    [
        "7 tests collected in 0.01s",
        "collected 3 items",
        "no tests ran in 0.01s",
        "Required test coverage of 85.0% reached. Total coverage: 100.00%",
        "git hat 5 passed Dateien in 3s erkannt",
    ],
)
def test_andere_zeilen_sind_keine_zusammenfassung(zeile: str) -> None:
    assert belege.pytest_zusammenfassungen(zeile) == []


def test_uebersprungen_gruen_und_rot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gut = tmp_path / "gut.log"
    gut.write_text("35 passed in 4.02s\n18 passed in 0.3s\n", encoding="utf-8")
    assert belege.uebersprungen(2, str(gut)) == 0

    uebersprungen = tmp_path / "skip.log"
    uebersprungen.write_text("34 passed, 1 skipped in 4.02s\n", encoding="utf-8")
    assert belege.uebersprungen(1, str(uebersprungen)) == 1

    erwartet = tmp_path / "wenig.log"
    erwartet.write_text("35 passed in 4.02s\n", encoding="utf-8")
    assert belege.uebersprungen(2, str(erwartet)) == 1

    fehlschlag = tmp_path / "rot.log"
    fehlschlag.write_text("1 failed, 4 passed in 3.35s\n", encoding="utf-8")
    assert belege.uebersprungen(1, str(fehlschlag)) == 1
    assert "NICHT in Ordnung" in capsys.readouterr().out


def test_tabellenzeilen_nimmt_erste_spalte_ohne_kopf_und_trenner() -> None:
    text = (
        "## 6. Tests\n\nText.\n\n| Test | Regel |\n|---|---|\n"
        "| `test_a` | x |\n| `test_b` | y |\n\nNach der Tabelle.\n| `test_c` | z |\n\n"
        "## 7. Weiter\n"
    )
    assert belege.tabellenzeilen(text, "## 6.") == ["test_a", "test_b"]


def test_tabellen_vergleicht_zeilen_mit_faellen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs" / "spec").mkdir(parents=True)
    (tmp_path / "docs" / "spec" / "01-architektur.md").write_text(
        "## 6. Tests\n\n| Test | Regel |\n|---|---|\n| `test_a` | x |\n| `test_b` | y |\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(belege, "WURZEL", tmp_path)
    monkeypatch.setitem(
        belege.TABELLEN,
        "BX",
        [("docs/spec/01-architektur.md", "## 6.", "tests/architektur/test_architektur.py")],
    )
    kopf = "tests/architektur/test_architektur.py::"

    vollstaendig = tmp_path / "ids1.txt"
    vollstaendig.write_text(f"{kopf}test_a\n{kopf}test_b\n\n2 tests collected\n", encoding="utf-8")
    assert belege.tabellen("BX", str(vollstaendig)) == 0

    zu_wenig = tmp_path / "ids2.txt"
    zu_wenig.write_text(f"{kopf}test_a\n", encoding="utf-8")
    assert belege.tabellen("BX", str(zu_wenig)) == 1

    falscher_name = tmp_path / "ids3.txt"
    falscher_name.write_text(f"{kopf}test_a\n{kopf}test_c\n", encoding="utf-8")
    assert belege.tabellen("BX", str(falscher_name)) == 1

    zu_viele = tmp_path / "ids4.txt"
    zu_viele.write_text(f"{kopf}test_a\n{kopf}test_b\n{kopf}test_b[1]\n", encoding="utf-8")
    assert belege.tabellen("BX", str(zu_viele)) == 1


def test_tabellen_ohne_eingetragene_tabelle_ist_nicht_gruen(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Eine Stufe ohne Eintrag in TABELLEN und ZEILENTABELLEN prüft nichts: kein Grün (A282)."""
    ids = tmp_path / "ids.txt"
    ids.write_text("tests/t.py::test_a\n", encoding="utf-8")
    assert "BY" not in belege.TABELLEN and "BY" not in belege.ZEILENTABELLEN
    assert belege.tabellen("BY", str(ids)) == 1
    assert "keine Tabelle eingetragen" in capsys.readouterr().out


def test_tabellen_ausdruecklich_ohne_tabelle_nennt_den_grund(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = tmp_path / "ids.txt"
    ids.write_text("tests/t.py::test_a\n", encoding="utf-8")
    monkeypatch.setitem(belege.OHNE_TABELLE, "BY", "A9: Tabellen in BX belegt")
    assert belege.tabellen("BY", str(ids)) == 0
    assert "A9: Tabellen in BX belegt" in capsys.readouterr().out
    # Eine leere Liste ist keine Erklärung: nur OHNE_TABELLE macht eine leere Stufe grün.
    monkeypatch.delitem(belege.OHNE_TABELLE, "BY")
    monkeypatch.setitem(belege.ZEILENTABELLEN, "BY", [])
    assert belege.tabellen("BY", str(ids)) == 1


def test_jede_abnahmestufe_hat_tabelleneintraege() -> None:
    """Jede Stufe in STUFEN von abnahme.sh hat Einträge oder steht in OHNE_TABELLE (A282)."""
    skript = (belege.WURZEL / "werkzeuge" / "abnahme.sh").read_text(encoding="utf-8")
    treffer = re.search(r"^STUFEN=\((.*?)\)", skript, re.M)
    assert treffer is not None
    stufen = treffer.group(1).split()
    assert "B1" in stufen
    ohne = [
        s
        for s in stufen
        if not (belege.TABELLEN.get(s) or belege.ZEILENTABELLEN.get(s) or s in belege.OHNE_TABELLE)
    ]
    assert ohne == []


def test_annahme_belegt_nennt_die_stufe_als_ganzes_wort() -> None:
    zeile = f"A9 | 12 §5 Zeile B10 weicht von {belege.URSPRUNG} ab"
    assert belege.annahme_belegt(zeile, "B10")
    assert not belege.annahme_belegt(zeile, "B1")  # B1 ist nicht B10
    assert belege.annahme_belegt(f"A9 | 12 §5, B1: {belege.URSPRUNG}", "B1")
    assert not belege.annahme_belegt(f"x | 12 §5, B1: {belege.URSPRUNG}", "B1")


def test_tabellenzeilen_waehlt_die_nte_tabelle_und_meldet_eine_fehlende() -> None:
    text = (
        "## 3. Teil\n\n| A | B |\n|---|---|\n| eins | x |\n\nText\n\n"
        "| C | D |\n|---|---|\n| **zwei** | y |\n| drei | z |\n"
    )
    assert belege.tabellenzeilen(text, "## 3.", 1) == ["eins"]
    assert belege.tabellenzeilen(text, "## 3.", 2) == ["zwei", "drei"]
    with pytest.raises(LookupError):
        belege.tabellenzeilen(text, "## 3.", 3)


def test_tabellenzellen_liefert_alle_zellen_und_endet_am_abschnitt() -> None:
    text = (
        "## 1. A\n\n| K | x |\n|---|---|\n| `r1` | a |\n| **r2** | b |\n\ntext\n\n"
        "| L | y |\n|:--|--|\n| q | c |\n\n## 2. B\n| K | x |\n|--|--|\n| nein | z |\n"
    )
    assert belege.tabellenzellen(text, "## 1.", 1) == [["`r1`", "a"], ["**r2**", "b"]]
    assert belege.tabellenzellen(text, "## 1.", 2) == [["q", "c"]]
    assert belege.tabellenzeilen(text, "## 2.") == ["nein"]


def test_zeilentabellen_pruefen_fallzahl_zeilenzahl_und_namen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "spec.md").write_text(
        "## 1. Regeln\n\n| Regel | x |\n|---|---|\n| `r1` | a |\n| `r10` | b |\n", encoding="utf-8"
    )
    monkeypatch.setattr(belege, "WURZEL", tmp_path)
    t = "tests/t.py::"
    tabelle = ("spec.md", "## 1.", 1)

    def pruefe(eintrag: object, faelle: list[str]) -> int:
        monkeypatch.setitem(belege.ZEILENTABELLEN, "BX", [eintrag])
        return belege.zeilentabellen("BX", faelle)

    gut = belege.Zeilentabelle("gut", tabelle, (f"{t}test_a",), 2)
    assert pruefe(gut, [f"{t}test_a[r1]", f"{t}test_a[r10]"]) == 0  # Name als Wort
    assert pruefe(gut, [f"{t}test_a[z01-x]", f"{t}test_a[z02-y]"]) == 0  # Nummer
    assert pruefe(gut, [f"{t}test_a[r1]"]) == 1  # Fallzahl weicht ab
    assert pruefe(gut, [f"{t}test_a[r1]", f"{t}test_a[r3]"]) == 1  # Zeile r10 ohne Fall
    assert pruefe(gut, [f"{t}test_a[r10]", f"{t}test_a[r10-b]"]) == 1  # r1 ist nicht r10
    assert pruefe(gut, [f"{t}test_a[z01-x]", f"{t}test_a[z01-y]"]) == 1  # z02 fehlt
    assert pruefe(gut, [f"{t}test_a", f"{t}test_a"]) == 1  # Fälle ohne Kennung decken nichts

    # Zwei Zeilen gleichen Namens brauchen zwei Fälle: ein Fall deckt nur eine Zeile.
    (tmp_path / "gleich.md").write_text(
        "## 1. Regeln\n\n| Regel | x |\n|---|---|\n| `r1` | a |\n| `r1` | b |\n", encoding="utf-8"
    )
    doppelt = belege.Zeilentabelle("doppelt", ("gleich.md", "## 1.", 1), (f"{t}test_a",), 2)
    assert pruefe(doppelt, [f"{t}test_a[r1]", f"{t}test_a[r1-x]"]) == 0
    assert pruefe(doppelt, [f"{t}test_a[r1]", f"{t}test_a[r1]"]) == 0
    assert pruefe(doppelt, [f"{t}test_a[r1]", f"{t}test_a[r3]"]) == 1

    # Eine eingefrorene Zahl macht eine Tabelle mit weniger Fällen als Zeilen nie grün.
    zu_klein = belege.Zeilentabelle("klein", tabelle, (f"{t}test_a",), 1)
    assert pruefe(zu_klein, [f"{t}test_a[r1]"]) == 1
    # Mehr Fälle als Zeilen sind in Ordnung, wenn jede Zeile ihren Fall hat und die Zahl stimmt.
    viele = belege.Zeilentabelle("viele", tabelle, (f"{t}test_a",), 4)
    assert pruefe(viele, [f"{t}test_a[r1-{i}]" for i in "ab"] + [f"{t}test_a[r10-c]"] * 2) == 0

    praefix = belege.Zeilentabelle("praefix", None, (f"{t}test_v*",), 3)
    assert pruefe(praefix, [f"{t}test_v1", f"{t}test_v2[a]", f"{t}test_v10"]) == 0
    assert pruefe(praefix, [f"{t}test_v1", f"{t}test_w"]) == 1
    assert belege.zeilentabellen("unbekannt", []) == 0


def test_ursprungsfassung_liegt_unveraendert_bei() -> None:
    """Die Tabelle 12 aus dem Ursprungscommit liegt als Datei bei (Abnahme im Klon ohne Geschichte).
    Prüfsumme von `git show 6950985:docs/spec/12-tests-und-abnahme.md`, gemessen am 23.12.2026."""
    datei = belege.WURZEL / belege.URSPRUNG_TABELLE_12
    summe = hashlib.sha256(datei.read_bytes()).hexdigest()
    assert summe == "f638d7ec0d178c172d8a4ca64258d1ef0f3a04fb6fd41b9437dff85a526097d4"
    assert belege.tabellenzeile(datei.read_text(encoding="utf-8"), "B0")


def test_vergleich_braucht_keine_git_geschichte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`vergleich` liest die Ursprungsfassung aus der Datei: Ohne git im PATH (wie in einem Klon
    ohne den Ursprungscommit) bleibt das Ergebnis für B0 gleich."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert belege.vergleich("B0") == 0
    assert f"Vergleich 2: Zeile gleich der Fassung in {belege.URSPRUNG}" in capsys.readouterr().out
