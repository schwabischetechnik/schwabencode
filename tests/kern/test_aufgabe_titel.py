# SPDX-License-Identifier: EUPL-1.2
"""Titel, Beschreibung und Epic jeder Aufgabe, gleich wie sie entsteht (Kernplan A4r-3).

Fundstellen: 02 Aufgabe `titel`, `beschreibung`, `epic`; 05 §10.0 (Entwurf und Epic); 03 Z.176
(Folgeaufgabe). Annahmen A273 bis A275."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst, aufgabentext
from schwabencode_kern.kette import Aufgabe, Lauf, Stand, Wirkung, wirkung
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-sammeln", "triage"})

LEITUNG = Akteur(Rolle.LEITUNG)


def _entwurf(art: str = "aufgabe", unter: int = 0) -> dict[str, Any]:
    return {
        "art": art,
        "titel": "Suche überarbeiten",
        "beschreibung": "Kopftext",
        "unteraufgaben": [
            {"titel": f"Teil {i}", "beschreibung": f"Text {i}"} for i in range(1, unter + 1)
        ],
        "offene_punkte": [],
    }


def _angenommen(ausgabe: dict[str, Any]) -> Lauf:
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt="chat:entwurf",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=ausgabe,
    )


def test_aufgabe_aus_issue_traegt_titel_und_beschreibung() -> None:
    d = Dienst(MemSpeicher(), ki_wege=KI_WEGE)
    a = d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Suche ist langsam", "Seit gestern.")
    assert (a.titel, a.beschreibung) == ("Suche ist langsam", "Seit gestern.")


@pytest.mark.parametrize("titel", ["", "   "])
def test_aufgabe_aus_issue_ohne_titel_wird_abgelehnt(titel: str) -> None:
    sp = MemSpeicher()
    with pytest.raises(Abgelehnt, match="Titel"):
        Dienst(sp, ki_wege=KI_WEGE).aufgabe_aus_issue(LEITUNG, 7, "anna", titel, "x")
    assert sp.aufgaben == {}


def test_fehleraufgabe_traegt_titel_und_beschreibung_an_aufgabe_und_issue() -> None:
    sp = MemSpeicher()
    a = Dienst(sp, ki_wege=KI_WEGE).fehler_melden(
        LEITUNG, "anna", "Absturz beim Speichern", "Schritte: …"
    )
    assert (a.titel, a.beschreibung, a.kette) == (
        "Absturz beim Speichern",
        "Schritte: …",
        Kette.FEHLER,
    )
    (issue,) = [o for o in sp.outbox_zeilen(a.id) if o.aktion == "issue_anlegen"]
    assert issue.daten == {"titel": "Absturz beim Speichern", "beschreibung": "Schritte: …"}


def test_fehler_melden_ohne_titel_wird_abgelehnt() -> None:
    with pytest.raises(Abgelehnt, match="Titel"):
        Dienst(MemSpeicher(), ki_wege=KI_WEGE).fehler_melden(LEITUNG, "anna", " ", "x")


def test_entwurf_setzt_titel_und_beschreibung_der_chat_aufgabe() -> None:
    w = wirkung(Aufgabe(id=1, schritt="chat"), _angenommen(_entwurf()), Stand(laeufe=()))
    assert w.felder["titel"] == "Suche überarbeiten"
    assert w.felder["beschreibung"] == "Kopftext"
    assert "epic" not in w.felder


def test_epic_kennung_an_der_ersten_und_den_weiteren_unteraufgaben() -> None:
    w = wirkung(Aufgabe(id=1, schritt="chat"), _angenommen(_entwurf("epic", 3)), Stand(laeufe=()))
    # Die Aufgabe selbst wird zur ersten Unteraufgabe und gehört zum Epic `epic:1`.
    assert (w.felder["titel"], w.felder["beschreibung"], w.felder["epic"]) == (
        "Teil 1",
        "Text 1",
        1,
    )
    assert [(n.titel, n.beschreibung, n.epic) for n in w.neue_aufgaben] == [
        ("Teil 2", "Text 2", 1),
        ("Teil 3", "Text 3", 1),
    ]


def test_aufgabe_aus_epic_traegt_titel_beschreibung_und_epic() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    mutter = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", angelegt_von="anna"))
    w = wirkung(mutter, _angenommen(_entwurf("epic", 2)), Stand(laeufe=()))
    d._anwenden(mutter.id, Wirkung(neue_aufgaben=w.neue_aufgaben))
    (neu,) = [x for x in sp.aufgaben.values() if x.id != mutter.id]
    assert (neu.titel, neu.beschreibung, neu.epic) == ("Teil 2", "Text 2", mutter.id)


def test_folgeaufgabe_hat_titel_und_den_fehlertext_als_beschreibung() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="deploy-live", merge_commit="m" * 40))
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="deploy-live",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.FEHLGESCHLAGEN,
            fehler="bestanden ist nicht wahr (deploy_exit 2)",
        )
    )
    neu = d.folgeaufgabe_anlegen(LEITUNG, a.id, "anna")
    assert neu.titel == f"deploy-live von Aufgabe {a.id} gescheitert"
    assert neu.beschreibung == "bestanden ist nicht wahr (deploy_exit 2)"


def test_aufgabentext_ist_titel_und_beschreibung() -> None:
    assert aufgabentext(Aufgabe(id=1, titel="T", beschreibung="B")) == "T\n\nB"
    assert aufgabentext(Aufgabe(id=1, titel="T")) == "T"
    assert aufgabentext(Aufgabe(id=1)) == ""


@pytest.mark.parametrize(
    ("titel", "erwartet"), [("  Suche überarbeiten ", "Suche überarbeiten"), ("", ""), ("   ", "")]
)
def test_aufgabe_anlegen_mit_titel(titel: str, erwartet: str) -> None:
    """K8d C8 Punkt 6 (A716): Der Titel ist optional, Leerzeichen werden abgeschnitten, nicht
    abgelehnt. `aufgabe_anlegen` legt keinen Lauf an und braucht keinen KI-Weg."""
    sp = MemSpeicher()
    a = Dienst(sp).aufgabe_anlegen(LEITUNG, "anna", titel=titel)
    assert sp.aufgaben[a.id].titel == erwartet == a.titel
    assert not sp.laeufe(a.id)


def test_aufgabe_anlegen_alter_aufruf_ohne_titel() -> None:
    sp = MemSpeicher()
    a = Dienst(sp).aufgabe_anlegen(LEITUNG, "anna")
    assert (a.titel, a.schritt) == ("", "chat")
