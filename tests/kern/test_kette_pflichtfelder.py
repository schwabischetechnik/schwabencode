"""T-002 / G-001:AC-07 (A4h-1): Die Kette liest Pflichtfelder der Ausgabe streng.

Fundstellen: schritte/<schritt>/schema.json (`required`), 05 §10.0 (chat-entwurf), §10.1 (triage),
§10.6 (plankorrektur: Ausgabe `{plan, aenderungen}`), docs/annahmen.md A89. Fehlt ein Pflichtfeld,
endet `wirkung` mit `AusgabeFehlt`, die Feld und Schritt nennt, nicht mit einem erfundenen Wert.
"""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, AusgabeFehlt, Lauf, Stand, wirkung
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher


def _lauf(schritt: str, ausgabe: dict[str, Any]) -> Lauf:
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt=schritt,
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=ausgabe,
    )


def _aufgabe(schritt: str) -> Aufgabe:
    return Aufgabe(id=1, schritt=schritt, issue_nr=5)


def _ohne(ausgabe: dict[str, Any], feld: str) -> dict[str, Any]:
    return {k: v for k, v in ausgabe.items() if k != feld}


def _epic() -> dict[str, Any]:
    teil = {"titel": "T", "beschreibung": "B"}
    return voll("chat", art="epic", unteraufgaben=[teil, teil])


@pytest.mark.parametrize("feld", ["klasse", "sperrliste"])
def test_triage_ohne_pflichtfeld_nennt_feld_und_schritt(feld: str) -> None:
    ausgabe = _ohne(voll("triage"), feld)
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("triage"), _lauf("triage", ausgabe), Stand())
    assert (fehler.value.schritt, fehler.value.feld) == ("triage", feld)
    assert feld in str(fehler.value) and "triage" in str(fehler.value)


def test_triage_mit_sperrliste_die_keine_liste_ist_nennt_das_feld() -> None:
    ausgabe = {**voll("triage"), "sperrliste": "auth"}
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("triage"), _lauf("triage", ausgabe), Stand())
    assert (fehler.value.schritt, fehler.value.feld) == ("triage", "sperrliste")


def test_plankorrektur_ohne_plan_nennt_feld_und_schritt() -> None:
    ausgabe = _ohne(voll("plankorrektur"), "plan")
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("plankorrektur"), _lauf("plankorrektur", ausgabe), Stand())
    assert (fehler.value.schritt, fehler.value.feld) == ("plankorrektur", "plan")


def test_plankorrektur_nimmt_das_feld_plan_nicht_die_ganze_ausgabe() -> None:
    """05 §10.6: Die Ausgabe ist `{plan, aenderungen}`, der Plan ist nur `plan`."""
    ausgabe = voll("plankorrektur")
    w = wirkung(_aufgabe("plankorrektur"), _lauf("plankorrektur", ausgabe), Stand())
    assert w.felder["plan_entwurf"] == ausgabe["plan"]


@pytest.mark.parametrize("feld", ["art", "titel", "beschreibung", "unteraufgaben"])
def test_chat_entwurf_ohne_pflichtfeld_nennt_feld_und_schritt(feld: str) -> None:
    ausgabe = _ohne(voll("chat"), feld)
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("chat"), _lauf("chat:entwurf", ausgabe), Stand())
    assert (fehler.value.schritt, fehler.value.feld) == ("chat-entwurf", feld)


@pytest.mark.parametrize("feld", ["titel", "beschreibung"])
def test_chat_entwurf_unteraufgabe_ohne_pflichtfeld_nennt_das_feld(feld: str) -> None:
    ausgabe = _epic()
    ausgabe["unteraufgaben"] = [
        ausgabe["unteraufgaben"][0],
        _ohne(ausgabe["unteraufgaben"][1], feld),
    ]
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("chat"), _lauf("chat:entwurf", ausgabe), Stand())
    assert (fehler.value.schritt, fehler.value.feld) == ("chat-entwurf", f"unteraufgaben.{feld}")


def test_uebersprungene_triage_ohne_ausgabe_endet_mit_benanntem_fehler() -> None:
    """03 §7: `triage` wird von niemandem übersprungen, der Pfad ist unerreichbar. Kommt doch ein
    solcher Lauf an, gibt es keinen Rückfall, sondern den benannten Fehler (A89)."""
    lauf = Lauf(
        id=9,
        aufgabe_id=1,
        schritt="triage",
        art=LaufArt.UEBERSPRUNGEN,
        zustand=LaufZustand.ANGENOMMEN,
    )
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(_aufgabe("triage"), lauf, Stand(werkzeug_treffer=("deploy",)))
    assert (fehler.value.schritt, fehler.value.feld) == ("triage", "klasse")


@pytest.mark.parametrize("rolle", list(Rolle))
def test_dienst_lehnt_ueberspringen_der_triage_fuer_jede_rolle_ab(rolle: Rolle) -> None:
    """03 §7, Zeile „triage“: niemand. Die Grenze, die die Kette unerreichbar macht."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="triage", issue_nr=5))
    with pytest.raises(Abgelehnt):
        Dienst(sp).ueberspringen(Akteur(rolle), a.id, "Eilt", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "triage"


def test_umsetzung_ohne_commit_endet_mit_benanntem_fehler() -> None:
    """05 §10.8: Jeder Lauf `umsetzung` hat einen `commit` (bei „keine Änderung nötig“ der
    unveränderte Kopf). Der alte Kopf der Aufgabe wird nicht stillschweigend weitergetragen."""
    a = Aufgabe(id=1, schritt="umsetzung", issue_nr=5, kopf_commit="a" * 40)
    with pytest.raises(AusgabeFehlt) as fehler:
        wirkung(a, _lauf("umsetzung:1", voll("umsetzung")), Stand(planschritte=1))
    assert (fehler.value.schritt, fehler.value.feld) == ("umsetzung", "commit")


def test_umsetzung_mit_commit_setzt_den_kopf() -> None:
    a = Aufgabe(id=1, schritt="umsetzung", issue_nr=5, kopf_commit="a" * 40)
    lauf = Lauf(
        id=9,
        aufgabe_id=1,
        schritt="umsetzung:1",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=voll("umsetzung", commit="b" * 40),
    )
    w = wirkung(a, lauf, Stand(planschritte=1))
    assert w.felder["kopf_commit"] == "b" * 40


def test_chat_entwurf_vollstaendig_legt_aus_n_unteraufgaben_n_aufgaben_an() -> None:
    w = wirkung(_aufgabe("chat"), _lauf("chat:entwurf", _epic()), Stand())
    assert len(w.neue_aufgaben) == 1
