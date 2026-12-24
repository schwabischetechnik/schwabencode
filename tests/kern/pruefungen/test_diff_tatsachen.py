"""Diff-Tatsachen für die Kette (A441): `db_bezug` nach 08 §9 (letzter Absatz) und `diff_zeilen`
nach 03 Z.191 („mehr als 300 geänderte Zeilen“). Je Regel ein Fall (Regel 13)."""

import pytest

from schwabencode_kern.kette import Aufgabe, Stand, eintritt
from schwabencode_kern.pruefungen.diff import geaenderte_zeilen
from schwabencode_kern.pruefungen.sperrliste import DiffTatsachen, diff_tatsachen
from schwabencode_kern.zustand import Klasse, LaufArt


def _hunk(pfad: str, alt: list[str], neu: list[str], kontext: tuple[str, ...] = ()) -> str:
    """Ein Unified-Diff mit einem Hunk: erst Kontext, dann entfernte, dann hinzugefügte Zeilen."""
    k = list(kontext)
    kopf = f"@@ -1,{len(k) + len(alt)} +1,{len(k) + len(neu)} @@"
    zeilen = [f"diff --git a/{pfad} b/{pfad}", f"--- a/{pfad}", f"+++ b/{pfad}", kopf]
    zeilen += [" " + z for z in k] + ["-" + z for z in alt] + ["+" + z for z in neu]
    return "\n".join(zeilen) + "\n"


# --- diff_zeilen: was als geänderte Zeile zählt (A284) ------------------------------------------

# (Fall, Diff, geänderte Zeilen)
ZEILEN = [
    ("leer", "", 0),
    ("nur_hinzugefuegt", _hunk("a.py", [], ["x", "y"]), 2),
    ("nur_entfernt", _hunk("a.py", ["x", "y", "z"], []), 3),
    ("geaendert_zaehlt_doppelt", _hunk("a.py", ["x"], ["X"]), 2),
    ("kontext_zaehlt_nicht", _hunk("a.py", ["x"], ["X"], kontext=("k1", "k2")), 2),
    ("kopfzeilen_zaehlen_nicht", _hunk("a.py", ["++ x"], ["-- y"]), 2),
    ("dateien_summiert", _hunk("a.py", [], ["x"]) + _hunk("b.py", ["y"], []), 2),
]


@pytest.mark.parametrize(("diff", "anzahl"), [z[1:] for z in ZEILEN], ids=[z[0] for z in ZEILEN])
def test_geaenderte_zeilen(diff: str, anzahl: int) -> None:
    assert geaenderte_zeilen(diff) == anzahl
    assert diff_tatsachen([], diff).diff_zeilen == anzahl


# --- db_bezug: 08 §9, je Regel ein Fall -------------------------------------------------------

# (Fall, Pfad, entfernt, hinzugefügt, Kontext, db_bezug)
DB = [
    ("kategorie_datenbank_pfad", "db/migrations/0002_neu.py", [], ["x = 1"], [], True),
    ("kategorie_datenbank_sql_datei", "schema.sql", [], ["-- leer"], [], True),
    ("zeile_select_from", "src/a.py", [], ['q = "SELECT a FROM t"'], [], True),
    ("zeile_update_set", "src/a.py", [], ['q = "update t set a = 1"'], [], True),
    ("zeile_where", "src/a.php", [], ["$q->where('a', 1);"], [], True),
    ("zeile_objects", "src/a.py", [], ["Nutzer.objects.all()"], [], True),
    ("zeile_query", "src/a.js", [], ["db.query(sql)"], [], True),
    ("zeile_join", "src/a.py", [], ["x = a JOIN b"], [], True),
    (
        "nur_hinzugefuegte_zeilen_zaehlen_entfernt",
        "src/a.py",
        ['q = "SELECT a FROM t"'],
        [],
        [],
        False,
    ),
    (
        "nur_hinzugefuegte_zeilen_zaehlen_kontext",
        "src/a.py",
        [],
        ["x = 1"],
        ['"SELECT a FROM t"'],
        False,
    ),
    ("harmlos", "src/a.py", [], ["x = a + b"], [], False),
]


@pytest.mark.parametrize(
    ("pfad", "alt", "neu", "kontext", "erwartet"),
    [d[1:] for d in DB],
    ids=[d[0] for d in DB],
)
def test_db_bezug(
    pfad: str, alt: list[str], neu: list[str], kontext: list[str], erwartet: bool
) -> None:
    diff = _hunk(pfad, alt, neu, tuple(kontext))
    assert diff_tatsachen([pfad], diff).db_bezug is erwartet


def test_diff_tatsachen_ist_ein_fester_datensatz() -> None:
    t = diff_tatsachen(["src/a.py"], _hunk("src/a.py", ["x"], ["y"]))
    assert t == DiffTatsachen(db_bezug=False, diff_zeilen=2)
    with pytest.raises(AttributeError):
        t.diff_zeilen = 0  # type: ignore[misc]


# --- 03 Z.191: die Grenze über einen echten Diff ----------------------------------------------


@pytest.mark.parametrize(("anzahl", "art"), [(300, LaufArt.UEBERSPRUNGEN), (301, LaufArt.KI)])
def test_grenze_diff_review_bei_trivial_ueber_den_diff(anzahl: int, art: LaufArt) -> None:
    diff = _hunk("src/a.py", [], [f"x{i} = {i}" for i in range(anzahl)])
    t = diff_tatsachen(["src/a.py"], diff)
    a = Aufgabe(id=1, schritt="diff-review", klasse=Klasse.TRIVIAL)
    w = eintritt(a, Stand(diff_zeilen=t.diff_zeilen, db_bezug=t.db_bezug))
    assert [(x.schritt, x.art) for x in w.neue_laeufe] == [("diff-review:1", art)]
