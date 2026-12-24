# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4g-2 (G-001:AC-07, Annahme A88): Ausgaben des Kerns bleiben schemagültig.

`pr_gemergt` ändert die Ausgabe des PR-Laufs nicht (A1007). Die Nummer aus dem Abgleich (04 Z.195)
muss die der Aufgabe sein, und die steht im Ergebnis des Laufs. `befund_entscheiden`
prüft die ergänzte Ausgabe. Ein Fehlschlag ändert nichts (R9)."""

from dataclasses import replace
from typing import Any

import pytest

from schwabencode_kern import dienst
from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import MemSpeicher

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.PROGRAMM,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def _beim_pull_request(ausgabe: dict[str, Any]) -> tuple[MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="pull-request", issue_nr=5, kopf_commit=KOPF))
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ANGENOMMEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, ausgabe=ausgabe)
    return sp, a


def _pr_lauf(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    return next(x for x in sp.laeufe(a.id) if x.schritt == "pull-request")


def _merge_abgelehnt(sp: MemSpeicher, a: Aufgabe, pr_nr: int | None, text: str) -> None:
    """A1007 (VERMERK A88 (3)): Ohne `Aufgabe.pr_nr` oder mit anderer Nummer wird der Merge
    abgelehnt, die Ausgabe des Laufs bleibt, wie sie ist (R9)."""
    vorher = _pr_lauf(sp, a)
    with pytest.raises(Abgelehnt, match=text):
        Dienst(sp).pr_gemergt(a.id, MERGE, pr_nr, kopf=sp.aufgaben[a.id].kopf_commit)
    assert sp.aufgaben[a.id] == a
    assert _pr_lauf(sp, a) == vorher


def test_pr_nr_nur_im_lauf() -> None:
    """A1007: Die Aufgabe trägt keine Nummer, das Ereignis die des Laufs. `None` an der Aufgabe
    passt zu nichts (bis c31bcb8: angenommen)."""
    sp, a = _beim_pull_request(voll("pull-request", pr_nr=7))
    _merge_abgelehnt(sp, a, 7, "anderen Pull-Request")


def test_pr_nr_an_aufgabe_und_lauf_ist_regulaer() -> None:
    """Gegenprobe zu `test_pr_nr_nur_im_lauf`: Mit der Nummer an der Aufgabe wird angenommen,
    die Ausgabe trägt sie weiter."""
    sp, a = _beim_pull_request(voll("pull-request", pr_nr=7))
    sp.aufgaben[a.id] = replace(a, pr_nr=7)
    Dienst(sp).pr_gemergt(a.id, MERGE, 7, kopf=KOPF)
    assert _pr_lauf(sp, a).zustand is LaufZustand.ANGENOMMEN
    assert _pr_lauf(sp, a).ausgabe["pr_nr"] == 7
    assert sp.aufgaben[a.id].schritt == "deploy-integration"


def test_pr_nr_nur_als_parameter() -> None:
    """A1007: Ohne Nummer an Aufgabe und Lauf macht die Nummer des Ereignisses den Merge nicht
    regulär (Codex c31bcb8 8; bis c31bcb8: angenommen mit `pr_nr` 4)."""
    ohne = {k: v for k, v in voll("pull-request").items() if k != "pr_nr"}
    sp, a = _beim_pull_request(ohne)
    _merge_abgelehnt(sp, a, 4, "anderen Pull-Request")


def test_pr_nr_verschieden_wird_abgelehnt() -> None:
    """A1007 (Leitstand 15.12., Option A): Eine abweichende Nummer wird abgelehnt, nicht pausiert
    (bis c31bcb8: Pause nach A1003). Aufgabe und Lauf tragen 7, das Ereignis 8: Die Ablehnung
    kommt aus dem Vergleich, nicht aus der leeren Nummer (Kalt-Diff-Review W1)."""
    sp, a = _beim_pull_request(voll("pull-request", pr_nr=7))
    a = replace(a, pr_nr=7)
    sp.aufgaben[a.id] = a
    _merge_abgelehnt(sp, a, 8, "anderen Pull-Request")


def test_mutant_ohne_nummernvergleich_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """W1: `_nummer_gebunden` ohne den Vergleich, der None-Zweig bleibt. Dann wird der Merge von 8
    bei Aufgabe 7 angenommen (DID NOT RAISE); ohne Nummer an der Aufgabe bleibt er abgelehnt."""
    monkeypatch.setattr(dienst, "_nummer_gebunden", lambda a, pr_nr: a.pr_nr is not None)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_pr_nr_verschieden_wird_abgelehnt()
    test_pr_nr_nur_im_lauf()


@pytest.mark.parametrize("im_lauf", [True, False], ids=["nur_im_lauf", "beidseitig"])
def test_pr_nr_fehlt_im_ereignis_wird_abgelehnt(im_lauf: bool) -> None:
    """A1007, BV-Antwort 1: Ein Merge ohne Nummer ist nicht zuordenbar und wird mit eigenem Text
    abgelehnt (bis c31bcb8: Pause nach A1005)."""
    ausgabe = voll("pull-request", pr_nr=7)
    if not im_lauf:
        ausgabe = {k: v for k, v in ausgabe.items() if k != "pr_nr"}
    sp, a = _beim_pull_request(ausgabe)
    _merge_abgelehnt(sp, a, None, "keine PR-Nummer")


def test_stand_liest_vorhandenen_lauf_per_index_und_ohne_lauf_die_vorgabe() -> None:
    # Lauf vorhanden, Pflichtfeld fehlt: Fehler, nichts geschrieben (fail-closed).
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="pruefungen", issue_nr=5, pruef_runde=3, kopf_commit=KOPF)
    )
    _lauf(sp, a, "pruefungen", LaufZustand.ZURUECKGEWIESEN, commit=KOPF, ausgabe={})
    vorher = (sp.aufgaben[a.id], sp.laeufe(a.id), sp.outbox_zeilen(a.id))
    with pytest.raises(KeyError):
        Dienst(sp).rundengrenze_entscheiden(LEITUNG, a.id, "hand", nutzer="anna")
    assert (sp.aufgaben[a.id], sp.laeufe(a.id), sp.outbox_zeilen(a.id)) == vorher
    # Kein Lauf: die Vorgabe gilt, der Dienst rechnet weiter.
    sp2 = MemSpeicher()
    b = sp2.aufgabe_neu(Aufgabe(id=0, schritt="audit", issue_nr=5, pruef_runde=2))
    Dienst(sp2).pausieren(LEITUNG, b.id, nutzer="anna")
    assert sp2.aufgaben[b.id].zustand.value == "pausiert"


def test_befund_entscheiden_liest_die_saetze_nicht_die_ausgabe() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="befunde", issue_nr=5, durchgang=1))
    _lauf(
        sp,
        a,
        "befunde",
        LaufZustand.ANGENOMMEN,
        ausgabe={"belegt": 0},  # `offen` fehlt: die Ausgabe wird nicht gelesen, nur die Sätze
    )
    vorher = (sp.aufgaben[a.id], sp.laeufe(a.id))
    with pytest.raises(Abgelehnt, match="Unbekannter Fingerabdruck"):  # keine Sätze: nichts offen
        Dienst(sp).befund_entscheiden(LEITUNG, a.id, "0" * 16, Wahl.GEWOLLT, "g", "u")
    assert (sp.aufgaben[a.id], sp.laeufe(a.id)) == vorher
