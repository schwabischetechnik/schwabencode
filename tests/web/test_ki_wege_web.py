# SPDX-License-Identifier: EUPL-1.2
"""K10 im Web (A800–A808): `dienst_fuer` übergibt die Positivliste der Brücke als `ki_wege`, der
ganze Weg ab Anlage der Aufgabe kommt ohne KI-Lauf für erkundung von Hand weiter, und ein Dienst
ohne Menge (Programmfehler `KiWegeFehlen`) wird von keinem allgemeinen Rahmen geschluckt."""

from collections.abc import Mapping, Sequence

import pytest

from schwabencode_kern.dienst import Abgelehnt, Dienst, KiWegeFehlen
from schwabencode_kern.forgejo import EreignisReaktion
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo import uebergabe
from schwabencode_web.laeufe import bruecke, platz
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, name, senden, version, zeile
from tests.web.test_handlung_entscheidungen_freigabe import _freigabe, _seite
from tests.web.test_schrittformulare import beispiel

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


@pytest.fixture
def ohne_menge(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Programmfehler wie ein vergessenes `ki_wege=`: `dienst_fuer` liest die Positivliste zur
    Laufzeit, hier fehlt sie."""
    monkeypatch.setattr(platz, "KENNUNGEN", None)


def _ki_laeufe(aufgabe_id: int) -> list[str]:
    """Die KI-Läufe in fachlicher Folge: `nummer` (eindeutig je Aufgabe, beim Anlegen
    `len(laeufe) + 1`, dienst.py `_lauf_anlegen`). Schrittlauf hat kein `Meta.ordering`; ohne
    `order_by` liefert Postgres die Zeilen in beliebiger Folge (Flackern 14.12.2026)."""
    return list(
        m.Schrittlauf.objects.filter(aufgabe_id=aufgabe_id, art=LaufArt.KI)
        .order_by("nummer")
        .values_list("schritt", flat=True)
    )


# --- Wächter: im Betrieb kommt die Menge aus der Positivliste -----------------------------------


def test_dienst_fuer_uebergibt_die_positivliste_der_bruecke(b: Besetzung) -> None:
    assert dienst_fuer(b.projekt)._ki_wege is platz.KENNUNGEN


# --- Der ganze Weg ab Anlage der Aufgabe (Zusatzfall W5c-2, BV 13.12.) --------------------------


@pytest.fixture
def ohne_planung(monkeypatch: pytest.MonkeyPatch) -> None:
    """Die Positivliste vor B4c P3 (A811): erkundung ohne KI-Weg, wie heute noch `umsetzung`."""
    monkeypatch.setattr(platz, "KENNUNGEN", frozenset({"triage", "chat:entwurf"}))


def test_ab_anlage_triage_mit_ki_erkundung_ki(b: Besetzung) -> None:
    """B4c P3: erkundung steht auf der Liste. Nach der Annahme von triage legt der Kern für
    erkundung einen KI-Lauf an, ohne `handarbeit_offen`."""
    leitung, entwickler = b.nutzer("leitung"), b.nutzer("entwickler")
    a = dienst_fuer(b.projekt).aufgabe_aus_issue(
        akteur(leitung, b.projekt), 7, name(b, "leitung"), "Freigaben bündeln", "Bitte bündeln."
    )
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="triage")
    bruecke.lauf_starten_und_ausfuehren(x.pk)
    dienst_fuer(b.projekt).annehmen(
        akteur(entwickler, b.projekt), a.id, x.pk, name(b, "entwickler")
    )
    assert zeile(a).schritt == "erkundung"
    assert _ki_laeufe(a.id) == ["triage", "erkundung"]
    assert not Benachrichtigung.objects.filter(aufgabe_id=a.id, ereignis="handarbeit_offen")


def test_ab_anlage_triage_mit_ki_erkundung_von_hand(b: Besetzung, ohne_planung: None) -> None:
    """triage steht auf der Positivliste, erkundung nicht (Liste vor B4c P3, A811): Der Lauf
    entsteht und läuft über die Brücke. Danach entsteht für erkundung KEIN KI-Lauf,
    `handarbeit_offen` ist da, und das Handformular geht durch (vorher: „Es läuft schon ein
    Lauf“)."""
    leitung, entwickler = b.nutzer("leitung"), b.nutzer("entwickler")
    a = dienst_fuer(b.projekt).aufgabe_aus_issue(
        akteur(leitung, b.projekt), 7, name(b, "leitung"), "Freigaben bündeln", "Bitte bündeln."
    )
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="triage")
    assert (x.art, x.zustand) == (LaufArt.KI, LaufZustand.WARTEND)
    bruecke.lauf_starten_und_ausfuehren(x.pk)
    x.refresh_from_db()
    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler
    dienst_fuer(b.projekt).annehmen(
        akteur(entwickler, b.projekt), a.id, x.pk, name(b, "entwickler")
    )
    z = zeile(a)
    assert z.schritt == "erkundung"
    assert _ki_laeufe(a.id) == ["triage"]
    assert Benachrichtigung.objects.filter(
        aufgabe_id=a.id, ereignis="handarbeit_offen", schritt="erkundung"
    ).exists()
    schema = sf.formschema_fuer("erkundung")
    daten = {**sf.formdaten(schema, beispiel("erkundung")), "erwartete_version": str(z.version)}
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/erkundung/hand/"
    antwort = angemeldet(entwickler).post(adresse, daten)
    assert antwort.status_code == 302, antwort.content.decode()[-1500:]
    assert zeile(a).schritt == "planentwurf"
    assert _ki_laeufe(a.id) == ["triage"]


# --- Auflage 2: kein allgemeiner Rahmen schluckt den Programmfehler ------------------------------


def test_formular_view_reicht_den_programmfehler_durch(b: Besetzung, ohne_menge: None) -> None:
    """Die Views fangen nur `Abgelehnt`; `KiWegeFehlen` erreicht den Test-Client (500)."""
    a = _freigabe(b)
    daten = {"erwartete_version": version(a), "aktion": "freigeben"}
    with pytest.raises(KiWegeFehlen):
        senden(b, "leitung", _seite(b, a.id, "plan-freigabe"), daten)
    assert zeile(a).schritt == "plan-freigabe"
    assert not issubclass(KiWegeFehlen, Abgelehnt)


def test_job_der_bruecke_endet_mit_dem_programmfehler(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_abschluss` (06 §6) bucht den Fehlschlag und gibt die Verbindung frei, reicht den
    Programmfehler aber als Job-Fehler weiter (A808), statt ihn zu schlucken. f-wege nimmt
    automatisch an; danach entscheidet der Dienst über den KI-Lauf f-validieren."""
    a = aufgabe(b, "f-wege", kette=Kette.FEHLER)
    lauf_id = lauf(b, a, "f-wege", LaufZustand.WARTEND, modellprofil="klein").id
    # Erst nach dem Anlegen: Das Signal `bei_neuem_lauf` liest die Positivliste ebenfalls.
    monkeypatch.setattr(platz, "KENNUNGEN", None)

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        return {**bruecke.kern_rohdaten(dienst, k), "ursache": "Die Ursache."}

    with pytest.raises(KiWegeFehlen):
        bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik, spiegel_fabrik=None)
    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN and "KiWegeFehlen" in x.fehler
    assert zeile(a).schritt == "f-wege"


def test_uebergabe_erreicht_die_entscheidung(b: Besetzung, ohne_menge: None) -> None:
    """Das Ereignis erreicht die Entscheidung über einen KI-Lauf. `ereignis_an_kern` gibt den
    Programmfehler als Text zurück, statt ihn zu werfen: Die Runde läuft weiter (A448), das
    Ereignis bleibt offen und meldet nach N Versuchen eine Störung (A451, A1690)."""
    kopf = "a" * 40
    a = aufgabe(b, "pull-request", kopf_commit=kopf, pr_nr=7)
    lauf(b, a, "pull-request", LaufZustand.ERGEBNIS, LaufArt.PROGRAMM, ausgabe=voll("pull-request"))
    ereignis = EreignisReaktion(
        a.id, "pr_gemergt", {"merge_commit_sha": "c" * 40, "kopf": kopf, "pr_nr": 7}
    )
    ergebnis = uebergabe.ereignis_an_kern(ereignis)
    assert ergebnis is not None and ergebnis.startswith("KiWegeFehlen")
    assert zeile(a).schritt == "pull-request"
