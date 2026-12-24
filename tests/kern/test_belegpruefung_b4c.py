# SPDX-License-Identifier: EUPL-1.2
"""B4c Phase 1: Belegprüfung nach 05 §7 im Kern.

Die Quelle `behauptungen_pruefung`, die Befunde aus den Planbehauptungen (Vorarbeit von
plan-review, 05 §10.4), die Belegprüfung eines gemeldeten Befunds und der reine Dateizugriff
über eine Pfadliste (A570–A575).
"""

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern import befund
from schwabencode_kern.befund import Befund, Dateiliste, Pruefung, Schwere, Status
from schwabencode_kern.messung import messen

INHALT = {
    "src/a.py": "x = 1\nfoo()\nfoo()\n",
    "src/b.py": "bar()\n",
    "src/tief/c.py": "foo()\n",
    "lies.md": "",
}


def _dateien(inhalt: dict[str, str] | None = None) -> Dateiliste:
    daten = INHALT if inhalt is None else inhalt
    return Dateiliste(daten, daten.get)


# Je Prüfart: (zutreffend, unzutreffend, nicht prüfbar), jeweils als Prüfung.
FAELLE: dict[str, tuple[Pruefung, Pruefung, Pruefung]] = {
    "datei_vorhanden": (
        Pruefung("datei_vorhanden", "src/a.py", "", None),
        Pruefung("datei_vorhanden", "src/fehlt.py", "", None),
        Pruefung("datei_vorhanden", "../src/a.py", "", None),
    ),
    "datei_fehlt": (
        Pruefung("datei_fehlt", "src/fehlt.py", "", None),
        Pruefung("datei_fehlt", "src/a.py", "", None),
        Pruefung("datei_fehlt", "/src/a.py", "", None),
    ),
    "muster_vorhanden": (
        Pruefung("muster_vorhanden", "src/*", "bar()", None),
        Pruefung("muster_vorhanden", "src/a.py", "baz()", None),
        Pruefung("muster_vorhanden", "src/a.py", "", None),
    ),
    "muster_fehlt": (
        Pruefung("muster_fehlt", "src/a.py", "baz()", None),
        Pruefung("muster_fehlt", "src/a.py", "foo()", None),
        Pruefung("muster_fehlt", "src/fehlt.py", "foo()", None),
    ),
    "anzahl_treffer": (
        Pruefung("anzahl_treffer", "src/a.py", "foo()", 2),
        Pruefung("anzahl_treffer", "src/a.py", "foo()", 1),
        Pruefung("anzahl_treffer", "src/a.py", "foo()", None),
    ),
}


def test_faelle_decken_alle_pruefarten() -> None:
    assert tuple(FAELLE) == befund.PRUEFARTEN


def _roh(p: Pruefung) -> dict[str, Any]:
    return {"art": p.art, "pfad": p.pfad, "muster": p.muster, "erwartet": p.erwartet}


# ----------------------------------------------------------------------------- Planbehauptungen


@pytest.mark.parametrize("art", befund.PRUEFARTEN)
def test_behauptung_je_pruefart(art: str) -> None:
    """05 §7: stimmt → kein Befund, stimmt nicht → `falsche_behauptung` belegt, nicht prüfbar →
    `nicht_pruefbar` vermutet."""
    zu, nicht_zu, nicht_pruefbar = FAELLE[art]
    plan = {
        "behauptungen": [
            {"text": "stimmt", "pruefung": _roh(zu)},
            {"text": "stimmt nicht", "pruefung": _roh(nicht_zu)},
            {"text": "nicht prüfbar", "pruefung": _roh(nicht_pruefbar)},
        ]
    }
    geprueft = befund.behauptungen_pruefen(plan, _dateien())
    assert [g.ergebnis.ergebnis for g in geprueft] == [
        "trifft_zu",
        "trifft_nicht_zu",
        "nicht_ausfuehrbar",
    ]
    belegt = befund.befunde_aus_behauptungen(geprueft)
    assert [(b.befund.stelle, b.befund.art, b.status) for b in belegt] == [
        ("stimmt nicht", "falsche_behauptung", Status.BELEGT),
        ("nicht prüfbar", "nicht_pruefbar", Status.VERMUTET),
    ]
    for b in belegt:
        assert b.befund.datei == befund.ABSCHNITT_BEHAUPTUNGEN
        assert b.beleg is not None and befund.ist_behauptungsbefund(b.beleg)
    assert belegt[0].beleg is not None and belegt[0].beleg["ergebnis"] == "trifft_nicht_zu"


def test_behauptung_ohne_lesbare_pruefung_wird_nicht_pruefbar() -> None:
    """A575: kein Abbruch, sondern `nicht_pruefbar` mit Status `vermutet`. A573: auch ohne
    Prüfung trägt ein Behauptungsbefund einen Beleg, damit `ist_behauptungsbefund` greift;
    „keine Prüfung“ zeigt dort `befund.pruefung is None`."""
    kaputt = {"art": "datei_vorhanden", "pfad": None, "muster": "", "erwartet": None}
    plan = {
        "behauptungen": [
            {"text": "ohne", "pruefung": None},
            {"text": "kaputt"},
            {"text": "pfad None", "pruefung": kaputt},
            "nur Text",
            5,
        ]
    }
    geprueft = befund.behauptungen_pruefen(plan, _dateien())
    assert [g.pruefung for g in geprueft] == [None] * 5
    belegt = befund.befunde_aus_behauptungen(geprueft)
    assert [(b.befund.art, b.status, b.befund.pruefung) for b in belegt] == [
        ("nicht_pruefbar", Status.VERMUTET, None)
    ] * 5
    assert [b.befund.stelle for b in belegt][3:] == ["nur Text", "5"]
    for b in belegt:
        assert b.beleg == {
            "aussage": "behauptung",
            "ergebnis": "nicht_ausfuehrbar",
            "anzahl": 0,
            "treffer": [],
        }


@pytest.mark.parametrize("liste", ["abc", 5, {"k": 1}])
def test_behauptungen_keine_liste(liste: object) -> None:
    """A575: schemawidriges Feld `behauptungen` bricht nicht ab."""
    assert befund.behauptungen_pruefen({"behauptungen": liste}, _dateien()) == ()


def test_plan_ohne_behauptungen() -> None:
    for plan in ({}, {"behauptungen": []}, {"behauptungen": None}):
        geprueft = befund.behauptungen_pruefen(plan, _dateien())
        assert geprueft == ()
        assert befund.behauptungen_text(geprueft) == "[]"
        assert befund.befunde_aus_behauptungen(geprueft) == ()


def test_fingerabdruck_unabhaengig_von_der_position() -> None:
    """A571: `datei` ist der Abschnitt `behauptungen`, keine Nummer."""
    falsch = {"text": "Die Datei fehlt", "pruefung": _roh(FAELLE["datei_fehlt"][1])}
    anders = {"text": "anders", "pruefung": _roh(FAELLE["datei_vorhanden"][1])}
    vorn = befund.befunde_aus_behauptungen(
        befund.behauptungen_pruefen({"behauptungen": [falsch, anders]}, _dateien())
    )
    hinten = befund.befunde_aus_behauptungen(
        befund.behauptungen_pruefen({"behauptungen": [anders, falsch]}, _dateien())
    )
    assert befund.fingerabdruck(vorn[0].befund, "plan") == befund.fingerabdruck(
        hinten[1].befund, "plan"
    )


def test_gleiche_erste_zeile_gleicher_fingerabdruck() -> None:
    """A571: 05 §6 nimmt nur die erste nichtleere Zeile von `stelle`; `stelle` bleibt wörtlich."""
    p = _roh(FAELLE["datei_vorhanden"][1])
    plan = {
        "behauptungen": [
            {"text": "Die Funktion x\nhat 3 Aufrufer", "pruefung": p},
            {"text": "Die Funktion x\nhat 5 Aufrufer", "pruefung": p},
        ]
    }
    a, b = befund.befunde_aus_behauptungen(befund.behauptungen_pruefen(plan, _dateien()))
    assert a.befund.stelle == "Die Funktion x\nhat 3 Aufrufer"
    assert befund.fingerabdruck(a.befund, "plan") == befund.fingerabdruck(b.befund, "plan")


# ----------------------------------------------------------------------------- Quelle


def test_quelle_gleich_der_messung() -> None:
    """A570: dieselbe Eingabe wie in der Messung M0, byteweise. Darin `erwartet: 2.0`, das
    jsonschema als `integer` durchlässt (Review Nr. 1)."""
    plan = {
        "behauptungen": [
            {"text": "a.py ruft foo zweimal", "pruefung": _roh(FAELLE["anzahl_treffer"][0])},
            {
                "text": "float",
                "pruefung": {
                    "art": "anzahl_treffer",
                    "pfad": "src/a.py",
                    "muster": "foo()",
                    "erwartet": 2.0,
                },
            },
            {"text": "Ümläut fehlt", "pruefung": _roh(FAELLE["muster_fehlt"][1])},
            {"text": "ohne Prüfung", "pruefung": None},
            {
                "text": "Muster None",
                "pruefung": {
                    "art": "datei_vorhanden",
                    "pfad": "src/a.py",
                    "muster": None,
                    "erwartet": None,
                },
            },
        ]
    }
    zugriff = _dateien()
    text = befund.behauptungen_text(befund.behauptungen_pruefen(plan, zugriff))
    daten = json.loads(text)
    assert [d["ergebnis"] for d in daten] == [
        "trifft_zu",
        "trifft_zu",
        "trifft_nicht_zu",
        "nicht_ausfuehrbar",
        "trifft_zu",
    ]
    assert daten[2]["treffer"] == ["src/a.py:2: foo()", "src/a.py:3: foo()"]
    assert "Ümläut" in text  # ensure_ascii=False


@pytest.mark.parametrize(
    ("roh", "erwartet"),
    [
        ({"art": "a", "pfad": "p", "muster": "m", "erwartet": 3}, Pruefung("a", "p", "m", 3)),
        ({"art": "a", "pfad": "p", "muster": "m", "erwartet": 2.0}, Pruefung("a", "p", "m", 2)),
        ({"art": "a", "pfad": "p", "muster": None, "erwartet": None}, Pruefung("a", "p", "", None)),
        ({"art": "a", "pfad": "p", "muster": "m", "erwartet": True}, Pruefung("a", "p", "m", None)),
        ({"art": "a", "pfad": "p", "muster": "m", "erwartet": 2.5}, Pruefung("a", "p", "m", None)),
        ({"art": "a", "pfad": "p", "muster": "m", "erwartet": "2"}, Pruefung("a", "p", "m", None)),
        ({}, None),
        ({"art": "a", "pfad": None, "muster": "m", "erwartet": None}, None),
        ({"art": 5, "pfad": "p", "muster": "m", "erwartet": None}, None),
        (None, None),
        ("datei_vorhanden", None),
        ([], None),
    ],
)
def test_pruefung_aus_roh(roh: object, erwartet: Pruefung | None) -> None:
    assert befund.pruefung_aus_roh(roh) == erwartet


# ----------------------------------------------------------------------------- gemeldete Befunde


def _befund(p: Pruefung | None) -> Befund:
    return Befund(
        art="logikfehler",
        schwere=Schwere.WARNUNG,
        datei="src/a.py",
        zeile=2,
        titel="t",
        stelle="foo()",
        folge="f",
        vorschlag="v",
        pruefung=p,
    )


@pytest.mark.parametrize("art", befund.PRUEFARTEN)
def test_befund_je_pruefart(art: str) -> None:
    """05 §7: trifft zu → belegt, trifft nicht zu → widerlegt, nicht ausführbar → vermutet."""
    zu, nicht_zu, nicht_pruefbar = FAELLE[art]
    ergebnisse = [befund.belegen(_befund(p), _dateien()) for p in (zu, nicht_zu, nicht_pruefbar)]
    assert [e.status for e in ergebnisse] == [Status.BELEGT, Status.WIDERLEGT, Status.VERMUTET]
    for e, roh in zip(
        ergebnisse, ("trifft_zu", "trifft_nicht_zu", "nicht_ausfuehrbar"), strict=True
    ):
        assert e.beleg is not None
        assert e.beleg["ergebnis"] == roh and e.beleg["aussage"] == "befund"
        assert not befund.ist_behauptungsbefund(e.beleg)
        assert e.befund == _befund(e.befund.pruefung)


def test_befund_ohne_pruefung() -> None:
    """A573: ohne Prüfung `vermutet` und kein Beleg; nicht ausführbar hat einen Beleg."""
    e = befund.belegen(_befund(None), _dateien())
    assert (e.status, e.beleg) == (Status.VERMUTET, None)


def test_beleg_form() -> None:
    e = befund.belegen(_befund(FAELLE["anzahl_treffer"][0]), _dateien())
    assert e.beleg == {
        "aussage": "befund",
        "ergebnis": "trifft_zu",
        "anzahl": 2,
        "treffer": ["src/a.py:2: foo()", "src/a.py:3: foo()"],
    }
    json.dumps(e.beleg)  # speicherbar im JSON-Feld (02 Z.210)


def test_fallstrick_behauptungsbefund_nicht_noch_einmal_belegen() -> None:
    """A572: Die Prüfung eines `falsche_behauptung` aus der Vorarbeit sagt „die Behauptung stimmt,
    wenn …“. Als Befundprüfung ausgeführt käme `widerlegt` heraus. Deshalb trägt der Beleg
    `aussage = "behauptung"`, und Phase 2 prüft solche Sätze nicht noch einmal."""
    p = FAELLE["datei_vorhanden"][1]
    (vorarbeit,) = befund.befunde_aus_behauptungen(
        befund.behauptungen_pruefen(
            {"behauptungen": [{"text": "da", "pruefung": _roh(p)}]}, _dateien()
        )
    )
    assert vorarbeit.status is Status.BELEGT
    assert vorarbeit.beleg is not None and befund.ist_behauptungsbefund(vorarbeit.beleg)
    assert befund.belegen(vorarbeit.befund, _dateien()).status is Status.WIDERLEGT
    assert not befund.ist_behauptungsbefund(None)
    assert not befund.ist_behauptungsbefund({"ergebnis": "trifft_zu"})


@given(
    art=st.sampled_from(befund.PRUEFARTEN + ("unbekannt",)),
    pfad=st.sampled_from(["src/a.py", "src/*", "src/fehlt.py", "../x", "/x", "", "src/"]),
    muster=st.sampled_from(["", "foo()", "baz()", "("]),
    erwartet=st.one_of(st.none(), st.integers(min_value=-1, max_value=40)),
    zeilen=st.integers(min_value=0, max_value=60),
)
def test_eigenschaft_belegt_nur_mit_trifft_zu(
    art: str, pfad: str, muster: str, erwartet: int | None, zeilen: int
) -> None:
    """Nie `belegt` ohne `trifft_zu` im Beleg, nie mehr als 20 Trefferzeilen, `anzahl` ehrlich."""
    dateien = _dateien({"src/a.py": "foo()\n" * zeilen, "src/b.py": "bar()\n"})
    e = befund.belegen(_befund(Pruefung(art, pfad, muster, erwartet)), dateien)
    assert e.beleg is not None
    assert (e.status is Status.BELEGT) == (e.beleg["ergebnis"] == "trifft_zu")
    assert len(e.beleg["treffer"]) <= befund.MAX_TREFFER
    assert e.beleg["anzahl"] >= len(e.beleg["treffer"])
    if (
        pfad == "src/a.py"
        and muster == "foo()"
        and art in ("muster_vorhanden", "muster_fehlt", "anzahl_treffer")
        and e.beleg["ergebnis"] != "nicht_ausfuehrbar"
    ):
        assert e.beleg["anzahl"] == zeilen  # A573: die volle Zahl, nicht die gezeigten


def test_beleg_anzahl_ist_die_volle_zahl() -> None:
    """A573: `treffer` höchstens 20 Zeilen, `anzahl` alle (Diff-Review Nr. 1)."""
    dateien = _dateien({"src/a.py": "foo()\n" * 25})
    e = befund.belegen(_befund(Pruefung("anzahl_treffer", "src/a.py", "foo()", 25)), dateien)
    assert e.status is Status.BELEGT and e.beleg is not None
    assert (e.beleg["anzahl"], len(e.beleg["treffer"])) == (25, 20)


@pytest.mark.parametrize("pfad", [".", "./"])
def test_wurzel_ist_kein_pfad(pfad: str) -> None:
    """A574: `.` und `./` lässt `Path.glob` nicht zu (ValueError), hier: nicht ausführbar."""
    for art in befund.PRUEFARTEN:
        p = Pruefung(art, pfad, "foo()", 1)
        assert befund.pruefung_ausfuehren(p, _dateien()).ergebnis == "nicht_ausfuehrbar"
    assert _dateien().finde(pfad) == []


def test_fester_pfad_normalisiert() -> None:
    """Fester Pfad ohne Glob-Zeichen wird nachgeschlagen, mit derselben Lesart wie `full_match`."""
    d = _dateien()
    for muster in ("src/a.py", "./src/a.py", "src//a.py"):
        assert d.finde(muster) == ["src/a.py"], muster
        assert [p for p in INHALT if Path(p).full_match(muster)] == ["src/a.py"], muster


# ----------------------------------------------------------------------------- Dateiliste


def test_dateiliste_finde_und_lies() -> None:
    d = _dateien()
    assert d.finde("src/*") == ["src/a.py", "src/b.py"]
    assert d.finde("**/*.py") == ["src/a.py", "src/b.py", "src/tief/c.py"]
    assert d.finde("src/a.py") == ["src/a.py"]
    assert d.finde("src/fehlt.py") == []
    assert d.lies("src/b.py") == "bar()\n"
    assert d.lies("lies.md") == ""
    assert d.lies("src/fehlt.py") is None


def test_dateiliste_liest_nur_gelistete_pfade() -> None:
    d = Dateiliste(["src/a.py"], lambda pfad: "geheim")
    assert d.lies("src/a.py") == "geheim"
    assert d.lies("anderes.txt") is None


MUSTER = [
    "*",
    "*.py",
    "src/*",
    "src/*.py",
    "**/*.py",
    "**",
    "src/**",
    "src/**/*.py",
    "*/a.py",
    "src/tief/c.py",
    "src/[ab].py",
    "src/?.py",
    "fehlt.py",
    "*/",
    "**/",
    "src/a.py/",
    "src/",
]


def test_dateiliste_wie_path_glob(tmp_path: Path) -> None:
    """A574: dieselbe Lesart wie `Path.glob` mit `is_file` (Arbeitsplatz der Messung), auch bei
    einem Muster mit `/` am Ende (Review Nr. 2)."""
    for pfad, text in INHALT.items():
        datei = tmp_path / pfad
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text(text, encoding="utf-8")
    d = _dateien()
    for muster in MUSTER:
        erwartet = sorted(
            p.relative_to(tmp_path).as_posix() for p in tmp_path.glob(muster) if p.is_file()
        )
        assert d.finde(muster) == erwartet, muster


def test_belegen_ueber_dateiliste_mit_pfad_glob() -> None:
    """Muster mit `/` am Ende trifft keine Datei, `datei_vorhanden` stimmt dann nicht."""
    p = Pruefung("datei_vorhanden", "src/a.py/", "", None)
    assert befund.belegen(_befund(p), _dateien()).status is Status.WIDERLEGT


# --- messen.py benutzt die Kernfunktionen (plan-b4c-p23 §2.7, E6; A570 ersetzt, A592) ---------

_MESSEN = Path(messen.__file__)
_KORPUS = Path(__file__).resolve().parents[2] / "korpus"


def test_messung_plan_review_gleich_der_quelle_des_betriebs() -> None:
    """A570 ersetzt: Die Rohdaten der Messung für plan-review tragen genau den Text, den der
    Betrieb aus `befund.behauptungen_text(befund.behauptungen_pruefen(…))` baut."""
    fall = messen.korpus_modul.fall_laden(_KORPUS / "faelle" / "plan-review" / "pr-php-01", _KORPUS)
    assert fall.pruefart == "plan-review"
    platz = messen.LokalArbeitsplatz({}, ())
    try:
        messen.korpus_modul.stand_herstellen(fall, platz.arbeitsverzeichnis)
        daten = messen.rohdaten(fall, platz, None)
        plan = json.loads((fall.eingabe / "plan.json").read_text(encoding="utf-8"))
        zugriff = messen._Zugriff(platz)
        erwartet = befund.behauptungen_text(befund.behauptungen_pruefen(plan, zugriff))
    finally:
        platz.abbauen()
    assert daten["behauptungen_pruefung"] == erwartet
    assert json.loads(erwartet)  # Positivkontrolle: der Fall hat Behauptungen


def test_messen_baut_keine_eigene_pruefung() -> None:
    """E6: kein `Pruefung(`-Aufruf und kein eigener Zwilling mehr in messen.py."""
    baum = ast.parse(_MESSEN.read_text(encoding="utf-8"))
    aufrufe = [
        n
        for n in ast.walk(baum)
        if isinstance(n, ast.Call)
        and (
            (isinstance(n.func, ast.Name) and n.func.id == "Pruefung")
            or (isinstance(n.func, ast.Attribute) and n.func.attr == "Pruefung")
        )
    ]
    assert aufrufe == []
    namen = {n.name for n in ast.walk(baum) if isinstance(n, ast.FunctionDef)}
    assert not namen & {"_behauptungen_pruefen", "_nummeriert", "_konsumenten"}


def test_messung_belegpruefung_wie_der_betrieb() -> None:
    """E6, A592: `_belegpruefung` liest die Prüfung wie der Betrieb (`pruefung_aus_roh`):
    ganzzahliges float gilt als int, schemawidriges `erwartet` macht sie nicht ausführbar."""
    zugriff = _dateien()
    roh = {"art": "anzahl_treffer", "pfad": "src/a.py", "muster": "foo()", "erwartet": 2.0}
    falsch = {**roh, "erwartet": "zwei"}
    ausgabe = {"befunde": [{"pruefung": roh}, {"pruefung": falsch}, {"pruefung": None}]}
    assert messen._belegpruefung(ausgabe, zugriff) == ["trifft_zu", "nicht_ausfuehrbar", None]
