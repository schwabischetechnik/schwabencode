"""T-002 / G-001:AC-07 (A4e): `triage` setzt die Programmregel zu `werkzeug_treffer` durch.

Fundstellen: 05 §10.1 Z.348 („Enthält `werkzeug_treffer` eine Kategorie, muss sie in `sperrliste`
stehen, und `klasse` ist dann mindestens `gross`. Das Programm setzt das selbst durch“), 08 §9
(`aus_text`), docs/annahmen.md A86. Die Quelle ist `aus_text(Aufgabentext)`; der Text ist
`dienst.aufgabentext(a)`, Titel und Beschreibung der Aufgabe (Kernplan A4r-3, A273).
"""

from dataclasses import replace
from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Stand, wirkung
from schwabencode_kern.pruefungen.sperrliste import aus_text
from schwabencode_kern.zustand import Kette, Klasse, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"erkundung", "planentwurf", "triage"})

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)

MIT_STICHWORT = "Neue Spalte in der Tabelle für Notizen"
OHNE_STICHWORT = "Der Hinweistext auf der Startseite wird umformuliert"


def _ausgabe(klasse: str, sperrliste: list[str]) -> dict[str, Any]:
    return {"klasse": klasse, "begruendung": "b", "sperrliste": sperrliste, "unklarheiten": []}


def _neu(text: str, schritt: str = "triage") -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, kette=Kette.HAUPT, schritt=schritt, issue_nr=5, beschreibung=text)
    )
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _melden(d: Dienst, sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any]) -> Lauf:
    # A4t-1: Wartet schon ein `triage`-Lauf (der Dienst hat ihn beim Überspringen angelegt),
    # beginnt dieser, statt dass ein zweiter aktiver Lauf entsteht.
    wartend = [
        x for x in sp.laeufe(a.id) if x.schritt == "triage" and x.zustand is LaufZustand.WARTEND
    ]
    if wartend:
        lauf = replace(wartend[-1], zustand=LaufZustand.LAEUFT)
        sp.lauf_aendern(lauf)
    else:
        lauf = sp.lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt="triage",
                art=LaufArt.KI,
                zustand=LaufZustand.LAEUFT,
                runde=a.durchgang,
            )
        )
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    return lauf


def test_die_texte_der_faelle_haben_das_erwartete_stichwort() -> None:
    assert aus_text(MIT_STICHWORT) == ("datenbank",)
    assert aus_text(OHNE_STICHWORT) == ()


def test_stichwort_und_gemeldetes_trivial_ergibt_gross_mit_kategorie() -> None:
    d, sp, a = _neu(MIT_STICHWORT)
    lauf = _melden(d, sp, a, _ausgabe("trivial", []))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert neu.klasse is Klasse.GROSS
    assert neu.sperrliste == ("datenbank",)
    assert neu.schritt == "erkundung"  # Sperrliste nicht leer: keine Abkürzung (03 §7)


def test_text_ohne_stichwort_und_gemeldetes_trivial_bleibt_trivial() -> None:
    d, sp, a = _neu(OHNE_STICHWORT)
    lauf = _melden(d, sp, a, _ausgabe("trivial", []))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert neu.klasse is Klasse.TRIVIAL
    assert neu.sperrliste == ()
    assert neu.schritt == "planentwurf"


def test_kategorie_nur_von_der_ki_bleibt_stehen_hebt_aber_nicht_auf_gross() -> None:
    d, sp, a = _neu(OHNE_STICHWORT)
    lauf = _melden(d, sp, a, _ausgabe("trivial", ["zahlung"]))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert neu.sperrliste == ("zahlung",)
    assert neu.klasse is Klasse.TRIVIAL


def test_kategorien_aus_text_und_ausgabe_stehen_ohne_doppelte_in_der_sperrliste() -> None:
    d, sp, a = _neu(MIT_STICHWORT)
    lauf = _melden(d, sp, a, _ausgabe("normal", ["zahlung", "datenbank"]))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert neu.sperrliste == ("zahlung", "datenbank")
    assert neu.klasse is Klasse.GROSS


def test_handergebnis_setzt_die_regel_durch() -> None:
    d, sp, a = _neu(MIT_STICHWORT)
    d.handergebnis(LEITUNG, a.id, _ausgabe("trivial", []), nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert neu.klasse is Klasse.GROSS
    assert neu.sperrliste == ("datenbank",)


def test_aufgabe_aus_epic_mit_uebersprungenem_chat_setzt_die_regel_durch() -> None:
    d, sp, a = _neu(MIT_STICHWORT, schritt="chat")
    d.ueberspringen(ENTW, a.id, "aus Epic", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "triage"
    lauf = _melden(d, sp, a, _ausgabe("trivial", []))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert (neu.klasse, neu.sperrliste) == (Klasse.GROSS, ("datenbank",))


def test_wirkung_mit_leerer_ausgabe_setzt_die_regel_durch() -> None:
    """Die KI meldet `trivial` und keine Sperrliste: der Treffer allein genügt (05 §10.1).

    A4h-1: `triage` wird von niemandem übersprungen (03 §7, Z.205), also ist die Lage mit leerer
    Ausgabe unerreichbar. Erreichbar ist ein angenommener KI-Lauf mit gültiger Ausgabe."""
    a = Aufgabe(id=1, schritt="triage", issue_nr=5)
    lauf = Lauf(
        id=1,
        aufgabe_id=1,
        schritt="triage",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=voll("triage", klasse="trivial", sperrliste=[]),
    )
    felder = wirkung(a, lauf, Stand(werkzeug_treffer=("deploy",))).felder
    assert felder["klasse"] is Klasse.GROSS
    assert felder["sperrliste"] == ("deploy",)


def test_kein_treffer_und_eine_zweite_triage_senken_die_klasse_nie() -> None:
    a = Aufgabe(id=1, schritt="triage", issue_nr=5, klasse=Klasse.GROSS, sperrliste=("zahlung",))
    lauf = Lauf(
        id=1,
        aufgabe_id=1,
        schritt="triage",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=_ausgabe("trivial", []),
    )
    felder = wirkung(a, lauf, Stand()).felder
    assert felder["klasse"] is Klasse.GROSS
