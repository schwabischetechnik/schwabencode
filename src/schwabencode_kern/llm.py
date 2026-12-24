# SPDX-License-Identifier: EUPL-1.2
"""LLM-Gateway und Schein-KI (docs/spec/06 §1 und §2).

Nur `ausfuehrer.py` importiert dieses Modul. Das Gateway vertraut dem Anbieter nie: Die Antwort
wird vom Ausführer gegen das Schema geprüft.
"""

import copy
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.schnittstellen import Uhr

SchemaModus = Literal["json_schema", "json_object", "keiner"]
Transport = httpx.BaseTransport  # damit andere Module httpx nicht importieren müssen

# Abstände der Wiederholungen bei Netzfehler, Zeitlimit, 5xx, 408 und 429 (06 §1).
WARTEZEITEN_S = (5.0, 20.0, 60.0)
# Neben 5xx und Netzfehlern vorübergehend, wie in `forgejo.einordnen` (A767): 408 ist das
# Zeitlimit einer Kante. Ein Test hält beide Clients gleich, ohne gemeinsame Funktion.
VORUEBERGEHEND = (408, 429)
ANTWORTTEXT_MAX = 2000
_KEINE_ARGUMENTE = (
    "pfad",
    "ab_zeile",
    "zeilen",
    "muster",
    "alt",
    "neu",
    "befehl",
    "befehlsargumente",
    "zusammenfassung",
)


class AnbieterFehler(RuntimeError):
    """Der Anbieter hat die Anfrage endgültig nicht beantwortet.

    `wiederholbar` ist falsch bei einer Ablehnung 400–499 außer 408 und 429: Das ist ein Fehler
    der Konfiguration, kein technischer Fehler, und ein neuer Lauf änderte nichts (05 Z.51,
    A598)."""

    def __init__(self, text: str, *, wiederholbar: bool = True) -> None:
        super().__init__(text)
        self.wiederholbar = wiederholbar


@dataclass(frozen=True)
class Nachricht:
    rolle: str  # `system`, `user` oder `assistant`
    inhalt: str


@dataclass(frozen=True)
class Antwort:
    text: str
    token_eingabe: int
    token_ausgabe: int
    dauer_ms: int
    abbruchgrund: str | None = None  # `laenge`, wenn der Anbieter wegen der Länge abgebrochen hat


class Gateway(Protocol):
    """Die eine Schnittstelle, die `HttpGateway` und `ScheinGateway` umsetzen."""

    @property
    def ist_schein(self) -> bool: ...

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort: ...


def _schaetzen(text: str, zeichen_je_token: float) -> int:
    return math.ceil(len(text) / zeichen_je_token)


def _schema_text(schema: dict[str, Any]) -> str:
    return "Antworte mit einem JSON-Objekt nach diesem Schema:\n" + json.dumps(
        schema, ensure_ascii=False, sort_keys=True
    )


class HttpGateway:
    """OpenAI-kompatibler Aufruf `POST <basis_url>/chat/completions` ohne Strom (06 §1)."""

    ist_schein = False

    def __init__(
        self,
        basis_url: str,
        uhr: Uhr,
        *,
        api_schluessel: str = "",
        schema_modus: SchemaModus = "json_schema",
        zeichen_je_token: float = 3.0,
        transport: httpx.BaseTransport | None = None,
        zeitlimit_s_verbindung: int = 600,
    ) -> None:
        self._url = basis_url.rstrip("/") + "/chat/completions"
        self._uhr = uhr
        self._zeitlimit_s_verbindung = zeitlimit_s_verbindung
        self._schluessel = api_schluessel
        self._modus = schema_modus
        self._zeichen_je_token = zeichen_je_token
        self._transport = transport

    def _koerper(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
    ) -> dict[str, Any]:
        roh = [{"role": n.rolle, "content": n.inhalt} for n in nachrichten]
        koerper: dict[str, Any] = {
            "model": modell,
            "messages": roh,
            "temperature": temperatur,
            "max_tokens": max_ausgabe_token,
            "stream": False,
        }
        if self._modus == "json_schema":
            koerper["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "ausgabe", "strict": True, "schema": schema},
            }
            return koerper
        if self._modus == "json_object":
            koerper["response_format"] = {"type": "json_object"}
        text = _schema_text(schema)
        if roh and roh[0]["role"] == "system":
            roh[0] = {"role": "system", "content": roh[0]["content"] + "\n\n" + text}
        else:
            roh.insert(0, {"role": "system", "content": text})
        return koerper

    def _anbietertext(self, text: str) -> str:
        """Antworttext des Anbieters für eine Meldung: erst schwärzen, dann kürzen (A299).

        Umgekehrt bliebe von einem Schlüssel an der Grenze ein Präfix stehen, das weder der
        ganze Wert noch ein Muster mehr erkennt. Der eigene Schlüssel wird in allen seinen
        Formen geschwärzt, auch JSON-escaped oder URL-kodiert (A703)."""
        return kuerzen_geschwaerzt(text, ANTWORTTEXT_MAX, bekannt=(self._schluessel,))

    def _senden(self, koerper: dict[str, Any], zeitlimit_s: int) -> httpx.Response:
        """`zeitlimit_s` ist die Restzeit des Laufs; je Versuch gilt höchstens das Zeitlimit der
        Verbindung (02 Z.54). Ein Ablauf ist ein Netzfehler auf der Leiter (A583)."""
        kopf = {"Authorization": f"Bearer {self._schluessel}"} if self._schluessel else {}
        je_versuch = min(zeitlimit_s, self._zeitlimit_s_verbindung)
        letzter = "kein Versuch"
        for versuch in range(len(WARTEZEITEN_S) + 1):
            if versuch:
                self._uhr.schlafen(WARTEZEITEN_S[versuch - 1])
            try:
                with httpx.Client(transport=self._transport, timeout=je_versuch) as client:
                    antwort = client.post(self._url, json=koerper, headers=kopf)
            except httpx.TransportError as fehler:
                letzter = f"Netzfehler: {type(fehler).__name__}"
                continue
            if antwort.status_code in VORUEBERGEHEND or antwort.status_code >= 500:
                letzter = f"Status {antwort.status_code}"
                continue
            if antwort.status_code >= 400:
                raise AnbieterFehler(
                    f"Status {antwort.status_code}: {self._anbietertext(antwort.text)}",
                    wiederholbar=False,  # 400–499 außer 408, 429 (oben): Konfiguration (A598)
                )
            return antwort
        raise AnbieterFehler(
            f"Anbieter nicht erreichbar nach {len(WARTEZEITEN_S) + 1} Versuchen: {letzter}"
        )

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        del name  # nur die Schein-KI wählt danach ihre Datei
        koerper = self._koerper(nachrichten, schema, modell, temperatur, max_ausgabe_token)
        beginn = self._uhr.jetzt()
        antwort = self._senden(koerper, zeitlimit_s)
        dauer_ms = int((self._uhr.jetzt() - beginn).total_seconds() * 1000)
        try:
            daten = antwort.json()
            wahl = daten["choices"][0]
            text = wahl["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as fehler:
            raise AnbieterFehler(
                f"Antwort des Anbieters unlesbar: {self._anbietertext(antwort.text)}"
            ) from fehler
        if not isinstance(text, str):
            raise AnbieterFehler("Antwort des Anbieters ohne Text")
        nutzung = daten.get("usage") if isinstance(daten, dict) else None
        nutzung = nutzung if isinstance(nutzung, dict) else {}
        eingabe = nutzung.get("prompt_tokens")
        ausgabe = nutzung.get("completion_tokens")
        if not isinstance(eingabe, int):
            eingabe = _schaetzen("".join(n.inhalt for n in nachrichten), self._zeichen_je_token)
        if not isinstance(ausgabe, int):
            ausgabe = _schaetzen(text, self._zeichen_je_token)
        grund = "laenge" if wahl.get("finish_reason") == "length" else None
        return Antwort(text, eingabe, ausgabe, dauer_ms, grund)


def _fertig_runde() -> str:
    argumente: dict[str, Any] = dict.fromkeys(_KEINE_ARGUMENTE)
    argumente["zusammenfassung"] = "fertig"
    return json.dumps({"ueberlegung": "fertig", "werkzeug": "fertig", "argumente": argumente})


class ScheinGateway:
    """Die Schein-KI: Antworten aus Dateien, ohne Zufall (06 §2)."""

    ist_schein = True

    def __init__(
        self,
        ordner: Path,
        uhr: Uhr,
        *,
        fall: str = "standard",
        runde: int = 1,
        teil: str = "",
        zeichen_je_token: float = 3.0,
    ) -> None:
        self._ordner = ordner
        self._teil = teil
        self._uhr = uhr
        self._fall = fall
        self._runde = runde
        self._zeichen_je_token = zeichen_je_token
        self._aufrufe: dict[str, int] = {}
        self._folgen: dict[str, list[Any]] = {}

    def _datei(self, name: str) -> Path | None:
        teil: tuple[str, ...] = (f"{name}.{self._fall}.{self._teil}.json",) if self._teil else ()
        kandidaten = (
            *teil,
            f"{name}.{self._fall}.r{self._runde}.json",
            f"{name}.{self._fall}.json",
            f"{name}.json",
        )
        for k in kandidaten:
            pfad = self._ordner / k
            if pfad.is_file():
                return pfad
        return None

    def _text(self, name: str) -> str:
        pfad = self._datei(name)
        if pfad is None:
            raise AnbieterFehler(f"Keine Schein-Antwort {name!r} in {self._ordner}")
        if name != "folge":
            return pfad.read_text(encoding="utf-8")
        if name not in self._folgen:
            geladen = json.loads(pfad.read_text(encoding="utf-8"))
            if not isinstance(geladen, list):
                raise AnbieterFehler(f"Schein-Folge {pfad.name} ist keine Liste")
            self._folgen[name] = copy.deepcopy(geladen)
        liste = self._folgen[name]
        if not liste:
            return _fertig_runde()
        return json.dumps(liste.pop(0), ensure_ascii=False)

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        del schema, modell, temperatur, max_ausgabe_token
        beginn = self._uhr.jetzt()
        if self._fall == "haengt":
            self._uhr.schlafen(zeitlimit_s)
            raise AnbieterFehler("Zeitlimit überschritten (Schein-Fall haengt)")
        nummer = self._aufrufe.get(name, 0) + 1
        self._aufrufe[name] = nummer
        if self._fall == "ungueltig" and nummer == 1:
            text = "Das ist kein gültiges JSON."
        else:
            text = self._text(name)
        dauer_ms = int((self._uhr.jetzt() - beginn).total_seconds() * 1000)
        eingabe = _schaetzen("".join(n.inhalt for n in nachrichten), self._zeichen_je_token)
        return Antwort(text, eingabe, _schaetzen(text, self._zeichen_je_token), dauer_ms)
