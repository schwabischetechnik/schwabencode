# SPDX-License-Identifier: EUPL-1.2
"""Dienstschicht: nimmt die Ereignisse aus docs/spec/03 §8 an (Recht und Zustand prüfen, dann
die Wirkung aus `kette` anwenden).

Jedes öffentliche Ereignis läuft in der Transaktion des Speichers (`Speicher.ereignis`; 02 Z.344
und 03 Z.107: die Transaktion gehört zur Dienstschicht, 03 §9). Wird es abgelehnt (`Abgelehnt`)
oder bricht es sonst ab, nimmt der Speicher alles zurück, was es geschrieben hat (R9). Die Sperre
der Aufgabe stellt weiter der Aufrufer über `Speicher.aufgabe_sperren` her (03 §9 Z.245,
Umsetzung B3).
"""

import dataclasses
import json
import logging
import re
import weakref
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache, partial, wraps
from inspect import isfunction
from pathlib import Path
from types import MappingProxyType
from typing import Any

from schwabencode_kern import deploy, git
from schwabencode_kern import schema as schema_modul
from schwabencode_kern.arbeitsplatz import (
    Arbeitsplatz,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    PfadAusserhalb,
    container_name,
    handcontainer_name,
)
from schwabencode_kern.befund import (
    BefundSatz,
    Belegt,
    Dateizugriff,
    Gemeldet,
    Status,
    Wahl,
    befunde_aus_behauptungen,
    behauptungen_pruefen,
    belegen,
    fingerabdruck,
    zusammenfuehren,
)
from schwabencode_kern.befund import als_dict as befund_als_dict
from schwabencode_kern.befund import aus_dict as befund_aus_dict
from schwabencode_kern.definition import (
    Definition,
    LadeFehler,
    Projektdatei,
    SandboxWerte,
    ausgabeschemata,
    laden,
    schemaordner,
)
from schwabencode_kern.kette import (
    AKTIV,
    ANWENDUNGSNAME,
    MAX_PRUEF_RUNDE,
    NIE_UEBERSPRINGEN,
    OFFEN_LAUF,
    Aufgabe,
    Benachrichtigung,
    Chatnachricht,
    ChatRolle,
    Lauf,
    NeueAufgabe,
    NeuerLauf,
    Notiz,
    NotizQuelle,
    OutboxEintrag,
    Stand,
    Wirkung,
    aktuelle_runde,
    anlage_ablehnung,
    chat_eintraege,
    eintritt,
    erwartet,
    hinweis,
    meldung_mensch,
    stand_felder,
    unterlaeufe,
    wirkung,
    zurueckweisung,
)
from schwabencode_kern.kommentar import plan_als_markdown, soll_etiketten
from schwabencode_kern.paket import eingabe_kennwerte
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen
from schwabencode_kern.pruefungen.sperrliste import DiffTatsachen, aus_text
from schwabencode_kern.pruefungen.typen import (
    Befehlsergebnis,
    Dateiaenderung,
    Planschritt,
    Pruefbericht,
    Pruefeingabe,
)
from schwabencode_kern.rollen import Aktion, Kontext, darf
from schwabencode_kern.schnittstellen import Speicher
from schwabencode_kern.ssh import SshFehler
from schwabencode_kern.zustand import (
    SCHRITT_NACH_KENNUNG,
    Annahme,
    AufgabeZustand,
    Kette,
    LaufArt,
    LaufZustand,
    PauseGrund,
    Rolle,
    Vorgabe,
    aufgabe_uebergang_erlaubt,
    grundkennung,
    lauf_uebergang_erlaubt,
)

OHNE_RUNLAUF = frozenset({"chat", "deploy-integration", "deploy-live"})
FREIGABEN = frozenset({"entscheidungen", "plan-freigabe", "f-freigabe"})
GRUND_PFLICHT_SCHRITTE = frozenset({"plan-freigabe", "f-freigabe"})
_LEICHT = frozenset({"chat", "erkundung", "rueckblick"})
_PRUEFUNG = frozenset({"plan-review", "audit", "diff-review"})
_DEPLOY = frozenset({"deploy-integration", "deploy-live"})
_MIT_UNTERLAEUFEN = frozenset({"chat", "umsetzung", "audit", "diff-review"})


def ueberspringen_aktion(schritt: str) -> Aktion | None:
    """Das Recht, mit dem ein Mensch `schritt` überspringt (03 §7 „Überspringen von Hand“);
    `None`: niemand. Die Sperrliste prüft `Dienst.ueberspringen` selbst."""
    if schritt in _LEICHT:
        return Aktion.UEBERSPRINGEN_LEICHT
    if schritt in _PRUEFUNG:
        return Aktion.UEBERSPRINGEN_PRUEFUNG
    if schritt in _DEPLOY:
        return Aktion.UEBERSPRINGEN_DEPLOY
    return None


# Pausen, aus denen nur `fortsetzen_in` herausführt, nie zurück in den Schritt (03 Z.167, A731).
_NUR_FORTSETZEN_IN = frozenset({PauseGrund.PR_GESCHLOSSEN, PauseGrund.MERGE_OHNE_PRUEFUNG})
# W3: Anfang des `grund` eines Laufs, den das Programm nach technischem Fehler anlegt (A537).
WIEDERHOLUNG = "Wiederholung nach technischem Fehler"


class Abgelehnt(Exception):
    """Das Ereignis ist nicht zulässig (Recht oder Zustand). Es wurde nichts verändert."""


class ProjektLadefehler(Abgelehnt):
    """Eine Definition des Projekts (projekt.toml oder Ueberschreibung) ist fehlerhaft."""


class SpiegelNichtBereit(Exception):
    """Der Spiegel liefert die Projektquelle (noch) nicht: ein vorübergehender Serverzustand.
    Bewusst kein `Abgelehnt` (A451, A696): Ein Ereignis darf daran nicht still enden."""

    def __init__(self, grund: str) -> None:
        super().__init__(f"Spiegel nicht bereit: {grund}")
        self.grund = grund


class _QuelleGemerkt(Exception):
    """Intern: Die Projektquelle ist gescheitert, `gemerkt` ist ihr Fehler. Jeder Bedarf wirft eine
    NEUE Ausnahme mit `from gemerkt`: Das gemerkte Objekt wird nie erneut geworfen, sein
    `__traceback__` wächst nicht mit jedem Bedarf."""

    def __init__(self, gemerkt: Exception) -> None:
        super().__init__()
        self.gemerkt = gemerkt


class KiWegeFehlen(RuntimeError):
    """Programmfehler (A800): Der Dienst soll über einen KI-Lauf entscheiden, hat aber keine Menge
    `ki_wege` bekommen. Bewusst kein `Abgelehnt`: Kein Aufrufer darf ihn als fachliche Ablehnung
    behandeln."""


@dataclass(frozen=True)
class Akteur:
    rolle: Rolle | None
    ist_instanz_admin: bool = False

    @property
    def wirksam(self) -> Rolle | None:
        return Rolle.ADMIN if self.ist_instanz_admin else self.rolle


def _kandidat_gewaehlt(ausgabe: Mapping[str, Any]) -> None:
    """05 §10.F2: bei der Annahme von `f-ursache` ist `gewaehlt` Pflicht, der Rang eines der
    Kandidaten (Annahme A82)."""
    wert = ausgabe.get("gewaehlt")
    kandidaten = ausgabe.get("kandidaten")
    raenge = (
        {k.get("rang") for k in kandidaten if isinstance(k, Mapping)}
        if isinstance(kandidaten, list)
        else None
    )
    _verlangen(
        isinstance(wert, int) and not isinstance(wert, bool) and (raenge is None or wert in raenge),
        "Bei der Annahme muss ein Kandidat gewählt sein",
    )


def _felder_aenderbar(kennung: str, felder: Mapping[str, Any]) -> None:
    """09 Z.92 (A194): vor der Annahme änderbar sind nur die Felder aus
    `schema.ANNAHME_FELDER[kennung]`; jedes andere Feld und jeder andere Schritt wird abgelehnt."""
    fremd = sorted(set(felder) - schema_modul.ANNAHME_FELDER.get(kennung, frozenset()))
    _verlangen(
        not fremd,
        f"Im Schritt {kennung} ist vor der Annahme nicht änderbar: {', '.join(fremd)}",
    )


def _fixplan_vorhanden(ausgabe: Mapping[str, Any], fixplaene: Mapping[str, Any]) -> None:
    """03 §5 Z.146, 05 §10.F5: die Freigabe braucht den Fixplan des gewählten Wegs aus
    `f-validieren`; ohne ihn wird abgelehnt (Annahme A81)."""
    weg = ausgabe.get("weg")
    _verlangen(
        isinstance(weg, str) and fixplaene.get(weg) is not None,
        "Zum gewählten Weg liegt kein Fixplan aus f-validieren vor",
    )


def _entwurf_zahl(ausgabe: Mapping[str, Any]) -> None:
    """05 §10.0: `unteraufgaben` ist bei `aufgabe` leer, bei `epic` 2 bis 12 Einträge; sonst wird
    die Annahme von `chat:entwurf` abgelehnt (Annahme A83). Ohne `art` gibt es nichts zu prüfen."""
    art = ausgabe.get("art")
    unter = ausgabe.get("unteraufgaben")
    n = len(unter) if isinstance(unter, list | tuple) else 0
    if art == "epic":
        _verlangen(2 <= n <= 12, "Ein Epic braucht 2 bis 12 Unteraufgaben")
    elif art == "aufgabe":
        _verlangen(n == 0, "Eine Aufgabe hat keine Unteraufgaben")


def _lauf_commit(lauf: Lauf) -> str:
    """Der Commit eines Laufs, soweit sein Schema ihn kennt (A91): `pruefungen` und die beiden
    Deploys tragen `commit` in der Ausgabe. Ein Lauf ohne Ergebnis hat keinen Commit (leer)."""
    if grundkennung(lauf.schritt) not in ("pruefungen", *_DEPLOY) or not lauf.ausgabe:
        return ""
    commit = lauf.ausgabe["commit"]
    assert isinstance(commit, str)
    return commit


def _umsetzung_commit_verlangen(kennung: str, ausgabe: Mapping[str, Any]) -> None:
    """E2/A91: Das Schema `umsetzung` erlaubt `commit: null` (die KI kennt den Commit nicht, das
    Programm trägt ihn nach dem Beweis ein). Angenommen wird ein Ergebnis nur mit Commit."""
    if grundkennung(kennung) == "umsetzung":
        commit = ausgabe.get("commit")
        _verlangen(isinstance(commit, str) and bool(commit), "Der Commit der Umsetzung fehlt")


_BEWEIS_TEST = {"befehl": "test", "argumente": [], "erwartet": "gruen"}


def _planschritt(
    nr: int, ziel: str, dateien: list[str], aenderung: str, befehl: str
) -> dict[str, Any]:
    """Ein Nacharbeit-Planschritt in der Form von `plan.schritte` (05 §8, 03 Z.89)."""
    return {
        "nr": nr,
        "art": "aenderung",
        "ziel": ziel,
        "dateien": dateien,
        "aenderung": aenderung,
        "beweis": {**_BEWEIS_TEST, "befehl": befehl},
    }


def nacharbeit_aus_befunden(saetze: Sequence[BefundSatz]) -> tuple[Mapping[str, Any], ...]:
    """03 Z.89, Z.128: je belegtem Befund ein Planschritt; `ziel` ist sein Titel, `dateien` seine
    Datei, `aenderung` sein Vorschlag, `beweis` der Befehl `test` (A189)."""
    belegt = [x.befund for x in saetze if x.status.sperrt]
    return tuple(
        _planschritt(n, b.titel, [b.datei] if b.datei else [], b.vorschlag, "test")
        for n, b in enumerate(belegt, 1)
    )


def nacharbeit_aus_pruefungen(
    pruefungen: Sequence[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    """03 Z.89, Z.155: je gescheiterter sperrender Prüfung ein Planschritt „Prüfung <name>
    bestehen“ mit ihrer Ausgabe; ist sie ein Projektbefehl (Art `befehl`, 08 §1), ist `beweis`
    dieser Befehl. Die Liste ist nie leer: ohne benannte Prüfung gilt ein Planschritt „Prüfungen
    bestehen“ (A189)."""
    gescheitert = [x for x in pruefungen if x["sperrend"] and not x["bestanden"]]
    if not gescheitert:
        return (_planschritt(1, "Prüfungen bestehen", [], "", "test"),)
    return tuple(
        _planschritt(
            n,
            f"Prüfung {x['name']} bestehen",
            [],
            x["ausgabe"],
            x["name"] if x["art"] == "befehl" else "test",
        )
        for n, x in enumerate(gescheitert, 1)
    )


def ueberfaellige_laeufe(
    laeufe: Iterable[Lauf], jetzt: datetime, zeitlimit_s: Callable[[str], int]
) -> tuple[Lauf, ...]:
    """03 Z.248 (A4k-3a): die Läufe im Zustand `laeuft`, deren `begonnen_am` älter ist als das
    Zeitlimit ihrer Schrittdefinition (`zeitlimit_s(kennung)`) plus 120 Sekunden. Ein laufender
    Lauf ohne `begonnen_am` gilt als überfällig (A190). Den Wiederanlauf-Job baut B5."""
    return tuple(
        x
        for x in laeufe
        if x.zustand is LaufZustand.LAEUFT
        and (
            x.begonnen_am is None
            or jetzt - x.begonnen_am > timedelta(seconds=zeitlimit_s(x.schritt) + 120)
        )
    )


WORKER_ABBRUCH = "Worker-Abbruch"


def _pruef_grund(ausgabe: Mapping[str, Any]) -> str:
    """Der Grund, mit dem das Programm einen Lauf `pruefungen` zurückweist (03 Z.155, A183):
    die Namen der gescheiterten sperrenden Prüfungen."""
    namen = [x["name"] for x in ausgabe["pruefungen"] if x["sperrend"] and not x["bestanden"]]
    if not namen:
        return "Prüfungen nicht bestanden"
    return "Sperrende Prüfung gescheitert: " + ", ".join(namen)


def _plan_zurueckgewiesen(laeufe: Sequence[Lauf]) -> bool:
    """Ob die Plankorrektur auf eine Zurückweisung der Freigabe folgt (05 Z.393, A218): der letzte
    Lauf `plan-freigabe` ist zurückgewiesen, und danach wurde keine `plankorrektur` angenommen."""
    freigaben = [i for i, x in enumerate(laeufe) if grundkennung(x.schritt) == "plan-freigabe"]
    if not freigaben or laeufe[freigaben[-1]].zustand is not LaufZustand.ZURUECKGEWIESEN:
        return False
    return not any(
        grundkennung(x.schritt) == "plankorrektur" and x.zustand is LaufZustand.ANGENOMMEN
        for x in laeufe[freigaben[-1] + 1 :]
    )


def _letzter(
    a: Aufgabe, laeufe: Sequence[Lauf], kennung: str, nur_durchgang: bool = False
) -> Lauf | None:
    """Der letzte angenommene Lauf des Schritts `kennung` (auch ein übersprungener), mit
    `nur_durchgang` nur aus der aktuellen Runde. Die Lesart von `_stand` und von W2."""
    treffer = [
        x
        for x in laeufe
        if grundkennung(x.schritt) == kennung
        and x.zustand is LaufZustand.ANGENOMMEN
        and (not nur_durchgang or x.runde == aktuelle_runde(a, x.schritt))
    ]
    return treffer[-1] if treffer else None


# W2, E16 (03 Z.158–159): welche Zurückweisung zu welchem Schritt gehört.
_ZURUECKWEISUNG_AUS = {
    "plankorrektur": "plan-freigabe",
    "f-wege": "f-freigabe",
    "f-ursache": "f-ursache",
}

# W2: Quelle ← Schritt des Vorgängerlaufs (05 §3, plan-b4c-p23 §2.1).
_VORGAENGER_QUELLEN = {
    "erkundung": "erkundung",
    "sammlung": "f-sammeln",
    "ursache": "f-ursache",
    "wege": "f-wege",
}


def _vorgaenger_text(lauf: Lauf) -> str:
    """Die Ausgabe eines angenommenen Vorgängerlaufs als JSON-Text; ein übersprungener ist „leer
    mit Grund“ (E1, A597)."""
    if lauf.art is LaufArt.UEBERSPRUNGEN:
        return f"(übersprungen: {lauf.grund})"
    return json.dumps(lauf.ausgabe, ensure_ascii=False, indent=2)


def _verlangen(bedingung: bool, text: str) -> None:
    if not bedingung:
        raise Abgelehnt(text)


def aufgabentext(a: Aufgabe) -> str:
    """Der Text der Aufgabe, aus `titel` und `beschreibung` zusammengesetzt; es gibt keinen
    zweiten gespeicherten Text (Kernplan A4r-3, A273)."""
    return "\n\n".join(t for t in (a.titel, a.beschreibung) if t)


@dataclass(frozen=True)
class Messwerte:
    """Was der Ausführer über einen Lauf misst (`ausfuehrer.Laufergebnis`, 02 Schrittlauf):
    Modellkennung (`schein` bei der Schein-KI), Dauer und Token. Die Brücke reicht sie an
    `lauf_ergebnis` bzw. `lauf_fehlgeschlagen` (Kernplan A4r-2, A270)."""

    modell: str = ""
    dauer_ms: int | None = None
    token_eingabe: int | None = None
    token_ausgabe: int | None = None


def _gemessen(lauf: Lauf, messwerte: Messwerte | None, beendet_am: datetime | None) -> Lauf:
    """Setzt Messwerte und Ende am Lauf; ohne Angabe bleibt, was er schon trägt."""
    if messwerte is not None:
        lauf = replace(
            lauf,
            modell=messwerte.modell,
            dauer_ms=messwerte.dauer_ms,
            token_eingabe=messwerte.token_eingabe,
            token_ausgabe=messwerte.token_ausgabe,
        )
    return lauf if beendet_am is None else replace(lauf, beendet_am=beendet_am)


def _version_pruefen(a: Aufgabe, erwartete_version: int | None) -> None:
    """02 Z.346, A4q-3 (A179): die EINE Prüfstelle des optimistischen Sperrens, gleich nach
    `aufgabe_sperren`. Ohne Angabe (`None`, alle Programmereignisse) wird nicht verglichen."""
    _verlangen(
        erwartete_version is None or erwartete_version == a.version,
        "Der Stand hat sich geändert, bitte neu laden",
    )


# A576 (Schnittstellenerweiterung nach K4, 13.12.2026): der Stand des Hauptzweigs für die
# Belegprüfung von plan-review (03 Z.117, 05 §7). Eine Fabrik wie `ArbeitsplatzFabrik`, kein
# Protokoll in `schnittstellen` (01 Z.87). Nur lokal, nie Netz; ein Fehler ist eine Ausnahme,
# nie `None`. Im Betrieb liefert `dienst_fuer` sie immer, Kerntests eine aus dem Arbeitsspeicher.
Hauptzweigleser = Callable[[], Dateizugriff]

KEIN_HAUPTZWEIG = "Belegprüfung nicht möglich: kein Hauptzweig"

# E15: Fehler des Lesers, die keine Programmierfehler sind, werden eine Ablehnung (A577).
_PROGRAMMIERFEHLER = (TypeError, AttributeError, NameError, LookupError, AssertionError)


@cache
def _mitgelieferte_schemata() -> Mapping[str, dict[str, Any]]:
    """Die aufgelösten Schemata der mitgelieferten Schrittdefinitionen (`schritte/`)."""
    return ausgabeschemata(Path(__file__).resolve().parents[2] / "schritte")


class Dienst:
    def __init__(
        self,
        speicher: Speicher,
        schemata: Mapping[str, dict[str, Any]] | None = None,
        projekt: Path | Callable[[], Path | None] | None = None,
        projekt_kurz: str = "",
        *,
        fabriken: "Mapping[str, ArbeitsplatzFabrik]" = MappingProxyType({}),
        hauptzweig: Hauptzweigleser | None = None,
        ki_wege: Container[str] | None = None,
        ladefehler: Callable[[str], None] | None = None,
        planbefehle: Callable[[], frozenset[str] | None] | None = None,
        profilmodelle: Callable[[], Mapping[str, str]] | None = None,
    ) -> None:
        """`schemata`: aufgelöste Ausgabeschemata nach Ordnername der Schrittdefinition
        (`definition.ausgabeschemata`). Ohne Angabe gelten die mitgelieferten. `projekt`: der
        Ordner mit den Projektanpassungen (05 Abschnitt 9) oder ein Callable, das den
        Ordner oder `None` liefert. Die Quelle wird beim ersten Bedarf einmal je Dienst
        aufgerufen. Bei einem Fehler merkt sich der Dienst die Ausnahme; ab dem 2. Bedarf wirft
        er eine neue Ausnahme `from` der gemerkten (A1485, A1553).
        `projekt_kurz`: die Kennung des Projekts (02 Z.79 `kurz`), die einzige Quelle von
        `Aufgabe.projekt` (A178). `fabriken`: die Arbeitsplatz-Fabriken nach Arbeitsort (07 §1),
        die einzige Quelle für die Handprüfung (A704). Ohne Angabe ist keine konfiguriert (B3).
        `hauptzweig`: der Leser des Hauptzweigs für die Belegprüfung von plan-review (A576).
        Ohne ihn wird ein nicht übersprungener plan-review nicht angenommen (A585).
        `ki_wege`: die Laufkennungen mit ausführbarem KI-Weg (im Betrieb die Positivliste der
        Brücke, A800). Ohne Angabe ist sie nicht übergeben; das ist ein Programmfehler, sobald
        der Dienst über einen KI-Lauf entscheidet. Die leere Menge ist gültig (kein KI-Weg).
        `planbefehle`: die Quelle der Befehlsnamen des Projekts für das Umfeld der Planschritte
        (`befehle`). Sie wird bei jedem Umfeld neu gelesen (A1458). Ohne sie und bei `None` als
        Ergebnis trägt das Umfeld kein `befehle`; eine leere Menge ist eine Menge (A1457).
        `ladefehler`: Melder für ein `ProjektLadefehler` des äußersten Ereignisses, gerufen nach
        der Rücknahme; ein Fehler des Melders wird protokolliert, die Ausnahme geht weiter
        (A1357, A1358).
        `profilmodelle`: Modell je Profilname, für die Wahl des Profils von Arm 2 im Diff-Review
        (05 §10.11, `arm2`). Ohne sie gilt das Profil der Definition."""
        self.s = speicher
        self._schemata = schemata
        self._projekt = projekt
        self._projekt_fehler: Exception | None = None
        self._projekt_kurz = projekt_kurz
        # Eine eigene Kopie; ein dict, denn Eigenschaftstests kopieren den Dienst per pickle.
        self._fabriken: Mapping[str, ArbeitsplatzFabrik] = dict(fabriken)
        self._hauptzweig = hauptzweig
        self._ki_wege = ki_wege
        self._ladefehler = ladefehler
        self._planbefehle = planbefehle
        self._profilmodelle = profilmodelle
        self._definitionen: dict[str, Definition | None] = {}
        # A182: Aufgaben, deren `version` im laufenden Ereignis schon erhöht ist, und die Tiefe
        # der verschachtelten öffentlichen Aufrufe (nur der äußerste beginnt ein Ereignis).
        self._beruehrt: set[int] = set()
        self._tiefe = 0
        # Z1 (04 §3, §9; A285): das Soll der Etiketten je Aufgabe vor ihrem ersten Schreiben im
        # Ereignis. Am Ende des Ereignisses wird es mit dem Soll danach verglichen.
        self._etiketten_vorher: dict[int, frozenset[str]] = {}
        # A738: der `stand`, den der jüngste angelegte Kommentar der Aufgabe trägt (04 Z.214),
        # beim ersten Schreiben im Ereignis der Stand davor, danach bei jedem Anlegen nachgeführt.
        self._stand_gezeigt: dict[int, dict[str, Any]] = {}

    # --- Hilfen -------------------------------------------------------------------------

    def _projektordner(self) -> Path | None:
        if self._projekt_fehler is not None:
            raise _QuelleGemerkt(self._projekt_fehler) from self._projekt_fehler
        if callable(self._projekt):
            try:
                self._projekt = self._projekt()
            except Exception as fehler:
                self._projekt_fehler = fehler
                raise
        return self._projekt

    def definition(self, kennung: str) -> Definition | None:
        """Die Schrittdefinition des Laufs `kennung` (mit Überschreibungen), ohne Ordner `None`."""
        return self._definition(kennung)

    def _definition(self, kennung: str) -> Definition | None:
        ordner = schemaordner(kennung)
        if ordner not in self._definitionen:
            wurzel = Path(__file__).resolve().parents[2] / "schritte"
            vorhanden = (wurzel / ordner / "schritt.toml").is_file()
            try:
                projekt = self._projektordner() if vorhanden else None
            except (LadeFehler, git.GitFehler, OSError) as e:
                raise _quellfehler(e) from e
            except _QuelleGemerkt as q:
                raise _quellfehler(q.gemerkt) from q.gemerkt
            try:
                self._definitionen[ordner] = laden(wurzel, ordner, projekt) if vorhanden else None
            except LadeFehler as e:
                if projekt is None or not Path(e.datei).is_relative_to(projekt):
                    raise
                pfad = Path(".schwabencode/schritte") / Path(e.datei).relative_to(projekt)
                raise ProjektLadefehler(f"{pfad}: {e.feld}: {e.text}") from e
        return self._definitionen[ordner]

    def _ki_weg(self, kennung: str, *, vorgabe: bool) -> bool:
        """Die EINE Entscheidung über einen KI-Lauf (03 Z.238, 00 Z.72; A800–A803): Für den Lauf
        `kennung` gibt es einen ausführbaren KI-Weg, wenn die genaue Laufkennung in `ki_wege`
        steht. Für einen Vorgabe-Lauf (`vorgabe`) darf zusätzlich die Definition nicht
        `vorgabe_ausfuehrer = "mensch"` sagen; ausdrücklich darf ein Mensch einen KI-Lauf starten
        (A802). Ohne Menge: `KiWegeFehlen`."""
        if self._ki_wege is None:
            raise KiWegeFehlen(f"Dienst ohne ki_wege entscheidet über den KI-Lauf {kennung}")
        if kennung not in self._ki_wege:
            return False
        if not vorgabe:
            return True
        d = self.definition(kennung)
        return d is None or d.vorgabe_ausfuehrer != Vorgabe.MENSCH

    def _vorgabe_wirksam(self, w: Wirkung) -> Wirkung:
        """Die wirksame Vorgabe (03 Z.238): Jeder KI-Lauf der Wirkung ohne KI-Weg entfällt, statt
        dessen meldet je Grundkennung genau eine Benachrichtigung die Handarbeit (A803)."""
        bleiben: list[NeuerLauf] = []
        ohne: list[str] = []
        for nl in w.neue_laeufe:
            if nl.art is LaufArt.KI and not self._ki_weg(nl.schritt, vorgabe=True):
                if grundkennung(nl.schritt) not in ohne:
                    ohne.append(grundkennung(nl.schritt))
            else:
                bleiben.append(nl)
        if not ohne:
            return w
        meldungen = [meldung_mensch(k) for k in ohne]
        return replace(
            w,
            neue_laeufe=tuple(bleiben),
            benachrichtigungen=w.benachrichtigungen
            + tuple(x for x in meldungen if x not in w.benachrichtigungen),
        )

    def _profil(self, kennung: str) -> str:
        """Das Modellprofil, das die Schrittdefinition vorgibt (05 Z.42 `modell.profil`, A187).
        Arm 2 des Diff-Reviews nach 05 §10.11 (`arm2`)."""
        d = self.definition(kennung)
        profil = d.modell.profil if d is not None and d.modell is not None else ""
        if kennung == ARM2 and self._profilmodelle is not None:
            profil = arm2(profil, self._profilmodelle())[0]
        return profil

    def herkunft(self, kennung: str) -> tuple[str, str]:
        """`(definition_hash, definition_quelle)` der Definition, die der Lauf `kennung` benutzt
        (02 Z.174–175, A97). Bei `audit` zählt der Hash der Ebene. Ohne Schrittordner: leer."""
        d = self._definition(kennung)
        ordner = schemaordner(kennung)
        if d is None:
            return "", ""
        ebene = kennung.partition(":")[2] if ordner == "audit" else ""
        return d.hash_fuer(ebene or None), d.quelle

    def _ausgabe_pruefen(
        self,
        kennung: str,
        ausgabe: Mapping[str, Any],
        art: LaufArt,
        umfeld: Mapping[str, Any] | None = None,
    ) -> None:
        """03 Z.42, Z.223, 05 §5: ein Lauf hat nur ein schemagültiges Ergebnis, geprüft gegen das
        aufgelöste Schema des Schritts (Annahme A88). Der Fehlertext nennt das Feld. Danach die
        Programmregeln (09 Z.91: „Schema, dann Programmregeln“); `art` ist der Eingang, nicht die
        Art des gespeicherten Laufs (05 Z.508, A199)."""
        schemata = self._schemata if self._schemata is not None else _mitgelieferte_schemata()
        schema = schemata.get(schemaordner(kennung))
        _verlangen(schema is not None, f"Kein Schema für den Schritt {kennung}")
        assert schema is not None
        fehler = schema_modul.validieren(schema, dict(ausgabe))
        _verlangen(not fehler, "Ausgabe ungültig: " + "; ".join(fehler))
        fehler = schema_modul.programmregeln_pruefen(kennung, ausgabe, art, umfeld)
        _verlangen(not fehler, "Ausgabe ungültig: " + "; ".join(fehler))

    def programmregel_umfeld(self, aufgabe_id: int, kennung: str) -> Mapping[str, Any] | None:
        """Das Umfeld der Programmregeln 9, 10, 11 und `befehle` (A1459) für die Brücke (A717), aus
        derselben Quelle wie bei der Annahme. Rein lesend: kein `_beruehren`, Version und Outbox
        bleiben."""
        return self._umfeld(self.s.aufgabe_sperren(aufgabe_id), kennung)

    def _umfeld(self, a: Aufgabe, kennung: str) -> Mapping[str, Any] | None:
        """Das Umfeld für die Schritte in `UMFELD_SCHRITTE`: der Stand der Aufgabe für die Regeln
        9, 10, 11 (A216), für die Planschritte dazu `befehle` (A1456, A1459). Sonst `None`, der
        Stand wird dann nicht gebildet."""
        if grundkennung(kennung) not in schema_modul.UMFELD_SCHRITTE:
            return None
        s, plan = self._stand_mit_plan(a)
        umfeld: dict[str, Any] = {
            "offene": s.offene_nummern,
            "antworten": s.beantwortete_nummern,
            # E4, A599: nach einer Zurückweisung dieselbe leere Liste wie die Quelle
            # `befunde_belegt` (05 Z.148); `_stand` selbst bleibt unverändert.
            "belegt": () if s.plan_zurueckgewiesen else s.belegte_fingerabdruecke,
            "zurueckgewiesen": s.plan_zurueckgewiesen,
        }
        if grundkennung(kennung) == "entscheidungen" and plan is not None:
            umfeld["optionen"] = {
                int(e["nr"]): [o["titel"] for o in e["optionen"]]
                for e in plan["offene_entscheidungen"]
            }
        if self._planbefehle is not None and grundkennung(kennung) in schema_modul.BEFEHL_SCHRITTE:
            # Bei jedem Umfeld neu gelesen (A1458); `None` heißt kein `befehle`, `frozenset()`
            # ist eine Menge (A1457).
            befehle = self._planbefehle()
            if befehle is not None:
                umfeld["befehle"] = befehle
        return umfeld

    def _recht(self, ak: Akteur, aktion: Aktion, umgebung: str | None = None) -> None:
        kontext = Kontext(umgebung=umgebung, ist_instanz_admin=ak.ist_instanz_admin)
        _verlangen(darf(ak.rolle, aktion, kontext), f"Rolle reicht nicht für {aktion.value}")

    def _aktiv(self, aufgabe_id: int, erwartete_version: int | None = None) -> Aufgabe:
        a = self.s.aufgabe_sperren(aufgabe_id)
        _version_pruefen(a, erwartete_version)
        _verlangen(a.zustand is AufgabeZustand.AKTIV, "Die Aufgabe ist nicht aktiv")
        return a

    def _stand(self, a: Aufgabe) -> Stand:
        return self._stand_mit_plan(a)[0]

    def _stand_mit_plan(self, a: Aufgabe) -> tuple[Stand, Mapping[str, Any] | None]:
        laeufe = self.s.laeufe(a.id)
        p = self.s.projekt(a.id)

        def letzter(kennung: str, nur_durchgang: bool = False) -> Lauf | None:
            return _letzter(a, laeufe, kennung, nur_durchgang)

        def feld(lauf: Lauf | None, schluessel: str, vorgabe: Any) -> Any:
            """Annahme A88: Ein Lauf mit Ergebnis ist schemagültig (03 Z.42), sein Pflichtfeld wird
            per Index gelesen. Nur ohne Lauf oder bei einem übersprungenen Lauf (er hat keine
            Ausgabe, 03 §4) gilt die Vorgabe des Zustands, und zwar die, die nichts überspringt."""
            if lauf is None or lauf.art is LaufArt.UEBERSPRUNGEN:
                return vorgabe
            return lauf.ausgabe[schluessel]

        befunde = letzter("befunde", True)
        pruef = [
            x
            for x in laeufe
            if x.schritt == "pruefungen" and x.runde == aktuelle_runde(a, "pruefungen")
        ]
        # Nur ein Lauf mit Ergebnis hat eine Ausgabe; wartend, laufend, fehlgeschlagen oder
        # abgebrochen hat keine.
        pruef_aus = (
            pruef[-1]
            if pruef
            and pruef[-1].zustand
            in (LaufZustand.ERGEBNIS, LaufZustand.ANGENOMMEN, LaufZustand.ZURUECKGEWIESEN)
            else None
        )
        entsch = letzter("entscheidungen")
        quelle = letzter("plankorrektur") or letzter("planentwurf")
        funde_roh = letzter("pruefungen", True)
        ursache = letzter("f-ursache")
        validiert = letzter("f-validieren")
        # 05 §10.F4: je Weg `{art, konsumenten, randfaelle, fixplan}`.
        fixplaene = {v["art"]: v["fixplan"] for v in feld(validiert, "validierungen", [])}
        # 05 §10.5, §10.6: offene Entscheidungen im Plan (`planentwurf`: die Ausgabe selbst,
        # `plankorrektur`: das Feld `plan`). Ohne Plan-Lauf gilt 1 (Entscheidung wird gestellt).
        plan_quelle = quelle.ausgabe if quelle else None
        if quelle is not None and grundkennung(quelle.schritt) == "plankorrektur":
            plan_quelle = quelle.ausgabe["plan"]
        # Der Plan der Aufgabe: erst die Freigabe setzt ihn; ohne Plan gilt ein Planschritt.
        plan = a.plan or None
        # `belegt` und `offene_faelle` kommen aus den Sätzen, nie aus der Ausgabe (03 Z.173):
        # bei `befunde` die Sätze der Runde (nur mit angenommenem Lauf), bei plan-review die
        # gespeicherten Befunde der aktuellen plan_runde (05 §7).
        ausgewertet = befunde is not None and befunde.art is not LaufArt.UEBERSPRUNGEN
        saetze = self._code_saetze(a) if ausgewertet else ()
        plan_belegt = tuple(
            x.fingerabdruck
            for x in self.s.befunde(a.id, a.plan_runde)
            if grundkennung(x.quelle) == "plan-review" and x.status.sperrt
        )
        beantwortet = tuple(int(x["nr"]) for x in feld(entsch, "antworten", ()))
        stand = Stand(
            laeufe=laeufe,
            belegt=sum(1 for x in saetze if x.status.sperrt)
            if a.schritt == "befunde"
            else len(plan_belegt),
            offene_faelle=sum(1 for x in saetze if x.offen),
            beantwortete_entscheidungen=len(beantwortet),
            offene_entscheidungen=(
                len(plan_quelle["offene_entscheidungen"]) if plan_quelle is not None else 1
            ),
            offene_nummern=(
                tuple(int(x["nr"]) for x in plan_quelle["offene_entscheidungen"])
                if plan_quelle is not None
                else ()
            ),
            beantwortete_nummern=beantwortet,
            belegte_fingerabdruecke=plan_belegt,
            plan_zurueckgewiesen=_plan_zurueckgewiesen(laeufe),
            # B6: aus dem Diff von Schritt 9 (08 §9, 03 Z.190–191), sonst die Vorgaben (A441).
            diff_zeilen=int(_aus_pruefung(pruef_aus, "diff_zeilen", p.diff_zeilen)),
            db_bezug=bool(_aus_pruefung(pruef_aus, "db_bezug", p.db_bezug)),
            integration_automatisch=p.integration_automatisch,
            hat_int=p.hat_int,
            hat_live=p.hat_live,
            planschritte=max(1, len(plan["schritte"])) if plan is not None else 1,
            gescheiterte_pruefungen=sum(
                1 for x in feld(pruef_aus, "pruefungen", ()) if x["sperrend"] and not x["bestanden"]
            ),
            nacharbeit_befunde=nacharbeit_aus_befunden(saetze),
            nacharbeit_pruefungen=nacharbeit_aus_pruefungen(feld(pruef_aus, "pruefungen", ())),
            funde=tuple(str(x) for x in feld(funde_roh, "sperrliste", ())),
            werkzeug_treffer=(
                aus_text(aufgabentext(a)) if grundkennung(a.schritt) == "triage" else ()
            ),
            absicht=str(feld(ursache, "absicht", "")),
            fixplaene=fixplaene,
            chatverlauf=self.s.chatnachrichten(a.id) if grundkennung(a.schritt) == "chat" else (),
        )
        return stand, plan_quelle

    def _outbox(self, aufgabe_id: int, e: OutboxEintrag) -> None:
        """Ein Kommentar zu einem Lauf, der schon einen `kommentar_anlegen` hat, wird zu
        `kommentar_aendern` (R7). Trägt danach der jüngste angelegte Kommentar den Stand dieser
        Zeile, wird er als gezeigt vermerkt (A738)."""
        gezeigt = _traegt_stand(e)
        if e.aktion == "kommentar_anlegen" and "lauf" in e.daten:
            angelegt = [
                z
                for z in self.s.outbox_zeilen(aufgabe_id)
                if z.aktion == "kommentar_anlegen" and _traegt_stand(z)
            ]
            if any(z.daten.get("lauf") == e.daten["lauf"] for z in angelegt):
                e = replace(e, aktion="kommentar_aendern")
                # Die Änderung zeigt den Stand nur, wenn ihr Kommentar der jüngste angelegte ist.
                gezeigt = angelegt[-1].daten.get("lauf") == e.daten["lauf"]
        self._beruehren(aufgabe_id)
        self.s.outbox_anlegen(aufgabe_id, e)
        if gezeigt:
            self._stand_gezeigt[aufgabe_id] = stand_felder(self.s.aufgabe_sperren(aufgabe_id))

    def _stand_nachziehen(self) -> None:
        """A738 (04 Z.214, Codex K8f 1): Nach dem Ereignis trägt der jüngste angelegte Kommentar
        mit `stand` den Stand der Aufgabe. Ändert eine Annahme nur ihren älteren
        Ergebniskommentar (R7) und wurde seither ein anderer angelegt, z. B. der Fehlschlag eines
        zweiten Laufs, entsteht ein Hinweis `stand` mit dem neuen Stand."""
        for aufgabe_id, gezeigt in sorted(self._stand_gezeigt.items()):
            if stand_felder(self.s.aufgabe_sperren(aufgabe_id)) != gezeigt:
                self._hinweis(aufgabe_id, "stand", "programm")

    def _beruehren(self, aufgabe_id: int) -> None:
        """Die EINE Stelle, die `version` erhöht (03 Z.245, 02 Z.154, A182): beim ersten Schreiben
        an der Aufgabe (Felder, Lauf, Outbox, Chatnachricht ohne Lauf nach A804) im Ereignis um
        genau 1, auch bei einem reinen Laufwechsel. Ein Ereignis ohne Schreiben (ohne Wirkung, nur
        Notiz) lässt sie stehen. `_version_pruefen` vergleicht vorher, gleich nach der Sperre."""
        if aufgabe_id in self._beruehrt:
            return
        self._beruehrt.add(aufgabe_id)
        a = self.s.aufgabe_sperren(aufgabe_id)
        self._stand_gezeigt.setdefault(aufgabe_id, stand_felder(a))
        self._etiketten_vorher.setdefault(
            aufgabe_id, frozenset(soll_etiketten(a, self.s.laeufe(aufgabe_id)))
        )
        self.s.aufgabe_speichern(replace(a, version=a.version + 1))

    def _etiketten_nachziehen(self) -> None:
        """Abgleichzeile Z1 (04 §3, §9; A285): Hat das Ereignis das Soll der Etiketten einer
        Aufgabe geändert, entsteht `etiketten_setzen` mit dem neuen Soll. Ohne Issue und ohne
        Zeile `issue_anlegen` entsteht nichts: Die Zeile würde vor `issue_anlegen` stehen und die
        Outbox der Aufgabe anhalten (04 §6). `issue_anlegen` bringt die Etiketten beim Senden
        mit."""
        for aufgabe_id, vorher in sorted(self._etiketten_vorher.items()):
            a = self.s.aufgabe_sperren(aufgabe_id)
            soll = soll_etiketten(a, self.s.laeufe(aufgabe_id))
            if soll == vorher:
                continue
            hat_issue = a.issue_nr is not None or any(
                z.aktion == "issue_anlegen" and z.schluessel == f"issue:{a.id}"
                for z in self.s.outbox_zeilen(a.id)
            )
            if hat_issue:
                daten = {"etiketten": sorted(soll)}
                schluessel = f"etiketten:{a.id}:{a.version}"
                self._outbox(a.id, OutboxEintrag("etiketten_setzen", schluessel, daten))

    def _lauf_aendern(self, lauf: Lauf) -> None:
        """Jede Änderung eines Laufs geht hier durch (A182: sie zählt als Schreiben)."""
        self._beruehren(lauf.aufgabe_id)
        self.s.lauf_aendern(lauf)

    def _hinweis(self, aufgabe_id: int, art: str, von: str, grund: str = "", **felder: str) -> None:
        """Hinweis-Kommentar mit `stand` für ein Ereignis ohne Lauf-Ende (04 §5). Läuft nach
        der Wirkung, damit der `stand` die Aufgabe nach dem Ereignis zeigt."""
        self._outbox(
            aufgabe_id, hinweis(self.s.aufgabe_sperren(aufgabe_id), art, von, grund, **felder)
        )

    def _wirkung(self, a: Aufgabe, lauf: Lauf, *, uebernehmen: bool) -> Wirkung:
        """Die EINE Stelle, an der die Annahme eines Laufs ihre Wirkung berechnet (alle fünf
        Wege). Hier werden zuerst die Befunde gespeichert (03 Z.117, 126, 127), also vor dem
        Rücksprung `kette.py:688` und vor jeder Ablehnung der Wirkung. `uebernehmen` ist nur bei
        der Annahme eines Laufs wahr, nicht bei `befund_entscheiden`."""
        self._befunde_speichern(a, lauf)
        if uebernehmen:
            self._befunde_uebernehmen(a, lauf)
        return wirkung(a, lauf, self._stand(a))

    def _code_saetze(self, a: Aufgabe) -> tuple[BefundSatz, ...]:
        """Die Sätze der Gruppe code in der aktuellen Runde `befunde`."""
        return tuple(
            x
            for x in self.s.befunde(a.id, aktuelle_runde(a, "befunde"))
            if grundkennung(x.quelle) != "plan-review"
        )

    def _befunde_uebernehmen(self, a: Aufgabe, lauf: Lauf) -> None:
        """Übernimmt `ausgabe.befunde[*].{fingerabdruck, status}` eines `befunde`-Laufs in die
        Sätze der Gruppe code. `gewollt` und `angenommen` nur bei vorhandenem `status_grund`
        (02 Z.212); bei `gewollt` kommt der Grund als `datei:zeile zitat` aus dem Beleg der
        Linse `absicht`, sonst bleibt er. `entschieden_von` schreibt die Übernahme nie (A167);
        ein Satz mit gesetztem `entschieden_von` bleibt unverändert (A169)."""
        if grundkennung(lauf.schritt) != "befunde" or a.schritt != "befunde":
            return
        saetze = {
            x.fingerabdruck: x
            for x in self.s.befunde(a.id, aktuelle_runde(a, "befunde"))
            if grundkennung(x.quelle) != "plan-review"
        }
        for d in lauf.ausgabe.get("befunde", ()):
            satz = saetze.get(d["fingerabdruck"])
            if satz is None:
                raise Abgelehnt("Unbekannter Fingerabdruck")
            if satz.entschieden_von:  # A169: die Entscheidung des Menschen geht dem Lauf vor
                continue
            status = Status(d["status"])
            grund = satz.status_grund
            if status is Status.GEWOLLT:  # 05 Z.469: der Beleg der Linse `absicht`
                for ln in d.get("linsen", ()):
                    b = ln["beleg"]
                    passt = (ln["linse"], ln["urteil"]) == ("absicht", "gewollt")
                    if passt and b and b["zitat"].strip():
                        grund = f"{b['datei']}:{b['zeile']} {b['zitat']}"
            if status in (Status.GEWOLLT, Status.ANGENOMMEN) and not grund:
                raise Abgelehnt("Grund fehlt")
            # B6: der Beleg der Belegprüfung des Programms (05 §10.12 Punkt 2), wenn noch keiner.
            beleg = satz.beleg if satz.beleg is not None else d.get("beleg")
            if (status, grund, beleg) != (satz.status, satz.status_grund, satz.beleg):
                self.s.befund_aendern(replace(satz, status=status, status_grund=grund, beleg=beleg))
        if self._stand(a).offene_faelle == 0:  # 03 Z.91: erst wenn der Schritt endet
            self._behoben_setzen(a, aktuelle_runde(a, "befunde"))

    def _befunde_speichern(self, a: Aufgabe, lauf: Lauf) -> None:
        """Speichert `ausgabe.befunde` eines angenommenen `plan-review`, `audit:*` oder
        `diff-review:*` und führt mit `befund.zusammenfuehren` zusammen (E1b, Lesart 1). Die
        schon gespeicherten Sätze der Gruppe stehen VOR den neuen Meldungen (E3a).

        Bei plan-review (nicht übersprungen) zuerst die Belegprüfung gegen den Hauptzweig (03
        Z.117, 05 §7): die Vorarbeit aus den Planbehauptungen steht vor den KI-Meldungen, ein neuer
        Satz einer KI-Meldung wird mit `belegen` geprüft. Ein Satz mit Beleg wird nicht noch
        einmal geprüft; bei gleichem Fingerabdruck gelten Inhalt, Status und Beleg der Vorarbeit
        (E5). Ohne Leser wird nichts gespeichert (A585)."""
        k = grundkennung(lauf.schritt)
        if k != a.schritt or k not in ("plan-review", "audit", "diff-review"):
            return
        gruppe = "plan" if k == "plan-review" else "code"
        dateien: Dateizugriff | None = None
        vorarbeit: dict[str, Belegt] = {}
        if k == "plan-review" and lauf.art is not LaufArt.UEBERSPRUNGEN:
            dateien, geprueft = self._vorarbeit(a)
            vorarbeit = {fingerabdruck(b.befund, gruppe): b for b in geprueft}
        runde = aktuelle_runde(a, k)
        alt = [
            x
            for x in self.s.befunde(a.id, runde)
            if (grundkennung(x.quelle) == "plan-review") == (gruppe == "plan")
        ]
        eintraege = (
            [Gemeldet(x.befund, str(n)) for x in alt for n in (x.lauf, *x.weitere_laeufe)]
            + [Gemeldet(b.befund, str(lauf.id)) for b in vorarbeit.values()]
            + [Gemeldet(befund_aus_dict(d), str(lauf.id)) for d in lauf.ausgabe.get("befunde", ())]
        )
        vorhanden = {x.fingerabdruck: x for x in alt}
        frueher = self._frueher_entschieden(a, runde) if gruppe == "code" else {}
        for z in zusammenfuehren(eintraege, gruppe):
            satz = vorhanden.get(z.fingerabdruck) or frueher.get(z.fingerabdruck)
            vor = vorarbeit.get(z.fingerabdruck)
            if satz is not None:  # A584: ein gespeicherter Satz wird nicht neu geprüft
                beleg, status = satz.beleg, satz.status
            elif vor is not None:
                beleg, status = vor.beleg, vor.status
            elif dateien is not None:
                geprueft_ki = self._lesen(partial(belegen, z.befund, dateien))
                beleg, status = geprueft_ki.beleg, geprueft_ki.status
            else:
                beleg, status = None, Status.VERMUTET
            # E5: der Inhalt der Vorarbeit gewinnt, auch gegen eine `kritisch` gemeldete KI.
            inhalt = vor.befund if vor is not None else z.befund
            neu = BefundSatz(
                a.id,
                int(z.lauf),
                tuple(int(n) for n in z.weitere_laeufe),
                z.fingerabdruck,
                runde,
                satz.quelle if satz else lauf.schritt,
                inhalt,
                beleg,
                status,
                satz.status_grund if satz else "",
                satz.entschieden_von if satz else "",
            )
            if z.fingerabdruck not in vorhanden:
                self.s.befund_anlegen(neu)
            elif neu != satz:
                self.s.befund_aendern(neu)

    def offene_unterlaeufe(self, a: Aufgabe) -> tuple[str, ...]:
        """Die im Durchgang erwarteten Unterläufe von audit bzw. diff-review ohne angenommenen
        Lauf, in der Reihenfolge von `erwartet`; leer in jedem anderen Schritt."""
        if a.schritt not in ("audit", "diff-review"):
            return ()
        fertig = {
            x.schritt
            for x in self.s.laeufe(a.id)
            if x.runde == aktuelle_runde(a, x.schritt) and x.zustand is LaufZustand.ANGENOMMEN
        }
        return tuple(k for k in erwartet(a, self._stand(a), a.schritt) if k not in fertig)

    def _frueher_entschieden(self, a: Aufgabe, runde: int) -> dict[str, BefundSatz]:
        """05 §10.12 Z.453 (B6): Sätze der Gruppe code aus früheren Durchgängen mit `gewollt` oder
        `angenommen`; der spätere Durchgang übernimmt Status, Grund, Beleg und `entschieden_von`
        (A169). Der jüngste Durchgang gewinnt."""
        letzter: dict[str, BefundSatz] = {}
        for r in range(1, runde):
            for x in self.s.befunde(a.id, r):
                if grundkennung(x.quelle) != "plan-review":
                    letzter[x.fingerabdruck] = x
        return {
            fp: x for fp, x in letzter.items() if x.status in (Status.GEWOLLT, Status.ANGENOMMEN)
        }

    def _behoben_setzen(self, a: Aufgabe, runde: int) -> None:
        """03 Z.91 (B6): Ein Befund, der in einem früheren Durchgang `belegt` war, wird `behoben`,
        sobald `befunde` in einem späteren Durchgang endet, ohne dass derselbe Fingerabdruck dort
        wieder `belegt` ist."""
        jetzt = {
            x.fingerabdruck
            for x in self.s.befunde(a.id, runde)
            if grundkennung(x.quelle) != "plan-review" and x.status is Status.BELEGT
        }
        for r in range(1, runde):
            for x in self.s.befunde(a.id, r):
                if grundkennung(x.quelle) == "plan-review" or x.status is not Status.BELEGT:
                    continue
                if x.fingerabdruck not in jetzt:
                    self.s.befund_aendern(replace(x, status=Status.BEHOBEN))

    def _vorarbeit(self, a: Aufgabe) -> tuple[Dateizugriff, tuple[Belegt, ...]]:
        """Der Stand des Hauptzweigs und die Befunde aus den Behauptungen des Plans (05 §10.4).
        Ohne Leser eine Ablehnung, bevor etwas gespeichert ist (A585, streng)."""
        leser = self._hauptzweig
        _verlangen(leser is not None, KEIN_HAUPTZWEIG)
        assert leser is not None
        dateien = self._lesen(leser)
        plan = a.plan_entwurf or {}
        return dateien, self._lesen(
            lambda: befunde_aus_behauptungen(behauptungen_pruefen(plan, dateien))
        )

    @staticmethod
    def _lesen[T](f: Callable[[], T]) -> T:
        """E15, A577: Ein Fehler beim Lesen des Hauptzweigs wird `Abgelehnt` mit geschwärztem
        Text; Programmierfehler gehen nach oben."""
        try:
            return f()
        except Abgelehnt:
            raise
        except _PROGRAMMIERFEHLER:
            raise
        except Exception as e:
            raise Abgelehnt(
                f"Spiegel nicht lesbar: {schwaerzen(f'{type(e).__name__}: {e}')}"
            ) from e

    def _anwenden(self, aufgabe_id: int, w: Wirkung) -> None:
        # Vor dem ersten Schreiben: Vorgabe-Läufe ohne KI-Weg werden Handarbeit (V1–V6, A800).
        w = self._vorgabe_wirksam(w)
        self._beruehren(aufgabe_id)
        a = self.s.aufgabe_sperren(aufgabe_id)
        if w.felder:
            neu = replace(a, **dict(w.felder))
            # 03 §2: die Wechseltabelle der Aufgabe gilt für jede Wirkung (A180).
            _verlangen(
                neu.zustand is a.zustand or aufgabe_uebergang_erlaubt(a.zustand, neu.zustand),
                f"Wechsel der Aufgabe von {a.zustand.value} nach {neu.zustand.value} nicht erlaubt",
            )
            self.s.aufgabe_speichern(neu)
            if neu.zustand is AufgabeZustand.ABGESCHLOSSEN:
                # 03 Z.264: danach ist kein Lauf-Ereignis mehr zulässig, kein Lauf bleibt offen.
                self._abbrechen_laeufe(a.id, zustaende=OFFEN_LAUF)
            elif _schritt_verlassen(a, neu):
                # A730–A733: Wer den Schritt verlässt, beendet dessen offene Läufe, nach dem
                # Speichern (der Kommentar trägt den neuen Stand, 04 §5 Z.122) und vor den Läufen
                # des Folgeschritts (sonst sperrten sie dessen Anlage, 02 Z.190).
                self._abbrechen_laeufe(a.id, zustaende=OFFEN_LAUF, schritt=a.schritt)
        for e in w.outbox:
            self._outbox(aufgabe_id, e)
        for b in w.benachrichtigungen:
            self.s.benachrichtigung_anlegen(aufgabe_id, b)
        for nl in w.neue_laeufe:
            self._lauf_zu(aufgabe_id, nl)
        for na in w.neue_aufgaben:
            self._aufgabe_aus_epic(na, a.angelegt_von)

    def _aufgabe_aus_epic(self, na: NeueAufgabe, mutter: str) -> None:
        """05 §10.0: eigene Aufgabe mit eigenem Issue, `chat` übersprungen („aus Epic“), im
        Schritt `triage`. `mutter`: `angelegt_von` der Mutteraufgabe, die neue erbt ihn (A173)."""
        neu = self.s.aufgabe_neu(
            Aufgabe(
                id=0,
                kette=Kette.HAUPT,
                schritt="triage",
                titel=na.titel,
                beschreibung=na.beschreibung,
                epic=na.epic,
                angelegt_von=mutter,
                projekt=self._projekt_kurz,
            )
        )
        lauf = self._lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=neu.id,
                schritt="chat",
                art=LaufArt.UEBERSPRUNGEN,
                zustand=LaufZustand.ANGENOMMEN,
                grund="aus Epic",
            )
        )
        self._outbox(
            neu.id,
            OutboxEintrag(
                "issue_anlegen",
                f"issue:{neu.id}",
                {"titel": na.titel, "beschreibung": na.beschreibung},
            ),
        )
        self._outbox(
            neu.id,
            OutboxEintrag(
                "kommentar_anlegen", f"kommentar:{lauf.id}:angenommen", {"lauf": lauf.id}
            ),
        )
        # Über `_anwenden`, damit die wirksame Vorgabe auch hier gilt (V6, A806).
        self._anwenden(neu.id, eintritt(neu, self._stand(neu)))

    def _lauf_zu(
        self,
        aufgabe_id: int,
        nl: NeuerLauf,
        ausgeloest_von: str | None = None,
        modellprofil: str | None = None,
    ) -> None:
        """Legt den Lauf `nl` an. `modellprofil`: das gewählte Profil (`lauf_starten`,
        `neu_starten`); ohne Wahl das der Schrittdefinition. Nur KI-Läufe tragen eins (A187)."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        if a.zustand is not AufgabeZustand.AKTIV:
            return
        # Riegel an der einen Stelle (X1–X3, X6 und jeder künftige Weg, A800): ohne KI-Weg kein
        # KI-Lauf. Vorgabe-Läufe hat `_anwenden` schon gefiltert.
        if nl.art is LaufArt.KI:
            _verlangen(
                self._ki_weg(nl.schritt, vorgabe=False),
                f"Für {nl.schritt} gibt es keinen ausführbaren KI-Weg",
            )
        st = grundkennung(nl.schritt)
        if st == "pull-request" and not self._pr_zulaessig(a):
            return
        # Ein übersprungener Lauf benutzt keine Definition (02 Z.174, A97).
        hash_, quelle = ("", "") if nl.art is LaufArt.UEBERSPRUNGEN else self.herkunft(nl.schritt)
        lauf = Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=nl.schritt,
            art=nl.art,
            definition_hash=hash_,
            definition_quelle=quelle,
            zustand=LaufZustand.WARTEND,
            runde=aktuelle_runde(a, nl.schritt),
            ausgeloest_von=ausgeloest_von,
            grund=nl.grund,
            modellprofil=(modellprofil if modellprofil is not None else self._profil(nl.schritt))
            if nl.art is LaufArt.KI
            else "",
            # Ein Deploy-Lauf hat kein KI-Paket: seine `eingabe` ist der Commit (A96, 03 R4).
            eingabe={"commit": a.merge_commit}
            if st in _DEPLOY and nl.art is LaufArt.PROGRAMM
            else None,
        )
        if nl.art is LaufArt.UEBERSPRUNGEN:
            lauf = replace(lauf, zustand=LaufZustand.ANGENOMMEN)
            self._annehmen_intern(self._lauf_anlegen(lauf))
        else:
            self._lauf_anlegen(lauf)

    def _lauf_anlegen(self, lauf: Lauf) -> Lauf:
        """Die EINE Stelle, die einen Lauf im Speicher anlegt (A4t-0). Sie PRÜFT jetzt (A4t-1):
        entsteht ein Lauf in `wartend` oder `laeuft`, lehnt `kette.anlage_ablehnung` ihn ab
        (`Abgelehnt`, auf jedem Weg), wenn die Aufgabe schon einen aktiven Lauf hat (02 Z.190,
        Ausnahmen Audit-Ebenen und Arme von `diff-review`). Sonst reicht sie den fertig gebauten
        Lauf unverändert weiter und gibt den gespeicherten zurück; die Felder der Anlegestellen
        bleiben bei diesen."""
        self._anlage_pruefen(lauf)
        _verlangen(  # wie `_wechsel`: auch eine Zurückweisung ohne Lauf trägt den Grund (A183)
            lauf.zustand is not LaufZustand.ZURUECKGEWIESEN or bool(lauf.grund.strip()),
            "Der Grund ist Pflicht",
        )
        self._beruehren(lauf.aufgabe_id)
        # 02 `nummer` (fortlaufend je Aufgabe über alle Schritte, aus dem Bestand gezählt) und
        # `prioritaet` (1 für `chat:nachricht`, sonst 5): Kernplan A4r-1, A272.
        nummer = len(self.s.laeufe(lauf.aufgabe_id)) + 1
        prioritaet = 1 if lauf.schritt == "chat:nachricht" else 5
        return self.s.lauf_anlegen(replace(lauf, nummer=nummer, prioritaet=prioritaet))

    def _anlage_pruefen(self, lauf: Lauf) -> None:
        """Die Regel der Anlage (02 Z.190, A4t-1) an der einen Stelle: Entsteht `lauf` in
        `wartend` oder `laeuft`, lehnt `kette.anlage_ablehnung` ihn ab, wenn die Aufgabe schon
        einen aktiven Lauf hat. Auch `chat_nachricht` ohne KI-Weg fragt sie (A804)."""
        if lauf.zustand in AKTIV:
            a = self.s.aufgabe_sperren(lauf.aufgabe_id)
            grund = anlage_ablehnung(a, self._stand(a), lauf)
            _verlangen(grund is None, grund or "")

    def pr_zulaessig(self, aufgabe_id: int) -> bool:
        """R3 (03 §4, 10 §1 Punkt 1): ein angenommener Lauf `pruefungen` für `kopf_commit`."""
        return self._pr_zulaessig(self.s.aufgabe_sperren(aufgabe_id))

    def _pr_zulaessig(self, a: Aufgabe) -> bool:
        return any(
            x.schritt == "pruefungen"
            and x.zustand is LaufZustand.ANGENOMMEN
            and x.art is not LaufArt.UEBERSPRUNGEN
            and x.ausgabe["commit"] == a.kopf_commit  # der Commit steht nur in der Ausgabe (A91)
            for x in self.s.laeufe(a.id)
        )

    def _annehmen_intern(self, lauf: Lauf) -> None:
        a = self.s.aufgabe_sperren(lauf.aufgabe_id)
        angenommen = replace(lauf, zustand=LaufZustand.ANGENOMMEN)
        self._lauf_aendern(angenommen)
        self._anwenden(a.id, self._wirkung(a, angenommen, uebernehmen=True))

    def _abbrechen_laeufe(
        self,
        aufgabe_id: int,
        kennung: str | None = None,
        zustaende: frozenset[LaufZustand] = AKTIV,
        *,
        schritt: str | None = None,
    ) -> None:
        """Die eine Stelle, an der Läufe abgebrochen werden. 04 §5 Z.92 (A713, A718): Jeder
        abgebrochene Lauf außer `chat:nachricht` bekommt einen Kommentar, auch ein nie gestarteter;
        hatte er im Ergebnis schon einen, wird dieser geändert (`_outbox`, R7). `schritt` filtert
        nach der Grundkennung, also alle Läufe eines Schritts samt Unterläufen (A723)."""
        for x in self.s.laeufe(aufgabe_id):
            if (
                x.zustand in zustaende
                and (kennung is None or x.schritt == kennung)
                and (schritt is None or grundkennung(x.schritt) == schritt)
            ):
                self._lauf_aendern(replace(x, zustand=LaufZustand.ABGEBROCHEN))
                if x.schritt != "chat:nachricht":
                    self._outbox(
                        aufgabe_id,
                        OutboxEintrag(
                            "kommentar_anlegen", f"kommentar:{x.id}:abgebrochen", {"lauf": x.id}
                        ),
                    )

    def _wechsel(self, lauf: Lauf, nach: LaufZustand, grund: str = "") -> Lauf:
        """Ein Lauf-Übergang nach 03 §2. `zurueckgewiesen` braucht einen Grund (02 Z.173,
        03 Z.44, A183): hier geprüft, damit kein Weg ihn vergisst."""
        _verlangen(lauf_uebergang_erlaubt(lauf.zustand, nach), "Lauf-Übergang nicht erlaubt")
        _verlangen(
            nach is not LaufZustand.ZURUECKGEWIESEN or bool(grund.strip()), "Der Grund ist Pflicht"
        )
        neu = replace(lauf, zustand=nach, grund=grund or lauf.grund)
        self._lauf_aendern(neu)
        return neu

    def _lauf(self, aufgabe_id: int, lauf_id: int) -> Lauf:
        for x in self.s.laeufe(aufgabe_id):
            if x.id == lauf_id:
                return x
        raise Abgelehnt("Lauf gehört nicht zur Aufgabe")

    def _kennung(self, a: Aufgabe, kennung: str | None) -> str:
        kennung = kennung or a.schritt
        _verlangen(grundkennung(kennung) == a.schritt, "Der Schritt ist nicht aktuell")
        # 03 Z.78–89, 05 §10: Unterläufe mit Zusatz gibt es nur in diesen vier Schritten (A127).
        _verlangen(
            ":" not in kennung or a.schritt in _MIT_UNTERLAEUFEN,
            "Zusatz nur bei Schritten mit Unterläufen",
        )
        # A188: jede Kennung mit Zusatz, und in `umsetzung`, `audit`, `diff-review` auch die
        # nackte, wird gegen die Unterläufe geprüft, die der Schritt jetzt kennt (`unterlaeufe`):
        # unbekannte und nicht erwartete werden abgelehnt (A132), nicht nur nicht gezählt.
        if ":" in kennung or a.schritt in ("umsetzung", "audit", "diff-review"):
            _verlangen(kennung in unterlaeufe(a, self._stand(a)), "Unterlauf nicht erwartet")
        return kennung

    # --- Anlegen ------------------------------------------------------------------------

    def aufgabe_anlegen(self, ak: Akteur, nutzer: str, *, titel: str = "") -> Aufgabe:
        """`titel` ist optional (A716): abgeschnitten gespeichert, leer bleibt leer. Die Annahme
        des Chat-Entwurfs überschreibt ihn (Feld `titel` des Entwurfs)."""
        self._recht(ak, Aktion.AUFGABE_ANLEGEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        self._eingerichtet()
        return self.s.aufgabe_neu(
            Aufgabe(
                id=0,
                kette=Kette.HAUPT,
                schritt="chat",
                titel=titel.strip(),
                angelegt_von=nutzer,
                projekt=self._projekt_kurz,
            )
        )

    def _eingerichtet(self) -> None:
        """03 Z.213, 04 Z.171: vor der Einrichtung lassen sich keine Aufgaben anlegen. Gefragt wird
        in den drei Einstiegsbefehlen; Folgeaufgabe und Epic folgen auf eine bestehende (A178)."""
        _verlangen(
            self.s.projekt_eingerichtet(self._projekt_kurz), "Das Projekt ist nicht eingerichtet"
        )

    def aufgabe_aus_issue(
        self, ak: Akteur, issue_nr: int, nutzer: str, titel: str, beschreibung: str
    ) -> Aufgabe:
        """`titel` und `beschreibung` sind die des Issues (02 Aufgabe, A273)."""
        self._recht(ak, Aktion.AUFGABE_AUS_ISSUE)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        _verlangen(bool(titel.strip()), "Titel fehlt")
        self._eingerichtet()
        _verlangen(
            self.s.aufgabe_zu_issue(issue_nr) is None, "Zu diesem Issue gibt es schon eine Aufgabe"
        )
        a = self.s.aufgabe_neu(
            Aufgabe(
                id=0,
                kette=Kette.HAUPT,
                schritt="chat",
                issue_nr=issue_nr,
                titel=titel,
                beschreibung=beschreibung,
                angelegt_von=nutzer,
                projekt=self._projekt_kurz,
            )
        )
        # Das Issue stammt von Menschen und trägt keine Etiketten der Tabelle 04 §3 (A286).
        self._etiketten_vorher[a.id] = frozenset()
        self._lauf_zu(a.id, NeuerLauf("chat", LaufArt.UEBERSPRUNGEN, "Aufgabe aus Issue"))
        return self.s.aufgabe_sperren(a.id)

    def fehler_melden(self, ak: Akteur, nutzer: str, titel: str, beschreibung: str) -> Aufgabe:
        """`titel` und `beschreibung` kommen aus dem Formular „Fehler melden“ (A273)."""
        self._recht(ak, Aktion.FEHLER_MELDEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        _verlangen(bool(titel.strip()), "Titel fehlt")
        self._eingerichtet()
        return self._fehleraufgabe(nutzer, titel, beschreibung)

    def _fehleraufgabe(self, nutzer: str, titel: str, beschreibung: str) -> Aufgabe:
        """Aufgabe der Kette `fehler` mit Issue; Titel und Beschreibung stehen an der Aufgabe und
        im Issue (bei einer Folgeaufgabe die Vorbelegung, A192)."""
        a = self.s.aufgabe_neu(
            Aufgabe(
                id=0,
                kette=Kette.FEHLER,
                schritt="f-sammeln",
                titel=titel,
                beschreibung=beschreibung,
                angelegt_von=nutzer,
                projekt=self._projekt_kurz,
            )
        )
        daten = {"titel": titel, "beschreibung": beschreibung}
        self._outbox(a.id, OutboxEintrag("issue_anlegen", f"issue:{a.id}", daten))
        self._anwenden(a.id, eintritt(a, self._stand(a)))
        return self.s.aufgabe_sperren(a.id)

    # --- Chat ---------------------------------------------------------------------------

    def chat_nachricht(
        self,
        ak: Akteur,
        aufgabe_id: int,
        text: str,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        self._recht(ak, Aktion.CHAT_NACHRICHT)
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(a.schritt == "chat" and a.kette is Kette.HAUPT, "Kein Chat-Schritt")
        _verlangen(bool(text.strip()), "Leere Nachricht")
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        # X5 (A804): Ohne KI-Weg wird die Nachricht nur gespeichert, ohne Lauf und ohne Meldung.
        # Die Regel der Anlage gilt wie für den Lauf (ein Entwurf wartet oder läuft: abgelehnt),
        # und die Version steigt wie bei der Anlage (A182).
        if self._ki_weg("chat:nachricht", vorgabe=False):
            self._lauf_zu(a.id, NeuerLauf("chat:nachricht", LaufArt.KI), nutzer)
        else:
            gedacht = Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt="chat:nachricht",
                art=LaufArt.KI,
                zustand=LaufZustand.WARTEND,
                runde=aktuelle_runde(a, "chat:nachricht"),
            )
            self._anlage_pruefen(gedacht)
            self._beruehren(a.id)
        self.s.chatnachricht_anlegen(
            Chatnachricht(aufgabe_id=a.id, rolle=ChatRolle.NUTZER, text=text, nutzer=nutzer)
        )

    def chat_entwurf(
        self, ak: Akteur, aufgabe_id: int, nutzer: str, *, erwartete_version: int | None = None
    ) -> None:
        self._recht(ak, Aktion.CHAT_ENTWURF)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(a.schritt == "chat" and a.kette is Kette.HAUPT, "Kein Chat-Schritt")
        laeufe = self.s.laeufe(a.id)
        _verlangen(bool(self.s.chatnachrichten(a.id)), "Keine Nachricht im Chat")
        _verlangen(
            not any(x.schritt == "chat:entwurf" and x.zustand in OFFEN_LAUF for x in laeufe),
            "Ein Entwurf läuft schon",
        )
        self._lauf_zu(a.id, NeuerLauf("chat:entwurf", LaufArt.KI), nutzer)

    def chat_rohdaten(self, aufgabe_id: int) -> tuple[str, ...]:
        """Rohdaten der Quelle `chat` (Eingabe von `chat:entwurf`): die Chatnachrichten der
        Aufgabe in Anlagereihenfolge (A100). Die Anbindung an `ausfuehren` liegt außerhalb."""
        return chat_eintraege(self.s.chatnachrichten(aufgabe_id))

    def rohdaten_planung(self, aufgabe_id: int) -> Mapping[str, str]:
        """W2 (05 §3, plan-b4c-p23 §2.1): die Quellen der Planungs- und Fehlerschritte aus dem
        Stand der Aufgabe, nur lesend. Die Läufe wählt die Lesart von `_stand` (`_letzter`).
        Fehlt ein Vorgänger, fehlt sein Schlüssel (der Paketbau meldet dann „Pflichtquelle …
        fehlt“); leer erlaubte Quellen sind `""` bzw. `"[]"` (A578). Ein übersprungener Vorgänger
        ist „leer mit Grund“ (A597). `zurueckweisung` hängt am Schritt der Aufgabe (E16)."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        laeufe = self.s.laeufe(a.id)
        roh: dict[str, str] = {}
        for quelle, schritt in _VORGAENGER_QUELLEN.items():
            lauf = _letzter(a, laeufe, schritt)
            if lauf is not None:
                roh[quelle] = _vorgaenger_text(lauf)
        plan = a.plan_entwurf or a.plan
        if plan:
            roh["plan"] = plan_als_markdown(plan)
        entsch = _letzter(a, laeufe, "entscheidungen")
        antworten = (
            entsch.ausgabe["antworten"]
            if entsch is not None and entsch.art is not LaufArt.UEBERSPRUNGEN
            else ()
        )
        roh["entscheidungen"] = (
            json.dumps(antworten, ensure_ascii=False, indent=2) if antworten else ""
        )
        aus = _ZURUECKWEISUNG_AUS.get(grundkennung(a.schritt))
        zurueck = [
            x
            for x in laeufe
            if aus is not None
            and grundkennung(x.schritt) == aus
            and x.zustand is LaufZustand.ZURUECKGEWIESEN
        ]
        roh["zurueckweisung"] = zurueck[-1].grund if zurueck else ""
        # 05 Z.148: die sperrenden Plan-Befunde der Runde, nach einer Zurückweisung keine (A599).
        belegt = (
            []
            if _plan_zurueckgewiesen(laeufe)
            else [
                {"fingerabdruck": x.fingerabdruck, **befund_als_dict(x.befund)}
                for x in self.s.befunde(a.id, a.plan_runde)
                if grundkennung(x.quelle) == "plan-review" and x.status.sperrt
            ]
        )
        roh["befunde_belegt"] = json.dumps(belegt, ensure_ascii=False, indent=2)
        if a.kette is Kette.FEHLER:
            roh["fehlerbericht"] = aufgabentext(a)  # A580: Titel und Beschreibung
        return roh

    def rohdaten_rueckblick(self, aufgabe_id: int) -> Mapping[str, str]:
        """05 §10.16: die Quellen von `rueckblick` aus dem Stand, nur lesend. `laufstatistik` je
        Schritt (Grundkennung, in der Reihenfolge des ersten Laufs): Zahl der Läufe, Runden,
        Fehlschläge, Zurückweisungen und Dauer in Sekunden. `befunde_belegt`: hier alle Befunde
        der Aufgabe mit Status, jede Runde."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        statistik: dict[str, dict[str, Any]] = {}
        for x in self.s.laeufe(a.id):
            if x.art is LaufArt.UEBERSPRUNGEN:
                continue
            z = statistik.setdefault(
                grundkennung(x.schritt),
                {
                    "laeufe": 0,
                    "runden": set(),
                    "fehlgeschlagen": 0,
                    "zurueckgewiesen": 0,
                    "dauer_s": 0,
                },
            )
            z["laeufe"] += 1
            z["runden"].add(x.runde)
            z["fehlgeschlagen"] += x.zustand is LaufZustand.FEHLGESCHLAGEN
            z["zurueckgewiesen"] += x.zustand is LaufZustand.ZURUECKGEWIESEN
            if x.begonnen_am is not None and x.beendet_am is not None:
                z["dauer_s"] += max(0, int((x.beendet_am - x.begonnen_am).total_seconds()))
        zeilen = [{"schritt": s, **z, "runden": len(z["runden"])} for s, z in statistik.items()]
        befunde = [
            {
                "quelle": grundkennung(b.quelle),
                "runde": b.runde,
                "status": str(b.status),
                **befund_als_dict(b.befund),
            }
            for runde in range(max(a.plan_runde, a.pruef_runde) + 1)
            for b in self.s.befunde(a.id, runde)
        ]
        return {
            "laufstatistik": json.dumps(zeilen, ensure_ascii=False, indent=2),
            "befunde_belegt": json.dumps(befunde, ensure_ascii=False, indent=2),
        }

    def rohdaten_umsetzung(self, aufgabe_id: int, kennung: str) -> "Umsetzungseingabe":
        """06 §4, 05 §10.8: Quellen, Planschritt und Start-Commit eines Unterlaufs
        `umsetzung:<n>` (in der Nacharbeit `umsetzung:n<n>`), nur lesend. Der Start ist der Commit
        des zuletzt angenommenen Unterlaufs dieses Durchgangs, sonst `kopf_commit`, sonst
        `basis_commit` (wie die Handumsetzung). `plan` trägt nur Ziel und Liste der Schritte,
        `pruefergebnisse` in der Nacharbeit die gescheiterten Prüfungen des letzten Laufs
        `pruefungen`; sonst sind `befunde_belegt` und `pruefergebnisse` leer (`[]`, A578)."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        laeufe = self.s.laeufe(a.id)
        teil = kennung.split(":", 1)[1] if ":" in kennung else ""
        _verlangen(
            grundkennung(kennung) == "umsetzung" and teil not in ("", "hand"),
            f"{kennung} ist kein Unterlauf der Umsetzung",
        )
        nach = teil.startswith("n")
        ziffern = teil[1:] if nach else teil
        _verlangen(ziffern.isdigit(), f"{kennung} ist kein Unterlauf der Umsetzung")
        nr = int(ziffern)
        plan = a.plan or {}
        schritte = tuple(a.nacharbeit) if nach else tuple(plan.get("schritte", ()))
        _verlangen(1 <= nr <= len(schritte), f"Planschritt {nr} gibt es nicht")
        _verlangen(bool(a.zweig and a.basis_commit), "Der Aufgabenzweig ist noch nicht vorbereitet")
        kurz = {
            "ziel": plan.get("ziel", ""),
            "schritte": [
                {"nr": s.get("nr", i), "ziel": s.get("ziel", "")}
                for i, s in enumerate(plan.get("schritte", ()), 1)
            ],
        }
        gescheitert: list[Any] = []
        if nach:
            pruef = [x for x in laeufe if x.schritt == "pruefungen" and x.ausgabe]
            if pruef:
                gescheitert = [
                    p for p in pruef[-1].ausgabe.get("pruefungen", ()) if not p.get("bestanden")
                ]

        def als_json(wert: Any) -> str:
            return json.dumps(wert, ensure_ascii=False, indent=2)

        roh = {
            "planschritt": als_json(schritte[nr - 1]),
            "akzeptanzkriterien": als_json(plan.get("akzeptanzkriterien", [])),
            "plan": als_json(kurz),
            "befunde_belegt": "[]",
            "pruefergebnisse": als_json(gescheitert),
        }
        return Umsetzungseingabe(roh, dict(schritte[nr - 1]), _bisheriger_kopf(a, laeufe))

    def laufplatz(
        self,
        aufgabe_id: int,
        lauf_id: int,
        *,
        arbeitsort: str,
        projektdatei: Projektdatei,
        erlaubte_befehle: Sequence[str],
    ) -> Arbeitsplatz:
        """Der Arbeitsplatz eines Laufs (`umsetzung:<n>`, `pruefungen`) über die Fabriken des
        Dienstes (`arbeitsplatz_oeffnen`, Container `container_name`). Ohne Fabrik: `Abgelehnt`."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        lauf = next((x for x in self.s.laeufe(a.id) if x.id == lauf_id), None)
        _verlangen(lauf is not None, f"Lauf {lauf_id} gehört nicht zur Aufgabe")
        assert lauf is not None
        return arbeitsplatz_oeffnen(
            self._fabriken,
            arbeitsort=arbeitsort,
            a=a,
            lauf=lauf,
            projektdatei=projektdatei,
            erlaubte_befehle=erlaubte_befehle,
        )

    # --- Läufe starten ------------------------------------------------------------------

    def _startbar(self, a: Aufgabe, kennung: str) -> None:
        # 03 §8: weder `chat` noch die Deploy-Schritte; im Chat gilt chat_entwurf, dort Vorbedingung
        # „mindestens eine Nachricht“.
        _verlangen(a.schritt != "chat", "Im Chat gilt chat_entwurf")
        _verlangen(a.schritt not in OHNE_RUNLAUF, "Für Deploy gibt es deploy_ausloesen")
        _verlangen(grundkennung(kennung) == a.schritt, "Der Schritt ist nicht aktuell")
        # 05 §10.8 Z.413: Der Lauf entsteht erst beim Absenden des Formulars; ein KI- oder
        # Programmlauf dieser Kennung wäre ein Weg zum Kopf ohne Prüfung (A295, Plan-Review K7 F3).
        _verlangen(kennung != "umsetzung:hand", "umsetzung:hand entsteht nur über handergebnis")

    def lauf_starten(
        self,
        ak: Akteur,
        aufgabe_id: int,
        art: LaufArt,
        nutzer: str,
        kennung: str | None = None,
        *,
        modellprofil: str,
        erwartete_version: int | None = None,
    ) -> None:
        """03 Z.218: neuer Lauf mit gewählter Art und gewähltem Modellprofil. `modellprofil` ist
        Pflicht (A187); ein Lauf der Art `programm` trägt keins, der Wert gilt dort nicht."""
        self._recht(ak, Aktion.LAUF_STARTEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self._aktiv(aufgabe_id, erwartete_version)
        kennung = self._kennung(a, kennung)
        self._startbar(a, kennung)
        _verlangen(art in (LaufArt.KI, LaufArt.PROGRAMM), "Von Hand gibt es handergebnis")
        _verlangen(art in SCHRITT_NACH_KENNUNG[a.schritt].ausfuehrer, "Art nicht erlaubt")
        self._profil_pruefen(ak, kennung, art, modellprofil)
        # Die Sperre „schon ein Lauf“ prüft `_lauf_anlegen` (A4t-1, 02 Z.190), gleicher Wortlaut.
        self._lauf_zu(a.id, NeuerLauf(kennung, art), nutzer, modellprofil)

    def _profil_pruefen(self, ak: Akteur, kennung: str, art: LaufArt, modellprofil: str) -> None:
        """Ein KI-Lauf braucht ein Profil; ein anderes als das der Definition ist die Aktion
        „Modellprofil wählen“ (09, `Aktion.MODELLPROFIL_WAEHLEN`, A187)."""
        if art is not LaufArt.KI:
            return
        _verlangen(bool(modellprofil.strip()), "Modellprofil fehlt")
        if modellprofil != self._profil(kennung):
            self._recht(ak, Aktion.MODELLPROFIL_WAEHLEN)

    def neu_starten(
        self,
        ak: Akteur,
        aufgabe_id: int,
        nutzer: str,
        kennung: str | None = None,
        *,
        modellprofil: str,
        erwartete_version: int | None = None,
    ) -> None:
        """03 Z.219, Z.175 („anderes Modellprofil“): bricht den Lauf ab und legt ihn mit
        `modellprofil` neu an (A187)."""
        self._recht(ak, Aktion.NEU_STARTEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self._aktiv(aufgabe_id, erwartete_version)
        kennung = self._kennung(a, kennung)
        self._startbar(a, kennung)
        aktive = [x for x in self.s.laeufe(a.id) if x.schritt == kennung and x.zustand in AKTIV]
        _verlangen(bool(aktive), "Kein laufender oder wartender Lauf")
        art = aktive[-1].art
        self._profil_pruefen(ak, kennung, art, modellprofil)
        self._abbrechen_laeufe(a.id, kennung)
        self._lauf_zu(a.id, NeuerLauf(kennung, art), nutzer, modellprofil)

    # --- Ergebnisse von Hand ------------------------------------------------------------

    def handergebnis(
        self,
        ak: Akteur,
        aufgabe_id: int,
        ausgabe: Mapping[str, Any],
        nutzer: str,
        kennung: str | None = None,
        *,
        erwartete_version: int | None = None,
        handcommit: "Handcommit | None" = None,
    ) -> None:
        """`handcommit`: für `umsetzung:hand` Pflicht, der Beleg von `handumsetzung_pruefen`
        (05 §10.8 Z.413, A293). Erweiterung nach K4, Freigabe des Leitstands am 13.12.2026."""
        a = self._aktiv(aufgabe_id, erwartete_version)
        st = SCHRITT_NACH_KENNUNG[a.schritt]
        aktion = Aktion.PLAN_FREIGEBEN if a.schritt in FREIGABEN else Aktion.HANDERGEBNIS
        self._recht(ak, aktion)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        kennung = self._kennung(a, kennung or ("chat:entwurf" if a.schritt == "chat" else None))
        _verlangen(a.schritt not in _DEPLOY, "Deploy läuft nur über deploy_ausloesen")
        _verlangen(LaufArt.MENSCH in st.ausfuehrer, "Art mensch ist hier nicht erlaubt")
        _verlangen(a.schritt != "chat" or kennung == "chat:entwurf", "Im Chat gilt chat_entwurf")
        _verlangen(
            not any(x.schritt == kennung and x.zustand in AKTIV for x in self.s.laeufe(a.id)),
            "Es läuft schon ein Lauf",
        )
        self._ausgabe_pruefen(kennung, ausgabe, LaufArt.MENSCH, self._umfeld(a, kennung))
        _umsetzung_commit_verlangen(kennung, ausgabe)
        ausgabe = _handcommit_einsetzen(a, kennung, ausgabe, handcommit, bool(self._fabriken))
        if a.schritt in GRUND_PFLICHT_SCHRITTE and ausgabe["entscheidung"] == "zurueckweisen":
            # 03 §5: die Zurückweisung braucht einen Grund und wirkt wie `zurueckweisen`; sie hat
            # keine Vorbedingung, auch kein Issue (03 Z.154, Z.159; A186).
            grund = ausgabe["grund"]
            _verlangen(isinstance(grund, str) and bool(grund.strip()), "Der Grund ist Pflicht")
            assert isinstance(grund, str)
            self.zurueckweisen(ak, aufgabe_id, grund, nutzer)
            return
        if a.schritt in GRUND_PFLICHT_SCHRITTE:  # 03 Z.122, Z.146: nur das Freigeben
            _verlangen(a.issue_nr is not None, "wartet auf Forgejo")
        self._vier_augen_pruefen(a, nutzer)
        if a.schritt == "f-ursache":
            _kandidat_gewaehlt(ausgabe)
        if a.schritt == "f-freigabe":
            _fixplan_vorhanden(ausgabe, self._stand(a).fixplaene)
        if a.schritt == "chat":
            _entwurf_zahl(ausgabe)
        # Das Handformular ist das Schema der Definition (05 Z.326): sie zählt als benutzt (A97).
        hash_, quelle = self.herkunft(kennung)
        lauf = self._lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt=kennung,
                art=LaufArt.MENSCH,
                definition_hash=hash_,
                definition_quelle=quelle,
                # 03 Z.48: ein Lauf der Art `mensch` entsteht im Zustand `ergebnis` (A4k-1b).
                zustand=LaufZustand.ERGEBNIS,
                runde=aktuelle_runde(a, kennung),
                ausgeloest_von=nutzer,
                ausgefuehrt_von=nutzer,
                ausgabe=dict(ausgabe),
            )
        )
        self._annehmen_ergebnis(a, lauf, nutzer)

    def _annehmen_ergebnis(self, a: Aufgabe, lauf: Lauf, nutzer: str) -> None:
        """Der Annahmeweg von `annehmen` und `handergebnis` (A4k-1b): `ergebnis` → `angenommen`
        über `_wechsel`, dann die Wirkung über `_annehmen_intern`. Ein Freigabe-Lauf trägt danach
        den freigegebenen Plan in `plan` (05 Z.399, Z.531: „trägt das Programm ein“, A184)."""
        angenommen = self._wechsel(lauf, LaufZustand.ANGENOMMEN)
        ausgabe = dict(angenommen.ausgabe)
        if a.schritt in GRUND_PFLICHT_SCHRITTE and ausgabe.get("entscheidung") == "freigeben":
            if a.schritt == "plan-freigabe":
                ausgabe["plan"] = a.plan_entwurf
            else:
                ausgabe["plan"] = self._stand(a).fixplaene.get(ausgabe["weg"])
        self._annehmen_intern(replace(angenommen, entschieden_von=nutzer, ausgabe=ausgabe))

    def _vier_augen_pruefen(self, a: Aufgabe, nutzer: str) -> None:
        """05 Z.401 (A4q-4): Ist `Projekt.vier_augen` wahr, gibt den Plan nicht frei, wer den
        letzten angenommenen Lauf `planentwurf` oder `plankorrektur` als Mensch ausgeführt hat.
        Die EINE Prüfung beider Freigabewege (`annehmen`, `handergebnis`); nur bei
        `plan-freigabe` (05 §10.7), nicht bei `entscheidungen` und `f-freigabe`."""
        if a.schritt != "plan-freigabe" or not self.s.projekt(a.id).vier_augen:
            return
        plaene = [
            x
            for x in self.s.laeufe(a.id)
            if grundkennung(x.schritt) in ("planentwurf", "plankorrektur")
            and x.zustand is LaufZustand.ANGENOMMEN
        ]
        selbst = bool(plaene) and plaene[-1].art is LaufArt.MENSCH
        _verlangen(
            not (selbst and plaene[-1].ausgefuehrt_von == nutzer),
            "Vier Augen: Wer den Plan von Hand geschrieben hat, gibt ihn nicht selbst frei",
        )

    def annehmen(
        self,
        ak: Akteur,
        aufgabe_id: int,
        lauf_id: int,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
        geaenderte_felder: Mapping[str, Any] | None = None,
    ) -> None:
        """Nimmt das Ergebnis eines Laufs an. `geaenderte_felder` sind die Felder, die der Mensch
        auf der Annahme-Seite geändert hat (09 Z.92, A194): sie ersetzen die Felder der obersten
        Ebene, und alle Prüfungen sehen das zusammengesetzte Ergebnis. Gespeichert wird das
        angenommene Ergebnis in `ausgabe`; `rohausgaben` (die KI-Ausgabe) bleibt, wie sie ist."""
        a = self._aktiv(aufgabe_id, erwartete_version)
        lauf = self._lauf(a.id, lauf_id)
        st = SCHRITT_NACH_KENNUNG[grundkennung(lauf.schritt)]
        _verlangen(lauf.zustand is LaufZustand.ERGEBNIS, "Der Lauf hat kein Ergebnis")
        _verlangen(st.annahme in (Annahme.MENSCH_EPLUS, Annahme.MENSCH_PPLUS), "Läuft automatisch")
        _verlangen(grundkennung(lauf.schritt) == a.schritt, "Der Schritt ist nicht aktuell")
        self._recht(
            ak,
            Aktion.PLAN_FREIGEBEN
            if st.annahme is Annahme.MENSCH_PPLUS
            else Aktion.ENTWURF_ENTSCHEIDEN,
        )
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        # Nach dem Rechtetor (A195): ein Unbefugter erfährt nichts über die änderbaren Felder.
        geaendert = dict(geaenderte_felder or {})
        _felder_aenderbar(lauf.schritt, geaendert)
        ergebnis = {**lauf.ausgabe, **geaendert}
        self._ausgabe_pruefen(lauf.schritt, ergebnis, LaufArt.MENSCH, self._umfeld(a, lauf.schritt))
        _umsetzung_commit_verlangen(lauf.schritt, ergebnis)
        if a.schritt in ("plan-freigabe", "f-freigabe"):
            _verlangen(lauf.art is LaufArt.MENSCH, "Freigabe nur durch einen Menschen")
        if a.schritt == "plan-freigabe" or a.schritt == "f-freigabe":
            _verlangen(a.issue_nr is not None, "wartet auf Forgejo")
        self._vier_augen_pruefen(a, nutzer)
        if a.schritt == "f-ursache":
            _kandidat_gewaehlt(ergebnis)
        if a.schritt == "f-freigabe":
            _fixplan_vorhanden(ergebnis, self._stand(a).fixplaene)
        if a.schritt == "chat":
            _entwurf_zahl(ergebnis)
        self._annehmen_ergebnis(a, replace(lauf, ausgabe=ergebnis), nutzer)

    def zurueckweisen(
        self,
        ak: Akteur,
        aufgabe_id: int,
        grund: str,
        nutzer: str,
        lauf_id: int | None = None,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(bool(grund.strip()), "Der Grund ist Pflicht")
        if lauf_id is None:
            _verlangen(a.schritt in GRUND_PFLICHT_SCHRITTE, "Nichts zurückzuweisen")
            self._recht(ak, Aktion.PLAN_FREIGEBEN)
            _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
            # Die Zurückweisung ohne Lauf ist ein Lauf der Art `mensch` (A175).
            lauf = Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt=a.schritt,
                art=LaufArt.MENSCH,
                zustand=LaufZustand.ZURUECKGEWIESEN,
                runde=aktuelle_runde(a, a.schritt),
                ausgeloest_von=nutzer,
                ausgefuehrt_von=nutzer,
                entschieden_von=nutzer,
                grund=grund,
            )
            lauf = self._lauf_anlegen(lauf)
        else:
            lauf = self._lauf(a.id, lauf_id)
            _verlangen(lauf.zustand is LaufZustand.ERGEBNIS, "Der Lauf hat kein Ergebnis")
            _verlangen(grundkennung(lauf.schritt) == a.schritt, "Der Schritt ist nicht aktuell")
            _verlangen(lauf.schritt in ("chat:entwurf", "triage", "f-ursache"), "Läuft automatisch")
            self._recht(ak, Aktion.ENTWURF_ENTSCHEIDEN)
            _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
            lauf = self._wechsel(lauf, LaufZustand.ZURUECKGEWIESEN, grund)
            lauf = replace(lauf, entschieden_von=nutzer)
            self._lauf_aendern(lauf)
        self._anwenden(a.id, zurueckweisung(a, lauf, self._stand(a)))

    def ueberspringen(
        self,
        ak: Akteur,
        aufgabe_id: int,
        grund: str,
        nutzer: str,
        kennung: str | None = None,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(bool(grund.strip()), "Der Grund ist Pflicht")
        _verlangen(a.schritt not in NIE_UEBERSPRINGEN, "Dieser Schritt wird nie übersprungen")
        if a.schritt in _LEICHT:
            self._recht(ak, Aktion.UEBERSPRINGEN_LEICHT)
        elif a.schritt in _PRUEFUNG:
            _verlangen(not a.sperrliste, "Bei berührter Sperrliste überspringt niemand")
            self._recht(ak, Aktion.UEBERSPRINGEN_PRUEFUNG)
        else:
            _verlangen(a.schritt in _DEPLOY, "Dieser Schritt wird nicht übersprungen")
            self._recht(ak, Aktion.UEBERSPRINGEN_DEPLOY)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        if kennung is None:
            if a.schritt in ("audit", "diff-review"):
                offen = self.offene_unterlaeufe(a)
                _verlangen(bool(offen), "Alle Unterläufe sind erledigt")
                kennung = offen[0]
            else:
                kennung = a.schritt
        kennung = self._kennung(a, kennung)
        # A144: ein Mensch beendet alle aktiven Läufe der Aufgabe; an audit und diff-review nur die
        # eine übersprungene Kennung, die übrigen Unterläufe laufen weiter (02 Z.190). Verlässt
        # die Aufgabe danach den Schritt, enden dessen übrige offene Läufe in `_anwenden` (A730).
        if a.schritt in ("audit", "diff-review"):
            self._abbrechen_laeufe(a.id, kennung)
        else:
            self._abbrechen_laeufe(a.id)
        lauf = self._lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt=kennung,
                art=LaufArt.UEBERSPRUNGEN,
                zustand=LaufZustand.ANGENOMMEN,
                runde=aktuelle_runde(a, kennung),
                ausgeloest_von=nutzer,
                entschieden_von=nutzer,
                grund=grund,
            )
        )
        self._annehmen_intern(lauf)

    # --- Deploy -------------------------------------------------------------------------

    def deploy_ausloesen(
        self,
        ak: Akteur,
        aufgabe_id: int,
        nutzer: str,
        uebersteuern_grund: str | None = None,
        *,
        erwartete_version: int | None = None,
        tatsachen: deploy.Tatsachen | None = None,
    ) -> None:
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(a.schritt in _DEPLOY, "Kein Deploy-Schritt")
        art = "int" if a.schritt == "deploy-integration" else "live"
        self._recht(ak, Aktion.DEPLOY_AUSLOESEN, art)
        # V5 liest die Deploy-Läufe anderer Aufgaben: ohne gemeinsame Sperre bestünden zwei
        # gleichzeitige Auslösungen beide (A1692).
        self.s.umgebung_sperren(art)
        if uebersteuern_grund is not None:
            self._recht(ak, Aktion.VORPRUEFUNG_UEBERSTEUERN)
            _verlangen(bool(uebersteuern_grund.strip()), "Der Grund ist Pflicht")
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        pruefungen = self._vorpruefen(
            a, ak, tatsachen, ohne_lauf=None, uebersteuert=uebersteuern_grund is not None
        )
        if deploy.gesperrt(pruefungen):
            raise Abgelehnt("; ".join(p.text for p in pruefungen if p.sperrend and not p.bestanden))
        # Der Grund des Übersteuerns steht am Lauf: der Worker prüft vor dem Einspielen erneut
        # (10 §4 Punkt 1) und muss wissen, dass V10 bewusst übersteuert wurde.
        self._lauf_zu(
            a.id, NeuerLauf(a.schritt, LaufArt.PROGRAMM, uebersteuern_grund or ""), nutzer
        )

    def deploy_vorpruefen(
        self,
        ak: Akteur | None,
        aufgabe_id: int,
        tatsachen: deploy.Tatsachen | None,
        *,
        ohne_lauf: int | None = None,
        uebersteuert: bool = False,
    ) -> list[deploy.Vorpruefung]:
        """Die Vorprüfungen des aktuellen Deploy-Schritts (10 §3), ohne Wirkung: für die Seite
        (09 §4 „Deploy“) und für den Lauf, der vor dem Einspielen erneut prüft (10 §4 Punkt 1;
        `ohne_lauf` ist dann er selbst). `ak` ist der auslösende Mensch mit seiner Rolle von
        jetzt; `None` hat keine Rolle, V6 besteht dann nur beim automatischen Lauf auf `int`."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        _verlangen(a.schritt in _DEPLOY, "Kein Deploy-Schritt")
        if ohne_lauf is not None:
            # Die Nachprüfung vor dem Einspielen gilt nur einem Lauf, der noch gilt: Aufgabe aktiv,
            # der Lauf läuft und gehört zum aktuellen Schritt (sonst ist er abgebrochen, pausiert
            # oder überholt, und es wird nichts eingespielt).
            lauf = self._lauf(a.id, ohne_lauf)
            _verlangen(a.zustand is AufgabeZustand.AKTIV, "Die Aufgabe ist nicht aktiv")
            _verlangen(lauf.zustand is LaufZustand.LAEUFT, "Der Lauf läuft nicht")
            _verlangen(grundkennung(lauf.schritt) == a.schritt, "Der Schritt ist nicht aktuell")
        return self._vorpruefen(a, ak, tatsachen, ohne_lauf=ohne_lauf, uebersteuert=uebersteuert)

    def _vorpruefen(
        self,
        a: Aufgabe,
        ak: Akteur | None,
        tatsachen: deploy.Tatsachen | None,
        *,
        ohne_lauf: int | None,
        uebersteuert: bool,
    ) -> list[deploy.Vorpruefung]:
        art = "int" if a.schritt == "deploy-integration" else "live"
        umgebung, daten = self.s.deploy_fakten(a.id, art)
        if tatsachen is not None:
            # Die Tatsachen gelten nur für den Stand, für den sie ermittelt wurden (A431).
            _verlangen(
                tatsachen.umgebung == art
                and tatsachen.merge_commit == a.merge_commit
                and tatsachen.stand_commit == umgebung.stand_commit,
                "Der Stand hat sich seit der Prüfung geändert, bitte die Seite neu laden",
            )
            daten = replace(
                daten,
                merge_im_hauptzweig=tatsachen.merge_im_hauptzweig,
                deploy_sh_vorhanden=tatsachen.deploy_sh_vorhanden,
                stand_ist_vorfahre=tatsachen.stand_ist_vorfahre,
                ssh_test_ok=tatsachen.ssh_test_ok,
                ssh_test_zeit=tatsachen.ssh_test_zeit,
            )
        # Übersteuern gilt nur, solange der Mensch das Recht dazu hat (09 §2 Z.53).
        darf_uebersteuern = ak is not None and darf(
            ak.rolle,
            Aktion.VORPRUEFUNG_UEBERSTEUERN,
            Kontext(umgebung=None, ist_instanz_admin=ak.ist_instanz_admin),
        )
        daten = replace(
            daten,
            # 10 §3 V6: die Ausnahme gilt nur dem Lauf, den das Programm bei
            # `integration_automatisch` selbst anlegt, also nur ohne auslösenden Menschen.
            automatisch_int=daten.automatisch_int and ak is None,
            andere_deploys_aktiv=daten.andere_deploys_aktiv
            or (daten.andere_deploys_wartend and ohne_lauf is None),
            rolle=ak.rolle if ak is not None else None,
            ist_instanz_admin=ak.ist_instanz_admin if ak is not None else False,
            stand_uebersteuert=uebersteuert and darf_uebersteuern,
        )
        laeufe = [
            deploy.DeployLauf(
                x.schritt, x.zustand.value, x.art.value, _lauf_commit(x), _umg(x), x.grund
            )
            for x in self.s.laeufe(a.id)
            if x.id != ohne_lauf
        ]
        return deploy.vorpruefungen(
            deploy.DeployAufgabe(a.kopf_commit, a.merge_commit, a.sperrliste),
            umgebung,
            laeufe,
            daten,
        )

    def folgeaufgabe_anlegen(
        self, ak: Akteur, aufgabe_id: int, nutzer: str, *, erwartete_version: int | None = None
    ) -> Aufgabe:
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(a.schritt in _DEPLOY, "Kein Deploy-Schritt")
        self._recht(
            ak, Aktion.FOLGEAUFGABE_ANLEGEN, "int" if a.schritt.endswith("integration") else "live"
        )
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        gescheitert = [x for x in self.s.laeufe(a.id) if x.schritt == a.schritt]
        _verlangen(
            bool(gescheitert) and gescheitert[-1].zustand is LaufZustand.FEHLGESCHLAGEN,
            "Der Deploy ist nicht fehlgeschlagen",
        )
        # 03 Z.176 (M:4, A192): vorbelegt mit dem Text des gescheiterten Deploy-Laufs, `fehler`,
        # sonst seine Ausgabe; er geht als `beschreibung` in das Issue der Folgeaufgabe.
        letzter = gescheitert[-1]
        text = letzter.fehler or (
            json.dumps(dict(letzter.ausgabe), ensure_ascii=False, sort_keys=True)
            if letzter.ausgabe
            else ""
        )
        titel = f"{a.schritt} von Aufgabe {a.id} gescheitert"  # A275
        neu = self._fehleraufgabe(nutzer, titel, text)
        self._hinweis(a.id, "folgeaufgabe_angelegt", nutzer, str(neu.id))
        return neu

    # --- Pausieren, Fortsetzen, Abbrechen -----------------------------------------------

    def pausieren(
        self, ak: Akteur, aufgabe_id: int, nutzer: str, *, erwartete_version: int | None = None
    ) -> None:
        self._recht(ak, Aktion.PAUSIEREN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        self._pausieren(self._aktiv(aufgabe_id, erwartete_version), PauseGrund.NUTZER, nutzer)

    def _pausieren(self, a: Aufgabe, grund: PauseGrund, von: str) -> None:
        self._abbrechen_laeufe(a.id)
        self._anwenden(
            a.id, Wirkung(felder={"zustand": AufgabeZustand.PAUSIERT, "pause_grund": grund})
        )
        self._hinweis(a.id, "pausiert", von, grund)

    def fortsetzen(
        self, ak: Akteur, aufgabe_id: int, nutzer: str, *, erwartete_version: int | None = None
    ) -> None:
        self._recht(ak, Aktion.FORTSETZEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self.s.aufgabe_sperren(aufgabe_id)
        _version_pruefen(a, erwartete_version)
        _verlangen(a.zustand is AufgabeZustand.PAUSIERT, "Die Aufgabe ist nicht pausiert")
        _verlangen(
            a.pause_grund not in _NUR_FORTSETZEN_IN,
            "Nur fortsetzen_in",
        )
        # 04 §9: Fortsetzen nach geschlossenem Issue öffnet es wieder (A289); der Schlüssel trägt
        # die Version vor dem Ereignis, damit jedes erneute Schließen wieder geöffnet wird.
        oeffnen = (
            (OutboxEintrag("issue_oeffnen", f"oeffnen:{a.id}:{a.version}"),)
            if a.pause_grund == PauseGrund.ISSUE_GESCHLOSSEN
            else ()
        )
        self._anwenden(
            a.id,
            Wirkung(
                felder={"zustand": AufgabeZustand.AKTIV, "pause_grund": PauseGrund.LEER},
                outbox=oeffnen,
            ),
        )
        neu = self.s.aufgabe_sperren(a.id)
        # In der Nacharbeit beginnt `umsetzung` mit `umsetzung:n1`, nicht mit `umsetzung:1`.
        w = eintritt(neu, self._stand(neu), nacharbeit=bool(neu.nacharbeit))
        self._anwenden(a.id, replace(w, neue_laeufe=self._fortsetz_laeufe(neu, w.neue_laeufe)))
        self._hinweis(a.id, "fortgesetzt", nutzer)

    def _fortsetz_laeufe(self, a: Aufgabe, neue: tuple[NeuerLauf, ...]) -> tuple[NeuerLauf, ...]:
        """Läufe, die `fortsetzen` anlegt (03 §8 Z.166, Z.227; 03 Z.89): kein zweiter Lauf
        `pull-request`, wenn im Durchgang einer im Ergebnis steht; Unterläufe ab dem ersten
        nicht angenommenen, angenommene der Runde bleiben."""
        laeufe = [x for x in self.s.laeufe(a.id) if x.runde == aktuelle_runde(a, x.schritt)]
        fertig = {x.schritt for x in laeufe if x.zustand is LaufZustand.ANGENOMMEN}
        if a.schritt == "pull-request":
            if any(
                x.schritt == "pull-request" and x.zustand is LaufZustand.ERGEBNIS for x in laeufe
            ):
                return ()
            return neue
        if a.schritt in ("audit", "diff-review"):
            return tuple(n for n in neue if n.schritt not in fertig)
        if a.schritt == "umsetzung" and neue:
            nach = bool(a.nacharbeit)
            gesamt = len(a.nacharbeit) if nach else self._stand(a).planschritte
            for nr in range(1, gesamt + 1):
                kennung = f"umsetzung:{'n' if nach else ''}{nr}"
                if kennung not in fertig:
                    return (NeuerLauf(kennung, LaufArt.KI),)
        return neue

    def abbrechen(
        self,
        ak: Akteur,
        aufgabe_id: int,
        grund: str,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        self._recht(ak, Aktion.ABBRECHEN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self.s.aufgabe_sperren(aufgabe_id)
        _version_pruefen(a, erwartete_version)
        _verlangen(a.zustand in (AufgabeZustand.AKTIV, AufgabeZustand.PAUSIERT), "Schon beendet")
        _verlangen(bool(grund.strip()), "Der Grund ist Pflicht")
        self._abbrechen_laeufe(a.id, zustaende=OFFEN_LAUF)
        self._anwenden(
            a.id,
            Wirkung(
                # A181: der Abbruchgrund steht im Hinweis, nicht in `pause_grund` (02 Z.136).
                felder={"zustand": AufgabeZustand.ABGEBROCHEN, "pause_grund": PauseGrund.LEER},
                outbox=(OutboxEintrag("issue_schliessen", f"schliessen:{a.id}"),),
            ),
        )
        self._hinweis(a.id, "abgebrochen", nutzer, grund)

    def fortsetzen_in(
        self,
        ak: Akteur,
        aufgabe_id: int,
        grund: str,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        self._recht(ak, Aktion.FORTSETZEN_IN)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self.s.aufgabe_sperren(aufgabe_id)
        _version_pruefen(a, erwartete_version)
        _verlangen(a.zustand is AufgabeZustand.PAUSIERT, "Die Aufgabe ist nicht pausiert")
        _verlangen(bool(grund.strip()), "Der Grund ist Pflicht")
        if a.pause_grund == PauseGrund.PR_GESCHLOSSEN:
            felder: dict[str, Any] = {
                "zustand": AufgabeZustand.AKTIV,
                "pause_grund": PauseGrund.LEER,
                "schritt": "umsetzung",
                "durchgang": a.durchgang + 1,
                "pr_nr": None,
                "nacharbeit": (),
            }
            self._anwenden(
                a.id,
                Wirkung(
                    felder=felder,
                    benachrichtigungen=(Benachrichtigung("handarbeit_offen", Rolle.ENTWICKLER),),
                ),
            )
            self._hinweis(a.id, "fortgesetzt_in", nutzer, grund)
        elif a.pause_grund == PauseGrund.MERGE_OHNE_PRUEFUNG:
            self._anwenden(
                a.id,
                Wirkung(
                    felder={
                        "zustand": AufgabeZustand.AKTIV,
                        "pause_grund": PauseGrund.LEER,
                        "schritt": "deploy-integration",
                    }
                ),
            )
            neu = self.s.aufgabe_sperren(a.id)
            self._anwenden(a.id, eintritt(neu, self._stand(neu)))
            self._hinweis(a.id, "fortgesetzt_in", nutzer, grund)
        else:
            raise Abgelehnt("Hier gilt fortsetzen")

    # --- Entscheidungen innerhalb von Schritten (03 §6) ----------------------------------

    def befund_entscheiden(
        self,
        ak: Akteur,
        aufgabe_id: int,
        fingerabdruck: str,
        wahl: Wahl,
        grund: str,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        self._recht(ak, Aktion.BEFUND_ENTSCHEIDEN)
        a = self._aktiv(aufgabe_id, erwartete_version)
        _verlangen(a.schritt == "befunde", "Kein Befunde-Schritt")
        lauf = [
            x
            for x in self.s.laeufe(a.id)
            if x.schritt == "befunde"
            and x.zustand is LaufZustand.ANGENOMMEN
            and x.runde == aktuelle_runde(a, "befunde")
        ]
        _verlangen(bool(lauf), "Kein Ergebnis der Befunde")
        neu = lauf[-1]
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        _verlangen(wahl is Wahl.BEHEBEN or bool(grund.strip()), "Grund fehlt")
        satz = next((x for x in self._code_saetze(a) if x.fingerabdruck == fingerabdruck), None)
        if satz is None:
            raise Abgelehnt("Unbekannter Fingerabdruck")
        _verlangen(satz.offen, "Befund nicht offen")
        self.s.befund_aendern(
            replace(satz, status=wahl.status, status_grund=grund, entschieden_von=nutzer)
        )
        if self._stand(a).offene_faelle == 0:
            # 03 §6: Die Wirkung läuft erst, wenn alle Fälle entschieden sind; 03 Z.91 ebenso.
            self._behoben_setzen(a, aktuelle_runde(a, "befunde"))
            self._anwenden(a.id, self._wirkung(a, neu, uebernehmen=False))
        # Je Auswahl ein Hinweis (03 Z.178), nach der Wirkung, damit `stand` sie zeigt.
        self._hinweis(
            a.id,
            "befund_entschieden",
            nutzer,
            grund,
            wahl=wahl.value,
            fingerabdruck=fingerabdruck,
        )

    def rundengrenze_entscheiden(
        self,
        ak: Akteur,
        aufgabe_id: int,
        wahl: str,
        nutzer: str,
        *,
        erwartete_version: int | None = None,
    ) -> None:
        _verlangen(wahl in ("ki", "hand", "abbrechen"), "Unbekannte Wahl")
        if wahl == "abbrechen":
            self._recht(ak, Aktion.RUNDENGRENZE_ABBRECHEN)
        else:
            self._recht(ak, Aktion.RUNDENGRENZE_WEITER)
        _verlangen(bool(nutzer.strip()), "Nutzer fehlt")
        a = self._aktiv(aufgabe_id, erwartete_version)
        s = self._stand(a)
        _verlangen(a.schritt in ("pruefungen", "befunde"), "Keine Rundengrenze")
        _verlangen(a.pruef_runde >= MAX_PRUEF_RUNDE, "Die Rundengrenze ist nicht erreicht")
        offen = [x for x in s.laeufe if x.schritt == a.schritt and x.zustand in OFFEN_LAUF]
        _verlangen(not offen, "Der Schritt läuft noch")
        if a.schritt == "befunde":
            _verlangen(s.belegt > 0, "Keine belegten Befunde")
            liste = s.nacharbeit_befunde
        else:
            liste = s.nacharbeit_pruefungen
        if wahl == "abbrechen":
            self.abbrechen(ak, aufgabe_id, "Rundengrenze: abgebrochen", nutzer)
            return
        felder: dict[str, Any] = {
            "schritt": "umsetzung",
            "durchgang": a.durchgang + 1,
            "nacharbeit": liste,
        }
        if wahl == "ki":
            # Ausdrücklich gewählt (X4, A802): am Filter der Vorgabe vorbei, nur der Riegel prüft.
            ki = NeuerLauf("umsetzung:n1", LaufArt.KI)
            _verlangen(
                self._ki_weg(ki.schritt, vorgabe=False),
                f"Für {ki.schritt} gibt es keinen ausführbaren KI-Weg",
            )
            self._anwenden(a.id, Wirkung(felder=felder))
            self._lauf_zu(a.id, ki)
        else:
            meldung = Benachrichtigung("handarbeit_offen", Rolle.ENTWICKLER)
            self._anwenden(a.id, Wirkung(felder=felder, benachrichtigungen=(meldung,)))
        self._hinweis(a.id, "rundengrenze", nutzer, wahl)

    # --- Ereignisse des Programms -------------------------------------------------------

    def lauf_begonnen(self, aufgabe_id: int, lauf_id: int, jetzt: datetime) -> bool:
        """Idempotent (03 §9): nur ein wartender Lauf einer aktiven Aufgabe beginnt, und nur,
        wenn er zum aktuellen Schritt gehört (A125); sonst endet das Ereignis ohne Wirkung.
        `jetzt` ist Pflicht (Regel 6, A190): der Dienst hat keine Uhr, `begonnen_am` = `jetzt`."""
        a = self.s.aufgabe_sperren(aufgabe_id)
        lauf = self._lauf(a.id, lauf_id)
        if (
            lauf.zustand is not LaufZustand.WARTEND
            or a.zustand is not AufgabeZustand.AKTIV
            or grundkennung(lauf.schritt) != a.schritt
        ):
            return False
        self._wechsel(replace(lauf, begonnen_am=jetzt), LaufZustand.LAEUFT)
        return True

    def lauf_ergebnis(
        self,
        aufgabe_id: int,
        lauf_id: int,
        ausgabe: Mapping[str, Any],
        eingabe: Any = None,
        rohausgaben: Sequence[str] = (),
        *,
        messwerte: Messwerte | None = None,
        beendet_am: datetime | None = None,
    ) -> None:
        """Ein KI- oder Programmlauf meldet sein Ergebnis. `messwerte` kommen aus dem
        `Laufergebnis` des Ausführers, `beendet_am` ist die Zeit des Aufrufers (Regel 6); der
        Dienst rechnet nichts nach (Kernplan A4r-2, A270). `eingabe_hash` und `gekuerzt` leitet
        er aus `eingabe` ab (A4p-2, A268)."""
        a = self._aktiv(aufgabe_id)
        lauf = _gemessen(self._lauf(a.id, lauf_id), messwerte, beendet_am)
        _verlangen(lauf.zustand is LaufZustand.LAEUFT, "Der Lauf läuft nicht")
        _verlangen(lauf.art in (LaufArt.KI, LaufArt.PROGRAMM), "Nur KI und Programm")
        # 1b (A709): Die Umsetzung von Hand meldet nur ein Mensch, mit Beleg (A293).
        _verlangen(
            lauf.schritt != "umsetzung:hand",
            "umsetzung:hand meldet nur ein Mensch über handergebnis",
        )
        # A96: Pakete gibt es nur für KI-Läufe; ein Deploy-Lauf der Art `programm` trägt den
        # `merge_commit` (R4), den `_lauf_zu` gesetzt hat. Eine fremde `eingabe` wird abgelehnt.
        _verlangen(eingabe is None or lauf.art is LaufArt.KI, "Eine eingabe nur für KI-Läufe")
        kennung = grundkennung(lauf.schritt)
        # Vor jeder Änderung: eine abgelehnte Meldung ändert nichts (R9).
        _verlangen(kennung == a.schritt, "Der Schritt ist nicht aktuell")
        # Ein Ergebnis aus einem früheren Durchgang gehört nicht zur Aufgabe, wie sie jetzt ist.
        _verlangen(lauf.runde == aktuelle_runde(a, lauf.schritt), "Der Durchgang ist nicht aktuell")
        # 05 Z.508 (A199): Eingang KI, auch bei Programmläufen (dort bindet keine Regel).
        self._ausgabe_pruefen(lauf.schritt, ausgabe, LaufArt.KI, self._umfeld(a, lauf.schritt))
        _umsetzung_commit_verlangen(lauf.schritt, ausgabe)
        # A9: `commit` von `pruefungen` ist der geprüfte `kopf_commit` (05 §10.9, 03 R3). Ein
        # abweichender gemeldeter Commit wird abgelehnt, nicht überschrieben.
        _verlangen(
            kennung != "pruefungen" or ausgabe.get("commit") in (None, a.kopf_commit),
            "Der Commit der Prüfung weicht vom kopf_commit der Aufgabe ab",
        )
        # A1010 (H4): Das Schema nimmt `8.0` als integer an; die Nummer gilt nur in der EINEN
        # Lesart `pr_nr_aus`, sonst fände `_pr_lauf` den Lauf später nicht.
        _verlangen(
            kennung != "pull-request" or pr_nr_aus(ausgabe["pr_nr"]) is not None,
            "Ungültige Pull-Request-Nummer",
        )
        # A1007: Die Aufgabe hat EINEN PR (10 §1 Z.11, 03 Z.166). Ein Ergebnis mit einer anderen
        # Nummer als der gesetzten wird abgelehnt, nicht übernommen, wie A9 beim Commit.
        _verlangen(
            kennung != "pull-request" or _quelle_gehalten(a, ausgabe["pr_nr"]),
            "Das Ergebnis nennt einen anderen Pull-Request als die Aufgabe",
        )
        ausgabe = dict(ausgabe)
        # Der Commit steht nur in der Ausgabe (02 Z.158–190), und nur dort, wo das Schema des
        # Schritts ihn kennt. Die Quelle ist die Aufgabe: `pruefungen` trägt den geprüften
        # `kopf_commit` (03 R3, 10 §1 Z.9), ein Deploy den `merge_commit` (03 R4, 10 §2 Z.54).
        if kennung == "pruefungen":
            ausgabe["commit"] = a.kopf_commit
        elif kennung in _DEPLOY:
            ausgabe["commit"] = a.merge_commit
            if ausgabe.get("bestanden") is not True:
                # 10 §3 Z.97–98: nur `bestanden = true` wird angenommen, alles andere ist ein
                # Fehlschlag, `stand_commit` bleibt unverändert.
                # A4k-3b (Leitstand 19:18 (b)): `fehler` mit den Exit-Codes, die Ausgabe bleibt.
                codes = ", ".join(
                    f"{k} {ausgabe[k]}"
                    for k in ("deploy_exit", "smoke_exit")
                    if ausgabe.get(k) is not None
                )
                if ausgabe.get("deploy_exit") == 0:
                    # 10 §4 Punkt 6: das Einspielen gelang, nur der Smoke-Test scheiterte. Der
                    # Stand liegt auf der Umgebung, die Übersicht zeigt „Smoke-Test gescheitert“.
                    art = "int" if kennung == "deploy-integration" else "live"
                    self.s.stand_commit_setzen(a.id, art, a.merge_commit, smoke_gescheitert=True)
                self._fehlgeschlagen(
                    replace(
                        lauf,
                        zustand=LaufZustand.FEHLGESCHLAGEN,
                        fehler="bestanden ist nicht wahr" + (f" ({codes})" if codes else ""),
                        ausgabe=ausgabe,
                        rohausgaben=tuple(rohausgaben),
                    )
                )
                return
        lauf = replace(
            self._wechsel(lauf, LaufZustand.ERGEBNIS),
            ausgabe=ausgabe,
            rohausgaben=tuple(rohausgaben),
        )
        # Das Paket des KI-Laufs (A96); oben wurde jede andere Art abgelehnt. Hash und Kürzung
        # kommen aus derselben gespeicherten Eingabe, nicht als zweiter Wert (A268).
        if eingabe is not None:
            eingabe_hash, gekuerzt = eingabe_kennwerte(eingabe)
            lauf = replace(lauf, eingabe=eingabe, eingabe_hash=eingabe_hash, gekuerzt=gekuerzt)
        self._lauf_aendern(lauf)
        st = SCHRITT_NACH_KENNUNG[kennung]
        if kennung == "pruefungen" and not ausgabe["bestanden"]:
            lauf = self._wechsel(lauf, LaufZustand.ZURUECKGEWIESEN, _pruef_grund(ausgabe))
            self._anwenden(a.id, zurueckweisung(a, lauf, self._stand(a)))
        # ANNAHME A148: Der Lauf `chat:nachricht` wird automatisch angenommen (03 Z.84), obwohl
        # `chat` `MENSCH_EPLUS` ist; die Bedingung nennt den Lauf, nicht den Schritt, denn nur der
        # Entwurf `chat:entwurf` wartet auf E+. Grund: kein Eintrag in `zustand.py` je Unterlauf.
        elif (
            st.annahme in (Annahme.AUTOMATISCH, Annahme.AUTOMATISCH_ODER_EPLUS)
            or lauf.schritt == "chat:nachricht"
        ):
            self._wechsel(lauf, LaufZustand.ANGENOMMEN)
            if lauf.schritt == "chat:nachricht":
                # A157: die KI-Antwort wird zur Chatnachricht (02 Z.234–237). Sie entsteht erst
                # nach der letzten Ablehnung der Strecke (R9): `_anwenden` mit leerer Wirkung
                # (`wirkung` gibt für `chat:nachricht` nichts zurück) lehnt nichts mehr ab.
                self.s.chatnachricht_anlegen(
                    Chatnachricht(
                        aufgabe_id=a.id,
                        rolle=ChatRolle.KI,
                        text=ausgabe["antwort"],
                        lauf=lauf.id,
                    )
                )
            if kennung in _DEPLOY:
                art = "int" if kennung == "deploy-integration" else "live"
                self.s.stand_commit_setzen(a.id, art, a.merge_commit)
            angenommen = replace(lauf, zustand=LaufZustand.ANGENOMMEN)
            self._anwenden(a.id, self._wirkung(a, angenommen, uebernehmen=True))
        else:
            # 04 §5 Z.92 (A714): Der Lauf bleibt im Ergebnis und wartet auf einen Menschen, auf
            # die Annahme oder bei `pull-request` auf den Merge. Die spätere Annahme ändert
            # diesen Kommentar (`_outbox`, R7).
            if kennung == "pull-request" and a.pr_nr is None:
                # 10 §1 Z.15 (A1000): `Aufgabe.pr_nr` wird hier gesetzt, vor dem Kommentar, dessen
                # `stand` sie trägt. Erst damit liest der Abgleich den PR (04 §9 Z.181). Dazu die
                # Benachrichtigung `merge_offen` an E+ aus demselben Satz. A1010 (Codex c4bb641
                # 8): nur aus leer; ein Ergebnis mit derselben Nummer setzt und meldet nichts.
                self._anwenden(
                    a.id,
                    Wirkung(
                        felder={"pr_nr": ausgabe["pr_nr"]},
                        benachrichtigungen=(Benachrichtigung("merge_offen", Rolle.ENTWICKLER),),
                    ),
                )
            self._outbox(
                a.id,
                OutboxEintrag(
                    "kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis", {"lauf": lauf.id}
                ),
            )

    def lauf_fehlgeschlagen(
        self,
        aufgabe_id: int,
        lauf_id: int,
        fehler: str,
        rohausgaben: Sequence[str] = (),
        *,
        messwerte: Messwerte | None = None,
        beendet_am: datetime | None = None,
    ) -> None:
        """`rohausgaben`: die Antworten der KI, auch die ungültigen (02 Z.182, A97), auch die
        von `ZeitlimitErreicht`. `messwerte` und `beendet_am` wie bei `lauf_ergebnis`."""
        a = self._aktiv(aufgabe_id)
        lauf = _gemessen(self._lauf(a.id, lauf_id), messwerte, beendet_am)
        _verlangen(lauf.zustand in (LaufZustand.LAEUFT, LaufZustand.ERGEBNIS), "Nichts zu beenden")
        # 02 Z.184: der Fehlertext steht in `fehler`, `grund` bleibt leer (A4k-3b).
        neu = replace(lauf, zustand=LaufZustand.FEHLGESCHLAGEN, fehler=fehler)
        if rohausgaben:  # ohne Angabe bleibt, was der Lauf schon trägt
            neu = replace(neu, rohausgaben=tuple(rohausgaben))
        self._fehlgeschlagen(neu)

    def _fehlgeschlagen(self, lauf: Lauf) -> None:
        """Speichert den gescheiterten Lauf und benachrichtigt (02 Z.319 `lauf_fehlgeschlagen`):
        den Auslöser, sonst alle mit der Rolle, die nach 03 §6 entscheidet: E+, bei `deploy-live`
        P+ (A191). Beide Fehlschlagwege gehen hier durch."""
        self._lauf_aendern(lauf)
        # 04 §5: Jeder Lauf im Endzustand erzeugt einen Kommentar, außer `chat:nachricht`. Hatte
        # er im Ergebnis schon einen, wird dieser geändert (`_outbox`, R7; A290).
        if lauf.schritt != "chat:nachricht":
            kommentar_zeile = OutboxEintrag(
                "kommentar_anlegen", f"kommentar:{lauf.id}:fehlgeschlagen", {"lauf": lauf.id}
            )
            self._outbox(lauf.aufgabe_id, kommentar_zeile)
        rolle = Rolle.LEITUNG if grundkennung(lauf.schritt) == "deploy-live" else Rolle.ENTWICKLER
        meldung = Benachrichtigung(
            "lauf_fehlgeschlagen", rolle, lauf.fehler, lauf.ausgeloest_von or ""
        )
        self.s.benachrichtigung_anlegen(lauf.aufgabe_id, meldung)

    def zweig_vorbereitet(self, aufgabe_id: int, basis_commit: str) -> None:
        a = self.s.aufgabe_sperren(aufgabe_id)
        if a.zustand in (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN):
            return  # beendet: ohne Wirkung (03 Z.264, A126); pausiert setzt das Feld weiter
        if not a.basis_commit and basis_commit:
            self._anwenden(a.id, Wirkung(felder={"basis_commit": basis_commit}))
            self._hinweis(a.id, "zweig_vorbereitet", "programm")

    def worker_abbruch(self, aufgabe_id: int, jetzt: datetime) -> tuple[int, ...]:
        """03 Z.248, Wiederanlauf: überfällige Läufe (`ueberfaellige_laeufe`) der Aufgabe werden
        `fehlgeschlagen` mit „Worker-Abbruch“; mit übrigen Wiederholungen folgt sofort ein neuer
        Lauf (`lauf_wiederholen`). Gibt die abgebrochenen Läufe zurück."""
        a = self.s.aufgabe_sperren(aufgabe_id)

        def zeitlimit(kennung: str) -> int:
            d = self.definition(kennung)
            return d.lauf.zeitlimit_s if d is not None else 0

        if a.zustand is not AufgabeZustand.AKTIV:
            return ()  # Pause und Abbruch beenden ihre Läufe selbst
        tot = ueberfaellige_laeufe(self.s.laeufe(a.id), jetzt, zeitlimit)
        abgebrochen: list[int] = []
        for lauf in tot:
            try:
                self.lauf_fehlgeschlagen(a.id, lauf.id, WORKER_ABBRUCH, beendet_am=jetzt)
            except Abgelehnt:
                continue  # inzwischen anders beendet; die übrigen Läufe gehen weiter
            abgebrochen.append(lauf.id)
            try:
                self.lauf_wiederholen(a.id, lauf.id)
            except Abgelehnt:
                pass  # erschöpft, nicht der aktuelle Schritt oder nicht der letzte Lauf
        return tuple(abgebrochen)

    def lauf_wiederholen(self, aufgabe_id: int, lauf_id: int) -> None:
        """W3 (06 §6 „Wiederholungen steuert allein `lauf.wiederholungen`“, A537): legt nach
        einem technischen Fehler denselben KI- oder Programmlauf neu an. Das Programm löst aus,
        `ausgeloest_von` bleibt leer (02 Z.170); kenntlich ist die Wiederholung am `grund`
        (`WIEDERHOLUNG`). Gezählt werden die Wiederholungen seit dem letzten Lauf derselben
        Folge (`schritt`, `runde`) mit anderem Grund; ein Neustart durch einen Menschen beginnt
        also neu. Das Modellprofil ist das des gescheiterten Laufs (A582)."""
        a = self._aktiv(aufgabe_id)
        lauf = self._lauf(a.id, lauf_id)
        _verlangen(lauf.zustand is LaufZustand.FEHLGESCHLAGEN, "Der Lauf ist nicht fehlgeschlagen")
        # 03 Z.248: auch ein Programmlauf nach „Worker-Abbruch“ (B5).
        _verlangen(lauf.art in (LaufArt.KI, LaufArt.PROGRAMM), "Nur KI und Programm")
        # R2, 10 §5: Ein Deploy entsteht nur aus `deploy_ausloesen` eines Menschen (oder beim
        # automatischen Lauf auf `int` aus dem Eintritt). Eine Wiederholung durch das Programm
        # wäre ein Deploy ohne auslösenden Menschen; nach einem Fehlschlag löst ein Mensch neu aus.
        _verlangen(
            grundkennung(lauf.schritt) not in _DEPLOY, "Einen Deploy löst nur ein Mensch neu aus"
        )
        _verlangen(grundkennung(lauf.schritt) == a.schritt, "Der Schritt ist nicht aktuell")
        _verlangen(lauf.runde == aktuelle_runde(a, lauf.schritt), "Der Durchgang ist nicht aktuell")
        folge = [
            x for x in self.s.laeufe(a.id) if (x.schritt, x.runde) == (lauf.schritt, lauf.runde)
        ]
        _verlangen(folge[-1].id == lauf.id, "Der Lauf ist nicht der letzte seiner Folge")
        bisher = 0  # die Wiederholungen am Ende der Folge, der gescheiterte Lauf eingeschlossen
        for x in reversed(folge):
            if not x.grund.startswith(WIEDERHOLUNG):
                break
            bisher += 1
        d = self.definition(lauf.schritt)
        hoechstens = d.lauf.wiederholungen if d is not None else 0
        _verlangen(bisher < hoechstens, "Wiederholungen erschöpft")
        grund = f"{WIEDERHOLUNG} ({bisher + 1} von {hoechstens})"
        self._lauf_zu(a.id, NeuerLauf(lauf.schritt, lauf.art, grund), None, lauf.modellprofil)
        self._hinweis(a.id, "lauf_wiederholt", "programm", grund)

    def pr_gemergt(
        self, aufgabe_id: int, merge_commit: str, pr_nr: int | None, *, kopf: str
    ) -> None:
        """`pr_nr`: die Nummer, unter der der PR gelesen wurde; `None` heißt, sie fehlt (A1005).
        A1007 (Leitstand 15.12., Option A): Ein Merge mit fremder oder fehlender Nummer wird
        abgelehnt. Verlustfrei: Der Abgleich liest den PR von `a.pr_nr`, solange `merge_commit`
        leer ist (04 §9 Z.181), ein Merge des eigenen PR wird also wieder beobachtet."""
        _pr_nr_gueltig(pr_nr)
        a = self.s.aufgabe_sperren(aufgabe_id)
        _verlangen(a.zustand is AufgabeZustand.AKTIV and bool(merge_commit), "Nichts zu tun")
        _verlangen(_nummer_gebunden(a, pr_nr), "Das Ereignis gilt einem anderen Pull-Request")
        if not _merge_regulaer(a, kopf):
            # 03 Z.167: ein Merge des PR der Aufgabe an der Anwendung vorbei, auch im Schritt
            # pull-request mit einem anderen oder nicht lesbaren Kopf als `kopf_commit` (A1002).
            self._merge_ohne_pruefung(a, merge_commit)
            return
        lauf = self._pr_lauf(a)
        # Unter A1007 trägt der Lauf schon die Nummer der Aufgabe (`_pr_lauf`); der Merge ändert
        # weder die Ausgabe noch `pr_nr` (A88 (3), VERMERK A1007). A1010 (Codex c4bb641 4): Die
        # gespeicherte Ausgabe muss schemagültig sein, sonst abgelehnt; für `pull-request` bindet
        # keine Programmregel (A200).
        self._ausgabe_pruefen(lauf.schritt, lauf.ausgabe, LaufArt.PROGRAMM, umfeld=None)
        self._wechsel(lauf, LaufZustand.ANGENOMMEN)
        # Das Schema von `pull-request` kennt kein `commit`, also steht der Merge-Commit nicht in
        # der Ausgabe. Nach 03 §5 Z.132 setzt der beobachtete Merge `merge_commit` an der Aufgabe,
        # und die Kette liest ihn von dort (A91).
        self._anwenden(a.id, Wirkung(felder={"merge_commit": merge_commit}))
        self._annehmen_intern(lauf)

    def _merge_ohne_pruefung(self, a: Aufgabe, merge_commit: str) -> None:
        """03 Z.167: `merge_commit` setzen, pausieren, P+ benachrichtigen (A1002)."""
        _verlangen(not a.merge_commit, "Merge schon bekannt")
        meldung = Benachrichtigung(
            "entscheidung_offen", Rolle.LEITUNG, "Merge ohne abgeschlossene Prüfung"
        )
        self._anwenden(
            a.id,
            Wirkung(
                felder={
                    "zustand": AufgabeZustand.PAUSIERT,
                    "pause_grund": PauseGrund.MERGE_OHNE_PRUEFUNG,
                    "merge_commit": merge_commit,
                },
                benachrichtigungen=(meldung,),
            ),
        )
        # Die Pause beendet alle aktiven Läufe der Aufgabe, nach dem Speichern: Ihr Kommentar
        # trägt die Pause (A737). Die offenen des Schritts hat `_anwenden` schon beendet.
        self._abbrechen_laeufe(a.id)
        self._hinweis(a.id, "pausiert", "abgleich", "merge_ohne_pruefung")

    def _pr_lauf(self, a: Aufgabe) -> Lauf:
        """Der jüngste PR-Lauf des aktuellen Durchgangs im `ergebnis` trägt Merge oder Schließung;
        die übrigen beendet danach der Wechsel nach deploy-integration bzw. die Pause ohne
        Rückweg (A727, A731). Ein Ergebnis aus einem früheren Durchgang entscheidet nicht über den
        PR des neuen; wartet dessen Lauf noch, wird das Ereignis abgelehnt, und der Abgleich
        meldet es in der nächsten Runde wieder (A736). A1007: nur ein Lauf mit der Nummer der
        Aufgabe, A1010: streng gelesen wie am Ereigniseingang (`true` ist nicht 1)."""
        offen = [
            x
            for x in self.s.laeufe(a.id)
            if x.schritt == "pull-request"
            and x.zustand is LaufZustand.ERGEBNIS
            and x.runde == aktuelle_runde(a, x.schritt)
            and _nummer_gebunden(a, pr_nr_aus(x.ausgabe.get("pr_nr")))
        ]
        _verlangen(bool(offen), "Kein Pull-Request-Lauf im Ergebnis")
        return offen[-1]

    def pr_geschlossen(self, aufgabe_id: int, pr_nr: int | None) -> None:
        """A1005, A1007: Die Schließung eines anderen PR oder eine ohne Nummer betrifft die Aufgabe
        nicht. Die Ablehnung verliert nichts: Der Abgleich liest in jeder Runde den PR von
        `a.pr_nr`. Die Nummer wird als Erstes geprüft, vor `_aktiv` (A1006)."""
        _pr_nr_gueltig(pr_nr)
        a = self._aktiv(aufgabe_id)
        _verlangen(_nummer_gebunden(a, pr_nr), "Das Ereignis gilt einem anderen Pull-Request")
        _verlangen(a.schritt == "pull-request", "Kein Pull-Request-Schritt")
        lauf = self._wechsel(
            self._pr_lauf(a), LaufZustand.ZURUECKGEWIESEN, "Pull-Request ohne Merge geschlossen"
        )
        self._anwenden(a.id, zurueckweisung(a, lauf, self._stand(a)))

    def pr_kopf_geaendert(self, aufgabe_id: int, neuer_kopf: str, pr_nr: int | None) -> None:
        """A1005: wie `pr_geschlossen`, der Kopf eines anderen PR ändert `kopf_commit` nicht."""
        _pr_nr_gueltig(pr_nr)
        a = self._aktiv(aufgabe_id)
        _verlangen(_nummer_gebunden(a, pr_nr), "Das Ereignis gilt einem anderen Pull-Request")
        _verlangen(a.schritt == "pull-request" and bool(neuer_kopf), "Kein Pull-Request-Schritt")
        _verlangen(neuer_kopf != a.kopf_commit, "Der Kopf ist unverändert")
        # Die offenen PR-Läufe enden beim Wechsel nach pruefungen in `_anwenden`, nach dem
        # Speichern, ihr Kommentar trägt den neuen Kopf (A730, A737).
        neu = replace(a, kopf_commit=neuer_kopf, durchgang=a.durchgang + 1, schritt="pruefungen")
        self._anwenden(
            a.id,
            Wirkung(
                felder={
                    "kopf_commit": neuer_kopf,
                    "durchgang": a.durchgang + 1,
                    "schritt": "pruefungen",
                },
                neue_laeufe=eintritt(neu, self._stand(neu)).neue_laeufe,
            ),
        )
        self._hinweis(a.id, "kopf_geaendert", "abgleich")

    def issue_geschlossen(self, aufgabe_id: int) -> None:
        a = self._aktiv(aufgabe_id)
        self._pausieren(a, PauseGrund.ISSUE_GESCHLOSSEN, "abgleich")

    def issue_anlegen_gescheitert(self, aufgabe_id: int) -> None:
        """04 §6: Scheitert `issue_anlegen` endgültig, wird die Aufgabe pausiert (02 Z.136).
        Erweiterung nach K4, Freigabe des Leitstands am 13.12.2026 (A288)."""
        a = self._aktiv(aufgabe_id)
        self._pausieren(a, PauseGrund.ISSUE_ANLEGEN_GESCHEITERT, "outbox")

    def issue_geoeffnet(self, aufgabe_id: int) -> None:
        """Keine Wirkung, nur Notiz (03 Z.232, A101): Hinweis der Anwendung, nichts sonst."""
        self.s.aufgabe_sperren(aufgabe_id)
        self.s.notiz_anlegen(
            Notiz(aufgabe_id, NotizQuelle.ANWENDUNG, ANWENDUNGSNAME, "Issue wieder geöffnet")
        )


def _traegt_stand(e: OutboxEintrag) -> bool:
    """Ein Kommentar mit `stand` (04 §5 Z.124): Laufkommentar oder Hinweis mit Stand."""
    return e.aktion.startswith("kommentar_") and ("lauf" in e.daten or "stand" in e.daten)


def _merge_regulaer(a: Aufgabe, kopf: str) -> bool:
    """A1002 (03 Z.166/167, Leitstand 15.12.): Regulär ist nur der Merge im Schritt pull-request,
    dessen gemergter Kopf der geprüfte `kopf_commit` ist. Ein leerer Kopf ist nicht lesbar und
    gilt nicht als gleich, auch nicht bei leerem `kopf_commit`. Die Nummer hat `pr_gemergt`
    vorher gebunden (A1007)."""
    return a.schritt == "pull-request" and bool(kopf) and kopf == a.kopf_commit


def pr_nr_aus(wert: object) -> int | None:
    """A1007: Die EINE Lesart einer PR-Nummer. Nur eine echte Ganzzahl ≥ 1 ist eine Nummer (kein
    `bool`, kein Text, keine Kommazahl, keine Liste); alles andere ist `None`, nicht zuordenbar.
    Genutzt vom Ereigniseingang, von der Übergabe und vom Abgleich (Schlüssel, „überholt“)."""
    return wert if type(wert) is int and wert >= 1 else None


def _quelle_gehalten(a: Aufgabe, pr_nr: int) -> bool:
    """A1007: Ein PR-Ergebnis setzt `Aufgabe.pr_nr` nur aus leer, sonst muss es gleich sein."""
    return a.pr_nr is None or pr_nr == a.pr_nr


def _nummer_gebunden(a: Aufgabe, pr_nr: int | None) -> bool:
    """A1005, A1007: Ein PR-Ereignis gehört zur Aufgabe, wenn seine Nummer die der Aufgabe ist.
    Ohne Nummer an der Aufgabe passt keine (der Abgleich liest dann keinen PR)."""
    return a.pr_nr is not None and pr_nr == a.pr_nr


def _pr_nr_gueltig(pr_nr: int | None) -> None:
    """A1006 (Codex 4f19f22 5), A1007: am Ereigniseingang als Erstes, vor jeder Wirkung. Fehlt die
    Nummer, ist das Ereignis nicht zuordenbar (BV-Antwort 1). Ungültig ist, was `pr_nr_aus`
    nicht als Nummer liest (< 1, `bool`, Text, Kommazahl). Forgejo vergibt Nummern je Repo ab 1.
    Dieselbe Lesart gilt in `_pr_lauf` und in `lauf_ergebnis` (A1010): Dort lehnt sie nach dem
    Schema (A1004), das z. B. `8.0` als integer annimmt, auch `8.0` ab (Kalt-Diff-Review H4)."""
    _verlangen(pr_nr is not None, "Das Ereignis trägt keine PR-Nummer")
    _verlangen(pr_nr_aus(pr_nr) is not None, "Ungültige Pull-Request-Nummer")


def _schritt_verlassen(alt: Aufgabe, neu: Aufgabe) -> bool:
    """A730, A731: Die Aufgabe verlässt den Schritt `alt.schritt`, wenn sie in einen anderen
    wechselt oder in eine Pause, aus der nur `fortsetzen_in` herausführt. Dann enden dessen offene
    Läufe (03 Z.28–35, Z.50). Solange der Schritt weiterläuft, bleiben sie: die Unterläufe von
    audit und diff-review (A144, 02 Z.190) und der PR-Lauf, der „im Zustand `ergebnis` [bleibt],
    bis der Abgleich (04) einen Merge oder eine Schließung beobachtet“ (03 Z.165), auch über eine
    gewöhnliche Pause (A732)."""
    if neu.schritt != alt.schritt:
        return True
    return (
        neu.zustand is AufgabeZustand.PAUSIERT
        and alt.zustand is not AufgabeZustand.PAUSIERT
        and neu.pause_grund in _NUR_FORTSETZEN_IN
    )


def _kurz(e: Exception) -> str:
    """Erste Zeile des Fehlers, geschwärzt, höchstens 120 Zeichen; bei `OSError` nur `strerror`
    (kein Pfad). Der Text geht an den Nutzer, darum über die eine Kürzung (A760)."""
    text = (e.strerror if isinstance(e, OSError) else str(e)) or type(e).__name__
    return (kuerzen_geschwaerzt(text, 120).splitlines() or [type(e).__name__])[0]


def _quellfehler(e: Exception) -> Exception:
    """Der Fehler der Projektquelle als das, was der Aufrufer sieht. Immer eine neue Ausnahme.

    A1576: Ist der Spiegel nicht bereit, ist das `SpiegelNichtBereit`, weder `Abgelehnt` noch
    ProjektLadefehler (keine Störungsmeldung): Die Webwege antworten 409, ein Ereignis geht nicht
    verloren. Eine Ablehnung der Quelle selbst
    bleibt, was sie war. Jeder andere Fehler der Quelle bleibt ein Programmfehler und nennt nur
    seine Art (beim ersten Bedarf kommt er unverändert durch, beim erneuten als dieser Fehler)."""
    if isinstance(e, LadeFehler):
        return ProjektLadefehler(str(e))
    if isinstance(e, SpiegelNichtBereit):
        return SpiegelNichtBereit(e.grund)
    if isinstance(e, (git.GitFehler, OSError)):
        return SpiegelNichtBereit(_kurz(e))
    if isinstance(e, Abgelehnt):
        return type(e)(*e.args)
    return RuntimeError(f"Projektquelle fehlgeschlagen: {type(e).__name__}")


def _meldend(f: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(f)
    def innen(self: Dienst, *args: Any, **kw: Any) -> Any:
        oberste = self._tiefe == 0
        try:
            return f(self, *args, **kw)
        except ProjektLadefehler as e:
            if oberste and self._ladefehler is not None:
                try:
                    self._ladefehler(str(e))
                except Exception:
                    logging.getLogger(__name__).exception("Ladefehler nicht gemeldet")
            raise

    return innen


def _in_transaktion(f: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(f)
    def innen(self: Dienst, *args: Any, **kw: Any) -> Any:
        with self.s.ereignis():
            if self._tiefe == 0:  # ein neues Ereignis: noch keine Version erhöht (A182)
                self._beruehrt = set()
                self._etiketten_vorher = {}
                self._stand_gezeigt = {}
            self._tiefe += 1
            try:
                ergebnis = f(self, *args, **kw)
                if self._tiefe == 1:  # Ende des äußersten Ereignisses, noch in der Transaktion
                    self._stand_nachziehen()
                    self._etiketten_nachziehen()
                return ergebnis
            finally:
                self._tiefe -= 1

    return innen


# 03 §9: Jedes öffentliche Ereignis ist eine Transaktion; eine Ablehnung nimmt alles zurück (R9).
_OHNE_TRANSAKTION = frozenset({"definition", "herkunft"})
for _name, _f in list(vars(Dienst).items()):
    if isfunction(_f) and not _name.startswith("_"):
        _aufruf = _f if _name in _OHNE_TRANSAKTION else _in_transaktion(_f)
        setattr(Dienst, _name, _meldend(_aufruf))


def _umg(x: Lauf) -> str:
    return {"deploy-integration": "int", "deploy-live": "live"}.get(grundkennung(x.schritt), "")


# --- Arbeitsplatz eines Laufs (07 §1, 08 §11; Bedürfnisse von B5a, A277 bis A279) -------------
# Modulfunktionen, keine Methoden: der Dienst rahmt jede öffentliche Methode in ein Ereignis
# (Transaktion), ein Arbeitsplatz lebt aber für die Dauer eines Laufs außerhalb davon.

_KENNUNG_DOCKER = re.compile(r"[a-z0-9][a-z0-9_.-]*")


@dataclass(frozen=True)
class Umsetzungseingabe:
    """Was ein Unterlauf `umsetzung:<n>` braucht (`Dienst.rohdaten_umsetzung`)."""

    rohdaten: Mapping[str, str]
    planschritt: Mapping[str, Any]
    start: str  # der Commit, auf dem der Unterlauf beginnt


@dataclass(frozen=True)
class Arbeitsplatzwahl:
    """Was eine Fabrik zum Öffnen eines Arbeitsplatzes braucht (an-k4 Einträge 2 und 3).
    Sitzung und Git-Zugang (ssh.py, git.py) bindet der Aufrufer in die Fabrik, der Kern sieht
    sie nicht. Den Containernamen bildet der Kern, die Fabrik übernimmt ihn unverändert (A707):
    für einen Lauf `container_name` mit seiner Nummer, für die Prüfung von Hand
    `handcontainer_name` mit `lauf_nummer` 0 (A706)."""

    arbeitsort: str  # `sandbox` oder `dev_ssh` (02 Projekt.arbeitsort)
    projekt_kennung: str  # für Container- und Abbildnamen, `container_kennung`
    aufgabe_id: int
    lauf_nummer: int  # 0 bei der Prüfung von Hand (kein Lauf)
    befehle: Mapping[str, str]  # Name → Befehlszeile aus `[befehle]` des Hauptzweigs
    sandbox: SandboxWerte  # `[sandbox]` samt Vorgaben (05 §9)
    erlaubte_befehle: tuple[str, ...]  # `Umgebung.erlaubte_befehle` von `dev`, leer = alle
    container: str  # Name des Containers bzw. des Arbeitsplatzes (07 §4)


ArbeitsplatzFabrik = Callable[[Arbeitsplatzwahl], Arbeitsplatz]


def container_kennung(projekt_kurz: str) -> str:
    """Kennung des Projekts in Container- und Abbildnamen (an-k4 Eintrag 3): `Projekt.kurz`
    (02: `[a-z0-9-]{2,30}`), für beide Namen gleich. Docker verlangt `[a-z0-9][a-z0-9_.-]*`;
    ein `kurz`, das damit nicht beginnt, wird abgelehnt statt still umgeschrieben (A278)."""
    _verlangen(
        _KENNUNG_DOCKER.fullmatch(projekt_kurz) is not None,
        f"Projektkennung {projekt_kurz!r} taugt nicht für Container-Namen",
    )
    return projekt_kurz


def arbeitsplatz_oeffnen(
    fabriken: Mapping[str, ArbeitsplatzFabrik],
    *,
    arbeitsort: str,
    a: Aufgabe,
    lauf: Lauf,
    projektdatei: Projektdatei,
    erlaubte_befehle: Sequence[str],
) -> Arbeitsplatz:
    """Wählt die Umsetzung nach `Projekt.arbeitsort` (07 §1, an-k4 Eintrag 2) und öffnet den
    Arbeitsplatz des Laufs über die injizierte Fabrik. B5b liefert die Fabriken für `sandbox`
    (`abbild_vorbereiten`, `SandboxArbeitsplatz`) und `dev_ssh` (`SshArbeitsplatz`) (A277).
    `erlaubte_befehle` hat keine Vorgabe: leer hieße bei `dev_ssh` „alle“ (Befund 7 K8c)."""
    _verlangen(lauf.nummer >= 1, "Der Lauf hat noch keine Nummer")
    return _platz_oeffnen(
        fabriken,
        arbeitsort=arbeitsort,
        a=a,
        lauf_nummer=lauf.nummer,
        container=lambda kennung: container_name(kennung, a.id, lauf.nummer),
        projektdatei=projektdatei,
        erlaubte_befehle=erlaubte_befehle,
    )


def _platz_oeffnen(
    fabriken: Mapping[str, ArbeitsplatzFabrik],
    *,
    arbeitsort: str,
    a: Aufgabe,
    lauf_nummer: int,
    container: Callable[[str], str],
    projektdatei: Projektdatei,
    erlaubte_befehle: Sequence[str],
) -> Arbeitsplatz:
    """`container` bildet den Namen aus der geprüften Projektkennung (`container_kennung`)."""
    fabrik = fabriken.get(arbeitsort)
    _verlangen(fabrik is not None, f"Kein Arbeitsplatz für Arbeitsort {arbeitsort!r}")
    assert fabrik is not None
    _verlangen(arbeitsort != "sandbox" or bool(projektdatei.sandbox.abbild), "Kein Abbild")
    kennung = container_kennung(a.projekt)
    return fabrik(
        Arbeitsplatzwahl(
            arbeitsort=arbeitsort,
            projekt_kennung=kennung,
            aufgabe_id=a.id,
            lauf_nummer=lauf_nummer,
            befehle=dict(projektdatei.befehle),
            sandbox=projektdatei.sandbox,
            erlaubte_befehle=tuple(erlaubte_befehle) if arbeitsort == "dev_ssh" else (),
            container=container(kennung),
        )
    )


def handpruefung_platz(
    fabriken: Mapping[str, ArbeitsplatzFabrik],
    *,
    arbeitsort: str,
    a: Aufgabe,
    projektdatei: Projektdatei,
    erlaubte_befehle: Sequence[str],
) -> Callable[[], Arbeitsplatz] | None:
    """Das Öffnen des Arbeitsplatzes für `handumsetzung_pruefen` (F1, A700, A704): `None` GENAU
    dann, wenn gar keine Fabrik konfiguriert ist (B3, 00 Z.72: Beweise erst ab B5). Sonst öffnet
    die Rückgabe den Arbeitsplatz mit `lauf_nummer` 0 und je Aufruf einem neuen Namen aus
    `handcontainer_name` (A706, A720): Die Prüfung hat keinen Lauf, und zwei gleichzeitige
    Prüfungen in der Sandbox dürfen sich keinen Container teilen (bei `dev_ssh` teilen sie das
    Verzeichnis je Aufgabe, 07 Z.117; der CAS aus A702 hält das sicher). Fehlt nur die Fabrik
    dieses Arbeitsorts, lehnt das Öffnen ab („Kein Arbeitsplatz“), statt still ohne Beweise zu
    prüfen (Befund 1, K8b)."""
    if not fabriken:
        return None
    befehle = tuple(erlaubte_befehle)

    def oeffnen() -> Arbeitsplatz:
        return _platz_oeffnen(
            fabriken,
            arbeitsort=arbeitsort,
            a=a,
            lauf_nummer=0,
            container=lambda kennung: handcontainer_name(kennung, a.id),
            projektdatei=projektdatei,
            erlaubte_befehle=befehle,
        )

    return oeffnen


def pruefbefehle_ausfuehren(
    platz: Arbeitsplatz,
    projektdatei: Projektdatei,
    restzeit_s: Callable[[], int] | None = None,
) -> dict[str, Befehlsergebnis]:
    """Schritt 9 (08 §2, an-k4 Eintrag 4): führt die Befehle aus `[pruefungen]` (`sperrend`,
    dann `zusatz`) auf dem Arbeitsplatz aus, mit `zeitlimit_befehl_s`. Ein leerer Befehl läuft
    nicht und fehlt im Ergebnis; `pruefungen.befehle` wertet ihn als bestanden (08 Z.33)."""
    ergebnisse: dict[str, Befehlsergebnis] = {}
    for name in (*projektdatei.sperrend, *projektdatei.zusatz):
        if name in ergebnisse or not projektdatei.befehle.get(name, "").strip():
            continue
        grenze = projektdatei.sandbox.zeitlimit_befehl_s
        if restzeit_s is not None:  # B5: nie über das Zeitlimit des Laufs hinaus (03 Z.248)
            grenze = max(1, min(grenze, restzeit_s()))
        ergebnisse[name] = platz.ausfuehren(name, [], grenze)
    return ergebnisse


def pruefeingabe_aus(
    platz: Arbeitsplatz,
    projektdatei: Projektdatei,
    *,
    plan: tuple[Planschritt, ...],
    aufgabentext: str,
    diff: str,
    dateien: tuple[Dateiaenderung, ...],
    commit_nachrichten: tuple[str, ...],
    befehlsergebnisse: Mapping[str, Befehlsergebnis],
    sperrliste_pfade: tuple[str, ...] = (),
    bekannt: Sequence[str] = (),
) -> Pruefeingabe:
    """Die Eingabe von Schritt 9 mit `suche` und `lesen` über den Arbeitsplatz (A51, 08 §11,
    an-k4 Eintrag 4). `sperrliste_pfade` kommt zu `[sperrliste].pfade` des Projekts hinzu."""

    def lesen(pfad: str) -> str | None:
        try:
            return platz.lesen(pfad).decode("utf-8", errors="replace")
        except (ArbeitsplatzFehler, PfadAusserhalb, OSError):
            return None  # A279: fehlende oder unlesbare Datei heißt „nicht vorhanden“

    return Pruefeingabe(
        plan=plan,
        aufgabentext=aufgabentext,
        diff=diff,
        dateien=dateien,
        commit_nachrichten=commit_nachrichten,
        befehlsergebnisse=befehlsergebnisse,
        sperrend=projektdatei.sperrend,
        zusatz=projektdatei.zusatz,
        sperrliste_pfade=(*projektdatei.sperrpfade, *sperrliste_pfade),
        suche=lambda muster: platz.suchen(muster, "."),
        lesen=lesen,
        bekannt=tuple(bekannt),
    )


def pruefplan(a: Aufgabe) -> tuple[Planschritt, ...]:
    """Art und Dateien der Planschritte für Schritt 9 (`plan_abdeckung`), mit der Nacharbeit."""
    schritte = (*((a.plan or {}).get("schritte", ())), *a.nacharbeit)
    return tuple(
        Planschritt(str(s.get("art", "")), tuple(str(d) for d in s.get("dateien") or ()))
        for s in schritte
    )


ARM2 = "diff-review:2"
ARM2_TEMPERATUR = 0.4


def arm2(profil: str, modelle: Mapping[str, str]) -> tuple[str, float | None]:
    """05 §10.11: Arm 2 nimmt `schreiber`, wenn dessen Modell ein anderes ist als das des
    Profils der Definition (`pruefer`), sonst dieses Profil mit Temperatur 0.4. Zurück kommen
    Profil und die Temperatur, die die der Definition ersetzt (`None`: keine)."""
    eigen, schreiber = modelle.get(profil), modelle.get("schreiber")
    if schreiber and schreiber != eigen:
        return "schreiber", None
    return profil, ARM2_TEMPERATUR


def arm2_temperatur(lauf_profil: str, profil: str, modelle: Mapping[str, str]) -> float | None:
    """R6 beim Lauf: Arm 2 mit dem Profil `lauf_profil` bekommt die Temperatur 0.4, wenn sein
    Modell dasselbe ist wie das des Profils der Definition (auch wenn sich ein Modell seit dem
    Anlegen geändert hat); sonst gilt die Temperatur der Definition (`None`)."""
    return ARM2_TEMPERATUR if modelle.get(lauf_profil) == modelle.get(profil) else None


def _aus_pruefung(lauf: Lauf | None, schluessel: str, vorgabe: Any) -> Any:
    """Ein Feld der `pruefungen`-Ausgabe, das ältere Läufe (vor B6) nicht tragen; `null` und
    fehlend heißen: die Vorgabe gilt."""
    if lauf is None or lauf.art is LaufArt.UEBERSPRUNGEN:
        return vorgabe
    wert = lauf.ausgabe.get(schluessel)
    return vorgabe if wert is None else wert


def pruefausgabe(
    commit: str,
    bericht: Pruefbericht,
    *,
    bekannt: Iterable[str] = (),
    tatsachen: DiffTatsachen | None = None,
) -> dict[str, Any]:
    """Die Ausgabe von `pruefungen` (schritte/pruefungen/schema.json) aus dem Bericht. Ausgaben
    und Treffertexte noch einmal geschwärzt, mit den bekannten Geheimnissen des Projekts. B6:
    dazu die Tatsachen des Diffs (08 §9), ohne sie `null`."""
    geheim = tuple(bekannt)

    def g(text: str) -> str:  # erst NUL weg, dann schwärzen
        return schwaerzen(text.replace("\x00", ""), bekannt=geheim)

    return {
        **_pruefausgabe_kern(commit, bericht, g),
        "diff_zeilen": tatsachen.diff_zeilen if tatsachen else None,
        "db_bezug": tatsachen.db_bezug if tatsachen else None,
    }


def _pruefausgabe_kern(
    commit: str, bericht: Pruefbericht, g: Callable[[str], str]
) -> dict[str, Any]:
    return {
        "commit": commit,
        "pruefungen": [
            {
                "name": p.name,
                "art": p.art,
                "sperrend": p.sperrend,
                "bestanden": p.bestanden,
                "exit_code": p.exit_code,
                "ausgabe": g(p.ausgabe),
                "treffer": [
                    {"datei": t.datei, "zeile": t.zeile, "text": g(t.text), "regel": t.regel}
                    for t in p.treffer
                ],
            }
            for p in bericht.pruefungen
        ],
        "sperrliste": list(bericht.sperrliste),
        "bestanden": bericht.bestanden,
    }


# --- Umsetzung von Hand (05 §10.8 Z.413; K7, A293–A296) -------------------------------------
# Wie `deploy.tatsachen_ermitteln` (A291): die Prüfung am Spiegel und die Beweise im Arbeitsplatz
# laufen außerhalb der Transaktion (A431); `handergebnis` verlangt danach nur den Beleg.

_COMMIT_KENNUNG = re.compile(r"[0-9a-f]{7,40}")
# Was Fabrik und Arbeitsplatz beim Öffnen, Aufbauen und Ausführen werfen (arbeitsplatz.py,
# ssh.py; ValueError aus den Namensprüfungen): jedes wird `Abgelehnt` (A704).
_PLATZFEHLER = (
    BefehlNichtErlaubt,
    ArbeitsplatzFehler,
    PfadAusserhalb,
    SshFehler,
    OSError,
    ValueError,
)
_BEWEIS_ENDE = 2000  # Zeichen vom Ende der Ausgabe je Beweis


@dataclass(frozen=True, eq=False)
class Handcommit:
    """Beleg von `handumsetzung_pruefen` (A293). Gebunden an Aufgabe, deren Version, Zweig und
    Commit. Er gilt nur, wenn genau diese Funktion ihn in diesem Prozess ausgestellt hat: einen
    selbst gebauten oder mit `replace` veränderten Beleg lehnt `handergebnis` ab (`eq=False`,
    die Schlüssel von `_AUSGESTELLT` gehen nach Identität). Das Register hält zu jedem Beleg
    seinen Inhalt beim Ausstellen; ein nachträglich umgeschriebener gilt nicht mehr (A710)."""

    aufgabe_id: int
    version: int
    zweig: str
    genannt: str  # der Commit, wie im Formular
    commit: str  # volle Kennung
    geaenderte_dateien: tuple[str, ...]
    beweis_ausgabe: str
    beweise: str  # BEWEISE_AUSGEFUEHRT oder BEWEISE_BAUSTUFE (F1, A700)


# F1 (A700): ohne Arbeitsplatz-Fabrik laufen keine Beweise. Das gilt im web-Prozess immer: er
# öffnet keinen Arbeitsplatz und entschlüsselt keinen SSH-Schlüssel (01 Z.180, A1682); die
# sperrenden Befehle prüft danach Schritt 9 im Worker. Der Beleg und der Lauf sagen das sichtbar.
BEWEISE_AUSGEFUEHRT = "ausgeführt"
BEWEISE_BAUSTUFE = "nicht im Arbeitsplatz ausgeführt (Schritt 9 prüft im Worker)"
VERMERK_BAUSTUFE = (
    "Beweise der Planschritte nicht im Arbeitsplatz geprüft; Schritt 9 prüft im Worker"
)

_AUSGESTELLT: "weakref.WeakKeyDictionary[Handcommit, tuple[object, ...]]" = (
    weakref.WeakKeyDictionary()
)


def _inhalt(beleg: Handcommit) -> tuple[object, ...]:
    return dataclasses.astuple(beleg)


def _ausstellen(beleg: Handcommit) -> Handcommit:
    """Trägt den Beleg mit seinem Inhalt ins Register ein (3.1, A710)."""
    _AUSGESTELLT[beleg] = _inhalt(beleg)
    return beleg


def offene_planschritte(a: Aufgabe, laeufe: Sequence[Lauf]) -> tuple[Mapping[str, Any], ...]:
    """Die Planschritte, die ein Lauf `umsetzung:hand` abdeckt (05 §10.8 Z.413, 03 Z.85): in der
    Nacharbeit deren Schritte, sonst die des Plans, ohne die mit angenommenem Unterlauf
    `umsetzung:<n>` bzw. `umsetzung:n<n>` im aktuellen Durchgang."""
    if a.nacharbeit:
        vorsilbe, schritte = "n", tuple(a.nacharbeit)
    else:
        vorsilbe, schritte = "", tuple((a.plan or {}).get("schritte", ()))
    runde = aktuelle_runde(a, "umsetzung")
    fertig = {x.schritt for x in laeufe if x.zustand is LaufZustand.ANGENOMMEN and x.runde == runde}
    return tuple(s for n, s in enumerate(schritte, 1) if f"umsetzung:{vorsilbe}{n}" not in fertig)


def _bisheriger_kopf(a: Aufgabe, laeufe: Sequence[Lauf]) -> str:
    """Wovon die Handarbeit abstammen muss: der Commit des zuletzt angenommenen Unterlaufs
    `umsetzung` dieses Durchgangs, sonst `kopf_commit`, sonst `basis_commit` (Plan-Review K7 F1:
    erst der letzte Unterlauf setzt `kopf_commit`, kette.py `_umsetzung_weiter`)."""
    runde = aktuelle_runde(a, "umsetzung")
    commits = [
        x.ausgabe.get("commit")
        for x in laeufe
        if grundkennung(x.schritt) == "umsetzung"
        and x.zustand is LaufZustand.ANGENOMMEN
        and x.runde == runde
    ]
    gueltig = [c for c in commits if isinstance(c, str) and c]
    return gueltig[-1] if gueltig else (a.kopf_commit or a.basis_commit)


def _beweise(platz: Arbeitsplatz, schritte: Sequence[Mapping[str, Any]], zeitlimit_s: int) -> str:
    """Die Beweise der abgedeckten Schritte (05 §10.8 Z.413); gleiche Befehle laufen einmal.
    Ein Nachstelltest (`erwartet = rot`) läuft nicht: die Hand liefert nur den Endstand, den der
    letzte Schritt mit demselben Befehl und `gruen` prüft (05 §10.8, ABWEICHUNG A295)."""
    teile: list[str] = []
    gelaufen: set[tuple[str, tuple[str, ...]]] = set()
    for n, s in enumerate(schritte, 1):
        b = s.get("beweis")
        if not isinstance(b, Mapping) or b.get("erwartet") != "gruen":
            continue
        befehl, argumente = str(b["befehl"]), tuple(str(x) for x in b.get("argumente", ()))
        if (befehl, argumente) in gelaufen:
            continue
        gelaufen.add((befehl, argumente))
        kommando = " ".join((befehl, *argumente))
        erg = platz.ausfuehren(befehl, list(argumente), zeitlimit_s)
        ende = kuerzen_geschwaerzt(erg.ausgabe, _BEWEIS_ENDE, ende=True)  # A299, A760
        nr = s.get("nr", n)
        if erg.exit_code != 0 or erg.zeitlimit_erreicht:
            grund = "Zeitlimit erreicht" if erg.zeitlimit_erreicht else f"Exit {erg.exit_code}"
            raise Abgelehnt(
                f"Beweis von Schritt {nr} nicht bestanden: `{kommando}`, {grund}\n{ende}"
            )
        teile.append(f"Schritt {nr}: `{kommando}`, Exit 0\n{ende}")
    return "\n\n".join(teile)


def _git_pruefen(a: Aufgabe, vorher: str, commit: str, zugang: git.GitZugang) -> str:
    """Zweig und Abstammung am Spiegel, bevor etwas geschrieben wird (Plan-Review K7 S1).
    Gibt die volle Kennung zurück. Erwartet einen frisch abgerufenen Spiegel."""
    voll = git.commit_aufloesen(zugang, commit)
    if voll is None:
        raise Abgelehnt(f"Den Commit {commit} gibt es nicht")
    fern = git.commit_aufloesen(zugang, f"refs/remotes/origin/{a.zweig}")
    if fern is None:
        raise Abgelehnt(f"Den Aufgabenzweig {a.zweig} gibt es in Forgejo nicht")
    _verlangen(
        git.ist_vorfahre(zugang, voll, fern),
        f"Der Commit {commit} liegt nicht auf dem Aufgabenzweig {a.zweig}",
    )
    _verlangen(
        git.ist_vorfahre(zugang, vorher, voll) and git.ist_vorfahre(zugang, vorher, fern),
        f"Der Commit {commit} stammt nicht vom bisherigen Kopf {vorher[:12]} ab",
    )
    # Zuletzt (A702): Kopf und Arbeitszweig sollen nicht auseinanderlaufen.
    _verlangen(
        voll == fern, f"Der Commit {commit} ist nicht die Spitze des Aufgabenzweigs {a.zweig}"
    )
    return voll


def _abbauen(platz: Arbeitsplatz) -> None:
    """3.2 (A711): Ein Fehler beim Abbauen überdeckt weder die Ablehnung noch den Beleg. Er wird
    nur protokolliert, geschwärzt und ohne Traceback (Plan-Review K8d R4, A719). Bewusst jede
    Ausnahme: Der Abbau ist Aufräumen, sein Scheitern ändert nichts an der Prüfung. Einen liegen
    gebliebenen Container räumt künftig der Aufräumjob (OFFEN, A706)."""
    try:
        platz.abbauen()
    except Exception as e:
        try:  # auch ein Text, der sich nicht bilden lässt, überdeckt nichts (Review K8d C4)
            text = schwaerzen(f"{type(e).__name__}: {e}")
        except Exception:
            text = type(e).__name__
        logging.getLogger(__name__).error("Arbeitsplatz nicht abgebaut: %s", text)


def handumsetzung_pruefen(
    d: Dienst,
    a: Aufgabe,
    laeufe: Sequence[Lauf],
    commit: str,
    *,
    zugang: git.GitZugang,
    arbeitsort: str,
    projektdatei: Projektdatei,
    erlaubte_befehle: Sequence[str],
    zeitlimit_s: int,
) -> Handcommit:
    """Prüft eine Umsetzung von Hand und stellt den Beleg für `handergebnis` aus (05 §10.8
    Z.413, A293). Außerhalb jeder Transaktion (A431). Aufrufer (W5):
    1. `git.spiegel_aktualisieren` mit den Ratenmarken (07 §2), dann diese Funktion mit dem
       Dienst, der frisch gelesenen Aufgabe und ihren Läufen, `zugang`, `Projekt.arbeitsort`,
       der Projektdatei des Hauptzweigs, `Umgebung.erlaubte_befehle` von `dev` und `zeitlimit_s`
       aus `[sandbox]`. Die Arbeitsplatz-Fabriken kommen allein aus dem Dienst (A704): Hat er
       keine (B3), entfallen nur die Beweise, der Beleg trägt `BEWEISE_BAUSTUFE`, der Lauf
       `VERMERK_BAUSTUFE` (00 Z.72, F1, A700). Hat er eine, gibt es keinen Beleg ohne Beweise.
    2. Im SELBEN Prozess `d.handergebnis(..., kennung="umsetzung:hand", handcommit=beleg)`.
       Hat sich die Aufgabe inzwischen geändert, lehnt er ab: neu prüfen.
    Jede Ablehnung ist `Abgelehnt` mit einem Grund für das Feld „Commit“. Abgelehnt wird:
    - wenn kein Zweig vorbereitet ist,
    - wenn ein Lauf aktiv ist,
    - wenn keine Commit-Kennung (7–40 Kleinbuchstaben-Hex) genannt ist,
    - wenn es den Commit nicht gibt,
    - wenn er nicht auf dem Zweig liegt,
    - wenn er nicht vom bisherigen Kopf abstammt,
    - wenn er nicht die Spitze des Aufgabenzweigs ist,
    - wenn der Dienst Fabriken hat, aber keine für den Arbeitsort, oder der Platz nicht aufgeht,
    - wenn ein Beweis nicht besteht,
    - wenn sich der Aufgabenzweig im Spiegel oder der Arbeitszweig inzwischen bewegt hat.
    Der Arbeitszweig bewegt sich erst nach grünen Beweisen, per CAS auf den geprüften Commit
    (A702). Ein roter Beweis lässt ihn stehen."""
    _verlangen(a.schritt == "umsetzung", "Die Aufgabe steht nicht in der Umsetzung")
    _verlangen(bool(a.zweig and a.basis_commit), "Der Aufgabenzweig ist noch nicht vorbereitet")
    _verlangen(not any(x.zustand in AKTIV for x in laeufe), "Es läuft schon ein Lauf")
    _verlangen(
        _COMMIT_KENNUNG.fullmatch(commit) is not None, f"{commit!r} ist keine Commit-Kennung"
    )
    vorher = _bisheriger_kopf(a, laeufe)
    oeffnen = handpruefung_platz(
        d._fabriken,
        arbeitsort=arbeitsort,
        a=a,
        projektdatei=projektdatei,
        erlaubte_befehle=erlaubte_befehle,
    )
    try:
        lokal = git.commit_aufloesen(zugang, f"refs/heads/{a.zweig}")
        voll = _git_pruefen(a, vorher, commit, zugang)
        dateien = tuple(pfad for _, pfad in git.geaenderte_dateien(zugang, vorher, voll))
    except (git.GitFehler, ValueError) as e:
        raise Abgelehnt(f"Der Aufgabenzweig ließ sich nicht prüfen: {e}") from e
    if oeffnen is None:  # der einzige Weg ohne Beweise: keine Fabrik konfiguriert (A704)
        ausgabe, beweise = VERMERK_BAUSTUFE, BEWEISE_BAUSTUFE
    else:
        try:  # Das Bündel braucht nur der Arbeitsplatz; es trägt genau `voll` (A702).
            name, buendel = git.stand_buendel(zugang, a.zweig, voll)
        except (git.GitFehler, ValueError) as e:
            raise Abgelehnt(f"Der Aufgabenzweig ließ sich nicht prüfen: {e}") from e
        platz: Arbeitsplatz | None = None
        try:
            platz = oeffnen()
            platz.aufbauen(buendel, name, voll)
            ausgabe = _beweise(platz, offene_planschritte(a, laeufe), zeitlimit_s)
        except _PLATZFEHLER as e:
            raise Abgelehnt(f"Die Beweise ließen sich nicht ausführen: {e}") from e
        finally:
            if platz is not None:  # nur einen geöffneten Platz abbauen (Befund 4)
                _abbauen(platz)
        beweise = BEWEISE_AUSGEFUEHRT
    # Erst jetzt schreiben (A702): Der Spiegel steht noch auf dem geprüften Stand, und der
    # Arbeitszweig bewegt sich nur per CAS. Ein roter Beweis hat oben schon abgelehnt.
    try:
        jetzt = git.commit_aufloesen(zugang, f"refs/remotes/origin/{a.zweig}")
        _verlangen(
            jetzt == voll, "Der Aufgabenzweig hat sich inzwischen geändert, bitte neu prüfen"
        )
        _verlangen(
            git.zweig_setzen(zugang, a.zweig, voll, lokal),
            "Der Arbeitszweig hat sich während der Prüfung geändert, bitte neu prüfen",
        )
    except (git.GitFehler, ValueError) as e:
        raise Abgelehnt(f"Der Aufgabenzweig ließ sich nicht prüfen: {e}") from e
    return _ausstellen(
        Handcommit(a.id, a.version, a.zweig, commit, voll, dateien, ausgabe, beweise)
    )


def _handcommit_einsetzen(
    a: Aufgabe,
    kennung: str,
    ausgabe: Mapping[str, Any],
    beleg: Handcommit | None,
    mit_fabrik: bool,
) -> Mapping[str, Any]:
    """In der Transaktion von `handergebnis` (A293, Auflage des Leitstands): Eine Umsetzung von
    Hand gilt nur mit einem ausgestellten Beleg derselben Aufgabe, unveränderten Version, desselben
    Zweigs und Commits. Hat der Dienst eine Arbeitsplatz-Fabrik (`mit_fabrik`), gilt kein Beleg
    ohne Beweise (A704). Das Programm trägt dann `commit`, `geaenderte_dateien` und
    `beweis_ausgabe` ein (05 §10.8)."""
    if grundkennung(kennung) != "umsetzung":
        _verlangen(beleg is None, "Ein Handcommit gehört nur zu umsetzung:hand")
        return ausgabe
    _verlangen(kennung == "umsetzung:hand", "Von Hand gilt umsetzung:hand")
    if beleg is None:
        raise Abgelehnt("Der Commit ist nicht gegen den Aufgabenzweig geprüft")
    _verlangen(
        isinstance(beleg, Handcommit) and _AUSGESTELLT.get(beleg) == _inhalt(beleg),
        "Der Beleg stammt nicht aus handumsetzung_pruefen",
    )
    _verlangen(
        not (mit_fabrik and beleg.beweise == BEWEISE_BAUSTUFE),
        "Mit Arbeitsplatz gilt kein Beleg ohne Beweise",
    )
    _verlangen(
        (beleg.aufgabe_id, beleg.version, beleg.zweig) == (a.id, a.version, a.zweig),
        "Der Stand hat sich geändert, bitte neu laden",
    )
    _verlangen(
        ausgabe.get("commit") in (beleg.genannt, beleg.commit),
        "Der geprüfte Commit ist ein anderer",
    )
    return {
        **ausgabe,
        "commit": beleg.commit,
        "geaenderte_dateien": list(beleg.geaenderte_dateien),
        "beweis_ausgabe": beleg.beweis_ausgabe,
    }
