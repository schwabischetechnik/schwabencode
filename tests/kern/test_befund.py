"""Befund: Datentyp, Fingerabdruck, Zusammenführen, Belegprüfung (docs/spec/05 Abschnitte 6, 7)."""

import hashlib
import random
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern import befund
from schwabencode_kern.befund import (
    CODE_ARTEN,
    PLAN_ARTEN,
    Befund,
    Gemeldet,
    Pruefung,
    Schwere,
    Status,
)


def _b(
    *,
    art: str = "logikfehler",
    schwere: Schwere = Schwere.WARNUNG,
    datei: str | None = "src/a.py",
    zeile: int | None = 10,
    titel: str = "Titel",
    stelle: str = "x = foo(1)",
) -> Befund:
    return Befund(
        art=art,
        schwere=schwere,
        datei=datei,
        zeile=zeile,
        titel=titel,
        stelle=stelle,
        folge="Eingabe 0 → Absturz",
        vorschlag="prüfen",
        pruefung=None,
    )


# ----------------------------------------------------------------------------- Arten


def test_artenkataloge_wie_in_05() -> None:
    assert len(PLAN_ARTEN) == 8 and "falsche_behauptung" in PLAN_ARTEN
    assert len(CODE_ARTEN) == 19 and "logikfehler" in CODE_ARTEN
    assert len(set(PLAN_ARTEN)) == 8 and len(set(CODE_ARTEN)) == 19
    # `beispielwert_in_logik`, `umgehung`, `sonstiges` stehen in beiden Katalogen.
    assert {"beispielwert_in_logik", "umgehung", "sonstiges"} <= set(PLAN_ARTEN) & set(CODE_ARTEN)


# ----------------------------------------------------------------------------- Fingerabdruck


def test_fingerabdruck_ist_sha256_ueber_gruppe_datei_anker_art() -> None:
    erwartet = hashlib.sha256(b"code|src/a.py|x = foo(1)|logikfehler").hexdigest()[:16]
    assert befund.fingerabdruck(_b(), "code") == erwartet
    assert len(erwartet) == 16


def test_gruppe_geht_ein_der_schritt_nicht() -> None:
    assert befund.fingerabdruck(_b(), "plan") != befund.fingerabdruck(_b(), "code")


def test_anker_ist_erste_nichtleere_zeile_mit_zusammengezogenem_leerraum() -> None:
    a = befund.fingerabdruck(_b(stelle="x  =\tfoo(1)"), "code")
    b = befund.fingerabdruck(_b(stelle="\n   \n  x = foo(1)  \nzweite Zeile"), "code")
    assert a == b


def test_gross_und_kleinschreibung_bleibt_erhalten() -> None:
    assert befund.fingerabdruck(_b(stelle="X = foo(1)"), "code") != befund.fingerabdruck(
        _b(), "code"
    )


def test_datei_none_zaehlt_als_leer() -> None:
    erwartet = hashlib.sha256(b"plan||x = foo(1)|logikfehler").hexdigest()[:16]
    assert befund.fingerabdruck(_b(datei=None), "plan") == erwartet


def test_stelle_ohne_text_hat_leeren_anker() -> None:
    erwartet = hashlib.sha256(b"code|src/a.py||logikfehler").hexdigest()[:16]
    assert befund.fingerabdruck(_b(stelle=" \n\t\n"), "code") == erwartet


@given(zeile=st.one_of(st.none(), st.integers(0, 10_000)), titel=st.text(max_size=50))
def test_zeilennummer_und_titel_gehen_nicht_ein(zeile: int | None, titel: str) -> None:
    assert befund.fingerabdruck(_b(zeile=zeile, titel=titel), "code") == befund.fingerabdruck(
        _b(), "code"
    )


@given(st.text(alphabet=" \t\nabcXYZ=()", max_size=60))
def test_anker_ist_unveraendert_wenn_man_leerraum_verdoppelt(stelle: str) -> None:
    doppelt = stelle.replace(" ", "  ")
    assert befund.fingerabdruck(_b(stelle=stelle), "code") == befund.fingerabdruck(
        _b(stelle=doppelt), "code"
    )


# ----------------------------------------------------------------------------- Zusammenführen


def test_gleicher_fingerabdruck_wird_ein_datensatz_mit_hoeherer_schwere() -> None:
    eintraege = [
        Gemeldet(_b(schwere=Schwere.WARNUNG), "lauf-1"),
        Gemeldet(_b(schwere=Schwere.KRITISCH, zeile=99), "lauf-2"),
        Gemeldet(_b(schwere=Schwere.WARNUNG), "lauf-3"),
    ]
    ergebnis = befund.zusammenfuehren(eintraege, "code")
    assert len(ergebnis) == 1
    z = ergebnis[0]
    assert z.befund.schwere is Schwere.KRITISCH and z.befund.zeile == 99
    assert z.lauf == "lauf-1" and z.weitere_laeufe == ("lauf-2", "lauf-3")
    assert z.mehrfach is True
    assert z.fingerabdruck == befund.fingerabdruck(_b(), "code")


def test_einzelner_lauf_ist_nicht_mehrfach() -> None:
    z = befund.zusammenfuehren([Gemeldet(_b(), "lauf-1")], "code")[0]
    assert z.weitere_laeufe == () and z.mehrfach is False


def test_derselbe_lauf_zweimal_zaehlt_nicht_als_mehrfach() -> None:
    z = befund.zusammenfuehren([Gemeldet(_b(), "l"), Gemeldet(_b(), "l")], "code")[0]
    assert z.mehrfach is False and z.weitere_laeufe == ()


def test_verschiedene_befunde_bleiben_getrennt_in_eingabereihenfolge() -> None:
    a, b = _b(stelle="a"), _b(stelle="b")
    ergebnis = befund.zusammenfuehren(
        [Gemeldet(b, "l1"), Gemeldet(a, "l2"), Gemeldet(b, "l3")], "code"
    )
    assert [z.befund.stelle for z in ergebnis] == ["b", "a"]


def test_bei_gleicher_schwere_gewinnt_der_erste() -> None:
    erster = _b(titel="erster")
    z = befund.zusammenfuehren(
        [Gemeldet(erster, "l1"), Gemeldet(replace(erster, titel="zweiter"), "l2")], "code"
    )[0]
    assert z.befund.titel == "erster" and z.lauf == "l1"


def test_zusammenfuehren_ohne_eingabe_ist_leer() -> None:
    assert befund.zusammenfuehren([], "code") == []


schwere_st = st.sampled_from(list(Schwere))
gemeldet_st = st.builds(
    Gemeldet,
    st.builds(
        _b,
        stelle=st.sampled_from(["a", "b", "c"]),
        schwere=schwere_st,
    ),
    st.sampled_from(["l1", "l2", "l3", "l4"]),
)


@given(st.lists(gemeldet_st, max_size=12))
def test_zusammenfuehren_eigenschaften(eintraege: list[Gemeldet]) -> None:
    ergebnis = befund.zusammenfuehren(eintraege, "code")
    abdruecke = [z.fingerabdruck for z in ergebnis]
    assert len(abdruecke) == len(set(abdruecke))  # je Fingerabdruck genau ein Datensatz
    for z in ergebnis:
        gleiche = [
            e for e in eintraege if befund.fingerabdruck(e.befund, "code") == z.fingerabdruck
        ]
        assert z.befund.schwere is max((e.befund.schwere for e in gleiche), key=_rang)
        laeufe = {e.lauf for e in gleiche}
        assert {z.lauf, *z.weitere_laeufe} == laeufe
        assert z.lauf not in z.weitere_laeufe
        assert z.mehrfach == (len(laeufe) >= 2)


def _rang(s: Schwere) -> int:
    return 1 if s is Schwere.KRITISCH else 0


@given(st.lists(gemeldet_st, max_size=12))
def test_zusammenfuehren_ist_idempotent_auf_den_befunden(eintraege: list[Gemeldet]) -> None:
    einmal = befund.zusammenfuehren(eintraege, "code")
    nochmal = befund.zusammenfuehren([Gemeldet(z.befund, z.lauf) for z in einmal], "code")
    assert [z.befund for z in nochmal] == [z.befund for z in einmal]


# ----------------------------------------------------------------------------- Belegprüfung


class Dateien:
    """Dateizugriff im Arbeitsspeicher (Glob nur als `*`-Endung oder genauer Pfad)."""

    def __init__(self, inhalt: dict[str, str]) -> None:
        self.inhalt = inhalt

    def finde(self, muster: str) -> list[str]:
        if muster.endswith("*"):
            return sorted(p for p in self.inhalt if p.startswith(muster[:-1]))
        return [muster] if muster in self.inhalt else []

    def lies(self, pfad: str) -> str | None:
        return self.inhalt.get(pfad)


DATEIEN = Dateien(
    {
        "src/a.py": "x = 1\nfoo()\nfoo()\n",
        "src/b.py": "bar()\n",
        "lies.md": "",
    }
)


def _p(art: str, pfad: str = "src/a.py", muster: str = "", erwartet: int | None = None) -> Pruefung:
    return Pruefung(art=art, pfad=pfad, muster=muster, erwartet=erwartet)


@pytest.mark.parametrize(
    ("pruefung", "ergebnis"),
    [
        (_p("datei_vorhanden"), "trifft_zu"),
        (_p("datei_vorhanden", "src/fehlt.py"), "trifft_nicht_zu"),
        (_p("datei_vorhanden", "src/*"), "trifft_zu"),
        (_p("datei_fehlt", "src/fehlt.py"), "trifft_zu"),
        (_p("datei_fehlt"), "trifft_nicht_zu"),
        (_p("muster_vorhanden", muster="foo()"), "trifft_zu"),
        (_p("muster_vorhanden", muster="baz()"), "trifft_nicht_zu"),
        (_p("muster_vorhanden", "src/*", muster="bar()"), "trifft_zu"),
        (_p("muster_fehlt", muster="baz()"), "trifft_zu"),
        (_p("muster_fehlt", muster="foo()"), "trifft_nicht_zu"),
        (_p("anzahl_treffer", muster="foo()", erwartet=2), "trifft_zu"),
        (_p("anzahl_treffer", muster="foo()", erwartet=1), "trifft_nicht_zu"),
        (_p("anzahl_treffer", muster="baz()", erwartet=0), "trifft_zu"),
        (_p("anzahl_treffer", "src/*", muster="()", erwartet=3), "trifft_zu"),
    ],
)
def test_pruefung_ausfuehren(pruefung: Pruefung, ergebnis: str) -> None:
    assert befund.pruefung_ausfuehren(pruefung, DATEIEN).ergebnis == ergebnis


@pytest.mark.parametrize(
    "pruefung",
    [
        _p("datei_vorhanden", "../geheim"),  # .. im Pfad
        _p("datei_vorhanden", "/etc/passwd"),  # führender /
        _p("datei_vorhanden", ""),
        _p("muster_vorhanden", muster=""),  # leeres Muster
        _p("muster_fehlt", muster=""),
        _p("anzahl_treffer", muster="foo()", erwartet=None),
        _p("anzahl_treffer", muster="", erwartet=1),
        _p("muster_vorhanden", "src/fehlt.py", muster="x"),  # keine Datei zum Durchsuchen
        _p("muster_fehlt", "src/fehlt.py", muster="x"),
        _p("anzahl_treffer", "src/fehlt.py", muster="x", erwartet=0),
        _p("unbekannt"),
    ],
)
def test_nicht_ausfuehrbare_pruefungen(pruefung: Pruefung) -> None:
    assert befund.pruefung_ausfuehren(pruefung, DATEIEN).ergebnis == "nicht_ausfuehrbar"


def test_unlesbare_datei_ist_nicht_ausfuehrbar() -> None:
    class Kaputt(Dateien):
        def lies(self, pfad: str) -> str | None:
            return None

    erg = befund.pruefung_ausfuehren(
        _p("muster_vorhanden", muster="foo()"), Kaputt({"src/a.py": ""})
    )
    assert erg.ergebnis == "nicht_ausfuehrbar"


def test_treffer_sind_hoechstens_20_zeilen_und_nennen_datei_und_zeile() -> None:
    viel = Dateien({"g.txt": "treffer\n" * 50})
    erg = befund.pruefung_ausfuehren(_p("anzahl_treffer", "g.txt", "treffer", 50), viel)
    assert erg.ergebnis == "trifft_zu" and len(erg.treffer) == 20
    assert erg.treffer[0] == "g.txt:1: treffer"
    assert erg.anzahl == 50


def test_muster_ist_fester_text_kein_regulaerer_ausdruck() -> None:
    d = Dateien({"a": "a.c\nabc\n"})
    assert (
        befund.pruefung_ausfuehren(_p("anzahl_treffer", "a", "a.c", 1), d).ergebnis == "trifft_zu"
    )


def test_trefferzeilen_zaehlen_je_zeile_nicht_je_vorkommen() -> None:
    d = Dateien({"a": "foo foo foo\nfoo\n"})
    assert (
        befund.pruefung_ausfuehren(_p("anzahl_treffer", "a", "foo", 2), d).ergebnis == "trifft_zu"
    )


# ----------------------------------------------------------------------------- Status


@pytest.mark.parametrize(
    ("ergebnis", "status"),
    [
        ("trifft_zu", Status.BELEGT),
        ("trifft_nicht_zu", Status.WIDERLEGT),
        ("nicht_ausfuehrbar", Status.VERMUTET),
        (None, Status.VERMUTET),
    ],
)
def test_status_aus_ergebnis(ergebnis: str | None, status: Status) -> None:
    assert befund.status_aus(ergebnis) is status


def test_nur_belegt_sperrt() -> None:
    assert [s for s in Status if s.sperrt] == [Status.BELEGT]


@pytest.mark.parametrize(
    ("ergebnis", "art", "status"),
    [
        ("trifft_nicht_zu", "falsche_behauptung", Status.BELEGT),
        ("nicht_ausfuehrbar", "nicht_pruefbar", Status.VERMUTET),
    ],
)
def test_planbehauptung_wird_befund(ergebnis: str, art: str, status: Status) -> None:
    erg = befund.aus_behauptung("Die Datei existiert", _p("datei_vorhanden"), ergebnis, "Schritt 2")
    assert erg is not None
    b, s = erg
    assert b.art == art and s is status
    assert b.stelle == "Die Datei existiert" and b.pruefung is not None
    assert b.datei == "Schritt 2"


def test_planbehauptung_abschnitt_geht_in_den_fingerabdruck() -> None:
    """Kernplan A4p-3 (2), iv-a:61: gleiche Behauptung in zwei Abschnitten, zwei Befunde."""
    a = befund.aus_behauptung("x", _p("datei_vorhanden"), "trifft_nicht_zu", "Schritt 1")
    b = befund.aus_behauptung("x", _p("datei_vorhanden"), "trifft_nicht_zu", "Schritt 2")
    assert a is not None and b is not None
    assert befund.fingerabdruck(a[0], "plan") != befund.fingerabdruck(b[0], "plan")


def test_stimmende_behauptung_wird_kein_befund() -> None:
    assert befund.aus_behauptung("x", _p("datei_vorhanden"), "trifft_zu", "Schritt 1") is None


# ----------------------------------------------------------------------------- Umwandlung


def test_aus_dict_und_zurueck() -> None:
    d = {
        "art": "randfall",
        "schwere": "kritisch",
        "datei": None,
        "zeile": None,
        "titel": "t",
        "stelle": "s",
        "folge": "f",
        "vorschlag": "v",
        "pruefung": {"art": "muster_fehlt", "pfad": "a/*", "muster": "x", "erwartet": None},
    }
    b = befund.aus_dict(d)
    assert b.schwere is Schwere.KRITISCH and b.pruefung == _p("muster_fehlt", "a/*", "x")
    assert befund.als_dict(b) == d
    assert befund.aus_dict({**d, "pruefung": None}).pruefung is None


def test_aus_dict_mit_unbekannter_schwere_ist_fehler() -> None:
    with pytest.raises(ValueError, match="schwere"):
        befund.aus_dict({"art": "x", "schwere": "mittel"})


@given(st.lists(gemeldet_st, max_size=12), st.randoms(use_true_random=False))
def test_zusammenfuehren_ist_unabhaengig_von_der_reihenfolge(
    eintraege: list[Gemeldet], zufall: random.Random
) -> None:
    def sicht(liste: list[Gemeldet]) -> dict[str, tuple[Schwere, frozenset[str]]]:
        return {
            z.fingerabdruck: (z.befund.schwere, frozenset({z.lauf, *z.weitere_laeufe}))
            for z in befund.zusammenfuehren(liste, "code")
        }

    gemischt = list(eintraege)
    zufall.shuffle(gemischt)
    assert sicht(eintraege) == sicht(gemischt)
