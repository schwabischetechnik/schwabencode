# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4h-2b (Annahme A92): `zweig` bei der Freigabe, `live_bereit` nur mit Liveumgebung,
`epic` mit 2 bis 12 Unteraufgaben in der Kette, `absicht` ohne stille Vorgabe."""

from typing import Any

import pytest

from schwabencode_kern.kette import Aufgabe, AusgabeFehlt, Kette, Lauf, Stand, wirkung
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll


def _lauf(schritt: str, lauf_art: LaufArt = LaufArt.MENSCH, /, **ausgabe: Any) -> Lauf:
    """`ausgabe` darf selbst ein Feld `art` haben (chat-entwurf), daher nur positional."""
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt=schritt,
        art=lauf_art,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe={**voll(schritt), **ausgabe},
    )


# --- F3: `zweig` (02 Z.148, 02 Z.156) ------------------------------------------------------


def test_plan_freigabe_setzt_den_zweig_aus_issue_nr_und_kurztitel() -> None:
    a = Aufgabe(id=1, schritt="plan-freigabe", issue_nr=7, titel="Größe der Äpfel: Über 40 Stück!")
    w = wirkung(a, _lauf("plan-freigabe"), Stand())
    assert w.felder["zweig"] == "schwabencode/7-groesse-der-aepfel-ueber-40-stueck"


def test_f_freigabe_setzt_den_zweig() -> None:
    a = Aufgabe(
        id=1, kette=Kette.FEHLER, schritt="f-freigabe", issue_nr=12, titel="Absturz beim Speichern"
    )
    ausgabe = {"entscheidung": "freigeben", "weg": "minimal", "grund": None, "plan": None}
    s = Stand(fixplaene={"minimal": {"schritte": []}})
    w = wirkung(a, _lauf("f-freigabe", **ausgabe), s)
    assert w.felder["zweig"] == "schwabencode/12-absturz-beim-speichern"


def test_kurztitel_hoechstens_40_zeichen() -> None:
    a = Aufgabe(id=1, schritt="plan-freigabe", issue_nr=3, titel="a" * 100)
    w = wirkung(a, _lauf("plan-freigabe"), Stand())
    assert w.felder["zweig"] == "schwabencode/3-" + "a" * 40


def test_ohne_titel_bleibt_nur_die_issue_nr() -> None:
    a = Aufgabe(id=1, schritt="plan-freigabe", issue_nr=3)
    w = wirkung(a, _lauf("plan-freigabe"), Stand())
    assert w.felder["zweig"] == "schwabencode/3"


def test_chat_entwurf_merkt_sich_den_titel() -> None:
    entwurf = {
        "art": "aufgabe",
        "titel": "Suche beschleunigen",
        "beschreibung": "x",
        "unteraufgaben": [],
        "offene_punkte": [],
    }
    w = wirkung(
        Aufgabe(id=1, schritt="chat"), _lauf("chat:entwurf", LaufArt.KI, **entwurf), Stand()
    )
    assert w.felder["titel"] == "Suche beschleunigen"


# --- A6: `live_bereit` nur mit Liveumgebung (09 Z.139) ---------------------------------------


def _int_fertig(hat_live: bool) -> Any:
    a = Aufgabe(id=1, schritt="deploy-integration", issue_nr=5)
    return wirkung(a, _lauf("deploy-integration", LaufArt.PROGRAMM), Stand(hat_live=hat_live))


def test_live_bereit_mit_liveumgebung() -> None:
    w = _int_fertig(True)
    assert [(b.art, b.rolle) for b in w.benachrichtigungen] == [("live_bereit", Rolle.LEITUNG)]


def test_keine_meldung_live_bereit_ohne_liveumgebung() -> None:
    w = _int_fertig(False)
    assert w.felder["schritt"] == "deploy-live"
    assert [b.art for b in w.benachrichtigungen] == []
    assert [(n.schritt, n.art) for n in w.neue_laeufe] == [("deploy-live", LaufArt.UEBERSPRUNGEN)]


# --- epic: 2 bis 12 Unteraufgaben (05 Z.339) --------------------------------------------------


def _epic(anzahl: int) -> dict[str, Any]:
    return {
        "art": "epic",
        "titel": "Suche",
        "beschreibung": "Epic",
        "unteraufgaben": [{"titel": f"T{i}", "beschreibung": "b"} for i in range(anzahl)],
        "offene_punkte": [],
    }


@pytest.mark.parametrize("anzahl", [0, 1])
def test_epic_mit_zu_wenigen_unteraufgaben_endet_mit_dem_benannten_fehler(anzahl: int) -> None:
    with pytest.raises(AusgabeFehlt) as e:
        wirkung(
            Aufgabe(id=1, schritt="chat"),
            _lauf("chat:entwurf", LaufArt.KI, **_epic(anzahl)),
            Stand(),
        )
    assert e.value.schritt == "chat-entwurf" and e.value.feld == "unteraufgaben"


@pytest.mark.parametrize("anzahl", [2, 12])
def test_epic_mit_zwei_bis_zwoelf_wird_angenommen(anzahl: int) -> None:
    w = wirkung(
        Aufgabe(id=1, schritt="chat"), _lauf("chat:entwurf", LaufArt.KI, **_epic(anzahl)), Stand()
    )
    assert len(w.neue_aufgaben) == anzahl - 1


# --- N1: `absicht` hat keine stille Vorgabe ---------------------------------------------------


def test_f_ursache_ohne_absicht_ist_ein_benannter_fehler() -> None:
    a = Aufgabe(id=1, kette=Kette.FEHLER, schritt="f-ursache", issue_nr=5)
    with pytest.raises(AusgabeFehlt) as e:
        wirkung(a, _lauf("f-ursache", LaufArt.KI), Stand())
    assert e.value.schritt == "f-ursache" and e.value.feld == "absicht"
