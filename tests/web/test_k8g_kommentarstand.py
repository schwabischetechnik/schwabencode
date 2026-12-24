# SPDX-License-Identifier: EUPL-1.2
"""K8g am echten Speicher: der Stand in den Kommentaren (04 Z.122, Z.214). Gegen PostgreSQL.

- Die Abbrüche in `pr_kopf_geaendert` und `pr_gemergt` ohne pull-request laufen nach dem
  Speichern, ihr Kommentar trägt den neuen Stand (A737, Codex K8f 2).
- Nach jedem Ereignis trägt der jüngste angelegte Kommentar mit `stand` den Stand der Aufgabe,
  auch wenn die Annahme ihren Ergebniskommentar nur ändert (R7) und dazwischen ein anderer
  Kommentar angelegt wurde (A738, Codex K8f 1)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll

pytestmark = pytest.mark.db

LEITUNG = Akteur(Rolle.LEITUNG)
ANNA = "anna"
JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
KOPF = "k" * 40
NEU = "n" * 40
MERGE = "m" * 40


class FesteUhr:
    def jetzt(self) -> datetime:
        return JETZT

    def schlafen(self, sekunden: float) -> None:
        return None


@pytest.fixture
def sp(db: None) -> DjangoSpeicher:
    p = fabrik.projekt(eingerichtet_am=timezone.now())
    fabrik.nutzer(ANNA)
    return DjangoSpeicher(p, FesteUhr())


def _dienst(sp: DjangoSpeicher) -> Dienst:
    return Dienst(sp, projekt_kurz=sp.projektzeile.kurz, ki_wege=frozenset({"triage"}))


def _stand_von(zeile: Outbox) -> dict[str, Any] | None:
    n = zeile.nutzlast
    stand = n.get("kern", {}).get("stand", n.get("stand"))
    return stand if isinstance(stand, dict) else None


def _juengster_stand() -> tuple[str, dict[str, Any]]:
    """Schlüssel und `stand` des jüngsten angelegten Kommentars, der einen trägt (04 Z.214), so
    wie Forgejo ihn zeigt: Ein Laufkommentar trägt den Text seiner letzten Zeile (R7)."""
    for zeile in Outbox.objects.filter(aktion="kommentar_anlegen").order_by("-id"):
        if _stand_von(zeile) is None:
            continue
        lauf = zeile.nutzlast.get("lauf")
        if lauf is not None:
            zeile = (
                Outbox.objects.filter(
                    aktion__in=("kommentar_anlegen", "kommentar_aendern"), nutzlast__lauf=lauf
                )
                .order_by("-id")
                .first()
            ) or zeile
        stand = _stand_von(zeile)
        assert stand is not None
        return str(zeile.nutzlast["kern"]["schluessel"]), stand
    raise AssertionError("kein Kommentar mit stand")


def _abbruch_stand(lauf_id: int) -> dict[str, Any]:
    zeile = Outbox.objects.get(nutzlast__kern__schluessel=f"kommentar:{lauf_id}:abgebrochen")
    stand = _stand_von(zeile)
    assert stand is not None
    return stand


# --- A737: Abbrüche nach dem Speichern -------------------------------------------------------


def test_kopfwechsel_abbruchkommentar_traegt_neuen_kopf(sp: DjangoSpeicher) -> None:
    d = _dienst(sp)
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="pull-request",
            durchgang=1,
            issue_nr=5,
            kopf_commit=KOPF,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
            pr_nr=7,
        )
    )
    pr = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )

    d.pr_kopf_geaendert(a.id, NEU, 7)

    assert next(x for x in sp.laeufe(a.id) if x.id == pr.id).zustand is LaufZustand.ABGEBROCHEN
    stand = _abbruch_stand(pr.id)
    assert (stand["kopf_commit"], stand["durchgang"]) == (NEU, 2)


def test_merge_ohne_pruefung_abbruchkommentar_traegt_die_pause(sp: DjangoSpeicher) -> None:
    d = _dienst(sp)
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="triage",
            issue_nr=5,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
            pr_nr=7,
        )
    )
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, ANNA, modellprofil="klein")
    lauf = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, lauf.id, JETZT)

    d.pr_gemergt(a.id, MERGE, 7, kopf="")  # in triage: Merge ohne Prüfung, der Kopf zählt nicht

    assert next(x for x in sp.laeufe(a.id) if x.id == lauf.id).zustand is LaufZustand.ABGEBROCHEN
    assert _abbruch_stand(lauf.id)["pause_grund"] == "merge_ohne_pruefung"


# --- A738: der jüngste angelegte Kommentar trägt den Stand ------------------------------------


def _triage_ergebnis(sp: DjangoSpeicher, d: Dienst) -> tuple[Aufgabe, int]:
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="triage", issue_nr=5, angelegt_von=ANNA, projekt=sp.projektzeile.kurz)
    )
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, ANNA, modellprofil="klein")
    erst = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, erst.id, JETZT)
    d.lauf_ergebnis(a.id, erst.id, voll("triage", sperrliste=["datenbank"]))
    return a, erst.id


def test_fehlschlag_vor_der_annahme_jüngster_kommentar_traegt_neue_sperrliste(
    sp: DjangoSpeicher,
) -> None:
    """Codex K8f 1: Lauf 2 scheitert vor der Annahme von Lauf 1."""
    d = _dienst(sp)
    a, erst = _triage_ergebnis(sp, d)
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, ANNA, modellprofil="klein")
    zweit = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, zweit.id, JETZT)
    d.lauf_fehlgeschlagen(a.id, zweit.id, "Zeitlimit")

    d.annehmen(LEITUNG, a.id, erst, nutzer=ANNA)

    assert sp.aufgabe_sperren(a.id).sperrliste == ("datenbank",)
    _, stand = _juengster_stand()
    assert stand["sperrliste"] == ["datenbank"]


def test_hinweis_vor_der_annahme_jüngster_kommentar_traegt_neue_sperrliste(
    sp: DjangoSpeicher,
) -> None:
    """Dieselbe Ursache ohne zweiten Lauf: Zwischen Ergebnis und Annahme legt der Job
    `zweig_vorbereiten` einen Hinweis mit dem damaligen Stand an. (Pause und Fortsetzen zeigen es
    nicht: `fortsetzen` legt einen neuen Lauf an, dessen Abbruchkommentar den Stand trägt.)"""
    d = _dienst(sp)
    a, erst = _triage_ergebnis(sp, d)
    d.zweig_vorbereitet(a.id, "b" * 40)

    d.annehmen(LEITUNG, a.id, erst, nutzer=ANNA)

    schluessel, stand = _juengster_stand()
    assert stand["sperrliste"] == ["datenbank"], schluessel
    assert stand["basis_commit"] == "b" * 40


def test_annahme_ohne_zwischenkommentar_legt_keinen_hinweis_an(sp: DjangoSpeicher) -> None:
    """Gegenprobe: Ist der geänderte Ergebniskommentar selbst der jüngste, entsteht nichts."""
    d = _dienst(sp)
    a, erst = _triage_ergebnis(sp, d)

    d.annehmen(LEITUNG, a.id, erst, nutzer=ANNA)

    assert not Outbox.objects.filter(nutzlast__hinweis="stand").exists()
    schluessel, stand = _juengster_stand()
    assert schluessel.startswith(f"kommentar:{erst}:")
    assert stand["sperrliste"] == ["datenbank"]
