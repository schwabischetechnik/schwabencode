"""Hilfen für die Seiten-, Rechte- und Sichtbarkeitstests von B3 (09 §2–§4, §9).

- `ScheinAbfrage`: Schein der Repo-Abfrage (09 §2). Zählt Aufrufe, liefert ein festes Ergebnis
  oder wirft den eingestellten Fehler. Es geht keine Anfrage an Forgejo.
- `ScheinInstanz`: Schein des Instanzvergleichs (E27).
- `Besetzung`: ein Projekt mit je einem Nutzer pro Rolle, dazu ein Nicht-Mitglied, ein
  Instanz-Admin ohne Rolle und ein inaktiver Leser.
- `angemeldet`: ein Test-Client mit Sitzung des Nutzers (der OAuth-Weg kommt in W3b).
"""

from dataclasses import dataclass, field

import pytest
from django.test import Client

from schwabencode_web import sichtbarkeit
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Projekt, Rolle
from tests.hilfen import web_fabrik as fabrik

# Rollen der Seitentests in der Reihenfolge der Spalten von 09 §3, dazu die Sonderfälle.
ROLLEN = ("leser", "entwickler", "leitung", "admin")


@dataclass
class ScheinAbfrage:
    """Schein für `sichtbarkeit.anschluss.leserecht`."""

    ergebnis: bool = True
    fehler: Exception | None = None
    aufrufe: list[tuple[int, int]] = field(default_factory=list)

    def __call__(self, nutzer: Nutzer, projekt: Projekt) -> bool:
        self.aufrufe.append((nutzer.pk, projekt.pk))
        if self.fehler is not None:
            raise self.fehler
        return self.ergebnis


@dataclass
class ScheinInstanz:
    """Schein für `sichtbarkeit.anschluss.anmelde_instanz` (E27)."""

    fremd: set[int] = field(default_factory=set)  # pk der Forgejo-Verbindungen anderer Instanzen

    def __call__(self, projekt: Projekt) -> bool:
        return projekt.forgejo_id not in self.fremd


@dataclass
class Besetzung:
    projekt: Projekt
    rollen: dict[str, Nutzer]
    fremder: Nutzer
    instanz_admin: Nutzer
    inaktiv: Nutzer

    def nutzer(self, wer: str) -> Nutzer:
        """`leser` … `admin`, `fremder`, `instanz_admin` oder `inaktiv`."""
        if wer in self.rollen:
            return self.rollen[wer]
        wert: Nutzer = getattr(self, wer)
        return wert


def besetzung(**projektwerte: object) -> Besetzung:
    projekt = fabrik.projekt(**projektwerte)
    rollen = {}
    for name in ROLLEN:
        n = fabrik.nutzer(f"{name}-{projekt.kurz}")
        Rolle.objects.create(projekt=projekt, nutzer=n, rolle=name)
        rollen[name] = n
    inaktiv = fabrik.nutzer(f"inaktiv-{projekt.kurz}", is_active=False)
    Rolle.objects.create(projekt=projekt, nutzer=inaktiv, rolle="leser")
    return Besetzung(
        projekt=projekt,
        rollen=rollen,
        fremder=fabrik.nutzer(f"fremder-{projekt.kurz}"),
        instanz_admin=fabrik.nutzer(f"iadmin-{projekt.kurz}", ist_instanz_admin=True),
        inaktiv=inaktiv,
    )


def angemeldet(nutzer: Nutzer | None) -> Client:
    client = Client()
    if nutzer is not None:
        client.force_login(nutzer)
    return client


def schein_einsetzen(
    monkeypatch: pytest.MonkeyPatch, abfrage: ScheinAbfrage, instanz: ScheinInstanz | None = None
) -> None:
    """Setzt die Scheine in `sichtbarkeit.anschluss` ein."""
    monkeypatch.setattr(sichtbarkeit.anschluss, "leserecht", abfrage)
    monkeypatch.setattr(sichtbarkeit.anschluss, "anmelde_instanz", instanz or ScheinInstanz())
