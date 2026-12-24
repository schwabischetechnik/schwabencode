# SPDX-License-Identifier: EUPL-1.2
"""Prüft die Zugriffsrechte am Chatstrom und die 404-Fälle.
Leser erreichen den Strom ohne abschließenden Schrägstrich und ohne Umleitung.
"""

import pytest
from asgiref.sync import async_to_sync
from django.http import StreamingHttpResponse
from django.test import AsyncClient

from tests.hilfen import web_fabrik as fabrik
from tests.web.handlung_hilfen import bereit

pytestmark = pytest.mark.db


async def _inhalt(antwort: StreamingHttpResponse) -> bytes:
    return b"".join([teil async for teil in antwort])


@pytest.mark.parametrize(
    "fall", ["leser", "anonym", "fremder", "fremde_aufgabe", "anderer_lauf", "entwurf"]
)
def test_strom_ohne_umleitung(db: None, monkeypatch: pytest.MonkeyPatch, fall: str) -> None:
    b = bereit(monkeypatch)
    a = fabrik.aufgabe() if fall == "fremde_aufgabe" else fabrik.aufgabe(projekt=b.projekt)
    ziel = fabrik.aufgabe(projekt=b.projekt) if fall == "anderer_lauf" else a
    schritt = "chat:entwurf" if fall == "entwurf" else "chat:nachricht"
    lauf = fabrik.lauf(aufgabe=ziel, schritt=schritt, zustand="angenommen")
    url = f"/p/{b.projekt.kurz}/a/{a.pk}/chat/strom?lauf={lauf.nummer}"
    client = AsyncClient()
    if fall != "anonym":
        client.force_login(b.fremder if fall == "fremder" else b.nutzer("leser"))
    antwort = async_to_sync(client.get)(url)
    if fall == "anonym":
        assert antwort.status_code == 302
        assert antwort["Location"].startswith("/anmelden/?")
    elif fall == "leser":
        assert antwort.status_code == 200 and antwort.is_async
        assert antwort["Content-Type"] == "text/event-stream"
        assert antwort["Cache-Control"] == "no-cache"
        assert antwort["X-Accel-Buffering"] == "no"
        assert async_to_sync(_inhalt)(antwort) == b"event: ende\ndata:\n\n"
    else:
        assert antwort.status_code == 404


def test_entzogene_rolle_beendet_den_laufenden_strom(
    db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Strom prüft das Recht nach (`NACHPRUEFEN_S`): Nach dem Entzug der Rolle endet er,
    obwohl der Lauf weiterläuft, statt bis zur Frist von 330 s weiterzulesen."""
    from asgiref.sync import sync_to_async

    from schwabencode_web.aufgaben import chatstrom
    from schwabencode_web.projekte.models import Rolle

    b = bereit(monkeypatch)
    a = fabrik.aufgabe(projekt=b.projekt)
    lauf = fabrik.lauf(aufgabe=a, schritt="chat:nachricht", zustand="laeuft")
    leser = b.nutzer("leser")
    takte: list[float] = []

    @sync_to_async
    def takt(sekunden: float) -> None:
        takte.append(sekunden)
        assert len(takte) < 5, "der Strom lief nach dem Entzug weiter"
        Rolle.objects.filter(projekt=b.projekt, nutzer=leser).delete()

    monkeypatch.setattr(chatstrom, "NACHPRUEFEN_S", 0.0)
    monkeypatch.setattr(chatstrom, "sleep", takt)
    client = AsyncClient()
    client.force_login(leser)
    antwort = async_to_sync(client.get)(
        f"/p/{b.projekt.kurz}/a/{a.pk}/chat/strom?lauf={lauf.nummer}"
    )
    assert antwort.status_code == 200
    assert async_to_sync(_inhalt)(antwort).endswith(b"event: ende\ndata:\n\n")
    assert len(takte) == 1
