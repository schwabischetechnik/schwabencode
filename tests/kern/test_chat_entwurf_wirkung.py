# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, AC-07: die Ausgabe von `chat:entwurf` wirkt (05 §10.0, 03 §5 Zeile `chat`)."""

from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Stand, wirkung
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "triage"})

ENTWICKLER = Akteur(Rolle.ENTWICKLER)


def _entwurf(**kw: Any) -> dict[str, Any]:
    basis: dict[str, Any] = {
        "art": "aufgabe",
        "titel": "Suche beschleunigen",
        "beschreibung": "Die Suche soll unter einer Sekunde antworten.",
        "unteraufgaben": [],
        "offene_punkte": [],
    }
    return {**basis, **kw}


def _lauf(ausgabe: dict[str, Any]) -> Lauf:
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt="chat:entwurf",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=ausgabe,
    )


def _eintrag(w: Any, schluessel: str) -> Any:
    treffer = [o for o in w.outbox if o.schluessel == schluessel]
    assert len(treffer) == 1, schluessel
    return treffer[0]


def test_aufgabe_legt_das_issue_mit_titel_und_beschreibung_an() -> None:
    a = Aufgabe(id=1, schritt="chat")
    w = wirkung(a, _lauf(_entwurf()), Stand(laeufe=()))
    issue = _eintrag(w, "issue:1")
    assert issue.aktion == "issue_anlegen"
    assert issue.daten == {
        "titel": "Suche beschleunigen",
        "beschreibung": "Die Suche soll unter einer Sekunde antworten.",
    }
    assert w.neue_aufgaben == ()


def test_epic_legt_epic_issue_und_erste_unteraufgabe_als_eigenes_issue_an() -> None:
    a = Aufgabe(id=1, schritt="chat")
    ausgabe = _entwurf(
        art="epic",
        titel="Suche überarbeiten",
        beschreibung="Epic",
        unteraufgaben=[
            {"titel": "Index", "beschreibung": "Index bauen"},
            {"titel": "Abfrage", "beschreibung": "Abfrage umstellen"},
            {"titel": "Anzeige", "beschreibung": "Treffer anzeigen"},
        ],
    )
    w = wirkung(a, _lauf(ausgabe), Stand(laeufe=()))
    assert _eintrag(w, "epic:1").daten == {"titel": "Suche überarbeiten", "beschreibung": "Epic"}
    assert _eintrag(w, "issue:1").daten == {"titel": "Index", "beschreibung": "Index bauen"}
    assert [(n.titel, n.beschreibung) for n in w.neue_aufgaben] == [
        ("Abfrage", "Abfrage umstellen"),
        ("Anzeige", "Treffer anzeigen"),
    ]


def test_dienst_epic_mit_n_unteraufgaben_ergibt_genau_n_aufgaben() -> None:
    sp = MemSpeicher()
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    a = dienst.aufgabe_anlegen(ENTWICKLER, "anna")
    chat_nachricht_beantwortet(dienst, sp, a, "Die Suche ist zu langsam")
    dienst.chat_entwurf(ENTWICKLER, a.id, nutzer="anna")
    lauf = next(x for x in sp.laeufe(a.id) if x.schritt == "chat:entwurf")
    ausgabe = _entwurf(
        art="epic",
        unteraufgaben=[
            {"titel": "Index", "beschreibung": "b1"},
            {"titel": "Abfrage", "beschreibung": "b2"},
            {"titel": "Anzeige", "beschreibung": "b3"},
        ],
    )
    sp.lauf_aendern(
        Lauf(
            id=lauf.id,
            aufgabe_id=a.id,
            schritt="chat:entwurf",
            art=LaufArt.KI,
            zustand=LaufZustand.ERGEBNIS,
            ausgabe=ausgabe,
        )
    )
    dienst.annehmen(ENTWICKLER, a.id, lauf.id, nutzer="anna")

    assert len(sp.aufgaben) == 3
    assert sp.aufgaben[a.id].schritt == "triage"
    for nr in (2, 3):
        neu = sp.aufgaben[nr]
        assert neu.schritt == "triage"
        chat = [x for x in sp.laeufe(nr) if x.schritt == "chat"]
        assert [(x.art, x.grund) for x in chat] == [(LaufArt.UEBERSPRUNGEN, "aus Epic")]
        assert any(x.schritt == "triage" for x in sp.laeufe(nr))
    erste = _eintrag_dienst(sp, 2, "issue:2")
    assert erste.daten == {"titel": "Abfrage", "beschreibung": "b2"}
    assert _eintrag_dienst(sp, 3, "issue:3").daten == {"titel": "Anzeige", "beschreibung": "b3"}
    assert _eintrag_dienst(sp, a.id, f"issue:{a.id}").daten == {
        "titel": "Index",
        "beschreibung": "b1",
    }


def _eintrag_dienst(sp: MemSpeicher, aufgabe_id: int, schluessel: str) -> Any:
    treffer = [o for o in sp.outbox_zeilen(aufgabe_id) if o.schluessel == schluessel]
    assert len(treffer) == 1, schluessel
    return treffer[0]
