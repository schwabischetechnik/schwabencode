# SPDX-License-Identifier: EUPL-1.2
"""Der Commit eines Laufs steht nur in der Ausgabe (T-002 B1 A4h-2a, Annahme A91).

Der Lauf hat kein Feld `commit` (02 Z.158–190). Tests, die früher `commit=…` am Lauf oder am
Dienst-Aufruf gesetzt haben, legen den Commit hier in die schemagültige Ausgabe des Schritts."""

from typing import Any

from tests.hilfen.ausgabe import voll


def mit_commit(ausgabe: dict[str, Any], commit: str) -> dict[str, Any]:
    """`ausgabe` mit `commit`; ein leerer `commit` lässt die Ausgabe unverändert."""
    return {**ausgabe, "commit": commit} if commit else ausgabe


def lauf_felder(schritt: str, kw: dict[str, Any]) -> dict[str, Any]:
    """Die Felder für `Lauf(...)` ohne `commit`: dieser wandert in `ausgabe`. Ohne eigene Ausgabe
    gilt die schemagültige Grundausgabe des Schritts. `pull-request` hat kein `commit` im
    Schema, sein Merge-Commit steht an der Aufgabe (`merge_commit`), dort setzt ihn der Test."""
    rest = dict(kw)
    commit = rest.pop("commit", "")
    grund = schritt.partition(":")[0]
    if commit and grund != "pull-request":
        eigene = rest["ausgabe"] if "ausgabe" in rest else voll(schritt)
        rest["ausgabe"] = mit_commit(eigene, commit)
    return rest
