# SPDX-License-Identifier: EUPL-1.2
"""SSE-Strom des Planungs-Chats.
Die Ansicht prüft das Leserecht und liefert bei unsichtbarem Projekt oder unpassendem
Nachrichtenlauf HTTP 404. Der Strom endet mit ende oder fehler. Während er läuft, wiederholt er
dieselbe Prüfung alle `NACHPRUEFEN_S` Sekunden und endet, sobald sie nicht mehr besteht: Wem die
Rolle entzogen wird, der liest höchstens so lange weiter, nicht bis zur Frist von 330 s.
"""

from asyncio import sleep, timeout
from collections.abc import AsyncIterator, Awaitable, Callable
from time import monotonic

from asgiref.sync import sync_to_async
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

from schwabencode_kern.rollen import Aktion
from schwabencode_web.aufgaben.handlungsansichten import sieht_nach
from schwabencode_web.aufgaben.models import Schrittlauf
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

NACHPRUEFEN_S = 10.0


class _Freigabe(HttpResponse):
    def __init__(self, projekt: Projekt, lauf: Schrittlauf) -> None:
        super().__init__()
        self.projekt = projekt
        self.lauf = lauf


@projekt_seite(Aktion.ANSEHEN)
def _pruefen(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    nummer = request.GET.get("lauf", "")
    if not nummer.isdecimal() or len(nummer) > 10:
        raise Http404
    lauf = get_object_or_404(
        Schrittlauf,
        aufgabe__projekt=projekt,
        aufgabe_id=aufgabe_id,
        nummer=int(nummer),
        schritt="chat:nachricht",
    )
    return _Freigabe(projekt, lauf)


def _daten(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "data: " + text.replace("\n", "\ndata: ") + "\n\n"


async def _immer() -> bool:
    return True


async def _strom(
    lauf: Schrittlauf, index: int = 0, darf: Callable[[], Awaitable[bool]] = _immer
) -> AsyncIterator[str]:
    frist = monotonic() + 330
    naechste_pruefung = monotonic() + NACHPRUEFEN_S
    vorher = ""
    while (rest := frist - monotonic()) > 0:
        if monotonic() >= naechste_pruefung:
            if not await darf():
                break
            naechste_pruefung = monotonic() + NACHPRUEFEN_S
        grenze = timeout(rest)
        try:
            async with grenze:
                await sync_to_async(lauf.refresh_from_db)()
                ziel = await sync_to_async(sieht_nach)(lauf)
        except TimeoutError:
            if grenze.expired():
                break
            raise
        if monotonic() >= frist:
            break
        if ziel and ziel != vorher:
            yield "event: status\n" + _daten("sieht nach: " + ziel)
        vorher = ziel
        for i, eintrag in enumerate(lauf.protokoll[index:], index):
            if monotonic() >= frist:
                break
            if eintrag.get("stufe") == "stueck":
                yield f"id: {i}\nevent: stueck\n" + _daten(eintrag["text"])
        if monotonic() >= frist:
            break
        index = max(index, len(lauf.protokoll))
        if lauf.zustand in ("fehlgeschlagen", "abgebrochen"):
            yield "event: fehler\n" + _daten(lauf.fehler)
            return
        if lauf.zustand not in ("wartend", "laeuft"):
            break
        await sleep(min(0.3, frist - monotonic()))
    yield "event: ende\ndata:\n\n"


@require_GET
async def chat_strom(request: HttpRequest, kurz: str, aufgabe_id: int) -> HttpResponseBase:
    antwort = await sync_to_async(_pruefen)(request, kurz, aufgabe_id)
    if not isinstance(antwort, _Freigabe):
        return antwort
    letzte = request.headers.get("Last-Event-ID", "")
    index = int(letzte) + 1 if len(letzte) <= 10 and letzte.isdecimal() else 0

    async def darf() -> bool:
        # Dieselbe Prüfung wie beim Öffnen: Anmeldung, Token, Sichtbarkeit, Rolle, Lauf (09 §2).
        try:
            erneut = await sync_to_async(_pruefen)(request, kurz, aufgabe_id)
        except (Http404, PermissionDenied):
            return False
        return isinstance(erneut, _Freigabe)

    return StreamingHttpResponse(
        _strom(antwort.lauf, index, darf),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
