"""Auswertung der Messung M0 (docs/spec/11-messung-m0.md Abschnitt 6, 7 und 8).

Alle Sollwerte sind von Hand gerechnet und stehen als Zahl im Test, nicht als Formel.
"""

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern.messung.auswerten import Laufwert, kennzahlen, ursache_bewerten, zuordnen
from schwabencode_kern.messung.bericht import markdown
from schwabencode_kern.messung.empfehlung import (
    NICHT_GEMESSENE_PROFILE,
    bestes_modell,
    hinweise,
    ueberangepasst,
    urteil,
)


def _e(datei: str, von: int, bis: int, stichwort: str = "Frist") -> dict[str, Any]:
    return {
        "datei": datei,
        "zeile_von": von,
        "zeile_bis": bis,
        "art": "randfall",
        "schwere": "warnung",
        "stichwort": stichwort,
    }


def _p(abschnitt: str, stichwort: str) -> dict[str, Any]:
    return {"abschnitt": abschnitt, "stichwort": stichwort, "art": "falsche_behauptung"}


def _g(datei: str | None, zeile: int | None, titel: str = "", stelle: str = "") -> dict[str, Any]:
    return {"datei": datei, "zeile": zeile, "titel": titel, "stelle": stelle, "folge": ""}


# --- Zuordnung (11 §6): (erwartet, gemeldet, Plan-Fall, Treffer, Fehlalarme) --------------------

ZUORDNUNG = [
    pytest.param([_e("a.py", 41, 44)], [_g("a.py", 41)], False, 1, 0, id="im-bereich"),
    pytest.param([_e("a.py", 41, 44)], [_g("a.py", 36)], False, 1, 0, id="untere-grenze-minus-5"),
    pytest.param([_e("a.py", 41, 44)], [_g("a.py", 35)], False, 0, 1, id="unter-der-grenze"),
    pytest.param([_e("a.py", 41, 44)], [_g("a.py", 49)], False, 1, 0, id="obere-grenze-plus-5"),
    pytest.param([_e("a.py", 41, 44)], [_g("a.py", 50)], False, 0, 1, id="ueber-der-grenze"),
    pytest.param([_e("a.py", 41, 44)], [_g("b.py", 42)], False, 0, 1, id="andere-datei"),
    pytest.param(
        [_e("a.py", 41, 44, "Fälligkeitstag")],
        [_g("a.py", None, titel="Am FÄLLIGKEITSTAG falsch")],
        False,
        1,
        0,
        id="ohne-zeile-stichwort-im-titel",
    ),
    pytest.param(
        [_e("a.py", 41, 44, "Fälligkeitstag")],
        [_g("a.py", None, titel="Rundung")],
        False,
        0,
        1,
        id="ohne-zeile-ohne-stichwort",
    ),
    pytest.param(
        [_e("a.py", 41, 44)],
        [_g("a.py", 42), _g("a.py", 43)],
        False,
        1,
        0,
        id="doppelmeldung-weder-treffer-noch-fehlalarm",
    ),
    pytest.param(
        [_e("a.py", 10, 10), _e("a.py", 12, 12)],
        [_g("a.py", 11)],
        False,
        1,
        0,
        id="eine-meldung-trifft-hoechstens-einen",
    ),
    pytest.param(
        [_e("a.py", 10, 10), _e("a.py", 18, 18)],
        [_g("a.py", 14), _g("a.py", 8)],
        False,
        2,
        0,
        id="groesste-paarung",
    ),
    pytest.param(
        [_p("behauptungen", "ROLLE_LEITUNG")],
        [_g("behauptungen", None, stelle="stornieren() kennt rolle_leitung nicht")],
        True,
        1,
        0,
        id="plan-abschnitt-und-stichwort",
    ),
    pytest.param(
        [_p("behauptungen", "ROLLE_LEITUNG")],
        [_g("behauptungen", 3, titel="Rolle fehlt")],
        True,
        0,
        1,
        id="plan-stichwort-ist-pflicht",
    ),
    pytest.param(
        [_p("behauptungen", "ROLLE_LEITUNG")],
        [_g("schritte", None, titel="ROLLE_LEITUNG")],
        True,
        0,
        1,
        id="plan-anderer-abschnitt",
    ),
    pytest.param([], [_g("a.py", 3), _g("b.py", None)], False, 0, 2, id="sauberer-fall"),
]


@pytest.mark.parametrize(("erwartet", "gemeldet", "plan", "treffer", "fehlalarme"), ZUORDNUNG)
def test_zuordnung(
    erwartet: list[dict[str, Any]],
    gemeldet: list[dict[str, Any]],
    plan: bool,
    treffer: int,
    fehlalarme: int,
) -> None:
    z = zuordnen(erwartet, gemeldet, plan=plan)
    assert (len(z.getroffen), z.fehlalarme) == (treffer, fehlalarme)


# --- f-ursache (11 §6): Rang 1, unter den drei Kandidaten, Absicht -----------------------------


def _ursache(wo: tuple[str, int], stellen: list[str], absicht: str = "defekt") -> dict[str, Any]:
    return {
        "wo": {"datei": wo[0], "zeile": wo[1]},
        "kandidaten": [
            {"rang": i, "ursache": "u", "stelle": s, "beleg": "b", "pruefung": None}
            for i, s in enumerate(stellen, 1)
        ],
        "absicht": absicht,
    }


ERWARTETE_URSACHE = {"datei": "src/k.php", "zeile_von": 50, "zeile_bis": 53, "absicht": "gewollt"}


@pytest.mark.parametrize(
    ("ausgabe", "treffer", "unter_drei", "absicht"),
    [
        pytest.param(
            _ursache(("src/k.php", 58), ["x.php:1"], "gewollt"), True, False, True, id="wo"
        ),
        pytest.param(
            _ursache(("x.php", 1), ["src/k.php:45", "x.php:2"]), True, True, False, id="rang-1"
        ),
        pytest.param(
            _ursache(("x.php", 1), ["x.php:2", "x.php:3", "src/k.php:52"]),
            False,
            True,
            False,
            id="erst-rang-3",
        ),
        pytest.param(
            _ursache(("src/k.php", 59), ["src/k.php:44"], "gewollt"),
            False,
            False,
            True,
            id="knapp-daneben",
        ),
    ],
)
def test_ursache(ausgabe: dict[str, Any], treffer: bool, unter_drei: bool, absicht: bool) -> None:
    w = ursache_bewerten(ERWARTETE_URSACHE, ausgabe)
    assert (w.treffer, w.unter_drei, w.absicht) == (treffer, unter_drei, absicht)


# --- Kennzahlen (11 §6, Tabelle): sechs Läufe, von Hand gerechnet -----------------------------


def _lauf(fall: str, kategorie: str, schwierigkeit: str, nr: int, **werte: Any) -> Laufwert:
    grund: dict[str, Any] = {
        "fall_id": fall,
        "pruefart": "diff-review",
        "kategorie": kategorie,
        "schwierigkeit": schwierigkeit,
        "teil": "abstimmung",
        "lauf": nr,
        "erwartet": 0,
        "getroffen": (),
        "gemeldet": 0,
        "fehlalarme": 0,
        "widerlegt": 0,
        "gescheitert": False,
        "reparaturen": 0,
        "gekuerzt": False,
        "dauer_ms": 1000,
        "token_eingabe": 100,
        "token_ausgabe": 10,
    }
    grund.update(werte)
    return Laufwert(**grund)


# Fall A: zwei erwartete Befunde (randfall, schwer); Fall B: einer (logikfehler, leicht),
# Lauf 2 gescheitert; Fall C: sauber.
LAEUFE = [
    _lauf("A", "randfall", "schwer", 1, erwartet=2, getroffen=(0,), gemeldet=2, fehlalarme=1,
          widerlegt=1, reparaturen=1, dauer_ms=1000, token_eingabe=100, token_ausgabe=10),
    _lauf("A", "randfall", "schwer", 2, erwartet=2, getroffen=(0, 1), gemeldet=2, gekuerzt=True,
          dauer_ms=2000, token_eingabe=200, token_ausgabe=20),
    _lauf("B", "logikfehler", "leicht", 1, erwartet=1, gemeldet=2, fehlalarme=2,
          dauer_ms=3000, token_eingabe=300, token_ausgabe=30),
    _lauf("B", "logikfehler", "leicht", 2, erwartet=1, gescheitert=True,
          dauer_ms=4000, token_eingabe=400, token_ausgabe=40),
    _lauf("C", "sauber", "mittel", 1, dauer_ms=5000, token_eingabe=500, token_ausgabe=50),
    _lauf("C", "sauber", "mittel", 2, gemeldet=1, fehlalarme=1, widerlegt=1, reparaturen=1,
          dauer_ms=6000, token_eingabe=600, token_ausgabe=60),
]  # fmt: skip

KENNZAHLEN = [
    pytest.param(lambda k: k["trefferquote"], 0.5, id="z01-trefferquote"),
    pytest.param(
        lambda k: (
            {("kategorie", n): w for n, w in k["trefferquote_kategorie"].items()}
            | {("schwierigkeit", n): w for n, w in k["trefferquote_schwierigkeit"].items()}
        ),
        {
            ("kategorie", "randfall"): 0.75,
            ("kategorie", "logikfehler"): 0.0,
            ("schwierigkeit", "schwer"): 0.75,
            ("schwierigkeit", "leicht"): 0.0,
        },
        id="z02-je-kategorie-und-schwierigkeit",
    ),
    pytest.param(
        lambda k: (k["fehlalarme_je_fall_fehler"], k["fehlalarme_je_fall_sauber"]),
        (0.75, 0.5),
        id="z03-fehlalarme-je-fall",
    ),
    pytest.param(lambda k: k["sauber_ohne_meldung"], 0.5, id="z04-sauber-ohne-meldung"),
    pytest.param(
        lambda k: k["streuung"],
        {"immer": 1 / 3, "manchmal": 1 / 3, "nie": 1 / 3},
        id="z05-streuung",
    ),
    pytest.param(
        lambda k: (k["reparatur_quote"], k["gescheitert_quote"]),
        (2 / 6, 1 / 6),
        id="z06-ungueltige-ausgaben",
    ),
    pytest.param(lambda k: k["kuerzung"], 1 / 6, id="z07-kuerzung"),
    pytest.param(lambda k: (k["dauer_median_s"], k["dauer_p90_s"]), (3.5, 6.0), id="z08-dauer"),
    pytest.param(
        lambda k: (k["token_eingabe_median"], k["token_ausgabe_median"], k["token_je_s"]),
        (350.0, 35.0, 10.0),
        id="z09-token",
    ),
    pytest.param(lambda k: k["belegpruefung_wirkung"], 0.5, id="z10-wirkung-der-belegpruefung"),
]


@pytest.mark.parametrize(("wert", "soll"), KENNZAHLEN)
def test_kennzahl(wert: Any, soll: Any) -> None:
    assert wert(kennzahlen(LAEUFE)) == pytest.approx(soll)


def test_kennzahlen_ohne_laeufe_haben_keine_quote() -> None:
    k = kennzahlen([])
    assert k["trefferquote"] is None
    assert k["laeufe"] == 0


def test_kennzahlen_zaehlen_faelle_und_laeufe() -> None:
    k = kennzahlen(LAEUFE)
    assert (k["faelle"], k["laeufe"], k["fehlalarme_je_fall"]) == (3, 6, pytest.approx(4 / 6))


# --- Urteil (11 §7, erste Tabelle) ------------------------------------------------------------


@pytest.mark.parametrize(
    ("werte", "soll"),
    [
        pytest.param([(0.6, 1.0, 0.02), (1.0, 0.0, 0.0)], "geeignet", id="z01-geeignet"),
        pytest.param(
            [(0.4, 2.0, 0.05), (0.59, 1.0, 0.0), (0.6, 1.01, 0.0), (0.6, 1.0, 0.021)],
            "bedingt",
            id="z02-bedingt",
        ),
        pytest.param(
            [(0.39, 0.0, 0.0), (0.9, 2.01, 0.0), (0.9, 0.0, 0.051), (None, 0.0, 0.0)],
            "ungeeignet",
            id="z03-ungeeignet",
        ),
    ],
)
def test_urteil(werte: list[tuple[float | None, float, float]], soll: str) -> None:
    for quote, fehlalarme, gescheitert in werte:
        assert urteil(quote, fehlalarme, gescheitert) == soll, (quote, fehlalarme, gescheitert)


def test_hinweise_aus_festen_regeln() -> None:
    k = kennzahlen(LAEUFE)
    texte = hinweise(k, "ungeeignet")
    # Kürzung 1/6 ≤ 20 %: kein Hinweis; schwer 0,75 ≥ halbe Quote bei leicht (0): keiner;
    # manchmal 1/3 > 30 %: Hinweis; ungeeignet: Hinweis.
    assert texte == [
        "Zwei Arme und Zusammenführen lohnen sich für diese Prüfart",
        'Diesen Schritt im Projekt auf Handausführung stellen (`vorgabe_ausfuehrer = "mensch"`)',
    ]
    viel = dict(k, kuerzung=0.21, trefferquote_schwierigkeit={"leicht": 0.8, "schwer": 0.39})
    assert hinweise(viel, "geeignet")[:2] == [
        "Eingabebudget erhöhen oder Schritt stärker teilen",
        "Schritt in mehr Einzelfragen zerlegen",
    ]


def _kz(quote: float, fehlalarme: float, dauer: float) -> dict[str, Any]:
    return {"trefferquote": quote, "fehlalarme_je_fall": fehlalarme, "dauer_median_s": dauer}


@pytest.mark.parametrize(
    "zeile",
    [pytest.param("pruefer", id="z01-pruefer"), pytest.param("andere", id="z02-nicht-gemessen")],
)
def test_profil(zeile: str) -> None:
    """11 §7, zweite Tabelle: bestes Modell für `pruefer`; die übrigen Profile ungemessen."""
    if zeile == "pruefer":
        # Mittel der Quoten: a 0,6; b 0,6 mit weniger Fehlalarmen; c 0,5.
        je_modell = {
            "a": {"diff-review": _kz(0.8, 1.0, 5), "plan-review": _kz(0.4, 1.0, 5)},
            "b": {"diff-review": _kz(0.6, 0.5, 9), "f-ursache": _kz(0.6, 0.5, 9)},
            "c": {"diff-review": _kz(0.5, 0.0, 1)},
        }
        assert bestes_modell(je_modell) == "b"
        je_modell["b"]["f-ursache"] = _kz(0.6, 1.5, 9)  # Gleichstand bei Fehlalarmen: Dauer
        assert bestes_modell(je_modell) == "a"
        assert bestes_modell({}) is None
        return
    assert NICHT_GEMESSENE_PROFILE == ("schreiber", "klein", "chat")
    daten = {
        "erstellt": "2026-12-12T12:00:00+00:00",
        "modelle": {},
        "empfehlung": {"pruefer": "m", "nicht_gemessen": list(NICHT_GEMESSENE_PROFILE),
                       "modellprofil": None},
    }  # fmt: skip
    text = markdown(daten)
    assert "`schreiber`, `klein`, `chat`: in M0 nicht gemessen" in text
    assert "dasselbe Modell wie für `pruefer`" in text


def test_ueberanpassung() -> None:
    assert ueberangepasst(0.70, 0.54) is True
    assert ueberangepasst(0.70, 0.56) is False
    assert ueberangepasst(None, 0.1) is False


# --- Eigenschaften (11 §8) --------------------------------------------------------------------

_DATEI = st.sampled_from(["a.py", "b.py"])
_ERWARTET = st.builds(
    lambda d, v, n, w: _e(d, v, v + n, w),
    _DATEI,
    st.integers(1, 60),
    st.integers(0, 4),
    st.sampled_from(["Frist", "Rabatt"]),
)
_GEMELDET = st.builds(
    lambda d, z, t: _g(d, z, titel=t),
    _DATEI,
    st.none() | st.integers(1, 70),
    st.sampled_from(["", "frist", "RABATT", "anderes"]),
)


@given(st.lists(_ERWARTET, max_size=6), st.lists(_GEMELDET, max_size=8), st.data())
def test_zuordnung_unabhaengig_von_der_reihenfolge(
    erwartet: list[dict[str, Any]], gemeldet: list[dict[str, Any]], data: st.DataObject
) -> None:
    gemischt = data.draw(st.permutations(gemeldet))
    a = zuordnen(erwartet, gemeldet)
    b = zuordnen(erwartet, gemischt)
    assert (len(a.getroffen), a.fehlalarme) == (len(b.getroffen), b.fehlalarme)


@given(st.lists(_ERWARTET, max_size=6), st.lists(_GEMELDET, max_size=8))
def test_trefferquote_liegt_zwischen_0_und_1(
    erwartet: list[dict[str, Any]], gemeldet: list[dict[str, Any]]
) -> None:
    z = zuordnen(erwartet, gemeldet)
    lauf = _lauf(
        "X", "randfall", "mittel", 1, erwartet=len(erwartet), getroffen=z.getroffen,
        gemeldet=len(gemeldet), fehlalarme=z.fehlalarme,
    )  # fmt: skip
    quote = kennzahlen([lauf])["trefferquote"]
    assert quote is None if not erwartet else 0.0 <= quote <= 1.0
    assert 0 <= z.fehlalarme <= len(gemeldet)
