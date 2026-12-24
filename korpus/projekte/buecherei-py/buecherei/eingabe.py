"""HTTP-nahe Eingabe: Formularwerte prüfen, Rechte prüfen, Fachlogik aufrufen, Antwort bauen."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from buecherei import ausleihe, daten

LESER = "leser"
PERSONAL = "personal"


@dataclass(frozen=True)
class Antwort:
    status: int
    inhalt: dict[str, Any] = field(default_factory=dict)


class EingabeFehler(Exception):
    """Ein Formularwert fehlt oder hat die falsche Form."""


def _ganzzahl(werte: dict[str, str], name: str) -> int:
    text = werte.get(name, "").strip()
    if not text.isdigit():
        raise EingabeFehler(f"{name} muss eine positive Ganzzahl sein")
    return int(text)


def _text(werte: dict[str, str], name: str, hoechstens: int = 200) -> str:
    text = werte.get(name, "").strip()
    if not text:
        raise EingabeFehler(f"{name} fehlt")
    if len(text) > hoechstens:
        raise EingabeFehler(f"{name} ist zu lang")
    return text


def _isbn(werte: dict[str, str]) -> str:
    isbn = werte.get("isbn", "").replace("-", "").strip()
    if len(isbn) != 13 or not isbn.isdigit():
        raise EingabeFehler("isbn muss 13 Ziffern haben")
    return isbn


def _suchen(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    treffer = daten.buecher_suchen(v, _text(werte, "text", 100))
    return Antwort(200, {"buecher": [{"id": b.id, "titel": b.titel} for b in treffer]})


def _buch_anlegen(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    exemplare = _ganzzahl(werte, "exemplare") if werte.get("exemplare") else 1
    if exemplare < 1:
        raise EingabeFehler("exemplare muss mindestens 1 sein")
    buch_id = daten.buch_anlegen(
        v, _text(werte, "titel"), _text(werte, "autor"), _isbn(werte), exemplare
    )
    return Antwort(201, {"id": buch_id})


def _buch_loeschen(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    buch_id = _ganzzahl(werte, "buch_id")
    if daten.verliehene_exemplare(v, buch_id) > 0:
        return Antwort(409, {"fehler": "Buch ist verliehen"})
    daten.buch_loeschen(v, buch_id)
    return Antwort(204)


def _ausleihen(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    mitglied_id = _ganzzahl(werte, "mitglied_id")
    if nutzer.rolle != PERSONAL and mitglied_id != nutzer.id:
        return Antwort(403, {"fehler": "Nur für sich selbst ausleihen"})
    neu = ausleihe.ausleihen(v, _ganzzahl(werte, "buch_id"), mitglied_id, date.today())
    return Antwort(201, {"id": neu})


def _eigene_ausleihe(
    v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied
) -> daten.Ausleihe:
    gefunden = daten.ausleihe_holen(v, _ganzzahl(werte, "ausleihe_id"))
    if gefunden is None:
        raise EingabeFehler("ausleihe_id unbekannt")
    if nutzer.rolle != PERSONAL and gefunden.mitglied_id != nutzer.id:
        raise PermissionError("fremde Ausleihe")
    return gefunden


def _zurueckgeben(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    gefunden = _eigene_ausleihe(v, werte, nutzer)
    gebuehr = ausleihe.zurueckgeben(v, gefunden.id, date.today())
    return Antwort(200, {"gebuehr_cent": gebuehr})


def _verlaengern(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    gefunden = _eigene_ausleihe(v, werte, nutzer)
    neu = ausleihe.verlaengern(v, gefunden.id, date.today())
    return Antwort(200, {"faellig_am": neu.isoformat()})


def _konto(v: sqlite3.Connection, werte: dict[str, str], nutzer: daten.Mitglied) -> Antwort:
    mitglied_id = _ganzzahl(werte, "mitglied_id") if werte.get("mitglied_id") else nutzer.id
    if nutzer.rolle != PERSONAL and mitglied_id != nutzer.id:
        return Antwort(403, {"fehler": "Nur das eigene Konto"})
    return Antwort(200, ausleihe.konto(v, mitglied_id, date.today()))


Handler = Callable[[sqlite3.Connection, dict[str, str], daten.Mitglied], Antwort]

AKTIONEN: dict[str, tuple[Handler, frozenset[str]]] = {
    "suchen": (_suchen, frozenset({LESER, PERSONAL})),
    "buch_anlegen": (_buch_anlegen, frozenset({PERSONAL})),
    "buch_loeschen": (_buch_loeschen, frozenset({PERSONAL})),
    "ausleihen": (_ausleihen, frozenset({LESER, PERSONAL})),
    "zurueckgeben": (_zurueckgeben, frozenset({LESER, PERSONAL})),
    "verlaengern": (_verlaengern, frozenset({LESER, PERSONAL})),
    "konto": (_konto, frozenset({LESER, PERSONAL})),
}


def bearbeiten(
    v: sqlite3.Connection, aktion: str, werte: dict[str, str], nutzer_id: int
) -> Antwort:
    nutzer = daten.mitglied_holen(v, nutzer_id)
    if nutzer is None:
        return Antwort(401, {"fehler": "nicht angemeldet"})
    if aktion not in AKTIONEN:
        return Antwort(404, {"fehler": "unbekannte Aktion"})
    handler, rollen = AKTIONEN[aktion]
    if nutzer.rolle not in rollen:
        return Antwort(403, {"fehler": "keine Berechtigung"})
    try:
        return handler(v, werte, nutzer)
    except EingabeFehler as fehler:
        return Antwort(400, {"fehler": str(fehler)})
    except PermissionError:
        return Antwort(403, {"fehler": "keine Berechtigung"})
    except ausleihe.AusleihFehler as fehler:
        return Antwort(409, {"fehler": str(fehler)})
    except sqlite3.IntegrityError:
        return Antwort(409, {"fehler": "Datensatz verletzt eine Bedingung"})
