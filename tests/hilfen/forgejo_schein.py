"""Schein-Forgejo für Tests (04 §11): ein httpx-Schein-Transport mit Zähler und eine Ratenzeile im
Arbeitsspeicher. Keine echte Anfrage verlässt den Prozess."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypeVar

import httpx

from schwabencode_kern import forgejo

T = TypeVar("T")
Antwort = httpx.Response | Exception
Regel = Callable[[httpx.Request], Antwort | None]


@dataclass
class ScheinForgejo:
    """Beantwortet Anfragen nach Regeln (erste passende gewinnt), sonst mit `vorgabe`.

    `antworten` ist eine Warteschlange, die vor den Regeln gilt: je Anfrage die nächste Antwort.
    """

    vorgabe: Callable[[httpx.Request], Antwort] = field(
        default=lambda r: httpx.Response(200, json={})
    )
    regeln: list[Regel] = field(default_factory=list)
    antworten: list[Antwort] = field(default_factory=list)
    anfragen: list[httpx.Request] = field(default_factory=list)

    def _antwort(self, anfrage: httpx.Request) -> httpx.Response:
        self.anfragen.append(anfrage)
        ergebnis: Antwort | None = self.antworten.pop(0) if self.antworten else None
        for regel in self.regeln:
            if ergebnis is not None:
                break
            ergebnis = regel(anfrage)
        if ergebnis is None:
            ergebnis = self.vorgabe(anfrage)
        if isinstance(ergebnis, Exception):
            raise ergebnis
        return ergebnis

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._antwort)

    def wenn(self, methode: str, pfad: str, antwort: Callable[[httpx.Request], Antwort]) -> None:
        """Regel für Methode und Pfad (ohne `/api/v1`, ohne Abfrage)."""

        def regel(r: httpx.Request) -> Antwort | None:
            if r.method == methode and r.url.path.removeprefix("/api/v1") == pfad:
                return antwort(r)
            return None

        self.regeln.append(regel)

    def pfade(self) -> list[str]:
        return [f"{r.method} {r.url.path.removeprefix('/api/v1')}" for r in self.anfragen]


def seiten(
    eintraege: Iterable[dict[str, Any]], groesse: int = 50
) -> Callable[[httpx.Request], Antwort]:
    """Antwortet seitenweise wie Forgejo (`page` beginnt bei 1, `limit` = `groesse`)."""
    alle = list(eintraege)

    def antwort(r: httpx.Request) -> Antwort:
        seite = int(r.url.params.get("page", "1"))
        return httpx.Response(200, json=alle[(seite - 1) * groesse : seite * groesse])

    return antwort


class MemRatenzeile:
    """Ratenstand im Arbeitsspeicher; `aendern` ist der eine Schreibweg wie in der Datenbank."""

    def __init__(self, zustand: forgejo.Ratenzustand) -> None:
        self.zustand = zustand

    def aendern(self, f: Callable[[forgejo.Ratenzustand], tuple[forgejo.Ratenzustand, T]]) -> T:
        self.zustand, ergebnis = f(self.zustand)
        return ergebnis


def voller_eimer(jetzt: datetime, stoss: int = 5) -> MemRatenzeile:
    return MemRatenzeile(forgejo.Ratenzustand(marken=float(stoss), zuletzt_am=jetzt))


VERBINDUNG = forgejo.Verbindung(
    basis_url="https://forgejo.example.org",
    kommentar_token="kommentar-wert-zum-test",
    code_token="code-wert-zum-test",
    bot_name="schwabencode-bot",
)
