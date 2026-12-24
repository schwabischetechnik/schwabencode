# SPDX-License-Identifier: EUPL-1.2
"""W3: `Dienst.lauf_wiederholen` nach technischem Fehler (06 §6, A537, plan-b4c-p23 §2.2/E3).

Die Wiederholung legt das Programm an: `ausgeloest_von` bleibt leer (02 Z.170, 09 Z.63), kenntlich
ist sie am `grund`. Die Obergrenze ist `[lauf].wiederholungen` der Schrittdefinition."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from schwabencode_kern.definition import LadeFehler, laden
from schwabencode_kern.dienst import (
    WIEDERHOLUNG,
    Abgelehnt,
    Akteur,
    Dienst,
    ProjektLadefehler,
    SpiegelNichtBereit,
    _quellfehler,
)
from schwabencode_kern.git import GitFehler
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.speicher import MemSpeicher
from tests.kern.pruefungen.test_kuerzen_geschwaerzt import ADRESSE, PASSWORT

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"erkundung"})

ENTW = Akteur(Rolle.ENTWICKLER)
JETZT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _neu(schritt: str = "erkundung") -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _laeufe(sp: MemSpeicher, a: Aufgabe, schritt: str = "erkundung") -> list[Lauf]:
    return [x for x in sp.laeufe(a.id) if x.schritt == schritt]


def _scheitern(d: Dienst, a: Aufgabe, lauf: Lauf) -> None:
    if lauf.zustand is LaufZustand.WARTEND:
        assert d.lauf_begonnen(a.id, lauf.id, JETZT)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "AnbieterFehler: Status 503")


def _gestartet_und_gescheitert(profil: str = "klein") -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    d, sp, a = _neu()
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil=profil)
    (lauf,) = _laeufe(sp, a)
    _scheitern(d, a, lauf)
    return d, sp, a, _laeufe(sp, a)[-1]


def test_erste_wiederholung_legt_einen_programmlauf_an() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    d.lauf_wiederholen(a.id, lauf.id)
    alt, neu = _laeufe(sp, a)
    assert alt.zustand is LaufZustand.FEHLGESCHLAGEN
    assert neu.zustand is LaufZustand.WARTEND
    assert neu.art is LaufArt.KI
    assert neu.ausgeloest_von is None
    assert neu.grund.startswith(WIEDERHOLUNG)
    assert (neu.runde, neu.modellprofil) == (alt.runde, "klein")
    hinweise = [z for z in sp.outbox_zeilen(a.id) if z.daten.get("hinweis") == "lauf_wiederholt"]
    assert len(hinweise) == 1
    assert hinweise[0].daten["von"] == "programm"
    assert hinweise[0].daten["grund"] == neu.grund


def test_zweite_wiederholung_ist_erschoepft() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    d.lauf_wiederholen(a.id, lauf.id)
    zweiter = _laeufe(sp, a)[-1]
    _scheitern(d, a, zweiter)
    vorher = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt, match="Wiederholungen erschöpft"):
        d.lauf_wiederholen(a.id, zweiter.id)
    assert sp.laeufe(a.id) == vorher


def test_nach_menschlichem_neustart_beginnt_die_zaehlung_neu() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    d.lauf_wiederholen(a.id, lauf.id)
    _scheitern(d, a, _laeufe(sp, a)[-1])
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="pruefer")
    mensch = _laeufe(sp, a)[-1]
    assert mensch.ausgeloest_von == "anna"
    _scheitern(d, a, mensch)
    d.lauf_wiederholen(a.id, mensch.id)
    neu = _laeufe(sp, a)[-1]
    assert neu.grund.startswith(WIEDERHOLUNG)
    assert neu.modellprofil == "pruefer"


def test_nicht_fehlgeschlagener_lauf_wird_nicht_wiederholt() -> None:
    d, sp, a = _neu()
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    (lauf,) = _laeufe(sp, a)
    with pytest.raises(Abgelehnt, match="nicht fehlgeschlagen"):
        d.lauf_wiederholen(a.id, lauf.id)


def test_nur_der_letzte_lauf_der_folge() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    _scheitern(d, a, _laeufe(sp, a)[-1])
    with pytest.raises(Abgelehnt, match="nicht der letzte"):
        d.lauf_wiederholen(a.id, lauf.id)


def test_lauf_eines_alten_durchgangs_wird_nicht_wiederholt() -> None:
    """Kalt-Review Bereich 1, Befund 2: wie `lauf_ergebnis` nur im aktuellen Durchgang."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="plan-review", issue_nr=5, plan_runde=2))
    alt = sp.lauf_anlegen(
        Lauf(0, a.id, "plan-review", LaufArt.KI, LaufZustand.FEHLGESCHLAGEN, runde=1)
    )
    vorher = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt, match="Der Durchgang ist nicht aktuell"):
        Dienst(sp, ki_wege=KI_WEGE).lauf_wiederholen(a.id, alt.id)
    assert sp.laeufe(a.id) == vorher


def test_nicht_aktive_aufgabe_wird_nicht_wiederholt() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), zustand=AufgabeZustand.PAUSIERT))
    with pytest.raises(Abgelehnt, match="nicht aktiv"):
        d.lauf_wiederholen(a.id, lauf.id)


def test_fremder_schritt_wird_nicht_wiederholt() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), schritt="planentwurf"))
    with pytest.raises(Abgelehnt, match="nicht aktuell"):
        d.lauf_wiederholen(a.id, lauf.id)


def test_handlauf_wird_nicht_wiederholt() -> None:
    """03 Z.248 (B5): KI- und Programmläufe werden wiederholt, ein Lauf von Hand nie."""
    d, sp, a = _neu()
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="erkundung",
            art=LaufArt.MENSCH,
            zustand=LaufZustand.FEHLGESCHLAGEN,
            fehler="x",
        )
    )
    with pytest.raises(Abgelehnt, match="Nur KI und Programm"):
        d.lauf_wiederholen(a.id, lauf.id)


def test_fremder_lauf_wird_nicht_wiederholt() -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    with pytest.raises(Abgelehnt, match="gehört nicht"):
        d.lauf_wiederholen(a.id, lauf.id + 99)


def test_definition_ohne_wiederholungen(monkeypatch: pytest.MonkeyPatch) -> None:
    d, sp, a, lauf = _gestartet_und_gescheitert()
    echt = d.definition("erkundung")
    assert echt is not None
    ohne = replace(echt, lauf=replace(echt.lauf, wiederholungen=0))
    monkeypatch.setattr(d, "definition", lambda kennung: ohne)
    with pytest.raises(Abgelehnt, match="Wiederholungen erschöpft"):
        d.lauf_wiederholen(a.id, lauf.id)


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.sampled_from(["scheitern", "mensch"]), max_size=12))
def test_je_folge_nie_mehr_als_die_obergrenze(schritte: list[str]) -> None:
    d, sp, a = _neu()
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    for schritt in schritte:
        letzter = _laeufe(sp, a)[-1]
        if schritt == "scheitern" and letzter.zustand in (
            LaufZustand.WARTEND,
            LaufZustand.LAEUFT,
        ):
            _scheitern(d, a, letzter)
            try:
                d.lauf_wiederholen(a.id, letzter.id)
            except Abgelehnt:
                pass
        elif schritt == "mensch" and letzter.zustand is LaufZustand.FEHLGESCHLAGEN:
            d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    folge = 0
    for x in _laeufe(sp, a):
        folge = folge + 1 if x.grund.startswith(WIEDERHOLUNG) else 0
        assert folge <= 1
        assert x.ausgeloest_von == (None if x.grund.startswith(WIEDERHOLUNG) else "anna")


def test_projekt_als_callable_wird_einmal_aufgeloest() -> None:
    aufrufe = 0

    def projekt() -> None:
        nonlocal aufrufe
        aufrufe += 1

    d = Dienst(MemSpeicher(), projekt=projekt)
    assert aufrufe == 0
    assert d.definition("erkundung") is not None
    assert aufrufe == 1
    assert d.herkunft("triage")[0]
    assert aufrufe == 1


# Jede Art Fehler der Projektquelle: (Fehler, was der Aufrufer sieht, Muster des Textes, ob der 1.
# Bedarf das Original selbst wirft). Der 1. Bedarf wandelt OSError, GitFehler und LadeFehler
# (A1536, A1352) in eine neue Ausnahme `from` dem Original; Abgelehnt und jeder andere Fehler
# kommen unverändert durch. Ab dem 2. Bedarf ist es immer eine neue Ausnahme (A1553).
QUELLFEHLER = [
    pytest.param(
        lambda: OSError("fehlt"), SpiegelNichtBereit, "Spiegel nicht bereit", False, id="OSError"
    ),
    pytest.param(
        lambda: GitFehler("x"), SpiegelNichtBereit, "Spiegel nicht bereit", False, id="GitFehler"
    ),
    pytest.param(
        lambda: LadeFehler(Path("p.toml"), "f", "t"), ProjektLadefehler, "p.toml", False, id="Lade"
    ),
    pytest.param(lambda: Abgelehnt("x"), Abgelehnt, "x", True, id="Abgelehnt"),
    pytest.param(lambda: RuntimeError("x"), RuntimeError, None, True, id="RuntimeError"),
]
QUELLFEHLER_ARGS = ("neu", "typ", "muster", "original")


@pytest.mark.parametrize(QUELLFEHLER_ARGS, QUELLFEHLER)
def test_projektquelle_wird_auch_nach_fehler_nur_einmal_aufgerufen(
    neu: Callable[[], Exception], typ: type[Exception], muster: str | None, original: bool
) -> None:
    fehler = neu()
    aufrufe = 0

    def projekt() -> None:
        nonlocal aufrufe
        aufrufe += 1
        raise fehler

    d = Dienst(MemSpeicher(), projekt=projekt)
    with pytest.raises(typ, match=muster) as e1:
        d.definition("erkundung")
    with pytest.raises(typ, match=muster) as e2:
        d.herkunft("triage")
    assert (e1.value is fehler) == original
    assert original or e1.value.__cause__ is fehler
    assert e2.value is not fehler and e2.value.__cause__ is fehler
    assert aufrufe == 1


def test_nutzertext_des_spiegelfehlers_ist_geschwaerzt() -> None:
    """Der Text der Ablehnung geht an den Nutzer: Ein Geheimnis im Text des `GitFehler` kommt
    nicht vor, die Schwärzungsmarke schon (Bedingung a). Die Testwerte ADRESSE und PASSWORT
    kommen aus `test_kuerzen_geschwaerzt`, es entsteht kein neuer zusammengesetzter Wert."""

    def projekt() -> None:
        raise GitFehler(f"Abruf von {ADRESSE} gescheitert")

    d = Dienst(MemSpeicher(), projekt=projekt)
    with pytest.raises(SpiegelNichtBereit, match="^Spiegel nicht bereit: ") as e:
        d.definition("erkundung")
    assert PASSWORT not in str(e.value) and GESCHWAERZT in str(e.value)


def test_spiegel_nicht_bereit_ist_kein_abgelehnt() -> None:
    """A1576: Weder `Abgelehnt` noch Unterklasse davon; `_quellfehler` macht aus `GitFehler` und
    aus `SpiegelNichtBereit` selbst genau eine `SpiegelNichtBereit` mit dem Präfix einmal."""
    assert not issubclass(SpiegelNichtBereit, Abgelehnt)
    for fehler in (GitFehler("x"), SpiegelNichtBereit("y")):
        neu = _quellfehler(fehler)
        assert type(neu) is SpiegelNichtBereit and neu is not fehler
        assert str(neu) == f"Spiegel nicht bereit: {'x' if isinstance(fehler, GitFehler) else 'y'}"


@pytest.mark.parametrize(QUELLFEHLER_ARGS, QUELLFEHLER)
def test_gemerktes_objekt_wird_nicht_erneut_geworfen(
    neu: Callable[[], Exception], typ: type[Exception], muster: str | None, original: bool
) -> None:
    """Bedingung b: Ab dem 2. Bedarf wirft der Dienst eine NEUE Ausnahme `from <gemerkt>`, bei
    jeder Art des Quellfehlers. Das gemerkte Objekt wird nicht erneut geworfen, sein
    `__traceback__` wird bei keinem Bedarf länger."""
    fehler = neu()

    def projekt() -> None:
        raise fehler

    def tiefe(e: BaseException) -> int:
        n, tb = 0, e.__traceback__
        while tb is not None:
            n, tb = n + 1, tb.tb_next
        return n

    d = Dienst(MemSpeicher(), projekt=projekt)
    tiefen: list[int] = []
    for i in range(3):  # die Tiefe nach JEDEM Bedarf, nicht erst am Ende
        with pytest.raises(typ, match=muster) as e:
            d.definition("erkundung")
        if original and i == 0:
            assert e.value is fehler
        else:
            assert e.value is not fehler and e.value.__cause__ is fehler
        tiefen.append(tiefe(fehler))
    assert tiefen[0] > 0 and tiefen == [tiefen[0]] * 3


def test_definition_wird_ausserhalb_der_transaktion_aufgeloest() -> None:
    sp = MemSpeicher()
    with patch.object(sp, "ereignis", wraps=sp.ereignis) as ereignis:
        d = Dienst(sp, projekt=lambda: None)
        assert d.definition("erkundung") is not None
        assert d.herkunft("triage")[0]
        ereignis.assert_not_called()


def test_projekt_als_pfad_wird_unveraendert_verwendet(tmp_path: Path) -> None:
    d = Dienst(MemSpeicher(), projekt=tmp_path)
    with patch("schwabencode_kern.dienst.laden", wraps=laden) as lesen:
        assert d.definition("erkundung") is not None
        assert lesen.call_args.args[2] is tmp_path
