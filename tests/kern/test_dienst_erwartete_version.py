# SPDX-License-Identifier: EUPL-1.2
"""A4q-3: optimistisches Sperren mit `erwartete_version` an den menschlichen Befehlen (02 Z.346,
A179). Stimmt die Version nicht, wird nichts geändert; ohne Angabe (`None`) wird nicht verglichen.

Die Aufbauten kommen aus test_dienst_nutzer.py: dort wird jeder Befehl mit „anna“ angenommen, die
Aufgabe des Befehls hat die Kennung 1. Geprüft werden beide Wege der EINEN Prüfstelle: über
`_aktiv` (13 Befehle) und über die drei direkten Sperrstellen `fortsetzen`, `abbrechen`,
`fortsetzen_in`."""

import inspect
from collections.abc import Callable
from dataclasses import replace

import pytest

from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_dienst_nutzer import BEFEHLE, Aufbau, _bei, _bild, _lauf

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "chat:entwurf",
        "chat:nachricht",
        "erkundung",
        "f-sammeln",
        "f-ursache",
        "planentwurf",
        "plankorrektur",
        "triage",
        "umsetzung:n1",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
GEAENDERT = "Der Stand hat sich geändert, bitte neu laden"


def _befund_entscheiden() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, 1)
    (f1,) = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=1, befunde=liste)
    _lauf(sp, a, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    return (
        sp,
        lambda n, **kw: d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", n, **kw),
        lambda: [x.entschieden_von for x in sp.befund_saetze],
    )


# Alle Befehle auf einer bestehenden Aufgabe; `fehler_melden` legt eine neue an (nichts zu
# vergleichen), ebenso `aufgabe_anlegen` und `aufgabe_aus_issue` (Kernplan Z.570).
MIT_VERSION: dict[str, Callable[[], Aufbau]] = {
    **{k: v for k, v in BEFEHLE.items() if k != "fehler_melden"},
    "befund_entscheiden": _befund_entscheiden,
}

OEFFENTLICH = {
    "folgeaufgabe_anlegen",
    "lauf_starten",
    "neu_starten",
    "ueberspringen",
    "handergebnis",
    "annehmen",
    "zurueckweisen",
    "pausieren",
    "fortsetzen",
    "abbrechen",
    "fortsetzen_in",
    "rundengrenze_entscheiden",
    "deploy_ausloesen",
    "chat_entwurf",
    "chat_nachricht",
    "befund_entscheiden",
}


def _aufbau(name: str) -> Aufbau:
    return MIT_VERSION[name]()


@pytest.mark.parametrize("name", sorted(MIT_VERSION))
def test_passende_version_wird_angenommen(name: str) -> None:
    sp, aufruf, gelesen = _aufbau(name)
    aufruf("anna", erwartete_version=sp.aufgaben[1].version)
    assert "anna" in gelesen()


@pytest.mark.parametrize("abstand", [-1, 1])
@pytest.mark.parametrize("name", sorted(MIT_VERSION))
def test_veraltete_version_wird_abgelehnt_und_nichts_geschrieben(name: str, abstand: int) -> None:
    sp, aufruf, _ = _aufbau(name)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match=GEAENDERT):
        aufruf("anna", erwartete_version=sp.aufgaben[1].version + abstand)
    assert _bild(sp) == vorher


def test_ohne_angabe_wird_nicht_verglichen() -> None:
    sp, aufruf, gelesen = _aufbau("fortsetzen")
    sp.aufgaben[1] = replace(sp.aufgaben[1], version=9)
    aufruf("anna")
    assert gelesen() == ["anna"]


def test_jeder_menschliche_befehl_auf_einer_aufgabe_kennt_den_parameter() -> None:
    """Wächter: die 16 Befehle aus Kernplan Z.570 tragen `erwartete_version` als Schlüsselwort mit
    Vorgabe `None`; die Programmereignisse und die drei Anlegebefehle tragen ihn nicht."""
    for name, f in inspect.getmembers(Dienst, inspect.isfunction):
        if name.startswith("_"):
            continue
        p = inspect.signature(f).parameters.get("erwartete_version")
        if name in OEFFENTLICH:
            assert p is not None, name
            assert (p.kind, p.default) == (inspect.Parameter.KEYWORD_ONLY, None), name
        else:
            assert p is None, name
