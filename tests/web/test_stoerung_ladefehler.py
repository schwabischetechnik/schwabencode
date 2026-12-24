# SPDX-License-Identifier: EUPL-1.2
import pytest

from schwabencode_kern.dienst import ProjektLadefehler
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.laeufe import bruecke, platz
from schwabencode_web.uebersicht import neue_aufgabe
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.ausgabe import voll
from tests.hilfen.spiegel import Ursprung
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, lauf_zeile, senden, text, version

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]
TRIAGE = ".schwabencode/schritte/triage/schritt.toml"
PROJEKT = ".schwabencode/projekt.toml"


def test_bruecke(monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung) -> None:
    planspiegel.commit(TRIAGE, "blind = []")
    b = bereit(monkeypatch, hauptzweig="main")
    # Die Definition ist kaputt, ihre Herkunft nicht zu berechnen: der Test setzt sie selbst leer.
    x = lauf(
        b,
        aufgabe(b, "triage"),
        "triage",
        LaufZustand.WARTEND,
        modellprofil="klein",
        definition_hash="",
        definition_quelle="",
    )
    bruecke.lauf_starten_und_ausfuehren(x.id)
    assert lauf_zeile(x).zustand == LaufZustand.FEHLGESCHLAGEN
    assert TRIAGE in Benachrichtigung.objects.get(ereignis="stoerung", projekt=b.projekt).text


def test_planentwurf(monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung) -> None:
    planspiegel.commit(PROJEKT, "[befehle")
    b = bereit(monkeypatch, hauptzweig="main")
    a = aufgabe(b, "planentwurf")
    vorher = version(a)
    daten = sf.formdaten(sf.formschema_fuer("planentwurf"), voll("planentwurf"))
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/planentwurf/hand/"
    antwort = senden(b, "entwickler", url, {**daten, "erwartete_version": str(vorher)})
    assert antwort.status_code == 409
    assert version(a) == vorher
    assert PROJEKT in Benachrichtigung.objects.get(ereignis="stoerung", projekt=b.projekt).text


def test_neue_aufgabe_behaelt_die_stoerung_trotz_rollback(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    """B9: `neu` legt Aufgabe und erste Nachricht in einem atomic an. Scheitert die Nachricht
    am Ladefehler, rollt der Block alles zurück, auch die vom Dienst darin geschriebene Störung.
    Sie entsteht darum nach dem Block: genau eine bleibt, die Aufgabe nicht. `chat:nachricht`
    hat bis B4b keinen KI-Weg, darum schaltet der Test ihn ein (platz.KENNUNGEN, A800)."""
    monkeypatch.setattr(platz, "KENNUNGEN", platz.KENNUNGEN | {"chat:nachricht"})
    planspiegel.commit(".schwabencode/schritte/chat-nachricht/schritt.toml", "blind = []")
    b = bereit(monkeypatch, hauptzweig="main")
    url = f"/p/{b.projekt.kurz}/neu/"
    antwort = senden(b, "entwickler", url, {"nachricht": "Hallo"})
    assert antwort.status_code == 400
    assert not Aufgabe.objects.filter(projekt=b.projekt).exists()
    meldung = Benachrichtigung.objects.get(ereignis="stoerung", projekt=b.projekt)
    assert "chat-nachricht/schritt.toml" in meldung.text


def test_neue_aufgabe_ohne_melder_bleibt_die_ablehnung(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    """Wirft der Melder nach dem Block, bleibt es bei der 400 der Ablehnung (kein 500). Der Text der
    Ausnahme geht nicht in die Antwort."""

    def kaputt(projekt: object, text: str) -> None:
        raise RuntimeError("text-aus-dem-melder")

    monkeypatch.setattr(platz, "KENNUNGEN", platz.KENNUNGEN | {"chat:nachricht"})
    monkeypatch.setattr(neue_aufgabe.forgejo_dienste, "ladefehler_melden", kaputt)
    planspiegel.commit(".schwabencode/schritte/chat-nachricht/schritt.toml", "blind = []")
    b = bereit(monkeypatch, hauptzweig="main")
    antwort = senden(b, "entwickler", f"/p/{b.projekt.kurz}/neu/", {"nachricht": "Hallo"})
    assert antwort.status_code == 400
    assert "chat-nachricht/schritt.toml" in text(antwort)
    assert "text-aus-dem-melder" not in text(antwort)
    assert not Aufgabe.objects.filter(projekt=b.projekt).exists()


def test_projekt_admins(monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung) -> None:
    planspiegel.commit(TRIAGE, "blind = []")
    b = bereit(monkeypatch, hauptzweig="main")
    for _ in range(2):
        with pytest.raises(ProjektLadefehler):
            dienst_fuer(b.projekt).definition("triage")
    meldung = Benachrichtigung.objects.get(ereignis="stoerung")
    assert meldung.projekt == b.projekt and meldung.nutzer == b.nutzer("admin")
    assert TRIAGE in meldung.text and "forgejo" not in meldung.text.lower()
