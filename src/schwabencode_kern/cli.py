# SPDX-License-Identifier: EUPL-1.2
"""Kommandozeile `schwabencode` für Messung und Korpus (docs/spec/11-messung-m0.md).

schwabencode messen …            Messprogramm (11 §5)
schwabencode auswerten …         Kennzahlen und Bericht (11 §6)
schwabencode vergleichen …       Modelle × Prüfarten (11 §6)
schwabencode korpus-auslesen …   echte Fälle aus Protokollen (11 §4)
"""

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from schwabencode_kern.ausfuehrer import Modellprofil, Verbindung
from schwabencode_kern.messung.auslesen import AuslesenVerweigert, auslesen, bericht_text
from schwabencode_kern.messung.bericht import auswerten, markdown, vergleichen
from schwabencode_kern.messung.korpus import PRUEFARTEN, TEILE, KorpusFehler
from schwabencode_kern.messung.messen import SCHEIN_MODELL, Messeinstellung, messen

SCHEIN_ORDNER = (Path("schritte/_schein"), Path("tests/hilfen/schein"))


class SystemUhr:
    def jetzt(self) -> datetime:
        return datetime.now(UTC)

    def schlafen(self, sekunden: float) -> None:
        time.sleep(sekunden)


class FehlerMelder:
    """Fortschritt auf die Fehlerausgabe, damit die Standardausgabe frei bleibt."""

    def melden(self, text: str) -> None:
        print(text, file=sys.stderr, flush=True)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="schwabencode", description="Messung und Korpus (11)")
    u = p.add_subparsers(dest="befehl", required=True)

    m = u.add_parser("messen", help="Messprogramm (11 §5)")
    m.add_argument("--basis-url", dest="adresse", default="")
    m.add_argument("--api-schluessel-aus-umgebung", dest="schluessel_variable", default="")
    m.add_argument("--modell", default="")
    m.add_argument(
        "--schema-modus", choices=("json_schema", "json_object", "keiner"), default="json_schema"
    )
    m.add_argument("--pruefart", action="append", choices=PRUEFARTEN, default=[])
    m.add_argument("--korpus", action="append", type=Path, default=[])
    m.add_argument("--teil", choices=TEILE, default="abstimmung")
    m.add_argument("--laeufe", type=int, default=5)
    m.add_argument("--eingabe-budget", type=int, default=16000)
    m.add_argument("--ausgabe-budget", type=int, default=4000)
    m.add_argument("--zeichen-je-token", type=float, default=3.0)
    m.add_argument("--schritte", type=Path, default=Path("schritte"))
    m.add_argument("--ausgabe", type=Path, required=True)
    m.add_argument("--schein", action="store_true", help="Schein-KI (Selbsttest)")

    a = u.add_parser("auswerten", help="Kennzahlen und Bericht (11 §6)")
    a.add_argument("--ausgabe", type=Path, required=True)
    a.add_argument("--bericht", type=Path)

    v = u.add_parser("vergleichen", help="Modelle × Prüfarten (11 §6)")
    v.add_argument("--ausgabe", type=Path, required=True)

    k = u.add_parser("korpus-auslesen", help="echte Fälle aus Protokollen (11 §4)")
    k.add_argument("--quelle", type=Path, required=True)
    k.add_argument("--ziel", type=Path, required=True)
    return p


def _messen(args: argparse.Namespace) -> int:
    if args.laeufe < 1:
        print("--laeufe muss mindestens 1 sein", file=sys.stderr)
        return 2
    schein_ordner = None
    verbindung = None
    if args.schein:
        schein_ordner = next((o for o in SCHEIN_ORDNER if o.is_dir()), None)
        if schein_ordner is None:
            print("Schein-Antworten fehlen: " + ", ".join(map(str, SCHEIN_ORDNER)), file=sys.stderr)
            return 2
        modell = SCHEIN_MODELL
    else:
        if not args.adresse or not args.modell:
            print("--basis-url und --modell sind Pflicht (außer mit --schein)", file=sys.stderr)
            return 2
        schluessel = ""
        if args.schluessel_variable:
            schluessel = os.environ.get(args.schluessel_variable, "")
            if not schluessel:
                print(f"Umgebungsvariable {args.schluessel_variable} ist leer", file=sys.stderr)
                return 2
        verbindung = Verbindung(args.adresse, schluessel, args.schema_modus)
        modell = args.modell
    profil = Modellprofil(
        "pruefer",
        modell,
        eingabe_budget=args.eingabe_budget,
        ausgabe_budget=args.ausgabe_budget,
        zeichen_je_token=args.zeichen_je_token,
        verbindung=verbindung,
    )
    einstellung = Messeinstellung(
        ausgabe=args.ausgabe,
        profil=profil,
        korpora=tuple(args.korpus) or (Path("korpus"),),
        schritte=args.schritte,
        pruefarten=tuple(args.pruefart),
        teil=args.teil,
        laeufe=args.laeufe,
        schein_ordner=schein_ordner,
        schema_modus=args.schema_modus,
    )
    stand = messen(einstellung, SystemUhr(), FehlerMelder())
    print(
        f"{len(stand.faelle)} Fälle: {stand.gelaufen} Läufe gemessen, davon {stand.gescheitert} "
        f"gescheitert, {stand.uebersprungen} übersprungen. Ausgabe: {args.ausgabe}"
    )
    return 0


def _auswerten(args: argparse.Namespace) -> int:
    if not args.ausgabe.is_dir():
        print(f"Ausgabeordner fehlt: {args.ausgabe}", file=sys.stderr)
        return 2
    daten = auswerten(args.ausgabe, SystemUhr().jetzt())
    ziel = args.bericht or args.ausgabe / "bericht.md"
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(markdown(daten), encoding="utf-8")
    ziel.with_name("bericht.json").write_text(
        json.dumps(daten, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Bericht: {ziel} und {ziel.with_name('bericht.json')}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.befehl == "messen":
            return _messen(args)
        if args.befehl == "auswerten":
            return _auswerten(args)
        if args.befehl == "vergleichen":
            print(vergleichen(args.ausgabe))
            return 0
        print(bericht_text(auslesen(args.quelle, args.ziel)))
        return 0
    except (AuslesenVerweigert, KorpusFehler) as fehler:
        print(f"Abgebrochen: {fehler}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
