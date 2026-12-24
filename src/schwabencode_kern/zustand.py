# SPDX-License-Identifier: EUPL-1.2
"""Zustände, Rollen und der feste Schrittkatalog (docs/spec/03 Abschnitte 1 bis 4).

Reine Wertetypen ohne Seiteneffekte. Die Kette ist fest im Programm (E12).
"""

from dataclasses import dataclass
from enum import StrEnum


class Rolle(StrEnum):
    """Rollen je Projekt. Die Reihenfolge der Definition ist die Rangfolge (09 Abschnitt 3)."""

    LESER = "leser"
    ENTWICKLER = "entwickler"
    LEITUNG = "leitung"
    ADMIN = "admin"

    @property
    def rang(self) -> int:
        return list(Rolle).index(self)

    def mindestens(self, andere: "Rolle") -> bool:
        return self.rang >= andere.rang


class AufgabeZustand(StrEnum):
    AKTIV = "aktiv"
    PAUSIERT = "pausiert"
    ABGESCHLOSSEN = "abgeschlossen"
    ABGEBROCHEN = "abgebrochen"


class PauseGrund(StrEnum):
    """Warum eine Aufgabe pausiert (02 Z.136). Leer heißt: nicht pausiert (A180)."""

    LEER = ""
    NUTZER = "nutzer"
    ISSUE_GESCHLOSSEN = "issue_geschlossen"
    PR_GESCHLOSSEN = "pr_geschlossen"
    MERGE_OHNE_PRUEFUNG = "merge_ohne_pruefung"
    ISSUE_ANLEGEN_GESCHEITERT = "issue_anlegen_gescheitert"


class LaufZustand(StrEnum):
    WARTEND = "wartend"
    LAEUFT = "laeuft"
    ERGEBNIS = "ergebnis"
    ANGENOMMEN = "angenommen"
    ZURUECKGEWIESEN = "zurueckgewiesen"
    FEHLGESCHLAGEN = "fehlgeschlagen"
    ABGEBROCHEN = "abgebrochen"


class LaufArt(StrEnum):
    KI = "ki"
    MENSCH = "mensch"
    PROGRAMM = "programm"
    UEBERSPRUNGEN = "uebersprungen"


class Kette(StrEnum):
    HAUPT = "haupt"
    FEHLER = "fehler"


class Klasse(StrEnum):
    """Aufgabenklasse. Sie wird nie gesenkt (03 Abschnitt 7, Regel R5).

    `UNBESTIMMT` ist die Vorgabe (02) und der niedrigste Wert: Die erste Triage darf von dort auf
    jede Klasse gehen, ohne dass das ein Senken wäre.
    """

    UNBESTIMMT = "unbestimmt"
    TRIVIAL = "trivial"
    NORMAL = "normal"
    GROSS = "gross"

    @property
    def rang(self) -> int:
        return list(Klasse).index(self)


# Gültige Zustandswechsel eines Laufs (03 Abschnitt 2). Endzustände haben keinen Ausgang.
LAUF_UEBERGAENGE: dict[LaufZustand, frozenset[LaufZustand]] = {
    LaufZustand.WARTEND: frozenset({LaufZustand.LAEUFT, LaufZustand.ABGEBROCHEN}),
    LaufZustand.LAEUFT: frozenset(
        {LaufZustand.ERGEBNIS, LaufZustand.FEHLGESCHLAGEN, LaufZustand.ABGEBROCHEN}
    ),
    LaufZustand.ERGEBNIS: frozenset(
        {
            LaufZustand.ANGENOMMEN,
            LaufZustand.ZURUECKGEWIESEN,
            LaufZustand.FEHLGESCHLAGEN,
            LaufZustand.ABGEBROCHEN,
        }
    ),
    LaufZustand.ANGENOMMEN: frozenset(),
    LaufZustand.ZURUECKGEWIESEN: frozenset(),
    LaufZustand.FEHLGESCHLAGEN: frozenset(),
    LaufZustand.ABGEBROCHEN: frozenset(),
}

# Gültige Zustandswechsel einer Aufgabe (03 Abschnitt 2).
AUFGABE_UEBERGAENGE: dict[AufgabeZustand, frozenset[AufgabeZustand]] = {
    AufgabeZustand.AKTIV: frozenset(
        {AufgabeZustand.PAUSIERT, AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN}
    ),
    AufgabeZustand.PAUSIERT: frozenset({AufgabeZustand.AKTIV, AufgabeZustand.ABGEBROCHEN}),
    AufgabeZustand.ABGESCHLOSSEN: frozenset(),
    AufgabeZustand.ABGEBROCHEN: frozenset(),
}


def lauf_uebergang_erlaubt(von: LaufZustand, nach: LaufZustand) -> bool:
    return nach in LAUF_UEBERGAENGE[von]


def aufgabe_uebergang_erlaubt(von: AufgabeZustand, nach: AufgabeZustand) -> bool:
    return nach in AUFGABE_UEBERGAENGE[von]


class Vorgabe(StrEnum):
    """Was beim Erreichen eines Schritts von selbst geschieht (03 Abschnitt 3, Spalte Vorgabe)."""

    KI = "ki"
    MENSCH = "mensch"
    PROGRAMM = "programm"
    JE_PROJEKT = "je_projekt"
    NIE = "nie"


class Annahme(StrEnum):
    """Wer das Ergebnis eines Schritts annimmt (03 Abschnitt 3, Spalte Annahme)."""

    AUTOMATISCH = "automatisch"
    MENSCH_EPLUS = "mensch_eplus"
    MENSCH_PPLUS = "mensch_pplus"
    # Schritt `befunde`: automatisch, bei offenen Fällen Mensch E+.
    AUTOMATISCH_ODER_EPLUS = "automatisch_oder_eplus"
    # Schritt `pull-request`: automatisch durch den beobachteten Merge.
    DURCH_MERGE = "durch_merge"


@dataclass(frozen=True)
class Schritt:
    nr: str
    kennung: str
    titel: str
    ausfuehrer: frozenset[LaufArt]
    vorgabe: Vorgabe
    annahme: Annahme
    kette: Kette


_KI_MENSCH = frozenset({LaufArt.KI, LaufArt.MENSCH})
_MENSCH = frozenset({LaufArt.MENSCH})
_PROGRAMM = frozenset({LaufArt.PROGRAMM})
_PROGRAMM_MENSCH = frozenset({LaufArt.PROGRAMM, LaufArt.MENSCH})


def _s(
    nr: str,
    kennung: str,
    titel: str,
    ausfuehrer: frozenset[LaufArt],
    vorgabe: Vorgabe,
    annahme: Annahme,
    kette: Kette = Kette.HAUPT,
) -> Schritt:
    return Schritt(nr, kennung, titel, ausfuehrer, vorgabe, annahme, kette)


A = Annahme
V = Vorgabe

# Tabelle 03 Abschnitt 3 (Hauptkette) und Abschnitt 4 (Fehlerkette), Zeile für Zeile.
SCHRITTE: tuple[Schritt, ...] = (
    _s("0", "chat", "Planungs-Chat", _KI_MENSCH, V.KI, A.MENSCH_EPLUS),
    _s("1", "triage", "Triage", _KI_MENSCH, V.KI, A.MENSCH_EPLUS),
    _s("2", "erkundung", "Erkundung", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("3", "planentwurf", "Planentwurf", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("4", "plan-review", "Kalter Plan-Review", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("5", "entscheidungen", "Offene Entscheidungen", _MENSCH, V.MENSCH, A.MENSCH_PPLUS),
    _s("6", "plankorrektur", "Plankorrektur", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("7", "plan-freigabe", "Freigabe des Plans", _MENSCH, V.MENSCH, A.MENSCH_PPLUS),
    _s("8", "umsetzung", "Umsetzung", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("9", "pruefungen", "Mechanische Prüfungen", _PROGRAMM, V.PROGRAMM, A.AUTOMATISCH),
    _s("10", "audit", "Audit-Ebenen", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("11", "diff-review", "Kalter Diff-Review", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s(
        "12",
        "befunde",
        "Befunde zusammenführen und prüfen",
        _PROGRAMM_MENSCH,
        V.PROGRAMM,
        A.AUTOMATISCH_ODER_EPLUS,
    ),
    _s("13", "pull-request", "Pull Request und Merge", _PROGRAMM, V.PROGRAMM, A.DURCH_MERGE),
    _s(
        "14",
        "deploy-integration",
        "Deploy auf die Integration",
        _PROGRAMM,
        V.JE_PROJEKT,
        A.AUTOMATISCH,
    ),
    _s("15", "deploy-live", "Deploy auf Live", _PROGRAMM, V.NIE, A.AUTOMATISCH),
    _s("16", "rueckblick", "Rückblick", _KI_MENSCH, V.KI, A.AUTOMATISCH),
    _s("F1", "f-sammeln", "Sammeln", _KI_MENSCH, V.KI, A.AUTOMATISCH, Kette.FEHLER),
    _s("F2", "f-ursache", "Ursache", _KI_MENSCH, V.KI, A.MENSCH_EPLUS, Kette.FEHLER),
    _s("F3", "f-wege", "Zwei Wege", _KI_MENSCH, V.KI, A.AUTOMATISCH, Kette.FEHLER),
    _s("F4", "f-validieren", "Validieren", _KI_MENSCH, V.KI, A.AUTOMATISCH, Kette.FEHLER),
    _s(
        "F5",
        "f-freigabe",
        "Wegwahl und Freigabe des Fixplans",
        _MENSCH,
        V.MENSCH,
        A.MENSCH_PPLUS,
        Kette.FEHLER,
    ),
)

SCHRITT_NACH_KENNUNG: dict[str, Schritt] = {s.kennung: s for s in SCHRITTE}


def schritt(kennung: str) -> Schritt:
    """Schritt zur Kennung, auch mit Unterlauf-Zusatz (`audit:db` gehört zu `audit`)."""
    return SCHRITT_NACH_KENNUNG[kennung.split(":", 1)[0]]


def grundkennung(kennung: str) -> str:
    """Kennung ohne Zusatz nach dem Doppelpunkt (03 Abschnitt 3, Unterläufe)."""
    return kennung.split(":", 1)[0]
