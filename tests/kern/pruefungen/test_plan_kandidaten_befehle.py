"""Tabellen 08 Abschnitte 2, 8 und 10: Befehle, Plan-Abdeckung, Kandidaten."""

from dataclasses import replace

import pytest

from schwabencode_kern.pruefungen import befehle, kandidaten, migration, plan_abdeckung
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Planschritt
from tests.hilfen.spec_tabelle import Zeile, faelle

# ---- Abschnitt 8: Plan-Abdeckung ---------------------------------------------------------

# (Fall, Plan-Dateien, geänderte Dateien, erwartete Regeln)
PLAN = [
    ("deckungsgleich", ("a.py", "b.py"), ("a.py", "b.py"), set()),
    ("datei_fehlt_in_der_aenderung", ("a.py", "b.py"), ("a.py",), {"im_plan_nicht_geaendert"}),
    ("datei_ohne_plan", ("a.py",), ("a.py", "c.py"), {"geaendert_nicht_im_plan"}),
    ("beides", ("a.py",), ("c.py",), {"im_plan_nicht_geaendert", "geaendert_nicht_im_plan"}),
    ("leerer_plan", (), ("a.py",), {"geaendert_nicht_im_plan"}),
    ("nichts_geaendert", ("a.py",), (), {"im_plan_nicht_geaendert"}),
]


@pytest.mark.parametrize(
    ("im_plan", "geaendert", "regeln"), [p[1:] for p in PLAN], ids=[p[0] for p in PLAN]
)
def test_plan_abdeckung_tabelle(bauen, im_plan, geaendert, regeln):
    plan = (Planschritt("code", im_plan),)
    eingabe = bauen({p: (None, "x = 1\n") for p in geaendert}, plan=plan)
    ergebnis = plan_abdeckung.pruefen(eingabe)
    assert {t.regel for t in ergebnis.treffer} == regeln
    assert ergebnis.bestanden and not ergebnis.sperrend
    assert {e for e, _ in ergebnis.werkzeug} == ({"logik"} if regeln else set())


def test_plan_abdeckung_mehrere_schritte_zaehlen_zusammen(bauen):
    plan = (Planschritt("code", ("a.py",)), Planschritt("test", ("b.py",)))
    eingabe = bauen({"a.py": (None, "x\n"), "b.py": (None, "y\n")}, plan=plan)
    assert not plan_abdeckung.pruefen(eingabe).treffer


# ---- Abschnitt 2: Projektbefehle ---------------------------------------------------------

LANG = "x" * 30000


def _ergebnis(code=0, ausgabe="", zeit=False):
    return Befehlsergebnis(code, ausgabe, 5, zeit)


# (Fall, Ergebnis oder None, bestanden, Hinweis in der Ausgabe)
BEFEHLE = [
    ("exit_null", _ergebnis(0, "ok"), True, "ok"),
    ("exit_eins", _ergebnis(1, "kaputt"), False, "kaputt"),
    ("zeitlimit_trotz_exit_null", _ergebnis(0, "halb", True), False, "Zeitlimit erreicht"),
    ("kein_befehl_hinterlegt", None, True, "kein Befehl hinterlegt"),
]


@pytest.mark.parametrize(
    ("ergebnis", "bestanden", "hinweis"), [b[1:] for b in BEFEHLE], ids=[b[0] for b in BEFEHLE]
)
@pytest.mark.parametrize("sperrend", [True, False])
def test_befehle_tabelle(bauen, ergebnis, bestanden, hinweis, sperrend):
    erg = {} if ergebnis is None else {"lint": ergebnis}
    eingabe = bauen(
        befehlsergebnisse=erg,
        sperrend=("lint",) if sperrend else (),
        zusatz=() if sperrend else ("lint",),
    )
    (pruefung,) = befehle.pruefen(eingabe)
    assert pruefung.bestanden is bestanden
    assert pruefung.sperrend is sperrend
    assert hinweis in pruefung.ausgabe
    assert pruefung.name == "lint"
    assert pruefung.exit_code == (0 if ergebnis is None else ergebnis.exit_code)


def test_befehle_reihenfolge_sperrend_vor_zusatz(bauen):
    eingabe = bauen(sperrend=("a", "b"), zusatz=("c",))
    assert [p.name for p in befehle.pruefen(eingabe)] == ["a", "b", "c"]


def test_befehle_ausgabe_wird_auf_das_ende_gekuerzt(bauen):
    ergebnis = _ergebnis(1, LANG + "ENDE")
    (pruefung,) = befehle.pruefen(bauen(befehlsergebnisse={"t": ergebnis}, sperrend=("t",)))
    assert len(pruefung.ausgabe) == befehle.AUSGABE_GRENZE
    assert pruefung.ausgabe.endswith("ENDE")


def test_befehle_ausgabe_wird_geschwaerzt(bauen):
    geheimnis = "-----BEGIN PRIVATE KEY-----"
    ergebnis = _ergebnis(1, f"Fehler\n{geheimnis}\nabc")
    (pruefung,) = befehle.pruefen(bauen(befehlsergebnisse={"t": ergebnis}, sperrend=("t",)))
    assert geheimnis not in pruefung.ausgabe


def test_bekannter_wert_ueber_der_grenze_bleibt_ganz_geschwaerzt(bauen):
    """Erst schwärzen, dann kürzen (A760): auch ein bekannter Wert ohne Muster, der über die
    Grenze von 20000 Zeichen reicht, hinterlässt keinen Rest."""
    wert = "0123456789abcdef" * 3
    ergebnis = _ergebnis(1, wert + "y" * (befehle.AUSGABE_GRENZE - 5))
    eingabe = replace(bauen(befehlsergebnisse={"t": ergebnis}, sperrend=("t",)), bekannt=(wert,))
    (pruefung,) = befehle.pruefen(eingabe)
    assert len(pruefung.ausgabe) == befehle.AUSGABE_GRENZE
    assert wert[-5:] not in pruefung.ausgabe


# ---- Abschnitt 10: Kandidaten -----------------------------------------------------------

BLOCK = "".join(f"    schritt_{i}(wert)\n" for i in range(9))

# (Fall, Pfad, neuer Inhalt, erwartete Regel oder None, Ebene)
KANDIDATEN = [
    ("todo", "src/a.py", "x = 1  # " + "TO" + "DO nachziehen\n", "platzhalter", "slop"),
    ("fixme", "src/a.js", "// " + "FIX" + "ME\n", "platzhalter", "slop"),
    ("lorem", "src/a.html", "<p>Lorem ipsum dolor</p>\n", "platzhalter", "slop"),
    ("platzhalterwort", "src/a.py", "name = 'placeholder'\n", "platzhalter", "slop"),
    ("todo_in_testdatei_zaehlt_nicht", "tests/test_a.py", "# " + "TO" + "DO\n", None, ""),
    ("todo_als_teilwort", "src/a.py", "x = AUTODOCS\n", None, ""),
    ("py_funktion_nur_pass", "src/a.py", "def f():\n    pass\n", "platzhalter", "slop"),
    ("py_funktion_gibt_none", "src/a.py", "def f():\n    return None\n", "platzhalter", "slop"),
    (
        "py_funktion_gibt_leere_liste",
        "src/a.py",
        "def f():\n    return []\n",
        "platzhalter",
        "slop",
    ),
    ("py_funktion_mit_inhalt", "src/a.py", "def f():\n    return [1]\n", None, ""),
    (
        "py_funktion_mit_docstring_und_pass",
        "src/a.py",
        'def f():\n    """Doku."""\n    pass\n',
        "platzhalter",
        "slop",
    ),
    ("py_funktion_zwei_anweisungen", "src/a.py", "def f():\n    x = 1\n    return x\n", None, ""),
    (
        "js_funktion_gibt_null",
        "src/a.js",
        "function f() {\n  return null;\n}\n",
        "platzhalter",
        "slop",
    ),
    ("js_funktion_mit_inhalt", "src/a.js", "function f() {\n  return a + 1;\n}\n", None, ""),
    (
        "py_except_pass",
        "src/a.py",
        "try:\n    f()\nexcept Exception:\n    pass\n",
        "verschluckter_fehler",
        "slop",
    ),
    (
        "py_except_pass_in_einer_zeile",
        "src/a.py",
        "try:\n    f()\nexcept: pass\n",
        "verschluckter_fehler",
        "slop",
    ),
    (
        "py_except_mit_behandlung",
        "src/a.py",
        "try:\n    f()\nexcept Exception:\n    log(1)\n",
        None,
        "",
    ),
    (
        "py_except_bestimmt_mit_pass",
        "src/a.py",
        "try:\n    f()\nexcept KeyError:\n    pass\n",
        None,
        "",
    ),
    ("js_catch_leer", "src/a.js", "try { f(); } catch (e) {}\n", "verschluckter_fehler", "slop"),
    (
        "js_catch_zeilenweise_leer",
        "src/a.js",
        "try {\n  f();\n} catch (e) {\n}\n",
        "verschluckter_fehler",
        "slop",
    ),
    ("js_catch_mit_inhalt", "src/a.js", "try {\n  f();\n} catch (e) {\n  log(e);\n}\n", None, ""),
    (
        "php_unterdrueckung",
        "src/a.php",
        "<?php\n$a = @file_get_contents($p);\n",
        "verschluckter_fehler",
        "slop",
    ),
    ("php_unterdrueckung_im_kommentar", "src/a.php", "<?php\n// @file_get_contents\n", None, ""),
    ("php_mail_ist_keine_unterdrueckung", "src/a.php", "<?php\n$m = 'a@example.org';\n", None, ""),
]


@pytest.mark.parametrize(
    ("pfad", "inhalt", "regel", "ebene"),
    [k[1:] for k in KANDIDATEN],
    ids=[k[0] for k in KANDIDATEN],
)
def test_kandidaten_tabelle(bauen, pfad, inhalt, regel, ebene):
    ergebnis = kandidaten.pruefen(bauen({pfad: (None, inhalt)}))
    regeln = {t.regel for t in ergebnis.treffer}
    assert ergebnis.bestanden and not ergebnis.sperrend
    if regel is None:
        assert not regeln, ergebnis.ausgabe
    else:
        assert regel in regeln, ergebnis.ausgabe
        assert ebene in {e for e, _ in ergebnis.werkzeug}


def test_kandidaten_klon_wird_gefunden(bauen):
    alt = "def a(wert):\n" + BLOCK
    neu = "def b(wert):\n" + BLOCK
    ergebnis = kandidaten.pruefen(bauen({"src/b.py": (None, neu)}, repo={"src/a.py": alt}))
    assert "code_klon" in {t.regel for t in ergebnis.treffer}
    assert "redundanz" in {e for e, _ in ergebnis.werkzeug}


def test_kandidaten_kurzer_block_ist_kein_klon(bauen):
    kurz = "".join(f"    schritt_{i}(wert)\n" for i in range(3))
    ergebnis = kandidaten.pruefen(bauen({"src/b.py": (None, kurz)}, repo={"src/a.py": kurz}))
    assert "code_klon" not in {t.regel for t in ergebnis.treffer}


def test_kandidaten_aehnlicher_aber_anderer_block_ist_kein_klon(bauen):
    anders = BLOCK.replace("schritt_4", "anderer_schritt")
    ergebnis = kandidaten.pruefen(bauen({"src/b.py": (None, BLOCK)}, repo={"src/a.py": anders}))
    assert "code_klon" not in {t.regel for t in ergebnis.treffer}


def test_kandidaten_doppelte_adresse(bauen):
    url = "https://example.org/api/v1/dinge"
    ergebnis = kandidaten.pruefen(
        bauen({"src/b.py": (None, f"U = '{url}'\n")}, repo={"src/a.py": f"V = '{url}'\n"})
    )
    assert "doppelte_adresse" in {t.regel for t in ergebnis.treffer}


def test_kandidaten_adresse_nur_einmal_ist_kein_treffer(bauen):
    url = "https://example.org/api/v1/dinge"
    ergebnis = kandidaten.pruefen(bauen({"src/b.py": (None, f"U = '{url}'\n")}))
    assert "doppelte_adresse" not in {t.regel for t in ergebnis.treffer}


def test_kandidaten_suchen_sind_begrenzt(bauen):
    zeilen = "".join(f"U{i} = 'https://example.org/p{i}/x'\n" for i in range(100))
    aufrufe: list[str] = []
    eingabe = bauen({"src/b.py": (None, zeilen)})
    gezaehlt = type(eingabe)(
        **{
            **{f: getattr(eingabe, f) for f in eingabe.__dataclass_fields__},
            "suche": lambda w: (aufrufe.append(w), [])[1],
        }
    )
    kandidaten.pruefen(gezaehlt)
    assert len(aufrufe) == kandidaten.MAX_SUCHEN


def test_kandidaten_beispielwert_aus_dem_aufgabentext(bauen):
    ergebnis = kandidaten.pruefen(
        bauen(
            {"src/a.py": (None, "if status == 'blau99':\n    pass\n")},
            aufgabentext="Beispiel: Status 'blau99' wird grün",
        )
    )
    assert "beispielwert" in {t.regel for t in ergebnis.treffer}


@pytest.mark.parametrize(
    ("zeile", "text"),
    [
        ("x = 'blau99'", "Beispiel 'blau99'"),  # kein Vergleich
        ("if status == 'rot77':", "Beispiel 'blau99'"),  # anderer Wert
        ("if status == 'blau999':", "Beispiel 'blau99'"),  # Wert nur Teil eines Worts
        ("if status == 'blau99':", "kein Beispiel hier"),  # kein Wert im Auftrag
    ],
)
def test_kandidaten_beispielwert_nicht_treffer(bauen, zeile, text):
    ergebnis = kandidaten.pruefen(bauen({"src/a.py": (None, zeile + "\n")}, aufgabentext=text))
    assert "beispielwert" not in {t.regel for t in ergebnis.treffer}


def test_kandidaten_zerstoerende_anweisung_kommt_aus_migration(bauen):
    ergebnis = kandidaten.pruefen(bauen({"src/a.py": (None, 'db.execute("DROP TABLE a")\n')}))
    assert not ergebnis.treffer


def _zeile_klon(bauen):
    test_kandidaten_klon_wird_gefunden(bauen)
    test_kandidaten_kurzer_block_ist_kein_klon(bauen)
    test_kandidaten_aehnlicher_aber_anderer_block_ist_kein_klon(bauen)


def _zeile_adresse(bauen):
    test_kandidaten_doppelte_adresse(bauen)
    test_kandidaten_adresse_nur_einmal_ist_kein_treffer(bauen)
    test_kandidaten_suchen_sind_begrenzt(bauen)


def _zeile_faelle_der_tabelle(regel):
    def pruefen(bauen):
        gewaehlt = [k for k in KANDIDATEN if k[3] == regel or (k[3] is None and k[0] in OHNE)]
        assert gewaehlt
        for _, pfad, inhalt, erwartet, ebene in gewaehlt:
            test_kandidaten_tabelle(bauen, pfad, inhalt, erwartet, ebene)

    return pruefen


# Fälle ohne Regel in KANDIDATEN gehören zu der Zeile, deren Grenze sie prüfen.
OHNE = {"todo_in_testdatei_zaehlt_nicht", "todo_als_teilwort"}


def _zeile_verschluckt(bauen):
    gewaehlt = [
        k
        for k in KANDIDATEN
        if k[3] == "verschluckter_fehler" or k[0].startswith(("py_except", "js_catch", "php_"))
    ]
    for _, pfad, inhalt, erwartet, ebene in gewaehlt:
        test_kandidaten_tabelle(bauen, pfad, inhalt, erwartet, ebene)


def _zeile_beispielwert(bauen):
    test_kandidaten_beispielwert_aus_dem_aufgabentext(bauen)
    test_kandidaten_beispielwert_nicht_treffer(bauen, "x = 'blau99'", "Beispiel 'blau99'")
    test_kandidaten_beispielwert_nicht_treffer(bauen, "if status == 'rot77':", "Beispiel 'blau99'")


def _zeile_datenbank(bauen):
    """Abschnitt 6: der Kandidat kommt aus `migration`, nicht doppelt aus `kandidaten`."""
    test_kandidaten_zerstoerende_anweisung_kommt_aus_migration(bauen)
    ergebnis = migration.pruefen(bauen({"src/a.py": (None, 'db.execute("DROP TABLE a")\n')}))
    assert {e for e, _ in ergebnis.werkzeug} == {"db", "security"}


KANDIDAT_ZEILEN = {
    "Code-Klon": _zeile_klon,
    "Doppelte Adresse oder doppelter Pfad": _zeile_adresse,
    "Platzhalter": _zeile_faelle_der_tabelle("platzhalter"),
    "Verschluckter Fehler": _zeile_verschluckt,
    "Beispielwert in der Logik": _zeile_beispielwert,
    "Zerstörende Datenbankanweisung": _zeile_datenbank,
}


@pytest.mark.parametrize("zeile", faelle("08-mechanische-pruefungen.md", "## 10. `kandidaten`"))
def test_kandidat_zeile(bauen, zeile: Zeile) -> None:
    """Jede Zeile der Tabelle 08 §10: Treffer und Nichttreffer."""
    KANDIDAT_ZEILEN[zeile.name](bauen)
