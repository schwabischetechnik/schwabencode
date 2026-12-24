# SPDX-License-Identifier: EUPL-1.2
"""K8g: Welcher PR-Lauf über Merge und Schließung entscheidet, und dass ein abgebrochener Lauf
kein spätes Ergebnis mehr annimmt.

- Codex K8e 5 / K8f 3 (A736): `_pr_lauf` wählt nur den PR-Lauf des aktuellen Durchgangs
  (`aktuelle_runde`, 02 Z.166). Ein Ergebnis aus einem früheren Durchgang (Altbestand) entscheidet
  nicht über den PR des neuen.
- Codex K8e 7 / K8f 6: Die erste Schutzlinie gegen ein spätes Ergebnis ist der Zustand des Laufs
  (`lauf_ergebnis` verlangt `laeuft`), geprüft ohne künstliches Zurücksetzen auf `LAEUFT`."""

from dataclasses import replace

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import KI_WEGE, _audit_mit_wartender_db

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40


def _pr(a: Aufgabe, zustand: LaufZustand, runde: int) -> Lauf:
    ausgabe = voll("pull-request") if zustand is LaufZustand.ERGEBNIS else {}
    return Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, zustand, runde=runde, ausgabe=ausgabe)


def _aufbau() -> tuple[MemSpeicher, Aufgabe, Lauf, Lauf]:
    """Durchgang 2 in pull-request: ein PR-Ergebnis aus Runde 1 als Altbestand, der aktuelle
    PR-Lauf (Runde 2) wartet noch."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="pull-request", durchgang=2, issue_nr=5, kopf_commit=KOPF, pr_nr=7)
    )
    alt = sp.lauf_anlegen(_pr(a, LaufZustand.ERGEBNIS, runde=1))
    aktuell = sp.lauf_anlegen(_pr(a, LaufZustand.WARTEND, runde=2))
    return sp, a, alt, aktuell


def _zustaende(sp: MemSpeicher, aid: int) -> list[tuple[int, LaufZustand]]:
    return [(x.id, x.zustand) for x in sp.laeufe(aid)]


@pytest.mark.parametrize("ereignis", ["pr_geschlossen", "pr_gemergt"])
def test_pr_ergebnis_eines_frueheren_durchgangs_entscheidet_nicht(ereignis: str) -> None:
    sp, a, alt, aktuell = _aufbau()
    vorher = _zustaende(sp, a.id)
    d = Dienst(sp)
    with pytest.raises(Abgelehnt, match="Kein Pull-Request-Lauf im Ergebnis"):
        if ereignis == "pr_geschlossen":
            d.pr_geschlossen(a.id, 7)
        else:
            d.pr_gemergt(a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    assert _zustaende(sp, a.id) == vorher
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV


def test_pr_lauf_des_aktuellen_durchgangs_traegt_die_schliessung() -> None:
    """Gegenprobe: Hat der aktuelle Lauf sein Ergebnis, entscheidet er. Der Altbestand endet mit
    dem Verlassen des Schritts (A731)."""
    sp, a, alt, aktuell = _aufbau()
    sp.lauf_aendern(replace(aktuell, zustand=LaufZustand.ERGEBNIS, ausgabe=voll("pull-request")))
    Dienst(sp).pr_geschlossen(a.id, 7)
    nach = dict(_zustaende(sp, a.id))
    assert nach[aktuell.id] is LaufZustand.ZURUECKGEWIESEN
    assert nach[alt.id] is LaufZustand.ABGEBROCHEN


def test_spaetes_ergebnis_eines_abgebrochenen_laufs_wird_abgelehnt() -> None:
    """Ohne Zurücksetzen auf `LAEUFT`: Das Überspringen von `audit:db` bricht den laufenden
    Wiederholungslauf ab (A144), die Aufgabe bleibt aktiv in audit, Schritt und Runde sind
    aktuell. Sein spätes Ergebnis und sein später Fehlschlag scheitern allein am Zustand."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=True)
    db = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, db.id, BEGINN)
    d.ueberspringen(LEITUNG, a.id, "nicht nötig", "anna", kennung="audit:db")
    assert sp.aufgaben[a.id].schritt == "audit"
    assert dict(_zustaende(sp, a.id))[db.id] is LaufZustand.ABGEBROCHEN
    with pytest.raises(Abgelehnt, match="Der Lauf läuft nicht"):
        d.lauf_ergebnis(a.id, db.id, voll("audit:db"))
    with pytest.raises(Abgelehnt, match="Nichts zu beenden"):
        d.lauf_fehlgeschlagen(a.id, db.id, "zu spät")
    assert dict(_zustaende(sp, a.id))[db.id] is LaufZustand.ABGEBROCHEN
