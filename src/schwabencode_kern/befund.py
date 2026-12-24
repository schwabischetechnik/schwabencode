# SPDX-License-Identifier: EUPL-1.2
"""Befund: Datentyp, Fingerabdruck, Zusammenführen, Belegprüfung (docs/spec/05 Abschnitte 6, 7).

Alles hier ist rein. Der Zugriff auf Dateien kommt als Argument (`Dateizugriff`).
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any, Protocol

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen

PLAN_ARTEN: tuple[str, ...] = (
    "falsche_behauptung",
    "fehlender_konsument",
    "fehlendes_kriterium",
    "nicht_pruefbar",
    "luecke_fehlerfall",
    "beispielwert_in_logik",
    "umgehung",
    "sonstiges",
)

CODE_ARTEN: tuple[str, ...] = (
    "logikfehler",
    "randfall",
    "fehlende_pruefung",
    "fehlerbehandlung",
    "fehlender_test",
    "abgeschwaechter_test",
    "toter_code",
    "doppelung",
    "ineffizienz",
    "injektion",
    "fehlende_berechtigung",
    "geheimnis",
    "datenverlust",
    "schema_abweichung",
    "fehlender_index",
    "beispielwert_in_logik",
    "slop",
    "umgehung",
    "sonstiges",
)

PRUEFARTEN = (
    "datei_vorhanden",
    "datei_fehlt",
    "muster_vorhanden",
    "muster_fehlt",
    "anzahl_treffer",
)
MAX_TREFFER = 20


class Schwere(StrEnum):
    KRITISCH = "kritisch"
    WARNUNG = "warnung"


class Status(StrEnum):
    """Status eines Befunds: die sieben Werte aus 02 Z.212. `vermutet`, `belegt` und `widerlegt`
    setzt die Belegprüfung, `gewollt`, `unentschieden`, `behoben` und `angenommen` die
    Entscheidung je Befund. Nur `belegt` sperrt (05 Abschnitt 7)."""

    BELEGT = "belegt"
    WIDERLEGT = "widerlegt"
    VERMUTET = "vermutet"
    GEWOLLT = "gewollt"
    UNENTSCHIEDEN = "unentschieden"
    BEHOBEN = "behoben"
    ANGENOMMEN = "angenommen"

    @property
    def sperrt(self) -> bool:
        return self is Status.BELEGT


class Wahl(StrEnum):
    """Die Entscheidung je Befund (03 Z.173) und der Status, den sie setzt (02 Z.212)."""

    BEHEBEN = "beheben"
    GEWOLLT = "gewollt"
    ANNEHMEN = "annehmen"

    @property
    def status(self) -> Status:
        return {
            Wahl.BEHEBEN: Status.BELEGT,
            Wahl.GEWOLLT: Status.GEWOLLT,
            Wahl.ANNEHMEN: Status.ANGENOMMEN,
        }[self]


@dataclass(frozen=True)
class Pruefung:
    art: str
    pfad: str
    muster: str
    erwartet: int | None


@dataclass(frozen=True)
class Befund:
    art: str
    schwere: Schwere
    datei: str | None
    zeile: int | None
    titel: str
    stelle: str
    folge: str
    vorschlag: str
    pruefung: Pruefung | None


@dataclass(frozen=True)
class Gemeldet:
    """Ein Befund, wie ihn ein Lauf gemeldet hat."""

    befund: Befund
    lauf: str


@dataclass(frozen=True)
class Zusammengefuehrt:
    befund: Befund
    fingerabdruck: str
    lauf: str
    weitere_laeufe: tuple[str, ...]

    @property
    def mehrfach(self) -> bool:
        """Aus mindestens zwei Läufen gemeldet."""
        return bool(self.weitere_laeufe)


@dataclass(frozen=True)
class BefundSatz:
    """Der gespeicherte Befund (02 Z.192–214). Inhalt (`art` bis `vorschlag`, dazu der Prüfvorschlag
    der KI) steht im eingebetteten `befund`. `status_grund` und `entschieden_von` sind Text, leer
    erlaubt (02 Z.213–214); die Pflicht des Grunds bei `gewollt` und `angenommen` folgt am
    Ereignis (A4j-2a2)."""

    aufgabe: int
    lauf: int  # der Lauf, der ihn zuerst gemeldet hat
    weitere_laeufe: tuple[int, ...]
    fingerabdruck: str
    runde: int
    quelle: str  # Schrittkennung des ersten Melders
    befund: Befund
    beleg: dict[str, Any] | None = None  # Feld ja, Befüllen in B4 (Plan, ANNAHME v:110)
    status: Status = Status.VERMUTET
    status_grund: str = ""
    entschieden_von: str = ""

    @property
    def offen(self) -> bool:
        """Offener Fall (03 Z.173): `unentschieden`, oder `vermutet` mit Schwere `kritisch`."""
        kritisch = self.status is Status.VERMUTET and self.befund.schwere is Schwere.KRITISCH
        return self.status is Status.UNENTSCHIEDEN or kritisch

    @property
    def mehrfach(self) -> bool:
        """Aus mindestens zwei Läufen gemeldet (05 Z.224)."""
        return bool(self.weitere_laeufe)


def _anker(stelle: str) -> str:
    for zeile in stelle.splitlines():
        if zeile.strip():
            return " ".join(zeile.split())
    return ""


def fingerabdruck(b: Befund, gruppe: str) -> str:
    """Erste 16 Hex-Zeichen von SHA-256 über `gruppe|datei|anker|art` (05 Abschnitt 6)."""
    roh = f"{gruppe}|{b.datei or ''}|{_anker(b.stelle)}|{b.art}"
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()[:16]


def zusammenfuehren(eintraege: list[Gemeldet], gruppe: str) -> list[Zusammengefuehrt]:
    """Gleicher Fingerabdruck wird ein Datensatz, die höhere Schwere gewinnt (bei Gleichstand der
    erste). Die Reihenfolge folgt dem ersten Auftreten. `lauf` ist der Lauf des ersten Melders."""
    gruppen: dict[str, list[Gemeldet]] = {}
    for e in eintraege:
        gruppen.setdefault(fingerabdruck(e.befund, gruppe), []).append(e)
    ergebnis = []
    for abdruck, gleiche in gruppen.items():
        sieger = gleiche[0]
        for e in gleiche[1:]:
            if (
                e.befund.schwere is Schwere.KRITISCH
                and sieger.befund.schwere is not Schwere.KRITISCH
            ):
                sieger = e
        erster = gleiche[0].lauf
        weitere = tuple(dict.fromkeys(e.lauf for e in gleiche if e.lauf != erster))
        ergebnis.append(Zusammengefuehrt(sieger.befund, abdruck, erster, weitere))
    return ergebnis


# ----------------------------------------------------------------------------- Belegprüfung


class Dateizugriff(Protocol):
    """Lesezugriff auf den geprüften Stand (Hauptzweig oder Arbeitszweig)."""

    def finde(self, muster: str) -> list[str]:
        """Pfade, die auf Pfad oder Glob passen, sortiert."""
        ...

    def lies(self, pfad: str) -> str | None:
        """Inhalt der Datei, `None` wenn sie nicht lesbar ist."""
        ...


@dataclass(frozen=True)
class Pruefergebnis:
    ergebnis: str  # trifft_zu | trifft_nicht_zu | nicht_ausfuehrbar
    treffer: tuple[str, ...] = ()
    anzahl: int = 0


_NICHT = Pruefergebnis("nicht_ausfuehrbar")


def _pfad_ok(pfad: str) -> bool:
    """Relativ zur Repo-Wurzel, ohne `..`, und nicht die Wurzel selbst (`.`, `./`; A574)."""
    return (
        bool(pfad)
        and not pfad.startswith("/")
        and ".." not in pfad.split("/")
        and PurePosixPath(pfad).parts != ()
    )


def pruefung_ausfuehren(
    p: Pruefung, dateien: Dateizugriff, bekannt: Sequence[str] = ()
) -> Pruefergebnis:
    """Führt eine Programmprüfung aus. Die Aussage ist „trifft zu, wenn …“ (05 Abschnitt 7).
    Treffer sind nach Mustern und mit den bekannten Werten `bekannt` geschwärzt."""
    if p.art not in PRUEFARTEN or not _pfad_ok(p.pfad):
        return _NICHT
    gefunden = dateien.finde(p.pfad)
    if p.art in ("datei_vorhanden", "datei_fehlt"):
        vorhanden = bool(gefunden)
        trifft = vorhanden if p.art == "datei_vorhanden" else not vorhanden
        return Pruefergebnis(
            "trifft_zu" if trifft else "trifft_nicht_zu",
            # Jedes Element geschwärzt; die Liste schneidet kein Element (A821).
            tuple(schwaerzen(g, bekannt=bekannt) for g in gefunden[:MAX_TREFFER]),
            len(gefunden),
        )
    if not p.muster or (p.art == "anzahl_treffer" and p.erwartet is None) or not gefunden:
        return _NICHT
    zeilen: list[str] = []
    for pfad in gefunden:
        inhalt = dateien.lies(pfad)
        if inhalt is None:
            return _NICHT
        zeilen += [  # jede Trefferzeile ganz und geschwärzt (A821)
            schwaerzen(f"{pfad}:{nr}: {text}", bekannt=bekannt)
            for nr, text in enumerate(inhalt.splitlines(), start=1)
            if p.muster in text
        ]
    if p.art == "muster_vorhanden":
        trifft = bool(zeilen)
    elif p.art == "muster_fehlt":
        trifft = not zeilen
    else:
        trifft = len(zeilen) == p.erwartet
    return Pruefergebnis(
        "trifft_zu" if trifft else "trifft_nicht_zu", tuple(zeilen[:MAX_TREFFER]), len(zeilen)
    )


def status_aus(ergebnis: str | None) -> Status:
    """`trifft_zu` belegt, `trifft_nicht_zu` widerlegt, sonst bleibt der Befund vermutet."""
    if ergebnis == "trifft_zu":
        return Status.BELEGT
    if ergebnis == "trifft_nicht_zu":
        return Status.WIDERLEGT
    return Status.VERMUTET


def aus_behauptung(
    text: str, p: Pruefung | None, ergebnis: str, abschnitt: str
) -> tuple[Befund, Status] | None:
    """Befund zu einer Planbehauptung. Eine stimmende Behauptung ergibt keinen Befund.

    `abschnitt` ist der Planabschnitt der Behauptung; er steht als `datei` am Befund und geht
    so in den Fingerabdruck ein (Kernplan A4p-3, iv-a:61, A264). `p` ist `None`, wenn die
    Behauptung keine lesbare Prüfung trägt (A575)."""
    if ergebnis == "trifft_zu":
        return None
    if ergebnis == "trifft_nicht_zu":
        art, status = "falsche_behauptung", Status.BELEGT
        folge = "Die Programmprüfung widerlegt die Behauptung."
    else:
        art, status = "nicht_pruefbar", Status.VERMUTET
        folge = "Das Programm kann die Behauptung nicht prüfen."
    b = Befund(
        art=art,
        schwere=Schwere.WARNUNG,
        datei=abschnitt,
        zeile=None,
        titel=kuerzen_geschwaerzt(text, 120),
        stelle=text,
        folge=folge,
        vorschlag="Behauptung berichtigen oder mit einer ausführbaren Prüfung belegen.",
        pruefung=p,
    )
    return b, status


ABSCHNITT_BEHAUPTUNGEN = "behauptungen"  # A571: Planfeld, keine Nummer (Fingerabdruck stabil)


def pruefung_aus_roh(roh: object) -> Pruefung | None:
    """Prüfung aus einer `pruefung` des Plans, so gelesen wie in der Messung (A570, A575).

    Ganzzahlige float-Werte für `erwartet` (2.0 besteht jsonschema als `integer`) gelten als int.
    Was das Schema nicht durchlässt (bool, 2.5, Text), wird `None`. Kein Objekt, oder `art` bzw.
    `pfad` kein Text: `None` (A575)."""
    if not isinstance(roh, dict):
        return None
    if not isinstance(roh.get("art"), str) or not isinstance(roh.get("pfad"), str):
        return None
    erwartet = roh.get("erwartet")
    if isinstance(erwartet, float) and erwartet.is_integer():
        erwartet = int(erwartet)
    elif isinstance(erwartet, bool) or not isinstance(erwartet, int):
        erwartet = None
    return Pruefung(
        str(roh.get("art", "")),
        str(roh.get("pfad", "")),
        str(roh.get("muster") or ""),
        erwartet,
    )


@dataclass(frozen=True)
class Behauptungspruefung:
    """Eine Planbehauptung samt Ergebnis ihrer Programmprüfung (05 §7)."""

    text: str
    roh: Any  # die `pruefung` des Plans, wie sie dasteht (für die Quelle)
    pruefung: Pruefung | None
    ergebnis: Pruefergebnis


def behauptungen_pruefen(
    plan: Mapping[str, Any], dateien: Dateizugriff
) -> tuple[Behauptungspruefung, ...]:
    """Prüft alle `behauptungen` des Plans in ihrer Reihenfolge (05 §10.4, Vorarbeit)."""
    ergebnisse = []
    liste = plan.get("behauptungen")
    for b in liste if isinstance(liste, list | tuple) else ():
        if not isinstance(b, Mapping):  # schemawidrig: nicht prüfbar statt Abbruch (A575)
            ergebnisse.append(Behauptungspruefung(str(b), None, None, _NICHT))
            continue
        roh = b.get("pruefung")
        p = pruefung_aus_roh(roh)
        erg = pruefung_ausfuehren(p, dateien) if p is not None else _NICHT
        ergebnisse.append(Behauptungspruefung(str(b.get("text", "")), roh, p, erg))
    return tuple(ergebnisse)


def behauptungen_text(geprueft: Sequence[Behauptungspruefung]) -> str:
    """Die Quelle `behauptungen_pruefung` (05 §3): JSON-Liste `{text, pruefung, ergebnis,
    treffer}`, byteweise wie in der Messung M0 (A570)."""
    daten = [
        {
            "text": g.text,
            "pruefung": g.roh,
            "ergebnis": g.ergebnis.ergebnis,
            "treffer": list(g.ergebnis.treffer),
        }
        for g in geprueft
    ]
    return json.dumps(daten, ensure_ascii=False, indent=2)


@dataclass(frozen=True)
class Belegt:
    """Ein Befund nach der Belegprüfung: Status und Inhalt für `BefundSatz.beleg` (02 Z.210)."""

    befund: Befund
    status: Status
    beleg: dict[str, Any] | None


_AUSSAGE_BEHAUPTUNG = "behauptung"
_AUSSAGE_BEFUND = "befund"


def beleg_als_dict(e: Pruefergebnis, aussage: str) -> dict[str, Any]:
    """`aussage` sagt, wie die Prüfung zu lesen ist: `befund` („trifft zu, wenn …“) oder
    `behauptung` („stimmt, wenn …“, A572)."""
    return {
        "aussage": aussage,
        "ergebnis": e.ergebnis,
        "anzahl": e.anzahl,
        "treffer": list(e.treffer),
    }


def ist_behauptungsbefund(beleg: Mapping[str, Any] | None) -> bool:
    """Ob der Beleg aus der Vorarbeit stammt. Solche Befunde nie mit `belegen` prüfen (A572)."""
    return beleg is not None and beleg.get("aussage") == _AUSSAGE_BEHAUPTUNG


def befunde_aus_behauptungen(geprueft: Sequence[Behauptungspruefung]) -> tuple[Belegt, ...]:
    """Je nicht stimmender Behauptung ein Befund: `falsche_behauptung` belegt, `nicht_pruefbar`
    vermutet (05 §7, §10.4)."""
    ergebnis = []
    for g in geprueft:
        aus = aus_behauptung(g.text, g.pruefung, g.ergebnis.ergebnis, ABSCHNITT_BEHAUPTUNGEN)
        if aus is not None:
            b, status = aus
            ergebnis.append(Belegt(b, status, beleg_als_dict(g.ergebnis, _AUSSAGE_BEHAUPTUNG)))
    return tuple(ergebnis)


def belegen(b: Befund, dateien: Dateizugriff, bekannt: Sequence[str] = ()) -> Belegt:
    """Belegprüfung eines gemeldeten Befunds (05 §7). Ohne Prüfung `vermutet` ohne Beleg (A573).
    Nicht für Befunde aus der Vorarbeit (`ist_behauptungsbefund`, A572)."""
    if b.pruefung is None:
        return Belegt(b, Status.VERMUTET, None)
    e = pruefung_ausfuehren(b.pruefung, dateien, bekannt)
    return Belegt(b, status_aus(e.ergebnis), beleg_als_dict(e, _AUSSAGE_BEFUND))


class Dateiliste:
    """Reiner `Dateizugriff` über eine Pfadliste und einen Leser, etwa für den Stand eines
    Commits im Spiegel (A574). Glob wie `Path.glob` mit `is_file`: `*` überschreitet kein `/`,
    `**` steht für beliebig viele Ebenen, ein Muster mit `/` am Ende trifft keine Datei."""

    def __init__(self, pfade: Iterable[str], lesen: Callable[[str], str | None]) -> None:
        self._pfade = tuple(sorted(set(pfade)))
        self._bekannt = frozenset(self._pfade)
        self._genau = {PurePosixPath(p).as_posix(): p for p in self._pfade}
        self._lesen = lesen

    def finde(self, muster: str) -> list[str]:
        if not muster or muster.endswith("/") or not PurePosixPath(muster).parts:
            return []
        if not any(z in muster for z in "*?["):  # fester Pfad: nachschlagen statt durchgehen
            treffer = self._genau.get(PurePosixPath(muster).as_posix())
            return [treffer] if treffer is not None else []
        return [p for p in self._pfade if PurePosixPath(p).full_match(muster)]

    def lies(self, pfad: str) -> str | None:
        return self._lesen(pfad) if pfad in self._bekannt else None


# ----------------------------------------------------------------------------- Umwandlung


def aus_dict(d: dict[str, Any]) -> Befund:
    """Befund aus der geprüften Ausgabe eines Schritts (Schema `befund.schema.json`)."""
    try:
        schwere = Schwere(d["schwere"])
    except (KeyError, ValueError) as fehler:
        raise ValueError(f"schwere unbekannt: {d.get('schwere')!r}") from fehler
    roh = d["pruefung"]
    pruefung = (
        Pruefung(roh["art"], roh["pfad"], roh["muster"], roh["erwartet"])
        if roh is not None
        else None
    )
    return Befund(
        art=d["art"],
        schwere=schwere,
        datei=d["datei"],
        zeile=d["zeile"],
        titel=d["titel"],
        stelle=d["stelle"],
        folge=d["folge"],
        vorschlag=d["vorschlag"],
        pruefung=pruefung,
    )


def als_dict(b: Befund) -> dict[str, Any]:
    p = b.pruefung
    return {
        "art": b.art,
        "schwere": b.schwere.value,
        "datei": b.datei,
        "zeile": b.zeile,
        "titel": b.titel,
        "stelle": b.stelle,
        "folge": b.folge,
        "vorschlag": b.vorschlag,
        "pruefung": None
        if p is None
        else {"art": p.art, "pfad": p.pfad, "muster": p.muster, "erwartet": p.erwartet},
    }


# --- Schritt 12 `befunde`: Linsen und Abwägung (05 §10.12, B6) -------------------------------

LINSEN = ("ausfuehrung", "absicht", "umgebung")
# Urteile, die nur mit einem Beleg zählen, und was ohne ihn gilt (05 Z.470).
_NUR_MIT_BELEG = {"gewollt": "kein_beleg", "verhindert": "unklar", "tritt_nicht_ein": "unklar"}


def braucht_linsen(status: Status, satz: BefundSatz) -> bool:
    """05 Z.455: vermutet nach der Belegprüfung und (Schwere `kritisch` oder mehrfach gemeldet)."""
    return status is Status.VERMUTET and (satz.befund.schwere is Schwere.KRITISCH or satz.mehrfach)


def linse_werten(linse: str, ausgabe: Mapping[str, Any], paket: str) -> dict[str, Any]:
    """Das Urteil einer Linse nach der Programmregel (05 Z.470): `gewollt`, `verhindert` und
    `tritt_nicht_ein` zählen nur mit einem Beleg, dessen nicht leeres `zitat` wörtlich im
    Eingabepaket steht; sonst `kein_beleg` bzw. `unklar`. Rückgabe im Schema von `befunde`."""
    urteil = str(ausgabe.get("urteil", "unklar"))
    beleg = ausgabe.get("beleg")
    zitat = str(beleg.get("zitat", "")) if isinstance(beleg, Mapping) else ""
    if urteil in _NUR_MIT_BELEG and not (zitat.strip() and zitat in paket):
        urteil = _NUR_MIT_BELEG[urteil]
    if not isinstance(beleg, Mapping):
        beleg = None
    else:
        beleg = {"datei": str(beleg["datei"]), "zeile": int(beleg["zeile"]), "zitat": zitat}
    return {"linse": linse, "urteil": urteil, "beleg": beleg}


def abwaegen(urteile: Mapping[str, str]) -> Status:
    """05 Z.473–480: feste Reihenfolge, keine Mehrheit, die erste passende Zeile gilt."""
    if urteile.get("absicht") == "gewollt":
        return Status.GEWOLLT
    if urteile.get("umgebung") == "verhindert":
        return Status.WIDERLEGT
    if urteile.get("ausfuehrung") == "tritt_nicht_ein":
        return Status.WIDERLEGT
    if urteile.get("ausfuehrung") == "tritt_ein":
        return Status.BELEGT
    return Status.UNENTSCHIEDEN
