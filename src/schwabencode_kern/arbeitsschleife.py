# SPDX-License-Identifier: EUPL-1.2
"""Werkzeugschleife für Schritt 8, Modus „arbeiten“ (docs/spec/06 §4).

Rundenschema, die fünf Werkzeuge, die Grenzen, die Kürzung des Verlaufs und der Abschluss im
Arbeitsplatz (Commit, Zurücksetzen). Das Gateway ruft die Schleife nicht selbst: Die Anfrage einer
Runde reicht `ausfuehrer.arbeiten` als Funktion herein (01, Architekturregel „llm nur aus
ausfuehrer.py“).
"""

import json
import os
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from schwabencode_kern import schema as schema_modul
from schwabencode_kern.arbeitsplatz import (
    Arbeitsplatz,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    PfadAusserhalb,
    muster_suchbar,
    pfad_pruefen,
)
from schwabencode_kern.pruefungen.geheimnisse import (
    GESCHWAERZT,
    kuerzen_geschwaerzt,
    schwaerzen,
)
from schwabencode_kern.pruefungen.typen import Treffer
from schwabencode_kern.schnittstellen import Uhr

WERKZEUGE = ("lesen", "suchen", "aendern", "ausfuehren", "fertig")
GESPERRTE_BEFEHLE = frozenset({"einrichten"})  # für die KI gesperrt (06 §4)
AUSGABE_GRENZE = 6000  # Zeichen der Befehlsausgabe an die KI, vom Ende (06 §4)
ERGEBNIS_GRENZE = 20000  # Zeichen je Werkzeugergebnis, auch bei einer sehr langen Zeile
MIN_RESTZEIT_S = 10  # wie der Ausführer (06 §3)
LETZTE_RUNDEN = 4  # bleiben bei der Kürzung immer vollständig (06 §4)
TITEL_GRENZE = 72  # erste Zeile der Commit-Nachricht (05 §10.8)
_ARGUMENT = re.compile(r"[A-Za-z0-9_./:=,@+-]{1,200}")  # wie Beweis-Argumente (05 §8)

WERKZEUGBESCHREIBUNG = """Werkzeuge (je Runde genau ein Aufruf, nicht benutzte Argumente sind null):
- lesen: pfad, ab_zeile (Vorgabe 1), zeilen (Vorgabe 200, höchstens 400).
  Liefert nummerierte Zeilen.
- suchen: muster (fester Text), pfad (Verzeichnis oder Datei, Vorgabe die Wurzel).
  Höchstens 50 Treffer.
- aendern: pfad, alt, neu. alt leer und Datei fehlt: Datei mit neu anlegen. Sonst muss alt
  genau einmal vorkommen und wird durch neu ersetzt. neu leer und alt gleich dem ganzen
  Inhalt: löschen.
  Nicht erlaubt unter .git/ und .schwabencode/.
- ausfuehren: befehl (Name aus projekt.toml), befehlsargumente. Liefert Exit-Code und Ausgabe.
- fertig: zusammenfassung. Danach führt das Programm den Beweis des Planschritts aus.
Pfade sind relativ zur Wurzel des Arbeitsverzeichnisses."""


def rundenschema(werkzeuge: Sequence[str]) -> dict[str, Any]:
    """Das Ausgabeschema einer Runde (06 §4); `werkzeug` nimmt nur die übergebenen Namen an."""
    text = {"type": ["string", "null"]}
    ganz = {"type": ["integer", "null"]}
    liste = {"type": ["array", "null"], "items": {"type": "string"}}
    felder: dict[str, Any] = {
        "pfad": text,
        "ab_zeile": ganz,
        "zeilen": ganz,
        "muster": text,
        "alt": text,
        "neu": text,
        "befehl": text,
        "befehlsargumente": liste,
        "zusammenfassung": text,
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["ueberlegung", "werkzeug", "argumente"],
        "properties": {
            "ueberlegung": {"type": "string", "maxLength": 600},
            "werkzeug": {"enum": list(werkzeuge)},
            "argumente": {
                "type": "object",
                "additionalProperties": False,
                "required": list(felder),
                "properties": felder,
            },
        },
    }


class Lesezugriff(Protocol):
    def lies(self, pfad: str) -> str | None:
        """Inhalt einer Textdatei im Arbeitsstand, `None` wenn es sie nicht gibt."""

    def suche(self, muster: str, pfad: str) -> Sequence[Treffer]:
        """Wörtliche Suche unter `pfad`, höchstens 50 Treffer."""


class Schleifenmelder(Protocol):
    def werkzeug(
        self,
        nummer: int,
        werkzeug: str,
        argumente: Mapping[str, Any],
        ergebnis: str,
        erfolg: bool,
        dauer_ms: int,
    ) -> None:
        """Meldet einen Werkzeugaufruf der Runde `nummer`; die Datenbank kennt nur die Brücke."""


def _lesepfad(pfad: str) -> str | None:
    """Ablehnungsgrund eines Lesepfads oder `None`; `.schwabencode/` ist lesbar (06 Z.126)."""
    try:
        pfad_pruefen(pfad)
    except PfadAusserhalb as fehler:
        return str(fehler)
    if any(t.casefold() == ".git" for t in pfad.split("/")):  # jede Schreibweise (A1594)
        return f"Pfad nicht erlaubt (unter .git/): {pfad!r}"
    return None


def lesen(zugriff: Lesezugriff, argumente: Mapping[str, Any]) -> tuple[str, bool]:
    pfad = argumente.get("pfad") or ""
    if grund := _lesepfad(pfad):
        return grund, False
    ab = argumente.get("ab_zeile")
    zahl = argumente.get("zeilen")
    if any(x is not None and type(x) is not int for x in (ab, zahl)):
        return "ab_zeile und zeilen muessen ganze Zahlen sein", False
    start = 1 if ab is None else ab
    anzahl = 200 if zahl is None else min(zahl, 400)
    if start < 1 or anzahl < 1:
        return "ab_zeile und zeilen muessen positiv sein", False
    inhalt = zugriff.lies(pfad)
    if inhalt is None:
        return "Datei nicht gefunden", False
    zeilen = inhalt.replace("\r\n", "\n").split("\n")
    if not zeilen[-1]:
        zeilen.pop()
    if start > len(zeilen):
        return f"Keine Zeilen ab {start} (insgesamt {len(zeilen)})", True
    ende = min(start + anzahl - 1, len(zeilen))
    ausgabe = [f"Zeilen {start}-{ende} von {len(zeilen)}"]
    ausgabe.extend(f"{i}: {zeilen[i - 1]}" for i in range(start, ende + 1))
    return "\n".join(ausgabe), True


def suchen(zugriff: Lesezugriff, argumente: Mapping[str, Any]) -> tuple[str, bool]:
    pfad = argumente.get("pfad")
    if pfad is None:
        pfad = "."
    muster = argumente.get("muster")
    if not muster or not muster_suchbar(muster):
        return "Leeres oder ungueltiges Suchmuster", False
    if grund := _lesepfad(pfad):
        return grund, False
    if max(len(os.fsencode(muster)), len(os.fsencode(pfad))) >= 131072:
        return "Suchmuster oder Pfad zu lang", False
    ausgabe = []
    for treffer in zugriff.suche(muster, pfad):
        ausgabe.append(f"{treffer.datei}:{treffer.zeile}: {treffer.text}")
        if len(ausgabe) == 50:
            break
    if not ausgabe:
        return "Keine Treffer", True
    return "\n".join(ausgabe), True


# --- Ändern, Ausführen, Beweis (06 §4) ----------------------------------------------------------


class PlatzLesen:
    """`Lesezugriff` über einen Arbeitsplatz. `lies` gibt `None`, wenn es die Datei nicht gibt
    ODER sie nicht als Text lesbar ist; `stand` trennt die beiden Fälle für `aendern`."""

    def __init__(self, platz: Arbeitsplatz) -> None:
        self._platz = platz

    def stand(self, pfad: str) -> tuple[str, str | None]:
        """(`text`, Inhalt), (`fehlt`, None) oder (`unlesbar`, None). Die Sandbox meldet eine
        fehlende Datei nur über den Fehlertext von `cat`; ihr Skript läuft mit LC_ALL=C."""
        try:
            daten = self._platz.lesen(pfad)
        except FileNotFoundError:
            return "fehlt", None
        except ArbeitsplatzFehler as e:
            return ("fehlt" if "No such file or directory" in str(e) else "unlesbar"), None
        except OSError:
            return "unlesbar", None
        try:
            return "text", daten.decode("utf-8")
        except UnicodeDecodeError:
            return "unlesbar", None

    def lies(self, pfad: str) -> str | None:
        return self.stand(pfad)[1]

    def suche(self, muster: str, pfad: str) -> Sequence[Treffer]:
        return self._platz.suchen(muster, pfad)


class _GeschwaerztLesen:
    """Schwärzt den GANZEN Text, bevor `lesen` und `suchen` ihn in Zeilen schneiden: ein
    Geheimnis über mehrere Zeilen (PEM) erkennt das Muster nur im Ganzen (geheimnisse.py
    `schwaerzen`). Treffer der Suche zeigen die Zeile aus dem geschwärzten Text ihrer Datei."""

    def __init__(self, roh: PlatzLesen, bekannt: tuple[str, ...]) -> None:
        self._roh = roh
        self._bekannt = bekannt

    def lies(self, pfad: str) -> str | None:
        text = self._roh.lies(pfad)
        if text is None:
            return None
        return schwaerzen(text, bekannt=self._bekannt, zeilentreu=True)

    def suche(self, muster: str, pfad: str) -> Sequence[Treffer]:
        zeilen: dict[str, list[str]] = {}
        ergebnis: list[Treffer] = []
        for t in self._roh.suche(muster, pfad):
            if t.datei not in zeilen:
                text = self.lies(t.datei)
                zeilen[t.datei] = text.replace("\r\n", "\n").split("\n") if text else []
            liste = zeilen[t.datei]
            zeile = liste[t.zeile - 1] if 0 < t.zeile <= len(liste) else GESCHWAERZT
            ergebnis.append(Treffer(t.datei, t.zeile, zeile, t.regel))
        return ergebnis


def _aenderpfad(pfad: str) -> str | None:
    """Ablehnungsgrund eines Änderungspfads: die Lesepfadregel und nichts unter `.schwabencode/`
    (06 Z.126), in jeder Schreibweise und auch hinter `./`. Ein Verweis dorthin fällt erst beim
    Festschreiben auf (`geschuetzt_geaendert`)."""
    if grund := _lesepfad(pfad):
        return grund
    teile = [t for t in pfad.split("/") if t not in ("", ".")]
    if not teile or teile[0].casefold() == ".schwabencode":
        return f"Pfad nicht erlaubt (unter .schwabencode/ oder leer): {pfad!r}"
    return None


def aendern(platz: Arbeitsplatz, argumente: Mapping[str, Any]) -> tuple[str, bool]:
    pfad = argumente.get("pfad") or ""
    if not isinstance(pfad, str) or (grund := _aenderpfad(pfad)):
        return grund or "pfad muss Text sein", False
    alt = argumente.get("alt") or ""
    neu = argumente.get("neu") or ""
    if not isinstance(alt, str) or not isinstance(neu, str):
        return "alt und neu muessen Text sein", False
    try:
        neu_bytes = neu.encode("utf-8")
    except UnicodeEncodeError:
        return "neu ist kein gültiger Text (UTF-8)", False
    art, inhalt = PlatzLesen(platz).stand(pfad)
    if not alt:
        if art != "fehlt":  # anlegen nur, wenn es die Datei nicht gibt (06 §4)
            return "Die Datei gibt es schon oder sie ist nicht lesbar: alt ist Pflicht", False
        platz.schreiben(pfad, neu_bytes)
        return "angelegt", True
    if inhalt is None:
        return "Datei nicht gefunden oder keine Textdatei", False
    if not neu and alt == inhalt:
        platz.loeschen(pfad)
        return "gelöscht", True
    anzahl = inhalt.count(alt)
    if anzahl == 0:
        return "alt kommt in der Datei nicht vor", False
    if anzahl > 1:
        return f"alt kommt {anzahl}-mal vor, es muss genau einmal sein", False
    platz.schreiben(pfad, inhalt.replace(alt, neu, 1).encode("utf-8"))
    return "geändert", True


def argumente_gueltig(argumente: object) -> bool:
    """Die Argumentregel der Beweise (05 §8) für `befehlsargumente`; `None` heißt keine."""
    if argumente is None:
        return True
    return isinstance(argumente, list) and all(
        isinstance(a, str) and _ARGUMENT.fullmatch(a) is not None for a in argumente
    )


def _befehlsergebnis(
    platz: Arbeitsplatz, befehl: str, argumente: list[str], zeitlimit_s: int, bekannt: Iterable[str]
) -> tuple[str, bool]:
    erg = platz.ausfuehren(befehl, argumente, zeitlimit_s)
    kopf = "Zeitlimit erreicht" if erg.zeitlimit_erreicht else f"Exit {erg.exit_code}"
    ausgabe = erg.ausgabe.replace("\x00", "")  # erst NUL weg, dann schwärzen
    ende = kuerzen_geschwaerzt(ausgabe, AUSGABE_GRENZE, bekannt=bekannt, ende=True)
    return f"{kopf}\n{ende}", erg.exit_code == 0 and not erg.zeitlimit_erreicht


def ausfuehren(
    platz: Arbeitsplatz,
    argumente: Mapping[str, Any],
    *,
    erlaubt: Collection[str],
    zeitlimit_s: int,
    bekannt: Iterable[str] = (),
) -> tuple[str, bool]:
    """Das Werkzeug `ausfuehren`: nur erlaubte Namen, nie `einrichten` (06 §4). Was abgelehnt
    wird, erreicht den Arbeitsplatz nicht."""
    befehl = argumente.get("befehl")
    if not isinstance(befehl, str) or not befehl:
        return "befehl fehlt", False
    if befehl in GESPERRTE_BEFEHLE or befehl not in erlaubt:
        return f"Befehl nicht erlaubt: {befehl!r}", False
    roh = argumente.get("befehlsargumente")
    if not argumente_gueltig(roh):
        return "befehlsargumente: je Argument nur A-Z a-z 0-9 _ . / : = , @ + - (1 bis 200)", False
    return _befehlsergebnis(platz, befehl, list(roh or []), zeitlimit_s, bekannt)


@dataclass(frozen=True)
class Beweis:
    """Das Beweis-Kommando eines Planschritts (05 §8): `erwartet` ist `gruen` oder `rot`."""

    befehl: str
    argumente: tuple[str, ...]
    erwartet: str


def beweis_aus(planschritt: Mapping[str, Any]) -> Beweis | None:
    b = planschritt.get("beweis")
    if not isinstance(b, Mapping):
        return None
    return Beweis(
        str(b["befehl"]),
        tuple(str(a) for a in b.get("argumente") or ()),
        str(b.get("erwartet", "gruen")),
    )


def beweis_ausfuehren(
    platz: Arbeitsplatz, beweis: Beweis, zeitlimit_s: int, bekannt: Iterable[str] = ()
) -> tuple[bool, str]:
    """Führt den Beweis aus: bestanden, wenn der Exit-Code `erwartet` entspricht (05 §10.8)."""
    erg = platz.ausfuehren(beweis.befehl, list(beweis.argumente), zeitlimit_s)
    kommando = " ".join((beweis.befehl, *beweis.argumente))
    if erg.zeitlimit_erreicht:
        bestanden, wie = False, "Zeitlimit erreicht"
    else:
        bestanden = (erg.exit_code == 0) == (beweis.erwartet == "gruen")
        wie = f"Exit {erg.exit_code}, erwartet {beweis.erwartet}"
    ausgabe = erg.ausgabe.replace("\x00", "")  # erst NUL weg, dann schwärzen
    ende = kuerzen_geschwaerzt(ausgabe, AUSGABE_GRENZE, bekannt=bekannt, ende=True)
    return bestanden, f"`{kommando}`: {wie}\n{ende}"


# --- Die Schleife (06 §4) -------------------------------------------------------------------------


class GrenzeErreicht(RuntimeError):
    """Eine Grenze der Schleife ist erreicht; der Lauf endet `fehlgeschlagen` mit diesem Text."""

    def __init__(self, text: str, rohausgaben: tuple[str, ...] = ()) -> None:
        super().__init__(text)
        self.rohausgaben = rohausgaben


@dataclass(frozen=True)
class Grenzen:
    max_runden: int = 40
    max_beweisversuche: int = 3
    max_gleiche_aufrufe: int = 3
    zeitlimit_s: int = 3600


@dataclass(frozen=True)
class Rundenantwort:
    text: str
    token_eingabe: int
    token_ausgabe: int
    zu_lang: bool = False  # Abbruch des Anbieters wegen der Länge


# Die Anfrage einer Runde: Verlauf als (Rolle, Inhalt) und die Restzeit in Sekunden.
Anfrage = Callable[[Sequence[tuple[str, str]], int], Rundenantwort]


@dataclass(frozen=True)
class Schleifenergebnis:
    zusammenfassung: str
    beweis_ausgabe: str
    rohausgaben: tuple[str, ...]
    token_eingabe: int
    token_ausgabe: int
    runden: int


@dataclass
class _Eintrag:
    rolle: str
    inhalt: str
    werkzeug: str = ""  # bei Werkzeugergebnissen: Werkzeug und Pfad für die Kürzung
    pfad: str = ""
    ausgelassen: bool = False


def _verlauf_einpassen(verlauf: list[_Eintrag], budget_zeichen: int) -> list[tuple[str, str]]:
    """Ersetzt die ältesten Werkzeugergebnisse durch eine Zeile, bis der Verlauf ins Budget
    passt. Nachricht 1 und 2, Reparaturhinweise und die letzten vier Runden bleiben vollständig
    (06 §4)."""
    schutz = len(verlauf) - 2 * LETZTE_RUNDEN
    gesamt = sum(len(e.inhalt) for e in verlauf)
    for i, e in enumerate(verlauf):
        if gesamt <= budget_zeichen:
            break
        if i < 2 or i >= schutz or not e.werkzeug or e.ausgelassen:
            continue
        zeile = " ".join(x for x in ("[Ergebnis von", e.werkzeug, e.pfad) if x) + " ausgelassen]"
        gesamt += len(zeile) - len(e.inhalt)
        e.inhalt, e.ausgelassen = zeile, True
    return [(e.rolle, e.inhalt) for e in verlauf]


def _geschwaerzt(wert: Any, bekannt: tuple[str, ...]) -> Any:
    """Die Argumente für den Melder: jeder Text geschwärzt (die KI kann Geheimwerte nennen)."""
    if isinstance(wert, str):  # erst NUL weg, dann schwärzen (sonst trennt NUL ein Geheimnis)
        return schwaerzen(wert.replace("\x00", ""), bekannt=bekannt)
    if isinstance(wert, list):
        return [_geschwaerzt(x, bekannt) for x in wert]
    if isinstance(wert, Mapping):
        return {k: _geschwaerzt(v, bekannt) for k, v in wert.items()}
    return wert


# Was ein Werkzeug scheitern lässt, wird zum abgelehnten Ergebnis, nicht zum Absturz der Schleife.
_WERKZEUGFEHLER = (
    PfadAusserhalb,
    BefehlNichtErlaubt,
    ArbeitsplatzFehler,
    OSError,
    UnicodeError,
    ValueError,
)


def schleife(
    platz: Arbeitsplatz,
    *,
    system: str,
    eingabe: str,
    anfrage: Anfrage,
    uhr: Uhr,
    melder: Schleifenmelder,
    grenzen: Grenzen,
    beweis: Beweis | None,
    erlaubt: Collection[str],
    zeitlimit_befehl_s: int,
    budget_zeichen: int,
    bekannt: Iterable[str] = (),
) -> Schleifenergebnis:
    """Die Runden eines Unterlaufs bis `fertig` mit bestandenem Beweis (06 §4). Jede Grenze ist
    `GrenzeErreicht`; den Arbeitsplatz setzt dann der Aufrufer zurück (`zuruecksetzen`). Jede
    andere Ausnahme (Anbieter, Programmfehler) verlangt ebenso das Zurücksetzen."""
    geheim = tuple(bekannt)
    beginn = uhr.jetzt()
    schema = rundenschema(WERKZEUGE)
    verlauf = [_Eintrag("system", system), _Eintrag("user", eingabe)]
    rohausgaben: list[str] = []
    token_ein = token_aus = 0
    letzter: str | None = None
    gleich = 0
    fehlversuche = 0
    lesezugriff = _GeschwaerztLesen(PlatzLesen(platz), geheim)

    def grenze(text: str) -> GrenzeErreicht:
        return GrenzeErreicht(text, tuple(rohausgaben))

    def restzeit() -> float:
        rest = grenzen.zeitlimit_s - (uhr.jetzt() - beginn).total_seconds()
        if rest < MIN_RESTZEIT_S:
            raise grenze(f"Zeitlimit des Laufs erreicht ({grenzen.zeitlimit_s} s)")
        return rest

    def befehlslimit() -> int:  # kein Befehl läuft über das Zeitlimit des Laufs hinaus
        return max(1, min(zeitlimit_befehl_s, int(restzeit())))

    for runde in range(1, grenzen.max_runden + 1):
        rest = restzeit()
        try:
            antwort = anfrage(_verlauf_einpassen(verlauf, budget_zeichen), int(rest))
        except Exception as e:  # ein Zeitlimit beim Anbieter ist die Grenze des Laufs (06 §4)
            restzeit()
            raise e
        rohausgaben.append(antwort.text)
        token_ein += antwort.token_eingabe
        token_aus += antwort.token_ausgabe
        fehler: list[str]
        wert: Any = None
        if antwort.zu_lang:
            fehler = ["Antwort zu lang, fasse dich kürzer"]
        else:
            try:
                wert = schema_modul.ausgabe_lesen(antwort.text)
                fehler = schema_modul.validieren(schema, wert)
            except schema_modul.SchemaFehler as problem:
                fehler = [str(problem)]
        verlauf.append(_Eintrag("assistant", antwort.text))
        if fehler:  # zählt als Runde, Reparaturanfrage wie 05 §5
            verlauf.append(
                _Eintrag(
                    "user",
                    f"Deine Antwort war ungültig: {'; '.join(fehler)}. "
                    "Antworte erneut, vollständig, nur mit dem JSON-Objekt.",
                )
            )
            continue
        werkzeug, argumente = wert["werkzeug"], wert["argumente"]
        aufruf = json.dumps([werkzeug, argumente], sort_keys=True, ensure_ascii=False)
        gleich = gleich + 1 if aufruf == letzter else 1
        letzter = aufruf
        if gleich > grenzen.max_gleiche_aufrufe:
            raise grenze(
                f"Derselbe Aufruf {gleich}-mal in Folge (max_gleiche_aufrufe "
                f"{grenzen.max_gleiche_aufrufe})"
            )
        start = uhr.jetzt()
        fertig_text: str | None = None
        try:
            if werkzeug == "lesen":
                ergebnis, erfolg = lesen(lesezugriff, argumente)
            elif werkzeug == "suchen":
                ergebnis, erfolg = suchen(lesezugriff, argumente)
            elif werkzeug == "aendern":
                ergebnis, erfolg = aendern(platz, argumente)
            elif werkzeug == "ausfuehren":
                ergebnis, erfolg = ausfuehren(
                    platz, argumente, erlaubt=erlaubt, zeitlimit_s=befehlslimit(), bekannt=geheim
                )
            else:  # fertig
                zusammenfassung = str(argumente.get("zusammenfassung") or "")
                if beweis is None:
                    ergebnis, erfolg = "Kein Beweis im Planschritt", True
                else:
                    try:
                        if beweis.befehl in GESPERRTE_BEFEHLE:
                            raise BefehlNichtErlaubt(f"Befehl nicht erlaubt: {beweis.befehl!r}")
                        erfolg, ergebnis = beweis_ausfuehren(platz, beweis, befehlslimit(), geheim)
                    except _WERKZEUGFEHLER as e:
                        erfolg, ergebnis = False, f"{type(e).__name__}: {e}"
                if erfolg:
                    fertig_text = schwaerzen(zusammenfassung.replace("\x00", ""), bekannt=geheim)
                else:
                    fehlversuche += 1
                    ergebnis = "Beweis nicht bestanden: " + ergebnis
        except _WERKZEUGFEHLER as e:
            ergebnis, erfolg = f"{type(e).__name__}: {e}", False
        # Erst NUL weg, dann schwärzen: Ein Geheimnis mit eingestreutem NUL (UTF-16, Ausgaben)
        # entginge sonst den Mustern und stünde nach dem Entfernen im Klartext da.
        ergebnis = kuerzen_geschwaerzt(
            ergebnis.replace("\x00", ""), ERGEBNIS_GRENZE, bekannt=geheim
        )
        dauer_ms = int((uhr.jetzt() - start).total_seconds() * 1000)
        melder.werkzeug(
            runde, werkzeug, _geschwaerzt(argumente, geheim), ergebnis, erfolg, dauer_ms
        )
        if fertig_text is not None:
            return Schleifenergebnis(
                fertig_text, ergebnis, tuple(rohausgaben), token_ein, token_aus, runde
            )
        if werkzeug == "fertig" and fehlversuche >= grenzen.max_beweisversuche:
            raise grenze(
                f"Beweis {fehlversuche}-mal nicht bestanden (max_beweisversuche "
                f"{grenzen.max_beweisversuche})"
            )
        pfad = argumente.get("pfad") if werkzeug in ("lesen", "suchen", "aendern") else None
        verlauf.append(_Eintrag("user", ergebnis, werkzeug=werkzeug, pfad=str(pfad or "")))
    raise grenze(f"Rundengrenze erreicht (max_runden {grenzen.max_runden})")


# --- Abschluss im Arbeitsplatz (06 §4 „Abschluss eines Unterlaufs“, 07 §6) ------------------------


def commit_nachricht(nr: object, ziel: str, issue_nr: int | None, lauf_nummer: int) -> str:
    """`Schritt <nr>: <ziel>` (erste Zeile höchstens 72 Zeichen), Leerzeile, Marken (05 §10.8)."""
    kopf = f"Schritt {nr}: "
    titel = kopf + kuerzen_geschwaerzt(" ".join(ziel.split()), TITEL_GRENZE - len(kopf))
    aufgabe = f"#{issue_nr}" if issue_nr is not None else "-"
    return f"{titel}\n\nSchwabencode-Aufgabe: {aufgabe}\nSchwabencode-Lauf: {lauf_nummer}"


def _git(platz: Arbeitsplatz, *argumente: str) -> str:
    erg = platz.git(*argumente)
    if erg.exit_code != 0 or erg.zeitlimit_erreicht:
        raise ArbeitsplatzFehler(
            f"git {argumente[0]} gescheitert: " + kuerzen_geschwaerzt(erg.ausgabe, 2000, ende=True)
        )
    return erg.ausgabe


def geschuetzt_geaendert(status: str) -> list[str]:
    """Die Pfade aus `status --porcelain` unter `.schwabencode/` (jede Schreibweise). So fällt
    auch eine Änderung über einen Verweis oder durch einen Projektbefehl auf (06 Z.126)."""
    treffer = []
    for zeile in status.splitlines():
        for pfad in zeile[3:].split(" -> "):
            teile = [t for t in pfad.strip().strip('"').split("/") if t not in ("", ".")]
            if teile and teile[0].casefold() == ".schwabencode":
                treffer.append(pfad.strip())
    return treffer


def festschreiben(platz: Arbeitsplatz, nachricht: str) -> str | None:
    """Commit des Programms, wenn `status --porcelain` Änderungen zeigt; sonst `None` (05 §10.8:
    „keine Änderung nötig“). Gibt die Kennung des neuen Kopfes zurück. Eine Änderung unter
    `.schwabencode/` ist `GrenzeErreicht`: nichts wird festgeschrieben."""
    status = _git(platz, "status", "--porcelain")
    if not status.strip():
        return None
    if geschuetzt := geschuetzt_geaendert(status):
        raise GrenzeErreicht(
            "Änderung unter .schwabencode/ nicht erlaubt: " + ", ".join(sorted(geschuetzt))
        )
    _git(platz, "add", "-A")
    _git(platz, "commit", "-m", nachricht)
    return _git(platz, "rev-parse", "HEAD").strip()


def zuruecksetzen(platz: Arbeitsplatz, commit: str) -> None:
    """Nach einer Grenze: `reset --hard` auf den letzten Commit und `clean -fd` (06 §4)."""
    _git(platz, "reset", "--hard", commit)
    _git(platz, "clean", "-fd")
