# SPDX-License-Identifier: EUPL-1.2
"""Eingabepaket aus Quellen zusammenstellen (docs/spec/05 §4).

Rein: bekommt nur Texte, keine Verbindung (01 §8). Die Rohdaten sind der Text je Quellenname.
Eine Quelle darf auch eine Folge von Stücken sein (etwa je Datei eines); nur solche Quellen kann
`ueberlauf = "teilen"` auf mehrere Teilpakete verteilen.
"""

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Protocol

from schwabencode_kern.definition import Definition, Frage, PaketQuelle, Projektlesung
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, nutzbar, schwaerzen
from schwabencode_kern.pruefungen.typen import Treffer

Rohdaten = Mapping[str, str | Sequence[str]]
_TRENNER = "\n\n"


class PaketFehler(ValueError):
    """Das Paket lässt sich nicht regelgerecht bauen (Blind-Verstoß, Budget zu klein, …)."""


@dataclass(frozen=True)
class Profil:
    """Die für das Paket nötigen Werte des Modellprofils."""

    eingabe_budget: int
    zeichen_je_token: float


@dataclass(frozen=True)
class QuellenText:
    name: str
    text: str
    gekuerzt: bool = False


@dataclass(frozen=True)
class Paket:
    quellen: tuple[QuellenText, ...]
    frage: str | None = None
    teil: int | None = None

    @property
    def gekuerzt(self) -> bool:
        return any(q.gekuerzt for q in self.quellen)

    def als_json(self) -> str:
        daten: dict[str, Any] = {
            "quellen": [
                {"name": q.name, "text": q.text, "gekuerzt": q.gekuerzt} for q in self.quellen
            ],
            "frage": self.frage,
            "teil": self.teil,
        }
        return json.dumps(daten, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @property
    def eingabe_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.als_json().encode("utf-8")).hexdigest()

    def als_markdown(self) -> str:
        """Die Nutzernachricht: je Quelle ein Abschnitt `## <Name>` in der Reihenfolge."""
        return _TRENNER.join(_abschnitt(q.name, q.text) for q in self.quellen)


def eingabe_kennwerte(eingabe: Any) -> tuple[str, bool]:
    """`eingabe_hash` und `gekuerzt` eines Laufs aus seiner gespeicherten `eingabe` (02,
    05 §4.7, A268): der Hash geht über die kanonische JSON-Form der GANZEN Liste der Pakete
    (sortierte Schlüssel wie `Paket.als_json`), nicht je Paket. Eine Eingabe, die keine Liste
    von Paketen ist (Deploy mit `{"commit": …}`, kein Paket), ergibt `("", False)`."""
    if not isinstance(eingabe, list) or not eingabe:
        return "", False
    kanonisch = json.dumps(eingabe, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    gekuerzt = any(
        bool(q.get("gekuerzt"))
        for p in eingabe
        if isinstance(p, dict)
        for q in p.get("quellen", ())
        if isinstance(q, dict)
    )
    return "sha256:" + hashlib.sha256(kanonisch.encode("utf-8")).hexdigest(), gekuerzt


def schaetzen(text: str, zeichen_je_token: float) -> int:
    """Geschätzte Tokenzahl: Zeichenzahl ÷ Zeichen je Token, aufgerundet."""
    return math.ceil(len(text) / zeichen_je_token)


def _abschnitt(name: str, text: str) -> str:
    return f"## {name}{_TRENNER}{text}"


def _kosten(abschnitte: Sequence[tuple[str, str]]) -> int:
    if not abschnitte:
        return 0
    zeichen = sum(len(_abschnitt(n, t)) for n, t in abschnitte)
    return zeichen + len(_TRENNER) * (len(abschnitte) - 1)


def _marke(gezeigt: int, gesamt: int) -> str:
    return f"\n[gekürzt: {gezeigt} von {gesamt} Zeichen gezeigt]"


def _kuerzen(text: str, grenze: int, gesamt: int | None = None) -> tuple[str, bool]:
    """Kürzt den schon geschwärzten Text (`_geschwaerzt`, A832) samt Vermerk auf höchstens
    `grenze` Zeichen; der Schnitt schwärzt selbst noch einmal (A821). Der Vermerk nennt `gesamt`,
    die Länge der Quelle vor dem Schwärzen, aber nie weniger, als der Text lang ist."""
    quelle = len(text) if gesamt is None else max(gesamt, len(text))
    if len(text) <= grenze:
        return text, False
    gezeigt = max(0, grenze - len(_marke(quelle, quelle)))
    while gezeigt > 0 and gezeigt + len(_marke(gezeigt, quelle)) > grenze:
        gezeigt -= 1
    if gezeigt + len(_marke(gezeigt, quelle)) > grenze:
        return "", True  # nicht einmal der Vermerk passt
    return kuerzen_geschwaerzt(text, gezeigt) + _marke(gezeigt, quelle), True


def _grenze_zeichen(d: Definition, profil: Profil, system: str) -> int:
    """05 §4.1: Budget minus die geschätzte Größe der ganzen Systemnachricht. Den Systemtext
    baut allein der Ausführer (`ausfuehrer._system`, Regel 3) und reicht ihn herein (A259)."""
    budget = d.budget.eingabe_token if d.budget and d.budget.eingabe_token > 0 else None
    token = budget if budget is not None else profil.eingabe_budget
    frei = token - schaetzen(system, profil.zeichen_je_token)
    return max(0, math.floor(frei * profil.zeichen_je_token))


UMGEBUNG_ZEILEN = 40
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def _relevante_zeilen(gruppe: Mapping[str, str]) -> dict[str, list[int]]:
    """Relevante Zeilen je Stück einer Gruppe (05 §3 „ausschnittweise“, A261): im Diff die
    geänderten Zeilen, im Dateiinhalt die Zeilen, die die Hunks der Gruppe im neuen Stand
    berühren. Ein Stück ohne solche Zeilen hat keinen Zeilenbezug."""
    datei_zeilen: list[int] = []
    ist_diff: set[str] = set()
    for name, text in gruppe.items():
        for treffer in _HUNK.finditer(text):
            ist_diff.add(name)
            beginn, anzahl = int(treffer.group(1)), int(treffer.group(2) or "1")
            datei_zeilen.extend(range(beginn, beginn + max(anzahl, 1)))
    ergebnis: dict[str, list[int]] = {}
    for name, text in gruppe.items():
        if name in ist_diff:
            ergebnis[name] = [
                i
                for i, zeile in enumerate(text.split("\n"), 1)
                if zeile.startswith(("+", "-")) and not zeile.startswith(("+++", "---"))
            ]
        else:
            ergebnis[name] = datei_zeilen
    return ergebnis


def ausschnitt(text: str, relevante: Sequence[int]) -> str:
    """Zeigt nur die Zeilen im Abstand von höchstens 40 um die relevanten Zeilen; jeder
    ausgelassene Bereich wird zu `[… Zeilen a–b ausgelassen …]` (05 §3). Ohne relevante Zeile im
    Text bleibt er unverändert."""
    zeilen = text.split("\n")
    zeigen: set[int] = set()
    for z in relevante:
        if 1 <= z <= len(zeilen):
            zeigen.update(range(max(1, z - UMGEBUNG_ZEILEN), z + UMGEBUNG_ZEILEN + 1))
    if not zeigen:
        return text
    aus: list[str] = []
    i = 1
    while i <= len(zeilen):
        if i in zeigen:
            aus.append(zeilen[i - 1])
            i += 1
            continue
        j = i
        while j < len(zeilen) and j + 1 not in zeigen:
            j += 1
        aus.append(f"[… Zeilen {i}–{j} ausgelassen …]")
        i = j + 1
    return "\n".join(aus)


def _geschwaerzt(
    rohdaten: Rohdaten, quellen: Sequence[PaketQuelle], bekannt: Iterable[str]
) -> tuple[dict[str, str | list[str]], dict[str, list[int]]]:
    """Die eine Schwärzung des Pakets (01 §8, A832): Jede Quelle der Liste wird vor Budget und
    Kürzung geschwärzt, gleich wie lang, mit `bekannt` und den Mustern; eine Folge Stück für
    Stück, so reicht ein Schlüsselkopf ohne Ende nur bis zum Ende seines Stücks. NUL fällt
    vorher weg; beim Speichern fiele es erst danach und fügte einen Wert wieder zusammen.
    Zurück kommen die geschwärzten Rohdaten und je Stück die Länge vor dem Schwärzen."""
    werte = nutzbar(bekannt)  # ab geheimnisse.BEKANNT_MIN Zeichen (A832, A841)
    roh: dict[str, str | list[str]] = {}
    laengen: dict[str, list[int]] = {}
    for q in quellen:
        if q.quelle not in rohdaten:
            continue
        wert = rohdaten[q.quelle]
        stuecke = [wert] if isinstance(wert, str) else list(wert)
        stuecke = [s.replace("\x00", "") for s in stuecke]
        laengen[q.quelle] = [len(s) for s in stuecke]
        geschwaerzt = [schwaerzen(s, bekannt=werte) for s in stuecke]
        roh[q.quelle] = geschwaerzt[0] if isinstance(wert, str) else geschwaerzt
    return roh, laengen


def _quellenliste(d: Definition, frage: Frage | None) -> list[PaketQuelle]:
    if frage is not None and frage.quellen:
        return list(frage.quellen)
    return list(d.paket)


def _text(rohdaten: Rohdaten, q: PaketQuelle) -> str | Sequence[str]:
    if q.quelle not in rohdaten:
        if q.pflicht:
            raise PaketFehler(f"Pflichtquelle {q.quelle!r} fehlt in den Rohdaten")
        return ""
    return rohdaten[q.quelle]


def _deckeln(text: str, q: PaketQuelle, profil: Profil, gesamt: int | None) -> tuple[str, bool]:
    if q.max_token is None:
        return text, False
    return _kuerzen(text, math.floor(q.max_token * profil.zeichen_je_token), gesamt)


def _vorher(laengen: Mapping[str, Sequence[int]], name: str, i: int | None = None) -> int | None:
    """Die Länge vor dem Schwärzen (`_geschwaerzt`) für den Vermerk: die des Stücks `i`, ohne `i`
    die der ganzen Quelle, eine Folge mit Trennern zusammengefügt. Fehlt sie, gilt der Text."""
    stuecke = laengen.get(name)
    if not stuecke:
        return None
    if i is None:
        return sum(stuecke) + len(_TRENNER) * (len(stuecke) - 1)
    return stuecke[i] if i < len(stuecke) else None


def _einpassen(
    eintraege: list[QuellenText],
    pflicht: set[str],
    grenze: int,
    laengen: Mapping[str, Sequence[int]],
) -> list[QuellenText]:
    """Nicht-Pflichtquellen von hinten weglassen, dann Pflichtquellen am Ende kürzen (05 §4.4).
    Ein schon gekürzter Eintrag nennt im Vermerk die Länge seines Texts, sonst die der Quelle."""

    def gesamt(e: QuellenText) -> int | None:
        return None if e.gekuerzt else _vorher(laengen, e.name)

    def kosten(e: list[QuellenText]) -> int:
        return _kosten([(x.name, x.text) for x in e])

    eintraege = list(eintraege)
    while kosten(eintraege) > grenze:
        hinten = [i for i in range(len(eintraege) - 1, -1, -1) if eintraege[i].name not in pflicht]
        if not hinten:
            break
        i = hinten[0]
        e = eintraege[i]
        # 05 §4.2: jede Quelle bekommt höchstens den Rest des Budgets, also erst kürzen
        text, _ = _kuerzen(e.text, max(0, len(e.text) - (kosten(eintraege) - grenze)), gesamt(e))
        if text and text != e.text:
            eintraege[i] = QuellenText(e.name, text, True)
            if kosten(eintraege) <= grenze:
                break
        del eintraege[i]
    for i in range(len(eintraege) - 1, -1, -1):
        zu_viel = kosten(eintraege) - grenze
        if zu_viel <= 0:
            break
        e = eintraege[i]
        text, _ = _kuerzen(e.text, max(0, len(e.text) - zu_viel), gesamt(e))
        eintraege[i] = QuellenText(e.name, text, True)
    if kosten(eintraege) > grenze:
        raise PaketFehler("Budget zu klein für die Pflichtquellen")
    return eintraege


def _pruefen_blind(d: Definition, namen: Sequence[str]) -> None:
    verboten = sorted(set(namen) & set(d.blind))
    if verboten:
        raise PaketFehler(f"blinde Quelle im Paket: {', '.join(verboten)}")


def _teilen(
    quellen: list[PaketQuelle],
    rohdaten: Rohdaten,
    profil: Profil,
    grenze: int,
    laengen: Mapping[str, Sequence[int]],
) -> list[list[QuellenText]]:
    """Verteilt die Stücke der Folgen-Quellen gruppenweise auf Teilpakete (05 §4.5). Gruppe i
    sind die i-ten Stücke aller Folgen-Quellen, etwa Diff und Dateiinhalt einer Datei (A260);
    eine Gruppe wird nie auf zwei Teile verteilt. Feste Quellen (ein Text) stehen in jedem
    Teilpaket, Pflichtquellen auch dann, wenn ihnen dort kein Stück zufällt."""
    fest: dict[str, QuellenText] = {}
    folgen: dict[str, list[str]] = {}
    for q in quellen:
        roh = _text(rohdaten, q)
        if isinstance(roh, str):
            text, gekuerzt = _deckeln(roh, q, profil, _vorher(laengen, q.quelle))
            if text or q.pflicht:
                fest[q.quelle] = QuellenText(q.quelle, text, gekuerzt)
        else:
            folgen[q.quelle] = list(roh)
    pflicht = {q.quelle for q in quellen if q.pflicht}
    eingepasst = _einpassen(list(fest.values()), pflicht, grenze, laengen)
    fest = {e.name: e for e in eingepasst}
    teile: list[list[QuellenText]] = []
    aktuell: dict[str, list[str]] = {}
    gekuerzt_in: set[str] = set()

    def zeilen(zusammen: dict[str, list[str]], gekuerzt: set[str]) -> list[QuellenText]:
        """Die Quellen in Rangfolge: feste, und Folgen, die Stücke haben oder Pflicht sind."""
        aus: list[QuellenText] = []
        for q in quellen:
            if q.quelle in fest:
                aus.append(fest[q.quelle])
            elif q.quelle in folgen and (q.quelle in zusammen or q.quelle in pflicht):
                text = _TRENNER.join(zusammen.get(q.quelle, []))
                aus.append(QuellenText(q.quelle, text, q.quelle in gekuerzt))
        return aus

    def kosten(zusammen: dict[str, list[str]]) -> int:
        return _kosten([(x.name, x.text) for x in zeilen(zusammen, set())])

    def abschluss(erzwingen: bool = False) -> None:
        nonlocal aktuell, gekuerzt_in
        if aktuell or erzwingen:
            teil = zeilen(aktuell, gekuerzt_in)
            if _kosten([(x.name, x.text) for x in teil]) > grenze:
                raise PaketFehler("Budget zu klein für die Pflichtquellen")
            teile.append(teil)
        aktuell, gekuerzt_in = {}, set()

    laenge = max((len(s) for s in folgen.values()), default=0)
    for i in range(laenge):
        gruppe = {n: s[i] for n, s in folgen.items() if i < len(s)}
        mit = {**aktuell, **{n: [*aktuell.get(n, []), s] for n, s in gruppe.items()}}
        if kosten(mit) <= grenze:
            aktuell = mit
            continue
        abschluss()
        allein, gekuerzte_namen = _gruppe_einpassen(
            gruppe,
            lambda g: kosten({n: [s] for n, s in g.items()}),
            grenze,
            {n: [v] for n in gruppe if (v := _vorher(laengen, n, i)) is not None},
        )
        aktuell, gekuerzt_in = {n: [s] for n, s in allein.items()}, gekuerzte_namen
    abschluss(erzwingen=not teile)
    return teile


def _gruppe_einpassen(
    gruppe: dict[str, str],
    kosten: Callable[[dict[str, str]], int],
    grenze: int,
    laengen: Mapping[str, Sequence[int]],
) -> tuple[dict[str, str], set[str]]:
    """Eine Gruppe, die allein nicht passt: erst je Stück der Ausschnitt um die relevanten
    Zeilen (05 §4.5), dann, wenn es noch nicht reicht, von hinten am Ende kürzen (A261)."""
    stuecke = dict(gruppe)
    gekuerzt: set[str] = set()
    relevant = _relevante_zeilen(gruppe)
    for name in stuecke:
        if kosten(stuecke) <= grenze:
            break
        kurz = ausschnitt(stuecke[name], relevant[name])
        if kurz != stuecke[name]:
            stuecke[name] = kurz
            gekuerzt.add(name)
    for name in reversed(list(stuecke)):
        zu_viel = kosten(stuecke) - grenze
        if zu_viel <= 0:
            break
        gesamt = None if name in gekuerzt else _vorher(laengen, name, 0)
        stuecke[name], _ = _kuerzen(stuecke[name], max(0, len(stuecke[name]) - zu_viel), gesamt)
        gekuerzt.add(name)
    if kosten(stuecke) > grenze:
        raise PaketFehler("Budget zu klein für eine einzelne Gruppe")
    return stuecke, gekuerzt


def zusammenstellen(
    d: Definition,
    profil: Profil,
    rohdaten: Rohdaten,
    frage: Frage | None = None,
    system: str = "",
    *,
    bekannt: Iterable[str] = (),
) -> list[Paket]:
    """Baut das Eingabepaket nach 05 §4. Bei `ueberlauf = "teilen"` können es mehrere Teilpakete
    sein, sonst genau eines. Jedes passt ins Budget, enthält alle Pflichtquellen und keine
    blinde Quelle. `system` ist die fertige Systemnachricht des Ausführers; ihre geschätzte
    Größe geht vom Budget ab (05 §4.1). Jede Quelle wird vorher geschwärzt, mit den Geheimwerten
    aus `bekannt` und, auch ohne sie, nach den Mustern (01 §8, A832)."""
    if isinstance(bekannt, str):  # ein nackter Wert würde Zeichen für Zeichen geschwärzt
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    quellen = _quellenliste(d, frage)
    rohdaten, laengen = _geschwaerzt(rohdaten, quellen, bekannt)
    grenze = _grenze_zeichen(d, profil, system)
    pflicht = {q.quelle for q in quellen if q.pflicht}
    kennung = frage.kennung if frage else None
    if d.ueberlauf == "teilen":
        teile = _teilen(quellen, rohdaten, profil, grenze, laengen)
    else:
        eintraege: list[QuellenText] = []
        for q in quellen:
            roh = _text(rohdaten, q)
            text = roh if isinstance(roh, str) else _TRENNER.join(roh)
            text, gekuerzt = _deckeln(text, q, profil, _vorher(laengen, q.quelle))
            if text or q.pflicht:
                eintraege.append(QuellenText(q.quelle, text, gekuerzt))
        teile = [_einpassen(eintraege, pflicht, grenze, laengen)]
    pakete = [
        Paket(tuple(t), kennung, i if len(teile) > 1 else None) for i, t in enumerate(teile, 1)
    ]
    for p in pakete:
        _pruefen_blind(d, [q.name for q in p.quellen])
    return pakete


# --- Quellen aus Rohdaten (05 Z.135: „Jede Quelle ist eine reine Funktion im Kern“, A588) ------
# Die Brücke besorgt Dateien, Suchtreffer und Commits aus dem Spiegel und macht hier Text daraus.

MAX_BEGRIFFE = 12  # wie `messung.messen.MAX_NAMEN`


def datei_text(pfad: str, text: str) -> str:
    """Eine Datei für `dateien_aus_plan`: Kopfzeile mit Pfad, Zeilen nummeriert."""
    zeilen = text.splitlines()
    return f"### {pfad}\n" + "\n".join(f"{nr:>5}| {z}" for nr, z in enumerate(zeilen, 1))


MAX_NAMEN = 12  # Suchbegriffe für die Quelle `konsumenten` aus einem Diff
_NAME = re.compile(r"\b(?:def|class|function|interface|trait)\s+&?([A-Za-z_][A-Za-z0-9_]*)")
_HUNKNAME = re.compile(r"^@@ [^@]* @@.*?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
DATEIKOPF = re.compile(r"^\+\+\+ b/(.+)$", re.M)


def namen_aus_diff(diff: str) -> list[str]:
    """Die Suchbegriffe für `konsumenten` aus einem Diff (audit, diff-review, M0 11 §5): Namen
    aus den Hunk-Köpfen, definierte Namen in geänderten Zeilen und die Dateistämme. Jeder Name
    geschwärzt; die Liste schneidet keinen Namen (A821)."""
    namen: list[str] = []
    for zeile in diff.splitlines():
        if zeile.startswith("@@") and (m := _HUNKNAME.match(zeile)):
            namen.append(m[1])
        elif zeile[:1] in "+-" and not zeile.startswith(("+++", "---")):
            namen += _NAME.findall(zeile)
    namen += [PurePosixPath(p).stem for p in DATEIKOPF.findall(diff)]
    return [schwaerzen(n) for n in dict.fromkeys(n for n in namen if len(n) >= 3)][:MAX_NAMEN]


def werkzeug_treffer_text(treffer: Iterable[Treffer]) -> list[str]:
    """Die Quelle `werkzeug_treffer` des Audits (05 §10.10): ein Eintrag je Kandidat, ohne
    Kandidaten der Satz „keine Kandidaten“ (die Quelle ist Pflicht)."""
    zeilen = [f"{t.datei}:{t.zeile}: {t.text.strip()} ({t.regel})" for t in treffer]
    return zeilen or ["keine Kandidaten"]


def treffer_text(treffer: Iterable[Treffer]) -> list[str]:
    """`datei:zeile: text` je Suchtreffer, ohne Dubletten (`treffer_suche`, `konsumenten`)."""
    return list(dict.fromkeys(f"{t.datei}:{t.zeile}: {t.text.strip()}" for t in treffer))


_TREFFERTEXT_ZEILE = re.compile(r"(?P<datei>.*?):\d+: ")


def treffer_dateien(zeilen: str | Sequence[str]) -> frozenset[str]:
    """Die Dateien aus Zeilen von `treffer_text` (die Umkehrung, A773). Nicht gierig (E1): Die Datei
    endet am ersten `:<zahl>: `. Ein `str` wird zeilenweise gelesen (E13).
    Zeilen ohne diese Form zählen nicht."""
    liste = zeilen.splitlines() if isinstance(zeilen, str) else zeilen
    gefunden = (_TREFFERTEXT_ZEILE.match(z) for z in liste)
    return frozenset(m["datei"] for m in gefunden if m)


class _Commit(Protocol):
    @property
    def sha(self) -> str: ...
    @property
    def datum(self) -> str: ...
    @property
    def betreff(self) -> str: ...


def commits_text(commits: Iterable[_Commit]) -> str:
    """`letzte_commits` (05 Z.160): eine Zeile `hash datum betreff` je Commit."""
    return "\n".join(f"{c.sha} {c.datum} {c.betreff}" for c in commits)


def projektbeschreibung_text(lesung: Projektlesung | None) -> str:
    """`projektbeschreibung` (05 Z.141): `[projekt].beschreibung` und die Namen der Befehle.
    Ohne lesbare `projekt.toml` leer (A586)."""
    if lesung is None or lesung.projekt is None:
        return ""
    p = lesung.projekt
    return f"{p.beschreibung}\n\nBefehle: {', '.join(p.befehle)}"


# Jedes Paar Zeichen, auch ein zu kurzes oder zu langes: sonst paarte die Suche das schließende
# Zeichen des einen mit dem öffnenden des nächsten (`"abc" und "…"` ergäbe ` und `).
_IN_ZEICHEN = re.compile(r"`([^`\n]*)`|\"([^\"\n]*)\"|„([^“\n]*)“")
_BEGRIFF = re.compile(
    r"(?P<aufruf>\w+(?:\.\w+)*)\("  # Bezeichner vor `(`, auch mit Punkt (`modul.laden(`)
    r"|(?P<pfad>[\w./-]+\.\w{1,6})(?![\w(])"  # Dateipfad mit Endung
    r"|(?P<name>\w*_\w+|[A-Za-z]*[a-z][A-Z]\w*)"  # mit `_` oder Binnenmajuskel
)
_ABKUERZUNG = re.compile(r"(?:\w\.)+\w")  # `z.B`, `e.g`, `d.h`: kein Pfad


def begriffe_aus_text(text: str, hoechstens: int = MAX_BEGRIFFE) -> tuple[str, ...]:
    """Suchbegriffe aus einem Fehlerbericht für `f-sammeln` (05 Z.499, A586): Text in Backticks
    oder Anführungszeichen (4–80 Zeichen), Dateipfade, Bezeichner vor `(` sowie Bezeichner mit
    `_` oder Binnenmajuskel (mindestens 3 Zeichen), in der Reihenfolge des Auftretens, ohne
    Dubletten. Was in Zeichen steht, gilt nur als Ganzes."""
    funde: list[tuple[int, str]] = []
    spannen: list[tuple[int, int]] = []
    for m in _IN_ZEICHEN.finditer(text):
        innen = next(g for g in m.groups() if g is not None)
        if 4 <= len(innen) <= 80:
            funde.append((m.start(), innen))
            spannen.append(m.span())
    for m in _BEGRIFF.finditer(text):
        if any(a <= m.start() < b for a, b in spannen):
            continue
        wert = m["pfad"] or m["aufruf"] or m["name"]
        if len(wert) >= 3 and not _ABKUERZUNG.fullmatch(wert):
            funde.append((m.start(), wert))
    begriffe = dict.fromkeys(w for _, w in sorted(funde, key=lambda f: f[0]))
    return tuple(begriffe)[:hoechstens]


@dataclass(frozen=True)
class Spiegelbedarf:
    """Was die Brücke für einen Lauf im Spiegel holen muss: Dateien für `dateien_aus_plan` und
    Namen, nach denen sie für `konsumenten` bzw. `treffer_suche` sucht (plan-b4c-p23 §4.1)."""

    dateien: tuple[str, ...]
    namen: tuple[str, ...]


def _json(planung: Rohdaten, schluessel: str) -> Mapping[str, Any]:
    """Eine Ausgabe aus `Dienst.rohdaten_planung` (JSON); ein übersprungener Vorgänger
    (`(übersprungen: …)`, A597) oder ein fehlender gilt als leer (A587)."""
    wert = planung.get(schluessel)
    if not isinstance(wert, str):
        return {}
    try:
        daten = json.loads(wert)
    except ValueError:
        return {}
    return daten if isinstance(daten, dict) else {}


def _stamm(pfad: str) -> str:
    return PurePosixPath(pfad).stem


def spiegelbedarf(kennung: str, plan: Mapping[str, Any] | None, planung: Rohdaten) -> Spiegelbedarf:
    """Dateien und Namen je Schritt (plan-b4c-p23 §4.1, A587). `plan` ist der Plan der Aufgabe
    (`plan_entwurf`, sonst `plan`), `planung` die Rohdaten aus `Dienst.rohdaten_planung`."""
    dateien: list[str] = []
    namen: list[str] = []
    if kennung == "planentwurf":
        dateien = [str(t.get("datei", "")) for t in _json(planung, "erkundung").get("treffer", ())]
    elif kennung in ("plan-review", "plankorrektur"):
        dateien = [str(p) for s in (plan or {}).get("schritte", ()) for p in s.get("dateien", ())]
        if kennung == "plan-review":
            namen = [_stamm(p) for p in dateien]
    elif kennung == "f-sammeln":
        fehlerbericht = planung.get("fehlerbericht", "")
        namen = list(begriffe_aus_text(fehlerbericht if isinstance(fehlerbericht, str) else ""))
    elif kennung == "f-ursache":
        stellen = _json(planung, "sammlung").get("betroffene_stellen", ())
        dateien = [str(s.get("datei", "")) for s in stellen]
    elif kennung == "f-wege":
        wo = _json(planung, "ursache").get("wo") or {}
        dateien = [str(wo.get("datei", ""))]
        namen = [_stamm(p) for p in dateien if p]
    elif kennung == "f-validieren":
        wege = _json(planung, "wege").get("wege", ())
        dateien = [str(p) for w in wege for p in w.get("dateien", ())]
        namen = [*dateien, *(_stamm(p) for p in dateien)]
    return Spiegelbedarf(
        tuple(dict.fromkeys(p for p in dateien if p)), tuple(dict.fromkeys(n for n in namen if n))
    )
