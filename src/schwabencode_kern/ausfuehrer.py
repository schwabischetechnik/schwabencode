# SPDX-License-Identifier: EUPL-1.2
"""Schritt-Ausführer: führt eine Schrittdefinition gegen das Gateway aus (docs/spec/06 §3).

Einzige Stelle, die `llm` importiert und ein Gateway erzeugt (`gateway_fuer`). Die Brücke und die
Messung rufen `gateway_fuer` und reichen das Ergebnis an `ausfuehren` weiter.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from schwabencode_kern import arbeitsschleife
from schwabencode_kern import paket as paket_modul
from schwabencode_kern import schema as schema_modul
from schwabencode_kern.arbeitsplatz import Arbeitsplatz
from schwabencode_kern.definition import Definition, Frage
from schwabencode_kern.git import GitNetzfehler
from schwabencode_kern.llm import (
    AnbieterFehler,
    Gateway,
    HttpGateway,
    Nachricht,
    ScheinGateway,
    SchemaModus,
    Transport,
)
from schwabencode_kern.paket import Paket, Profil, Rohdaten
from schwabencode_kern.schnittstellen import Melder, Uhr

MIN_RESTZEIT_S = 10

# Der Haken bekommt die Ausgabe und die Kennung der Frage, für die sie gilt (`None` bei der
# Gesamtprüfung und bei einer Definition ohne Zerlegung je Frage), und liefert Fehlertexte (A232).
# Je Anfrage sieht er deren Ausgabe: bei einer Frage mit `felder` nur diese Felder, bei
# geteiltem Paket die Ausgabe je Teil (A771).
Programmregel = Callable[[dict[str, Any], str | None, Rohdaten], list[str]]


class ZeitlimitErreicht(RuntimeError):
    """Vor einer Anfrage blieben weniger als zehn Sekunden vom Zeitlimit des Laufs.

    `rohausgaben` trägt die bis dahin erhaltenen Antworten; der Lauf behält sie (02 Z.182)."""

    def __init__(self, text: str, rohausgaben: tuple[str, ...] = ()) -> None:
        super().__init__(text)
        self.rohausgaben = rohausgaben


class AusgabeUngueltig(RuntimeError):
    """Die Ausgabe blieb auch nach allen Reparaturversuchen ungültig (05 §5).

    `rohausgaben` trägt alle bis dahin erhaltenen Antworten; der Lauf behält sie (02 Z.182)."""

    def __init__(self, text: str, rohausgaben: tuple[str, ...] = ()) -> None:
        super().__init__(text)
        self.rohausgaben = rohausgaben


class RohdatenQuelle(Protocol):
    """Was die Brücke dem Ausführer liefert (06 §3 Punkt 3)."""

    def holen(self) -> Rohdaten:
        """Die Rohdaten zu Beginn des Laufs."""
        ...

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        """Rohdaten für Folgefragen, zum Beispiel Suchtreffer zu den Begriffen der Erkundung."""
        ...


@dataclass(frozen=True)
class Verbindung:
    """Einstellungen einer LLM-Verbindung (02, Art `llm`)."""

    basis_url: str
    api_schluessel: str = field(default="", repr=False)  # nie in Protokollen (A1696)
    schema_modus: SchemaModus = "json_schema"
    zeitlimit_s: int = 600  # je Anfrage; die Restzeit des Laufs kann es senken (02 Z.54)


@dataclass(frozen=True)
class Modellprofil:
    name: str
    modell: str
    eingabe_budget: int = 16000
    ausgabe_budget: int = 4000
    zeichen_je_token: float = 3.0
    kontextfenster: int = 32000
    verbindung: Verbindung | None = None  # leer = Schein-KI


@dataclass(frozen=True)
class ScheinEinstellung:
    """Was die Brücke der Schein-KI mitgibt: Ordner der Antworten, Fallname, Runde (06 §2) und
    für die Unterläufe der Umsetzung den Teil der Kennung (`1` aus `umsetzung:1`)."""

    ordner: Path
    fall: str = "standard"
    runde: int = 1
    teil: str = ""


@dataclass(frozen=True)
class Laufergebnis:
    ausgabe: dict[str, Any]
    eingabe: tuple[Paket, ...]
    rohausgaben: tuple[str, ...]
    token_eingabe: int
    token_ausgabe: int
    dauer_ms: int
    gekuerzt: bool
    modell: str  # `schein` bei der Schein-KI, sonst der Modellname


def eingabe_json(pakete: Sequence[Paket]) -> list[dict[str, Any]]:
    """`Lauf.eingabe` eines KI-Laufs (02 Z.178): die Pakete, wie `Paket.als_json` sie schreibt,
    in der Reihenfolge des Baus und ohne weitere Hülle (A96)."""
    return [json.loads(p.als_json()) for p in pakete]


def gateway_fuer(
    profil: Modellprofil,
    schein: ScheinEinstellung | None = None,
    *,
    uhr: Uhr,
    schein_erzwingen: bool = False,
    transport: Transport | None = None,
) -> Gateway:
    """Einziger Erzeuger eines Gateways. Ohne Verbindung im Profil oder mit `schein_erzwingen`
    (`SC_SCHEIN_KI=1`) liefert sie die Schein-KI und verlangt dafür `schein`."""
    if profil.verbindung is None or schein_erzwingen:
        if schein is None:
            raise ValueError("Die Schein-KI braucht ScheinEinstellung")
        return ScheinGateway(
            schein.ordner,
            uhr,
            fall=schein.fall,
            runde=schein.runde,
            teil=schein.teil,
            zeichen_je_token=profil.zeichen_je_token,
        )
    v = profil.verbindung
    return HttpGateway(
        v.basis_url,
        uhr,
        api_schluessel=v.api_schluessel,
        schema_modus=v.schema_modus,
        zeichen_je_token=profil.zeichen_je_token,
        transport=transport,
        zeitlimit_s_verbindung=v.zeitlimit_s,
    )


def wiederholbar(e: BaseException) -> bool:
    """Ob ein Lauf nach diesem Fehler als technischer Fehler wiederholt wird (W3, A537, A598).

    Der Kern entscheidet, weil die Brücke `llm` nicht importieren darf. Ein vorübergehender
    Netzfehler von git (Spiegel holen, Hochladen) ist technisch wie ein Anbieterfehler (R7)."""
    if isinstance(e, (ZeitlimitErreicht, GitNetzfehler)):
        return True
    return isinstance(e, AnbieterFehler) and e.wiederholbar


def _leer(wert: Any) -> bool:
    return wert is None or wert == "" or wert == [] or wert == {}


def zusammenfuehren(ausgaben: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Listenfelder werden aneinandergehängt, sonst gewinnt der erste nichtleere Wert (05 §4)."""
    ergebnis: dict[str, Any] = {}
    schluessel = list(dict.fromkeys(k for a in ausgaben for k in a))
    for k in schluessel:
        werte = [a[k] for a in ausgaben if k in a]
        if all(isinstance(w, list) for w in werte):
            ergebnis[k] = [x for w in werte for x in w]
        else:
            ergebnis[k] = next((w for w in werte if not _leer(w)), werte[0])
    return ergebnis


def schein_name(frage: Frage | None, ebene: str | None) -> str:
    """Der Name der Anfrage, nach dem die Schein-KI ihre Datei wählt (06 §2): die Kennung der
    Frage, sonst die Ebene, sonst `antwort`."""
    if frage is not None:
        return frage.kennung
    return ebene if ebene is not None else "antwort"


def _system(
    d: Definition,
    rahmen: str,
    frage: Frage | None,
    ebene: str | None,
    projektname: str,
    runde: int,
) -> str:
    prompt = d.prompt
    punkte = d.ebenen[ebene] if ebene is not None else ""
    if frage is not None and "{{frage}}" not in prompt:
        prompt = prompt + "\n\n" + frage.text
    if ebene is not None and "{{pruefpunkte}}" not in prompt:
        prompt = prompt + "\n\n" + punkte
    for platzhalter, wert in (
        ("{{frage}}", frage.text if frage is not None else ""),
        ("{{ebene}}", ebene or ""),
        ("{{pruefpunkte}}", punkte),
        ("{{projektname}}", projektname),
        ("{{runde}}", str(runde)),
    ):
        prompt = prompt.replace(platzhalter, wert)
    return rahmen + "\n\n" + prompt if rahmen else prompt


@dataclass
class _Lauf:
    """Der veränderliche Stand eines Ablaufs."""

    rohausgaben: list[str]
    token_eingabe: int = 0
    token_ausgabe: int = 0


def ausfuehren(
    definition: Definition,
    profil: Modellprofil,
    rohdaten: RohdatenQuelle,
    gateway: Gateway,
    uhr: Uhr,
    melder: Melder,
    *,
    rahmen: str = "",
    ebene: str | None = None,
    projektname: str = "",
    runde: int = 1,
    programmregeln: Programmregel | None = None,
    bekannt: Iterable[str] = (),
    temperatur: float | None = None,
) -> Laufergebnis:
    """Führt einen KI-Schritt aus: Zerlegung, Paket, Anfrage, Prüfung, Reparatur, Zusammenführung.

    `rahmen` ist der Text von `_gemeinsam/rahmen.md`. `ebene` gilt bei `audit`, `runde` ist die
    Plan-Runde oder der Durchgang. `programmregeln` prüft die Ausgabe zusätzlich zum Schema; er
    bekommt je Anfrage die Kennung der Frage und deren Ausgabe (bei `felder` nur diese Felder,
    bei geteiltem Paket je Teil), bei der Gesamtprüfung `None` und die Gesamtausgabe, und als
    dritte Angabe die Quellen (`quellen`: die Rohdaten samt den bisherigen Antworten).
    `bekannt` sind die Geheimwerte, die das Paket schwärzt; der Schlüssel des Profils kommt hier
    dazu (A832). `temperatur` ersetzt die der Definition (Arm 2 im Diff-Review, 05 §10.11)."""
    if isinstance(bekannt, str):  # ein nackter Wert würde Zeichen für Zeichen geschwärzt
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    if temperatur is not None and definition.modell is not None:
        definition = replace(definition, modell=replace(definition.modell, temperatur=temperatur))
    schluessel = profil.verbindung.api_schluessel if profil.verbindung else ""
    geheim = (*bekannt, schluessel) if schluessel else tuple(bekannt)
    beginn = uhr.jetzt()
    stand = _Lauf([])
    paket_profil = Profil(profil.eingabe_budget, profil.zeichen_je_token)
    zerlegt = definition.zerlegung == "je_frage" and bool(definition.fragen)
    auftraege: list[Frage | None] = list(definition.fragen) if zerlegt else [None]
    roh: dict[str, str | Sequence[str]] = dict(rohdaten.holen())
    pakete: list[Paket] = []
    je_frage: list[dict[str, Any]] = []
    for nummer, frage in enumerate(auftraege, 1):
        if zerlegt:
            melder.melden(f"Frage {nummer} von {len(auftraege)}")
        schema = definition.schema
        if frage is not None and frage.felder:
            schema = schema_modul.teilschema(schema, list(frage.felder))
        teile: list[dict[str, Any]] = []
        system = _system(definition, rahmen, frage, ebene, projektname, runde)
        for p in paket_modul.zusammenstellen(
            definition, paket_profil, roh, frage, system, bekannt=geheim
        ):
            pakete.append(p)
            nachrichten = [Nachricht("system", system), Nachricht("user", p.als_markdown())]
            teile.append(
                _anfragen(
                    definition,
                    profil,
                    gateway,
                    uhr,
                    beginn,
                    stand,
                    nachrichten,
                    schema,
                    schein_name(frage, ebene),
                    programmregeln,
                    frage.kennung if frage is not None else None,
                    roh,
                )
            )
        ausgabe = zusammenfuehren(teile) if len(teile) > 1 else teile[0]
        je_frage.append(ausgabe)
        if frage is not None:
            roh["antwort:" + frage.kennung] = json.dumps(ausgabe, ensure_ascii=False, indent=2)
            roh.update(rohdaten.ergaenzen(frage, ausgabe))
    gesamt = zusammenfuehren(je_frage) if len(je_frage) > 1 else je_frage[0]
    zusammengefuehrt = len(je_frage) > 1 or any(p.teil is not None for p in pakete)
    if zusammengefuehrt or any(f is not None and f.felder for f in auftraege):
        fehler = schema_modul.validieren(definition.schema, gesamt)
        if not fehler and programmregeln is not None:
            fehler = programmregeln(gesamt, None, roh)
        if fehler:
            raise AusgabeUngueltig(
                "Gesamtausgabe ungültig: " + "; ".join(fehler), tuple(stand.rohausgaben)
            )
    dauer_ms = int((uhr.jetzt() - beginn).total_seconds() * 1000)
    return Laufergebnis(
        ausgabe=gesamt,
        eingabe=tuple(pakete),
        rohausgaben=tuple(stand.rohausgaben),
        token_eingabe=stand.token_eingabe,
        token_ausgabe=stand.token_ausgabe,
        dauer_ms=dauer_ms,
        gekuerzt=any(p.gekuerzt for p in pakete),
        modell="schein" if gateway.ist_schein else profil.modell,
    )


def _anfragen(
    d: Definition,
    profil: Modellprofil,
    gateway: Gateway,
    uhr: Uhr,
    beginn: datetime,
    stand: _Lauf,
    nachrichten: list[Nachricht],
    schema: dict[str, Any],
    name: str,
    programmregeln: Programmregel | None,
    frage: str | None,
    quellen: Rohdaten,
) -> dict[str, Any]:
    """Eine Anfrage mit Prüfung und Reparatur (05 §5). `frage` ist die Kennung der Frage und
    `quellen` sind die Quellen des Laufs, beides für den Haken `programmregeln`."""
    temperatur = d.modell.temperatur if d.modell is not None else 0.0
    max_ausgabe = d.budget.ausgabe_token if d.budget and d.budget.ausgabe_token > 0 else None
    versuche = d.lauf.reparaturversuche + 1
    for _ in range(versuche):
        rest = d.lauf.zeitlimit_s - (uhr.jetzt() - beginn).total_seconds()
        if rest < MIN_RESTZEIT_S:
            raise ZeitlimitErreicht(
                f"Zeitlimit des Laufs erreicht ({d.lauf.zeitlimit_s} s)", tuple(stand.rohausgaben)
            )
        antwort = gateway.anfragen(
            nachrichten,
            schema,
            modell=profil.modell,
            temperatur=temperatur,
            max_ausgabe_token=max_ausgabe or profil.ausgabe_budget,
            zeitlimit_s=int(rest),
            name=name,
        )
        stand.rohausgaben.append(antwort.text)
        stand.token_eingabe += antwort.token_eingabe
        stand.token_ausgabe += antwort.token_ausgabe
        fehler: list[str]
        wert: Any = None
        if antwort.abbruchgrund == "laenge":
            fehler = ["Antwort zu lang, fasse dich kürzer"]
        else:
            try:
                wert = schema_modul.ausgabe_lesen(antwort.text)
                fehler = schema_modul.validieren(schema, wert)
            except schema_modul.SchemaFehler as problem:
                fehler = [str(problem)]
            if not fehler and programmregeln is not None:
                fehler = programmregeln(wert, frage, quellen)
        if not fehler:
            return dict(wert)
        nachrichten = [
            *nachrichten,
            Nachricht("assistant", antwort.text),
            Nachricht(
                "user",
                f"Deine Antwort war ungültig: {'; '.join(fehler)}. "
                "Antworte erneut, vollständig, nur mit dem JSON-Objekt.",
            ),
        ]
    raise AusgabeUngueltig(f"Ausgabe ungültig nach {versuche} Versuchen", tuple(stand.rohausgaben))


def arbeiten(
    definition: Definition,
    profil: Modellprofil,
    rohdaten: RohdatenQuelle,
    gateway: Gateway,
    uhr: Uhr,
    melder: arbeitsschleife.Schleifenmelder,
    platz: Arbeitsplatz,
    *,
    beweis: arbeitsschleife.Beweis | None,
    erlaubt: Iterable[str],
    zeitlimit_befehl_s: int,
    rahmen: str = "",
    projektname: str = "",
    runde: int = 1,
    bekannt: Iterable[str] = (),
    restzeit_s: int | None = None,
) -> Laufergebnis:
    """Ein Unterlauf `umsetzung:<n>` im Modus „arbeiten“ (06 §4): Nachricht 1 sind Rahmen,
    Prompt und die Beschreibung der Werkzeuge, Nachricht 2 das Eingabepaket. Die Runden fragt
    die Schleife über diese Funktion an (Schein-Name `folge`, 06 §2). `geaenderte_dateien` und
    `commit` trägt danach das Programm ein (05 §10.8). Eine Grenze ist
    `arbeitsschleife.GrenzeErreicht`."""
    if isinstance(bekannt, str):
        raise TypeError("bekannt ist eine Folge von Werten, kein einzelner str")
    if definition.schleife is None:
        raise ValueError(f"{definition.kennung} hat keine Schleife")
    schluessel = profil.verbindung.api_schluessel if profil.verbindung else ""
    geheim = (*bekannt, schluessel) if schluessel else tuple(bekannt)
    beginn = uhr.jetzt()
    system = _system(definition, rahmen, None, None, projektname, runde)
    system = system + "\n\n" + arbeitsschleife.WERKZEUGBESCHREIBUNG
    pakete = paket_modul.zusammenstellen(
        definition,
        Profil(profil.eingabe_budget, profil.zeichen_je_token),
        dict(rohdaten.holen()),
        None,
        system,
        bekannt=geheim,
    )
    if len(pakete) != 1:
        raise ValueError("Die Umsetzung braucht genau ein Eingabepaket")
    temperatur = definition.modell.temperatur if definition.modell is not None else 0.0
    d_aus = definition.budget.ausgabe_token if definition.budget else 0
    max_ausgabe = d_aus if d_aus > 0 else profil.ausgabe_budget
    schema = arbeitsschleife.rundenschema(arbeitsschleife.WERKZEUGE)

    def anfrage(verlauf: Sequence[tuple[str, str]], rest_s: int) -> arbeitsschleife.Rundenantwort:
        antwort = gateway.anfragen(
            [Nachricht(rolle, inhalt) for rolle, inhalt in verlauf],
            schema,
            modell=profil.modell,
            temperatur=temperatur,
            max_ausgabe_token=max_ausgabe,
            zeitlimit_s=rest_s,
            name="folge",
        )
        return arbeitsschleife.Rundenantwort(
            antwort.text,
            antwort.token_eingabe,
            antwort.token_ausgabe,
            zu_lang=antwort.abbruchgrund == "laenge",
        )

    s = definition.schleife
    ergebnis = arbeitsschleife.schleife(
        platz,
        system=system,
        eingabe=pakete[0].als_markdown(),
        anfrage=anfrage,
        uhr=uhr,
        melder=melder,
        grenzen=arbeitsschleife.Grenzen(
            s.max_runden,
            s.max_beweisversuche,
            s.max_gleiche_aufrufe,
            # `restzeit_s`: was vom Zeitlimit des Laufs nach Spiegel und Abbild übrig ist (03 Z.248)
            definition.lauf.zeitlimit_s if restzeit_s is None else restzeit_s,
        ),
        beweis=beweis,
        erlaubt=frozenset(erlaubt),
        zeitlimit_befehl_s=zeitlimit_befehl_s,
        budget_zeichen=int(profil.eingabe_budget * profil.zeichen_je_token),
        bekannt=geheim,
    )
    return Laufergebnis(
        ausgabe={
            "zusammenfassung": ergebnis.zusammenfassung,
            "geaenderte_dateien": [],
            "beweis_ausgabe": ergebnis.beweis_ausgabe,
            "commit": None,
        },
        eingabe=tuple(pakete),
        rohausgaben=ergebnis.rohausgaben,
        token_eingabe=ergebnis.token_eingabe,
        token_ausgabe=ergebnis.token_ausgabe,
        dauer_ms=int((uhr.jetzt() - beginn).total_seconds() * 1000),
        gekuerzt=any(p.gekuerzt for p in pakete),
        modell="schein" if gateway.ist_schein else profil.modell,
    )
