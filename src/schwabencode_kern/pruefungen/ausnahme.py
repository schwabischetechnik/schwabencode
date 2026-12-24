# SPDX-License-Identifier: EUPL-1.2
"""Der sichtbare Ausweg mit Begründung (docs/spec/08 Abschnitt 1) und gemeinsame Ausgabehilfen."""

import re
from collections.abc import Collection, Sequence

from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, Zeile
from schwabencode_kern.pruefungen.typen import Treffer

MINDESTLAENGE_GRUND = 10
STICHWORT = "schwabencode: gewollt"

_AUSNAHME = re.compile(r"schwabencode:[ \t]*gewollt[ \t]+([\w:.\-]+)[ \t]*[—–-]+[ \t]*(\S.*)")


def ist_ausweg(text: str) -> bool:
    """Trägt die Zeile einen Ausweg in der Form `schwabencode: gewollt <Regel> — <Grund>`?

    Dasselbe Muster wie bei `ist_begruendete_ausnahme`, aber ohne Blick auf Regel und Länge:
    Die Sperrlisten-Kategorie `ausnahme` hängt an jedem Ausweg im Diff (08 Abschnitt 1).
    """
    return _AUSNAHME.search(text, 0, ZEILENGRENZE) is not None


def ist_begruendete_ausnahme(text: str, regeln: Collection[str]) -> bool:
    """Passt die Zeile auf `schwabencode: gewollt <Regel> — <Grund>` für eine der `regeln`?

    `symbolverlust:name` zählt als Regel `symbolverlust`, der Teil nach dem Doppelpunkt ist frei.
    """
    m = _AUSNAHME.search(text, 0, ZEILENGRENZE)
    if m is None:
        return False
    return m.group(1).split(":")[0] in regeln and len(m.group(2).strip()) >= MINDESTLAENGE_GRUND


def im_umfeld(zeilen: Sequence[Zeile], index: int, regeln: Collection[str]) -> bool:
    """Steht die Ausnahme in der Zeile, der Zeile davor oder im selben Änderungsblock?

    Nur hinzugefügte Zeilen zählen: ein gelöschter oder unveränderter Kommentar begründet nichts
    und löst auch die Sperrlisten-Kategorie `ausnahme` nicht aus.
    """
    z = zeilen[index]
    kandidaten = [z]
    if index > 0 and zeilen[index - 1].datei == z.datei:
        kandidaten.append(zeilen[index - 1])
    if z.block:
        links = index
        while links > 0 and zeilen[links - 1].block == z.block:
            links -= 1
        rechts = index
        while rechts + 1 < len(zeilen) and zeilen[rechts + 1].block == z.block:
            rechts += 1
        kandidaten.extend(zeilen[links : rechts + 1])
    return any(k.art == "+" and ist_begruendete_ausnahme(k.text, regeln) for k in kandidaten)


def zusammenfassung(
    treffer_liste: Sequence[Treffer],
    ausnahmen: Sequence[Treffer] = (),
    hinweise: Sequence[str] = (),
    leer: str = "keine Treffer",
) -> str:
    teile = [f"{t.datei}:{t.zeile} {t.regel}: {t.text}" for t in treffer_liste]
    if ausnahmen:
        teile.append("Begründete Ausnahmen:")
        teile.extend(f"{t.datei}:{t.zeile} {t.regel}: {t.text}" for t in ausnahmen)
    teile.extend(hinweise)
    return "\n".join(teile) if teile else leer
