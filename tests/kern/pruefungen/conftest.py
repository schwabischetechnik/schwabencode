"""Bauhilfe der Prüfungstests: aus alten und neuen Fassungen entsteht ein Unified-Diff."""

import difflib
from collections.abc import Callable, Mapping

import pytest

from schwabencode_kern.pruefungen.typen import (
    Befehlsergebnis,
    Dateiaenderung,
    Planschritt,
    Pruefeingabe,
    Treffer,
)

Fassungen = Mapping[str, tuple[str | None, str | None]]


def unified_diff(dateien: Fassungen) -> str:
    teile: list[str] = []
    for pfad, (alt, neu) in dateien.items():
        a = (alt or "").splitlines()
        n = (neu or "").splitlines()
        zeilen = list(
            difflib.unified_diff(
                a,
                n,
                "/dev/null" if alt is None else f"a/{pfad}",
                "/dev/null" if neu is None else f"b/{pfad}",
                lineterm="",
            )
        )
        if zeilen:
            teile.append(f"diff --git a/{pfad} b/{pfad}")
            teile.extend(zeilen)
    return "\n".join(teile) + "\n"


@pytest.fixture
def bauen() -> Callable[..., Pruefeingabe]:
    def _bauen(
        dateien: Fassungen | None = None,
        *,
        diff: str | None = None,
        plan: tuple[Planschritt, ...] = (),
        aufgabentext: str = "",
        commit_nachrichten: tuple[str, ...] = (),
        befehlsergebnisse: Mapping[str, Befehlsergebnis] | None = None,
        sperrend: tuple[str, ...] = (),
        zusatz: tuple[str, ...] = (),
        sperrliste_pfade: tuple[str, ...] = (),
        repo: Mapping[str, str] | None = None,
    ) -> Pruefeingabe:
        fassungen = dateien or {}
        inhalt = dict(repo or {})
        inhalt.update({p: n for p, (_, n) in fassungen.items() if n is not None})

        def suche(wort: str) -> list[Treffer]:
            return [
                Treffer(p, i, zeile, "")
                for p, text in sorted(inhalt.items())
                for i, zeile in enumerate(text.split("\n"), 1)
                if wort in zeile
            ]

        return Pruefeingabe(
            plan=plan,
            aufgabentext=aufgabentext,
            diff=unified_diff(fassungen) if diff is None else diff,
            dateien=tuple(Dateiaenderung(p, a, n) for p, (a, n) in fassungen.items()),
            commit_nachrichten=commit_nachrichten,
            befehlsergebnisse=befehlsergebnisse or {},
            sperrend=sperrend,
            zusatz=zusatz,
            sperrliste_pfade=sperrliste_pfade,
            suche=suche,
            lesen=inhalt.get,
        )

    return _bauen
