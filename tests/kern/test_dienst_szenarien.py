"""Dienst: Szenarien je Ereignis (03 §8), Zustände direkt im Speicher aufgebaut."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.befund import BefundSatz, Status, Wahl
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    Rolle,
)
from tests.hilfen.ausgabe import nacharbeit, voll
from tests.hilfen.befunde import befund_fuer, befunde_aufbauen, befunde_liste
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import MemSpeicher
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
        "diff-review:2",
        "erkundung",
        "f-sammeln",
        "f-wege",
        "planentwurf",
        "plankorrektur",
        "rueckblick",
        "triage",
        "umsetzung:1",
        "umsetzung:n1",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
LESER = Akteur(Rolle.LESER)
KOPF = "k" * 40
MERGE = "m" * 40
WURZEL = Path(__file__).resolve().parents[2]


def _schema(schritt: str) -> dict[str, Any]:
    pfad = WURZEL / "schritte" / schritt / "schema.json"
    return json.loads(pfad.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _neu() -> tuple[Dienst, MemSpeicher]:
    sp = MemSpeicher()
    return Dienst(sp, ki_wege=KI_WEGE), sp


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _lauf(
    sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, zustand: LaufZustand, **kw: Any
) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def test_chat_bis_zur_triage_und_zurueckweisung() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Bitte Login bauen")
    with pytest.raises(Abgelehnt):
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber"
        )  # im Chat gilt chat_entwurf
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")  # ein Entwurf läuft schon
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, voll("chat"))
    d.zurueckweisen(ENTW, a.id, "zu knapp", nutzer="anna", lauf_id=lauf.id)
    assert sp.aufgaben[a.id].schritt == "chat"
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    neu = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, neu.id, BEGINN)
    d.lauf_ergebnis(a.id, neu.id, voll("chat"))
    d.annehmen(ENTW, a.id, neu.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "triage"
    assert any(z.aktion == "issue_anlegen" for z in sp.outbox[a.id])


def test_neu_starten_ersetzt_den_laufenden_lauf() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    with pytest.raises(Abgelehnt):
        d.neu_starten(LEITUNG, a.id, nutzer="anna", modellprofil="schreiber")  # nichts läuft
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    with pytest.raises(Abgelehnt):
        d.lauf_starten(
            LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber"
        )  # läuft schon
    with pytest.raises(Abgelehnt):
        d.lauf_starten(LEITUNG, a.id, LaufArt.MENSCH, nutzer="anna", modellprofil="schreiber")
    erster = sp.laeufe(a.id)[-1]
    d.neu_starten(LEITUNG, a.id, nutzer="anna", modellprofil="schreiber")
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.ABGEBROCHEN
    assert sp.laeufe(a.id)[-1].id != erster.id


def test_start_und_handergebnis_fallen_bei_falschem_schritt_ab() -> None:
    d, sp = _neu()
    deploy = _bei(sp, "deploy-live")
    with pytest.raises(Abgelehnt):
        d.lauf_starten(
            LEITUNG, deploy.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="schreiber"
        )
    with pytest.raises(Abgelehnt):
        d.handergebnis(LEITUNG, deploy.id, voll("deploy-live"), nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.lauf_starten(
            LEITUNG,
            deploy.id,
            LaufArt.KI,
            nutzer="anna",
            modellprofil="schreiber",
            kennung="erkundung",
        )  # nicht aktuell
    pruef = _bei(sp, "pruefungen")
    with pytest.raises(Abgelehnt):
        d.handergebnis(
            LEITUNG, pruef.id, voll("pruefungen"), nutzer="anna"
        )  # Art mensch nicht erlaubt


def test_freigabe_fuehrt_zur_umsetzung_und_zurueckweisung_zur_korrektur() -> None:
    d, sp = _neu()
    a = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1, 2]}, plan_runde=1)
    with pytest.raises(Abgelehnt):
        d.zurueckweisen(LEITUNG, a.id, " ", nutzer="anna")
    d.zurueckweisen(LEITUNG, a.id, "unvollständig", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "plankorrektur"
    freigabe = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1, 2]})
    d.handergebnis(LEITUNG, freigabe.id, voll("plan-freigabe"), nutzer="anna")
    neu = sp.aufgaben[freigabe.id]
    assert (neu.schritt, neu.durchgang, neu.plan) == ("umsetzung", 1, {"schritte": [1, 2]})
    assert sp.laeufe(freigabe.id)[-1].schritt == "umsetzung:1"
    nichts = _bei(sp, "triage")
    with pytest.raises(Abgelehnt):
        d.zurueckweisen(
            LEITUNG, nichts.id, "Grund", nutzer="anna"
        )  # ohne Lauf nichts zurückzuweisen


def test_handergebnis_mit_entscheidung_zurueckweisen_wirkt_als_zurueckweisung() -> None:
    d, sp = _neu()
    a = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1]}, plan_runde=1)
    for ausgabe in (
        {"entscheidung": "zurueckweisen", "grund": None, "plan": None},
        {"entscheidung": "zurueckweisen", "grund": "  ", "plan": None},
    ):
        with pytest.raises(Abgelehnt):
            d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
        assert sp.aufgaben[a.id].schritt == "plan-freigabe"
    d.handergebnis(
        LEITUNG,
        a.id,
        {"entscheidung": "zurueckweisen", "grund": "zu grob", "plan": None},
        nutzer="anna",
    )
    neu = sp.aufgaben[a.id]
    assert (neu.schritt, neu.plan_grenze, neu.plan_runde) == ("plankorrektur", 3, 1)
    zurueck = [x for x in sp.laeufe(a.id) if x.zustand is LaufZustand.ZURUECKGEWIESEN]
    assert [x.grund for x in zurueck] == ["zu grob"]
    f = _bei(sp, "f-freigabe", plan_entwurf={"schritte": [1]})
    with pytest.raises(Abgelehnt):
        d.handergebnis(
            LEITUNG,
            f.id,
            voll("f-freigabe", entscheidung="zurueckweisen", weg="minimal", grund=None, plan=None),
            nutzer="anna",
        )
    d.handergebnis(
        LEITUNG,
        f.id,
        {"entscheidung": "zurueckweisen", "weg": "minimal", "grund": "anderer Weg", "plan": None},
        nutzer="anna",
    )
    assert sp.aufgaben[f.id].schritt == "f-wege"
    zurueck_f = [x for x in sp.laeufe(f.id) if x.zustand is LaufZustand.ZURUECKGEWIESEN]
    assert [x.grund for x in zurueck_f] == ["anderer Weg"]
    g = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1]})
    d.handergebnis(
        LEITUNG, g.id, {"entscheidung": "freigeben", "grund": None, "plan": None}, nutzer="anna"
    )
    assert sp.aufgaben[g.id].schritt == "umsetzung"


def test_plan_review_zaehlt_belegte_befunde_der_aktuellen_plan_runde() -> None:
    # `belegt` ist nie ein Feld der KI-Ausgabe (Schema plan-review): der Dienst zählt die
    # gespeicherten Befunde der aktuellen plan_runde mit Status belegt (05 §7).
    for stati, ziel in (
        ((("belegt", 1), ("vermutet", 1)), "plankorrektur"),
        ((("vermutet", 1), ("widerlegt", 1), ("belegt", 2)), "plan-freigabe"),
        ((), "plan-freigabe"),
    ):
        d, sp = _neu()
        a = _bei(sp, "entscheidungen", plan_runde=1)
        # Ein belegter Code-Satz in der gelesenen Runde (`a.plan_runde`): zählt nicht mit.
        sp.befund_anlegen(
            BefundSatz(
                a.id,
                0,
                (),
                "code-0",
                a.plan_runde,
                "audit:logik",
                befund_fuer(9),
                None,
                Status.BELEGT,
            )
        )
        for i, (status, runde) in enumerate(stati):
            sp.befund_anlegen(
                BefundSatz(
                    a.id,
                    0,
                    (),
                    f"plan-{i}",
                    runde,
                    "plan-review",
                    befund_fuer(i),
                    None,
                    Status(status),
                )
            )
        d.handergebnis(LEITUNG, a.id, {"antworten": []}, nutzer="anna")
        assert sp.aufgaben[a.id].schritt == ziel, stati


@pytest.mark.parametrize(
    ("schritt", "art", "danach"),
    [("deploy-integration", "int", "deploy-live"), ("deploy-live", "live", "rueckblick")],
)
def test_deploy_ergebnis_gilt_nur_mit_bestanden_true(schritt: str, art: str, danach: str) -> None:
    # 10 §3 Z.97–98: nur `bestanden = true` wird angenommen und setzt stand_commit
    # schemagültig: ohne `bestanden = true` bleibt nur `false`, mit je einem Grund (Exit-Code)
    for ausgabe in (
        voll(schritt, bestanden=False, commit=MERGE),
        voll(schritt, bestanden=False, deploy_exit=1, commit=MERGE),
        voll(schritt, bestanden=False, smoke_exit=1, commit=MERGE),
    ):
        d, sp = _neu()
        a = _bei(sp, schritt, kopf_commit=KOPF, merge_commit=MERGE)
        lauf = _lauf(sp, a, schritt, LaufArt.PROGRAMM, LaufZustand.LAEUFT, commit=MERGE)
        d.lauf_ergebnis(a.id, lauf.id, ausgabe)
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.FEHLGESCHLAGEN, ausgabe
        # 10 §4 Punkt 6: nur wenn deploy.sh gelang und allein der Smoke-Test scheiterte, liegt
        # der Stand auf der Umgebung, mit `smoke_gescheitert`.
        nur_smoke = ausgabe["deploy_exit"] == 0
        erwartet = [(a.id, art, MERGE)] if nur_smoke else []
        assert sp.aufgaben[a.id].schritt == schritt and sp.stand_commits == erwartet, ausgabe
        assert sp.smoke_gescheitert == ({art: True} if nur_smoke else {}), ausgabe
    d, sp = _neu()
    a = _bei(sp, schritt, kopf_commit=KOPF, merge_commit=MERGE)
    lauf = _lauf(sp, a, schritt, LaufArt.PROGRAMM, LaufZustand.LAEUFT, commit=MERGE)
    gut = json.loads((WURZEL / "tests/hilfen/schein" / schritt / "antwort.json").read_text("utf-8"))
    gut["commit"] = MERGE
    assert schema.validieren(_schema(schritt), gut) == []
    d.lauf_ergebnis(a.id, lauf.id, gut)
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.ANGENOMMEN
    assert sp.stand_commits == [(a.id, art, MERGE)] and sp.smoke_gescheitert == {art: False}
    assert sp.aufgaben[a.id].schritt == danach


def test_annehmen_prueft_lauf_und_schritt() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    with pytest.raises(Abgelehnt):
        d.annehmen(LEITUNG, a.id, 99, nutzer="anna")  # fremder Lauf
    lauf = _lauf(sp, a, "erkundung", LaufArt.KI, LaufZustand.LAEUFT, ausgabe=voll("erkundung"))
    with pytest.raises(Abgelehnt):
        d.annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")  # noch kein Ergebnis
    with pytest.raises(Abgelehnt):
        d.zurueckweisen(LEITUNG, a.id, "Grund", nutzer="anna", lauf_id=lauf.id)
    frei = _bei(sp, "plan-freigabe")
    ki = _lauf(
        sp, frei, "plan-freigabe", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=voll("plan-freigabe")
    )
    with pytest.raises(Abgelehnt):
        d.annehmen(LEITUNG, frei.id, ki.id, nutzer="anna")  # Freigabe nur durch einen Menschen


def test_ueberspringen_je_schritt_und_recht() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    with pytest.raises(Abgelehnt):
        d.ueberspringen(LEITUNG, a.id, " ", nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.ueberspringen(LESER, a.id, "Eilt", nutzer="anna")
    d.ueberspringen(ENTW, a.id, "bekannt", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "planentwurf"
    nie = _bei(sp, "triage")
    with pytest.raises(Abgelehnt):
        d.ueberspringen(LEITUNG, nie.id, "Eilt", nutzer="anna")
    gesperrt = _bei(sp, "plan-review", sperrliste=("auth",))
    with pytest.raises(Abgelehnt):
        d.ueberspringen(LEITUNG, gesperrt.id, "Eilt", nutzer="anna")
    review = _bei(sp, "plan-review")
    with pytest.raises(Abgelehnt):
        d.ueberspringen(
            ENTW, review.id, "Eilt", nutzer="anna"
        )  # Prüfung überspringt nur die Leitung
    d.ueberspringen(LEITUNG, review.id, "Eilt", nutzer="anna")
    assert sp.aufgaben[review.id].schritt == "entscheidungen"
    umsetzung = _bei(sp, "umsetzung")
    with pytest.raises(Abgelehnt):
        d.ueberspringen(LEITUNG, umsetzung.id, "Eilt", nutzer="anna")


def test_ueberspringen_von_unterlaeufen_der_reihe_nach() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.TRIVIAL, durchgang=1)
    d.ueberspringen(LEITUNG, a.id, "Eilt", nutzer="anna")
    d.ueberspringen(LEITUNG, a.id, "Eilt", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "befunde"  # diff-review trivial übersprungen
    with pytest.raises(Abgelehnt):
        d.ueberspringen(
            LEITUNG, a.id, "Eilt", nutzer="anna", kennung="audit:logik"
        )  # nicht mehr aktuell
    live = _bei(sp, "deploy-live")
    d.ueberspringen(LEITUNG, live.id, "kein Live", nutzer="anna")
    assert sp.aufgaben[live.id].schritt == "rueckblick"


def _deploy_bereit(sp: MemSpeicher) -> Aufgabe:
    a = _bei(sp, "deploy-integration", kopf_commit=KOPF, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=KOPF)
    _lauf(sp, a, "pull-request", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    return a


def test_deploy_ausloesen_rechte_und_vorpruefung() -> None:
    d, sp = _neu()
    kein = _bei(sp, "erkundung")
    with pytest.raises(Abgelehnt):
        d.deploy_ausloesen(LEITUNG, kein.id, nutzer="anna")
    a = _deploy_bereit(sp)
    with pytest.raises(Abgelehnt):
        d.deploy_ausloesen(LESER, a.id, nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.deploy_ausloesen(
            LEITUNG, a.id, nutzer="anna", uebersteuern_grund=" "
        )  # Übersteuern braucht einen Grund
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], merge_im_hauptzweig=False))
    with pytest.raises(Abgelehnt):
        d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")  # Vorprüfung sperrt
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], merge_im_hauptzweig=True))
    sp.gesperrte_umgebungen.clear()
    d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")
    assert sp.gesperrte_umgebungen == ["int"]  # A1692: V5 unter der Sperre der Umgebung
    lauf = sp.laeufe(a.id)[-1]
    assert (lauf.schritt, lauf.art) == ("deploy-integration", LaufArt.PROGRAMM)
    # Der Commit steht nur in der Ausgabe (02). Der Commit eines wartenden Deploy-Laufs gehört
    # nach 02 in `eingabe`, Entscheidung des Leitstands offen.
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, voll("deploy-integration", commit=MERGE))
    assert sp.laeufe(a.id)[-1].ausgabe["commit"] == MERGE


def test_eingabe_fuer_nicht_ki_lauf_wird_abgelehnt() -> None:
    """A96: Pakete gibt es nur für KI-Läufe. Eine `eingabe` für einen Deploy-Lauf der Art
    `programm` wird abgelehnt und ändert nichts; R4 liest den Commit weiter aus seiner `eingabe`."""
    d, sp = _neu()
    a = _deploy_bereit(sp)
    d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    vorher = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt, match="nur für KI-Läufe"):
        d.lauf_ergebnis(a.id, lauf.id, voll("deploy-integration", commit=MERGE), [{"fremd": 1}])
    assert sp.laeufe(a.id) == vorher
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.LAEUFT
    assert sp.laeufe(a.id)[-1].eingabe == {"commit": MERGE}


def test_deploy_fehlschlag_erlaubt_folgeaufgabe() -> None:
    d, sp = _neu()
    a = _deploy_bereit(sp)
    d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "ssh weg")
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.FEHLGESCHLAGEN
    with pytest.raises(Abgelehnt):
        d.lauf_fehlgeschlagen(a.id, lauf.id, "nochmal")
    neu = d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    assert neu.kette is Kette.FEHLER
    ok = _bei(sp, "deploy-live")
    with pytest.raises(Abgelehnt):
        d.folgeaufgabe_anlegen(LEITUNG, ok.id, nutzer="anna")  # nicht fehlgeschlagen
    with pytest.raises(Abgelehnt):
        d.folgeaufgabe_anlegen(LEITUNG, _bei(sp, "triage").id, nutzer="anna")


def test_pruefungen_ergebnis_bestanden_oder_zurueckgewiesen() -> None:
    d, sp = _neu()
    gut = _bei(sp, "pruefungen", kopf_commit=KOPF)
    lauf = _lauf(sp, gut, "pruefungen", LaufArt.PROGRAMM, LaufZustand.WARTEND)
    d.lauf_begonnen(gut.id, lauf.id, BEGINN)
    with pytest.raises(Abgelehnt):
        d.lauf_ergebnis(gut.id, 99, voll("pruefungen", commit=KOPF))
    d.lauf_ergebnis(gut.id, lauf.id, voll("pruefungen", commit=KOPF))
    assert sp.aufgaben[gut.id].schritt == "audit"
    schlecht = _bei(sp, "pruefungen", kopf_commit=KOPF)
    lauf = _lauf(sp, schlecht, "pruefungen", LaufArt.PROGRAMM, LaufZustand.LAEUFT)
    d.lauf_ergebnis(schlecht.id, lauf.id, voll("pruefungen", bestanden=False, commit=KOPF))
    assert sp.aufgaben[schlecht.id].schritt == "umsetzung"
    assert sp.aufgaben[schlecht.id].pruef_runde == 1


def test_pull_request_gemergt_und_geschlossen() -> None:
    d, sp = _neu()
    # A1007: Die Aufgabe beobachtet den PR, dessen Nummer an ihr steht (10 §1 Z.15).
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=4)
    with pytest.raises(Abgelehnt):
        d.pr_geschlossen(a.id, 4)  # kein Lauf im Ergebnis
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufArt.PROGRAMM,
        LaufZustand.ANGENOMMEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    _lauf(
        sp,
        a,
        "pull-request",
        LaufArt.PROGRAMM,
        LaufZustand.ERGEBNIS,
        ausgabe=voll("pull-request", pr_nr=4, kopf_commit=KOPF),
    )
    with pytest.raises(Abgelehnt):
        d.pr_kopf_geaendert(a.id, KOPF, 4)  # unverändert
    d.pr_gemergt(a.id, MERGE, 4, kopf=sp.aufgaben[a.id].kopf_commit)
    assert sp.aufgaben[a.id].schritt == "deploy-integration"
    assert sp.aufgaben[a.id].merge_commit == MERGE
    b = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    ausgabe = voll("pull-request", pr_nr=7, kopf_commit=KOPF)
    _lauf(sp, b, "pull-request", LaufArt.PROGRAMM, LaufZustand.ERGEBNIS, ausgabe=ausgabe)
    d.pr_geschlossen(b.id, 7)
    assert sp.aufgaben[b.id].zustand is AufgabeZustand.PAUSIERT
    assert sp.aufgaben[b.id].pause_grund == "pr_geschlossen"


def test_pr_kopf_geaendert_beginnt_neuen_durchgang() -> None:
    d, sp = _neu()
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufArt.PROGRAMM, LaufZustand.ERGEBNIS)
    d.pr_kopf_geaendert(a.id, "n" * 40, 7)
    neu = sp.aufgaben[a.id]
    assert (neu.schritt, neu.kopf_commit, neu.durchgang) == ("pruefungen", "n" * 40, 1)
    assert sp.laeufe(a.id)[-1].schritt == "pruefungen"
    with pytest.raises(Abgelehnt):
        d.pr_kopf_geaendert(a.id, "x" * 40, 7)  # nicht mehr im Schritt pull-request


def test_abbrechen_bricht_auch_den_ergebnis_lauf_ab() -> None:
    d, sp = _neu()
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS)
    d.abbrechen(LEITUNG, a.id, "nicht mehr gewollt", nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGEBROCHEN
    assert [x.zustand for x in sp.laeufe(a.id) if x.id == lauf.id] == [LaufZustand.ABGEBROCHEN]


def test_pausieren_laesst_den_ergebnis_lauf_stehen() -> None:
    d, sp = _neu()
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS)
    d.pausieren(LEITUNG, a.id, nutzer="anna")  # 03 Z.227: nur laufende und wartende Läufe
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT
    assert [x.zustand for x in sp.laeufe(a.id) if x.id == lauf.id] == [LaufZustand.ERGEBNIS]


def _zustaende(sp: MemSpeicher, a: Aufgabe) -> dict[int, LaufZustand]:
    return {x.id: x.zustand for x in sp.laeufe(a.id)}


def _fehler_bei(sp: MemSpeicher, schritt: str) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.FEHLER, schritt=schritt, issue_nr=5))


def test_abschluss_bricht_die_nebenkennung_ab() -> None:
    """03 Z.264, Lesung 1a: `rueckblick:x` neben dem Hauptlauf bleibt nicht offen."""
    d, sp = _neu()
    a = _bei(sp, "rueckblick")
    haupt = _lauf(sp, a, "rueckblick", LaufArt.KI, LaufZustand.LAEUFT)
    # nach A4k-0d nur noch direkt im Speicher erzeugbar
    neben = _lauf(sp, a, "rueckblick:x", LaufArt.KI, LaufZustand.WARTEND)
    d.lauf_ergebnis(a.id, haupt.id, voll("rueckblick"))
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    assert _zustaende(sp, a) == {
        haupt.id: LaufZustand.ANGENOMMEN,
        neben.id: LaufZustand.ABGEBROCHEN,
    }


def test_abschluss_bricht_den_lauf_eines_fruehen_schritts_ab_und_lehnt_begonnen_ab() -> None:
    """Lesung 1c-F: ein Lauf von `f-sammeln` bleibt nicht offen, `lauf_begonnen` ohne Wirkung."""
    d, sp = _neu()
    a = _fehler_bei(sp, "f-ursache")
    # nach A4k-0d nur noch direkt im Speicher erzeugbar
    alt = _lauf(sp, a, "f-sammeln:x", LaufArt.KI, LaufZustand.WARTEND)
    ur = _lauf(sp, a, "f-ursache", LaufArt.KI, LaufZustand.LAEUFT)
    # 05 Z.508, 09 Z.92 (K3): die KI meldet `gewaehlt` = `null`, der Mensch wählt bei der Annahme.
    d.lauf_ergebnis(a.id, ur.id, voll("f-ursache", absicht="gewollt", gewaehlt=None))
    d.annehmen(ENTW, a.id, ur.id, nutzer="anna", geaenderte_felder={"gewaehlt": 1})
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    assert _zustaende(sp, a) == {alt.id: LaufZustand.ABGEBROCHEN, ur.id: LaufZustand.ANGENOMMEN}
    assert d.lauf_begonnen(a.id, alt.id, BEGINN) is False  # 03 Z.247: endet ohne Wirkung
    assert _zustaende(sp, a)[alt.id] is LaufZustand.ABGEBROCHEN


def test_lauf_eines_verlassenen_schritts_beginnt_nicht() -> None:
    """A4k-0d, A4k-0e: `audit:db` wartet, die Aufgabe geht nach `diff-review` weiter, der Lauf des
    verlassenen Schritts beginnt nicht (03 Z.247, A125)."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    # Konfiguration von außen: Es gibt über den Dienst keinen Weg, `audit` oder `diff-review` mit
    # noch wartenden ERWARTETEN Unterläufen zu verlassen (nur `_fertig`, kette.py:663-666).
    # A4t-1: `audit:db` entsteht als Altbestand am Speicher, nachdem der Schritt verlassen ist
    # (die Prüfung der Anlage lässt neben `audit:db` keinen Lauf von `diff-review` zu).
    _audit_starten(d, sp, a, *_OHNE_DB)
    sp.projekt_wert = replace(sp.projekt_wert, db_bezug=False)
    for ebene in _OHNE_DB:
        _audit_annehmen(d, sp, a, ebene)
    neben = _lauf(sp, a, "audit:db", LaufArt.KI, LaufZustand.WARTEND)
    assert sp.aufgaben[a.id].schritt == "diff-review"
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV
    assert d.lauf_begonnen(a.id, neben.id, BEGINN) is False
    assert _zustaende(sp, a)[neben.id] is LaufZustand.WARTEND


def test_abschluss_bricht_einen_unterlauf_ab_der_ueber_den_dienst_entstand() -> None:
    """A4k-0d, A4k-0e: `audit:db` bleibt bis zum Abschluss der Aufgabe liegen."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1, kopf_commit=KOPF)
    # Konfiguration von außen: Es gibt über den Dienst keinen Weg, `audit` oder `diff-review` mit
    # noch wartenden ERWARTETEN Unterläufen zu verlassen (nur `_fertig`, kette.py:663-666).
    # A4t-1: `audit:db` entsteht als Altbestand am Speicher, erst vor dem letzten Schritt (die
    # Prüfung der Anlage ließe neben ihm keinen Folgelauf zu); der Abschluss bricht ihn ab.
    _audit_starten(d, sp, a, *_OHNE_DB)
    sp.projekt_wert = replace(sp.projekt_wert, db_bezug=False)
    for ebene in _OHNE_DB:
        _audit_annehmen(d, sp, a, ebene)
    haupt = _lauf_zu(sp, a, "diff-review:1")
    assert d.lauf_begonnen(a.id, haupt.id, BEGINN) is True
    d.lauf_ergebnis(a.id, haupt.id, voll("diff-review:1"))
    altbestand: list[Lauf] = []
    _bis_zum_abschluss(
        d,
        sp,
        a,
        vor_rueckblick=lambda: altbestand.append(
            _lauf(sp, a, "audit:db", LaufArt.KI, LaufZustand.WARTEND)
        ),
    )
    neben = altbestand[0]
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    assert _zustaende(sp, a)[neben.id] is LaufZustand.ABGEBROCHEN
    assert d.lauf_begonnen(a.id, neben.id, BEGINN) is False


def _bis_zum_abschluss(
    d: Dienst,
    sp: MemSpeicher,
    a: Aufgabe,
    vor_rueckblick: Callable[[], None] | None = None,
) -> None:
    """Führt eine Aufgabe in `befunde` über den Dienst bis zum Abschluss (ohne Umgebungen).
    `vor_rueckblick` läuft, wenn alle Folgeläufe angelegt sind, vor dem Ergebnis von `rueckblick`
    (A4t-1: ein Altbestand am Speicher, der erst beim Abschluss vorhanden sein muss)."""

    def lauf_bei(schritt: str) -> Lauf:
        assert sp.aufgaben[a.id].schritt == schritt
        return [x for x in sp.laeufe(a.id) if x.schritt == schritt][-1]

    def durch(schritt: str, **aender: Any) -> None:
        lauf = lauf_bei(schritt)
        assert d.lauf_begonnen(a.id, lauf.id, BEGINN) is True
        d.lauf_ergebnis(a.id, lauf.id, voll(schritt, **aender))

    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=KOPF)
    durch("befunde", belegt=0, offen=0, befunde=befunde_liste(0, 0))
    durch("pull-request", pr_nr=4, kopf_commit=KOPF)
    d.pr_gemergt(a.id, MERGE, 4, kopf=sp.aufgaben[a.id].kopf_commit)
    d.ueberspringen(LEITUNG, a.id, "kein Deploy", nutzer="anna")  # deploy-integration
    d.ueberspringen(LEITUNG, a.id, "kein Deploy", nutzer="anna")  # deploy-live
    if vor_rueckblick is not None:
        vor_rueckblick()
    durch("rueckblick")


def test_zusatz_an_einem_schritt_ohne_unterlaeufe_wird_abgelehnt() -> None:
    """A4k-0d, 05 §10: nur chat, umsetzung, audit und diff-review kennen Zusätze."""
    d, sp = _neu()
    a = _bei(sp, "rueckblick")
    vorher = (dict(sp.aufgaben), tuple(sp.laeufe(a.id)))
    for kennung in ("rueckblick:x", "rueckblick:"):
        with pytest.raises(Abgelehnt, match="Zusatz"):
            d.lauf_starten(
                ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=kennung
            )
    with pytest.raises(Abgelehnt, match="Zusatz"):
        d.neu_starten(ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung="rueckblick:x")
    assert (dict(sp.aufgaben), tuple(sp.laeufe(a.id))) == vorher
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber"
    )  # ohne Zusatz bleibt der Start möglich
    assert [x.schritt for x in sp.laeufe(a.id)] == ["rueckblick"]


def test_zusatz_an_diff_review_und_audit_ist_erlaubt() -> None:
    d, sp = _neu()
    a = _bei(sp, "diff-review", klasse=Klasse.NORMAL, durchgang=1)
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="diff-review:1"
    )
    b = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    d.lauf_starten(
        ENTW, b.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
    )
    assert [x.schritt for x in sp.laeufe(a.id)] == ["diff-review:1"]
    assert [x.schritt for x in sp.laeufe(b.id)] == ["audit:logik"]


def test_abschluss_bricht_den_ki_lauf_im_ergebnis_neben_dem_handlauf_ab() -> None:
    """Lesung 1c-H: das Handergebnis schließt ab, der KI-Lauf in `ergebnis` bleibt nicht liegen."""
    d, sp = _neu()
    a = _fehler_bei(sp, "f-ursache")
    ki = _lauf(sp, a, "f-ursache", LaufArt.KI, LaufZustand.ERGEBNIS)
    d.handergebnis(ENTW, a.id, voll("f-ursache", absicht="gewollt"), nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    zustaende = _zustaende(sp, a)
    assert zustaende.pop(ki.id) is LaufZustand.ABGEBROCHEN
    assert list(zustaende.values()) == [LaufZustand.ANGENOMMEN]  # der Handlauf


def test_f_ursache_gewollt_bricht_wartenden_und_ergebnis_nebenlauf_ab() -> None:
    """Lesung 2: `gewollt` schließt ab, Nebenläufe in `wartend` und `ergebnis` fallen weg."""
    d, sp = _neu()
    a = _fehler_bei(sp, "f-ursache")
    haupt = _lauf(
        sp,
        a,
        "f-ursache",
        LaufArt.KI,
        LaufZustand.ERGEBNIS,
        ausgabe=voll("f-ursache", absicht="gewollt"),
    )
    # nach A4k-0d nur noch direkt im Speicher erzeugbar
    wartend = _lauf(sp, a, "f-ursache:a", LaufArt.KI, LaufZustand.WARTEND)
    ergebnis = _lauf(sp, a, "f-ursache:b", LaufArt.KI, LaufZustand.ERGEBNIS)
    d.annehmen(ENTW, a.id, haupt.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    assert _zustaende(sp, a) == {
        haupt.id: LaufZustand.ANGENOMMEN,
        wartend.id: LaufZustand.ABGEBROCHEN,
        ergebnis.id: LaufZustand.ABGEBROCHEN,
    }


def test_lauf_fehlgeschlagen_an_nicht_aktiver_aufgabe_wird_abgelehnt() -> None:
    d, sp = _neu()
    a = _bei(sp, "triage", zustand=AufgabeZustand.ABGEBROCHEN)
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.LAEUFT)
    with pytest.raises(Abgelehnt, match="nicht aktiv"):
        d.lauf_fehlgeschlagen(a.id, lauf.id, "ssh weg")
    assert _zustaende(sp, a) == {lauf.id: LaufZustand.LAEUFT}


def test_merge_ausserhalb_der_kette_pausiert_und_fortsetzen_in() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    alt = sp.aufgaben[a.id]
    assert (alt.zustand, alt.pause_grund) == (AufgabeZustand.PAUSIERT, "merge_ohne_pruefung")
    with pytest.raises(Abgelehnt):
        d.fortsetzen(LEITUNG, a.id, nutzer="anna")  # nur fortsetzen_in
    with pytest.raises(Abgelehnt):
        d.fortsetzen_in(LEITUNG, a.id, " ", nutzer="anna")
    d.fortsetzen_in(LEITUNG, a.id, "Merge ist gewollt", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "deploy-integration"
    b = _bei(sp, "pull-request", kopf_commit=KOPF, durchgang=2, pr_nr=7)
    pr = voll("pull-request", pr_nr=7, kopf_commit=KOPF)
    _lauf(sp, b, "pull-request", LaufArt.PROGRAMM, LaufZustand.ERGEBNIS, ausgabe=pr)
    d.pr_geschlossen(b.id, 7)
    d.fortsetzen_in(LEITUNG, b.id, "nochmal", nutzer="anna")
    assert (sp.aufgaben[b.id].schritt, sp.aufgaben[b.id].durchgang) == ("umsetzung", 3)
    c = _bei(sp, "audit")
    with pytest.raises(Abgelehnt):
        d.fortsetzen_in(LEITUNG, c.id, "Grund", nutzer="anna")  # nicht pausiert
    d.pausieren(LEITUNG, c.id, nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.fortsetzen_in(LEITUNG, c.id, "Grund", nutzer="anna")  # manuell pausiert: fortsetzen


def test_issue_geschlossen_pausiert_und_geoeffnet_aendert_nichts() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    d.issue_geoeffnet(a.id)
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV
    d.issue_geschlossen(a.id)
    assert sp.aufgaben[a.id].pause_grund == "issue_geschlossen"


def test_zweig_vorbereitet_setzt_die_basis_nur_einmal() -> None:
    d, sp = _neu()
    a = _bei(sp, "umsetzung")
    d.zweig_vorbereitet(a.id, "a" * 40)
    d.zweig_vorbereitet(a.id, "b" * 40)
    assert sp.aufgaben[a.id].basis_commit == "a" * 40


def test_zweig_vorbereitet_an_abgebrochener_aufgabe_ohne_wirkung() -> None:
    d, sp = _neu()
    a = _bei(sp, "umsetzung")
    d.abbrechen(LEITUNG, a.id, "nicht mehr gewollt", nutzer="anna")
    vorher = (sp.aufgaben[a.id], sp.outbox_zeilen(a.id))
    d.zweig_vorbereitet(a.id, "a" * 40)
    nachher = sp.aufgaben[a.id]
    assert nachher.basis_commit == ""
    assert nachher.version == vorher[0].version
    assert (nachher, sp.outbox_zeilen(a.id)) == vorher  # kein Feld, kein Hinweis


def test_zweig_vorbereitet_an_pausierter_aufgabe_setzt_das_feld() -> None:
    d, sp = _neu()
    a = _bei(sp, "umsetzung")
    d.pausieren(LEITUNG, a.id, nutzer="anna")
    d.zweig_vorbereitet(a.id, "a" * 40)
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT
    assert sp.aufgaben[a.id].basis_commit == "a" * 40


def test_befund_entscheidung_und_rundengrenze() -> None:
    d, sp = _neu()
    a = _bei(sp, "befunde", durchgang=1)
    with pytest.raises(Abgelehnt):
        d.befund_entscheiden(LEITUNG, a.id, "0" * 16, Wahl.BEHEBEN, "", "u")  # kein Ergebnis
    liste = befunde_liste(0, 2)
    f1, f2 = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=2, befunde=liste)
    _lauf(sp, a, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    with pytest.raises(Abgelehnt, match="Unbekannter Fingerabdruck"):
        d.befund_entscheiden(LEITUNG, a.id, "0" * 16, Wahl.BEHEBEN, "", "u")
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")
    with pytest.raises(Abgelehnt, match="Befund nicht offen"):
        d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")
    with pytest.raises(Abgelehnt, match="Grund fehlt"):  # T2: f2 ist offen, `gewollt` ohne Grund
        d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "", "u")
    with pytest.raises(Abgelehnt, match="Grund fehlt"):  # `annehmen` ohne Grund
        d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.ANNEHMEN, " ", "u")
    with pytest.raises(Abgelehnt, match="Nutzer fehlt"):  # leerer `nutzer`
        d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g", "")
    assert sp.aufgaben[a.id].schritt == "befunde"
    d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g", "u")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert len(sp.aufgaben[a.id].nacharbeit) == 1
    grenze = _bei(sp, "befunde", pruef_runde=3, durchgang=1)
    liste = befunde_liste(2, 0)
    befunde_aufbauen(sp, grenze, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=2, offen=0, befunde=liste)
    _lauf(sp, grenze, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    with pytest.raises(Abgelehnt):
        d.rundengrenze_entscheiden(LEITUNG, grenze.id, "egal", nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.rundengrenze_entscheiden(LEITUNG, a.id, "ki", nutzer="anna")  # keine Rundengrenze
    d.rundengrenze_entscheiden(LEITUNG, grenze.id, "ki", nutzer="anna")
    assert len(sp.aufgaben[grenze.id].nacharbeit) == 2
    assert sp.laeufe(grenze.id)[-1].schritt == "umsetzung:n1"


def test_rundengrenze_hand_und_abbrechen() -> None:
    d, sp = _neu()
    a = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=KOPF)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufArt.PROGRAMM,
        LaufZustand.ZURUECKGEWIESEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    d.rundengrenze_entscheiden(LEITUNG, a.id, "hand", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert any(m.art == "handarbeit_offen" for _, m in sp.meldungen)
    b = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=KOPF)
    d.rundengrenze_entscheiden(LEITUNG, b.id, "abbrechen", nutzer="anna")
    assert sp.aufgaben[b.id].zustand is AufgabeZustand.ABGEBROCHEN


@pytest.mark.parametrize(
    "kennung", ["umsetzung", "umsetzung:", "umsetzung:x", "umsetzung:n", "umsetzung:0"]
)
def test_umsetzung_verlangt_eine_gueltige_unterlaufkennung(kennung: str) -> None:
    d, sp = _neu()
    a = _bei(sp, "umsetzung", plan={"schritte": [1]})
    vorher = (dict(sp.aufgaben), tuple(sp.laeufe(a.id)))
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.handergebnis(LEITUNG, a.id, voll("umsetzung"), nutzer="anna", kennung=kennung)
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.lauf_starten(
            LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=kennung
        )
    assert (dict(sp.aufgaben), tuple(sp.laeufe(a.id))) == vorher


def test_fortsetzen_in_der_nacharbeit_beginnt_mit_n1() -> None:
    d, sp = _neu()
    a = _bei(
        sp,
        "umsetzung",
        zustand=AufgabeZustand.PAUSIERT,
        nacharbeit=nacharbeit(2),
        pause_grund="nutzer",
    )
    d.fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV
    assert [x.schritt for x in sp.laeufe(a.id)] == ["umsetzung:n1"]


def test_teilentscheidung_laesst_die_aufgabe_in_befunde() -> None:
    d, sp = _neu()
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, 3)
    f1, f2, f3 = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=3, befunde=liste)
    _lauf(sp, a, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")  # zwei Fälle sind noch offen
    assert sp.aufgaben[a.id].schritt == "befunde"
    assert sp.aufgaben[a.id].nacharbeit == ()
    d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g", "u")
    d.befund_entscheiden(LEITUNG, a.id, f3, Wahl.ANNEHMEN, "g", "u")  # jetzt ist alles entschieden
    assert sp.aufgaben[a.id].schritt == "umsetzung"


def _befunde_lage(n: int) -> tuple[Dienst, MemSpeicher, Aufgabe, list[str], str]:
    """Aufgabe in `befunde` mit angenommenem Lauf, `n` offene Sätze; dazu die Ausgabe als Text."""
    d, sp = _neu()
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, n)
    fps = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=n, befunde=liste)
    _lauf(sp, a, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    return d, sp, a, fps, json.dumps(ausgabe, sort_keys=True)


def test_dienstfall_entscheidung_je_befund() -> None:
    """Rotprobe (1) bis (5): drei Befunde, je eine Wahl auf einen anderen; Speicher je Kennung,
    `Lauf.ausgabe` unverändert, die Kette geht mit dem Stand der Sätze weiter."""
    d, sp, a, fps, text = _befunde_lage(3)
    soll = [
        (Wahl.BEHEBEN, "", "u1", Status.BELEGT),
        (Wahl.GEWOLLT, "weil", "u2", Status.GEWOLLT),
        (Wahl.ANNEHMEN, "ok", "u3", Status.ANGENOMMEN),
    ]
    for i in (2, 0, 1):  # feste Folge 3, 1, 2, nicht die Satzreihenfolge
        wahl, grund, nutzer, _ = soll[i]
        assert sp.aufgaben[a.id].schritt == "befunde"  # bis zur dritten Wahl noch offen
        d.befund_entscheiden(LEITUNG, a.id, fps[i], wahl, grund, nutzer)
    satz = {x.fingerabdruck: x for x in sp.befunde(a.id, 1)}
    for fp, (_, grund, nutzer, status) in zip(fps, soll, strict=True):
        assert (satz[fp].status, satz[fp].status_grund, satz[fp].entschieden_von) == (
            status,
            grund,
            nutzer,
        )
    lauf = next(x for x in sp.laeufe(a.id) if x.schritt == "befunde")  # nicht der neue `umsetzung`
    assert json.dumps(lauf.ausgabe, sort_keys=True) == text  # kein Zähler
    assert sp.aufgaben[a.id].schritt == "umsetzung"  # ein Satz `belegt`, Ausgabe `belegt` = 0
    d, sp, a, fps, _ = _befunde_lage(2)
    d.befund_entscheiden(LEITUNG, a.id, fps[0], Wahl.GEWOLLT, "weil", "u")
    d.befund_entscheiden(LEITUNG, a.id, fps[1], Wahl.ANNEHMEN, "ok", "u")
    assert sp.aufgaben[a.id].schritt == "pull-request"  # alle entschieden, keiner `belegt`


@pytest.mark.parametrize(
    ("wahl", "grund", "nutzer", "meldung"),
    [
        (Wahl.GEWOLLT, "", "u", "Grund fehlt"),
        (Wahl.ANNEHMEN, " ", "u", "Grund fehlt"),
        (Wahl.BEHEBEN, "", "", "Nutzer fehlt"),
    ],
)
def test_entscheidung_ohne_grund_oder_nutzer_aendert_nichts(
    wahl: Wahl, grund: str, nutzer: str, meldung: str
) -> None:
    """Rotprobe (2) je Wahl und (5): die Ablehnung lässt den Satz unverändert."""
    d, sp, a, fps, _ = _befunde_lage(1)
    vorher = sp.befunde(a.id, 1)
    with pytest.raises(Abgelehnt, match=meldung):
        d.befund_entscheiden(LEITUNG, a.id, fps[0], wahl, grund, nutzer)
    assert sp.befunde(a.id, 1) == vorher
    assert sp.aufgaben[a.id].schritt == "befunde"


def test_aufgabe_aus_issue_nur_einmal_je_issue() -> None:
    d, sp = _neu()
    erste = d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    vorher = (dict(sp.aufgaben), tuple(sp.laeufe(erste.id)))
    with pytest.raises(Abgelehnt, match="schon eine Aufgabe"):
        d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    assert (dict(sp.aufgaben), tuple(sp.laeufe(erste.id))) == vorher
    assert d.aufgabe_aus_issue(LEITUNG, 8, "anna", "Titel", "").issue_nr == 8


def test_ergebnis_aus_frueherem_durchgang_wird_abgelehnt() -> None:
    d, sp = _neu()
    a = _bei(sp, "pruefungen", kopf_commit=KOPF, durchgang=2)
    alt = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="pruefungen",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.LAEUFT,
            runde=1,
        )
    )
    vorher = (dict(sp.aufgaben), tuple(sp.laeufe(a.id)))
    with pytest.raises(Abgelehnt, match="Durchgang"):
        d.lauf_ergebnis(a.id, alt.id, voll("pruefungen", commit=KOPF))
    assert (dict(sp.aufgaben), tuple(sp.laeufe(a.id))) == vorher


# --- A4k-0e: Kennungen bei audit und diff-review nur aus der erwarteten Menge (A132) ---------

_OHNE_DB = ("logik", "effizienz", "redundanz", "security", "slop")


def _bild(sp: MemSpeicher, a: Aufgabe) -> tuple[dict[int, Aufgabe], tuple[Lauf, ...]]:
    return dict(sp.aufgaben), tuple(sp.laeufe(a.id))


def _lauf_zu(sp: MemSpeicher, a: Aufgabe, kennung: str) -> Lauf:
    return [x for x in sp.laeufe(a.id) if x.schritt == kennung][-1]


def _audit_starten(d: Dienst, sp: MemSpeicher, a: Aufgabe, *ebenen: str) -> list[Lauf]:
    for e in ebenen:
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=f"audit:{e}"
        )
    return [_lauf_zu(sp, a, f"audit:{e}") for e in ebenen]


def _audit_annehmen(d: Dienst, sp: MemSpeicher, a: Aufgabe, ebene: str) -> None:
    lauf = _lauf_zu(sp, a, f"audit:{ebene}")
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN) is True
    d.lauf_ergebnis(a.id, lauf.id, voll(f"audit:{ebene}"))


def test_audit_nimmt_nur_erwartete_kennungen_an() -> None:
    """03 Z.78–89, A132: nackt und unbekannt sind abgelehnt (kein KeyError), erwartet geht."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    vorher = _bild(sp, a)
    for kennung in (None, "audit", "audit:unbekannt"):
        with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
            d.lauf_starten(
                ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=kennung
            )
    assert _bild(sp, a) == vorher
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
    )
    assert [x.schritt for x in sp.laeufe(a.id)] == ["audit:logik"]


def test_diff_review_nimmt_nur_erwartete_kennungen_an() -> None:
    """A132: nackt, `:9` und `:2` ohne `gross` und Sperrliste abgelehnt; bei GROSS geht `:2`."""
    d, sp = _neu()
    a = _bei(sp, "diff-review", klasse=Klasse.NORMAL, durchgang=1)
    vorher = _bild(sp, a)
    for kennung in (None, "diff-review", "diff-review:9", "diff-review:2"):
        with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
            d.lauf_starten(
                ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=kennung
            )
    assert _bild(sp, a) == vorher
    gross = _bei(sp, "diff-review", klasse=Klasse.GROSS, durchgang=1)
    d.lauf_starten(
        ENTW, gross.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="diff-review:2"
    )
    assert [x.schritt for x in sp.laeufe(gross.id)] == ["diff-review:2"]


def test_erwarteter_lauf_bleibt_startbar_und_neu_startbar() -> None:
    """A4k-0e, Bedingung 3: nach Fehlschlag `lauf_starten`, bei aktivem Lauf `neu_starten`."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    lauf = _audit_starten(d, sp, a, "logik")[0]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "KI nicht erreichbar")
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
    )
    neu = _lauf_zu(sp, a, "audit:logik")
    assert _zustaende(sp, a) == {lauf.id: LaufZustand.FEHLGESCHLAGEN, neu.id: LaufZustand.WARTEND}
    d.neu_starten(ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung="audit:logik")
    assert _zustaende(sp, a)[neu.id] is LaufZustand.ABGEBROCHEN
    assert _zustaende(sp, a)[_lauf_zu(sp, a, "audit:logik").id] is LaufZustand.WARTEND


def test_neu_starten_mit_nicht_erwarteter_kennung_wird_abgelehnt() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    r = _bei(sp, "diff-review", klasse=Klasse.NORMAL, durchgang=1)
    _audit_starten(d, sp, a, "logik")
    vorher = _bild(sp, a)
    for kennung in (None, "audit:unbekannt"):
        with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
            d.neu_starten(ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung=kennung)
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.neu_starten(ENTW, r.id, nutzer="anna", modellprofil="schreiber", kennung="diff-review:2")
    assert _bild(sp, a) == vorher


def test_ueberspringen_prueft_die_kennung_und_nimmt_ohne_kennung_den_ersten_offenen() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    vorher = _bild(sp, a)
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.ueberspringen(LEITUNG, a.id, "bekannt", nutzer="anna", kennung="audit:unbekannt")
    assert _bild(sp, a) == vorher
    d.ueberspringen(
        LEITUNG, a.id, "bekannt", nutzer="anna"
    )  # ohne Kennung: der erste offene aus `erwartet`
    d.ueberspringen(LEITUNG, a.id, "bekannt", nutzer="anna", kennung="audit:slop")
    assert [(x.schritt, x.art) for x in sp.laeufe(a.id)] == [
        ("audit:db", LaufArt.UEBERSPRUNGEN),
        ("audit:slop", LaufArt.UEBERSPRUNGEN),
    ]
    d.ueberspringen(
        LEITUNG, a.id, "bekannt", nutzer="anna"
    )  # der nächste offene, nicht der erledigte
    assert sp.laeufe(a.id)[-1].schritt == "audit:logik"


def test_handergebnis_an_audit_mit_nicht_erwarteter_kennung_wird_abgelehnt() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    vorher = _bild(sp, a)
    for kennung in (None, "audit:unbekannt"):
        with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
            d.handergebnis(ENTW, a.id, voll("audit:logik"), nutzer="anna", kennung=kennung)
    assert _bild(sp, a) == vorher


def test_db_bezug_im_schritt_gilt_neu_und_ein_laufender_lauf_wird_weiter_angenommen() -> None:
    """A134: nach dem Umstellen sind Start und Neustart von `audit:db` abgelehnt, sein Ergebnis
    mit der Lauf-ID wird angenommen und stört `_fertig` nicht."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    db = _audit_starten(d, sp, a, "db", *_OHNE_DB)[0]
    assert d.lauf_begonnen(a.id, db.id, BEGINN) is True
    sp.projekt_wert = replace(sp.projekt_wert, db_bezug=False)
    vorher = _bild(sp, a)
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.neu_starten(ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung="audit:db")
    with pytest.raises(Abgelehnt, match="Unterlauf nicht erwartet"):
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:db"
        )
    assert _bild(sp, a) == vorher
    d.lauf_ergebnis(a.id, db.id, voll("audit:db"))  # Überschuss
    assert _zustaende(sp, a)[db.id] is LaufZustand.ANGENOMMEN
    assert sp.aufgaben[a.id].schritt == "audit"
    for ebene in _OHNE_DB:
        _audit_annehmen(d, sp, a, ebene)
    assert sp.aufgaben[a.id].schritt == "diff-review"


def test_db_bezug_im_schritt_der_laufende_lauf_fehlt_und_stoert_den_weg_nicht() -> None:
    """A134: ohne Ergebnis des nicht mehr erwarteten `audit:db` geht die Aufgabe weiter."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    # A4t-1: der laufende `audit:db` entsteht als Altbestand am Speicher, nachdem der Schritt
    # verlassen ist (die Prüfung der Anlage ließe neben ihm keinen Lauf von `diff-review` zu).
    _audit_starten(d, sp, a, *_OHNE_DB)
    sp.projekt_wert = replace(sp.projekt_wert, db_bezug=False)
    for ebene in _OHNE_DB:
        _audit_annehmen(d, sp, a, ebene)
    db = _lauf(sp, a, "audit:db", LaufArt.KI, LaufZustand.LAEUFT)
    assert sp.aufgaben[a.id].schritt == "diff-review"
    assert _zustaende(sp, a)[db.id] is LaufZustand.LAEUFT


# --- A4k-0f: ueberspringen bricht alle aktiven Läufe ab, außer an audit und diff-review (A144) --

_AKTIV_LAEUFE = (LaufZustand.WARTEND, LaufZustand.LAEUFT)


def _chat_mit_entwurf(d: Dienst, sp: MemSpeicher) -> tuple[Aufgabe, Lauf]:
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Bitte Login bauen")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    entwurf = _lauf_zu(sp, a, "chat:entwurf")
    d.lauf_begonnen(a.id, entwurf.id, BEGINN)
    return a, entwurf


def test_ueberspringen_von_chat_bricht_den_laufenden_entwurf_ab() -> None:
    """A144, Fall 1: danach gibt es genau einen aktiven Lauf, `triage`."""
    d, sp = _neu()
    a, entwurf = _chat_mit_entwurf(d, sp)
    assert _zustaende(sp, a)[entwurf.id] is LaufZustand.LAEUFT
    d.ueberspringen(ENTW, a.id, "direkt", nutzer="anna")
    assert _zustaende(sp, a)[entwurf.id] is LaufZustand.ABGEBROCHEN
    assert _lauf_zu(sp, a, "triage").zustand is LaufZustand.WARTEND
    assert [x.schritt for x in sp.laeufe(a.id) if x.zustand in _AKTIV_LAEUFE] == ["triage"]


def test_ueberspringen_an_audit_beendet_nur_die_uebersprungene_ebene() -> None:
    """A144, Fall 2 (Gegenfall): die anderen Ebenen bleiben aktiv (02 Z.190)."""
    d, sp = _neu()
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    _audit_starten(d, sp, a, "db", "logik", "effizienz")
    vorher = [x.id for x in sp.laeufe(a.id) if x.zustand in _AKTIV_LAEUFE]
    assert len(vorher) == 3
    d.ueberspringen(LEITUNG, a.id, "Eilt", nutzer="anna", kennung="audit:db")
    zustand = _zustaende(sp, a)
    assert zustand[_lauf_zu(sp, a, "audit:logik").id] is LaufZustand.WARTEND
    assert zustand[_lauf_zu(sp, a, "audit:effizienz").id] is LaufZustand.WARTEND
    assert len([x for x in sp.laeufe(a.id) if x.zustand in _AKTIV_LAEUFE]) == len(vorher) - 1
    assert sp.aufgaben[a.id].schritt == "audit"


def test_ueberspringen_bricht_das_ergebnis_ab_und_annehmen_lehnt_es_ab() -> None:
    """A144, Fall 3, berichtigt durch A723: Das ERGEBNIS des übersprungenen Schritts endet als
    `abgebrochen`; der alte Entwurf ist nicht mehr annehmbar."""
    d, sp = _neu()
    a, entwurf = _chat_mit_entwurf(d, sp)
    d.lauf_ergebnis(a.id, entwurf.id, voll("chat"))
    assert _zustaende(sp, a)[entwurf.id] is LaufZustand.ERGEBNIS
    d.ueberspringen(ENTW, a.id, "direkt", nutzer="anna")
    assert _zustaende(sp, a)[entwurf.id] is LaufZustand.ABGEBROCHEN
    with pytest.raises(Abgelehnt, match="Der Lauf hat kein Ergebnis"):
        d.annehmen(ENTW, a.id, entwurf.id, nutzer="anna")
