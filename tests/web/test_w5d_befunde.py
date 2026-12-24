# SPDX-License-Identifier: EUPL-1.2
"""Seite „Befunde“ (09 §4, 03 §6, Maske 16-befunde; W5d): Tabelle mit Filter für alle ab L, die
Auswahl je offenem Fall für E+ über `Dienst.befund_entscheiden`. Rechte, CSRF, veraltete Version."""

from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from schwabencode_kern.befund import BefundSatz
from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.ansichten import offene_befundfaelle
from schwabencode_web.aufgaben.befunde import ist_offen
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import (
    aufgabe,
    bereit,
    lauf,
    lauf_zeile,
    ohne_csrf,
    senden,
    text,
    version,
    zeile,
)
from tests.web.test_w5d_verweise import befunde_lage

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _adresse(b: Besetzung, a: Any, frage: str = "") -> str:
    return f"/p/{b.projekt.kurz}/a/{a.id}/befunde/{frage}"


def _befund(a: Any, x: Any, fingerabdruck: str, **kw: Any) -> m.Befund:
    werte: dict[str, Any] = {
        "runde": 1,
        "quelle": "audit:logik",
        "art": "logik",
        "schwere": "warnung",
        "titel": "Projektfilter fehlt",
        "stelle": "Liste der Einträge",
        "folge": "Ein fremdes Projekt könnte erscheinen.",
        "vorschlag": "Nach sichtbarem Projekt filtern.",
        "status": "belegt",
    } | kw
    return m.Befund.objects.create(
        aufgabe=zeile(a), lauf=lauf_zeile(x), fingerabdruck=fingerabdruck, **werte
    )


def _entscheiden(b: Besetzung, a: Any, wer: str = "entwickler", **daten: Any) -> Any:
    werte = {"fingerabdruck": "fa-offen", "wahl": "beheben", "grund": ""} | daten
    werte.setdefault("erwartete_version", version(a))
    return senden(b, wer, _adresse(b, a), werte)


def _status(a: Any, fingerabdruck: str = "fa-offen") -> str:
    return str(m.Befund.objects.get(aufgabe_id=a.id, fingerabdruck=fingerabdruck).status)


def test_leser_sieht_tabelle_ohne_auswahl(b: Besetzung) -> None:
    a = befunde_lage(b)
    antwort = angemeldet(b.nutzer("leser")).get(_adresse(b, a))
    assert antwort.status_code == 200
    inhalt = text(antwort)
    assert "Zähler enthält erledigte Einträge" in inhalt
    assert "Die Zahl ist höher als die Liste." in inhalt
    assert 'name="wahl"' not in inhalt


def test_entwickler_sieht_auswahl_je_offenem_fall(b: Besetzung) -> None:
    a = befunde_lage(b)
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="befunde")
    _befund(a, x, "fa-belegt")
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a)))
    assert inhalt.count('name="wahl"') == 1
    assert 'value="fa-offen"' in inhalt and 'value="fa-belegt"' not in inhalt
    assert "csrfmiddlewaretoken" in inhalt and 'name="erwartete_version"' in inhalt
    assert 'name="grund"' in inhalt


def test_keine_auswahl_ohne_angenommenen_befunde_lauf(b: Besetzung) -> None:
    a = befunde_lage(b, angenommen=False)
    inhalt = text(angemeldet(b.nutzer("admin")).get(_adresse(b, a)))
    assert "Zähler enthält erledigte Einträge" in inhalt and 'name="wahl"' not in inhalt


def test_fremder_bekommt_404(b: Besetzung) -> None:
    a = befunde_lage(b)
    assert angemeldet(b.nutzer("fremder")).get(_adresse(b, a)).status_code == 404
    assert _entscheiden(b, a, "fremder").status_code == 404
    assert _status(a) == "unentschieden"


def test_filter(b: Besetzung) -> None:
    a = befunde_lage(b)
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="befunde")
    _befund(a, x, "fa-kritisch", schwere="kritisch", titel="Kritischer Verdacht", runde=0)
    client = angemeldet(b.nutzer("leser"))
    offen = text(client.get(_adresse(b, a, "?status=offen")))
    assert "Zähler enthält erledigte Einträge" in offen and "Kritischer Verdacht" not in offen
    kritisch = text(client.get(_adresse(b, a, "?schwere=kritisch")))
    assert "Kritischer Verdacht" in kritisch and "Zähler enthält" not in kritisch
    runde = text(client.get(_adresse(b, a, "?runde=1")))
    assert "Zähler enthält" in runde and "Kritischer Verdacht" not in runde
    quelle = text(client.get(_adresse(b, a, "?quelle=audit")))
    assert "Kritischer Verdacht" in quelle and "Zähler enthält" not in quelle
    falsch = client.get(_adresse(b, a, "?status=quatsch"))
    assert falsch.status_code == 200 and "Zähler enthält" in text(falsch)


@pytest.mark.parametrize("schwere", [s.value for s in m.Schwere])
@pytest.mark.parametrize("status", [s.value for s in m.BefundStatus])
def test_offener_fall_gleich_der_kern_regel(status: str, schwere: str) -> None:
    """03 §6 Z.173 über alle Status×Schwere: offen sind `unentschieden` und `vermutet` mit
    `kritisch`."""
    zeile = m.Befund(
        aufgabe_id=1, fingerabdruck="fa", runde=1, quelle="audit:logik", art="logik",
        schwere=schwere, titel="t", stelle="s", folge="f", vorschlag="v", status=status,
    )  # fmt: skip
    erwartet = status == "unentschieden" or (status == "vermutet" and schwere == "kritisch")
    assert ist_offen(zeile) is erwartet
    assert speicher.befund_satz(zeile, ()).offen is erwartet


def test_offener_fall_kommt_aus_dem_kern(monkeypatch: pytest.MonkeyPatch) -> None:
    """Das Web hat keine eigene Regel: Es fragt `BefundSatz.offen` (Gegenprobe über einen
    Ersatz)."""
    zeile = m.Befund(
        aufgabe_id=1, fingerabdruck="fa", runde=1, quelle="audit:logik", art="logik",
        schwere="warnung", titel="t", stelle="s", folge="f", vorschlag="v", status="belegt",
    )  # fmt: skip
    assert ist_offen(zeile) is False
    monkeypatch.setattr(BefundSatz, "offen", property(lambda s: True))
    assert ist_offen(zeile) is True


def test_offene_faelle_ohne_abfrage_je_befund(b: Besetzung) -> None:
    """`ist_offen` liest `entschieden_von`: Die Zahl der Abfragen hängt nicht an der Zahl der
    entschiedenen Befunde (kein N+1)."""
    a = befunde_lage(b)
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="befunde")
    von = b.nutzer("entwickler")
    zeile_a = m.Aufgabe.objects.get(pk=a.id)

    def abfragen() -> int:
        with CaptureQueriesContext(connection) as erfasst:
            offene_befundfaelle(b.projekt, zeile_a)
        return len(erfasst)

    _befund(a, x, "fa-e1", status="unentschieden", entschieden_von=von)
    eine = abfragen()
    for nr in range(2, 5):
        _befund(a, x, f"fa-e{nr}", status="unentschieden", entschieden_von=von)
    assert len(offene_befundfaelle(b.projekt, zeile_a)) == 5
    assert abfragen() == eine


def test_vermutet_kritisch_ist_offener_fall(b: Besetzung) -> None:
    """03 §6: `vermutet` mit Schwere `kritisch` ist offen, `vermutet` mit `warnung` nicht."""
    a = befunde_lage(b)
    m.Befund.objects.filter(aufgabe_id=a.id, fingerabdruck="fa-offen").update(status="belegt")
    x = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="befunde")
    _befund(a, x, "fa-vk", status="vermutet", schwere="kritisch", titel="Kritischer Verdacht")
    _befund(a, x, "fa-vw", status="vermutet", titel="Leichter Verdacht")
    client = angemeldet(b.nutzer("entwickler"))
    inhalt = text(client.get(_adresse(b, a)))
    assert inhalt.count('name="wahl"') == 1 and 'value="fa-vk"' in inhalt
    assert 'value="fa-vw"' not in inhalt and 'value="fa-offen"' not in inhalt
    offen = text(client.get(_adresse(b, a, "?status=offen")))
    assert "Kritischer Verdacht" in offen and "Leichter Verdacht" not in offen
    assert "Zähler enthält erledigte Einträge" not in offen


def test_linsen_aus_der_ausgabe_des_befunde_laufs(b: Besetzung) -> None:
    a = aufgabe(b, "befunde", durchgang=1)
    ausgabe = {
        "befunde": [
            {
                "fingerabdruck": "fa-l",
                "status": "unentschieden",
                "linsen": [{"linse": "ausfuehrung", "urteil": "tritt_ein", "beleg": None}],
                "beleg": None,
            }
        ],
        "belegt": 0,
        "offen": 1,
    }
    x = lauf(
        b, a, "befunde", LaufZustand.ANGENOMMEN, art=LaufArt.PROGRAMM, runde=1, ausgabe=ausgabe
    )
    _befund(a, x, "fa-l", status="unentschieden")
    inhalt = text(angemeldet(b.nutzer("leser")).get(_adresse(b, a)))
    assert "ausfuehrung: tritt_ein" in inhalt


def test_beheben_setzt_belegt(b: Besetzung) -> None:
    a = befunde_lage(b)
    antwort = _entscheiden(b, a)
    assert antwort.status_code == 302
    assert antwort["Location"] == _adresse(b, a)
    assert _status(a) == "belegt"
    befund = m.Befund.objects.get(aufgabe_id=a.id, fingerabdruck="fa-offen")
    assert befund.entschieden_von == b.nutzer("entwickler")


def test_gewollt_ohne_grund_ist_fehler(b: Besetzung) -> None:
    a = befunde_lage(b)
    antwort = _entscheiden(b, a, wahl="gewollt", grund="  ")
    assert antwort.status_code == 400
    assert _status(a) == "unentschieden"


def test_gewollt_mit_grund(b: Besetzung) -> None:
    a = befunde_lage(b)
    assert _entscheiden(b, a, wahl="gewollt", grund="So gewollt, siehe 09").status_code == 302
    befund = m.Befund.objects.get(aufgabe_id=a.id, fingerabdruck="fa-offen")
    assert befund.status == "gewollt" and befund.status_grund == "So gewollt, siehe 09"


def test_leser_darf_nicht_entscheiden(b: Besetzung) -> None:
    a = befunde_lage(b)
    assert _entscheiden(b, a, "leser").status_code == 403
    assert _status(a) == "unentschieden"


def test_veraltete_version_ist_konflikt(b: Besetzung) -> None:
    a = befunde_lage(b)
    antwort = _entscheiden(b, a, erwartete_version=version(a) - 1)
    assert antwort.status_code == 400
    assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert _status(a) == "unentschieden"


def test_ohne_csrf_abgelehnt(b: Besetzung) -> None:
    a = befunde_lage(b)
    daten = {"fingerabdruck": "fa-offen", "wahl": "beheben", "erwartete_version": version(a)}
    antwort = ohne_csrf(b, "entwickler").post(_adresse(b, a), daten)
    assert antwort.status_code == 403
    assert _status(a) == "unentschieden"
