"""Prüfhilfe für die Tabellen aus 02: ein Fall je Zeile, die Erwartung je Feld steht im Test.

Eine Zeile von 02 kann mehrere Felder nennen (`begonnen_am`, `beendet_am`). Jedes davon braucht
eine Erwartung. Ein Feld der Tabelle ohne Erwartung, ein Feld der Erwartung ohne Modellfeld und ein
Modellfeld, das 02 nicht kennt, sind Fehler (`ueberzaehlige_felder`).
"""

from dataclasses import dataclass, field

from django.db import models
from django.db.models.fields import NOT_PROVIDED

from tests.hilfen.spec_tabelle import Zeile

SPEC_02 = "02-datenmodell.md"

# Felder, die jede Tabelle trägt (02 Vorspann), und Felder, die Django selbst anlegt.
GRUNDFELDER = frozenset({"id", "angelegt_am", "geaendert_am"})


@dataclass(frozen=True)
class Feld:
    typ: type[models.Field]
    null: bool = False
    blank: bool = False
    vorgabe: object = NOT_PROVIDED
    auswahl: tuple[str, ...] | None = None
    ziel: str | None = None  # "app.Modell" bei FS und Viele-zu-viele
    loeschen: object = models.PROTECT
    eindeutig: bool = False
    weitere: dict[str, object] = field(default_factory=dict)  # z. B. {"max_length": 120}


def feldnamen(zeile: Zeile) -> list[str]:
    return [n.strip() for n in zeile.name.split(",")]


def pruefe(modell: type[models.Model], name: str, soll: Feld) -> None:
    ist = modell._meta.get_field(name)
    assert isinstance(ist, soll.typ), f"{name}: {type(ist).__name__} statt {soll.typ.__name__}"
    assert ist.null is soll.null, f"{name}: null={ist.null}"
    assert ist.blank is soll.blank, f"{name}: blank={ist.blank}"
    if soll.vorgabe is NOT_PROVIDED:
        assert not ist.has_default(), f"{name}: unerwartete Vorgabe {ist.default!r}"
    else:
        assert ist.has_default(), f"{name}: Vorgabe fehlt"
        assert ist.get_default() == soll.vorgabe, f"{name}: Vorgabe {ist.get_default()!r}"
    if soll.auswahl is None:
        assert not ist.choices, f"{name}: unerwartete Auswahl"
    else:
        werte = tuple(str(w) for w, _ in ist.choices or ())
        assert werte == soll.auswahl, f"{name}: Auswahl {werte}"
    if soll.ziel is not None:
        assert ist.related_model is not None
        ziel = f"{ist.related_model._meta.app_label}.{ist.related_model.__name__}"
        assert ziel == soll.ziel, f"{name}: zeigt auf {ziel}"
        if isinstance(ist, models.ForeignKey):
            assert ist.remote_field.on_delete is soll.loeschen, f"{name}: on_delete"
    assert ist.unique is soll.eindeutig, f"{name}: unique={ist.unique}"
    for attribut, wert in soll.weitere.items():
        assert getattr(ist, attribut) == wert, f"{name}: {attribut}={getattr(ist, attribut)!r}"


def pruefe_zeile(modell: type[models.Model], zeile: Zeile, erwartet: dict[str, Feld]) -> None:
    for name in feldnamen(zeile):
        assert name in erwartet, f"Zeile {zeile.name!r}: keine Erwartung für {name}"
        pruefe(modell, name, erwartet[name])


def ueberzaehlige_felder(
    modell: type[models.Model], erwartet: dict[str, Feld], geerbt: frozenset[str] = frozenset()
) -> set[str]:
    """Modellfelder, die weder in der Tabelle noch in den Grundfeldern stehen."""
    vorhanden = {f.name for f in modell._meta.get_fields() if not f.auto_created}
    return vorhanden - set(erwartet) - GRUNDFELDER - geerbt
