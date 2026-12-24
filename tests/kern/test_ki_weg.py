# SPDX-License-Identifier: EUPL-1.2
"""K10: Die wirksame Vorgabe ist `mensch`, wenn die Definition `mensch` sagt ODER für den Lauf kein
KI-Weg ausführbar ist (03 Z.238, 00 Z.72; A800–A806). Die Menge der KI-Wege übergibt der Aufrufer
(`Dienst(…, ki_wege=…)`), im Betrieb die Positivliste der Brücke. Ohne Menge ist jede Entscheidung
über einen KI-Lauf ein Programmfehler (`KiWegeFehlen`), die leere Menge ist gültig.

Je Weg, der einen KI-Lauf anlegt, ein Test: V1–V6 (Vorgabe-Wege über `_anwenden`) und X1–X6
(ausdrückliche Wege über den Riegel in `_lauf_zu`), siehe plan-k10.md."""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern.definition import projektdatei_lesen
from schwabencode_kern.dienst import (
    BEWEISE_BAUSTUFE,
    Abgelehnt,
    Akteur,
    Dienst,
    KiWegeFehlen,
    handumsetzung_pruefen,
)
from schwabencode_kern.git import spiegel_aktualisieren, zweig_anlegen
from schwabencode_kern.kette import Aufgabe, Benachrichtigung, NeuerLauf, Wirkung
from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_chat_entwurf_wirkung import _entwurf
from tests.kern.test_dienst_arbeitsplatz import TOML
from tests.kern.test_dienst_nutzer import _bei, _bild, _lauf
from tests.kern.test_git import Welt, nackter_ursprung, roh, zugang_fuer

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
# Die Positivliste der Brücke heute (schwabencode_web.laeufe.platz.KENNUNGEN); der Kern kennt sie
# nicht, die Tests nennen sie ausdrücklich.
BRUECKE = frozenset({"triage", "chat:entwurf"})
ZWEIG = "schwabencode/5-hand"
_SCHRITT = {
    "art": "aenderung",
    "dateien": ["b.txt"],
    "aenderung": "x",
    "beweis": {"befehl": "test", "argumente": ["b.txt"], "erwartet": "gruen"},
}
PLAN: dict[str, Any] = {
    "ziel": "z",
    "schritte": [{**_SCHRITT, "nr": 1, "ziel": "eins"}, {**_SCHRITT, "nr": 2, "ziel": "zwei"}],
}
FREIGEBEN = {"entscheidung": "freigeben", "grund": None, "plan": None}
PROJEKTDATEI = projektdatei_lesen(TOML, "sandbox").projekt
assert PROJEKTDATEI is not None


def _wartende_ki(sp: MemSpeicher, a: Aufgabe) -> list[str]:
    return [
        x.schritt
        for x in sp.laeufe(a.id)
        if x.art is LaufArt.KI and x.zustand in (LaufZustand.WARTEND, LaufZustand.LAEUFT)
    ]


def _meldungen(sp: MemSpeicher, a: Aufgabe) -> list[str]:
    return [m.art for aid, m in sp.meldungen if aid == a.id]


def _mensch(projekt: Path, ordner: str) -> Path:
    """Projektüberschreibung (05 §9): `vorgabe_ausfuehrer = "mensch"` für den Schritt `ordner`."""
    ziel = projekt / ordner
    ziel.mkdir(parents=True)
    (ziel / "schritt.toml").write_text('vorgabe_ausfuehrer = "mensch"\n', encoding="utf-8")
    return projekt


# --- Schritt 8 nach der Freigabe (Anlass, T1–T4) -------------------------------------------------


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    fern = tmp_path / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(tmp_path, "clone", "-q", str(fern), "arbeit")
    roh(tmp_path / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(tmp_path, zugang_fuer(tmp_path))


def _zur_freigabe(welt: Welt | None = None) -> tuple[MemSpeicher, Aufgabe]:
    """Eine Aufgabe in `plan-freigabe` mit Plan; mit `welt` auch mit vorbereitetem Zweig."""
    sp = MemSpeicher()
    felder: dict[str, Any] = {}
    if welt is not None:
        welt.commit("a.txt", "eins\n")
        basis = welt.commit("a.txt", "zwei\n")
        welt.neuer_zweig(ZWEIG, basis)
        spiegel_aktualisieren(welt.zugang)
        zweig_anlegen(welt.zugang, ZWEIG, basis)
        felder = {"zweig": ZWEIG, "basis_commit": basis, "titel": "Hand", "projekt": "demo"}
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="plan-freigabe", issue_nr=5, plan_runde=1, plan_entwurf=PLAN, **felder
        )
    )
    return sp, a


def test_t1_nach_der_freigabe_kein_ki_lauf_aber_handarbeit_und_handweg(welt: Welt) -> None:
    sp, a = _zur_freigabe(welt)
    d = Dienst(sp, ki_wege=BRUECKE)
    d.handergebnis(LEITUNG, a.id, FREIGEBEN, nutzer="lena")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert _wartende_ki(sp, a) == []
    assert not [x for x in sp.laeufe(a.id) if x.schritt.startswith("umsetzung")]
    assert sp.meldungen[-1] == (a.id, Benachrichtigung("handarbeit_offen", Rolle.ENTWICKLER))
    # Der Handweg von Schritt 8: prüfen, dann das Handergebnis mit dem Beleg.
    c = welt.commit("b.txt", "zwei\n", zweig=ZWEIG)
    spiegel_aktualisieren(welt.zugang)
    beleg = handumsetzung_pruefen(
        d,
        sp.aufgaben[a.id],
        tuple(sp.laeufe(a.id)),
        c[:10],
        zugang=welt.zugang,
        arbeitsort="sandbox",
        projektdatei=PROJEKTDATEI,
        erlaubte_befehle=(),
        zeitlimit_s=60,
    )
    assert beleg.beweise == BEWEISE_BAUSTUFE
    d.handergebnis(
        LEITUNG,
        a.id,
        voll("umsetzung", commit=c[:10]),
        nutzer="anna",
        kennung="umsetzung:hand",
        handcommit=beleg,
    )
    assert (sp.aufgaben[a.id].schritt, sp.aufgaben[a.id].kopf_commit) == ("pruefungen", c)


def test_t2_gegentest_mit_ki_weg_entsteht_der_lauf() -> None:
    sp, a = _zur_freigabe()
    Dienst(sp, ki_wege=BRUECKE | {"umsetzung:1"}).handergebnis(
        LEITUNG, a.id, FREIGEBEN, nutzer="lena"
    )
    assert _wartende_ki(sp, a) == ["umsetzung:1"]
    assert "handarbeit_offen" not in _meldungen(sp, a)


def test_t3_definition_mensch_auch_auf_der_liste_kein_ki_lauf(tmp_path: Path) -> None:
    sp, a = _zur_freigabe()
    d = Dienst(sp, projekt=_mensch(tmp_path, "umsetzung"), ki_wege=BRUECKE | {"umsetzung:1"})
    d.handergebnis(LEITUNG, a.id, FREIGEBEN, nutzer="lena")
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a)[-1] == "handarbeit_offen"


def test_t4a_ohne_menge_ist_die_entscheidung_ein_programmfehler() -> None:
    sp, a = _zur_freigabe()
    vorher = _bild(sp)
    with pytest.raises(KiWegeFehlen) as fehler:
        Dienst(sp).handergebnis(LEITUNG, a.id, FREIGEBEN, nutzer="lena")
    assert not isinstance(fehler.value, Abgelehnt)
    assert _bild(sp) == vorher  # das Ereignis ist ganz zurückgenommen


def test_t4a_ohne_menge_ohne_ki_entscheidung_kein_fehler() -> None:
    """Fehler beim Gebrauch, nicht beim Bau: Ein Ereignis ohne KI-Lauf braucht keine Menge."""
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    Dienst(sp).pausieren(LEITUNG, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT


def test_t4b_leere_menge_ist_gueltig_alles_mensch() -> None:
    sp, a = _zur_freigabe()
    Dienst(sp, ki_wege=frozenset()).handergebnis(LEITUNG, a.id, FREIGEBEN, nutzer="lena")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a)[-1] == "handarbeit_offen"


# --- V1–V6: Vorgabe-Wege -------------------------------------------------------------------------


def _triage_im_ergebnis(sp: MemSpeicher) -> tuple[Aufgabe, int]:
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    return a, lauf.id


def test_v1_kettenfortschritt_erkundung_ohne_weg_dann_handweg() -> None:
    """Der Zusatzfall aus W5c-2 (BV 13.12.): nach triage kein KI-Lauf für erkundung, die Meldung
    ist da, und erkundung geht von Hand durch."""
    sp = MemSpeicher()
    a, lauf_id = _triage_im_ergebnis(sp)
    d = Dienst(sp, ki_wege=BRUECKE)
    d.annehmen(ENTW, a.id, lauf_id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "erkundung"
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a) == ["handarbeit_offen"]
    d.handergebnis(ENTW, a.id, voll("erkundung"), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "planentwurf"
    assert _meldungen(sp, a) == ["handarbeit_offen", "handarbeit_offen"]


def test_v1_gegentest_erkundung_mit_weg() -> None:
    sp = MemSpeicher()
    a, lauf_id = _triage_im_ergebnis(sp)
    Dienst(sp, ki_wege=BRUECKE | {"erkundung"}).annehmen(ENTW, a.id, lauf_id, nutzer="anna")
    assert _wartende_ki(sp, a) == ["erkundung"]
    assert _meldungen(sp, a) == []


def test_v2_unterlauf_ohne_weg_entfaellt_mit_meldung() -> None:
    """Die Wirkung von `kette._umsetzung_weiter` (nächster Unterlauf) geht durch `_anwenden`."""
    sp = MemSpeicher()
    a = _bei(sp, "umsetzung", plan=PLAN)
    d = Dienst(sp, ki_wege=frozenset({"umsetzung:1"}))
    with sp.ereignis():
        d._anwenden(a.id, Wirkung(neue_laeufe=(NeuerLauf("umsetzung:2", LaufArt.KI),)))
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a) == ["handarbeit_offen"]


def test_v2_audit_nur_die_ebenen_ohne_weg_entfallen_eine_meldung() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "audit")
    d = Dienst(sp, ki_wege=frozenset({"audit:logik"}))
    ebenen = ("audit:logik", "audit:slop", "audit:db")
    with sp.ereignis():
        d._anwenden(a.id, Wirkung(neue_laeufe=tuple(NeuerLauf(e, LaufArt.KI) for e in ebenen)))
    assert _wartende_ki(sp, a) == ["audit:logik"]
    assert _meldungen(sp, a) == ["handarbeit_offen"]


def test_v3_fehlerkette_f_ursache_nach_zurueckweisung() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "f-ursache", kette=Kette.FEHLER)
    lauf = _lauf(sp, a, "f-ursache", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=voll("f-ursache"))
    Dienst(sp, ki_wege=frozenset()).zurueckweisen(ENTW, a.id, "zu dünn", "anna", lauf_id=lauf.id)
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a) == ["handarbeit_offen"]


def test_v4_fortsetzen_ohne_weg() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung", zustand=AufgabeZustand.PAUSIERT, pause_grund="nutzer")
    Dienst(sp, ki_wege=BRUECKE).fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a) == ["handarbeit_offen"]


def test_v5_fehler_melden_ohne_weg_fuer_f_sammeln() -> None:
    sp = MemSpeicher()
    a = Dienst(sp, ki_wege=BRUECKE).fehler_melden(LEITUNG, "anna", "Absturz", "Schritte")
    assert (a.kette, a.schritt) == (Kette.FEHLER, "f-sammeln")
    assert _wartende_ki(sp, a) == []
    assert _meldungen(sp, a) == ["handarbeit_offen"]


def test_v6_aufgabe_aus_epic_ohne_weg_fuer_triage() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"chat:nachricht", "chat:entwurf"}))
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a)
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    lauf = next(x for x in sp.laeufe(a.id) if x.schritt == "chat:entwurf")
    unter = [{"titel": t, "beschreibung": t} for t in ("Index", "Abfrage", "Anzeige")]
    sp.lauf_aendern(
        replace(
            lauf, zustand=LaufZustand.ERGEBNIS, ausgabe=_entwurf(art="epic", unteraufgaben=unter)
        )
    )
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    assert len(sp.aufgaben) == 3
    for aufgabe in sp.aufgaben.values():
        assert aufgabe.schritt == "triage"
        assert _wartende_ki(sp, aufgabe) == []
        assert _meldungen(sp, aufgabe) == ["handarbeit_offen"]


# --- X1–X6: ausdrückliche Wege -------------------------------------------------------------------


def _ohne_weg(sp: MemSpeicher, aufruf: Any, kennung: str) -> None:
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match=f"Für {kennung} gibt es keinen ausführbaren KI-Weg"):
        aufruf()
    assert _bild(sp) == vorher


def test_x1_lauf_starten_ohne_weg_lehnt_ab() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    d = Dienst(sp, ki_wege=BRUECKE)
    _ohne_weg(
        sp,
        lambda: d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein"),
        "erkundung",
    )


def test_x1_definition_mensch_hindert_den_ausdruecklichen_start_nicht(tmp_path: Path) -> None:
    """A802: `vorgabe_ausfuehrer` ist nur die Vorgabe; ein Mensch darf einen KI-Lauf starten."""
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    d = Dienst(sp, projekt=_mensch(tmp_path, "erkundung"), ki_wege=frozenset({"erkundung"}))
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    assert _wartende_ki(sp, a) == ["erkundung"]


def test_x2_neu_starten_ohne_weg_lehnt_ab() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    _lauf(sp, a, "erkundung", LaufArt.KI, LaufZustand.WARTEND)
    d = Dienst(sp, ki_wege=BRUECKE)
    _ohne_weg(sp, lambda: d.neu_starten(ENTW, a.id, "anna", modellprofil="klein"), "erkundung")


def test_x3_lauf_wiederholen_ohne_weg_lehnt_ab() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufArt.KI, LaufZustand.FEHLGESCHLAGEN, modellprofil="klein")
    d = Dienst(sp, ki_wege=BRUECKE)
    _ohne_weg(sp, lambda: d.lauf_wiederholen(a.id, lauf.id), "erkundung")


def _an_der_rundengrenze(sp: MemSpeicher) -> Aufgabe:
    kopf = "k" * 40
    a = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=kopf)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufArt.PROGRAMM,
        LaufZustand.ZURUECKGEWIESEN,
        commit=kopf,
        ausgabe=voll("pruefungen", commit=kopf),
    )
    return a


def test_x4_rundengrenze_ki_ohne_weg_lehnt_ab() -> None:
    sp = MemSpeicher()
    a = _an_der_rundengrenze(sp)
    d = Dienst(sp, ki_wege=BRUECKE)
    _ohne_weg(sp, lambda: d.rundengrenze_entscheiden(LEITUNG, a.id, "ki", "anna"), "umsetzung:n1")


def test_x4_rundengrenze_ki_mit_weg_und_definition_mensch_legt_den_lauf_an(tmp_path: Path) -> None:
    """Die Wahl `ki` ist ausdrücklich: Sie wird nicht still zur Handarbeit (Review B5, A802)."""
    sp = MemSpeicher()
    a = _an_der_rundengrenze(sp)
    d = Dienst(sp, projekt=_mensch(tmp_path, "umsetzung"), ki_wege=frozenset({"umsetzung:n1"}))
    d.rundengrenze_entscheiden(LEITUNG, a.id, "ki", "anna")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert _wartende_ki(sp, a) == ["umsetzung:n1"]
    assert _meldungen(sp, a) == []


def test_x5_chat_nachricht_ohne_weg_speichert_ohne_lauf_dann_entwurf() -> None:
    """A804: Ohne KI-Weg wird die Nachricht gespeichert, ohne Lauf und ohne Meldung; der Entwurf
    ist danach möglich (ein toter `chat:nachricht` sperrte ihn)."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=BRUECKE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    d.chat_nachricht(ENTW, a.id, "Die Suche ist zu langsam", "anna")
    assert [n.text for n in sp.chatnachrichten(a.id)] == ["Die Suche ist zu langsam"]
    assert not sp.laeufe(a.id)
    assert _meldungen(sp, a) == []
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert _wartende_ki(sp, a) == ["chat:entwurf"]


def test_x5_chat_nachricht_ohne_weg_waehrend_entwurf_abgelehnt() -> None:
    """A804 (Review C2 B1): Auch ohne KI-Weg gilt die Regel der Anlage (02 Z.190): Solange ein
    `chat:entwurf` wartet, wird eine weitere Nachricht abgelehnt und nicht gespeichert."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=BRUECKE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    d.chat_nachricht(ENTW, a.id, "Die Suche ist zu langsam", "anna")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    with pytest.raises(Abgelehnt, match=r"anderer Lauf dieser Aufgabe \(chat:entwurf\)"):
        d.chat_nachricht(ENTW, a.id, "Noch ein Gedanke", "anna")
    assert [n.text for n in sp.chatnachrichten(a.id)] == ["Die Suche ist zu langsam"]


def test_x5_chat_nachricht_ohne_weg_erhoeht_die_version() -> None:
    """A804 (Review C2 O2): Die Nachricht ist ein Schreiben an der Aufgabe, die Version steigt
    um 1 wie mit Lauf (A182); ein veralteter Stand aus einem zweiten Tab wird abgelehnt."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=BRUECKE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    vorher = sp.aufgaben[a.id].version
    d.chat_nachricht(ENTW, a.id, "Die Suche ist zu langsam", "anna", erwartete_version=vorher)
    assert not sp.laeufe(a.id)
    assert sp.aufgaben[a.id].version == vorher + 1
    with pytest.raises(Abgelehnt, match="Der Stand hat sich geändert"):
        d.chat_nachricht(ENTW, a.id, "Noch ein Gedanke", "anna", erwartete_version=vorher)


def test_x6_chat_entwurf_ohne_weg_lehnt_ab() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"chat:nachricht"}))
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a)
    _ohne_weg(sp, lambda: d.chat_entwurf(ENTW, a.id, nutzer="anna"), "chat:entwurf")


def test_ohne_menge_auch_im_ausdruecklichen_weg_programmfehler() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    with pytest.raises(KiWegeFehlen):
        Dienst(sp).lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="klein")
    assert not sp.laeufe(a.id)
