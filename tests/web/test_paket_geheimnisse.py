"""Die Brücke gibt die Geheimwerte des Projekts an die Schwärzung des Eingabepakets (01 §8,
K9b, A832). Die Werte sind harmlos (`HARMLOS`, keine Geheimnisform); geschwärzt werden sie nur,
weil sie als Geheimnis einer Verbindung des Projekts gespeichert sind."""

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import bruecke
from schwabencode_web.projekte.geheimnisse import verschluesseln
from schwabencode_web.projekte.models import (
    Arbeitsort,
    Modellprofil,
    Umgebung,
    Verbindung,
    VerbindungArt,
)
from schwabencode_web.projekte.verbindungen import projektgeheimnisse
from tests.hilfen.kuerzstellen import HARMLOS, MIT_NUL
from tests.hilfen.web_seiten import Besetzung
from tests.web.handlung_hilfen import aufgabe, bereit, lauf

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _verbindung(art: str, geheim: Mapping[str, Any]) -> Verbindung:
    return Verbindung.objects.create(
        name=f"{art}-{Verbindung.objects.count()}",
        art=art,
        einstellungen={},
        geheimnisse=verschluesseln(dict(geheim)),
    )


def _forgejo(b: Besetzung) -> None:
    v = b.projekt.forgejo
    v.geheimnisse = verschluesseln({"code_token": HARMLOS})
    v.save()


def _sandbox(b: Besetzung) -> None:
    b.projekt.sandbox = _verbindung(VerbindungArt.SSH, {"privater_schluessel": HARMLOS})
    b.projekt.save()


def _umgebung(b: Besetzung) -> None:
    ssh = _verbindung(VerbindungArt.SSH, {"privater_schluessel": HARMLOS})
    Umgebung.objects.create(projekt=b.projekt, art="dev", ssh=ssh, arbeitsverzeichnis="/srv/a")


def _projektprofil(b: Besetzung) -> None:
    v = _verbindung(VerbindungArt.LLM, {"api_schluessel": HARMLOS})
    Modellprofil.objects.create(projekt=b.projekt, name="pruefer", verbindung=v, modell="m")


def _instanzprofil(b: Besetzung) -> None:
    v = _verbindung(VerbindungArt.LLM, {"api_schluessel": HARMLOS})
    Modellprofil.objects.update_or_create(
        projekt=None, name="pruefer", defaults={"verbindung": v, "modell": "m"}
    )


ARTEN: dict[str, Callable[[Besetzung], None]] = {
    "forgejo": _forgejo,
    "sandbox": _sandbox,
    "umgebung": _umgebung,
    "projektprofil": _projektprofil,
    "instanzprofil": _instanzprofil,
}


@pytest.mark.parametrize("art", ARTEN)
def test_geheimwert_jeder_verbindung_steht_nicht_im_eingabepaket(b: Besetzung, art: str) -> None:
    """Die kurze Beschreibung trägt den Wert, der nur als Geheimnis einer Verbindung des
    Projekts bekannt ist. In `Schrittlauf.eingabe` steht er nicht, auch nicht über ein NUL
    hinweg, das erst beim Speichern wegfiele."""
    ARTEN[art](b)
    a = aufgabe(b, "triage", beschreibung="Bitte prüfen.")
    lauf_id = lauf(b, a, "triage", LaufZustand.WARTEND, modellprofil="klein").id

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        roh = dict(bruecke.kern_rohdaten(dienst, k))
        roh["issue_text"] = f"vorher {HARMLOS} mitte {MIT_NUL} nachher"
        return roh

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik, spiegel_fabrik=None)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.ERGEBNIS
    paket = json.dumps(x.eingabe, ensure_ascii=False)
    assert "vorher" in paket and HARMLOS not in paket


def test_projektgeheimnisse_ohne_sandbox_ohne_profilverbindung_und_unlesbar(b: Besetzung) -> None:
    """Eine leere Sandbox, ein Profil ohne Verbindung und eine unlesbare Verbindung tragen nichts
    bei und brechen nichts; die lesbaren Werte kommen trotzdem."""
    _forgejo(b)
    b.projekt.sandbox = None
    b.projekt.arbeitsort = Arbeitsort.DEV_SSH  # ohne Sandbox (Check-Regel)
    b.projekt.save()
    Modellprofil.objects.create(projekt=b.projekt, name="pruefer", verbindung=None, modell="m")
    kaputt = Verbindung.objects.create(
        name="kaputt", art=VerbindungArt.SSH, einstellungen={}, geheimnisse=b"unlesbar"
    )
    Umgebung.objects.create(projekt=b.projekt, art="dev", ssh=kaputt, arbeitsverzeichnis="/srv/a")
    assert HARMLOS in projektgeheimnisse(b.projekt)
