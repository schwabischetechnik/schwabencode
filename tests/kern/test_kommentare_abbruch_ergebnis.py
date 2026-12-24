# SPDX-License-Identifier: EUPL-1.2
"""K8d C7, Punkt 5 (plan.md 5 mit R12, Plan-Review K8d R3): Kommentare nach 04 §5 Z.92.

Jeder Lauf, der einen Endzustand erreicht, bekommt einen Kommentar, außer `chat:nachricht`
(A148). Neu: `abgebrochen` an der einen Stelle `_abbrechen_laeufe` (A713, A718) und `ergebnis`,
wenn der Lauf danach auf einen Menschen wartet (A714)."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, OutboxEintrag, Wirkung, aktuelle_runde
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, PauseGrund, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"erkundung", "audit:logik", "audit:db"})

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    kw.setdefault("issue_nr", 5)
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, **kw))


def _lauf(
    sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, art: LaufArt = LaufArt.KI
) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=aktuelle_runde(a, schritt),
        )
    )


def _kommentare(sp: MemSpeicher, aid: int, lauf_id: int) -> list[tuple[str, str]]:
    return [
        (z.aktion, z.schluessel)
        for z in sp.outbox_zeilen(aid)
        if z.aktion.startswith("kommentar_") and z.daten.get("lauf") == lauf_id
    ]


def _abgebrochen(lauf: Lauf) -> list[tuple[str, str]]:
    return [("kommentar_anlegen", f"kommentar:{lauf.id}:abgebrochen")]


# --- Jeder Abbruchweg: je abgebrochenem Lauf genau ein Kommentar (R3, A718) ---------------------

Weg = Callable[[Dienst, MemSpeicher], tuple[int, list[Lauf], Lauf | None]]


def _pausieren(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    a = _bei(sp, "audit")
    laeufe = [_lauf(sp, a, "audit:logik", LaufZustand.LAEUFT)]
    laeufe.append(_lauf(sp, a, "audit:db", LaufZustand.WARTEND))  # nie gestartet (A713)
    chat = _lauf(sp, a, "chat:nachricht", LaufZustand.LAEUFT)
    d.pausieren(LEITUNG, a.id, nutzer="anna")
    return a.id, laeufe, chat


def _abbrechen(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    d.abbrechen(LEITUNG, a.id, "nicht mehr nötig", "anna")
    return a.id, [lauf], None


def _neu_starten(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    d.neu_starten(LEITUNG, a.id, "anna", modellprofil="schreiber")
    return a.id, [lauf], None


def _ueberspringen(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    d.ueberspringen(LEITUNG, a.id, "von Hand erledigt", "anna")
    return a.id, [lauf], None


def _pr_kopf_geaendert(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    lauf = _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, LaufArt.PROGRAMM)
    d.pr_kopf_geaendert(a.id, "n" * 40, 7)
    return a.id, [lauf], None


def _pr_gemergt(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    """Merge ohne abgeschlossene Prüfung: Die laufenden Läufe werden abgebrochen."""
    a = _bei(sp, "audit", pr_nr=7)
    lauf = _lauf(sp, a, "audit:logik", LaufZustand.LAEUFT)
    d.pr_gemergt(a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    return a.id, [lauf], None


def _abgeschlossen(d: Dienst, sp: MemSpeicher) -> tuple[int, list[Lauf], Lauf | None]:
    """Wächter über `_anwenden`: Wird die Aufgabe `abgeschlossen`, bricht der Kern offene Läufe
    ab (03 Z.264); auch sie bekommen den Kommentar."""
    a = _bei(sp, "rueckblick")
    lauf = _lauf(sp, a, "audit:db", LaufZustand.WARTEND)
    d._anwenden(a.id, Wirkung(felder={"zustand": AufgabeZustand.ABGESCHLOSSEN}))
    return a.id, [lauf], None


_WEGE: dict[str, Weg] = {
    "pausieren": _pausieren,
    "abbrechen": _abbrechen,
    "neu_starten": _neu_starten,
    "ueberspringen": _ueberspringen,
    "pr_kopf_geaendert": _pr_kopf_geaendert,
    "pr_gemergt": _pr_gemergt,
    "abgeschlossen": _abgeschlossen,
}


@pytest.mark.parametrize("weg", sorted(_WEGE))
def test_jeder_abbruchweg_kommentiert_je_lauf(weg: str) -> None:
    sp = MemSpeicher()
    aid, laeufe, chat = _WEGE[weg](Dienst(sp, ki_wege=KI_WEGE), sp)
    for lauf in laeufe:
        assert {x.id: x for x in sp.laeufe(aid)}[lauf.id].zustand is LaufZustand.ABGEBROCHEN
        assert _kommentare(sp, aid, lauf.id) == _abgebrochen(lauf), weg
    if chat is not None:  # A148: `chat:nachricht` ohne Forgejo-Kommentar
        assert _kommentare(sp, aid, chat.id) == []


@pytest.mark.parametrize("grund", [g for g in PauseGrund if g is not PauseGrund.LEER])
def test_jeder_pausengrund_kommentiert_den_abgebrochenen_lauf(grund: PauseGrund) -> None:
    """Wächter über `_pausieren` für alle Pausengründe: der Kommentar hängt nicht am Grund."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    d._pausieren(sp.aufgabe_sperren(a.id), grund, "abgleich")
    assert _kommentare(sp, a.id, lauf.id) == _abgebrochen(lauf)


def test_abbrechen_behaelt_den_aufgaben_hinweis() -> None:
    """A718: 1 Aufgaben-Hinweis und je Lauf ein Laufkommentar, andere Schlüssel."""
    sp = MemSpeicher()
    aid, (lauf,), _ = _abbrechen(Dienst(sp, ki_wege=KI_WEGE), sp)
    schluessel = [z.schluessel for z in sp.outbox_zeilen(aid)]
    assert any(s.startswith(f"hinweis:{aid}:abgebrochen") for s in schluessel)
    assert f"kommentar:{lauf.id}:abgebrochen" in schluessel


def test_abbruch_nach_ergebnis_aendert_den_kommentar() -> None:
    """Hatte der Lauf im Ergebnis schon einen Kommentar, wird er geändert (`_outbox`, R7)."""
    sp = MemSpeicher()
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    lauf = _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, LaufArt.PROGRAMM)
    erst = OutboxEintrag("kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis", {"lauf": lauf.id})
    sp.outbox_anlegen(a.id, erst)
    Dienst(sp, ki_wege=KI_WEGE).pr_kopf_geaendert(a.id, "n" * 40, 7)
    assert [x for x, _ in _kommentare(sp, a.id, lauf.id)] == [
        "kommentar_anlegen",
        "kommentar_aendern",
    ]


# --- `ergebnis`, wenn der Lauf auf einen Menschen wartet (A714) ---------------------------------


def test_pull_request_im_ergebnis_bekommt_einen_kommentar() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "pull-request", kopf_commit=KOPF)
    lauf = _lauf(sp, a, "pull-request", LaufZustand.LAEUFT, LaufArt.PROGRAMM)
    Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, voll("pull-request"))
    assert {x.id: x for x in sp.laeufe(a.id)}[lauf.id].zustand is LaufZustand.ERGEBNIS
    assert _kommentare(sp, a.id, lauf.id) == [
        ("kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis")
    ]


def test_annahme_durch_mensch_erst_ergebnis_dann_geaendert() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE | {"triage"})
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    assert {x.id: x for x in sp.laeufe(a.id)}[lauf.id].zustand is LaufZustand.ERGEBNIS
    assert _kommentare(sp, a.id, lauf.id) == [
        ("kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis")
    ]
    d.annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")
    assert [x for x, _ in _kommentare(sp, a.id, lauf.id)] == [
        "kommentar_anlegen",
        "kommentar_aendern",
    ]


def test_automatisch_angenommen_ohne_ergebnis_kommentar() -> None:
    """Sofort angenommen: nur `angenommen`, kein `ergebnis` davor."""
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, voll("erkundung"))
    assert [s for _, s in _kommentare(sp, a.id, lauf.id)] == [f"kommentar:{lauf.id}:angenommen"]


# --- Schritt verlassen über `handergebnis` oder `ueberspringen` (A723, ändert A144) ------------


def _zustand(sp: MemSpeicher, aid: int, lauf: Lauf) -> LaufZustand:
    return {x.id: x for x in sp.laeufe(aid)}[lauf.id].zustand


def test_handergebnis_bricht_das_wartende_ergebnis_des_schritts_ab() -> None:
    """Codex K8d Nr. 10: Nach der Annahme von Hand wartete der KI-Lauf mit dem Kommentar
    `ergebnis` weiter auf einen Menschen. Jetzt `abgebrochen`, der Kommentar wird geändert."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE | {"triage"})
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    d.handergebnis(LEITUNG, a.id, voll("triage"), "anna")
    assert _zustand(sp, a.id, lauf) is LaufZustand.ABGEBROCHEN
    assert _kommentare(sp, a.id, lauf.id) == [
        ("kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis"),
        ("kommentar_aendern", f"kommentar:{lauf.id}:abgebrochen"),
    ]


def test_ueberspringen_bricht_das_wartende_ergebnis_des_schritts_ab() -> None:
    """Nur die Läufe DIESES Schritts (`grundkennung`); ein Lauf eines anderen Schritts im
    Ergebnis, hier `pull-request` (03 Z.165), bleibt stehen."""
    sp = MemSpeicher()
    a = _bei(sp, "chat")
    entwurf = _lauf(sp, a, "chat:entwurf", LaufZustand.ERGEBNIS)
    erst = OutboxEintrag(
        "kommentar_anlegen", f"kommentar:{entwurf.id}:ergebnis", {"lauf": entwurf.id}
    )
    sp.outbox_anlegen(a.id, erst)
    pr = _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, LaufArt.PROGRAMM)
    Dienst(sp, ki_wege=KI_WEGE).ueberspringen(LEITUNG, a.id, "von Hand erledigt", "anna")
    assert _zustand(sp, a.id, entwurf) is LaufZustand.ABGEBROCHEN
    assert [x for x, _ in _kommentare(sp, a.id, entwurf.id)] == [
        "kommentar_anlegen",
        "kommentar_aendern",
    ]
    assert _zustand(sp, a.id, pr) is LaufZustand.ERGEBNIS
    assert _kommentare(sp, a.id, pr.id) == []


def test_ueberspringen_im_audit_laesst_unterlaeufe_im_ergebnis() -> None:
    """A144 unverändert für audit und diff-review: Die übrigen Unterläufe bleiben (02 Z.190)."""
    sp = MemSpeicher()
    a = _bei(sp, "audit")
    logik = _lauf(sp, a, "audit:logik", LaufZustand.ERGEBNIS)
    Dienst(sp, ki_wege=KI_WEGE).ueberspringen(LEITUNG, a.id, "von Hand", "anna", "audit:db")
    assert _zustand(sp, a.id, logik) is LaufZustand.ERGEBNIS
    assert _kommentare(sp, a.id, logik.id) == []


def test_annahme_eines_zweiten_laufs_bricht_das_alte_ergebnis_ab() -> None:
    """Kalt-Review K8d Teil 2: Auch `annehmen` verlässt den Schritt. Ein älterer Lauf desselben
    Schritts im Ergebnis endet dann als `abgebrochen` (A723, gemeinsamer Annahmeweg)."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE | {"triage"})
    a = _bei(sp, "triage")
    alt = _lauf(sp, a, "triage", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, alt.id, voll("triage"))
    neu = _lauf(sp, a, "triage", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, neu.id, voll("triage"))
    d.annehmen(LEITUNG, a.id, neu.id, nutzer="anna")
    assert _zustand(sp, a.id, alt) is LaufZustand.ABGEBROCHEN
    assert _zustand(sp, a.id, neu) is LaufZustand.ANGENOMMEN
    assert _kommentare(sp, a.id, alt.id) == [
        ("kommentar_anlegen", f"kommentar:{alt.id}:ergebnis"),
        ("kommentar_aendern", f"kommentar:{alt.id}:abgebrochen"),
    ]
