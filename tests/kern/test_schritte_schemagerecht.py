# SPDX-License-Identifier: EUPL-1.2
"""T-002 / G-001:AC-07: Jeder Schritt unter `schritte/` hat einen Fall, in dem eine schemagültige
Ausgabe durch den Dienst bis zur Wirkung nach 03 §5 läuft.

Die Liste der Schritte kommt zur Laufzeit aus dem Dateisystem. Kommt in B4 bis B6 ein Schritt
dazu, scheitert `test_schritt_hat_fall` mit seinem Namen, bis hier ein Fall steht. Dasselbe gilt
je Wert eines Felds, das die Wirkung bestimmt (`WIRKUNGSFELDER`), und für jedes Feld mit
Aufzählung oder Wahrheitswert, das in keiner der beiden Listen steht (`KEIN_EINFLUSS`).

Die Schemata werden vor dem Prüfen aufgelöst (`$einbinden` → `_gemeinsam/`). Das Rohschema
würde die Verweise überspringen, bei `planentwurf` also alles durchlassen.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Stand, Wirkung, aktuelle_runde, wirkung
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    Rolle,
)
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.haken import Skript, ausfuehren_mit, bruecke
from tests.hilfen.speicher import NUTZER, MemHauptzweig, MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "chat:entwurf",
        "chat:nachricht",
        "diff-review:1",
        "erkundung",
        "f-ursache",
        "f-validieren",
        "f-wege",
        "plan-review",
        "planentwurf",
        "plankorrektur",
        "rueckblick",
        "triage",
        "umsetzung:1",
        "umsetzung:n1",
    }
)

WURZEL = Path(__file__).resolve().parents[2]
SCHRITTE = WURZEL / "schritte"
SCHEIN = WURZEL / "tests" / "hilfen" / "schein"
ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40
SPERRLISTE = (
    "datenbank",
    "berechtigung",
    "zahlung",
    "deploy",
    "abhaengigkeiten",
    "geheimnisse",
    "produktionsdaten",
    "schwabencode",
    "projekt",
    "ausnahme",
)

Fall = Callable[[], None]


# --- Schemata und Schein-Ausgaben ----------------------------------------------------------


def _ordner() -> list[str]:
    """Alle Schritt-Ordner mit `schema.json`, zur Laufzeit gelesen."""
    return sorted(p.parent.name for p in SCHRITTE.glob("*/schema.json"))


def _gemeinsam() -> dict[str, Any]:
    return {
        d.name.removesuffix(".schema.json"): json.loads(d.read_text(encoding="utf-8"))
        for d in (SCHRITTE / "_gemeinsam").glob("*.schema.json")
    }


def _roh(ordner: str) -> dict[str, Any]:
    roh: dict[str, Any] = json.loads(
        (SCHRITTE / ordner / "schema.json").read_text(encoding="utf-8")
    )
    return roh


def _aufgeloest(ordner: str) -> dict[str, Any]:
    aufgeloest: dict[str, Any] = schema.aufloesen(_roh(ordner), _gemeinsam())
    return aufgeloest


def _gueltig(ordner: str, ausgabe: dict[str, Any]) -> dict[str, Any]:
    assert schema.validieren(_aufgeloest(ordner), ausgabe) == [], ordner
    return ausgabe


def _datei(ordner: str, name: str) -> dict[str, Any]:
    roh: dict[str, Any] = json.loads((SCHEIN / ordner / name).read_text(encoding="utf-8"))
    return roh


def _schein(ordner: str, name: str = "antwort.json", **aender: Any) -> dict[str, Any]:
    return _gueltig(ordner, {**_datei(ordner, name), **aender})


# --- Aufbau und Beobachtung -----------------------------------------------------------------


def _neu(schritt: str, **kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    kw.setdefault("issue_nr", 5)
    kette = Kette.FEHLER if schritt.startswith("f-") else Kette.HAUPT
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=kette, schritt=schritt, **kw))
    return Dienst(sp, hauptzweig=MemHauptzweig(), ki_wege=KI_WEGE), sp, a


def _lauf(
    sp: MemSpeicher,
    a: Aufgabe,
    kennung: str,
    zustand: LaufZustand = LaufZustand.LAEUFT,
    art: LaufArt = LaufArt.KI,
    **kw: Any,
) -> Lauf:
    kw.setdefault("runde", aktuelle_runde(a, kennung))
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=kennung,
            art=art,
            zustand=zustand,
            **kw,
        )
    )


def _melden(
    d: Dienst,
    sp: MemSpeicher,
    a: Aufgabe,
    ordner: str,
    ausgabe: dict[str, Any],
    kennung: str | None = None,
    art: LaufArt = LaufArt.KI,
    commit: str = "",
) -> Lauf:
    """Ein laufender Lauf meldet eine schemagültige Ausgabe (der Weg der Schein-KI und des
    Programms)."""
    if commit:  # A91: der Commit steht nur in der Ausgabe
        ausgabe = {**ausgabe, "commit": commit}
    _gueltig(ordner, ausgabe)
    # A4t-1: Wartet an der Aufgabe schon ein Lauf dieser Kennung (der Dienst hat ihn angelegt),
    # beginnt dieser, statt dass ein zweiter aktiver Lauf entsteht.
    wartend = [
        x
        for x in sp.laeufe(a.id)
        if x.schritt == (kennung or ordner) and x.zustand is LaufZustand.WARTEND
    ]
    if wartend:
        lauf = replace(wartend[-1], zustand=LaufZustand.LAEUFT)
        sp.lauf_aendern(lauf)
    else:
        lauf = _lauf(sp, a, kennung or ordner, art=art)
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    return lauf


def _jetzt(sp: MemSpeicher, a: Aufgabe) -> Aufgabe:
    return sp.aufgaben[a.id]


def _laeufe(sp: MemSpeicher, a: Aufgabe) -> dict[str, LaufZustand]:
    return {x.schritt: x.zustand for x in sp.laeufe(a.id)}


def _neu_angelegt(sp: MemSpeicher, a: Aufgabe, vorher: int) -> list[str]:
    """Kennungen der Läufe, die seit `vorher` Läufen dazugekommen sind."""
    return [x.schritt for x in sp.laeufe(a.id)[vorher:]]


def _keys(sp: MemSpeicher, a: Aufgabe) -> list[str]:
    return [z.schluessel for z in sp.outbox_zeilen(a.id)]


def _aktionen(sp: MemSpeicher, a: Aufgabe) -> list[str]:
    return [z.aktion for z in sp.outbox_zeilen(a.id)]


def _meldungen(sp: MemSpeicher) -> list[tuple[str, Rolle]]:
    return [(m.art, m.rolle) for _, m in sp.meldungen]


def _plan() -> dict[str, Any]:
    return _schein("planentwurf")


def _fixplan_lauf(sp: MemSpeicher, a: Aufgabe, weg: str) -> dict[str, Any]:
    """Der angenommene Lauf `f-validieren` mit dem Fixplan des Wegs `weg`."""
    ausgabe = _schein("f-validieren", f"{weg}.json")
    _lauf(sp, a, "f-validieren", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    fix: dict[str, Any] = next(v["fixplan"] for v in ausgabe["validierungen"] if v["art"] == weg)
    return fix


def _pruefungen_angenommen(sp: MemSpeicher, a: Aufgabe) -> None:
    """Voraussetzung für den Lauf `pull-request`: geprüfter Kopf-Commit (03 §5)."""
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ANGENOMMEN,
        art=LaufArt.PROGRAMM,
        ausgabe=_schein("pruefungen", commit=KOPF),
    )


# --- Hauptkette: Fälle je Schritt -----------------------------------------------------------


def _fall_chat_nachricht() -> None:
    """`chat:nachricht` hat keine Wirkung in der Kette (03 §5 Zeile `chat` gilt für den Entwurf)."""
    d, sp, a = _neu("chat", issue_nr=None)
    d.chat_nachricht(ENTW, a.id, "Die Begrüßung soll den Namen nennen.", nutzer=NUTZER)
    ausgabe = _gueltig("chat-nachricht", _datei("chat-nachricht", "antwort.json"))
    # Ohne `version`: der Laufwechsel erhöht sie (A182), das ist keine Wirkung der Kette.
    vorher = (replace(_jetzt(sp, a), version=0), tuple(sp.outbox_zeilen(a.id)), list(sp.meldungen))
    lauf = _lauf(sp, a, "chat:nachricht")
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    lauf = replace(lauf, zustand=LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    assert wirkung(_jetzt(sp, a), lauf, Stand()) == Wirkung()
    nachher = (replace(_jetzt(sp, a), version=0), tuple(sp.outbox_zeilen(a.id)), list(sp.meldungen))
    assert nachher == vorher
    assert _jetzt(sp, a).schritt == "chat"


def _fall_chat_entwurf(datei: str = "antwort.json") -> None:
    d, sp, a = _neu("chat", issue_nr=None)
    chat_nachricht_beantwortet(d, sp, a, "Die Begrüßung soll den Namen nennen.")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    ausgabe = _schein("chat-entwurf", datei)
    lauf = sp.laeufe(a.id)[-1]
    assert lauf.schritt == "chat:entwurf"
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    assert _jetzt(sp, a).schritt == "triage"
    assert "kommentar:" + str(lauf.id) + ":angenommen" in _keys(sp, a)
    assert f"chatverlauf:{a.id}" in _keys(sp, a)
    assert _laeufe(sp, a)["triage"] is LaufZustand.WARTEND
    ersteller = [z for z in sp.outbox_zeilen(a.id) if z.aktion == "issue_anlegen"]
    if ausgabe["art"] == "aufgabe":
        assert [z.schluessel for z in ersteller] == [f"issue:{a.id}"]
        assert dict(ersteller[0].daten) == {
            "titel": ausgabe["titel"],
            "beschreibung": ausgabe["beschreibung"],
        }
        assert len(sp.aufgaben) == 1
    else:
        unter = ausgabe["unteraufgaben"]
        assert [z.schluessel for z in ersteller] == [f"epic:{a.id}", f"issue:{a.id}"]
        assert ersteller[0].daten["titel"] == ausgabe["titel"]
        assert ersteller[1].daten["titel"] == unter[0]["titel"]
        assert len(sp.aufgaben) == len(unter)


def _fall_triage(klasse: str = "normal", sperrliste: tuple[str, ...] = ()) -> None:
    d, sp, a = _neu("triage")
    ausgabe = _schein("triage", klasse=klasse, sperrliste=list(sperrliste))
    lauf = _melden(d, sp, a, "triage", ausgabe)
    assert _laeufe(sp, a)["triage"] is LaufZustand.ERGEBNIS  # E+ nimmt an
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    neu = _jetzt(sp, a)
    assert neu.klasse is Klasse(klasse)
    assert neu.sperrliste == sperrliste
    # 03 §7: trivial ohne Sperrliste überspringt die Erkundung, sonst ist sie Pflicht.
    trivial = klasse == "trivial" and not sperrliste
    assert neu.schritt == ("planentwurf" if trivial else "erkundung")


_TEXT_MIT_STICHWORT = "Neue Spalte in der Tabelle für Notizen"
_TEXT_OHNE_STICHWORT = "Der Hinweistext auf der Startseite wird umformuliert"


def _triage_mit_text(
    text: str, klasse: str, sperrliste: tuple[str, ...], weg: str = "annehmen"
) -> Aufgabe:
    """`triage` mit Aufgabentext (A4e, 05 §10.1): Weg Annahme, Handergebnis oder Aufgabe aus Epic
    mit übersprungenem `chat`. Gibt die Aufgabe nach der Wirkung zurück."""
    d, sp, a = _neu("chat" if weg == "epic" else "triage")
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), beschreibung=text))
    ausgabe = _schein("triage", klasse=klasse, sperrliste=list(sperrliste))
    if weg == "handergebnis":
        d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    else:
        if weg == "epic":
            d.ueberspringen(ENTW, a.id, "aus Epic", nutzer="anna")
            assert _jetzt(sp, a).schritt == "triage"
        lauf = _melden(d, sp, a, "triage", ausgabe)
        d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    return _jetzt(sp, a)


@pytest.mark.parametrize("weg", ["annehmen", "handergebnis", "epic"])
def test_triage_stichwort_im_text_hebt_auf_gross_mit_kategorie(weg: str) -> None:
    neu = _triage_mit_text(_TEXT_MIT_STICHWORT, "trivial", (), weg)
    assert neu.klasse is Klasse.GROSS
    assert neu.sperrliste == ("datenbank",)


@pytest.mark.parametrize("weg", ["annehmen", "handergebnis", "epic"])
def test_triage_ohne_stichwort_bleibt_trivial(weg: str) -> None:
    neu = _triage_mit_text(_TEXT_OHNE_STICHWORT, "trivial", (), weg)
    assert (neu.klasse, neu.sperrliste) == (Klasse.TRIVIAL, ())


@pytest.mark.parametrize("weg", ["annehmen", "handergebnis", "epic"])
def test_triage_kategorie_der_ki_ohne_stichwort_hebt_nicht(weg: str) -> None:
    neu = _triage_mit_text(_TEXT_OHNE_STICHWORT, "trivial", ("zahlung",), weg)
    assert (neu.klasse, neu.sperrliste) == (Klasse.TRIVIAL, ("zahlung",))


def _erkundung() -> dict[str, Any]:
    """Die Schein-KI antwortet in zwei Teilen (`begriffe.json`, `bewertung.json`), das Schema
    gilt für beide zusammen."""
    return _gueltig(
        "erkundung",
        {**_datei("erkundung", "begriffe.json"), **_datei("erkundung", "bewertung.json")},
    )


def _fall_erkundung() -> None:
    d, sp, a = _neu("erkundung")
    _melden(d, sp, a, "erkundung", _erkundung())
    assert _jetzt(sp, a).schritt == "planentwurf"
    assert _laeufe(sp, a)["planentwurf"] is LaufZustand.WARTEND


def _fall_planentwurf() -> None:
    d, sp, a = _neu("planentwurf")
    ausgabe = _schein("planentwurf")
    _melden(d, sp, a, "planentwurf", ausgabe)
    neu = _jetzt(sp, a)
    assert (neu.schritt, neu.plan_runde, neu.plan_entwurf) == ("plan-review", 1, ausgabe)
    assert _laeufe(sp, a)["plan-review"] is LaufZustand.WARTEND


def _fall_plan_review() -> None:
    dateien = sorted(p.name for p in (SCHEIN / "plan-review").glob("*.json"))
    assert dateien
    for datei in dateien:
        d, sp, a = _neu("plan-review", plan_runde=1)
        _melden(d, sp, a, "plan-review", _schein("plan-review", datei))
        # Die Annahme speichert die Befunde über `Speicher.befund_anlegen` (A4j-1 Teil b).
        assert _jetzt(sp, a).schritt == "entscheidungen", datei
        assert ("entscheidung_offen", Rolle.LEITUNG) in _meldungen(sp), datei


def _fall_entscheidungen(antworten: int = 1) -> None:
    d, sp, a = _neu("entscheidungen", plan_runde=1)
    ausgabe = _schein("entscheidungen")
    ausgabe = _gueltig("entscheidungen", {"antworten": ausgabe["antworten"][:antworten]})
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    neu = _jetzt(sp, a)
    if antworten:
        assert neu.schritt == "plankorrektur"
        assert _laeufe(sp, a)["plankorrektur"] is LaufZustand.WARTEND
    else:
        assert neu.schritt == "plan-freigabe"
        assert ("freigabe_offen", Rolle.LEITUNG) in _meldungen(sp)


def _fall_plankorrektur(runde: int = 1, grenze: int = 3) -> None:
    d, sp, a = _neu("plankorrektur", plan_runde=runde, plan_grenze=grenze)
    ausgabe = _schein("plankorrektur")
    _melden(d, sp, a, "plankorrektur", ausgabe)
    neu = _jetzt(sp, a)
    assert neu.plan_entwurf == ausgabe["plan"]
    if runde < grenze:
        assert (neu.schritt, neu.plan_runde) == ("plan-review", runde + 1)
        assert _laeufe(sp, a)["plan-review"] is LaufZustand.WARTEND
    else:
        assert (neu.schritt, neu.plan_runde) == ("plan-freigabe", runde)


def _fall_plan_freigabe(datei: str = "antwort.json") -> None:
    plan = _plan()
    d, sp, a = _neu("plan-freigabe", plan_entwurf=plan, plan_runde=2)
    ausgabe = _schein("plan-freigabe", datei)
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    neu = _jetzt(sp, a)
    if ausgabe["entscheidung"] == "freigeben":
        assert neu.plan == plan
        assert (neu.schritt, neu.pruef_runde, neu.durchgang) == ("umsetzung", 0, a.durchgang + 1)
        assert f"plan:{a.id}:{a.durchgang + 1}" in _keys(sp, a)
        assert _laeufe(sp, a)["umsetzung:1"] is LaufZustand.WARTEND
    else:
        # 03 §5 „Zurückweisung“: `plan_grenze` = `plan_runde` + 2, weiter zu `plankorrektur`.
        assert (neu.schritt, neu.plan_runde, neu.plan_grenze) == ("plankorrektur", 2, 4)
        assert neu.plan is None
        assert _laeufe(sp, a)["plankorrektur"] is LaufZustand.WARTEND


def _fall_umsetzung(schritte: int = 1) -> None:
    plan = {**_plan(), "schritte": _plan()["schritte"][:1] * schritte}
    d, sp, a = _neu("umsetzung", plan=plan, durchgang=1)
    ausgabe = _schein("umsetzung")
    _melden(d, sp, a, "umsetzung", ausgabe, "umsetzung:1", commit=KOPF)
    neu = _jetzt(sp, a)
    if schritte > 1:
        assert neu.schritt == "umsetzung"
        assert _laeufe(sp, a)["umsetzung:2"] is LaufZustand.WARTEND
    else:
        assert (neu.schritt, neu.kopf_commit) == ("pruefungen", KOPF)
        assert _laeufe(sp, a)["pruefungen"] is LaufZustand.WARTEND


def _pruefungen_ausgabe(
    sperrliste: list[str], bestanden: bool = True, sperrend: bool = True
) -> dict[str, Any]:
    """Zwei Prüfungen: eine bestandene und eine mit den gegebenen Werten. Das Gesamtergebnis
    folgt der Regel von 08: bestanden, wenn keine sperrende Prüfung scheitert."""
    basis = _datei("pruefungen", "antwort.json")
    zweite = {**basis["pruefungen"][0], "bestanden": bestanden, "sperrend": sperrend}
    gesamt = bestanden or not sperrend
    return _gueltig(
        "pruefungen",
        {
            **basis,
            "commit": KOPF,
            "pruefungen": [basis["pruefungen"][0], zweite],
            "sperrliste": sperrliste,
            "bestanden": gesamt,
        },
    )


def _fall_pruefungen(
    sperrliste: tuple[str, ...] = (), bestanden: bool = True, sperrend: bool = True
) -> None:
    d, sp, a = _neu("pruefungen", kopf_commit=KOPF, durchgang=1, klasse=Klasse.NORMAL)
    ausgabe = _pruefungen_ausgabe(list(sperrliste), bestanden, sperrend)
    _melden(d, sp, a, "pruefungen", ausgabe, art=LaufArt.PROGRAMM)
    neu = _jetzt(sp, a)
    if ausgabe["bestanden"]:
        assert neu.schritt == "audit"
        assert neu.sperrliste == sperrliste
        assert neu.klasse is (Klasse.GROSS if sperrliste else Klasse.NORMAL)
        assert _laeufe(sp, a)["audit:logik"] is LaufZustand.WARTEND
    else:
        assert (neu.schritt, neu.pruef_runde, len(neu.nacharbeit)) == ("umsetzung", 1, 1)
        assert _laeufe(sp, a)["umsetzung:n1"] is LaufZustand.WARTEND


def _fall_audit() -> None:
    d, sp, a = _neu("audit", durchgang=1)
    ebenen = ("db", "logik", "effizienz", "redundanz", "security", "slop")
    for ebene in ebenen:
        assert _jetzt(sp, a).schritt == "audit", ebene
        _melden(d, sp, a, "audit", _schein("audit", f"{ebene}.json"), f"audit:{ebene}")
    assert _jetzt(sp, a).schritt == "diff-review"
    assert _laeufe(sp, a)["diff-review:1"] is LaufZustand.WARTEND


def _fall_diff_review() -> None:
    dateien = sorted(p.name for p in (SCHEIN / "diff-review").glob("*.json"))
    assert dateien
    for datei in dateien:
        d, sp, a = _neu("diff-review", durchgang=1)
        _melden(d, sp, a, "diff-review", _schein("diff-review", datei), "diff-review:1")
        assert _jetzt(sp, a).schritt == "befunde", datei
        assert _laeufe(sp, a)["befunde"] is LaufZustand.WARTEND, datei
    # Pflichtschritt gross: zwei Arme, erst der zweite führt weiter.
    d, sp, a = _neu("diff-review", durchgang=1, klasse=Klasse.GROSS)
    _melden(d, sp, a, "diff-review", _schein("diff-review", "wirkung.json"), "diff-review:1")
    assert _jetzt(sp, a).schritt == "diff-review"
    _melden(d, sp, a, "diff-review", _schein("diff-review", "wirkung.json"), "diff-review:2")
    assert _jetzt(sp, a).schritt == "befunde"


def _fall_befunde(belegt: int = 0, offen: int = 0, pruef_runde: int = 0) -> None:
    d, sp, a = _neu("befunde", durchgang=1, pruef_runde=pruef_runde, kopf_commit=KOPF)
    _pruefungen_angenommen(sp, a)
    liste = befunde_liste(belegt, offen)
    befunde_aufbauen(sp, a, liste)
    ausgabe = _schein("befunde", belegt=belegt, offen=offen, befunde=liste)
    _melden(d, sp, a, "befunde", ausgabe, art=LaufArt.PROGRAMM)
    neu = _jetzt(sp, a)
    if belegt and pruef_runde < 3:
        assert (neu.schritt, neu.pruef_runde, neu.durchgang) == ("umsetzung", pruef_runde + 1, 2)
        assert len(neu.nacharbeit) == belegt
        assert _laeufe(sp, a)["umsetzung:n1"] is LaufZustand.WARTEND
    elif belegt or offen:
        assert neu.schritt == "befunde"
        assert ("entscheidung_offen", Rolle.ENTWICKLER) in _meldungen(sp)
    else:
        assert neu.schritt == "pull-request"
        assert _laeufe(sp, a)["pull-request"] is LaufZustand.WARTEND


def _fall_befund_linse() -> None:
    """Die Linsenprüfung ist kein Schritt der Kette (03 hat keine Zeile dafür): Das Schema und
    die Schein-Ausgaben stimmen, eine Wirkung in der Kette gibt es nicht. Die Abwägung gehört
    zu B6."""
    dateien = sorted(p.name for p in (SCHEIN / "befund-linse").glob("*.json"))
    assert dateien
    for datei in dateien:
        _gueltig("befund-linse", _datei("befund-linse", datei))
    from schwabencode_kern.zustand import SCHRITT_NACH_KENNUNG

    assert "befund-linse" not in SCHRITT_NACH_KENNUNG
    # Kernplan A4s-2a (05 Z.27, A254): jede Frage liefert nur die Urteile ihrer Linse. Das Schema
    # nimmt ein Urteil einer anderen Linse an, die Programmregel lehnt es mit der Frage ab.
    for linse, erlaubt in schema.LINSEN_URTEILE.items():
        eigene = _schein("befund-linse", f"{linse}.json")
        assert (
            schema.programmregeln_pruefen("befund-linse", eigene, LaufArt.KI, {"frage": linse})
            == []
        )
        fremd = sorted(set().union(*schema.LINSEN_URTEILE.values()) - erlaubt)
        assert fremd, linse
        for urteil in fremd:
            ausgabe = _schein("befund-linse", f"{linse}.json", urteil=urteil)
            fehler = schema.programmregeln_pruefen(
                "befund-linse", ausgabe, LaufArt.KI, {"frage": linse}
            )
            assert len(fehler) == 1 and "urteil-passt-zur-linse" in fehler[0], (linse, urteil)


def _fall_pull_request() -> None:
    d, sp, a = _neu("pull-request", durchgang=1, kopf_commit=KOPF)
    _pruefungen_angenommen(sp, a)
    lauf = _melden(d, sp, a, "pull-request", _schein("pull-request"), art=LaufArt.PROGRAMM)
    # Der Lauf bleibt im Ergebnis, bis der Abgleich einen Merge sieht (03 §5).
    assert _jetzt(sp, a).schritt == "pull-request"
    assert _laeufe(sp, a)["pull-request"] is LaufZustand.ERGEBNIS
    d.pr_gemergt(a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    neu = _jetzt(sp, a)
    assert (neu.schritt, neu.merge_commit) == ("deploy-integration", MERGE)
    assert _laeufe(sp, a)[lauf.schritt] is LaufZustand.ANGENOMMEN
    assert ("deploy_bereit", Rolle.ENTWICKLER) in _meldungen(sp)


def _deploy(ordner: str, bestanden: bool) -> None:
    d, sp, a = _neu(ordner, durchgang=1, merge_commit=MERGE)
    ausgabe = _schein(ordner, bestanden=bestanden)
    if not bestanden:
        # deploy.sh scheitert; scheiterte nur der Smoke-Test, läge der Stand schon auf der
        # Umgebung (10 §4 Punkt 6, test_dienst_szenarien).
        ausgabe = {**ausgabe, "deploy_exit": 1, "smoke_exit": None}
    lauf = _melden(d, sp, a, ordner, ausgabe, art=LaufArt.PROGRAMM)
    neu = _jetzt(sp, a)
    umgebung = "int" if ordner == "deploy-integration" else "live"
    if bestanden:
        assert sp.stand_commits == [(a.id, umgebung, MERGE)]
        weiter = "deploy-live" if ordner == "deploy-integration" else "rueckblick"
        assert neu.schritt == weiter
        if ordner == "deploy-integration":
            assert ("live_bereit", Rolle.LEITUNG) in _meldungen(sp)
        else:
            assert _laeufe(sp, a)["rueckblick"] is LaufZustand.WARTEND
    else:
        # 10 §3: nur `bestanden = true` wird angenommen, `stand_commit` bleibt unverändert.
        assert sp.stand_commits == []
        assert neu.schritt == ordner
        assert _laeufe(sp, a)[lauf.schritt] is LaufZustand.FEHLGESCHLAGEN


def _fall_rueckblick() -> None:
    d, sp, a = _neu("rueckblick", durchgang=1)
    _melden(d, sp, a, "rueckblick", _schein("rueckblick"))
    # `vorschlaege` wirken erst mit Stufe B8 (Definitionsvorschläge); 03 §5 nennt nur das Ende.
    assert _jetzt(sp, a).zustand is AufgabeZustand.ABGESCHLOSSEN
    assert f"schliessen:{a.id}" in _keys(sp, a)
    assert "issue_schliessen" in _aktionen(sp, a)


# --- Fehlerkette ------------------------------------------------------------------------------


def _fall_f_sammeln() -> None:
    d, sp, a = _neu("f-sammeln")
    _melden(d, sp, a, "f-sammeln", _schein("f-sammeln"))
    assert _jetzt(sp, a).schritt == "f-ursache"
    assert _laeufe(sp, a)["f-ursache"] is LaufZustand.WARTEND


def _fall_f_ursache(absicht: str = "defekt") -> None:
    d, sp, a = _neu("f-ursache")
    basis = _datei("f-ursache", "antwort.json")
    rang = basis["kandidaten"][0]["rang"]
    # Ohne gewählten Kandidaten wird die Annahme abgelehnt (05 §10.F2).
    ohne = _gueltig("f-ursache", {**basis, "absicht": absicht, "gewaehlt": None})
    lauf = _melden(d, sp, a, "f-ursache", ohne)
    with pytest.raises(Abgelehnt):
        d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    assert _jetzt(sp, a).schritt == "f-ursache"
    # 05 Z.508, 09 Z.92: die KI meldet `null`, der Mensch setzt `gewaehlt` bei der Annahme.
    _gueltig("f-ursache", {**basis, "absicht": absicht, "gewaehlt": rang})
    d2, sp2, a2 = _neu("f-ursache")
    lauf2 = _melden(d2, sp2, a2, "f-ursache", ohne)
    d2.annehmen(ENTW, a2.id, lauf2.id, nutzer="anna", geaenderte_felder={"gewaehlt": rang})
    neu = _jetzt(sp2, a2)
    if absicht == "gewollt":
        assert neu.zustand is AufgabeZustand.ABGESCHLOSSEN
        assert neu.pause_grund == ""  # A181: kein Wert aus 02 Z.136
        assert f"schliessen:{a2.id}" in _keys(sp2, a2)
    else:
        assert neu.schritt == "f-wege"
        assert _laeufe(sp2, a2)["f-wege"] is LaufZustand.WARTEND


def _fall_f_wege() -> None:
    d, sp, a = _neu("f-wege")
    _melden(d, sp, a, "f-wege", _schein("f-wege"))
    assert _jetzt(sp, a).schritt == "f-validieren"
    assert _laeufe(sp, a)["f-validieren"] is LaufZustand.WARTEND


def _wege_gleicher_art(art: str) -> dict[str, Any]:
    """Kernplan A4s-1: zwei Wege derselben Art. Schemagültig (`art` ist je Eintrag eine Aufzählung,
    `minItems`/`maxItems` 2 sind erfüllt), nur die Programmregel wege-arten lehnt ab (A252)."""
    return _gueltig("f-wege", {"wege": [{**w, "art": art} for w in _schein("f-wege")["wege"]]})


@pytest.mark.parametrize("art", ["minimal", "strukturell"])
def test_f_wege_zweimal_dieselbe_art_wird_abgelehnt(art: str) -> None:
    ausgabe = _wege_gleicher_art(art)
    fehler = schema.programmregeln_pruefen("f-wege", ausgabe, LaufArt.KI)
    assert len(fehler) == 1 and fehler[0].startswith("Programmregel wege-arten: wege "), fehler
    assert schema.programmregeln_pruefen("f-wege", _schein("f-wege"), LaufArt.KI) == []
    # KI-Weg (`lauf_ergebnis`): abgelehnt, nicht repariert (A250); der Lauf bleibt `laeuft`.
    d, sp, a = _neu("f-wege")
    lauf = _lauf(sp, a, "f-wege")
    with pytest.raises(Abgelehnt, match="Programmregel wege-arten"):
        d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert (_jetzt(sp, a).schritt, _laeufe(sp, a)) == ("f-wege", {"f-wege": LaufZustand.LAEUFT})
    # Handweg (`handergebnis`): abgelehnt, kein Lauf angelegt.
    d2, sp2, a2 = _neu("f-wege")
    with pytest.raises(Abgelehnt, match="Programmregel wege-arten"):
        d2.handergebnis(ENTW, a2.id, ausgabe, nutzer="anna")
    assert (_jetzt(sp2, a2).schritt, sp2.laeufe(a2.id)) == ("f-wege", ())


def test_f_wege_haken_repariert_zweimal_dieselbe_art() -> None:
    """Haken-Pfad (Kernplan A4s-1, ENTSCHEIDUNG Leitstand 04:5x): dieselbe Regel im Ausführer,
    die Reparaturrunde nennt sie (05 §5 Schritt 4)."""
    richtig = _schein("f-wege")
    gw = Skript(_wege_gleicher_art("minimal"), richtig)
    erg = ausfuehren_mit("f-wege", gw, bruecke("f-wege"))
    assert erg.ausgabe == richtig
    assert "Programmregel wege-arten" in gw.aufrufe[1][-1].inhalt


def _fall_f_validieren() -> None:
    """Die ganze Ausgabe trägt beide Wege (`gesamt.json`; `minimal.json` und `strukturell.json`
    sind die Antworten je Frage, Programmregeln eintrag-der-frage und wege-arten, A255)."""
    d, sp, a = _neu("f-validieren")
    _melden(d, sp, a, "f-validieren", _schein("f-validieren", "gesamt.json"))
    assert _jetzt(sp, a).schritt == "f-freigabe"
    assert ("freigabe_offen", Rolle.LEITUNG) in _meldungen(sp)
    validiert = next(x for x in sp.laeufe(a.id) if x.schritt == "f-validieren")
    assert [v["art"] for v in validiert.ausgabe["validierungen"]] == ["minimal", "strukturell"]


def _fall_f_freigabe(weg: str = "minimal", entscheidung: str = "freigeben") -> None:
    d, sp, a = _neu("f-freigabe", klasse=Klasse.TRIVIAL, durchgang=1)
    fix = _fixplan_lauf(sp, a, weg)
    aender: dict[str, Any] = {"weg": weg, "entscheidung": entscheidung}
    if entscheidung == "zurueckweisen":
        aender["grund"] = "Der Fixplan nennt die Konsumenten nicht."
    ausgabe = _schein("f-freigabe", **aender)
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    neu = _jetzt(sp, a)
    if entscheidung == "freigeben":
        assert neu.plan == fix
        assert (neu.schritt, neu.klasse, neu.durchgang) == ("umsetzung", Klasse.NORMAL, 2)
        assert _laeufe(sp, a)["umsetzung:1"] is LaufZustand.WARTEND
    else:
        assert (neu.schritt, neu.plan) == ("f-wege", None)
        assert _laeufe(sp, a)["f-wege"] is LaufZustand.WARTEND
    # Ein Weg, zu dem `f-validieren` keinen Fixplan geliefert hat, wird abgelehnt (A81).
    d2, sp2, a2 = _neu("f-freigabe")
    _fixplan_lauf(sp2, a2, weg)
    anderer = "strukturell" if weg == "minimal" else "minimal"
    if entscheidung == "freigeben":
        with pytest.raises(Abgelehnt):
            d2.handergebnis(LEITUNG, a2.id, _schein("f-freigabe", weg=anderer), nutzer="anna")


# --- Verzeichnis der Fälle ----------------------------------------------------------------------

BASIS: dict[str, Fall] = {
    "chat-nachricht": _fall_chat_nachricht,
    "chat-entwurf": _fall_chat_entwurf,
    "triage": _fall_triage,
    "erkundung": _fall_erkundung,
    "planentwurf": _fall_planentwurf,
    "plan-review": _fall_plan_review,
    "entscheidungen": _fall_entscheidungen,
    "plankorrektur": _fall_plankorrektur,
    "plan-freigabe": _fall_plan_freigabe,
    "umsetzung": _fall_umsetzung,
    "pruefungen": _fall_pruefungen,
    "audit": _fall_audit,
    "diff-review": _fall_diff_review,
    "befunde": _fall_befunde,
    "befund-linse": _fall_befund_linse,
    "pull-request": _fall_pull_request,
    "deploy-integration": lambda: _deploy("deploy-integration", True),
    "deploy-live": lambda: _deploy("deploy-live", True),
    "rueckblick": _fall_rueckblick,
    "f-sammeln": _fall_f_sammeln,
    "f-ursache": _fall_f_ursache,
    "f-wege": _fall_f_wege,
    "f-validieren": _fall_f_validieren,
    "f-freigabe": _fall_f_freigabe,
}

# Felder mit Aufzählung oder Wahrheitswert, die die Wirkung bestimmen: ein Fall je Wert.
# Schlüssel (Ordner, Feldpfad), Wert: Fall je Wert des Felds. Die Werte der Aufzählung kommen aus
# dem Schema, der Wert `True`/`False` gilt für Wahrheitswerte.
WIRKUNGSFELDER: dict[tuple[str, str], Callable[[Any], None]] = {
    ("triage", "klasse"): lambda w: _fall_triage(klasse=w),
    ("triage", "sperrliste[]"): lambda w: _fall_triage(sperrliste=(w,)),
    ("chat-entwurf", "art"): lambda w: _fall_chat_entwurf(
        {"aufgabe": "antwort.json", "epic": "antwort.epic.json"}[w]
    ),
    ("plan-freigabe", "entscheidung"): lambda w: _fall_plan_freigabe(
        {"freigeben": "antwort.json", "zurueckweisen": "antwort.zurueckweisen.json"}[w]
    ),
    ("f-freigabe", "entscheidung"): lambda w: _fall_f_freigabe(entscheidung=w),
    ("f-freigabe", "weg"): lambda w: _fall_f_freigabe(weg=w),
    ("f-validieren", "validierungen[].art"): lambda w: _fall_f_freigabe(weg=w),
    ("f-ursache", "absicht"): lambda w: _fall_f_ursache(w),
    ("pruefungen", "bestanden"): lambda w: _fall_pruefungen(bestanden=w, sperrend=True),
    ("pruefungen", "pruefungen[].bestanden"): lambda w: _fall_pruefungen(bestanden=w),
    ("pruefungen", "pruefungen[].sperrend"): lambda w: _fall_pruefungen(
        bestanden=False, sperrend=w
    ),
    ("pruefungen", "sperrliste[]"): lambda w: _fall_pruefungen(sperrliste=(w,)),
    ("deploy-integration", "bestanden"): lambda w: _deploy("deploy-integration", w),
    ("deploy-live", "bestanden"): lambda w: _deploy("deploy-live", w),
}

_GEMEINSAM_PLAN = "Plan: die Kette gibt ihn nur weiter (`plan_entwurf`, `plan`), liest kein Feld"
_GEMEINSAM_BEFUND = (
    "Befund: B1 speichert die Befunde bei der Annahme (`Speicher.befund_anlegen`), die Kette liest "
    "keines dieser Felder, die Belegprüfung liest `pruefung.art` (test_befund)"
)
# Felder mit Aufzählung oder Wahrheitswert ohne Einfluss auf die Kette, je mit Grund.
KEIN_EINFLUSS: dict[tuple[str, str], str] = {
    ("_gemeinsam/plan", "mechanismus_heute.urteil"): _GEMEINSAM_PLAN,
    ("_gemeinsam/plan", "behauptungen[].pruefung.art"): _GEMEINSAM_PLAN,
    ("_gemeinsam/plan", "schritte[].art"): _GEMEINSAM_PLAN,
    ("_gemeinsam/plan", "schritte[].beweis.erwartet"): _GEMEINSAM_PLAN,
    ("_gemeinsam/plan", "akzeptanzkriterien[].beweis.erwartet"): _GEMEINSAM_PLAN,
    ("_gemeinsam/plan", "sperrliste[]"): _GEMEINSAM_PLAN,
    ("_gemeinsam/befund", "art"): _GEMEINSAM_BEFUND,
    ("_gemeinsam/befund", "schwere"): _GEMEINSAM_BEFUND,
    ("_gemeinsam/befund", "pruefung.art"): _GEMEINSAM_BEFUND,
    ("befund-linse", "urteil"): "Keine Zeile in 03; die Abwägung der Linsen gehört zu B6",
    ("befunde", "befunde[].status"): "Die Kette liest die Stati der Sätze, nicht diese Liste",
    ("befunde", "befunde[].linsen[].linse"): "Die Kette liest die Stati der Sätze",
    ("erkundung", "treffer[].passung"): "03 §5: nur weiter zu `planentwurf`",
    ("erkundung", "urteil"): "03 §5: nur weiter zu `planentwurf`",
    ("f-ursache", "kandidaten[].pruefung.art"): "Belegprüfung der Kandidaten (05 §7), nicht Kette",
    ("f-validieren", "validierungen[].konsumenten[].betroffen"): "03 §5: nur Fixplan je Weg",
    ("f-wege", "wege[].art"): "03 §5: nur weiter zu `f-validieren`",
    ("deploy-integration", "vorpruefungen[].bestanden"): "`bestanden` oben fasst sie zusammen",
    ("deploy-integration", "vorpruefungen[].sperrend"): "`bestanden` oben fasst sie zusammen",
    ("deploy-live", "vorpruefungen[].bestanden"): "`bestanden` oben fasst sie zusammen",
    ("deploy-live", "vorpruefungen[].sperrend"): "`bestanden` oben fasst sie zusammen",
}


# Gefundene Fehler im Kern, die der Orchestrator entscheidet (kein Eingriff in `src/` in A4c).
# `strict`: Sobald der Fehler behoben ist, scheitert der Fall und die Marke muss weg.
BEKANNT: dict[tuple[str, str, Any], pytest.MarkDecorator] = {}


def _felder(s: Any, pfad: str = "") -> list[tuple[str, list[Any]]]:
    """Alle Felder mit Aufzählung (`enum`) oder Wahrheitswert samt ihren Werten. `$einbinden`
    wird nicht verfolgt: die gemeinsamen Schemata kommen einzeln dran."""
    gefunden: list[tuple[str, list[Any]]] = []
    if not isinstance(s, dict):
        return gefunden
    if isinstance(s.get("enum"), list):
        gefunden.append((pfad, list(s["enum"])))
    if s.get("type") == "boolean":
        gefunden.append((pfad, [True, False]))
    for name, kind in s.get("properties", {}).items():
        gefunden += _felder(kind, f"{pfad}.{name}" if pfad else name)
    if "items" in s:
        gefunden += _felder(s["items"], f"{pfad}[]")
    return gefunden


def _alle_felder() -> list[tuple[str, str, list[Any]]]:
    ergebnis = [(o, p, w) for o in _ordner() for p, w in _felder(_roh(o))]
    for name, s in sorted(_gemeinsam().items()):
        ergebnis += [(f"_gemeinsam/{name}", p, w) for p, w in _felder(s)]
    return ergebnis


def _wert_faelle() -> list[Any]:
    faelle = []
    for (ordner, pfad), _ in sorted(WIRKUNGSFELDER.items()):
        werte = next((w for o, p, w in _alle_felder() if (o, p) == (ordner, pfad)), [])
        for w in werte:
            marken = [BEKANNT[(ordner, pfad, w)]] if (ordner, pfad, w) in BEKANNT else []
            faelle.append(pytest.param(ordner, pfad, w, id=f"{ordner}:{pfad}={w}", marks=marken))
    return faelle


# --- Tests --------------------------------------------------------------------------------------


@pytest.mark.parametrize("ordner", _ordner())
def test_schritt_hat_fall(ordner: str) -> None:
    """Jeder Schritt unter `schritte/` hat einen Fall, der eine schemagültige Ausgabe über den
    Dienst bis zur Wirkung führt. Ein neuer Schritt ohne Fall scheitert hier mit seinem Namen."""
    assert ordner in BASIS, f"Schritt {ordner!r} hat keinen Fall in test_schritte_schemagerecht.py"
    BASIS[ordner]()


def test_kein_fall_ohne_schritt() -> None:
    """Ein Fall ohne Ordner unter `schritte/` ist verwaist (Schritt umbenannt oder entfernt)."""
    assert sorted(set(BASIS) - set(_ordner())) == []


@pytest.mark.parametrize(("ordner", "pfad", "wert"), _wert_faelle())
def test_wert_des_wirkungsfelds(ordner: str, pfad: str, wert: Any) -> None:
    """Je Wert eines Felds, das die Wirkung bestimmt, läuft die Ausgabe bis zur Wirkung."""
    WIRKUNGSFELDER[(ordner, pfad)](wert)


def test_jedes_wirkungsfeld_steht_im_schema() -> None:
    """Ein Feld in `WIRKUNGSFELDER`, das das Schema nicht (mehr) kennt, hat keine Werte."""
    vorhanden = {(o, p) for o, p, _ in _alle_felder()}
    assert sorted(set(WIRKUNGSFELDER) - vorhanden) == []


def test_jedes_feld_mit_aufzaehlung_ist_entschieden() -> None:
    """Ein neues Feld mit Aufzählung oder Wahrheitswert steht entweder in `WIRKUNGSFELDER`
    (ein Fall je Wert) oder mit Grund in `KEIN_EINFLUSS`. Sonst scheitert dieser Test mit dem
    Namen des Felds."""
    offen = [
        f"{o}:{p}"
        for o, p, _ in _alle_felder()
        if (o, p) not in WIRKUNGSFELDER and (o, p) not in KEIN_EINFLUSS
    ]
    assert offen == []
    veraltet = set(KEIN_EINFLUSS) - {(o, p) for o, p, _ in _alle_felder()}
    assert sorted(veraltet) == []


def _scheine() -> list[Any]:
    # `folge.json` sind Folgeantworten der Arbeitsschleife (Werkzeugaufrufe), kein Schema-Ausgang.
    return [
        pytest.param(p.parent.name, p.name, id=f"{p.parent.name}/{p.name}")
        for p in sorted(SCHEIN.glob("*/*.json"))
        if not p.name.startswith("folge") and p.parent.name != "erkundung"  # Teile: `_erkundung`
    ]


@pytest.mark.parametrize(("ordner", "datei"), _scheine())
def test_schein_ausgabe_ist_schemagueltig(ordner: str, datei: str) -> None:
    """Jede Schein-Ausgabe ist gegen das aufgelöste Schema ihres Schritts gültig."""
    assert (SCHRITTE / ordner / "schema.json").is_file(), f"{ordner}: kein Schritt"
    _gueltig(ordner, _datei(ordner, datei))


def test_aufgeloestes_schema_prueft_die_gemeinsamen_teile() -> None:
    """Das Rohschema von `planentwurf` besteht nur aus dem Verweis und ließe alles durch. Das
    aufgelöste Schema weist eine leere Ausgabe ab."""
    assert schema.validieren(_roh("planentwurf"), {}) == []
    assert schema.validieren(_aufgeloest("planentwurf"), {}) != []
