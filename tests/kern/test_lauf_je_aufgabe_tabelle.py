# SPDX-License-Identifier: EUPL-1.2
"""A4t-1: Tabelle zu `kette.anlage_ablehnung` (02 Z.190), ohne Dienst und ohne Speicher.

Jede Zeile der Regel „höchstens ein Lauf je Aufgabe im Zustand `wartend` oder `laeuft`, Ausnahmen
die Audit-Läufe eines Durchgangs und die beiden Arme von `diff-review`“ samt beider Ausnahmen und
ihrer Gegenfälle. Die Ausnahmen kommen aus `erwartet` (keine zweite Liste), der Test liest
dieselbe Quelle für die Ebenen und Arme."""

import pytest

from schwabencode_kern.kette import (
    EBENEN_ALLE,
    EBENEN_TRIVIAL,
    Aufgabe,
    Lauf,
    Stand,
    anlage_ablehnung,
)
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand

W, L, E, A, Z = (
    LaufZustand.WARTEND,
    LaufZustand.LAEUFT,
    LaufZustand.ERGEBNIS,
    LaufZustand.ANGENOMMEN,
    LaufZustand.ZURUECKGEWIESEN,
)
SCHON = "Es läuft schon ein Lauf"
ANDERER = "Es läuft schon ein anderer Lauf dieser Aufgabe"


def _lauf(schritt: str, zustand: LaufZustand, runde: int = 1, aufgabe_id: int = 1) -> Lauf:
    return Lauf(
        id=0,
        aufgabe_id=aufgabe_id,
        schritt=schritt,
        art=LaufArt.KI,
        zustand=zustand,
        runde=runde,
    )


def _pruefen(
    schritt: str,
    vorhanden: list[Lauf],
    neu: Lauf,
    klasse: Klasse = Klasse.NORMAL,
    db_bezug: bool = True,
    sperrliste: tuple[str, ...] = (),
) -> str | None:
    a = Aufgabe(
        id=1, schritt=schritt, klasse=klasse, durchgang=1, sperrliste=sperrliste, issue_nr=5
    )
    return anlage_ablehnung(a, Stand(laeufe=tuple(vorhanden), db_bezug=db_bezug), neu)


# (Name, Schritt der Aufgabe, vorhandene Läufe, neuer Lauf, Klasse, db_bezug, Sperrliste, Urteil)
# Urteil: None = erlaubt; sonst der Beginn des Grundes.
ZEILEN = [
    # --- die Regel selbst ---------------------------------------------------------------
    ("kein Lauf da", "erkundung", [], _lauf("erkundung", W), Klasse.NORMAL, True, (), None),
    (
        "ein fremder wartender Lauf",
        "erkundung",
        [_lauf("triage", W)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "ein fremder laufender Lauf",
        "erkundung",
        [_lauf("triage", L)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "derselbe Lauf noch einmal: alter Wortlaut",
        "erkundung",
        [_lauf("erkundung", L)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        SCHON,
    ),
    (
        "ein neuer Lauf im Zustand laeuft zählt wie wartend",
        "erkundung",
        [_lauf("triage", W)],
        _lauf("erkundung", L),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "Läufe im Ergebnis zählen nicht als aktiv",
        "erkundung",
        [_lauf("triage", E)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "angenommene und zurückgewiesene Läufe zählen nicht",
        "erkundung",
        [_lauf("triage", A), _lauf("chat:entwurf", Z)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "ein Lauf einer anderen Aufgabe zählt nicht",
        "erkundung",
        [_lauf("triage", W, aufgabe_id=2)],
        _lauf("erkundung", W),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    # --- Anlagen in Endzuständen und im Ergebnis werden nicht geprüft --------------------
    (
        "neuer Lauf angenommen",
        "erkundung",
        [_lauf("triage", W)],
        _lauf("erkundung", A),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "neuer Lauf zurückgewiesen",
        "erkundung",
        [_lauf("triage", W)],
        _lauf("erkundung", Z),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "neuer Lauf im Ergebnis",
        "erkundung",
        [_lauf("erkundung", L)],
        _lauf("erkundung", E),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    # --- Ausnahme 1: die Audit-Ebenen eines Durchgangs -----------------------------------
    (
        "audit: zweite Ebene desselben Durchgangs",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("audit:logik", W),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "audit: drei Ebenen nebeneinander, eine läuft",
        "audit",
        [_lauf("audit:db", L), _lauf("audit:logik", W)],
        _lauf("audit:slop", W),
        Klasse.NORMAL,
        True,
        (),
        None,
    ),
    (
        "audit: dieselbe Ebene noch einmal",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("audit:db", W),
        Klasse.NORMAL,
        True,
        (),
        SCHON,
    ),
    (
        "audit: fremde Kennung neben einer Ebene",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("triage", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit: Lauf von diff-review neben einer Ebene",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("diff-review:1", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit: Ebene neben einem Lauf von diff-review",
        "audit",
        [_lauf("diff-review:1", W)],
        _lauf("audit:logik", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit: unbekannte Ebene",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("audit:unbekannt", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit: nackte Kennung audit",
        "audit",
        [_lauf("audit:db", W)],
        _lauf("audit", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit: eine Ebene, die nicht erwartet wird (db ohne Bezug)",
        "audit",
        [_lauf("audit:logik", W)],
        _lauf("audit:db", W),
        Klasse.NORMAL,
        False,
        (),
        ANDERER,
    ),
    (
        "audit: dieselbe Ebene mit Sperrliste erwartet trotz fehlendem db_bezug",
        "audit",
        [_lauf("audit:logik", W)],
        _lauf("audit:db", W),
        Klasse.NORMAL,
        False,
        ("datenbank",),
        None,
    ),
    (
        "audit: ein vorhandener Lauf ist nicht erwartet (db ohne Bezug)",
        "audit",
        [_lauf("audit:db", L)],
        _lauf("audit:logik", W),
        Klasse.NORMAL,
        False,
        (),
        ANDERER,
    ),
    (
        "audit: Ebene aus einem anderen Durchgang (andere Runde)",
        "audit",
        [_lauf("audit:db", W, runde=1)],
        _lauf("audit:logik", W, runde=2),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "audit trivial: logik neben slop",
        "audit",
        [_lauf("audit:logik", W)],
        _lauf("audit:slop", W),
        Klasse.TRIVIAL,
        True,
        (),
        None,
    ),
    (
        "audit trivial: effizienz wird nicht erwartet",
        "audit",
        [_lauf("audit:logik", W)],
        _lauf("audit:effizienz", W),
        Klasse.TRIVIAL,
        True,
        (),
        ANDERER,
    ),
    # --- Ausnahme 2: beide Arme von diff-review ------------------------------------------
    (
        "diff-review: zweiter Arm bei gross",
        "diff-review",
        [_lauf("diff-review:1", L)],
        _lauf("diff-review:2", W),
        Klasse.GROSS,
        True,
        (),
        None,
    ),
    (
        "diff-review: erster Arm neben dem zweiten, Sperrliste",
        "diff-review",
        [_lauf("diff-review:2", W)],
        _lauf("diff-review:1", W),
        Klasse.NORMAL,
        True,
        ("auth",),
        None,
    ),
    (
        "diff-review: zweiter Arm bei normal wird nicht erwartet",
        "diff-review",
        [_lauf("diff-review:1", W)],
        _lauf("diff-review:2", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "diff-review: derselbe Arm noch einmal",
        "diff-review",
        [_lauf("diff-review:1", W)],
        _lauf("diff-review:1", W),
        Klasse.GROSS,
        True,
        (),
        SCHON,
    ),
    (
        "diff-review: Audit-Ebene neben einem Arm",
        "diff-review",
        [_lauf("diff-review:1", W)],
        _lauf("audit:db", W),
        Klasse.GROSS,
        True,
        (),
        ANDERER,
    ),
    (
        "diff-review: Arm neben einer liegengebliebenen Audit-Ebene",
        "diff-review",
        [_lauf("audit:db", W)],
        _lauf("diff-review:1", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
    (
        "diff-review: Arm aus einem anderen Durchgang",
        "diff-review",
        [_lauf("diff-review:1", W, runde=1)],
        _lauf("diff-review:2", W, runde=2),
        Klasse.GROSS,
        True,
        (),
        ANDERER,
    ),
    # --- außerhalb von audit und diff-review gibt es keine Ausnahme ----------------------
    (
        "umsetzung: zwei Arme sind kein Ausnahmefall",
        "umsetzung",
        [_lauf("diff-review:1", W)],
        _lauf("diff-review:2", W),
        Klasse.GROSS,
        True,
        (),
        ANDERER,
    ),
    (
        "umsetzung: zwei Ebenen sind kein Ausnahmefall",
        "umsetzung",
        [_lauf("audit:db", W)],
        _lauf("audit:logik", W),
        Klasse.NORMAL,
        True,
        (),
        ANDERER,
    ),
]


@pytest.mark.parametrize("zeile", ZEILEN, ids=[z[0] for z in ZEILEN])
def test_tabelle_anlage_ablehnung(
    zeile: tuple[str, str, list[Lauf], Lauf, Klasse, bool, tuple[str, ...], str | None],
) -> None:
    _, schritt, vorhanden, neu, klasse, db_bezug, sperrliste, urteil = zeile
    grund = _pruefen(schritt, vorhanden, neu, klasse, db_bezug, sperrliste)
    if urteil is None:
        assert grund is None
    else:
        assert grund is not None
        if urteil == SCHON:
            assert grund == SCHON
        else:
            assert grund.startswith(urteil)


@pytest.mark.parametrize("neu_ebene", EBENEN_ALLE)
@pytest.mark.parametrize("alt_ebene", EBENEN_ALLE)
def test_je_zwei_verschiedene_ebenen_sind_erlaubt_und_dieselbe_nicht(
    alt_ebene: str, neu_ebene: str
) -> None:
    grund = _pruefen("audit", [_lauf(f"audit:{alt_ebene}", W)], _lauf(f"audit:{neu_ebene}", W))
    assert grund == (SCHON if alt_ebene == neu_ebene else None)


@pytest.mark.parametrize("neu_ebene", EBENEN_ALLE)
@pytest.mark.parametrize("alt_ebene", EBENEN_ALLE)
def test_bei_trivial_gelten_nur_die_trivialen_ebenen(alt_ebene: str, neu_ebene: str) -> None:
    grund = _pruefen(
        "audit",
        [_lauf(f"audit:{alt_ebene}", W)],
        _lauf(f"audit:{neu_ebene}", W),
        klasse=Klasse.TRIVIAL,
    )
    if alt_ebene == neu_ebene:
        assert grund == SCHON
    elif alt_ebene in EBENEN_TRIVIAL and neu_ebene in EBENEN_TRIVIAL:
        assert grund is None
    else:
        assert grund is not None and grund.startswith(ANDERER)
