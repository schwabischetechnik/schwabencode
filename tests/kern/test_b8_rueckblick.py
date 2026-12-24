"""B8: Quellen von `rueckblick` (05 §10.16) aus dem Stand der Aufgabe."""

import json
from dataclasses import replace
from datetime import timedelta

from schwabencode_kern.befund import Status
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.uhr import BEGINN
from tests.kern.test_b6_befunde import _satz
from tests.kern.test_dienst_szenarien import _bei, _lauf, _neu


def test_laufstatistik_und_alle_befunde() -> None:
    d, sp = _neu()
    a = _bei(sp, "rueckblick", pruef_runde=2)
    ende = BEGINN + timedelta(seconds=30)
    zeit = {"begonnen_am": BEGINN, "beendet_am": ende}
    _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ZURUECKGEWIESEN, **zeit)
    _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ANGENOMMEN, **zeit)
    _lauf(sp, a, "audit:logik", LaufArt.KI, LaufZustand.FEHLGESCHLAGEN)
    _lauf(sp, a, "entscheidungen", LaufArt.UEBERSPRUNGEN, LaufZustand.ANGENOMMEN)
    sp.befund_anlegen(replace(_satz(0, 1, Status.WIDERLEGT), aufgabe=a.id))
    sp.befund_anlegen(replace(_satz(1, 2, Status.BELEGT), aufgabe=a.id))

    roh = d.rohdaten_rueckblick(a.id)
    statistik = {z["schritt"]: z for z in json.loads(roh["laufstatistik"])}
    assert set(statistik) == {"triage", "audit"}  # übersprungene Schritte zählen nicht
    assert statistik["triage"] == {
        "schritt": "triage",
        "laeufe": 2,
        "runden": 1,
        "fehlgeschlagen": 0,
        "zurueckgewiesen": 1,
        "dauer_s": 60,
    }
    assert statistik["audit"]["fehlgeschlagen"] == 1
    befunde = json.loads(roh["befunde_belegt"])
    assert [(x["runde"], x["status"], x["quelle"]) for x in befunde] == [
        (1, "widerlegt", "audit"),
        (2, "belegt", "audit"),
    ]
