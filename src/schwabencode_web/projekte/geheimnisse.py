# SPDX-License-Identifier: EUPL-1.2
"""Geheimnisse einer Verbindung (01 §8, 02 §2): JSON, mit Fernet und `SC_DATENSCHLUESSEL`
verschlüsselt, als Bytes in `Verbindung.geheimnisse` (A404, A428).

Entschlüsselt wird nur für die Dauer eines Aufrufs; der Klartext wird nirgends abgelegt.

Schlagbaum (01 §8 „Entschlüsselt wird nur im Worker …“, E30): Im web-Prozess wirft
`entschluesseln` `EntschluesselnInWeb`. Der Schlagbaum ist einseitig, `web_prozess_festlegen` setzt
ihn nur. Die Ausnahme A1 aus 01 §8 ist `oauth_token_lesen`: Sie liest `Nutzer.oauth_token` über die
Kennung selbst aus der Datenbank und entschlüsselt ohne den Schlagbaum, für die Sichtbarkeitsprüfung
(09 §2).
"""

import json
from collections.abc import Mapping
from typing import Any

from cryptography.fernet import Fernet
from django.conf import settings

_WEB_PROZESS: bool = False


class EntschluesselnInWeb(RuntimeError):
    """Ein Code-Weg von `web` wollte Geheimnisse entschlüsseln (01 §8, E30)."""


def web_prozess_festlegen() -> None:
    global _WEB_PROZESS
    _WEB_PROZESS = True


def _fernet() -> Fernet:
    return Fernet(settings.SC_DATENSCHLUESSEL)


def _klartext(geheim: bytes | memoryview) -> dict[str, Any]:
    daten = json.loads(_fernet().decrypt(bytes(geheim)))
    if not isinstance(daten, dict):
        raise ValueError("Geheimnisse sind kein JSON-Objekt")
    return daten


def verschluesseln(daten: Mapping[str, Any]) -> bytes:
    return _fernet().encrypt(json.dumps(dict(daten), ensure_ascii=False).encode("utf-8"))


def entschluesseln(geheim: bytes | memoryview) -> dict[str, Any]:
    """Wirft `cryptography.fernet.InvalidToken` bei fremdem Schlüssel oder verändertem Text, im
    web-Prozess `EntschluesselnInWeb`."""
    if _WEB_PROZESS:
        raise EntschluesselnInWeb("Entschlüsseln ist im web-Prozess nicht erlaubt (01 §8)")
    return _klartext(geheim)


def oauth_token_lesen(nutzer_id: int) -> str | None:
    """Ausnahme A1 (01 §8): das OAuth-Token des Nutzers, gelesen aus der Datenbank, nicht aus einem
    Objekt im Speicher. Ohne Zeile oder ohne Token `None`."""
    from schwabencode_web.konten.models import Nutzer

    geheim = Nutzer.objects.filter(pk=nutzer_id).values_list("oauth_token", flat=True).first()
    if not geheim:
        return None
    token = _klartext(geheim).get("token")
    return token if isinstance(token, str) else None
