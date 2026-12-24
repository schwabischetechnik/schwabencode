# SPDX-License-Identifier: EUPL-1.2
"""Brücke mit echten Commits und ohne Testtransaktion, wie im Worker: die Platzwahl unter echter
Nebenläufigkeit (06 §1; A520, A521) und die Freigabe bei abgerissener Datenbankverbindung (A534)."""

import threading
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from django.db import OperationalError, connection

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import bruecke, platz
from schwabencode_web.projekte.models import Modellprofil
from tests.web.handlung_hilfen import aufgabe, bereit, lauf

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True)]


def test_advisory_sperre_startet_bei_gleichzeitig_eins_genau_einen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eine Barrier gleich nach der Sperre (in `platz.zuordnung`) lässt beide Threads gleichzeitig
    zählen, wenn nichts sie trennt. Mit der Advisory-Sperre wartet der zweite auf den Commit des
    ersten, die Barrier läuft ab, und er sieht dessen Lauf als `laeuft`: genau einer startet.
    Ohne die Sperre zählen beide 0 und starten zwei Läufe."""
    b = bereit(monkeypatch)
    for nr in (42, 43):
        lauf(b, aufgabe(b, "triage", issue_nr=nr), "triage", LaufZustand.WARTEND, modellprofil="x")
    treffen = threading.Barrier(2, timeout=2)
    echt = platz.zuordnung

    def nach_der_sperre() -> platz.Zuordnung:
        try:
            treffen.wait()
        except threading.BrokenBarrierError:
            pass
        return echt()

    monkeypatch.setattr(platz, "zuordnung", nach_der_sperre)
    ergebnisse: list[Any] = []

    def waehlen() -> None:
        try:
            ergebnisse.append(platz.lauf_waehlen(None))
        except Exception as e:  # der Test sichert unten „keine Ausnahme“ zu
            ergebnisse.append(e)
        finally:
            connection.close()

    threads = [threading.Thread(target=waehlen) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not any(isinstance(e, Exception) for e in ergebnisse), ergebnisse
    assert len(ergebnisse) == 2 and ergebnisse.count(None) == 1
    laufend = m.Schrittlauf.objects.filter(zustand=LaufZustand.LAEUFT).count()
    assert laufend == 1


def _triage(monkeypatch: pytest.MonkeyPatch, profil: str) -> int:
    b = bereit(monkeypatch)
    Modellprofil.objects.create(projekt=b.projekt, name="klein", modell="testmodell")
    return lauf(b, aufgabe(b, "triage"), "triage", LaufZustand.WARTEND, modellprofil=profil).id


def test_abgerissene_verbindung_wird_vor_dem_fehlschlag_erneuert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Die Verbindung des Workers reißt während des Laufs ab (Neustart von PostgreSQL). Die Brücke
    verbindet vor dem Fehlschlag neu: der volle Fehlschlag wird geschrieben, der Lauf belegt seine
    Verbindung nicht weiter (A534)."""
    lauf_id = _triage(monkeypatch, "klein")

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        roh = bruecke.kern_rohdaten(dienst, k)
        assert connection.connection is not None
        connection.connection.close()
        return roh

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler.startswith(("OperationalError", "InterfaceError")), x.fehler


def test_ohne_schreibbare_datenbank_geht_der_fehler_ohne_kette_nach_oben(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stufe 3 (A534): die Verbindung des Threads wird geschlossen, und der Fehler trägt keine
    Kette zum ungeschwärzten Ausgangsfehler (01 §8)."""
    lauf_id = _triage(monkeypatch, "gibtsnicht")

    def kaputt(self: Dienst, *args: Any, **kw: Any) -> None:
        raise OperationalError("kaputt")

    monkeypatch.setattr(Dienst, "lauf_fehlgeschlagen", kaputt)

    with pytest.raises(OperationalError) as fehler:
        bruecke.lauf_starten_und_ausfuehren(lauf_id)

    assert fehler.value.__suppress_context__ and fehler.value.__cause__ is None
    assert connection.connection is None
    assert m.Schrittlauf.objects.get(pk=lauf_id).zustand == LaufZustand.LAEUFT
