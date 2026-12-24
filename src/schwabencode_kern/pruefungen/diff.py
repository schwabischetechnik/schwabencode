# SPDX-License-Identifier: EUPL-1.2
"""Liest einen Unified-Diff zeilenweise (docs/spec/08 Abschnitt 1).

Der Leser wirft bei keiner Eingabe: Was sich nicht als Diff lesen lässt, ergibt weniger oder keine
Zeilen. Zeilen innerhalb eines Hunks werden nach den Zahlen des Hunk-Kopfs gezählt, damit eine
hinzugefügte Zeile, die selbst mit `++ ` beginnt, nicht für einen Dateikopf gehalten wird.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

# Längere Zeilen (minimierte Dateien) werden für Mustersuchen gekürzt: reguläre Ausdrücke mit
# `.+` sonst quadratisch. Geheimnisse sucht ungekürzt.
ZEILENGRENZE = 2000


@dataclass(frozen=True)
class Zeile:
    """Eine Zeile eines Hunks. `art` ist `+`, `-` oder ` `.

    `nummer` ist bei `+` und ` ` die neue, bei `-` die alte Zeilennummer. `block` zählt
    zusammenhängende Läufe von `+`/`-` (0 bei Kontext) und paart entfernte mit hinzugefügten Zeilen.
    """

    datei: str
    art: str
    nummer: int
    text: str
    block: int


@dataclass(frozen=True)
class Diff:
    zeilen: tuple[Zeile, ...]
    pfade: tuple[str, ...]

    def hinzugefuegt(self) -> list[tuple[int, Zeile]]:
        return [(i, z) for i, z in enumerate(self.zeilen) if z.art == "+"]


_KOPF = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GIT_KOPF = re.compile(r"^diff --git a/.+? b/(.+)$")


_ESCAPE = re.compile(r'\\([0-7]{3}|[abfnrtv"\\])')
_ESCAPE_ZEICHEN = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def _entquoten(text: str) -> str:
    """Pfad in C-Anführung (`"b/pr\\303\\274fung.py"`), wie git ihn bei Sonderzeichen schreibt."""

    roh = bytearray()
    ab = 0
    inhalt = text[1:].rsplit('"', 1)[0]
    for m in _ESCAPE.finditer(inhalt):
        roh += inhalt[ab : m.start()].encode("utf-8")  # unmaskierte Zeichen bleiben, wie sie sind
        code = m.group(1)
        roh.append(int(code, 8) & 0xFF if code[0] in "0123" else _ESCAPE_ZEICHEN[code])
        ab = m.end()
    roh += inhalt[ab:].encode("utf-8")
    return roh.decode("utf-8", errors="replace")


def _pfad_aus_kopf(rest: str) -> str:
    pfad = _entquoten(rest) if rest.startswith('"') else rest.split("\t")[0]
    return pfad[2:] if pfad[:2] in ("a/", "b/") else pfad


@lru_cache(maxsize=4)
def lesen_diff(diff: str) -> Diff:
    zeilen: list[Zeile] = []
    pfade: list[str] = []
    datei = ""
    alt_pfad = ""
    alt_rest = neu_rest = alt_nr = neu_nr = block = 0
    im_block = False
    for roh in diff.split("\n"):
        if alt_rest > 0 or neu_rest > 0:
            art = roh[:1]
            if art == "\\":  # „No newline at end of file“
                continue
            if art == "+" and neu_rest > 0:
                if not im_block:
                    block, im_block = block + 1, True
                zeilen.append(Zeile(datei, "+", neu_nr, roh[1:], block))
                neu_rest, neu_nr = neu_rest - 1, neu_nr + 1
                continue
            if art == "-" and alt_rest > 0:
                if not im_block:
                    block, im_block = block + 1, True
                zeilen.append(Zeile(datei, "-", alt_nr, roh[1:], block))
                alt_rest, alt_nr = alt_rest - 1, alt_nr + 1
                continue
            if (art == " " or roh == "") and alt_rest > 0 and neu_rest > 0:
                im_block = False
                zeilen.append(Zeile(datei, " ", neu_nr, roh[1:], 0))
                alt_rest, neu_rest = alt_rest - 1, neu_rest - 1
                alt_nr, neu_nr = alt_nr + 1, neu_nr + 1
                continue
            alt_rest = neu_rest = 0  # Zahlen und Inhalt passen nicht zusammen: Hunk verlassen
        im_block = False
        if (kopf := _GIT_KOPF.match(roh)) is not None:
            pfade.append(kopf.group(1))
        elif roh.startswith("--- "):
            alt_pfad = _pfad_aus_kopf(roh[4:])
        elif roh.startswith("+++ "):
            neu = _pfad_aus_kopf(roh[4:])
            datei = alt_pfad if neu == "/dev/null" else neu
            if datei and datei != "/dev/null":
                pfade.append(datei)
        elif (m := _KOPF.match(roh)) is not None:
            alt_nr, neu_nr = int(m.group(1)), int(m.group(3))
            alt_rest = int(m.group(2)) if m.group(2) is not None else 1
            neu_rest = int(m.group(4)) if m.group(4) is not None else 1
    return Diff(tuple(zeilen), tuple(dict.fromkeys(pfade)))


def geaenderte_zeilen(diff: str) -> int:
    """Geänderte Zeilen für 03 Z.191: hinzugefügte plus entfernte, wie `git diff --numstat`
    (A284). Kontext und Kopfzeilen zählen nicht."""
    return sum(1 for z in lesen_diff(diff).zeilen if z.art != " ")
