# SPDX-License-Identifier: EUPL-1.2
"""B4c P2 (plan-b4c-p23 §2.4, E2, E5, E15, §7.1 streng): Belegprüfung bei der Annahme von
plan-review gegen den Hauptzweig (03 Z.117, 05 §7; A576, A577, A584, A585)."""

import pickle
from dataclasses import replace
from typing import Any

import pytest

from schwabencode_kern import git
from schwabencode_kern.befund import Dateiliste, Status
from schwabencode_kern.dienst import KEIN_HAUPTZWEIG, Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import Kette, Klasse, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemHauptzweig, MemSpeicher
from tests.hilfen.uhr import BEGINN

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)
README = {"README.md": "# Beispiel\nhallo\n"}


def _behauptung(text: str, art: str, pfad: str, muster: str = "") -> dict[str, Any]:
    return {
        "text": text,
        "pruefung": {"art": art, "pfad": pfad, "muster": muster, "erwartet": None},
    }


def _plan(*behauptungen: dict[str, Any]) -> dict[str, Any]:
    return {**voll("planentwurf"), "behauptungen": list(behauptungen)}


def _b(
    *,
    art: str = "logikfehler",
    datei: str | None = "README.md",
    stelle: str = "Schritt 2",
    schwere: str = "warnung",
    pruefung: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "art": art,
        "schwere": schwere,
        "datei": datei,
        "zeile": None,
        "titel": "KI-Titel",
        "stelle": stelle,
        "folge": "f",
        "vorschlag": "v",
        "pruefung": pruefung,
    }


def _neu(
    hauptzweig: Any = None, plan: dict[str, Any] | None = None, **kw: Any
) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    kw.setdefault("plan_runde", 1)
    a = sp.aufgabe_neu(
        Aufgabe(id=0, kette=Kette.HAUPT, schritt="plan-review", issue_nr=5, plan_entwurf=plan, **kw)
    )
    return Dienst(sp, hauptzweig=hauptzweig), sp, a


def _hand(d: Dienst, a: Aufgabe, befunde: list[dict[str, Any]]) -> None:
    d.handergebnis(
        ENTW, a.id, voll("plan-review", befunde=befunde), kennung="plan-review", nutzer="anna"
    )


def _ki(d: Dienst, sp: MemSpeicher, a: Aufgabe, befunde: list[dict[str, Any]]) -> Lauf:
    lauf = sp.lauf_anlegen(Lauf(0, a.id, "plan-review", LaufArt.KI, LaufZustand.WARTEND, runde=1))
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, voll("plan-review", befunde=befunde))
    return lauf


def _saetze(sp: MemSpeicher, a: Aufgabe) -> dict[str, Any]:
    return {x.befund.art: x for x in sp.befunde(a.id, 1)}


# --- §7.1: ohne Leser keine Annahme ----------------------------------------------------------


@pytest.mark.parametrize("weg", ["ki", "hand"])
def test_annahme_plan_review_ohne_hauptzweig_scheitert(weg: str) -> None:
    d, sp, a = _neu(None, _plan(_behauptung("fehlt", "datei_vorhanden", "fehlt.py")))
    if weg == "ki":
        lauf = sp.lauf_anlegen(
            Lauf(0, a.id, "plan-review", LaufArt.KI, LaufZustand.WARTEND, runde=1)
        )
        assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    vorher = (sp.aufgabe_sperren(a.id), sp.laeufe(a.id), sp.befunde(a.id, 1))
    with pytest.raises(Abgelehnt) as e:
        if weg == "ki":
            d.lauf_ergebnis(a.id, lauf.id, voll("plan-review", befunde=[_b()]))
        else:
            _hand(d, a, [_b()])
    assert str(e.value) == KEIN_HAUPTZWEIG == "Belegprüfung nicht möglich: kein Hauptzweig"
    assert (sp.aufgabe_sperren(a.id), sp.laeufe(a.id), sp.befunde(a.id, 1)) == vorher


# --- Vorarbeit und Belegprüfung der KI-Meldungen ---------------------------------------------


def test_falsche_behauptung_wird_belegter_befund() -> None:
    leser = MemHauptzweig(README)
    d, sp, a = _neu(leser, _plan(_behauptung("Es gibt main.py", "datei_vorhanden", "main.py")))
    _hand(d, a, [])
    satz = _saetze(sp, a)["falsche_behauptung"]
    assert satz.status is Status.BELEGT
    assert satz.beleg is not None and satz.beleg["aussage"] == "behauptung"
    assert satz.beleg["ergebnis"] == "trifft_nicht_zu"
    assert d._stand(sp.aufgabe_sperren(a.id)).belegt == 1
    assert leser.aufrufe == 1


def test_zutreffende_behauptung_ergibt_keinen_satz() -> None:
    d, sp, a = _neu(MemHauptzweig(README), _plan(_behauptung("R", "datei_vorhanden", "README.md")))
    _hand(d, a, [])
    assert sp.befunde(a.id, 1) == ()


def test_unpruefbare_behauptung_bleibt_vermutet() -> None:
    d, sp, a = _neu(MemHauptzweig(README), _plan(_behauptung("R", "muster_vorhanden", "../x", "a")))
    _hand(d, a, [])
    assert _saetze(sp, a)["nicht_pruefbar"].status is Status.VERMUTET


@pytest.mark.parametrize(
    ("muster", "status", "ergebnis"),
    [
        ("hallo", Status.BELEGT, "trifft_zu"),
        ("tschuess", Status.WIDERLEGT, "trifft_nicht_zu"),
    ],
)
def test_ki_meldung_mit_pruefung_wird_belegt(muster: str, status: Status, ergebnis: str) -> None:
    pr = {"art": "muster_vorhanden", "pfad": "README.md", "muster": muster, "erwartet": None}
    d, sp, a = _neu(MemHauptzweig(README), _plan())
    _ki(d, sp, a, [_b(pruefung=pr)])
    satz = _saetze(sp, a)["logikfehler"]
    assert satz.status is status
    assert satz.beleg is not None
    assert (satz.beleg["aussage"], satz.beleg["ergebnis"]) == ("befund", ergebnis)


def test_ki_meldung_ohne_pruefung_bleibt_vermutet() -> None:
    d, sp, a = _neu(MemHauptzweig(README), _plan())
    _ki(d, sp, a, [_b()])
    satz = _saetze(sp, a)["logikfehler"]
    assert (satz.status, satz.beleg) == (Status.VERMUTET, None)


def test_kollision_inhalt_status_beleg_aus_der_vorarbeit() -> None:
    """E5, Probe P3: Die KI meldet dieselbe Behauptung als `kritisch`; Titel, Schwere und Beleg
    kommen aus der Vorarbeit."""
    text = "Es gibt main.py"
    d, sp, a = _neu(MemHauptzweig(README), _plan(_behauptung(text, "datei_vorhanden", "main.py")))
    ki = _b(art="falsche_behauptung", datei="behauptungen", stelle=text, schwere="kritisch")
    _ki(d, sp, a, [ki])
    saetze = sp.befunde(a.id, 1)
    assert len(saetze) == 1
    satz = saetze[0]
    assert (satz.befund.titel, satz.befund.schwere.value) == (text, "warnung")
    assert satz.status is Status.BELEGT
    assert satz.beleg is not None and satz.beleg["aussage"] == "behauptung"
    assert satz.weitere_laeufe == ()  # Vorarbeit und KI-Meldung stammen aus demselben Lauf


def test_satz_mit_beleg_wird_nicht_noch_einmal_geprueft() -> None:
    pr = {"art": "muster_vorhanden", "pfad": "README.md", "muster": "hallo", "erwartet": None}
    leser = MemHauptzweig(README)
    d, sp, a = _neu(leser, _plan())
    _hand(d, a, [_b(pruefung=pr)])
    # Ein zweiter plan-review derselben plan_runde (wie nach einem Neustart des Schritts).
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), schritt="plan-review"))
    leser.dateien["README.md"] = "anders\n"  # eine neue Prüfung ergäbe `widerlegt`
    _hand(d, a, [_b(pruefung=pr)])
    satz = _saetze(sp, a)["logikfehler"]
    assert satz.status is Status.BELEGT
    assert len(satz.weitere_laeufe) == 1


# --- E2: übersprungener plan-review braucht keinen Leser -------------------------------------


def test_trivial_ueberspringt_plan_review_ohne_leser() -> None:
    leser = MemHauptzweig()
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="planentwurf", issue_nr=5, klasse=Klasse.TRIVIAL, plan_runde=0)
    )
    d = Dienst(sp, hauptzweig=leser)
    d.handergebnis(ENTW, a.id, voll("planentwurf"), kennung="planentwurf", nutzer="anna")
    nach = sp.aufgabe_sperren(a.id)
    review = [x for x in sp.laeufe(a.id) if x.schritt == "plan-review"]
    assert [x.art for x in review] == [LaufArt.UEBERSPRUNGEN]
    assert nach.schritt != "plan-review"
    assert leser.aufrufe == 0
    assert sp.befunde(a.id, nach.plan_runde) == ()


def test_ueberspringen_von_plan_review_ohne_leser() -> None:
    d, sp, a = _neu(None, _plan(_behauptung("fehlt", "datei_vorhanden", "fehlt.py")))
    d.ueberspringen(LEITUNG, a.id, "eilt", nutzer="lea")
    assert sp.aufgabe_sperren(a.id).schritt != "plan-review"
    assert sp.befunde(a.id, 1) == ()


# --- E15: Fehler des Lesers -------------------------------------------------------------------


class _Kaputt:
    def __init__(self, fehler: Exception) -> None:
        self.fehler = fehler

    def __call__(self) -> Dateiliste:
        raise self.fehler


def test_gitfehler_des_lesers_wird_ablehnung_geschwaerzt() -> None:
    zugang = "postgres:" + "//" + "konto" + ":" + "geheim99" + "@" + "db"  # wie test_geheimnisse
    fehler = git.GitFehler(f"ls-tree scheitert: {zugang}")
    d, sp, a = _neu(_Kaputt(fehler), _plan())
    with pytest.raises(Abgelehnt) as e:
        _hand(d, a, [])
    assert str(e.value).startswith("Spiegel nicht lesbar: GitFehler: ls-tree scheitert: ")
    assert "geheim99" not in str(e.value)
    assert sp.befunde(a.id, 1) == ()


def test_programmierfehler_des_lesers_geht_nach_oben() -> None:
    d, _, a = _neu(_Kaputt(TypeError("falsch")), _plan())
    with pytest.raises(TypeError):
        _hand(d, a, [])


def test_dienst_mit_mem_leser_laesst_sich_pickeln() -> None:
    """§7.2: Eigenschaftstests kopieren den Dienst per pickle."""
    d, _, _ = _neu(MemHauptzweig(README), _plan())
    kopie = pickle.loads(pickle.dumps(d))
    assert kopie._hauptzweig is not None
    assert kopie._hauptzweig().lies("README.md") == README["README.md"]
