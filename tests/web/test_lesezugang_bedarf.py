# SPDX-License-Identifier: EUPL-1.2
"""Fix-Runde 2c-3 (F2, A1627): andere Fehler als ValueError bleiben Programmfehler. W1: 1. Bedarf
roh, 2. Bedarf `RuntimeError("Projektquelle fehlgeschlagen: <Art>")`; W2 und W3 roh. Je Weg auch
die Ansicht: der Fehler geht nach oben, die Ansicht faengt ihn nicht ab."""

from collections.abc import Callable
from typing import Any, NoReturn

import pytest

from schwabencode_kern.dienst import Dienst
from schwabencode_web.aufgaben import handumsetzung, speicher
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.laeufe import spiegel
from schwabencode_web.projekte import einrichtung
from schwabencode_web.uebersicht import neue_aufgabe
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.web.handlung_hilfen import aufgabe, bereit, senden, version

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]

ARTEN = [TypeError, AttributeError, KeyError]


def _kaputt(art: type[Exception]) -> Callable[..., NoReturn]:
    def kaputt(*_a: Any, **_kw: Any) -> NoReturn:
        raise art("programmfehler")

    return kaputt


def _ohne(monkeypatch: pytest.MonkeyPatch, *, w1: bool, w2: bool) -> None:
    """Stellt die beiden anderen Wege ab, damit nur der geprueften Weg an den Zugang kommt."""
    if w1:
        monkeypatch.setattr(spiegel, "definitionsordner", lambda p: None)
    if w2:
        monkeypatch.setattr(handumsetzung, "planbefehle", lambda p: None)


def _hand(monkeypatch: pytest.MonkeyPatch, schritt: str) -> tuple[Any, str, Any]:
    b = bereit(monkeypatch)
    a = aufgabe(b, schritt)
    daten = {
        **sf.formdaten(sf.formschema_fuer(schritt), voll(schritt)),
        "erwartete_version": str(version(a)),
    }
    return b, f"/p/{b.projekt.kurz}/a/{a.id}/schritt/{schritt}/hand/", daten


@pytest.mark.parametrize("art", ARTEN)
def test_w1_erster_bedarf_roh_zweiter_bedarf_als_art(
    art: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(einrichtung, "spiegel_zugang", _kaputt(art))
    dienst = speicher.dienst_fuer(fabrik.projekt())
    with pytest.raises(art) as erster:
        dienst.definition("triage")
    assert type(erster.value) is art
    with pytest.raises(RuntimeError) as zweiter:
        dienst.definition("triage")
    assert type(zweiter.value) is RuntimeError
    assert str(zweiter.value) == f"Projektquelle fehlgeschlagen: {art.__name__}"


@pytest.mark.parametrize("art", ARTEN)
def test_w2_roh(art: type[Exception], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handumsetzung, "lesezugang_fuer", _kaputt(art))
    with pytest.raises(art) as fehler:
        handumsetzung.planbefehle(fabrik.projekt())
    assert type(fehler.value) is art


@pytest.mark.parametrize("art", ARTEN)
def test_w3_roh_auch_durch_lesen(art: type[Exception]) -> None:
    projekt = fabrik.projekt()
    with pytest.raises(art) as fehler:
        Dienst._lesen(lambda: spiegel.spiegel_hauptzweig(projekt, lesezugang_fuer=_kaputt(art)))
    assert type(fehler.value) is art


@pytest.mark.parametrize("art", ARTEN)
def test_w1_ansicht_faengt_den_programmfehler_nicht(
    art: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    issue = {"title": "Zaehler", "body": "Text", "state": "open", "pull_request": None}
    monkeypatch.setattr(neue_aufgabe.anschluss, "lesen", lambda projekt, nr: issue)
    _ohne(monkeypatch, w1=False, w2=True)
    b = bereit(monkeypatch)
    monkeypatch.setattr(einrichtung, "spiegel_zugang", _kaputt(art))
    with pytest.raises(art):
        senden(
            b, "entwickler", f"/p/{b.projekt.kurz}/aus-issue/", {"nr": 12, "aktion": "uebernehmen"}
        )


@pytest.mark.parametrize("art", ARTEN)
def test_w2_ansicht_faengt_den_programmfehler_nicht(
    art: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    _ohne(monkeypatch, w1=True, w2=False)
    b, url, daten = _hand(monkeypatch, "planentwurf")
    monkeypatch.setattr(handumsetzung, "lesezugang_fuer", _kaputt(art))
    with pytest.raises(art):
        senden(b, "entwickler", url, daten)


@pytest.mark.parametrize("art", ARTEN)
def test_w3_ansicht_faengt_den_programmfehler_nicht(
    art: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    _ohne(monkeypatch, w1=True, w2=True)
    b, url, daten = _hand(monkeypatch, "plan-review")
    vorgaben = spiegel.spiegel_hauptzweig.__kwdefaults__
    assert vorgaben is not None
    monkeypatch.setitem(vorgaben, "lesezugang_fuer", _kaputt(art))
    with pytest.raises(art):
        senden(b, "entwickler", url, daten)
