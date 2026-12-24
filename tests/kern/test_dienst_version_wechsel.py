# SPDX-License-Identifier: EUPL-1.2
"""B1, A4k-1a: Wechseltabelle der Aufgabe (03 §2), `version` +1 je Ereignis (03 Z.245, A182) und
`PauseGrund` (02 Z.136, A180, A181)."""

import re
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Wirkung
from schwabencode_kern.zustand import (
    AufgabeZustand,
    LaufArt,
    LaufZustand,
    PauseGrund,
    Rolle,
    aufgabe_uebergang_erlaubt,
)
from tests.hilfen.spec_tabelle import Zeile, ohne_rueckstriche, zeilen
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"erkundung"})

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)

WECHSEL = zeilen("03-zustandsmaschine.md", "### Aufgabe")


def _neu(**kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="erkundung", issue_nr=5, **kw))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


@pytest.mark.parametrize("zeile", WECHSEL)
def test_wechseltabelle_der_aufgabe_gilt_in_jeder_wirkung(zeile: Zeile) -> None:
    """03 §2: je Zeile `von` jeder Zielzustand; erlaubt wird angewendet, sonst `Abgelehnt`."""
    von = AufgabeZustand(ohne_rueckstriche(zeile.zellen[0]))
    erlaubt = {AufgabeZustand(x) for x in re.findall(r"`([a-z]+)`", zeile.zellen[2])}
    for nach in AufgabeZustand:
        if nach is von:
            continue
        assert aufgabe_uebergang_erlaubt(von, nach) is (nach in erlaubt)
        d, sp, a = _neu(zustand=von)
        with sp.ereignis():
            if nach in erlaubt:
                d._anwenden(a.id, Wirkung(felder={"zustand": nach}))
            else:
                with pytest.raises(Abgelehnt, match="nicht erlaubt"):
                    d._anwenden(a.id, Wirkung(felder={"zustand": nach}))
        assert sp.aufgaben[a.id].zustand is (nach if nach in erlaubt else von)


def test_pause_grund_hat_genau_die_werte_aus_02() -> None:
    zeile = next(z for z in zeilen("02-datenmodell.md", "### Aufgabe") if "pause_grund" in z.name)
    werte = set(re.findall(r"`([a-z_]+)`", zeile.zellen[1])) | {""}  # „leer“ ist der Wert ""
    assert {p.value for p in PauseGrund} == werte


def test_pausieren_setzt_pause_grund_nutzer() -> None:
    d, sp, a = _neu()
    d.pausieren(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].pause_grund is PauseGrund.NUTZER


def test_abbrechen_schreibt_den_grund_in_den_hinweis_nicht_in_pause_grund() -> None:
    d, sp, a = _neu()
    d.abbrechen(LEITUNG, a.id, "überholt", nutzer="anna")
    assert sp.aufgaben[a.id].pause_grund == ""
    hinweise = [z for z in sp.outbox_zeilen(a.id) if z.daten.get("hinweis") == "abgebrochen"]
    assert [z.daten["grund"] for z in hinweise] == ["überholt"]


def test_ein_ereignis_erhoeht_version_genau_um_eins() -> None:
    """`fortsetzen` schreibt die Aufgabe zweimal, legt einen Lauf und einen Hinweis an: +1."""
    d, sp, a = _neu(zustand=AufgabeZustand.PAUSIERT, pause_grund=PauseGrund.NUTZER)
    d.fortsetzen(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].version == a.version + 1


def test_reiner_laufwechsel_erhoeht_version() -> None:
    d, sp, a = _neu()
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    vorher = sp.aufgaben[a.id].version
    lauf = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    assert sp.aufgaben[a.id].version == vorher + 1


def test_ereignis_ohne_wirkung_und_abgelehntes_ereignis_lassen_version_stehen() -> None:
    d, sp, a = _neu()
    lauf = sp.lauf_anlegen(
        Lauf(id=0, aufgabe_id=a.id, schritt="erkundung", art=LaufArt.KI, zustand=LaufZustand.LAEUFT)
    )
    assert not d.lauf_begonnen(a.id, lauf.id, BEGINN)  # nicht wartend: ohne Wirkung
    with pytest.raises(Abgelehnt):
        d.abbrechen(LEITUNG, a.id, " ", nutzer="anna")
    assert sp.aufgaben[a.id].version == a.version


def test_hinweise_zweier_ereignisse_tragen_verschiedene_versionen() -> None:
    d, sp, a = _neu()
    d.pausieren(ENTW, a.id, nutzer="anna")
    d.fortsetzen(ENTW, a.id, nutzer="anna")
    d.pausieren(ENTW, a.id, nutzer="anna")
    schluessel = [z.schluessel for z in sp.outbox_zeilen(a.id) if z.daten.get("hinweis")]
    assert len(schluessel) == len(set(schluessel)) == 3
