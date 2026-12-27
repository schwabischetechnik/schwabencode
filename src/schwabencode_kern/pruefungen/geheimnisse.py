# SPDX-License-Identifier: EUPL-1.2
"""Erkennen und Schwärzen von Geheimnissen (docs/spec/08 Abschnitt 3, 01 Abschnitt 8).

Im Produktcode nennen nur die Muster Hostnamen von Webhook-Diensten. Im Testbaum stehen sie
zusätzlich in `regeln.WEBHOOK_HOSTS` und in tests/kern/pruefungen/test_geheimnisse.py. Treffer
tragen nie den gefundenen Wert, sondern die Zeile mit geschwärzten Treffern: ein Prüfbericht
darf selbst kein Geheimnis enthalten.
"""

import base64
import bisect
import functools
import json
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Any, NamedTuple
from urllib.parse import unquote, unquote_plus, urlsplit

from schwabencode_kern.pruefungen.ausnahme import im_umfeld, zusammenfassung
from schwabencode_kern.pruefungen.diff import lesen_diff
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

GESCHWAERZT = "[geschwärzt]"

BEKANNT_MIN = 8  # `nutzbar` lässt kürzere Werte weg; `schwaerzen` selbst filtert nicht (A832, A850)
BRUCHSTUECK_MIN = 12  # ab dieser Länge sperrt am Ausgang jedes Teilstück eines Werts (A850)

# Feste Rahmenzeilen gerahmter Werte (`ca_pem`, `client_zertifikat_pem`), wörtlich, kein Muster
# (A851). Ein Teilstück, das GANZ in einer davon samt ihren Umbrüchen liegt, sperrt nicht; eines
# mit auch nur einem Zeichen Inhalt sperrt. Ein privater Schlüssel braucht keinen Eintrag: seinen
# Kopf sperrt `_PEM_BLOCK` ohnehin.
RAHMENZEILEN: frozenset[str] = frozenset(
    {"-----BEGIN CERTIFICATE-----", "-----END CERTIFICATE-----"}
)

MELDUNG_GESPERRT = "Ausgang gesperrt: enthält einen geschützten Wert"
MELDUNG_NICHT_KODIERBAR = "Ein bekannter Wert ist nicht als UTF-8 kodierbar"

# Werte, die als Platzhalter gelten und die Regel `zuweisung` nicht auslösen (08 Abschnitt 3).
_PLATZHALTER = ("beispiel", "example", "changeme", "xxx", "<", "$")


@dataclass(frozen=True)
class _Regel:
    name: str
    muster: re.Pattern[str]
    # Zeilen ohne eines dieser Wörter (ohne Groß-/Kleinschreibung) sind von der Regel ausgenommen.
    zeile_braucht: tuple[str, ...] = ()


def _r(name: str, *muster: str, zeile_braucht: tuple[str, ...] = ()) -> list[_Regel]:
    return [_Regel(name, re.compile(m), zeile_braucht) for m in muster]


REGELN: tuple[_Regel, ...] = (
    *_r("privater_schluessel", r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----"),  # auch PGP
    *_r("aws_zugang", r"\bAKIA[0-9A-Z]{16}\b"),
    *_r("github_token", r"\bgh[pousr]_[A-Za-z0-9]{36}\b", r"\bgithub_pat_[A-Za-z0-9_]{82}\b"),
    *_r("gitlab_token", r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
    *_r("slack_token", r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    *_r("google_api", r"\bAIza[A-Za-z0-9_-]{35}\b"),
    *_r(
        "anthropic_openai",
        r"\bsk-ant-[A-Za-z0-9_-]{20,}\b",
        r"\bsk-(?:proj|svcacct)-[A-Za-z0-9_-]{20,}\b",
    ),
    *_r("jwt", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    *_r("paketregister", r"\bnpm_[A-Za-z0-9]{36}\b", r"\bpypi-[A-Za-z0-9_-]{50,}\b"),
    *_r(
        "webhook_adresse",
        r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+",
        r"https://discord(?:app)?\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+",
    ),
    *_r("forgejo_token", r"\b[0-9a-f]{40}\b", zeile_braucht=("token", "authorization")),
)

_ZUWEISUNG = re.compile(
    r"(?i)\b(?:passwor[dt]|secret|api[_-]?key|token)\b\s*[:=]\s*[\"'](?P<wert>[^\"'\s]{12,})[\"']"
)
# Der Rückblick-Anker verhindert, dass die Suche an jedem Buchstaben einer langen Zeile neu
# ansetzt (quadratischer Aufwand bei minimierten Dateien). `[0-9+.-]*` davor nimmt auch eine
# Adresse direkt hinter einer Ziffer, `-`, `.` oder `+` mit, wie das Muster aus 08 §3.
_ADRESSE = re.compile(r"(?<![a-z0-9+.-])[0-9+.-]*[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]{6,}@")

# Ein privater Schlüssel reicht über viele Zeilen: `schwaerzen` ersetzt den Block von der
# BEGIN-Zeile bis zur END-Zeile, ohne END-Zeile bis zum Textende. `finden` bleibt zeilenweise.
_PEM_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
    re.DOTALL,
)
# Nur der Kopf: So zählt das Netz einen Block außerhalb des Texts selbst (C2g, A1084).
_PEM_KOPF = re.compile(_PEM_BLOCK.pattern.split(".*?", 1)[0])

_Spanne = tuple[int, int, str]


def _spannen_der_zeile(zeile: str) -> list[_Spanne]:
    spannen: list[_Spanne] = []
    klein = zeile.lower()
    for regel in REGELN:
        if regel.zeile_braucht and not any(w in klein for w in regel.zeile_braucht):
            continue
        spannen.extend((m.start(), m.end(), regel.name) for m in regel.muster.finditer(zeile))
    for m in _ZUWEISUNG.finditer(zeile):
        wert = m.group("wert").lower()
        if not any(p in wert for p in _PLATZHALTER):
            spannen.append((m.start(), m.end(), "zuweisung"))
    spannen.extend((m.start(), m.end(), "adresse_mit_zugang") for m in _ADRESSE.finditer(zeile))
    return sorted(spannen)


def _muster_spannen(text: str) -> list[_Spanne]:
    """`_spannen_der_zeile` für jede Zeile von `text`, als Spannen des Texts."""
    spannen: list[_Spanne] = []
    ab = 0
    for zeile in text.split("\n"):
        spannen += [(ab + a, ab + b, name) for a, b, name in _spannen_der_zeile(zeile)]
        ab += len(zeile) + 1
    return spannen


def _zusammenfassen(spannen: list[_Spanne]) -> list[_Spanne]:
    """Überlappende Treffer werden eine Fundstelle, sonst blieben beim Schwärzen Reste stehen."""
    ergebnis: list[_Spanne] = []
    for anfang, ende, name in spannen:
        if ergebnis and anfang < ergebnis[-1][1]:
            alt = ergebnis[-1]
            ergebnis[-1] = (alt[0], max(alt[1], ende), alt[2])
        else:
            ergebnis.append((anfang, ende, name))
    return ergebnis


def _ersatz(spanne: str, zeilentreu: bool) -> str:
    return GESCHWAERZT + "\n" * spanne.count("\n") if zeilentreu else GESCHWAERZT


def _ersetzen(
    text: str, herkunft: list[int], spannen: list[_Spanne], zeilentreu: bool
) -> tuple[str, list[int]]:
    """Ersetzt jede Spanne durch `_ersatz`. Dazu je Zeichen seine Stelle im Eingangstext (aus
    `herkunft`), -1 für eingesetzte Zeichen."""
    teile: list[str] = []
    her: list[int] = []
    ab = 0
    for anfang, ende, _ in spannen:
        ersatz = _ersatz(text[anfang:ende], zeilentreu)
        teile += [text[ab:anfang], ersatz]
        her += herkunft[ab:anfang] + [-1] * len(ersatz)
        ab = ende
    teile.append(text[ab:])
    return "".join(teile), her + herkunft[ab:]


def finden(text: str) -> list[Treffer]:
    """Alle Fundstellen in `text`, in Reihenfolge der Zeilen. `datei` bleibt leer."""
    treffer: list[Treffer] = []
    for nummer, zeile in enumerate(text.split("\n"), start=1):
        spannen = _zusammenfassen(_spannen_der_zeile(zeile))
        if spannen:
            sichtbar = schwaerzen(zeile)
            treffer.extend(Treffer("", nummer, sichtbar, name) for _, _, name in spannen)
    return treffer


def _durchlauf(text: str, spannen: list[_Spanne], zeilentreu: bool) -> tuple[str, list[int]]:
    """Ein Weg der Schwärzung: `spannen` ersetzen, dann die Schlüsselblöcke (idempotenter
    Tiefenschutz), dann die Muster bis zum Fixpunkt. Ein Treffer kann erst sichtbar werden, wenn
    der Text dahinter weg ist (Wortgrenze), jeder Durchgang entfernt echte Zeichen. Dazu die
    Herkunft jedes Ausgabezeichens (`_ersetzen`)."""
    aus, her = _ersetzen(text, list(range(len(text))), spannen, zeilentreu)
    bloecke = [(m.start(), m.end(), "block") for m in _PEM_BLOCK.finditer(aus)]
    aus, her = _ersetzen(aus, her, bloecke, zeilentreu)
    while True:
        neu, neu_her = _ersetzen(aus, her, _zusammenfassen(_muster_spannen(aus)), False)
        if neu == aus:
            return aus, her
        aus, her = neu, neu_her


def _verdeckt(laenge: int, herkunft: list[int]) -> list[_Spanne]:
    """Die Stellen des Eingangstexts, die in der Ausgabe fehlen, als zusammenhängende Spannen."""
    sichtbar = bytearray(laenge)
    for i in herkunft:
        if i >= 0:
            sichtbar[i] = 1
    return [(m.start(), m.end(), "verdeckt") for m in re.finditer(rb"\x00+", bytes(sichtbar))]


# Prozentkodierung wie `urllib.parse.quote`, von Hand: Netzmodule gehören nur in forgejo.py,
# llm.py und kanaele.py (01 §6, A8; Vorbild einstellungen.py). Nur `urllib.parse` darf hier
# stehen, für `url_sichten` (A884, Ausnahme im Architekturtest).
_UNRESERVIERT = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~")


def _prozent(wert: str, *, sicher: str = "", plus: bool = False, klein: bool = False) -> str:
    """Wie `quote`; mit `klein` mit kleinen Hexziffern, wie sie andere Kodierer schreiben
    (Codex C2d 4)."""
    hexform = "%{:02x}" if klein else "%{:02X}"
    teile: list[str] = []
    for byte in wert.encode("utf-8"):
        zeichen = chr(byte)
        if zeichen in _UNRESERVIERT or (byte < 128 and zeichen in sicher):
            teile.append(zeichen)
        elif plus and zeichen == " ":
            teile.append("+")
        else:
            teile.append(hexform.format(byte))
    return "".join(teile)


def _woertlich(wert: str) -> str:
    return wert


def _json(wert: str) -> str:
    return json.dumps(wert)[1:-1]


def _json_roh(wert: str) -> str:
    return json.dumps(wert, ensure_ascii=False)[1:-1]


def _mit_schraegstrich(kodierung: Callable[[str], str]) -> Callable[[str], str]:
    return lambda wert: kodierung(wert).replace("/", "\\/")


# Die Prozentformen mit kleinen Hexziffern laufen auch gegen die Normalform (C2e).
_PROZENT_KLEIN: tuple[Callable[[str], str], ...] = (
    functools.partial(_prozent, klein=True),
    functools.partial(_prozent, sicher="/", klein=True),
    functools.partial(_prozent, plus=True, klein=True),
)
_GRUNDFORMEN: tuple[Callable[[str], str], ...] = (
    _woertlich,
    _json,
    _json_roh,
    _prozent,
    functools.partial(_prozent, sicher="/"),
    functools.partial(_prozent, plus=True),
    *_PROZENT_KLEIN,
)
# Jede Kodierung bildet einen Text Zeichen für Zeichen ab: die Form eines Texts ist die Folge der
# Formen seiner Zeichen. Darauf baut die Rahmenmaske (A851), ein Test hält es fest.
_KODIERUNGEN: tuple[Callable[[str], str], ...] = (
    *_GRUNDFORMEN,
    *(_mit_schraegstrich(k) for k in _GRUNDFORMEN),
)


# Base64, Standard und URL-safe (Leitstand 14.12. zu Codex 4). Steht ein Wert mitten in einem
# längeren Strom, hängt seine Kodierung von seiner Lage mod 3 ab: je Versatz eine Form.
_BASE64: tuple[Callable[[bytes], bytes], ...] = (base64.b64encode, base64.urlsafe_b64encode)


def _base64_grenzen(versatz: int, laenge: int) -> tuple[int, int]:
    """Die Base64-Zeichen von `versatz` Bytes davor und `laenge` Bytes Wert, deren 6 Bit ganz aus
    dem Wert stammen: Zeichen j trägt die Bits 6j bis 6j+5, der Wert die Bits 8·versatz bis
    8·(versatz+laenge)-1. Die Ränder hängen von Bytes davor und dahinter ab und fallen weg."""
    return (8 * versatz + 5) // 6, 8 * (versatz + laenge) // 6


def _base64_form(daten: bytes, versatz: int, kodierer: Callable[[bytes], bytes]) -> str:
    anfang, ende = _base64_grenzen(versatz, len(daten))
    return kodierer(b"\0" * versatz + daten).decode("ascii")[anfang:ende]


def _base64_eigenstaendig(daten: bytes, kodierer: Callable[[bytes], bytes]) -> str:
    """Die reguläre Darstellung des Werts allein: mit dem Schlusszeichen aus Nullbits und dem
    Padding (Codex C2d 1)."""
    return kodierer(daten).decode("ascii")


def _base64_randfenster(
    daten: bytes, versatz: int, kodierer: Callable[[bytes], bytes]
) -> list[tuple[str, int, int]]:
    """Codex C2d 1: die `BRUCHSTUECK_MIN`-Fenster eines Stroms, die ein RANDZEICHEN enthalten,
    also ein Zeichen, dessen 6 Bit nur zum Teil aus dem Wert stammen. Links (Versatz 1, 2) tragen
    die 2 bzw. 4 niedrigen Bit des Bytes davor mit, rechts (`(versatz + n) % 3` gleich 1, 2) die
    4 bzw. 2 hohen Bit des Bytes dahinter: je Muster dieser Bit eine Variante. Fenster ganz aus
    sicheren Zeichen liefert schon `_base64_form`. Je Fenster mit der Spanne `[von, bis)` der
    Bytes des Werts, die es trägt (für die Rahmenmaske)."""
    k = BRUCHSTUECK_MIN
    n = len(daten)
    anfang, ende = _base64_grenzen(versatz, n)
    links_bits = 8 * versatz - 6 * (anfang - 1) if 8 * versatz % 6 else 0  # fremde Bit
    rechts_bits = (-8 * (versatz + n)) % 6
    links = [""]
    if links_bits:
        links = [
            kodierer(b"\0" * (versatz - 1) + bytes([x]) + daten[:3]).decode("ascii")[anfang - 1]
            for x in range(1 << links_bits)
        ]
    rechts = [""]
    if rechts_bits:
        lage = (versatz + n) % 3
        schwanz = daten[n - lage :]  # die letzte, angebrochene Dreiergruppe des Stroms
        rechts = [
            kodierer(schwanz + bytes([y << (8 - rechts_bits)]) + b"\0\0").decode("ascii")[
                8 * lage // 6
            ]
            for y in range(1 << rechts_bits)
        ]
        # Codex C2d-Nachtrag 2: Endet der Strom direkt nach dem Wert, folgen dem Randzeichen
        # aus Nullbits (y = 0) ein oder zwei `=`. Auch diese Endfenster tragen den Wert.
        rechts += [rechts[0] + "=" * p for p in range(1, 4 - lage)]
    if links == [""] and rechts == [""]:
        return []
    kern = _base64_form(daten, versatz, kodierer)
    fenster: list[tuple[str, int, int]] = []
    if len(kern) >= 2 * k:  # kein Fenster erreicht beide Ränder: Ränder einzeln, ohne Kopien
        for li in links if links != [""] else []:
            bis = (6 * (anfang - 1 + k) - 1) // 8 - versatz + 1
            fenster.append(((li + kern)[:k], 0, min(n, bis)))
        for r in rechts if rechts != [""] else []:
            fenster.append(((kern + r)[-k:], max(0, (6 * (ende + len(r) - k)) // 8 - versatz), n))
        return fenster
    for li in links:
        for r in rechts:
            text = li + kern + r
            if len(text) < k:
                continue
            if li:
                fenster.append((text[:k], 0, n))
            if r:
                fenster.append((text[-k:], 0, n))
    return fenster


class WertNichtKodierbar(ValueError):
    """Ein bekannter Wert lässt sich nicht als UTF-8 kodieren (etwa ein isoliertes Surrogat).
    Die Meldung ist fest, die Ausnahme trägt weder den Wert noch eine Kette zu einer Ausnahme,
    die ihn trägt (Codex 6)."""

    def __init__(self, *_: object) -> None:  # `*_` für pickle, die Meldung bleibt fest
        super().__init__(MELDUNG_NICHT_KODIERBAR)


def _utf8(wert: str) -> bytes:
    """`wert` als UTF-8. Die Ausnahme fällt AUSSERHALB des `except`: So ist der
    `UnicodeEncodeError`, der den Wert trägt, nie ihr `__context__` (`raise … from None` im
    `except` behielte ihn dort). `from None` unterdrückt zusätzlich die Ausgabe einer äußeren
    Ausnahme, in deren Behandlung die Schwärzung läuft (etwa forgejo.py beim Transportfehler):
    deren Text ist es ja, der geschwärzt werden sollte."""
    try:
        return wert.encode("utf-8")
    except UnicodeEncodeError:
        pass
    raise WertNichtKodierbar from None


@functools.lru_cache(maxsize=4096)
def _formen(wert: str) -> frozenset[str]:
    """Die endliche Liste der Formen eines bekannten Geheimwerts (A703): wörtlich, JSON-escaped
    mit und ohne ensure_ascii, prozentkodiert wie quote (mit und ohne `/`) und quote_plus, jede
    davon auch mit `\\/` statt `/`, dazu Base64 Standard und URL-safe in den drei Lagen mod 3
    (ohne die unsicheren Randzeichen). Ein leerer Wert hat keine Form. Ein nicht kodierbarer
    Wert gibt `WertNichtKodierbar`. Base64 erst ab `BEKANNT_MIN` Zeichen, die Randkürzung ließe
    von kürzeren Werten Allerweltsstücke übrig. Zwischengespeichert: Das Paket schwärzt jedes
    Stück mit denselben Werten, je Frage erneut (A832)."""
    if not wert:
        return frozenset()
    daten = _utf8(wert)
    zeichenweise = {k(wert) for k in _KODIERUNGEN}
    return frozenset(zeichenweise | _base64_formen(wert, daten))


def _base64_formen(wert: str, daten: bytes) -> frozenset[str]:
    """Die Base64-Formen aus `_formen`; erst ab `BEKANNT_MIN` (`schwaerzen` filtert nicht: kein
    Base64 aus „t“ und Co.)."""
    if len(wert) < BEKANNT_MIN:
        return frozenset()
    alsbase64 = {_base64_form(daten, v, k) for k in _BASE64 for v in range(3)}
    alsbase64 |= {_base64_eigenstaendig(daten, k) for k in _BASE64}
    return frozenset(alsbase64 - {""})


@functools.lru_cache(maxsize=4096)
def _normformen(wert: str) -> frozenset[str]:
    """Die Formen, die auch gegen die Normalform laufen (C2e, Codex C2d-Nachtrag 7): die
    Base64-Formen und die Prozentformen mit kleinen Hexziffern, soweit sie ein `%` tragen. Ohne
    `%` wäre die Prozentform Klartext, und Klartext wird nicht über Zeilen zusammengezogen. Von
    einer Form mit `%` zählen nur die Stücke mit `%` (`_normstueck`)."""
    if not wert:
        return frozenset()
    _formen(wert)  # zuerst: ein nicht kodierbarer Wert endet wertfrei (Codex 6)
    prozent = {f for k in _PROZENT_KLEIN if "%" in (f := k(wert))}
    return frozenset(prozent) | _base64_formen(wert, _utf8(wert))


def _normstueck(stueck: str, form: str) -> bool:
    """Läuft dieses Stück einer Form aus `_normformen` gegen die Normalform? Base64 ganz, von
    einer Prozentform nur Stücke mit `%`."""
    return "%" in stueck or "%" not in form


def _stueck_spannen(
    text: str, stuecke: frozenset[str], laengen: tuple[int, ...] = (BRUCHSTUECK_MIN,)
) -> list[_Spanne]:
    """Jedes Fenster `[i, i+k)` mit einem Teilstück eines bekannten Werts (A885), je Länge `k`
    aus `laengen`. Überlappende und angrenzende Fenster einer Länge werden eine Spanne: zwei
    Stücke direkt hintereinander ergeben ein `[geschwärzt]`."""
    spannen: list[_Spanne] = []
    if not stuecke:
        return spannen
    for k in laengen:
        eigene: list[_Spanne] = []
        for i in range(len(text) - k + 1):
            if text[i : i + k] in stuecke:
                if eigene and i <= eigene[-1][1]:
                    eigene[-1] = (eigene[-1][0], i + k, "bekannt")
                else:
                    eigene.append((i, i + k, "bekannt"))
        spannen += eigene
    return spannen


# Leitstand 14.12. zu C2e: EINE Normalform je Text statt einzelner Varianten (Codex C2d 2,
# Nachtrag 1, 4, 5, 6). Base64 wird gefaltet, PEM nach 64, MIME nach 76 Zeichen, im Diff trägt
# jede Zeile `+` oder `-`, im Zitat `> `. Eine Falte ist ein Umbruch (`\n`, `\r\n`, auch
# JSON-maskiert als `\\n` bzw. `\\r\\n`) nach einem Base64-Zeichen (nicht dem Buchstaben einer
# Maske wie `\\r`), danach ein Zeilenpräfix `+` oder `-`, Leerzeichen, Tabs und `>`, danach ein
# Base64-Zeichen, `=` oder `\/`. Sie fällt in der Normalform weg, ebenso das `\` von `\/`. Dann
# werden die Hexziffern von `%XX` klein. Die Sicht kommt zur Prüfung HINZU und läuft nur gegen
# `_normformen`: Klartext wird nicht zusammengezogen.
# Leitstand 15.12. zu C2f (A1040, A1048): Ob `+`/`-` nach der Falte Zeilenpräfix oder
# Datenzeichen ist, entscheidet keine Sicht allein. „Präfix“ und „Daten“ kommen hinzu, ohne Blick
# auf eine andere Zeile, der Entscheid von C2e bleibt als dritte Lesart für gemischte Falten.
_NORM_WEG = re.compile(
    r"(?<=[A-Za-z0-9+/_-])(?<!\\[A-Za-z0-9])(?P<u>\r?\n|\\r\\n|\\n)"
    r"(?P<p>[+-])?[ \t>]*(?=[A-Za-z0-9+/=_-]|\\/)"
    r"|\\(?=/)"
)
_HEX = re.compile(r"%[0-9A-Fa-f]{2}")

# E31 (Skelett): EINE Sicht ohne Entscheid. Derselbe Durchlauf wie `_NORM_WEG` auf dem Original
# (die Lookbehinds der Falte sehen die Originalzeichen), dazu fällt jedes `+`/`-` weg: jede Falte
# samt Präfix und Leerraum, das `\` vor `/` und jedes `+`/`-`. Lesarten unterscheiden sich nur im
# `+`/`-` direkt nach einer Falte, das Skelett ist also für alle Lesarten gleich. Danach werden
# `A`–`F` zu `a`–`f` gefaltet, eine `%XX`-Regel gibt es im Skelett nicht (A1166, vierte Fassung):
# Die Faltung macht jede Kleinschreibung einer Lesart gleich. Kein Normteil enthält Leerzeichen,
# Tab oder `>`, also steht ein gefaltetes Skelett eines Normteils genau dann im gefalteten
# Skelett, wenn es in einer Lesart steht (bis auf die Schreibung von a–f, das sperrt nur mehr).
_SKELETT_WEG = re.compile(_NORM_WEG.pattern + r"|[+-]")
_FALT = str.maketrans("ABCDEF", "abcdef")

# Ein gestrichenes Element: Art, Spanne `[von, bis)` im Text, Stelle des Präfixes (sonst -1).
# Arten: `L+`/`L-` ein `+`/`-` ohne Falte (bleibt in jeder Lesart), `U` eine Falte ohne Präfix,
# `S` das `\` vor `/`, `P+`/`P-` eine Falte mit Präfix, `P+w`/`P-w` mit Leerraum dahinter.
_Element = tuple[str, int, int, int]


class _Skelett(NamedTuple):
    """Das Skelett eines Texts (ungefaltet), je Zeichen seine Stelle im Text, und die Lücken:
    `luecken[i]` sind die gestrichenen Elemente vor `sicht[i]`, `luecken[-1]` die am Ende."""

    sicht: str
    herkunft: list[int]
    luecken: list[list[_Element]]


def _skelett(text: str) -> _Skelett:
    """Das Skelett von `text` (E31): Falten, `\\` vor `/` und jedes `+`/`-` fallen weg, alles
    andere bleibt mit seiner Stelle im Text. Gefaltet wird erst beim Prüfen (`_FALT`)."""
    sicht: list[str] = []
    herkunft: list[int] = []
    luecken: list[list[_Element]] = [[]]
    pos = 0
    for m in _SKELETT_WEG.finditer(text):
        von, bis = m.span()
        for i in range(pos, von):
            sicht.append(text[i])
            herkunft.append(i)
            luecken.append([])
        if m.group("u") is not None:
            p = m.group("p")
            art = ("P" + p + ("w" if bis > m.end("p") else "")) if p else "U"
            luecken[-1].append((art, von, bis, m.start("p") if p else -1))
        elif m.group() == "\\":
            luecken[-1].append(("S", von, bis, -1))
        else:
            luecken[-1].append(("L" + m.group(), von, bis, von))
        pos = bis
    for i in range(pos, len(text)):
        sicht.append(text[i])
        herkunft.append(i)
        luecken.append([])
    return _Skelett("".join(sicht), herkunft, luecken)


def _skel(teil: str) -> str:
    """Das gefaltete Skelett eines Normteils: ohne `+`/`-`, `A`–`F` klein. Ein Normteil trägt keine
    Falte, und `%` nur als `%xx`, das Streichen bildet also kein neues `%XX`."""
    return teil.replace("+", "").replace("-", "").translate(_FALT)


# W1 (A1161, dritte Fassung): Ein Fenster mit kurzem Skelett läuft exakt über die Lücken. Es wird
# zerlegt in `d_0 c_1 d_1 … c_L d_L`, `c_k` die Skelettzeichen, `d_k` die `+`/`-` dazwischen. An
# Stelle `i` trifft es, wenn die Lücke vor `c_1` ein Ende liefern kann, das auf `d_0` endet, jede
# Lücke innen genau `d_k` und die Lücke nach `c_L` einen Anfang, der mit `d_L` beginnt. Die Lücken
# sind disjunkt, jede Falte gehört zu genau einer: Eine Wahl je Lücke ist eine Wahl je Falte, ein
# Treffer heißt also genau, dass eine Lesart das Fenster dort trägt (bis auf a–f wie im Skelett).
def _zerlegen(teil: str) -> tuple[str, tuple[str, ...]]:
    """Ein Normteil als gefaltetes Skelett `c_1…c_L` und die `+`/`-` davor, dazwischen und
    danach als `(d_0, …, d_L)`, auch leer."""
    skelett: list[str] = []
    zwischen = [""]
    for zeichen in teil:
        if zeichen in "+-":
            zwischen[-1] += zeichen
        else:
            skelett.append(zeichen)
            zwischen.append("")
    return "".join(skelett).translate(_FALT), tuple(zwischen)


def _schritt(stellen: set[int], art: str, d: str) -> set[int]:
    """Die Stellen in `d`, die nach dem Element `art` erreicht sein können. `L` liefert in jeder
    Lesart sein Zeichen, `P` nichts oder sein Zeichen, `Pw`, `U` und `S` innen nichts."""
    weiter = {p + 1 for p in stellen if p < len(d) and d[p] == art[1:2]}
    if art[0] == "L":
        return weiter
    if art[0] == "P" and not art.endswith("w"):
        return stellen | weiter
    return stellen


def _genau(luecke: list[_Element], d: str) -> bool:
    """Kann die Lücke genau `d` liefern?"""
    stellen = {0}
    for art, *_ in luecke:
        stellen = _schritt(stellen, art, d)
    return len(d) in stellen


def _endet_mit(luecke: list[_Element], d: str) -> bool:
    """Kann die Lücke ein Ende liefern, das auf `d` endet? Das Fenster darf hinter jedem Element
    der Lücke beginnen."""
    if not d:
        return True
    stellen: set[int] = set()
    for art, *_ in luecke:
        stellen = _schritt(stellen | {0}, art, d)
    return len(d) in stellen


def _beginnt_mit(luecke: list[_Element], d: str) -> bool:
    """Kann die Lücke einen Anfang liefern, der mit `d` beginnt? Ein `Pw` liefert sein Zeichen nur
    als letztes des Fensters (Lesart „Daten“: der Leerraum dahinter bricht das Fenster)."""
    if not d:
        return True
    stellen = {0}
    for art, *_ in luecke:
        if art.endswith("w") and any(p + 1 == len(d) and d[p] == art[1] for p in stellen):
            return True
        stellen = _schritt(stellen, art, d)
        if len(d) in stellen:
            return True
    return False


def _kurz_funde(
    skelett: _Skelett, sicht: str, kurz: dict[int, dict[str, frozenset[tuple[str, ...]]]]
) -> Iterator[tuple[int, int]]:
    """Die Fundstellen der kurzen Fenster in `sicht` (dem gefalteten Skelett), als Spannen der
    Sicht. Netz und Senke nutzen dieselbe Prüfung."""
    luecken = skelett.luecken
    for n, je in kurz.items():
        for i in range(len(sicht) - n + 1):
            for d in je.get(sicht[i : i + n], ()):
                if (
                    _endet_mit(luecken[i], d[0])
                    and _beginnt_mit(luecken[i + n], d[n])
                    and all(_genau(luecken[i + k], d[k]) for k in range(1, n))
                ):
                    yield i, i + n
                    break


# E31 (V4/V5, N2): Die Kopfsicht K ist das Skelett, in dem jede Lücke durch Marken ersetzt ist,
# UNGEFALTET (F3). Ein Schlüsselkopf `-----BEGIN …-----` steht in einer Lesart, wenn die Lücke vor
# `BEGIN` einen Strichlauf nach hinten (B) und die Lücke hinter `KEY` einen nach vorn (F) liefern
# kann und im Kopfinneren nur weglassbares Material steht. Trägt eine Lücke ein wörtliches `+` oder
# `-`, bleibt es in jeder Lesart stehen (X). Literale Marken (U+E000–U+E002) im Text können nur
# zusätzlich treffen, nie einen Treffer verhindern: Im Kopf steht so ein Zeichen in jeder Lesart.
_KOPF_F, _KOPF_X, _KOPF_B = "\ue000", "\ue001", "\ue002"
_KOPF_STRICHE = re.compile(r"(?:\\?-){5}")


def _strichlauf(luecke: list[_Element], vorwaerts: bool) -> int:
    """Kann eine Lesart ab dem Lückenanfang (`vorwaerts`) bzw. bis zum Lückenende fünf Striche
    liefern? Wenn ja, die Stelle im Text hinter dem fünften Strich von vorn bzw. vor dem fünften
    von hinten (ein Umbruch davor oder dahinter gehört nicht dazu), sonst -1. Ein wörtliches `-` und
    ein Präfix `-` zählen, ein Präfix `+` fällt weg, ein wörtliches `+` bricht ab. Ein Präfix `-`
    mit Leerraum bringt den Leerraum mit, wenn es bleibt: Es zählt nur als fünfter Strich nach vorn
    (dann ist der Lauf schon voll), sonst fällt es weg."""
    zahl = 0
    for art, _, _, strich in luecke if vorwaerts else reversed(luecke):
        if art == "L+":
            return -1
        if art in ("L-", "P-") or (art == "P-w" and vorwaerts and zahl == 4):
            zahl += 1
            if zahl == 5:
                return strich + 1 if vorwaerts else strich
    return -1


def _marken(luecke: list[_Element]) -> str:
    """Die Marken einer Lücke in der Reihenfolge F, X, B (F steht dicht hinter dem Zeichen davor, B
    dicht vor dem Zeichen danach)."""
    return (
        (_KOPF_F if _strichlauf(luecke, True) >= 0 else "")
        + (_KOPF_X if any(art[0] == "L" for art, *_ in luecke) else "")
        + (_KOPF_B if _strichlauf(luecke, False) >= 0 else "")
    )


def _kopfsicht(skelett: _Skelett) -> tuple[str, list[tuple[int, bool]]]:
    """Die Kopfsicht K: das ungefaltete Skelett, vor jedem Zeichen und am Ende die Marken seiner
    Lücke. Eine Lücke ohne Element bleibt leer. Dazu je Zeichen von K seine Stelle im Skelett: bei
    einer Marke das Skelettzeichen, vor dem sie steht (am Ende `len(sicht)`), bei einem
    Skelettzeichen seine eigene, und ob es eine Marke ist."""
    zeichen: list[str] = []
    stellen: list[tuple[int, bool]] = []
    for i, luecke in enumerate(skelett.luecken):
        marken = _marken(luecke)
        zeichen.append(marken)
        stellen += [(i, True)] * len(marken)
        if i < len(skelett.sicht):
            zeichen.append(skelett.sicht[i])
            stellen.append((i, False))
    return "".join(zeichen), stellen


@functools.lru_cache(maxsize=16)
def _kopfmuster(block: re.Pattern[str]) -> re.Pattern[str]:
    """Das Muster auf der Kopfsicht, zur Laufzeit aus `block.pattern` abgeleitet (V4): An jedem der
    Strichläufe `-----` (auch als `\\-` geschrieben) steht eine Marke, der 1. und 3. wird B, der 2.
    und 4. wird F. Ein Block hat so 5 Teile, ein reiner Kopf 3, sonst `ValueError`. Tests, die
    `_PEM_BLOCK` tauschen, tauschen damit auch die Kopfsicht."""
    teile = _KOPF_STRICHE.split(block.pattern)
    if len(teile) not in (3, 5):
        raise ValueError("Muster mit 2 oder 4 Strichläufen erwartet")
    muster = teile[0]
    for marke, teil in zip((_KOPF_B, _KOPF_F, _KOPF_B, _KOPF_F), teile[1:], strict=False):
        muster += marke + teil
    return re.compile(muster, block.flags)


def _kopf_trifft(skelett: _Skelett) -> bool:
    """Steht in einer Lesart des Texts ein Schlüsselkopf (E31, N2)? Kommt im Netz hinzu, die
    Lesarten und `_PEM_KOPF` bleiben bis Teil 6."""
    return _kopfmuster(_PEM_BLOCK).search(_kopfsicht(skelett)[0]) is not None


def _kopf_spannen(skelett: _Skelett, laenge: int) -> list[_Spanne]:
    """Die Schlüsselblöcke der Kopfsicht als Spannen des Texts (`laenge` ist seine Länge), für die
    Senke (F5): Ein Block beginnt beim fünften Strich von hinten der Lücke vor seinem ersten
    Zeichen und endet hinter dem fünften Strich von vorn der Lücke an seinem Ende (`_strichlauf`),
    die Striche am Rand zählen also mit, ein Umbruch oder eine Falte davor oder dahinter nicht.
    Ein Block bis zum Textende (`\\Z`) reicht bis `laenge`. Dieselbe Ableitung wie `_kopf_trifft`.
    """
    sicht, stellen = _kopfsicht(skelett)
    her, luecken = skelett.herkunft, skelett.luecken
    spannen: list[_Spanne] = []
    for m in _kopfmuster(_PEM_BLOCK).finditer(sicht):
        i, marke = stellen[m.start()]
        von = _strichlauf(luecken[i], False) if marke else her[i]
        i, marke = stellen[m.end() - 1]
        if not marke:
            bis = her[i] + 1
        elif sicht[m.end() - 1] == _KOPF_F:
            bis = _strichlauf(luecken[i], True)
        else:
            bis = laenge
        spannen.append((von, bis, "block"))
    return spannen


def _zeilenanfang(text: str, ab: int, bis: int) -> int:
    """Wo die Zeile vor `bis` beginnt: nach dem letzten `\n`, `\\n` oder `"` in `[ab, bis)`, sonst
    bei `ab` (dem Ende der vorigen Falte). So sucht jede Falte nur bis zur vorigen zurück."""
    roh = text.rfind("\n", ab, bis)
    maskiert = text.rfind("\\n", ab, bis)
    zitat = text.rfind('"', ab, bis)  # ein Diff als JSON-Wert: `{"patch": "-…` (Kalt-Review C2e)
    return max(ab, roh + 1, maskiert + 2 if maskiert >= 0 else ab, zitat + 1)


def _entscheide_c2e(text: str, treffer: list[re.Match[str]]) -> list[bool]:
    """Der Präfixentscheid von C2e (A991) je Falte: Das `+`/`-` fällt weg, wenn die vorige Zeile
    mit demselben Zeichen beginnt. Seit C2f nur noch die DRITTE Lesart neben „Präfix“ und „Daten“
    (A1048): Sie findet einen Wert über eine Folge gemischter Falten, und mit ihr bleibt jeder
    Fund von b2c9ca4 erhalten."""
    weg: list[bool] = []
    vorige = 0
    for m in treffer:
        praefix = m.group("p")
        anfang = _zeilenanfang(text, vorige, m.start()) if praefix is not None else 0
        weg.append(praefix is not None and text[anfang : anfang + 1] == praefix)
        if m.group("u") is not None:
            vorige = m.end("u")
    return weg


def _lesart(
    text: str, treffer: list[re.Match[str]], weg: list[bool], herkunft_bilden: bool
) -> tuple[str, list[int]]:
    """Eine Lesart der Falten in `treffer`: Wo `weg` gilt, fällt das `+`/`-` nach der Falte weg
    (Diff), sonst bleibt es als Datenzeichen. Dazu je Stelle der Sicht ihre Stelle im Text (nur
    mit `herkunft_bilden` und nur, wenn die Sicht vom Text abweicht)."""
    teile: list[str] = []
    herkunft: list[int] = []
    pos = 0
    for m, w in zip(treffer, weg, strict=True):
        von, bis = m.span()
        if m.group("p") is not None and not w:
            bis = m.start("p")
        teile.append(text[pos:von])
        if herkunft_bilden:
            herkunft.extend(range(pos, von))
        pos = bis
    teile.append(text[pos:])
    sicht = _HEX.sub(lambda m: m.group().lower(), "".join(teile))
    if not herkunft_bilden or sicht == text:
        return sicht, []
    herkunft.extend(range(pos, len(text)))
    return sicht, herkunft


def _normalformen(text: str, *, herkunft_bilden: bool = True) -> list[tuple[str, list[int]]]:
    """Die Sichten des Texts, die von ihm abweichen, ohne Dubletten, je mit Herkunft (siehe
    `_lesart`; die Schwärzung braucht sie, der Ausgang nicht). Trägt eine Falte ein `+`/`-`,
    entstehen die Lesarten „Präfix“ (alle weg) und „Daten“ (alle bleiben), und wo der Entscheid
    von C2e gemischt ausfällt, auch dessen Lesart (A1040, A1048). Alle kommen HINZU, keine ersetzt
    eine andere: „Präfix“ und „Daten“ entstehen allein aus der Falte, kein Zeilenanfang, kein `"`,
    keine Maske und kein Ersatzwort ändert sie (Leitstand (ii), A1041)."""
    treffer = list(_NORM_WEG.finditer(text))
    n = len(treffer)
    lesarten = [[True] * n]
    mit_praefix = [i for i, m in enumerate(treffer) if m.group("p") is not None]
    if mit_praefix:
        lesarten.append([False] * n)
        c2e = _entscheide_c2e(text, treffer)
        if len({c2e[i] for i in mit_praefix}) == 2:
            lesarten.append(c2e)
    sichten: dict[str, list[int]] = {}
    for weg in lesarten:
        sicht, herkunft = _lesart(text, treffer, weg, herkunft_bilden)
        if sicht != text:
            sichten.setdefault(sicht, herkunft)
    return list(sichten.items())


# Was `_direkte_spannen` sucht: die ganzen Formen, die Stücke, und die Formen, deren Fenster alle
# Stücke sind (aus `_pruefmenge`, zwischengespeichert).
_Suche = tuple[set[str], frozenset[str], frozenset[str]]


def _bekannte_spannen(text: str, roh: _Suche, norm: _Suche) -> list[_Spanne]:
    """Alle Fundstellen aller Formen und aller Teilstücke im unveränderten Text, auch
    überlappende, zusammengelegt. Dazu die Fundstellen von `norm` in jeder Normalsicht,
    zurückgebildet auf den Text: Die Spanne umfasst dann auch den Umbruch. Alles auf dem
    gegebenen Text (dem Eingangstext oder seiner entmaskierten Sicht, `_sicht_spannen`), nichts
    auf schon Geschwärztem (Leitstand (ii), A1041)."""
    spannen = _direkte_spannen(text, *roh)
    for sicht, herkunft in _normalformen(text):
        spannen += [
            (herkunft[von], herkunft[bis - 1] + 1, art)
            for von, bis, art in _direkte_spannen(sicht, *norm)
        ]
    return _zusammenfassen(sorted(spannen))


def _skelett_spannen(text: str, menge: "_Pruefmenge") -> list[_Spanne]:
    """E31: Die Fundstellen der Skelettstücke und der ganzen Skelettformen im gefalteten Skelett
    von `text`, dazu die kurzen Fenster (W1), über die Herkunft auf den Text zurückgebildet: Die
    Spanne umfasst dann auch die Falten und `+`/`-` dazwischen. An jedem Rand wächst sie über die
    Elemente der Lücke, aus denen ein Normteil, der an dieser Stelle in einer Lesart steht, sein
    `+`/`-` am Rand Zeichen für Zeichen beziehen kann, samt Falten dazwischen (`_rand_erweitert`):
    Je nach Lesart ist so ein Zeichen Base64 oder ein wörtliches Zeichen des Werts (A1698). Dazu
    der Skelett-Kopf (F5): Trifft `_kopf_trifft`, zählt der ganze Block als Spanne.
    Dieselben Sichten wie im Netz."""
    skelett = _skelett(text)
    sicht = skelett.sicht.translate(_FALT)
    spannen = _stueck_spannen(sicht, menge.skel_stuecke, menge.skel_laengen)
    spannen += [(a, b, "bekannt") for a, b in _kurz_funde(skelett, sicht, menge.skel_kurz)]
    for form in menge.skel_ganze:
        ab = sicht.find(form)
        while ab != -1:
            spannen.append((ab, ab + len(form), "bekannt"))
            ab = sicht.find(form, ab + 1)
    spannen += _prozent_spannen(skelett, sicht, menge)
    zurueck = [
        (*_rand_erweitert(skelett, sicht, von, bis, menge), art) for von, bis, art in spannen
    ]
    return zurueck + _kopf_spannen(skelett, len(text))


def _prozent_spannen(skelett: _Skelett, sicht: str, menge: "_Pruefmenge") -> list[_Spanne]:
    """Die Fundstellen der ganzen Prozentformen (`skel_prozent`) im gefalteten Skelett, nur wo
    eine Lesart die Form trägt: Lücken davor, innen und danach wie in `_kurz_funde` (A1698)."""
    luecken = skelett.luecken
    spannen: list[_Spanne] = []
    for s, zerlegungen in menge.skel_prozent.items():
        n = len(s)
        ab = sicht.find(s)
        while ab != -1:
            if any(
                _endet_mit(luecken[ab], d[0])
                and _beginnt_mit(luecken[ab + n], d[n])
                and all(_genau(luecken[ab + k], d[k]) for k in range(1, n))
                for d in zerlegungen
            ):
                spannen.append((ab, ab + n, "bekannt"))
            ab = sicht.find(s, ab + 1)
    return spannen


def _rand_erweitert(
    skelett: _Skelett, sicht: str, von: int, bis: int, menge: "_Pruefmenge"
) -> tuple[int, int]:
    """Die Skelettspanne `[von, bis)` als Spanne im Text, an jedem Rand um die Lücke erweitert,
    soweit ein Normteil mit `+`/`-` am Rand (`d_0` bzw. `d_L`), dessen Skelett dort beginnt bzw.
    endet und der an dieser Stelle in einer Lesart steht (innere Lücken genau, Gegenrand wie in
    `_kurz_funde`), sein Randzeichen aus ihr beziehen kann (A1698). Gelesen wie in `_endet_mit`
    und `_beginnt_mit`, Zeichen für Zeichen: Vorn zählt das äußerste Element, das in einem Lauf
    bis zum Lückenende das erste Zeichen von `d_0` liefert, hinten das letzte, das das letzte
    Zeichen von `d_L` liefert (ein Präfix mit Leerraum dahinter nur als letztes Zeichen, sonst
    fällt es weg). Vom Faltenpräfix kommt nur das Zeichen dazu, der Umbruch davor bleibt, wenn
    er außen liegt."""
    her, luecken = skelett.herkunft, skelett.luecken
    anfang, ende = her[von], her[bis - 1] + 1
    vorn: set[str] = set()
    hinten: set[str] = set()
    for k in menge.rand_laengen:
        if von + k <= len(sicht):
            for z in menge.rand.get(sicht[von : von + k], ()):
                if (
                    z[0]
                    and all(_genau(luecken[von + i], z[i]) for i in range(1, k))
                    and _beginnt_mit(luecken[von + k], z[k])
                ):
                    vorn.add(z[0])
        if k <= bis:
            for z in menge.rand.get(sicht[bis - k : bis], ()):
                if (
                    z[k]
                    and all(_genau(luecken[bis - k + i], z[i]) for i in range(1, k))
                    and _endet_mit(luecken[bis - k], z[0])
                ):
                    hinten.add(z[k])
    luecke = luecken[von]
    for j, (art, _, _, stelle) in enumerate(luecke):
        if art[0] == "L" or (art[0] == "P" and not art.endswith("w")):
            if any(_liefert_ab(luecke, j, d) for d in vorn if d[0] == art[1]):
                anfang = min(anfang, stelle)
                break
    luecke = luecken[bis]
    for d in hinten:
        stellen = {0}
        for art, _, _, stelle in luecke:
            if art[0] in "LP" and art[1] == d[-1] and len(d) - 1 in stellen:
                ende = max(ende, stelle + 1)
            stellen = _schritt(stellen, art, d)
            if not stellen:
                break
    return anfang, ende


def _liefert_ab(luecke: list[_Element], j: int, d: str) -> bool:
    """Kann die Lücke ab Element `j`, das das erste Zeichen von `d` liefert, bis zu ihrem Ende
    genau `d` liefern? Bricht ab, sobald kein Lauf mehr möglich ist (lange `+`/`-`-Läufe)."""
    stellen = {1}
    for i in range(j + 1, len(luecke)):
        stellen = _schritt(stellen, luecke[i][0], d)
        if not stellen:
            return False
    return len(d) in stellen


def _direkte_spannen(
    text: str, formen: set[str], stuecke: frozenset[str], gedeckt: frozenset[str]
) -> list[_Spanne]:
    spannen = _stueck_spannen(text, stuecke)
    for form in formen:
        if form in gedeckt:
            continue  # die Stück-Spannen decken jede Fundstelle lückenlos (Codex C2d-Nachtrag 8)
        ab = text.find(form)
        while ab != -1:
            spannen.append((ab, ab + len(form), "bekannt"))
            ab = text.find(form, ab + 1)
    return spannen


def _sicht_spannen(text: str, roh: _Suche, norm: _Suche, menge: "_Pruefmenge") -> list[_Spanne]:
    """Was die Senke in EINER Sicht sucht (A1164): die bekannten Spannen, das Skelett samt Kopf
    und die Schlüsselblöcke. Auf dem Text und auf seiner entmaskierten Sicht sucht sie dasselbe."""
    spannen = _bekannte_spannen(text, roh, norm) + _skelett_spannen(text, menge)
    spannen.extend((m.start(), m.end(), "block") for m in _PEM_BLOCK.finditer(text))
    return spannen


def schwaerzen(text: str, *, bekannt: Iterable[str] = (), zeilentreu: bool = False) -> str:
    """Ersetzt jede Fundstelle durch `[geschwärzt]`. Text ohne Fundstelle bleibt unverändert.
    Mit `zeilentreu` trägt jeder Ersatz die `\\n` seiner Spanne weiter, die Zahl der Zeilen
    bleibt (A841): dieselben Spannen, nur ein anderer Ersatztext.

    Die eine Schwärzung des Kerns (A299, A703, A840, A885): Erst werden die bekannten Geheimwerte
    aus `bekannt` in allen ihren Formen, jedes ihrer Teilstücke ab `BRUCHSTUECK_MIN` (aus den
    Werten von `nutzbar`, ohne Fenster ganz in einer festen Rahmenzeile, wie `ausgang_pruefen`)
    und die Schlüsselblöcke geschwärzt, alle auf dem Original gesucht, danach die übrigen Muster
    (zum Fixpunkt, `_durchlauf`). Dasselbe sucht sie auf der entmaskierten Sicht des Originals
    (`\\u002d` → `-`, B1): Schon serialisierter Text wird geschwärzt, die Maske zählt ganz zur
    Spanne. Ein Schlüsselkopf mit Falten (Skelett-Kopf) wird als ganzer Block geschwärzt.
    Jede Fundstelle jeder Form zählt, auch überlappende. Sie werden zu Spannen zusammengelegt und
    einmal ersetzt, so bleibt von keiner Form ein Rest (mehr als „längste zuerst“). Aufrufer
    schwärzen VOR jeder Kürzung und Serialisierung.

    Schlüsselblöcke werden auf dem ORIGINAL gesucht und mit den bekannten Spannen zusammengelegt
    (A840): Steht ein bekannter Wert im Kopf eines Blocks, zerstörte sein Ersatz sonst den Kopf,
    und vom Block blieben Rumpf und Endzeile stehen. `_PEM_BLOCK.sub` danach bleibt als
    idempotenter Tiefenschutz.

    V-22 (A1289): Verschluckt eine bekannte Spanne den Anker eines Musters (`secret` in
    `?-secret`), fände der Fixpunkt es nicht mehr. Hat das Original Musterspannen, läuft der Weg
    darum ein zweites Mal: Sein erster Ersatz vereinigt die bekannten Spannen, die Musterspannen
    des Originals und jede Stelle, die der erste Weg verdeckt hat. So bleibt nichts sichtbar, was
    der erste Weg geschwärzt hat (E31: Funde kommen nur hinzu).

    Am Ausgang gilt `schwaerzen_und_pruefen`: Schwärzung und Netz über die Rohspannen (C2g).
    """
    return _schwaerzen(text, bekannt, zeilentreu)[0]


def _schwaerzen(text: str, bekannt: Iterable[str], zeilentreu: bool) -> tuple[str, list[_Spanne]]:
    """`schwaerzen` und die bekannten Spannen und Schlüsselblöcke, zusammengelegt. Ersetzt ist
    mindestens das, ohne die Musterspannen: So entscheidet `schwaerzen_und_pruefen` über dieselben
    Spannen wie vor V-22, und keine Musterspanne gibt eine Netzspanne frei (A1285)."""
    if isinstance(bekannt, str):  # ein nackter Wert würde Zeichen für Zeichen geschwärzt
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    bekannt = tuple(bekannt)
    formen = {f for w in bekannt for f in _formen(w)}
    menge = _pruefmenge(tuple(sorted(nutzbar(bekannt))), RAHMENZEILEN)
    roh = (formen, menge.stuecke, menge.gedeckt)
    norm = ({f for w in bekannt for f in _normformen(w)}, menge.norm_stuecke, menge.norm_gedeckt)
    spannen = _sicht_spannen(text, roh, norm, menge)
    entmaskiert, anfang = _entmaskiert(text)
    if entmaskiert != text:  # B1: Senke und Netz sehen dieselben Sichten, eine Maske zählt ganz
        ende = [*anfang, len(text)]
        spannen += [
            (ende[a], ende[b], art) for a, b, art in _sicht_spannen(entmaskiert, roh, norm, menge)
        ]
    bekannte = _zusammenfassen(sorted(spannen))
    aus, her = _durchlauf(text, bekannte, zeilentreu)
    if muster := _muster_spannen(text):
        alt = _verdeckt(len(text), her)
        aus, _ = _durchlauf(text, _zusammenfassen(sorted(spannen + muster + alt)), zeilentreu)
    return aus, bekannte


def nutzbar(bekannt: Iterable[str]) -> tuple[str, ...]:
    """Die bekannten Werte, die geschwärzt und gesucht werden: ab `BEKANNT_MIN` Zeichen, ohne
    Dubletten, in der gegebenen Reihenfolge (A841)."""
    if isinstance(bekannt, str):  # ein nackter Wert würde Zeichen für Zeichen gelesen
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    return tuple(dict.fromkeys(w for w in bekannt if len(w) >= BEKANNT_MIN))


def wert_schwaerzen(wert: Any, bekannt: Iterable[str]) -> Any:
    """`schwaerzen` über eine JSON-artige Struktur (A841): jeder str-Wert und jeder str-Schlüssel
    als Ganzes, rekursiv über dict, list und tuple (kommt als list zurück). Andere Werte bleiben.
    Nur Werte aus `nutzbar(bekannt)`. Werden zwei Schlüssel gleich, gewinnt der spätere."""
    bekannt = nutzbar(bekannt)  # wie das Paket: kurze Platzhalter verstümmeln keine Struktur
    if isinstance(wert, str):
        return schwaerzen(wert, bekannt=bekannt)
    if isinstance(wert, dict):
        return {wert_schwaerzen(k, bekannt): wert_schwaerzen(v, bekannt) for k, v in wert.items()}
    if isinstance(wert, (list, tuple)):
        return [wert_schwaerzen(v, bekannt) for v in wert]
    return wert


class AusgangGesperrt(Exception):
    """Ein ausgehender Text trägt einen bekannten Wert, ein Teilstück davon oder einen
    Schlüsselblock. Die Meldung nennt nie Wert, Ausschnitt oder Form (A841)."""

    def __init__(self, *_: object) -> None:  # `*_` für pickle, die Meldung bleibt fest
        super().__init__(MELDUNG_GESPERRT)


def _rahmenspannen(wert: str, rahmen: frozenset[str]) -> list[tuple[int, int]]:
    """Je feste Rahmenzeile in `wert` (A851) ihre Spanne `[von, bis)`: die Zeile, ihr eigener
    Umbruch und der Umbruch davor (`\\n` oder `\\r\\n`). Ein `\\r` ohne folgendes `\\n` ist
    Inhalt (Codex 2). Benachbarte Zeilen teilen sich den Umbruch dazwischen, bleiben aber zwei
    Spannen: Ein Fenster über beide ist nicht ausgenommen."""
    spannen: list[tuple[int, int]] = []
    anfang = 0
    while anfang <= len(wert):
        ende = wert.find("\n", anfang)
        if ende == -1:
            ende = len(wert)
        zeile = wert[anfang:ende]
        bis = min(ende + 1, len(wert))
        if zeile.endswith("\r"):
            zeile = zeile[:-1]
            if ende == len(wert):  # ein `\r` am Ende ohne `\n` gehört nicht zum Rahmen
                bis -= 1
        if zeile in rahmen:
            von = anfang
            if von and wert[von - 1] == "\n":
                von -= 1
                if von and wert[von - 1] == "\r":
                    von -= 1
            spannen.append((von, bis))
        anfang = ende + 1
    return spannen


# Eine Form mit Herkunft: der Text und je Stelle die Spanne `[anf, end)` der Zeichen des Werts,
# aus denen sie stammt. Beide Listen steigen monoton.
_Herkunft = tuple[str, list[int], list[int]]


def _formen_mit_herkunft(wert: str) -> list[_Herkunft]:
    """Dieselben Formen wie `_formen`, je Stelle mit ihrer Herkunft im Wert. Zeichenweise
    Kodierungen bilden jedes Zeichen einzeln ab, ein Base64-Zeichen stammt aus den Zeichen, deren
    Bytes seine 6 Bit tragen."""
    ergebnis: list[_Herkunft] = []
    for kodierung in _KODIERUNGEN:
        teile: list[str] = []
        anf: list[int] = []
        end: list[int] = []
        for index, zeichen in enumerate(wert):
            teil = kodierung(zeichen)
            teile.append(teil)
            anf.extend([index] * len(teil))
            end.extend([index + 1] * len(teil))
        ergebnis.append(("".join(teile), anf, end))
    daten = _utf8(wert)
    zeichen_je_byte = [i for i, z in enumerate(wert) for _ in z.encode("utf-8")]
    for kodierer in _BASE64:
        for versatz in range(3):
            anfang, ende = _base64_grenzen(versatz, len(daten))
            text = _base64_form(daten, versatz, kodierer)
            bytes_von = [6 * j // 8 - versatz for j in range(anfang, ende)]
            bytes_bis = [(6 * j + 5) // 8 - versatz for j in range(anfang, ende)]
            ergebnis.append(
                (
                    text,
                    [zeichen_je_byte[b] for b in bytes_von],
                    [zeichen_je_byte[b] + 1 for b in bytes_bis],
                )
            )
        text = _base64_eigenstaendig(daten, kodierer)  # Padding stammt aus dem letzten Byte
        letztes = len(daten) - 1
        ergebnis.append(
            (
                text,
                [zeichen_je_byte[min(6 * j // 8, letztes)] for j in range(len(text))],
                [zeichen_je_byte[min((6 * j + 5) // 8, letztes)] + 1 for j in range(len(text))],
            )
        )
    return ergebnis


def _randstuecke(wert: str) -> list[tuple[str, int, int]]:
    """Die Base64-Randfenster aller Lagen und Kodierer (Codex C2d 1), je mit der Spanne der
    ZEICHEN des Werts, aus denen es stammt. Erst ab `BEKANNT_MIN`, wie Base64 in `_formen`."""
    if len(wert) < BEKANNT_MIN:
        return []
    daten = _utf8(wert)
    zeichen_je_byte = [i for i, z in enumerate(wert) for _ in z.encode("utf-8")]
    return [
        (fenster, zeichen_je_byte[von], zeichen_je_byte[bis - 1] + 1)
        for kodierer in _BASE64
        for versatz in range(3)
        for fenster, von, bis in _base64_randfenster(daten, versatz, kodierer)
    ]


def _teilstuecke(wert: str, rahmen: frozenset[str]) -> tuple[set[str], set[str], bool]:
    """Alle `BRUCHSTUECK_MIN`-Stücke aller Formen von `wert` ab dieser Länge, ohne die Stücke,
    die ganz in EINER Rahmenzeile samt ihren Umbrüchen liegen (A851, Codex 2). Zweiter Wert: die
    davon, die auch gegen die Normalform laufen (`_normstueck`, Randfenster immer). Dritter: Hat
    `wert` eine Rahmenzeile?"""
    k = BRUCHSTUECK_MIN
    spannen = _rahmenspannen(wert, rahmen)
    normformen = _normformen(wert)
    stuecke: set[str] = set()
    norm: set[str] = set()

    def frei(von: int, bis: int) -> bool:
        return not any(r_von <= von and bis <= r_bis for r_von, r_bis in spannen)

    for fenster, von, bis in _randstuecke(wert):
        if frei(von, bis):
            stuecke.add(fenster)
            norm.add(fenster)
    if not spannen:
        for f in _formen(wert):
            for i in range(len(f) - k + 1):
                stuecke.add(stueck := f[i : i + k])
                if f in normformen and _normstueck(stueck, f):
                    norm.add(stueck)
        return stuecke, norm, False
    for text, anf, end in _formen_mit_herkunft(wert):
        for i in range(len(text) - k + 1):
            if frei(anf[i], end[i + k - 1]):
                stuecke.add(stueck := text[i : i + k])
                if text in normformen and _normstueck(stueck, text):
                    norm.add(stueck)
    return stuecke, norm, True


@dataclass(frozen=True)
class _Pruefmenge:
    stuecke: frozenset[str]  # alle Teilstücke aller Formen ab BRUCHSTUECK_MIN Zeichen
    ganze: tuple[str, ...]  # Formen unter BRUCHSTUECK_MIN Zeichen und alle gerahmter Werte
    norm_stuecke: frozenset[str]  # davon die gegen die Normalform (`_normformen`, C2e)
    norm_ganze: tuple[str, ...]
    # Formen ab BRUCHSTUECK_MIN ungerahmter Werte, deren Fenster alle in `stuecke` bzw.
    # `norm_stuecke` stehen: `schwaerzen` sucht sie nicht noch einmal ganz (A994)
    gedeckt: frozenset[str]
    norm_gedeckt: frozenset[str]
    # E31, gegen das gefaltete Skelett: `_skel` jedes Stücks aus `norm_stuecke` ab BEKANNT_MIN
    # Zeichen (variable Länge, A1161), deren Längen, und `_skel` jeder Form aus `norm_ganze`
    # ohne Schwelle (eine ganze Form ist exakt, A1161 zweite Fassung)
    skel_stuecke: frozenset[str]
    skel_laengen: tuple[int, ...]
    skel_ganze: tuple[str, ...]
    # W1: jedes Stück aus `norm_stuecke` mit kürzerem Skelett, zerlegt (`_zerlegen`), als
    # `{L: {Skelett: {(d_0, …, d_L), …}}}`; geprüft exakt über die Lücken (`_kurz_funde`)
    skel_kurz: dict[int, dict[str, frozenset[tuple[str, ...]]]]
    # A1698: je Skelett eines Normteils mit `+`/`-` am Rand dessen Zerlegungen `(d_0, …, d_L)`
    # (`_zerlegen`), und die Längen dieser Skelette; nur Normteile mit Randzeichen
    rand: dict[str, frozenset[tuple[str, ...]]]
    rand_laengen: tuple[int, ...]
    # A1698: je Skelett einer ganzen Prozentform eines ungerahmten Werts ab BEKANNT_MIN
    # Skelettzeichen ihre Zerlegungen; nur die Senke sucht sie (`_prozent_spannen`)
    skel_prozent: dict[str, frozenset[tuple[str, ...]]]


@functools.lru_cache(maxsize=8)
def _pruefmenge(werte: tuple[str, ...], rahmen: frozenset[str]) -> _Pruefmenge:
    """Die Prüfmenge zu einem Tupel nutzbarer Werte (A852). Alle Stücke sind gleich lang, so
    findet ein gleitendes Fenster mit Nachschlagen in einer Menge jedes davon in linearer Zeit,
    ohne Automaten. Zwischengespeichert, weil derselbe Satz Werte je Request wiederkommt;
    `maxsize` 8, weil ein Eintrag mit vielen Werten einige MB hält."""
    stuecke: set[str] = set()
    ganze: set[str] = set()
    norm_stuecke: set[str] = set()
    norm_ganze: set[str] = set()
    gedeckt: set[str] = set()
    norm_gedeckt: set[str] = set()
    prozentformen: set[str] = set()
    for wert in werte:
        formen = _formen(wert)  # zuerst: ein nicht kodierbarer Wert endet wertfrei (Codex 6)
        neu, neu_norm, gerahmt = _teilstuecke(wert, rahmen)
        stuecke |= neu
        norm_stuecke |= neu_norm
        normformen = _normformen(wert)
        if not gerahmt:
            prozentformen |= {f for f in normformen if "%" in f}
        norm_ganze |= normformen if gerahmt else {f for f in normformen if len(f) < BRUCHSTUECK_MIN}
        if not gerahmt:  # Prozentformen nur mit ihren `%`-Stücken in `norm_stuecke`
            gedeckt |= {f for f in formen if len(f) >= BRUCHSTUECK_MIN}
            norm_gedeckt |= {f for f in normformen if len(f) >= BRUCHSTUECK_MIN and "%" not in f}
        # Ob Fenster entstehen, entscheidet die Länge der FORM, nicht des Werts (Codex 1). Eine
        # Form ab BRUCHSTUECK_MIN enthält ihr erstes Fenster, als Ganzes gesucht werden nur die
        # kürzeren. A851: Der ganze Wert mit Rahmen bleibt zusätzlich in der Prüfung.
        ganze |= formen if gerahmt else {f for f in formen if len(f) < BRUCHSTUECK_MIN}
    skel_stuecke = {s for w in norm_stuecke if len(s := _skel(w)) >= BEKANNT_MIN}
    skel_kurz: dict[int, dict[str, set[tuple[str, ...]]]] = {}
    for w in norm_stuecke:
        skelett, zwischen = _zerlegen(w)
        if 0 < len(skelett) < BEKANNT_MIN:  # ein leeres Skelett hat keine Stelle
            skel_kurz.setdefault(len(skelett), {}).setdefault(skelett, set()).add(zwischen)
    rand: dict[str, set[tuple[str, ...]]] = {}
    alle_normformen = {f for wert in werte for f in _normformen(wert)}
    # Jede ganze Prozentform eines ungerahmten Werts ab BEKANNT_MIN Skelettzeichen: Ihre Fenster
    # ohne `%` sind keine Normteile, in einer gemischten Lesart steht sie aber ganz. Gesucht exakt
    # über die Lücken (über das Skelett allein sperrte `a-b-c` wie `a+b+c`), per `find` statt als
    # gleitendes Fenster (ein PEM hat ein Skelett von 2000 Zeichen); gerahmte deckt `skel_ganze`.
    skel_prozent: dict[str, set[tuple[str, ...]]] = {}
    for f in prozentformen:
        skelett, zwischen = _zerlegen(f)
        if len(skelett) >= BEKANNT_MIN:
            skel_prozent.setdefault(skelett, set()).add(zwischen)
    for w in norm_stuecke | norm_ganze | alle_normformen:
        if w[:1] not in ("+", "-") and w[-1:] not in ("+", "-"):
            continue  # nur Teile mit `+`/`-` am Rand haben ein `d_0` bzw. `d_L`
        skelett, zwischen = _zerlegen(w)
        if skelett:
            rand.setdefault(skelett, set()).add(zwischen)
    return _Pruefmenge(
        frozenset(stuecke),
        tuple(sorted(ganze)),
        frozenset(norm_stuecke),
        tuple(sorted(norm_ganze)),
        frozenset(gedeckt),
        frozenset(norm_gedeckt),
        frozenset(skel_stuecke),
        tuple(sorted({len(s) for s in skel_stuecke})),
        tuple(sorted({_skel(f) for f in norm_ganze})),
        {n: {s: frozenset(ds) for s, ds in je.items()} for n, je in skel_kurz.items()},
        {s: frozenset(zs) for s, zs in rand.items()},
        tuple(sorted({len(s) for s in rand})),
        {s: frozenset(zs) for s, zs in skel_prozent.items()},
    )


def _trifft(
    text: str,
    stuecke: frozenset[str],
    ganze: tuple[str, ...],
    *,
    laengen: tuple[int, ...] = (BRUCHSTUECK_MIN,),
    block: bool = True,
) -> bool:
    """Ein Schlüsselblock (nur mit `block`), eine ganze Form (je Form eine Suche) oder ein Stück
    (je Länge aus `laengen` ein Durchlauf mit gleitendem Fenster). Am Textende sind die Fenster
    kürzer und treffen nie. Das Skelett prüft keinen Block: Ohne `-` trägt es keinen Kopf."""
    if (block and _PEM_BLOCK.search(text)) or any(g in text for g in ganze):
        return True
    return bool(stuecke) and any(
        text[i : i + k] in stuecke for k in laengen for i in range(len(text) - k + 1)
    )


def ausgang_pruefen(teile: Iterable[str], *, bekannt: Iterable[str]) -> None:
    """Die eine Prüfung am Ausgang (Leitsatz 2, A841, A850): Sie schreibt nichts um. Für jeden
    Teil und seine entmaskierte Sicht (`\\u002d` → `-`, wie `kommentar` maskiert) sperrt sie,
    wenn ein `BRUCHSTUECK_MIN`-Stück einer Form eines bekannten Werts darin steht, eine kürzere
    Form oder ein gerahmter Wert ganz darin steht oder ein Schlüsselblock beginnt. Die
    Normalsichten der entmaskierten Sicht (C2e, beide Lesarten seit C2f) prüft sie ebenso, nur
    mit `_normformen`. Sie kommen hinzu, die Rohsichten bleiben (Leitstand (i), A1040).
    Bei Treffer `AusgangGesperrt`, ohne Wert in der Meldung. Die Zeilenmuster von `REGELN`
    prüft sie nicht, die schwärzen die Quellen. Sie ist das Netz für Text, der nie geschwärzt
    wurde. Geschwärzter Text läuft über `schwaerzen_und_pruefen`, denn ein Rescan allein gibt
    nie frei (C2g, A1075)."""
    if isinstance(teile, str):  # ein nackter Text würde Zeichen für Zeichen geprüft
        raise TypeError("teile ist eine Folge von Texten, kein einzelner str")
    menge = _pruefmenge(tuple(sorted(nutzbar(bekannt))), RAHMENZEILEN)
    for teil in teile:
        entmaskiert = teil.replace("\\u002d", "-")
        for sicht in dict.fromkeys((teil, entmaskiert)):
            if _trifft(sicht, menge.stuecke, menge.ganze):
                raise AusgangGesperrt
        for norm, _ in _normalformen(entmaskiert, herkunft_bilden=False):
            if _trifft(norm, menge.norm_stuecke, menge.norm_ganze):
                raise AusgangGesperrt
        if _skelett_trifft(entmaskiert, menge):
            raise AusgangGesperrt


def _skelett_trifft(text: str, menge: _Pruefmenge) -> bool:
    """E31: Trägt das gefaltete Skelett von `text` ein Skelettstück, eine ganze Skelettform oder
    ein kurzes Fenster (W1, über die Lücken)? Dazu die Kopfsicht (V4/V5): Steht in einer Lesart
    ein Schlüsselkopf (`_kopf_trifft`, ungefaltet, mit Marken statt Lücken)? Kommt im Netz zu roh,
    entmaskiert und den Lesarten HINZU, keine Sicht ersetzt eine andere."""
    skelett = _skelett(text)
    sicht = skelett.sicht.translate(_FALT)
    if _trifft(
        sicht, menge.skel_stuecke, menge.skel_ganze, laengen=menge.skel_laengen, block=False
    ):
        return True
    if _kopf_trifft(skelett):
        return True
    return next(_kurz_funde(skelett, sicht, menge.skel_kurz), None) is not None


def _entmaskiert(text: str) -> tuple[str, list[int]]:
    """Die entmaskierte Sicht wie in `ausgang_pruefen` (`\\u002d` → `-`) und je Zeichen der Sicht
    seine Anfangsstelle im Text. Die Spanne `[a, b)` der Sicht ist im Text
    `[anfang[a], anfang[b])`, am Ende bis `len(text)`."""
    teile = text.split("\\u002d")
    anfang: list[int] = []
    pos = 0
    for i, teil in enumerate(teile):
        if i:
            anfang.append(pos)
            pos += 6
        anfang.extend(range(pos, pos + len(teil)))
        pos += len(teil)
    return "-".join(teile), anfang


def _netzfunde(
    sicht: str, stuecke: frozenset[str], ganze: tuple[str, ...], block: re.Pattern[str]
) -> list[_Spanne]:
    """Was `_trifft` in dieser Sicht findet, als Spannen der Sicht: jedes Stück, jede ganze Form,
    jeder Treffer von `block` (der ganze Schlüsselblock oder nur sein Kopf)."""
    spannen = _stueck_spannen(sicht, stuecke)
    for g in ganze:
        ab = sicht.find(g)
        while ab != -1:
            spannen.append((ab, ab + len(g), "bekannt"))
            ab = sicht.find(g, ab + 1)
    spannen.extend((m.start(), m.end(), "block") for m in block.finditer(sicht))
    return spannen


def _netzspannen(text: str, menge: _Pruefmenge) -> list[_Spanne]:
    """Was das Netz (`ausgang_pruefen`) im Text findet, als Spannen des ROHEN Texts: dieselben
    Sichten, dieselben Mengen, jede Sicht über ihre Herkunft zurückgebildet. Ein Schlüsselblock
    zählt nur im Text selbst ganz. In den anderen Sichten zählt nur sein Kopf, denn in der Lesart
    „Präfix“ wird `\\n-----END` zur Falte, und der Block reichte dort bis zum Textende
    (Plan-Review C2g 1)."""
    entmaskiert, anfang = _entmaskiert(text)
    ende = [*anfang, len(text)]
    spannen = _netzfunde(text, menge.stuecke, menge.ganze, _PEM_BLOCK)
    if entmaskiert != text:
        spannen += [
            (ende[a], ende[b], art)
            for a, b, art in _netzfunde(entmaskiert, menge.stuecke, menge.ganze, _PEM_KOPF)
        ]
    for sicht, herkunft in _normalformen(entmaskiert):
        spannen += [
            (ende[herkunft[a]], ende[herkunft[b - 1] + 1], art)
            for a, b, art in _netzfunde(sicht, menge.norm_stuecke, menge.norm_ganze, _PEM_KOPF)
        ]
    return spannen


def _gedeckt(netz: list[_Spanne], ersetzt: list[_Spanne]) -> bool:
    """Liegt jede Netzspanne ganz in der Vereinigung der ersetzten? Angrenzende Ersatzspannen
    zählen als eine, eine Teilüberdeckung zählt nicht."""
    belegt: list[tuple[int, int]] = []
    for a, b, _ in sorted(ersetzt):
        if belegt and a <= belegt[-1][1]:
            belegt[-1] = (belegt[-1][0], max(belegt[-1][1], b))
        else:
            belegt.append((a, b))
    anfaenge = [a for a, _ in belegt]
    for a, b, _ in netz:
        i = bisect.bisect_right(anfaenge, a) - 1
        if i < 0 or belegt[i][1] < b:
            return False
    return True


def schwaerzen_und_pruefen(text: str, *, bekannt: Iterable[str]) -> str:
    """Die Schwärzung mit dem Netz am Ausgang (Leitstand 15.12. zu C2g, A1075): Gibt die
    Schwärzung von `text` nur zurück, wenn jede Spanne, die das Netz im ROHEN Text findet, in der
    Ausgabe ersetzt ist, sonst `AusgangGesperrt`. Der Rescan der Ausgabe kommt hinzu und gibt nie
    allein frei.

    Grund: Die Schwärzung ändert genau den Kontext (Zeilenanfang, Falte), von dem die Suche in
    den Normalsichten abhängt. Ein Rescan nur der Ausgabe verlor so Funde (Codex C2f 1)."""
    if isinstance(bekannt, str):  # ein nackter Wert würde Zeichen für Zeichen gelesen
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    bekannt = tuple(bekannt)
    aus, ersetzt = _schwaerzen(text, bekannt, False)
    menge = _pruefmenge(tuple(sorted(nutzbar(bekannt))), RAHMENZEILEN)
    if not _gedeckt(_netzspannen(text, menge), ersetzt):
        raise AusgangGesperrt
    ausgang_pruefen([aus], bekannt=bekannt)  # Zusatz, gibt nie allein frei
    return aus


_URL_UNSICHER = str.maketrans("", "", "\t\r\n")  # wie `urlsplit` sie entfernt


def url_sichten(adresse: str) -> tuple[str, ...]:
    """Die Sichten einer URL für `ausgang_pruefen` (A884, C2d, A993): roh, die ganze Adresse
    dekodiert, auch ohne Tab, CR und LF, Query und Fragment je dekodiert mit `+` als
    Leerzeichen. Leere Sichten und Dubletten entfallen. Lässt sich die Adresse nicht zerlegen,
    sperrt sie (fail closed), ohne die Meldung von `urlsplit`, die Teile der Adresse trägt.
    Eine kodierte Stelle findet so auch ein Wert, dessen rohe URL keine seiner Formen enthält."""
    try:
        teile = urlsplit(adresse)
    except ValueError:  # die Meldung trägt Teile der Adresse
        teile = None
    if teile is None:  # außerhalb des `except`: keine Kette zum Fehler mit der Adresse
        raise AusgangGesperrt from None
    # `unquote` dekodiert je `%XX`, die Trenner der URL bleiben stehen: Jede einzeln dekodierte
    # Komponente (Pfad, Nutzer, Kennwort, Host, Fragment) ist Teil der ganz dekodierten Adresse,
    # auch ein Wert über Komponentengrenzen (C2d). `urlsplit` entfernt vorher Tab, CR und LF
    # (Codex C2d-Nachtrag 3): Die Komponenten sind darum Teil von `unquote` der so bereinigten
    # Adresse, nicht der rohen. Query und Fragment kommen mit `+` als Leerzeichen dazu, wie
    # `parse_qsl` sie liest: Jeder Schlüssel und Wert ist Teil davon.
    bereinigt = adresse.translate(_URL_UNSICHER)
    sichten = (
        adresse,
        unquote(adresse),
        unquote(bereinigt),
        unquote_plus(teile.query),
        unquote_plus(teile.fragment),
    )
    return tuple(dict.fromkeys(s for s in sichten if s))


LUECKE = "\n[…]\n"


def kuerzen_geschwaerzt(
    text: str,
    grenze: int,
    *,
    bekannt: Iterable[str] = (),
    ende: bool = False,
    mitte: bool = False,
) -> str:
    """Die eine Kürzung für ausgehenden Text (Kommentar, Benachrichtigung, Lauf, Fehler; A760).

    Erst `schwaerzen` über den VOLLEN Text, dann höchstens `grenze` Zeichen, vom Anfang oder mit
    `ende` vom Ende. Andersherum bliebe ein Geheimnis, das über die Grenze reicht, halb sichtbar:
    Der Rest ist weder als bekannter Wert noch als Muster zu erkennen. Wer sonst schneidet, ist
    ein Befund des Architekturtests `tests/architektur/test_kuerzen_geschwaerzt.py`.

    `mitte` behält Anfang und Ende je zur Hälfte, dazwischen `LUECKE` (02 Z.261, Deployprotokoll:
    der Fehler steht meist am Ende).
    """
    if grenze < 0:
        raise ValueError(f"grenze ist negativ: {grenze}")
    if ende and mitte:
        raise ValueError("ende und mitte schließen sich aus")
    text = schwaerzen(text, bekannt=bekannt)
    if mitte and len(text) > grenze > len(LUECKE):
        rest = grenze - len(LUECKE)
        hinten = rest // 2
        return text[: rest - hinten] + LUECKE + text[len(text) - hinten :]
    if not ende:
        return text[:grenze]
    return text[-grenze:] if grenze else ""


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    """Prüfung 3: hinzugefügte Zeilen des Diffs und Commit-Nachrichten (08 Abschnitt 3)."""
    diff = lesen_diff(eingabe.diff)
    verstoesse: list[Treffer] = []
    ausnahmen: list[Treffer] = []
    for index, zeile in enumerate(diff.zeilen):
        if zeile.art != "+":
            continue
        gefunden = [replace(t, datei=zeile.datei, zeile=zeile.nummer) for t in finden(zeile.text)]
        if gefunden:
            ziel = ausnahmen if im_umfeld(diff.zeilen, index, {"geheimnisse"}) else verstoesse
            ziel.extend(gefunden)
    for nummer, nachricht in enumerate(eingabe.commit_nachrichten, start=1):
        verstoesse.extend(replace(t, datei=f"Commit-Nachricht {nummer}") for t in finden(nachricht))
    bestanden = not verstoesse
    return Pruefung(
        "geheimnisse",
        "muster",
        True,
        bestanden,
        0 if bestanden else 1,
        zusammenfassung(verstoesse, ausnahmen),
        tuple(verstoesse),
    )
