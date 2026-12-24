# SPDX-License-Identifier: EUPL-1.2
"""Die Stelle im Dienst, an der B5b den Arbeitsplatz eines Laufs öffnet (07 §1, 08 §11).

Bedürfnisse von B5a (an-k4 Einträge 2 bis 4), Annahmen A277 bis A279. Die Umsetzungen
`SandboxArbeitsplatz` und `SshArbeitsplatz` kommen mit B5a; hier steht eine Attrappe."""

import inspect
import re
from dataclasses import MISSING, fields
from typing import Any

import pytest

from schwabencode_kern.arbeitsplatz import ArbeitsplatzFehler, container_name, handcontainer_name
from schwabencode_kern.definition import projektdatei_lesen
from schwabencode_kern.dienst import (
    Abgelehnt,
    Arbeitsplatzwahl,
    arbeitsplatz_oeffnen,
    container_kennung,
    handpruefung_platz,
    pruefbefehle_ausfuehren,
    pruefeingabe_aus,
)
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Treffer
from schwabencode_kern.zustand import LaufArt, LaufZustand

TOML = """
[projekt]
beschreibung = "Demo."

[befehle]
einrichten = ""
test = "pytest -q"
lint = ""
typen = "mypy src"

[sandbox]
abbild = "python:3.13"
zeitlimit_befehl_s = 120

[pruefungen]
sperrend = ["test", "lint"]
zusatz = ["typen"]

[sperrliste]
pfade = ["migrations/**"]
"""


def _projektdatei() -> Any:
    lesung = projektdatei_lesen(TOML, "sandbox")
    assert lesung.projekt is not None
    return lesung.projekt


class Platz:
    """Attrappe des Protokolls `Arbeitsplatz`: zeichnet Aufrufe auf."""

    def __init__(self) -> None:
        self.aufrufe: list[tuple[str, ...]] = []

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        self.aufrufe.append(("ausfuehren", befehl, str(zeitlimit_s)))
        return Befehlsergebnis(exit_code=0, ausgabe="ok", dauer_ms=1, zeitlimit_erreicht=False)

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        self.aufrufe.append(("suchen", muster, pfad))
        return [Treffer("a.py", 1, muster, "")]

    def lesen(self, pfad: str) -> bytes:
        if pfad == "fehlt.py":
            raise ArbeitsplatzFehler("nicht da")
        return "inhält".encode()


def _lauf(nummer: int = 4) -> Lauf:
    return Lauf(1, 7, "pruefungen", LaufArt.PROGRAMM, LaufZustand.LAEUFT, nummer=nummer)


def test_die_fabrik_des_arbeitsorts_wird_mit_der_wahl_gerufen() -> None:
    gesehen: list[Arbeitsplatzwahl] = []
    platz = Platz()

    def sandbox(wahl: Arbeitsplatzwahl) -> Any:
        gesehen.append(wahl)
        return platz

    def dev(wahl: Arbeitsplatzwahl) -> Any:
        raise AssertionError("falsche Fabrik")

    p = _projektdatei()
    a = Aufgabe(id=7, projekt="demo-1")
    erg = arbeitsplatz_oeffnen(
        {"sandbox": sandbox, "dev_ssh": dev},
        arbeitsort="sandbox",
        a=a,
        lauf=_lauf(),
        projektdatei=p,
        erlaubte_befehle=("test",),
    )
    assert erg is platz
    (wahl,) = gesehen
    assert (wahl.arbeitsort, wahl.projekt_kennung, wahl.aufgabe_id, wahl.lauf_nummer) == (
        "sandbox",
        "demo-1",
        7,
        4,
    )
    assert wahl.befehle["test"] == "pytest -q" and wahl.sandbox.abbild == "python:3.13"
    assert wahl.erlaubte_befehle == ()  # in der Sandbox gilt die Liste nicht (02)


def test_dev_ssh_bekommt_die_erlaubten_befehle() -> None:
    gesehen: list[Arbeitsplatzwahl] = []
    lesung = projektdatei_lesen(TOML, "dev_ssh")
    assert lesung.projekt is not None
    arbeitsplatz_oeffnen(
        {"dev_ssh": lambda w: gesehen.append(w) or Platz()},
        arbeitsort="dev_ssh",
        a=Aufgabe(id=7, projekt="demo"),
        lauf=_lauf(),
        projektdatei=lesung.projekt,
        erlaubte_befehle=["test", "lint"],
    )
    assert gesehen[0].erlaubte_befehle == ("test", "lint")


def test_ohne_fabrik_fuer_den_arbeitsort_wird_abgelehnt() -> None:
    with pytest.raises(Abgelehnt, match="Arbeitsort"):
        arbeitsplatz_oeffnen(
            {},
            arbeitsort="sandbox",
            a=Aufgabe(id=7, projekt="demo"),
            lauf=_lauf(),
            projektdatei=_projektdatei(),
            erlaubte_befehle=(),
        )


def test_erlaubte_befehle_ohne_vorgabe() -> None:
    """Befund 7 (K8c): `erlaubte_befehle` hat nirgends eine Vorgabe. Leer hieße bei `dev_ssh`
    „alle“; ein vergessener Parameter darf das nicht still bedeuten."""
    for f in (arbeitsplatz_oeffnen, handpruefung_platz):
        assert (
            inspect.signature(f).parameters["erlaubte_befehle"].default is inspect.Parameter.empty
        )
    feld = {f.name: f for f in fields(Arbeitsplatzwahl)}["erlaubte_befehle"]
    assert feld.default is MISSING and feld.default_factory is MISSING
    ohne: Any = arbeitsplatz_oeffnen  # bewusst ohne den Pflichtparameter gerufen
    with pytest.raises(TypeError, match="erlaubte_befehle"):
        ohne(
            {"sandbox": lambda w: Platz()},
            arbeitsort="sandbox",
            a=Aufgabe(id=7, projekt="demo"),
            lauf=_lauf(),
            projektdatei=_projektdatei(),
        )
    ohne = handpruefung_platz
    with pytest.raises(TypeError, match="erlaubte_befehle"):
        ohne(
            {"sandbox": lambda w: Platz()},
            arbeitsort="sandbox",
            a=Aufgabe(id=7, projekt="demo"),
            projektdatei=_projektdatei(),
        )


def test_lauf_ohne_nummer_wird_abgelehnt() -> None:
    """Review K8d C1, Befund 2: Ein Lauf ohne Nummer (0) wird `Abgelehnt`, kein nacktes
    `ValueError` aus der Namensbildung, und die Fabrik wird nicht gerufen."""
    gesehen: list[Arbeitsplatzwahl] = []
    with pytest.raises(Abgelehnt, match="Der Lauf hat noch keine Nummer"):
        arbeitsplatz_oeffnen(
            {"sandbox": lambda w: gesehen.append(w) or Platz()},
            arbeitsort="sandbox",
            a=Aufgabe(id=7, projekt="demo"),
            lauf=_lauf(0),
            projektdatei=_projektdatei(),
            erlaubte_befehle=(),
        )
    assert gesehen == []


def test_handcontainer_name_schema() -> None:
    """Befund 6 (A706): `sc-<projekt>-<aufgabe>-hand-<8 hex>`, je Aufruf ein neuer Name."""
    eins, zwei = handcontainer_name("demo-1", 7), handcontainer_name("demo-1", 7)
    assert HAND_NAME.fullmatch(eins) and HAND_NAME.fullmatch(zwei)
    assert eins != zwei
    with pytest.raises(ValueError):
        handcontainer_name("demo-1", 0)
    with pytest.raises(ValueError):
        handcontainer_name("-demo", 7)


def test_lauf_oeffnet_mit_container_name() -> None:
    """A707: Den Namen des Containers bildet der Kern, die Fabrik übernimmt ihn."""
    gesehen: list[Arbeitsplatzwahl] = []
    arbeitsplatz_oeffnen(
        {"sandbox": lambda w: gesehen.append(w) or Platz()},
        arbeitsort="sandbox",
        a=Aufgabe(id=7, projekt="demo-1"),
        lauf=_lauf(4),
        projektdatei=_projektdatei(),
        erlaubte_befehle=(),
    )
    assert gesehen[0].container == container_name("demo-1", 7, 4) == "sc-demo-1-7-4"


HAND_NAME = re.compile(r"sc-demo-1-7-hand-[0-9a-f]{8}")


def test_handpruefung_platz_mit_fabrik_nie_none() -> None:
    """F1, Auflage c (K8b): Ist für den Arbeitsort eine Fabrik registriert, gibt es immer eine
    Fabrik für die Handprüfung. Befund 6 (K8c, A706): Sie öffnet mit `lauf_nummer` 0 und einem
    eigenen Containernamen je Öffnen, nicht mit der geratenen Nummer des künftigen Laufs."""
    gesehen: list[Arbeitsplatzwahl] = []
    platz = Platz()
    oeffnen = handpruefung_platz(
        {"sandbox": lambda w: gesehen.append(w) or platz},
        arbeitsort="sandbox",
        a=Aufgabe(id=7, projekt="demo-1"),
        projektdatei=_projektdatei(),
        erlaubte_befehle=(),
    )
    assert oeffnen is not None
    assert gesehen == []  # geöffnet wird erst beim Aufruf
    assert oeffnen() is platz
    assert oeffnen() is platz
    erste, zweite = gesehen
    assert (erste.arbeitsort, erste.aufgabe_id, erste.lauf_nummer) == ("sandbox", 7, 0)
    assert HAND_NAME.fullmatch(erste.container) and HAND_NAME.fullmatch(zweite.container)
    assert erste.container != zweite.container  # zwei Prüfungen, zwei Container


def test_handpruefung_platz_ohne_jede_fabrik_ist_none() -> None:
    """F1 (00 Z.72, A704): Nur ohne jede Fabrik (B3) prüft der Handweg ohne Beweise."""
    assert (
        handpruefung_platz(
            {},
            arbeitsort="sandbox",
            a=Aufgabe(id=7, projekt="demo-1"),
            projektdatei=_projektdatei(),
            erlaubte_befehle=(),
        )
        is None
    )


def test_handpruefung_platz_fehlende_fabrik_des_arbeitsorts_lehnt_ab() -> None:
    """Befund 1 (K8b-Review, A704): Ist eine Fabrik konfiguriert, nur nicht für diesen
    Arbeitsort, gibt es keinen Weg ohne Beweise. Das Öffnen lehnt ab."""
    oeffnen = handpruefung_platz(
        {"dev_ssh": lambda w: Platz()},
        arbeitsort="sandbox",
        a=Aufgabe(id=7, projekt="demo-1"),
        projektdatei=_projektdatei(),
        erlaubte_befehle=(),
    )
    assert oeffnen is not None
    with pytest.raises(Abgelehnt, match="Kein Arbeitsplatz für Arbeitsort 'sandbox'"):
        oeffnen()


@pytest.mark.parametrize(
    ("kurz", "gut"), [("demo", True), ("a1-b", True), ("-ab", False), ("", False)]
)
def test_container_kennung_ist_kurz_wenn_docker_tauglich(kurz: str, gut: bool) -> None:
    if gut:
        assert container_kennung(kurz) == kurz
    else:
        with pytest.raises(Abgelehnt):
            container_kennung(kurz)


def test_pruefbefehle_laufen_sperrend_dann_zusatz_leere_nicht() -> None:
    platz = Platz()
    erg = pruefbefehle_ausfuehren(platz, _projektdatei())
    assert list(erg) == ["test", "typen"]  # `lint` ist leer und fehlt (08 Z.33)
    assert platz.aufrufe == [("ausfuehren", "test", "120"), ("ausfuehren", "typen", "120")]


def test_pruefeingabe_sucht_und_liest_ueber_den_arbeitsplatz() -> None:
    platz = Platz()
    e = pruefeingabe_aus(
        platz,
        _projektdatei(),
        plan=(),
        aufgabentext="T",
        diff="",
        dateien=(),
        commit_nachrichten=(),
        befehlsergebnisse={},
        sperrliste_pfade=("x/**",),
    )
    assert e.suche("Name") == [Treffer("a.py", 1, "Name", "")]
    assert platz.aufrufe == [("suchen", "Name", ".")]
    assert e.lesen("a.py") == "inhält" and e.lesen("fehlt.py") is None
    assert (e.sperrend, e.zusatz) == (("test", "lint"), ("typen",))
    assert e.sperrliste_pfade == ("migrations/**", "x/**")
