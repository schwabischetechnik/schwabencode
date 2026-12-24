# SPDX-License-Identifier: EUPL-1.2
"""Hilfen der Tests zu den schreibenden Seiten (W5b-2): Besetzung mit eingerichtetem Projekt,
Aufgaben und Läufe über den `DjangoSpeicher` in Kern-Form, Absenden mit Version."""

from typing import Any

import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.kette import Lauf
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.projekte.models import Modellprofil
from tests.hilfen.commit import lauf_felder
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

# Jede Datei unter tests/web trägt die Marke (Abnahme B0, z04), auch diese Hilfsdatei.
pytestmark = pytest.mark.db

ENTSCHEIDUNGEN = [
    {
        "nr": 1,
        "frage": "Wie sollen die Freigaben sortiert werden?",
        "warum": "Die Leitung sieht mehrere offene Freigaben.",
        "optionen": [
            {"titel": "Älteste zuerst", "folge": "Lange Wartezeiten fallen auf."},
            {"titel": "Neueste zuerst", "folge": "Neue Einträge stehen oben."},
        ],
        "empfehlung": "Älteste zuerst",
        "begruendung": "Lange Wartezeiten fallen auf.",
    },
    {
        "nr": 2,
        "frage": "Welche Projekte erscheinen?",
        "warum": "Ein Projekt kann zeitweise ohne Freigaben sein.",
        "optionen": [
            {"titel": "Nur Projekte mit Freigaben", "folge": "Die Liste bleibt kurz."},
            {"titel": "Alle sichtbaren Projekte", "folge": "Auch leere Gruppen bleiben."},
        ],
        "empfehlung": "Nur Projekte mit Freigaben",
        "begruendung": "Die Liste bleibt kurz.",
    },
]


def bereit(monkeypatch: pytest.MonkeyPatch, **projektwerte: Any) -> Besetzung:
    """Besetzung (Leser bis Admin, Fremder, Instanz-Admin) mit sichtbarem Projekt."""
    cache.clear()
    schein_einsetzen(monkeypatch, ScheinAbfrage(ergebnis=True))
    projektwerte.setdefault("eingerichtet_am", timezone.now())
    return besetzung(**projektwerte)


def instanzprofil(profil: str) -> None:
    """Die Migration legt die Instanz-Profile an (02 Modellprofil); der Flush eines
    `transaction=True`-Tests löscht sie. Ein Test, der ein Profil ohne eigene Zeile braucht, legt
    es selbst an, sonst hängt er an der Reihenfolge."""
    Modellprofil.objects.get_or_create(name=profil, projekt=None)


def name(b: Besetzung, wer: str) -> str:
    return str(b.nutzer(wer).username)


def aufgabe(b: Besetzung, schritt: str, **kw: Any) -> KernAufgabe:
    kw.setdefault("issue_nr", 42)
    kw.setdefault("titel", "Freigaben nach Projekt bündeln")
    kw["kette"] = Kette(kw.get("kette", Kette.HAUPT))
    return DjangoSpeicher(b.projekt).aufgabe_neu(
        KernAufgabe(
            id=0,
            schritt=schritt,
            angelegt_von=name(b, "entwickler"),
            projekt=b.projekt.kurz,
            **kw,
        )
    )


def lauf(
    b: Besetzung,
    a: KernAufgabe,
    schritt: str,
    zustand: LaufZustand,
    art: LaufArt = LaufArt.KI,
    **kw: Any,
) -> Lauf:
    s = DjangoSpeicher(b.projekt)
    kw.setdefault("runde", 0)
    if "definition_hash" not in kw and "definition_quelle" not in kw:
        # Wie der Kern beim Anlegen (A97): Der Lauf trägt die Herkunft seiner Definition, sonst
        # vermerkt die Brücke im Protokoll (bruecke.py, A1318) "Definition seit der Anlage
        # geändert".
        kw["definition_hash"], kw["definition_quelle"] = dienst_fuer(b.projekt).herkunft(schritt)
    return s.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            nummer=len(s.laeufe(a.id)) + 1,
            **lauf_felder(schritt, kw),
        )
    )


def zeile(a: KernAufgabe) -> m.Aufgabe:
    return m.Aufgabe.objects.get(pk=a.id)


def lauf_zeile(lauf_: Lauf) -> m.Schrittlauf:
    return m.Schrittlauf.objects.get(pk=lauf_.id)


def ergebnis(x: m.Schrittlauf) -> dict[str, Any]:
    """Die gespeicherte Ausgabe eines Laufs (JSON-Objekt)."""
    assert isinstance(x.ausgabe, dict)
    return x.ausgabe


def version(a: KernAufgabe) -> int:
    return int(zeile(a).version)


def senden(b: Besetzung, wer: str, adresse: str, daten: dict[str, Any]) -> Any:
    return angemeldet(b.nutzer(wer)).post(adresse, daten)


def ohne_csrf(b: Besetzung, wer: str) -> Client:
    client = Client(enforce_csrf_checks=True)
    client.force_login(b.nutzer(wer))
    return client


def text(antwort: Any) -> str:
    return str(antwort.content.decode())
