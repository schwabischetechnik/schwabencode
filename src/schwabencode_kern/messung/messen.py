# SPDX-License-Identifier: EUPL-1.2
"""Messprogramm (docs/spec/11-messung-m0.md Abschnitt 5).

Je Fall und Lauf: Stand herstellen, Rohdaten wie im Betrieb bereitstellen, den Ausführer mit der
Schrittdefinition aufrufen, alles unter `<ausgabe>/<modell>/<pruefart>/<fall>/lauf-<n>/` speichern.
Die Läufe laufen nacheinander. Ein Laufordner mit `mess.json` gilt als fertig und wird übersprungen.
"""

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from schwabencode_kern import befund as befund_modul
from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz, PfadAusserhalb, pfad_pruefen
from schwabencode_kern.ausfuehrer import (
    AusgabeUngueltig,
    Laufergebnis,
    Modellprofil,
    ScheinEinstellung,
    ZeitlimitErreicht,
    ausfuehren,
    eingabe_json,
    gateway_fuer,
)
from schwabencode_kern.definition import Definition, Frage
from schwabencode_kern.definition import laden as definition_laden
from schwabencode_kern.messung import korpus as korpus_modul
from schwabencode_kern.paket import (
    DATEIKOPF,
    PaketFehler,
    Rohdaten,
    datei_text,
    namen_aus_diff,
    treffer_text,
    werkzeug_treffer_text,
)
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.pruefungen.lauf import alle_ausfuehren
from schwabencode_kern.pruefungen.typen import Dateiaenderung, Pruefeingabe, Treffer
from schwabencode_kern.schnittstellen import Melder, Uhr

SCHEIN_MODELL = "schein"
# Path.glob baut bei tiefen Joker-Mustern rekursiv die Suche auf.
_GLOB_SEGMENTGRENZE = 64
_ZUGANG = re.compile(r"(://)[^/@\s]*@")


@dataclass(frozen=True)
class Messeinstellung:
    ausgabe: Path
    profil: Modellprofil
    korpora: tuple[Path, ...] = (Path("korpus"),)
    schritte: Path = Path("schritte")
    pruefarten: tuple[str, ...] = ()
    teil: str = "abstimmung"
    laeufe: int = 5
    schein_ordner: Path | None = None  # gesetzt: Schein-KI
    schema_modus: str = "json_schema"


@dataclass
class Messstand:
    gelaufen: int = 0
    uebersprungen: int = 0
    gescheitert: int = 0
    faelle: list[str] = field(default_factory=list)


def ohne_zugang(adresse: str) -> str:
    """Anbieter-Adresse ohne Zugangsdaten für den Bericht: Nutzer und Kennwort fallen weg."""
    return _ZUGANG.sub(r"\1", adresse)


def modellname(e: Messeinstellung) -> str:
    """Ordnername des Modells; `/` und `:` aus Modellnamen wie `org/modell:7b` werden zu `_`."""
    name = SCHEIN_MODELL if e.schein_ordner is not None else e.profil.modell
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "_"


# ----------------------------------------------------------------------------- Rohdaten


class _Zugriff:
    """Dateizugriff nach 05 §7 auf den Stand im Arbeitsplatz, nur lesend."""

    def __init__(self, platz: LokalArbeitsplatz) -> None:
        self._platz = platz

    def finde(self, muster: str) -> list[str]:
        """Ein Muster, das kein erlaubter Pfad ist (leer, NUL, nicht kodierbar, absolut, `..`,
        `.git`), trifft nichts (A1432); Treffer unter `.git` fallen weg."""
        if len(Path(muster).parts) >= _GLOB_SEGMENTGRENZE:
            return []
        try:
            pfad_pruefen(muster)
        except PfadAusserhalb:
            return []
        wurzel = self._platz.arbeitsverzeichnis
        # Der lexikalische Filter fängt `.g*/x`, `im_baum` einen Verweis nach `.git` oder hinaus.
        treffer = (
            p.relative_to(wurzel)
            for p in wurzel.glob(muster)
            if p.is_file() and self._platz.im_baum(p)
        )
        return sorted(p.as_posix() for p in treffer if ".git" not in p.parts)

    def lies(self, pfad: str) -> str | None:
        try:
            return self._platz.lesen(pfad).decode("utf-8")
        except (OSError, ValueError, PfadAusserhalb):
            return None


def _dateien(zugriff: _Zugriff, pfade: Iterable[str]) -> list[str]:
    ergebnis = []
    for pfad in dict.fromkeys(pfade):
        text = zugriff.lies(pfad)
        if text is not None:
            ergebnis.append(datei_text(pfad, text))
    return ergebnis


def _suchtreffer(platz: LokalArbeitsplatz, namen: Sequence[str]) -> list[str]:
    """Die Quelle `konsumenten`: die Treffer aller Namen, wie im Betrieb (`paket.treffer_text`)."""
    return treffer_text(t for name in namen for t in platz.suchen(name, "."))


def _werkzeug_treffer(
    platz: LokalArbeitsplatz, fall: korpus_modul.Fall, diff: str, ebene: str
) -> list[str]:
    """Kandidaten der mechanischen Prüfungen für die Ebene (08 §10)."""
    zugriff = _Zugriff(platz)
    aenderungen = []
    for pfad in dict.fromkeys(DATEIKOPF.findall(diff)):
        alt = fall.projekt / pfad
        aenderungen.append(
            Dateiaenderung(
                pfad, alt.read_text(encoding="utf-8") if alt.is_file() else None, zugriff.lies(pfad)
            )
        )

    def suche(wort: str) -> list[Treffer]:
        return platz.suchen(wort, ".")

    eingabe = Pruefeingabe(
        plan=(),
        aufgabentext="",
        diff=diff,
        dateien=tuple(aenderungen),
        commit_nachrichten=(),
        befehlsergebnisse={},
        sperrend=(),
        zusatz=(),
        sperrliste_pfade=(),
        suche=suche,
        lesen=zugriff.lies,
    )
    # Wie im Betrieb (08 §11): die Kandidaten aller Prüfungen nach Ebene, nicht nur `kandidaten`.
    return werkzeug_treffer_text(alle_ausfuehren(eingabe).werkzeug_treffer.get(ebene, ()))


def rohdaten(fall: korpus_modul.Fall, platz: LokalArbeitsplatz, ebene: str | None) -> Rohdaten:
    """Die Rohdaten eines Falls (11 §5 Punkt 2). Nie darin: `beschreibung` und `eingabe/beleg/`."""
    zugriff = _Zugriff(platz)
    pruefart = fall.pruefart
    if pruefart == "plan-review":
        text = (fall.eingabe / "plan.json").read_text(encoding="utf-8")
        plan = json.loads(text)
        pfade = [p for s in plan.get("schritte") or [] for p in s.get("dateien") or []]
        return {
            "plan": text,
            # A592: dieselbe Lesart wie im Betrieb, auch für schemawidrige Pläne.
            "behauptungen_pruefung": befund_modul.behauptungen_text(
                befund_modul.behauptungen_pruefen(plan, zugriff)
            ),
            "dateien_aus_plan": _dateien(zugriff, pfade),
            "konsumenten": _suchtreffer(platz, [Path(p).stem for p in dict.fromkeys(pfade)]),
        }
    if pruefart == "f-ursache":
        sammlung = (fall.eingabe / "sammlung.json").read_text(encoding="utf-8")
        stellen = json.loads(sammlung).get("betroffene_stellen") or []
        return {
            "fehlerbericht": (fall.eingabe / "fehlerbericht.json").read_text(encoding="utf-8"),
            "sammlung": sammlung,
            "dateien_aus_plan": _dateien(zugriff, [str(s.get("datei", "")) for s in stellen]),
        }
    diff = (fall.eingabe / "aenderung.patch").read_text(encoding="utf-8")
    daten: dict[str, str | Sequence[str]] = {
        "diff": diff,
        "dateien_aus_diff": _dateien(zugriff, DATEIKOPF.findall(diff)),
        "konsumenten": _suchtreffer(platz, namen_aus_diff(diff)),
    }
    if ebene is not None:
        daten["werkzeug_treffer"] = _werkzeug_treffer(platz, fall, diff, ebene)
    return daten


@dataclass(frozen=True)
class _Quelle:
    daten: Rohdaten

    def holen(self) -> Rohdaten:
        return self.daten

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        del frage, ausgabe
        return {}


# ----------------------------------------------------------------------------- Ablauf


def _schreiben(pfad: Path, daten: Any) -> None:
    pfad.write_text(json.dumps(daten, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _belegpruefung(ausgabe: dict[str, Any], zugriff: _Zugriff) -> list[str | None]:
    """Je gemeldetem Befund das Ergebnis seiner Programmprüfung (für „Wirkung der Belegprüfung“).
    Die Prüfung wird gelesen wie im Betrieb (`pruefung_aus_roh`, A592); ohne Prüfung `None`, eine
    schemawidrige ist nicht ausführbar."""
    ergebnisse: list[str | None] = []
    for b in ausgabe.get("befunde") or []:
        roh = b.get("pruefung") if isinstance(b, dict) else None
        if not isinstance(roh, dict):
            ergebnisse.append(None)
            continue
        p = befund_modul.pruefung_aus_roh(roh)
        ergebnisse.append(
            "nicht_ausfuehrbar"
            if p is None
            else befund_modul.pruefung_ausfuehren(p, zugriff).ergebnis
        )
    return ergebnisse


@dataclass
class _Fallstand:
    """Stand eines Falls, erst bei Bedarf hergestellt und für alle seine Läufe benutzt."""

    fall: korpus_modul.Fall
    ebene: str | None
    platz: LokalArbeitsplatz | None = None
    daten: Rohdaten | None = None

    def bereit(self) -> tuple[LokalArbeitsplatz, Rohdaten]:
        if self.platz is None or self.daten is None:
            self.platz = LokalArbeitsplatz({}, ())
            korpus_modul.stand_herstellen(self.fall, self.platz.arbeitsverzeichnis)
            self.daten = rohdaten(self.fall, self.platz, self.ebene)
        return self.platz, self.daten

    def abbauen(self) -> None:
        if self.platz is not None:
            self.platz.abbauen()


def _ein_lauf(
    e: Messeinstellung,
    definition: Definition,
    rahmen: str,
    stand: _Fallstand,
    n: int,
    uhr: Uhr,
    melder: Melder,
) -> dict[str, Any]:
    """Ein Lauf; schreibt eingabe, roh, ausgabe und gibt den Inhalt von `mess.json` zurück."""
    fall = stand.fall
    platz, daten = stand.bereit()
    ordner = e.ausgabe / modellname(e) / fall.pruefart / fall.id / f"lauf-{n}"
    schein = None
    if e.schein_ordner is not None:
        schein = ScheinEinstellung(e.schein_ordner / definition.kennung, fall=fall.id)
    gateway = gateway_fuer(e.profil, schein, uhr=uhr, schein_erzwingen=schein is not None)
    mess: dict[str, Any] = {
        "fall": {k: fall.kopf[k] for k in ("id", "pruefart", "kategorie", "schwierigkeit", "teil")},
        "erwartet": fall.erwartet,
        "lauf": n,
        "modell": SCHEIN_MODELL if schein is not None else e.profil.modell,
        "beginn": uhr.jetzt().isoformat(timespec="seconds"),
    }
    beginn = uhr.jetzt()
    ergebnis: Laufergebnis | None = None
    roh: Sequence[str] = ()
    try:
        ergebnis = ausfuehren(
            definition,
            e.profil,
            _Quelle(daten),
            gateway,
            uhr,
            melder,
            rahmen=rahmen,
            ebene=stand.ebene,
            projektname=str(fall.kopf.get("projekt", "")),
        )
    except AusgabeUngueltig as fehler:
        roh = fehler.rohausgaben
        mess["fehler"] = schwaerzen(f"{type(fehler).__name__}: {fehler}")
    except (ZeitlimitErreicht, PaketFehler, RuntimeError) as fehler:
        # `llm.AnbieterFehler` ist nur über `ausfuehrer` erreichbar (01 §6) und wird am Namen
        # erkannt. Jeder andere RuntimeError ist ein Programmfehler und bricht die Messung ab.
        if not isinstance(fehler, ZeitlimitErreicht | PaketFehler) and (
            type(fehler).__name__ != "AnbieterFehler"
        ):
            raise
        mess["fehler"] = schwaerzen(f"{type(fehler).__name__}: {fehler}")
    ordner.mkdir(parents=True, exist_ok=True)
    if ergebnis is not None:
        roh = ergebnis.rohausgaben
        _schreiben(ordner / "eingabe.json", eingabe_json(ergebnis.eingabe))
        _schreiben(ordner / "ausgabe.json", ergebnis.ausgabe)
        mess |= {
            "gescheitert": False,
            "dauer_ms": ergebnis.dauer_ms,
            "token_eingabe": ergebnis.token_eingabe,
            "token_ausgabe": ergebnis.token_ausgabe,
            # Jede Anfrage über die Zahl der Pakete hinaus war eine Reparatur (05 §5).
            "reparaturversuche": len(ergebnis.rohausgaben) - len(ergebnis.eingabe),
            "gekuerzt": ergebnis.gekuerzt,
            "belegpruefung": _belegpruefung(ergebnis.ausgabe, _Zugriff(platz)),
        }
    else:
        _schreiben(ordner / "eingabe.json", {"rohdaten": dict(daten)})
        mess |= {
            "gescheitert": True,
            "dauer_ms": int((uhr.jetzt() - beginn).total_seconds() * 1000),
            "token_eingabe": 0,
            "token_ausgabe": 0,
            "reparaturversuche": max(0, len(roh) - 1),
            "gekuerzt": False,
        }
    _schreiben(ordner / "roh.json", list(roh))
    return mess


def messen(e: Messeinstellung, uhr: Uhr, melder: Melder) -> Messstand:
    """Misst alle Fälle der Einstellung; `mess.json` wird zuletzt geschrieben (Fortsetzen)."""
    faelle = korpus_modul.laden(e.korpora, e.pruefarten, e.teil)
    rahmen_datei = e.schritte / "_gemeinsam" / "rahmen.md"
    rahmen = rahmen_datei.read_text(encoding="utf-8") if rahmen_datei.is_file() else ""
    definitionen: dict[str, Definition] = {}
    hashes: dict[str, str] = {}
    stand = Messstand(faelle=[f.id for f in faelle])
    kopf = _kopf(e, uhr.jetzt(), len(faelle), hashes)
    for nummer, fall in enumerate(faelle, 1):
        kennung, ebene = korpus_modul.SCHRITT[fall.pruefart]
        if kennung not in definitionen:
            definitionen[kennung] = definition_laden(e.schritte, kennung)
        definition = definitionen[kennung]
        hashes[fall.pruefart] = definition.hash_fuer(ebene)
        fallstand = _Fallstand(fall, ebene)
        try:
            for n in range(1, e.laeufe + 1):
                ordner = e.ausgabe / modellname(e) / fall.pruefart / fall.id / f"lauf-{n}"
                if (ordner / "mess.json").is_file():
                    stand.uebersprungen += 1
                    continue
                melder.melden(f"Fall {nummer} von {len(faelle)} ({fall.id}), Lauf {n}")
                mess = _ein_lauf(e, definition, rahmen, fallstand, n, uhr, melder)
                _schreiben(ordner / "mess.json", mess)
                stand.gelaufen += 1
                stand.gescheitert += bool(mess["gescheitert"])
        finally:
            fallstand.abbauen()
    (e.ausgabe / modellname(e)).mkdir(parents=True, exist_ok=True)
    _schreiben(e.ausgabe / modellname(e) / f"messung-{e.teil}.json", kopf)
    return stand


def _kopf(e: Messeinstellung, jetzt: datetime, faelle: int, hashes: dict[str, str]) -> Any:
    """Kopf des Berichts je Modell und Teil. `hashes` füllt sich während der Messung."""
    verbindung = e.profil.verbindung
    schein = e.schein_ordner is not None
    return {
        "beginn": jetzt.isoformat(timespec="seconds"),
        "modell": SCHEIN_MODELL if schein else e.profil.modell,
        "adresse": "" if schein or verbindung is None else ohne_zugang(verbindung.basis_url),
        "schema_modus": e.schema_modus,
        "eingabe_budget": e.profil.eingabe_budget,
        "ausgabe_budget": e.profil.ausgabe_budget,
        "zeichen_je_token": e.profil.zeichen_je_token,
        "teil": e.teil,
        "faelle": faelle,
        "laeufe": e.laeufe,
        "hashes": hashes,
    }
