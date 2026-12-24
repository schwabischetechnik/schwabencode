# SPDX-License-Identifier: EUPL-1.2
"""Die KI-Wege für Eigenschaftstests (K10, A800): eine aus dem 03-Katalog abgeleitete, endliche
Menge von Laufkennungen. Ein Eigenschaftstest sucht seine Pfade selbst; die Menge, die ein Lauf
der Suite erreicht hat, reicht dort nicht sicher. Es gibt bewusst keine Konstante „alle“: Der
Aufrufer nennt die Zahl der Planschritte und der Nacharbeit-Schritte, die sein Test erreichen
kann, und bekommt genau die Unterläufe dazu."""

from schwabencode_kern.kette import EBENEN_ALLE
from schwabencode_kern.zustand import SCHRITTE, LaufArt

# Schritte, deren Läufe Unterläufe sind (03 Z.78–89): Für sie zählt die Kennung des Unterlaufs.
_MIT_UNTERLAEUFEN = frozenset({"chat", "umsetzung", "audit", "diff-review"})
# 03 §7 und `kette.arme`: höchstens zwei Arme des Diff-Reviews.
_ARME = ("diff-review:1", "diff-review:2")


def ki_wege_aus_katalog(planschritte: int, nacharbeit: int) -> frozenset[str]:
    """Jede Laufkennung, die der 03-Katalog mit Ausführer `ki` kennt: die Schritte ohne
    Unterläufe, `chat:nachricht` und `chat:entwurf`, `umsetzung:1..planschritte`,
    `umsetzung:n1..nacharbeit`, die Audit-Ebenen und die Arme von `diff-review`."""
    assert planschritte >= 1 and nacharbeit >= 0
    wege = {
        s.kennung
        for s in SCHRITTE
        if LaufArt.KI in s.ausfuehrer and s.kennung not in _MIT_UNTERLAEUFEN
    }
    wege |= {"chat:nachricht", "chat:entwurf"}
    wege |= {f"umsetzung:{nr}" for nr in range(1, planschritte + 1)}
    wege |= {f"umsetzung:n{nr}" for nr in range(1, nacharbeit + 1)}
    wege |= {f"audit:{e}" for e in EBENEN_ALLE}
    wege |= set(_ARME)
    return frozenset(wege)
