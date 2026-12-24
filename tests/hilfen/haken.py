# SPDX-License-Identifier: EUPL-1.2
"""Der Haken `programmregeln` des Ausführers in den Regeltests von K3 (Kernplan A4o-0a, A4o-3,
A4o-4): ein Gateway mit vorgegebenen Antworten, Rohdaten für jede Paketquelle und der Haken, wie
die Brücke (B4) ihn bindet. Im Kern ruft niemand `ausfuehren` (A201)."""

import json
from pathlib import Path
from typing import Any

from schwabencode_kern.ausfuehrer import Laufergebnis, Modellprofil, Programmregel, ausfuehren
from schwabencode_kern.definition import Definition, Frage, laden
from schwabencode_kern.llm import Antwort, Nachricht
from schwabencode_kern.paket import Rohdaten as RohdatenTyp
from schwabencode_kern.schema import programmregeln_pruefen
from schwabencode_kern.zustand import LaufArt
from tests.hilfen.uhr import FestUhr, SammelMelder

SCHRITTE = Path(__file__).resolve().parents[2] / "schritte"


class Skript:
    """Ein Gateway mit vorgegebenen Antworten, das alle Anfragen aufzeichnet (wie `Skript` in
    tests/kern/test_ausfuehrer.py): `aufrufe` die Nachrichten, `namen` den Namen je Anfrage."""

    ist_schein = False

    def __init__(self, *antworten: dict[str, Any]) -> None:
        self.antworten = [json.dumps(x) for x in antworten]
        self.aufrufe: list[list[Nachricht]] = []
        self.namen: list[str] = []

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        self.aufrufe.append(nachrichten)
        self.namen.append(name)
        return Antwort(self.antworten.pop(0), 10, 5, 0)


class Rohdaten:
    """Ein Text für jede Paketquelle der Definition, keine Ergänzung je Frage."""

    def __init__(self, d: Definition) -> None:
        self.roh = {q.quelle: f"Text zu {q.quelle}" for q in d.paket}

    def holen(self) -> dict[str, str]:
        return dict(self.roh)

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> dict[str, str]:
        return {}


def bruecke(kennung: str) -> Programmregel:
    """Der Haken für den Lauf `kennung`, wie die Brücke ihn bindet (Kernplan A4o-4, A232, A253):
    die Fragekennung steht als `frage` im Umfeld, die Gesamtprüfung (`None`) prüft ohne Umfeld."""

    def haken(wert: dict[str, Any], frage: str | None, quellen: RohdatenTyp) -> list[str]:
        umfeld = {"frage": frage} if frage else None
        return programmregeln_pruefen(kennung, wert, LaufArt.KI, umfeld)

    return haken


def ausfuehren_mit(kennung: str, gw: Skript, haken: Programmregel) -> Laufergebnis:
    """Führt die Definition `kennung` aus `schritte/` mit dem Skript-Gateway und dem Haken aus."""
    d = laden(SCHRITTE, kennung)
    return ausfuehren(
        d,
        Modellprofil("schein", "schein"),
        Rohdaten(d),
        gw,
        FestUhr(),
        SammelMelder(),
        programmregeln=haken,
    )
