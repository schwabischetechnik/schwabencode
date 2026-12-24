# SPDX-License-Identifier: EUPL-1.2
"""B1, A4k-2a bis A4k-3b: Modellprofil und Kennung gegen die Unterläufe (A187, A188), Nacharbeit
als Liste (A189), `begonnen_am` und überfällige Läufe (A190), `fehler`, Benachrichtigung bei
Fehlschlag, `pr_nr` beim Merge und Vorbelegung der Folgeaufgabe (A191, A192)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from schwabencode_kern.definition import PROFILE
from schwabencode_kern.dienst import (
    Abgelehnt,
    Akteur,
    Dienst,
    nacharbeit_aus_pruefungen,
    ueberfaellige_laeufe,
)
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befund_fuer, befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {"erkundung", "f-sammeln", "planentwurf", "umsetzung:1", "umsetzung:n1", "umsetzung:n2"}
)

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40
FRUEHER = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)  # keine Uhr im Dienst: weit vor jetzt
PLAN_1 = {**voll("planentwurf"), "schritte": voll("planentwurf")["schritte"][:1]}


def _neu(schritt: str, **kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _laeufe(sp: MemSpeicher, a: Aufgabe, schritt: str) -> list[Lauf]:
    return [x for x in sp.laeufe(a.id) if x.schritt == schritt]


def _laufend(sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=LaufZustand.LAEUFT,
            runde=a.durchgang,
            **kw,
        )
    )


# --- A4k-2a: Modellprofil, Kennung gegen die Unterläufe --------------------------------------


def test_lauf_starten_traegt_das_gewaehlte_modellprofil() -> None:
    d, sp, a = _neu("erkundung")
    with pytest.raises(Abgelehnt, match="Modellprofil fehlt"):
        d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil=" ")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    assert [x.modellprofil for x in _laeufe(sp, a, "erkundung")] == ["klein"]


def test_neu_starten_nimmt_ein_anderes_modellprofil() -> None:
    d, sp, a = _neu("erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    d.neu_starten(ENTW, a.id, nutzer="anna", modellprofil="pruefer")
    laeufe = _laeufe(sp, a, "erkundung")
    assert [(x.zustand, x.modellprofil) for x in laeufe] == [
        (LaufZustand.ABGEBROCHEN, "klein"),
        (LaufZustand.WARTEND, "pruefer"),
    ]


def test_vorgabe_lauf_nimmt_das_profil_der_definition_programm_keins() -> None:
    d, sp, a = _neu("erkundung")
    d.handergebnis(LEITUNG, a.id, voll("erkundung"), nutzer="anna")  # weiter zu planentwurf
    (entwurf,) = _laeufe(sp, a, "planentwurf")
    assert entwurf.modellprofil == d._profil("planentwurf") and entwurf.modellprofil in PROFILE
    d2, sp2, b = _neu("pruefungen", kopf_commit=KOPF)
    d2.lauf_starten(ENTW, b.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="klein")
    assert [x.modellprofil for x in _laeufe(sp2, b, "pruefungen")] == [""]


@pytest.mark.parametrize(
    ("nacharbeit", "erlaubt", "abgelehnt"),
    [
        # `umsetzung:hand` entsteht nur über handergebnis (K7, A295): test_handumsetzung.
        (0, ["umsetzung:1"], ["umsetzung:2", "umsetzung:n1", "umsetzung"]),
        (2, ["umsetzung:n1", "umsetzung:n2"], ["umsetzung:1", "umsetzung:n3"]),
    ],
)
def test_kennung_wird_gegen_die_unterlaeufe_des_schritts_geprueft(
    nacharbeit: int, erlaubt: list[str], abgelehnt: list[str]
) -> None:
    schritte = nacharbeit_aus_pruefungen([])[:1] * nacharbeit
    for kennung in abgelehnt:
        d, sp, a = _neu("umsetzung", plan=PLAN_1, nacharbeit=schritte)
        with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
            d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", kennung=kennung, modellprofil="k")
    for kennung in erlaubt:
        d, sp, a = _neu("umsetzung", plan=PLAN_1, nacharbeit=schritte)
        d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", kennung=kennung, modellprofil="k")
        assert [x.schritt for x in sp.laeufe(a.id)] == [kennung]


def test_chat_kennt_nur_seine_beiden_unterlaeufe() -> None:
    d, sp, a = _neu("chat")
    with pytest.raises(Abgelehnt, match="nicht erwartet"):
        d.ueberspringen(ENTW, a.id, "kein Chat", nutzer="anna", kennung="chat:sonstwas")


# --- A4k-2b: Nacharbeit als Liste ------------------------------------------------------------


def test_nacharbeit_aus_belegten_befunden_ist_die_liste_der_planschritte() -> None:
    d, sp, a = _neu("befunde", kopf_commit=KOPF, durchgang=1)
    liste = befunde_liste(belegt=2, offen=0)
    befunde_aufbauen(sp, a, liste, mit_stati=True)
    lauf = _laufend(sp, a, "befunde", LaufArt.PROGRAMM)
    d.lauf_ergebnis(a.id, lauf.id, voll("befunde", befunde=liste))
    neu = sp.aufgaben[a.id]
    assert neu.schritt == "umsetzung"
    assert [(s["nr"], s["ziel"], s["dateien"]) for s in neu.nacharbeit] == [
        (i + 1, befund_fuer(i).titel, [befund_fuer(i).datei]) for i in range(2)
    ]
    assert {s["beweis"]["befehl"] for s in neu.nacharbeit} == {"test"}
    assert [x.schritt for x in sp.laeufe(a.id) if x.zustand is LaufZustand.WARTEND] == [
        "umsetzung:n1"
    ]


def _pruefung(name: str, art: str, sperrend: bool = True) -> dict[str, Any]:
    return {
        "name": name,
        "art": art,
        "sperrend": sperrend,
        "bestanden": False,
        "exit_code": 1,
        "ausgabe": f"{name} gescheitert",
        "treffer": [],
    }


def test_nacharbeit_aus_gescheiterten_pruefungen_je_sperrender_pruefung() -> None:
    d, sp, a = _neu("pruefungen", kopf_commit=KOPF, durchgang=1)
    lauf = _laufend(sp, a, "pruefungen", LaufArt.PROGRAMM)
    pruefungen = [
        _pruefung("lint", "befehl"),
        _pruefung("geheimnisse", "muster"),
        _pruefung("zusatz", "befehl", sperrend=False),
    ]
    ausgabe = voll("pruefungen", commit=KOPF, bestanden=False, pruefungen=pruefungen)
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    neu = sp.aufgaben[a.id]
    assert neu.schritt == "umsetzung"
    assert [(s["ziel"], s["aenderung"], s["beweis"]["befehl"]) for s in neu.nacharbeit] == [
        ("Prüfung lint bestehen", "lint gescheitert", "lint"),
        ("Prüfung geheimnisse bestehen", "geheimnisse gescheitert", "test"),
    ]


def test_nacharbeit_im_pruefungsweg_ist_nie_leer() -> None:
    assert [s["ziel"] for s in nacharbeit_aus_pruefungen([])] == ["Prüfungen bestehen"]


# --- A4k-3a: begonnen_am ---------------------------------------------------------------------


def test_lauf_begonnen_setzt_begonnen_am_aus_dem_parameter() -> None:
    d, sp, a = _neu("erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    (lauf,) = _laeufe(sp, a, "erkundung")
    assert d.lauf_begonnen(a.id, lauf.id, FRUEHER)
    assert _laeufe(sp, a, "erkundung")[0].begonnen_am == FRUEHER


@pytest.mark.parametrize(
    ("zustand", "begonnen", "sekunden", "ueberfaellig"),
    [
        (LaufZustand.LAEUFT, FRUEHER, 60 + 120, False),  # genau an der Grenze: nicht älter
        (LaufZustand.LAEUFT, FRUEHER, 60 + 121, True),
        (LaufZustand.LAEUFT, None, 0, True),
        (LaufZustand.WARTEND, FRUEHER, 10_000, False),
        (LaufZustand.ERGEBNIS, FRUEHER, 10_000, False),
    ],
)
def test_ueberfaellige_laeufe(
    zustand: LaufZustand, begonnen: datetime | None, sekunden: int, ueberfaellig: bool
) -> None:
    lauf = Lauf(id=1, aufgabe_id=1, schritt="erkundung", art=LaufArt.KI, zustand=zustand)
    lauf = Lauf(**{**lauf.__dict__, "begonnen_am": begonnen})
    jetzt = FRUEHER + timedelta(seconds=sekunden)
    assert ueberfaellige_laeufe([lauf], jetzt, lambda kennung: 60) == (
        (lauf,) if ueberfaellig else ()
    )


# --- A4k-3b: fehler, Benachrichtigung, Merge, Folgeaufgabe -----------------------------------


def test_lauf_fehlgeschlagen_setzt_fehler_und_benachrichtigt_den_ausloeser() -> None:
    d, sp, a = _neu("erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    (lauf,) = _laeufe(sp, a, "erkundung")
    d.lauf_begonnen(a.id, lauf.id, FRUEHER)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "Zeit")
    (neu,) = _laeufe(sp, a, "erkundung")
    assert (neu.zustand, neu.fehler, neu.grund) == (LaufZustand.FEHLGESCHLAGEN, "Zeit", "")
    assert [(m.art, m.rolle, m.text, m.nutzer) for _, m in sp.meldungen] == [
        ("lauf_fehlgeschlagen", Rolle.ENTWICKLER, "Zeit", "anna")
    ]


@pytest.mark.parametrize(
    ("schritt", "rolle"), [("deploy-integration", Rolle.ENTWICKLER), ("deploy-live", Rolle.LEITUNG)]
)
def test_deploy_ohne_bestanden_setzt_fehler_speichert_die_ausgabe_und_belegt_folgeaufgabe_vor(
    schritt: str, rolle: Rolle
) -> None:
    d, sp, a = _neu(schritt, kopf_commit=KOPF, merge_commit=MERGE, durchgang=1)
    lauf = _laufend(sp, a, schritt, LaufArt.PROGRAMM, eingabe={"commit": MERGE})
    gemeldet = voll(schritt, bestanden=False, deploy_exit=3, smoke_exit=None)
    d.lauf_ergebnis(a.id, lauf.id, gemeldet)
    (neu,) = _laeufe(sp, a, schritt)
    assert neu.zustand is LaufZustand.FEHLGESCHLAGEN and neu.grund == ""
    assert neu.fehler == "bestanden ist nicht wahr (deploy_exit 3)"
    assert neu.ausgabe == {**gemeldet, "commit": MERGE}
    assert [(m.art, m.rolle) for _, m in sp.meldungen] == [("lauf_fehlgeschlagen", rolle)]
    folge = d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    issue = [z for z in sp.outbox_zeilen(folge.id) if z.aktion == "issue_anlegen"]
    # A4r-3 (A273, A275): das Issue trägt jetzt auch den Titel der Folgeaufgabe.
    titel = f"{schritt} von Aufgabe {a.id} gescheitert"
    assert [z.daten for z in issue] == [{"titel": titel, "beschreibung": neu.fehler}]


def test_pr_gemergt_setzt_merge_commit_und_behaelt_pr_nr_an_der_aufgabe() -> None:
    # A1007: `pr_nr` setzt das Ergebnis des PR-Laufs (10 §1 Z.15), der Merge behält sie.
    d, sp, a = _neu("pull-request", kopf_commit=KOPF, durchgang=1, pr_nr=42)
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="pull-request",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.durchgang,
            ausgabe=voll("pull-request", pr_nr=42),
        )
    )
    with pytest.raises(Abgelehnt):  # ein Merge ohne Commit ändert nichts
        d.pr_gemergt(a.id, "", 42, kopf=sp.aufgaben[a.id].kopf_commit)
    d.pr_gemergt(a.id, MERGE, 42, kopf=sp.aufgaben[a.id].kopf_commit)
    neu = sp.aufgaben[a.id]
    assert (neu.pr_nr, neu.merge_commit) == (42, MERGE)
