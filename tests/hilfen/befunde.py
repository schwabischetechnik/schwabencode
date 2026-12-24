# SPDX-License-Identifier: EUPL-1.2
"""Befunde für die Tests des Schritts `befunde` (T-002 B1 A4j-2a2a0).

`befunde_liste` baut die Liste `ausgabe.befunde` (rein), `befunde_aufbauen` legt zu einer solchen
Liste die Sätze im Speicher an. Eine Wahrheit: Zahlen, Liste und Sätze eines Falls stammen aus
derselben Hilfe."""

from typing import Any

from schwabencode_kern.befund import Befund, BefundSatz, Schwere, Status, fingerabdruck
from schwabencode_kern.kette import Aufgabe, aktuelle_runde
from schwabencode_kern.zustand import grundkennung
from tests.hilfen.speicher import MemSpeicher

_GRUPPE = "code"


def befund_fuer(i: int) -> Befund:
    """Der `i`-te Beispielbefund; `datei` und `stelle` hängen von `i` ab (verschiedene
    Fingerabdrücke), die Schwere ist `warnung` (ein Satz, den niemand übernimmt, zählt nie
    offen)."""
    return Befund(
        art="logikfehler",
        schwere=Schwere.WARNUNG,
        datei=f"src/beispiel_{i}.py",
        zeile=i + 1,
        titel=f"Befund {i}",
        stelle=f"stelle {i}",
        folge="",
        vorschlag="",
        pruefung=None,
    )


def befunde_liste(belegt: int, offen: int) -> list[dict[str, Any]]:
    """`ausgabe.befunde`: `belegt` Einträge mit Status `belegt`, dann `offen` mit `unentschieden`;
    bei 0/0 leer."""
    stati = ["belegt"] * belegt + ["unentschieden"] * offen
    return [
        {
            "fingerabdruck": fingerabdruck(befund_fuer(i), _GRUPPE),
            "status": s,
            "linsen": [],
            "beleg": None,
        }
        for i, s in enumerate(stati)
    ]


def befunde_aufbauen(
    sp: MemSpeicher, a: Aufgabe, liste: list[dict[str, Any]], mit_stati: bool = False
) -> list[str]:
    """Legt zur Liste die Sätze (Gruppe code) in der Runde an, die ein Lauf von `befunde` jetzt
    trägt, mit Status `vermutet`, mit `mit_stati` mit dem Status des Listeneintrags (die Quelle
    von `belegt` und `offene_faelle` sind die Sätze). Ein schon vorhandener Satz bleibt
    unverändert. Gibt die Fingerabdrücke der ganzen Liste zurück."""
    runde = aktuelle_runde(a, "befunde")
    vorhanden = {
        x.fingerabdruck for x in sp.befunde(a.id, runde) if grundkennung(x.quelle) != "plan-review"
    }
    for i, eintrag in enumerate(liste):
        befund = befund_fuer(i)
        assert eintrag["fingerabdruck"] == fingerabdruck(befund, _GRUPPE)  # Prüfaussage der Hilfe
        if eintrag["fingerabdruck"] not in vorhanden:
            fp = eintrag["fingerabdruck"]
            status = Status(eintrag["status"]) if mit_stati else Status.VERMUTET
            sp.befund_anlegen(
                BefundSatz(a.id, 0, (), fp, runde, "audit:logik", befund, None, status)
            )
    return [e["fingerabdruck"] for e in liste]
