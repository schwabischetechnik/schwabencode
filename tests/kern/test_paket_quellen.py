# SPDX-License-Identifier: EUPL-1.2
"""Reine Quellen aus Rohdaten in `paket.py` (05 Z.135, plan-b4c-p23 §2.5, A586–A588)."""

import json
import re

from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern import paket
from schwabencode_kern.definition import projektdatei_lesen
from schwabencode_kern.git import DatierterCommit
from schwabencode_kern.pruefungen.typen import Treffer

PROJEKT_TOML = """
[projekt]
beschreibung = "Ein Beispiel in Python."

[befehle]
einrichten = "pip install -e ."
test = "pytest"
lint = "ruff check"
"""


def test_datei_text_nummeriert() -> None:
    assert paket.datei_text("a.py", "x = 1\ny = 2\n") == "### a.py\n    1| x = 1\n    2| y = 2"


def test_treffer_text_ohne_dubletten() -> None:
    t = [Treffer("a.py", 3, "  def f():\n", ""), Treffer("a.py", 3, "def f():", "x")]
    assert paket.treffer_text([*t, Treffer("b.py", 1, "f()", "")]) == [
        "a.py:3: def f():",
        "b.py:1: f()",
    ]


_DATEI = st.text("ab:1 ._ä", min_size=1).filter(lambda d: not re.search(r":\d+: ", d))
_TEXT = st.text("ab:1 ", max_size=8)
_TREFFER = st.builds(Treffer, _DATEI, st.integers(1, 999), _TEXT, st.just(""))


@given(st.lists(_TREFFER, max_size=6))
def test_treffer_dateien_kehrt_treffer_text_um(treffer: list[Treffer]) -> None:
    """A773: Format (`treffer_text`) und Lesart (`treffer_dateien`) stehen nebeneinander."""
    assert paket.treffer_dateien(paket.treffer_text(treffer)) == {t.datei for t in treffer}


def test_treffer_dateien_mit_zeilenmuster_im_text() -> None:
    """E1: Der Treffertext darf selbst `:<zahl>: ` enthalten, die Datei endet am ersten."""
    assert paket.treffer_dateien(['t.py:28: assert x == ["b.py:1: f()"]']) == {"t.py"}


def test_treffer_dateien_liest_str_zeilenweise() -> None:
    """E13: Ein `str` wird zeilenweise gelesen, nicht Zeichen für Zeichen."""
    assert paket.treffer_dateien("a.py:1: x\nb.py:2: y\n") == {"a.py", "b.py"}


def test_treffer_dateien_doppelpunkt_im_pfad() -> None:
    assert paket.treffer_dateien(["x:y.py:12: t"]) == {"x:y.py"}


def test_treffer_dateien_ueberspringt_fremde_zeilen_und_dubletten() -> None:
    zeilen = ["kein Treffer", "a.py:1: x", "a.py:2: y", "a.py:x: z", "a.py:3:ohne", ""]
    assert paket.treffer_dateien(zeilen) == {"a.py"}
    assert paket.treffer_dateien([]) == frozenset()


def test_commits_text_eine_zeile_je_commit() -> None:
    c = [DatierterCommit("a" * 40, "2026-12-01", "Erster"), DatierterCommit("b" * 40, "", "x")]
    assert paket.commits_text(c) == f"{'a' * 40} 2026-12-01 Erster\n{'b' * 40}  x"
    assert paket.commits_text([]) == ""


def test_projektbeschreibung_mit_befehlsnamen() -> None:
    text = paket.projektbeschreibung_text(projektdatei_lesen(PROJEKT_TOML, "dev_ssh"))
    assert text == "Ein Beispiel in Python.\n\nBefehle: einrichten, test, lint"


def test_projektbeschreibung_ohne_lesbare_datei_ist_leer() -> None:
    assert paket.projektbeschreibung_text(projektdatei_lesen("[kaputt", "dev_ssh")) == ""
    assert paket.projektbeschreibung_text(projektdatei_lesen(PROJEKT_TOML, "anderswo")) == ""
    assert paket.projektbeschreibung_text(None) == ""


def test_begriffe_aus_text_klassen_und_reihenfolge() -> None:
    text = (
        'Beim Aufruf von begruessung() in src/beispiel.py kommt "KeyError: name fehlt". '
        "Auch seite_laden und SeitenLeser sind betroffen, siehe `config.get`. "
        "Kurz: ab() und  in src/beispiel.py nochmal."
    )
    assert paket.begriffe_aus_text(text) == (
        "begruessung",
        "src/beispiel.py",
        "KeyError: name fehlt",
        "seite_laden",
        "SeitenLeser",
        "config.get",
    )


def test_begriffe_aus_text_gegenbeispiele() -> None:
    """SELFFIX: was passt, aber nicht soll, und was soll, aber nicht passen könnte."""
    # Satzende, Abkürzung, kurze Namen und Wörter mit Großbuchstaben am Anfang: kein Begriff.
    assert paket.begriffe_aus_text("Das ist das Ende. Danach ab() und z.B. Python.") == ()
    # Ein Pfad direkt vor `(` ist ein Aufruf mit Punkt, kein Pfad; Text in Zeichen nur ganz.
    assert paket.begriffe_aus_text("modul.laden(x) und `seite_laden(a)` und „Fehler 42“") == (
        "modul.laden",
        "seite_laden(a)",
        "Fehler 42",
    )
    # Zu kurzer oder zu langer Text in Zeichen ist kein Begriff, die Namen darin schon.
    assert paket.begriffe_aus_text('"abc" und "' + "x_y " * 30 + '"') == ("x_y",)


def test_begriffe_aus_text_hoechstens() -> None:
    text = " ".join(f"name_{i}" for i in range(30))
    assert len(paket.begriffe_aus_text(text)) == 12
    assert paket.begriffe_aus_text(text, hoechstens=2) == ("name_0", "name_1")
    assert paket.begriffe_aus_text("nur Prosa ohne Namen.") == ()


def _j(wert: object) -> str:
    return json.dumps(wert, ensure_ascii=False, indent=2)


PLAN = {"schritte": [{"dateien": ["src/a.py", "src/b/c.py"]}, {"dateien": ["src/a.py"]}]}


def test_spiegelbedarf_je_schritt() -> None:
    planung = {
        "erkundung": _j({"treffer": [{"datei": "src/x.py"}, {"datei": "src/x.py"}]}),
        "sammlung": _j({"betroffene_stellen": [{"datei": "src/s.py", "zeile": 1}]}),
        "ursache": _j({"wo": {"datei": "src/u.py", "zeile": 2}}),
        "wege": _j({"wege": [{"dateien": ["src/w1.py"]}, {"dateien": ["lib/w2.js"]}]}),
        "fehlerbericht": "Fehler in seite_laden",
    }
    b = paket.spiegelbedarf
    assert b("erkundung", None, planung) == paket.Spiegelbedarf((), ())
    assert b("planentwurf", None, planung) == paket.Spiegelbedarf(("src/x.py",), ())
    assert b("plan-review", PLAN, planung) == paket.Spiegelbedarf(
        ("src/a.py", "src/b/c.py"), ("a", "c")
    )
    assert b("plankorrektur", PLAN, planung) == paket.Spiegelbedarf(("src/a.py", "src/b/c.py"), ())
    assert b("f-sammeln", None, planung) == paket.Spiegelbedarf((), ("seite_laden",))
    assert b("f-ursache", None, planung) == paket.Spiegelbedarf(("src/s.py",), ())
    assert b("f-wege", None, planung) == paket.Spiegelbedarf(("src/u.py",), ("u",))
    assert b("f-validieren", None, planung) == paket.Spiegelbedarf(
        ("src/w1.py", "lib/w2.js"), ("src/w1.py", "lib/w2.js", "w1", "w2")
    )
    assert b("triage", None, planung) == paket.Spiegelbedarf((), ())


def test_spiegelbedarf_uebersprungener_vorgaenger_ohne_dateien() -> None:
    """E1/A597: `(übersprungen: …)` ist kein JSON; ohne `treffer` gibt es keine Dateien."""
    planung = {"erkundung": "(übersprungen: trivial)"}
    assert paket.spiegelbedarf("planentwurf", None, planung) == paket.Spiegelbedarf((), ())
    assert paket.spiegelbedarf("planentwurf", None, {}) == paket.Spiegelbedarf((), ())
    assert paket.spiegelbedarf("plan-review", None, {}) == paket.Spiegelbedarf((), ())
