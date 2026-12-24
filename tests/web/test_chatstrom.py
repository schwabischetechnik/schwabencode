# SPDX-License-Identifier: EUPL-1.2
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from django.test import AsyncClient

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_web.aufgaben import chatstrom
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import bruecke
from tests.hilfen.web_fabrik import aufgabe, lauf
from tests.web import handlung_hilfen
from tests.web.handlung_hilfen import bereit
from tests.web.test_chatstrom_recht import _inhalt
from tests.web.test_laeufe import _KaputtesGateway, _profil, _verbindung, _wartend
from tests.web.test_w5d_chat_nachladen import _aufruf

pytestmark = pytest.mark.db


@pytest.fixture
def strom(db: None, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    x = lauf(schritt="chat:nachricht", zustand="laeuft", protokoll=[{"stufe": "info"}])
    _aufruf(x, 1, "lesen", pfad="blume")

    @sync_to_async
    def takt(sekunden: float) -> None:
        assert sekunden == 0.3 and len(x.protokoll) == 1
        teile = x.protokoll + [{"stufe": "stueck", "text": t} for t in ("a", "b")]
        type(x).objects.filter(pk=x.pk).update(protokoll=teile, zustand="angenommen")

    async def sammeln() -> list[str]:
        return [teil async for teil in chatstrom._strom(x)]

    monkeypatch.setattr(chatstrom, "sleep", takt)
    return async_to_sync(sammeln)()


def test_folge(strom: list[str]) -> None:
    assert strom[0].startswith("event: status\n")
    teile = [f"id: {i}\nevent: stueck\ndata: {t}\n\n" for i, t in enumerate("ab", 1)]
    assert strom[1:] == [*teile, "event: ende\ndata:\n\n"]


def test_praefix(strom: list[str]) -> None:
    assert strom[0] == "event: status\ndata: sieht nach: blume\n\n"


def test_ohne_synchronous_only_operation(strom: list[str]) -> None:
    assert strom


def test_fortsetzung(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    b = bereit(monkeypatch)
    a = aufgabe(projekt=b.projekt)
    teile = [{"stufe": "info"}] + [{"stufe": "stueck", "text": t} for t in "ab"]
    x = lauf(aufgabe=a, schritt="chat:nachricht", zustand="angenommen", protokoll=teile)
    client = AsyncClient()
    client.force_login(b.nutzer("leser"))
    url = f"/p/{b.projekt.kurz}/a/{a.pk}/chat/strom?lauf={x.nummer}"
    antwort = async_to_sync(client.get)(url, headers={"Last-Event-ID": "1"})
    ende = b"event: ende\ndata:\n\n"
    assert async_to_sync(_inhalt)(antwort) == b"id: 2\nevent: stueck\ndata: b\n\n" + ende


@pytest.mark.parametrize("zustand", ["fehlgeschlagen", "abgebrochen"])
def test_fehler_nach_stueck(db: None, zustand: str) -> None:
    x = lauf(
        schritt="chat:nachricht",
        zustand=zustand,
        protokoll=[{"stufe": "stueck", "text": "a"}],
        fehler="Abbruch\r\nGrund",
    )

    async def sammeln() -> list[str]:
        return [teil async for teil in chatstrom._strom(x)]

    assert async_to_sync(sammeln)() == [
        "id: 0\nevent: stueck\ndata: a\n\n",
        "event: fehler\ndata: Abbruch\ndata: Grund\n\n",
    ]


def test_hoechstalter(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    x = lauf(schritt="chat:nachricht", zustand="wartend")
    zeit = 10.0

    async def takt(sekunden: float) -> None:
        nonlocal zeit
        assert sekunden == 0.3 and zeit < 340
        zeit += 329 if zeit == 10 else 1

    async def sammeln() -> list[str]:
        return [teil async for teil in chatstrom._strom(x)]

    monkeypatch.setattr(chatstrom, "monotonic", lambda: zeit)
    monkeypatch.setattr(chatstrom, "sleep", takt)
    assert async_to_sync(sammeln)() == ["event: ende\ndata:\n\n"]
    assert zeit == 340


def test_fehler_sendet_nur_das_gespeicherte_geschwaerzte(
    db: None, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Lauf scheitert über den echten Fehlerweg der Brücke (`_abschluss`, `fehlertext`); die
    Ausnahme trägt ein Geheimnis der Musterklasse `gitlab_token`, das keine Verbindung als
    `bekannt` führt. Der Strom sendet `lauf.fehler`, und der ist beim Speichern geschwärzt."""
    settings.SC_SCHEIN_KI = False
    geheim = "gl" + "pat-" + "Ab3x" * 6  # zur Laufzeit gebaut: kein Geheimnis im Quelltext
    b = bereit(monkeypatch)
    _profil(b, "chat", _verbindung())
    a = handlung_hilfen.aufgabe(b, "chat", issue_nr=43)
    lauf_id = _wartend(b, a, "chat:nachricht", "chat")
    text = f"Zugang {geheim} abgelehnt"
    monkeypatch.setattr(bruecke, "gateway_fuer", lambda *a, **kw: _KaputtesGateway(text))

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        return {**bruecke.kern_rohdaten(dienst, k), "projektbeschreibung": "Ein Projekt."}

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == "fehlgeschlagen" and x.fehler.startswith("AnbieterFehler")

    async def sammeln() -> list[str]:
        return [teil async for teil in chatstrom._strom(x)]

    gesendet = "".join(async_to_sync(sammeln)())
    assert "event: fehler\n" in gesendet and GESCHWAERZT in gesendet
    assert geheim not in gesendet and "glpat" not in gesendet
