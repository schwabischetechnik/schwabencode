"""Eigenschaftstests R1–R12 (03 §10): zufällige Ereignisfolgen gegen `Dienst` mit Speicher im
Arbeitsspeicher. Nach jedem Ereignis, ob zugelassen oder abgelehnt, gilt die Regel des Falls.

Die Fälle sind die Zeilen der Tabelle in 03 §10 (`z01-R1` bis `z12-R12`), gelesen aus der
Spezifikation. Eine Regel, für die es hier keine Prüfung gibt, lässt ihren Fall mit `KeyError`
scheitern."""

import atexit
import copy
import json
import os
import random
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from schwabencode_kern.ausfuehrer import Modellprofil, ausfuehren, eingabe_json
from schwabencode_kern.befund import Wahl
from schwabencode_kern.definition import Definition, laden
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import AKTIV as KETTE_AKTIV
from schwabencode_kern.kette import (
    MAX_PRUEF_RUNDE,
    NIE_UEBERSPRINGEN,
    Aufgabe,
    Lauf,
    OutboxEintrag,
    aktuelle_runde,
    erwartet,
    klassen_max,
    wirkung,
)
from schwabencode_kern.kette import Stand as KetteStand
from schwabencode_kern.llm import Antwort, Nachricht
from schwabencode_kern.zustand import (
    SCHRITT_NACH_KENNUNG,
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    Rolle,
    grundkennung,
)
from tests.hilfen.ausgabe import voll
from tests.hilfen.ausgabe_wirkung import ABSICHTEN, SPERR_KATEGORIEN, fuer_schritt
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.chat import chat_antwort
from tests.hilfen.commit import mit_commit
from tests.hilfen.ki_wege import ki_wege_aus_katalog
from tests.hilfen.spec_tabelle import Zeile, faelle
from tests.hilfen.speicher import NUTZER, MemHauptzweig, MemSpeicher
from tests.hilfen.uhr import BEGINN, FestUhr, SammelMelder


class _StrengeWege(frozenset[str]):
    """Fragt der Dienst nach einer Kennung außerhalb der Schranken, ist die Schranke falsch
    abgeleitet (Kalt-Review K10 Commit 1, Befund 1): Dann scheitert der Test, statt still einen
    anderen Pfad zu prüfen."""

    def __contains__(self, kennung: object) -> bool:
        assert super().__contains__(kennung), f"KI-Weg außerhalb der Schranken: {kennung}"
        return True


# K10 (A800): Die KI-Wege aus dem 03-Katalog. Die Schein-Pläne (planentwurf, plankorrektur,
# Fixpläne aus f-validieren) haben zwei Schritte. Nacharbeit aus Befunden ≤ belegt + offen
# (3 + 3): an der Rundengrenze macht `befund_entscheiden(beheben)` offene Fälle belegt, und
# `rundengrenze_entscheiden("ki")` übernimmt alle; aus Prüfungen ≤ 2.
KI_WEGE = _StrengeWege(ki_wege_aus_katalog(planschritte=2, nacharbeit=6))

# Zählung für die Belege (A4n-1): nur mit der Umgebungsvariablen SC_BELEG_ZAEHLUNG, sonst tut sie
# nichts. Sie gibt am Ende des Prozesses aus, wie oft jede Treiber-Aktion lief und wie viele
# verschiedene Läufe R11 mit einem echten Paket geprüft hat.
ZAEHLUNG = bool(os.environ.get("SC_BELEG_ZAEHLUNG"))
_AKTIONEN: Counter[str] = Counter()
_R11_PAKETE: Counter[str] = Counter()


def _zaehlung_ausgeben() -> None:
    print("ZAEHLUNG R11 mit echtem Paket:", dict(_R11_PAKETE), file=sys.stderr)
    print("ZAEHLUNG je Treiber-Aktion:", dict(sorted(_AKTIONEN.items())), file=sys.stderr)


if ZAEHLUNG:
    atexit.register(_zaehlung_ausgeben)

# A4m-1: Zähler je Regel und je Schritt als bleibendes Messmittel. Sie ändern keine Testlogik. Wie
# oft traf die Vorbedingung einer Regel zu (`_VB`), wie oft trat die Aufgabe in einen Schritt ein
# (`_EINTRITT`, Wechsel des Schritts, Schlüssel `vorlauf:` für den Vorlauf). Die Zahlen summieren
# Wiederholungen und Schrumpfläufe von Hypothesis mit. Mit SC_ZAEHL_JSON=<Pfad> schreibt der
# Prozess sie am Ende als JSON, sonst tut er nichts.
_VB: Counter[str] = Counter()
_EINTRITT: Counter[str] = Counter()


def _zaehl_json() -> None:
    pfad = os.environ.get("SC_ZAEHL_JSON")
    if pfad:
        zahlen = {"vorbedingung": dict(_VB), "eintritte": dict(_EINTRITT)}
        Path(pfad).write_text(json.dumps(zahlen, indent=1, sort_keys=True))


atexit.register(_zaehl_json)

SCHRITTE = Path(__file__).resolve().parents[2] / "schritte"
ROLLEN = [None, Rolle.LESER, Rolle.ENTWICKLER, Rolle.LEITUNG, Rolle.ADMIN]
RANG = {None: -1, Rolle.LESER: 0, Rolle.ENTWICKLER: 1, Rolle.LEITUNG: 2, Rolle.ADMIN: 3}


def _nutzer(rolle: Rolle | None) -> str:
    """A4q (A176): der Treiber bildet die Nutzerkennung eines Ereignisses aus der Rolle seines
    Akteurs. R1 und R2 lesen den Rang über `RANG_NUTZER` aus der Kennung zurück, also aus `ak`
    des Treibers; der Kern deutet die Kennung nie."""
    return f"treiber-{rolle.value if rolle else 'ohne'}"


RANG_NUTZER: dict[str | None, int] = {None: -1} | {_nutzer(r): RANG[r] for r in ROLLEN}
AKTIV = (LaufZustand.WARTEND, LaufZustand.LAEUFT, LaufZustand.ERGEBNIS)
SPERR = ("datenbank", "auth", "deploy", "zahlung")


def _mensch_felder(lauf: Lauf) -> dict[str, Any] | None:
    """K3 (A4o-0a): die KI meldet bei `f-ursache` `gewaehlt` = `null` (05 Z.508); bei der Annahme
    setzt der Mensch den Kandidaten (09 Z.92), sonst lehnt der Kern die Annahme ab."""
    return {"gewaehlt": 1} if lauf.schritt == "f-ursache" else None


def _ausgabe_mit_kopf(
    schritt: str, w: dict[str, Any], stand: KetteStand | None = None, commit: str = "k" * 40
) -> dict[str, Any]:
    """Die schemagültige Ausgabe des Schritts; trägt er ein Feld `commit`, steht dort der Kopf
    (früher das Argument `commit` an `lauf_ergebnis`, jetzt nur noch in der Ausgabe, 02). Mit
    `stand` erfüllt sie die Programmregeln 10 und 11 (K3, A219)."""
    ausgabe = fuer_schritt(schritt, w, stand)
    return mit_commit(ausgabe, commit) if "commit" in ausgabe else ausgabe


# Wirkungswerte, keine Ausgaben: Welche Werte die Felder haben, die die Wirkung bestimmen. Die
# Ausgabe zum Schritt baut `fuer_schritt` daraus, schemagültig (siehe tests/hilfen/ausgabe_wirkung).
ausgaben = st.fixed_dictionaries(
    {},
    optional={
        # A4m-1 (3): gewichtet, damit Prüfungen meist bestehen und Belege und offene Befunde
        # meist 0 sind.
        "bestanden": st.sampled_from([True, True, True, False]),
        "belegt": st.sampled_from([0, 0, 0, 0, 1, 2, 3]),
        "offen": st.sampled_from([0, 0, 0, 0, 1, 2, 3]),
        "beantwortet": st.integers(0, 2),
        "offene_entscheidungen": st.integers(0, 2),
        "gescheitert": st.lists(st.tuples(st.booleans(), st.booleans()), max_size=2),
        "funde": st.lists(st.sampled_from(SPERR_KATEGORIEN), max_size=2),
        "absicht": st.sampled_from(ABSICHTEN),
    },
)

Stand = tuple[Any, ...]
# Eine Aktion mit Aufbau (A4j-2a2a0b): die Ausgabe samt Sätzen entsteht VOR dem Stand `vorher`.
Aufbau = tuple[Callable[[], dict[str, Any]], Callable[[dict[str, Any]], object]]


def _stand(sp: MemSpeicher) -> Stand:
    """Alles, was ein Ereignis verändern kann, als vergleichbarer Wert (A4j-2a2a0b: samt Befund-
    Sätzen, A4j-2a2c: samt Chatnachrichten, hinten angehängt, damit `vorher[1]` und `nachher[2]`
    stehen bleiben)."""
    return (
        dict(sp.aufgaben),
        {k: tuple(v) for k, v in sp.laeufe_je.items()},
        {k: tuple(v) for k, v in sp.outbox.items()},
        tuple(sp.meldungen),
        tuple(sp.befund_saetze),
        {k: tuple(v) for k, v in sp.chat.items()},
    )


_LEICHT = ("chat", "erkundung", "rueckblick")
_PRUEFUNG = ("plan-review", "audit", "diff-review")
_UNTERLAEUFE = ("audit", "diff-review")  # Schritte mit erlaubten Unterläufen (02 Z.190)
_DEPLOY = ("deploy-integration", "deploy-live")


def _ueberspringbar(a: Aufgabe) -> bool:
    """Ein Schritt, den die Leitung überspringen darf; bei berührter Sperrliste nie ein
    Prüfungsschritt. Der Treiber versucht es nur dort, ablehnen kann der Dienst es trotzdem."""
    if a.schritt in _PRUEFUNG:
        return not a.sperrliste
    return a.schritt in _LEICHT + _DEPLOY


def _forgejo_attrappe(sp: MemSpeicher, aufgabe_id: int, nr: int) -> bool:
    """Testhilfe „Forgejo-Attrappe“ (E2b, A4m-2e): ordnet der Aufgabe die Issue-Nummer zu, wie es
    der Outbox-Versand täte (04 Z.92), aber nur über die öffentliche Speicher-Schnittstelle und
    nur, wenn für die Aufgabe eine Outbox-Zeile `issue_anlegen` vorliegt. Ohne die Zeile oder bei
    schon gesetzter Nummer bleibt alles, wie es ist. Gibt zurück, ob sie zugeordnet hat."""
    if not any(z.aktion == "issue_anlegen" for z in sp.outbox_zeilen(aufgabe_id)):
        return False
    a = sp.aufgabe_sperren(aufgabe_id)
    if a.issue_nr is not None:
        return False
    assert sp.aufgabe_zu_issue(nr) is None, "Issue-Nummer schon vergeben"
    sp.aufgabe_speichern(replace(a, issue_nr=nr))
    return True


# A4m-2e: Die Attrappe vergibt `_ATTRAPPE_NR + Aufgabenkennung`; die Hauptaufgabe trägt 5.
_ATTRAPPE_NR = 1000
# A4m-2e: Schritte der Fehlerkette, deren Eintritt der Vorlauf zählt (F1 bis F4: „im Vorlauf
# erreicht, je Schlüssel einmal“). Der Vorlauf endet BETRETEN in `f-freigabe`; die Entscheidung
# über die Freigabe fällt in der Folge (F5_folge, R1_abgelehnt, Zurückweisungen: `_VB`).
_F_EINTRITT = {
    "f-ursache": "F1",
    "f-wege": "F2",
    "f-validieren": "F3",
    "f-freigabe": "F4",
}


class Treiber:
    """Wählt aus den gerade möglichen Ereignissen eines aus und ruft es auf."""

    def __init__(self, klasse: Klasse, sperrliste: tuple[str, ...], mit_issue: bool) -> None:
        self.sp = MemSpeicher()
        self.d = Dienst(self.sp, hauptzweig=MemHauptzweig(), ki_wege=KI_WEGE)
        a = self.d.aufgabe_anlegen(Akteur(Rolle.ENTWICKLER), "treiber")
        a = replace(a, klasse=klasse, sperrliste=sperrliste, issue_nr=5 if mit_issue else None)
        self.sp.aufgabe_speichern(a)
        self.a: Aufgabe = a
        self.r11_gesehen: set[int] = set()  # nur für die Zählung der Belege
        self.klassen: dict[int, list[int]] = {}
        self.runden: dict[int, list[int]] = {}
        # R9: Ein abgelehntes Ereignis hat etwas verändert.
        self.ablehnung_veraenderte: list[str] = []
        # R7: Stand vor und nach jedem zugelassenen Ereignis des letzten Schritts.
        self.ereignisse: list[tuple[Stand, Stand]] = []
        # A4m-3 (R2): je Eintrag in `ereignisse` die Namen im Code der Aktion (Dienstaufrufe).
        self.ereignis_namen: list[tuple[str, ...]] = []
        # A4m-3 (R8): Zustände, für die ein zulässiges Ereignis schon ausgeführt wurde.
        self.r8_gesehen: set[tuple[str, str, tuple[str, ...]]] = set()
        # A4m-2e: `_folge` setzt `in_folge`; `rolle` ist die Rolle des laufenden Ereignisses.
        self.in_folge = False
        # A4m-2f: der Freigabe-Schritt des Startzustands (`f-freigabe` bei `fehler`,
        # `entscheidungen` bei `entscheidungen`; setzt `vorlauf`), der Schalter `paket` (KI-Läufe
        # tragen ein Paket, R11) und `leer` (`antworten` des Freigabe-Versuchs leer, sonst `None`).
        self.freigabe: str | None = None  # A139
        self.paket = False  # A137
        self.blind_laeufe: set[int] = set()  # A137: Lauf-IDs, R11_blind_lauf je Lauf
        self.leer: bool | None = None
        self.rolle: Rolle | None = Rolle.LEITUNG
        self.zurueckweisung = False  # `_freigabe_versuch` weist gerade zurück

    def laeufe(self) -> tuple[Lauf, ...]:
        return self.sp.laeufe(self.a.id)

    def _unterlauf(self, wahl: int, aktiv: bool | None = None) -> str | None:
        """A4k-0e Teil 3 (A135): Steht die Aufgabe in `audit` oder `diff-review`, die Kennung eines
        erwarteten Unterlaufs (der Dienst lehnt nackte und nicht erwartete ab), sonst `None`.
        `aktiv=False`: bevorzugt einen Unterlauf ohne aktiven Lauf (Start); `True`: einen mit
        aktivem Lauf (Neustart). Gewählt wird aus `wahl`, ohne neuen Zufallszug."""
        a = self.sp.aufgaben[self.a.id]
        if a.schritt not in ("audit", "diff-review"):
            return None
        erw = erwartet(a, self.d._stand(a), a.schritt)
        if aktiv is not None:
            laeuft = {x.schritt for x in self.laeufe() if x.zustand in AKTIV}
            passend = [k for k in erw if (k in laeuft) is aktiv]
            erw = tuple(passend) or erw
        return erw[wahl % len(erw)]

    def _ausgabe_fuer(self, schritt: str, w: dict[str, Any]) -> dict[str, Any]:
        """Die Ausgabe zum Lauf; bei `befunde` stehen die Sätze der Liste schon im Speicher
        (A4j-2a2a0, A165: eine Wahrheit, Zahlen, Liste und Sätze aus derselben Hilfe)."""
        a = self.sp.aufgaben[self.a.id]
        # Je Durchgang ein anderer Commit: sonst sähe R3 nie einen PR-Lauf, dessen Prüfungen zu
        # einem früheren Kopf gehören (Kalt-Review AC-105).
        commit = "k" * 39 + "0123456789abcdef"[a.durchgang % 16]
        ausgabe = _ausgabe_mit_kopf(schritt, w, self.d._stand(a), commit)
        if schritt == "befunde":
            befunde_aufbauen(self.sp, self.sp.aufgaben[self.a.id], ausgabe["befunde"])
        return ausgabe

    def _offener_befund(self) -> str:
        """Fingerabdruck des ersten Satzes `unentschieden` der Gruppe code aus dem Speicher; sonst
        ein fester, in keinem Satz stehender (der Dienst lehnt dann ab)."""
        a = self.sp.aufgaben[self.a.id]
        for x in self.sp.befunde(a.id, aktuelle_runde(a, "befunde")):
            if grundkennung(x.quelle) != "plan-review" and x.offen:
                _VB["befund_entschieden"] += 1
                return x.fingerabdruck
        return "0" * 16

    def _ki_ergebnis_mit_paket(self, lauf: Lauf, gesamt: dict[str, Any]) -> None:
        """Aktion „KI-Ergebnis mit Paket“ (A96): ruft `ausfuehren` mit der Schein-KI und meldet
        Ausgabe und Paket des Laufs. Rohdaten gibt es auch für die blinden Quellen, damit R11 nicht
        leer wahr ist. Ein Schritt ohne Definition meldet wie die Aktion `lauf_ergebnis`. `gesamt`
        ist die fertig aufgebaute Ausgabe (A4j-2a2a0b: der Aufbau steht vor `vorher`)."""
        aid = self.a.id
        schritt = _definition(lauf.schritt)
        if schritt is None:
            self.d.lauf_ergebnis(aid, lauf.id, gesamt)
            return
        ebene = lauf.schritt.partition(":")[2] if schritt.kennung == "audit" else None
        erg = ausfuehren(
            schritt,
            Modellprofil("schein", "schein"),
            _TestRohdaten(schritt),
            _ScheinKi(gesamt),
            FestUhr(),
            SammelMelder(),
            ebene=ebene,
            runde=lauf.runde,
        )
        self.d.lauf_ergebnis(aid, lauf.id, erg.ausgabe, eingabe_json(erg.eingabe))

    def _chat_antworten(self, aid: int) -> None:
        """Beantwortet die wartende Nachricht über `_ereignis` (damit laufen Regeln und Zähler)
        mit `lauf_begonnen` und `lauf_ergebnis` (Chat-1b); ohne Antwort bliebe sie aktiv."""
        for x in self.laeufe():
            if x.schritt == "chat:nachricht" and x.zustand is LaufZustand.WARTEND:
                self._ereignis(lambda x=x: self.d.lauf_begonnen(aid, x.id, BEGINN))
                self._ereignis(lambda x=x: self.d.lauf_ergebnis(aid, x.id, chat_antwort()))

    def _ereignis(
        self,
        aufruf: Callable[..., object],
        aufbau: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        # A4j-2a2a0b: der Aufbau (Ausgabe samt Sätzen im Speicher) liegt VOR `vorher`; sonst sähen
        # R9 und R7 jedes `lauf_ergebnis` an `befunde` als Änderung (A165).
        gebaut = aufbau() if aufbau else None
        if ZAEHLUNG:
            benutzt = getattr(getattr(aufruf, "__code__", None), "co_names", ())
            namen = [n for n in benutzt if hasattr(Dienst, n) or n.startswith("_ki_")]
            _AKTIONEN["|".join(namen)] += 1
        vorher = _stand(self.sp)
        # A4m-2e: Zähler der FOLGE an `f-freigabe` (nie im Vorlauf): welche Dienstaufrufe die
        # Aktion enthält, steht in den Namen ihres Codes (wie bei ZAEHLUNG oben).
        an_freigabe = self.in_folge and self.sp.aufgaben[self.a.id].schritt == self.freigabe
        namen_aktion = getattr(getattr(aufruf, "__code__", None), "co_names", ())
        try:
            if aufbau:
                aufruf(gebaut)
            else:
                aufruf()
        except Abgelehnt as grund:
            _VB["R9_abgelehnt"] += 1
            unter_leitung = RANG[self.rolle] < RANG[Rolle.LEITUNG]
            if an_freigabe and "handergebnis" in namen_aktion and unter_leitung:
                _VB["R1_abgelehnt" if self.freigabe == "f-freigabe" else "E_abgelehnt"] += 1
            if an_freigabe and self.leer and "genau-eine-antwort" in str(grund):
                # K3 (A220): leere `antworten` bei einer offenen Entscheidung lehnt die
                # Programmregel 9 ab (05 Z.386); früher führten sie nach `plan-freigabe`.
                _VB["E_leer_abgelehnt"] += 1
            if _stand(self.sp) != vorher:
                self.ablehnung_veraenderte.append(str(grund))
        else:
            self.ereignisse.append((vorher, _stand(self.sp)))
            self.ereignis_namen.append(tuple(namen_aktion))  # A4m-3, R2: Ursache des Laufs
            if an_freigabe and self.zurueckweisung and "handergebnis" in namen_aktion:
                _VB["F_freigabe_zurueckgewiesen"] += 1
            if "befund_entscheiden" in namen_aktion:
                _VB["befund_entscheidung_angenommen"] += 1  # Z3-2: der Dienst nahm sie an
            if an_freigabe and self.leer is not None and "handergebnis" in namen_aktion:
                # A4m-2f: die Leitung hat an `entscheidungen` angenommen; wohin die Kette führt.
                jetzt = self.sp.aufgaben[self.a.id].schritt
                # Leere antworten mit belegt > 0 führen ebenfalls nach plankorrektur (kette.py:600).
                # Dieser Zweig braucht gespeicherte sperrende plan-review-Befunde, die der Vorlauf
                # nicht erzeugt. Er ist direkt geprüft in test_tabellen_03_wirkungen.py:163–169
                # (A136). Leere antworten bei offener Entscheidung lehnt seit K3 die Programmregel
                # 9 ab (`E_leer_abgelehnt` oben, A220); der Zweig nach `plan-freigabe` entfällt.
                if (self.leer, jetzt) == (False, "plankorrektur"):
                    _VB["E_leitung_antworten"] += 1
        _lauf_je_aufgabe(self)  # A4t-2: nach jedem Ereignis, abgelehnt oder nicht
        # A4m-2e: die Forgejo-Attrappe läuft nach JEDEM Dienstereignis als eigene Aktion des
        # Treibers, außerhalb des Stands vor und nach dem Ereignis (R7, R9 messen nur dieses).
        for aufgabe_id in list(self.sp.aufgaben):
            _forgejo_attrappe(self.sp, aufgabe_id, _ATTRAPPE_NR + aufgabe_id)

    def vorwaerts(self, wahl: int, ausgabe: dict[str, Any], flag: bool) -> None:
        """Ein sinnvoller Schritt der Kette durch Leitung, damit die Regeln auch tief in der Kette
        geprüft werden; `flag` weist statt anzunehmen zurück."""
        ak = Akteur(Rolle.LEITUNG)
        n = _nutzer(Rolle.LEITUNG)
        self.rolle = Rolle.LEITUNG
        aid = self.a.id
        d = self.d
        a = self.sp.aufgaben[aid]
        offen = [x for x in self.laeufe() if x.zustand in AKTIV]
        if a.zustand is not AufgabeZustand.AKTIV:
            self._ereignis(lambda: d.fortsetzen(ak, aid, n))
        elif offen:
            lauf = offen[wahl % len(offen)]
            if lauf.zustand is LaufZustand.WARTEND:
                self._ereignis(lambda: d.lauf_begonnen(aid, lauf.id, BEGINN))
            elif lauf.zustand is LaufZustand.LAEUFT and self.paket and lauf.art is LaufArt.KI:
                self._ereignis(  # A4m-2f
                    lambda g: self._ki_ergebnis_mit_paket(lauf, g),
                    lambda: self._ausgabe_fuer(lauf.schritt, ausgabe),
                )
            elif lauf.zustand is LaufZustand.LAEUFT:
                self._ereignis(
                    lambda g: d.lauf_ergebnis(aid, lauf.id, g),
                    lambda: self._ausgabe_fuer(lauf.schritt, ausgabe),
                )
            elif lauf.schritt == "pull-request":
                if flag:
                    self._ereignis(lambda: d.pr_kopf_geaendert(aid, f"{wahl:040d}", 7))
                else:
                    # A4m-2c, A1005: Der Lauf von `pull-request` trägt `pr_nr` 7, das Ereignis
                    # trägt dieselbe; eine andere oder fehlende Nummer wird abgelehnt (A1007).
                    self._ereignis(
                        lambda: d.pr_gemergt(
                            aid, "m" * 40, 7, kopf=self.sp.aufgaben[aid].kopf_commit
                        )
                    )
            elif flag:
                self._ereignis(lambda: d.zurueckweisen(ak, aid, "Grund", n, lauf_id=lauf.id))
            else:
                self._ereignis(
                    lambda: d.annehmen(ak, aid, lauf.id, n, geaenderte_felder=_mensch_felder(lauf))
                )
        elif flag and _ueberspringbar(a):
            # A4m-1 (R12): das Überspringen von Hand bleibt im Treiber erreichbar.
            self._ereignis(lambda: d.ueberspringen(ak, aid, "Eilt", n))
        elif a.schritt == "chat":
            self._ereignis(lambda: d.chat_nachricht(ak, aid, "Text", nutzer=NUTZER))
            # Chat-1b: die Nachricht wartet auf ihre Antwort; erst danach ist der Entwurf zulässig.
            wartend = [x for x in self.laeufe() if x.zustand is LaufZustand.WARTEND]
            for w in [x for x in wartend if x.schritt == "chat:nachricht"]:
                self._ereignis(lambda w=w: d.lauf_begonnen(aid, w.id, BEGINN))
                self._ereignis(lambda w=w: d.lauf_ergebnis(aid, w.id, chat_antwort()))
            self._ereignis(lambda: d.chat_entwurf(ak, aid, n))
        elif a.schritt in ("deploy-integration", "deploy-live"):
            self._ereignis(lambda: d.deploy_ausloesen(ak, aid, n))
        elif a.schritt == "pull-request":
            self._ereignis(
                lambda: d.pr_gemergt(aid, "m" * 40, 7, kopf=self.sp.aufgaben[aid].kopf_commit)
            )
        elif SCHRITT_NACH_KENNUNG[a.schritt].ausfuehrer & {LaufArt.KI, LaufArt.PROGRAMM}:
            art = (
                LaufArt.KI
                if LaufArt.KI in SCHRITT_NACH_KENNUNG[a.schritt].ausfuehrer
                else LaufArt.PROGRAMM
            )
            self._ereignis(
                lambda: d.lauf_starten(
                    ak, aid, art, n, self._unterlauf(0, False), modellprofil="schreiber"
                )
            )
        else:
            self._ereignis(lambda: d.handergebnis(ak, aid, self._fuer_aufgabe(ausgabe), n))

    def vorlauf(self, ziel: str, pruefe: Callable[["Treiber"], None]) -> None:
        """A4m-1 (1): schiebt die Aufgabe über zulässige Dienstaufrufe (`vorwaerts`: Leitung,
        annehmen statt zurückweisen, günstige Ausgabe) bis zum Schritt `ziel`; die Regel wird nach
        jedem Vorlaufschritt geprüft."""
        gut: dict[str, Any] = {
            "bestanden": True,
            "belegt": 0,
            "offen": 0,
            "beantwortet": 0,
            "offene_entscheidungen": 0,
            "gescheitert": [],
            "funde": [],
        }
        grenze = 80
        if ziel == "befunde-offen":
            # A4m-2a: angenommene Ausgaben mit Belegen und offenen Befunden, damit der Vorlauf in
            # `befunde` mit offen > 0 endet (nur für dieses Ziel; A4m-0c).
            gut["belegt"] = 1
            gut["offen"] = 1
            ziel = "befunde"
            grenze = 200
        elif ziel in ("pull-request", "deploy-integration", "deploy-live", "rueckblick"):
            # A4m-2b: Vorlauf über `befunde` (alle entschieden, keine offen) bis `pull-request`;
            # mit den Vorgaben von `gut` (belegt=0, offen=0) geht der `befunde`-Lauf in `_befunde`.
            # A4m-2c: weiter über `pr_gemergt` bis `deploy-integration` und `deploy-live`
            # (`deploy_ausloesen` durch Leitung).
            # A4m-2d: weiter bis `rueckblick` (betreten: Lauf offen, Aufgabe aktiv).
            grenze = 200
        if ziel == "entscheidungen":
            # A4m-2f: Ziel ist der BETRETENE Schritt `entscheidungen` (die Antwort fällt in der
            # Folge). `planentwurf` trägt eine offene Entscheidung; KI-Läufe tragen ein Paket (R11).
            gut["offene_entscheidungen"] = 1
            self.freigabe = "entscheidungen"
            self.paket = True
            grenze = 200
        fehlerkette = ziel == "fehler"
        if fehlerkette:
            self.freigabe = "f-freigabe"
            # A4m-2e: Vorlauf über `fehler_melden` durch F1 bis F4; der Treiber folgt der neuen
            # F-Aufgabe, sobald sie entsteht. Ziel ist der BETRETENE Schritt `f-freigabe`: Annehmen,
            # Zurückweisen und Handergebnis mit zufälliger Rolle liegen in der Folge.
            vorhanden = set(self.sp.aufgaben)
            self.ereignisse, self.ereignis_namen = [], []
            self._ereignis(
                lambda: self.d.fehler_melden(
                    Akteur(Rolle.LEITUNG), _nutzer(Rolle.LEITUNG), "Fehler", "Bericht"
                )
            )
            self.a = self.sp.aufgaben[next(i for i in self.sp.aufgaben if i not in vorhanden)]
            self.ereignisse, self.ereignis_namen = (
                [],
                [],
            )  # das Anlegen der Aufgabe gehört nicht zu ihrem Stand davor
            ziel = "f-freigabe"
            grenze = 200
        zuletzt = self.sp.aufgaben[self.a.id].schritt
        if fehlerkette:
            if zuletzt in _F_EINTRITT:
                _VB[_F_EINTRITT[zuletzt]] += 1
            pruefe(self)
        for _ in range(grenze):
            if self.sp.aufgaben[self.a.id].schritt == ziel:
                break
            self.ereignisse, self.ereignis_namen = [], []
            self.vorwaerts(0, gut, False)
            jetzt = self.sp.aufgaben[self.a.id].schritt
            _EINTRITT["vorlauf:" + jetzt] += jetzt != zuletzt
            if fehlerkette and jetzt != zuletzt and jetzt in _F_EINTRITT:
                _VB[_F_EINTRITT[jetzt]] += 1
            zuletzt = jetzt
            pruefe(self)
        if self.freigabe == "entscheidungen" and zuletzt == ziel:
            _VB["E_betreten"] += 1

    def _fuer_aufgabe(self, ausgabe: dict[str, Any]) -> dict[str, Any]:
        """Die Ausgabe zum aktuellen Schritt der Aufgabe (`chat` meldet den Entwurf)."""
        a = self.sp.aufgaben[self.a.id]
        schritt = a.schritt
        # K3 (A219): mit dem Stand gelten die Antworten den offenen Nummern des Plans.
        fuer = fuer_schritt(
            "chat:entwurf" if schritt == "chat" else schritt, ausgabe, self.d._stand(a)
        )
        if schritt == "befunde":  # eine Wahrheit: die Sätze zur Liste stehen im Speicher
            befunde_aufbauen(self.sp, self.sp.aufgaben[self.a.id], fuer["befunde"])
        if schritt == "f-ursache":  # K3: im Handformular wählt der Mensch (05 §10.F2)
            fuer["gewaehlt"] = 1
        return fuer

    def _freigabe_versuch(self, wahl: int, rolle: Rolle | None) -> None:
        """A4m-2e (Nachbesserung 3): nur an `self.freigabe` (`f-freigabe` oder, A4m-2f,
        `entscheidungen`). An diesen Schritten gibt es nie einen Lauf in ERGEBNIS (Mensch-Schritt),
        die Freigabe fällt nur über `handergebnis` (P+, dienst.py 547). ZUERST `handergebnis` mit
        der Rolle des Folge-Elements (jede Rolle) und der Ausgabe des Vorlaufs; Bit 1 von `wahl`
        macht daraus an `f-freigabe` eine Zurückweisung mit Grund, an `entscheidungen` leere
        `antworten` (das Schema kennt dort keine Zurückweisung). Eine Ablehnung ändert nichts (R9
        über `_ereignis`)."""
        aid = self.a.id
        if self.freigabe is None or self.sp.aufgaben[aid].schritt != self.freigabe:
            return
        if self.freigabe == "entscheidungen":
            self.leer = wahl % 4 == 2
            ausgabe = self._fuer_aufgabe({"beantwortet": 0 if self.leer else 1})
        else:
            ausgabe = self._fuer_aufgabe({})
            self.zurueckweisung = wahl % 4 == 2
            if self.zurueckweisung:
                ausgabe = {**ausgabe, "entscheidung": "zurueckweisen", "grund": "Grund"}
        self.rolle = rolle
        self._ereignis(lambda: self.d.handergebnis(Akteur(rolle), aid, ausgabe, _nutzer(rolle)))
        self.zurueckweisung = False
        self.leer = None

    def schritt(
        self, wahl: int, rolle: Rolle | None, ausgabe: dict[str, Any], flag: bool, idx: int = 0
    ) -> None:
        self.ereignisse, self.ereignis_namen = [], []
        # An `f-freigabe` nur bei geradem `wahl`, an `entscheidungen` bei jedem Element (A139).
        if self.freigabe and (wahl % 2 == 0 or self.freigabe == "entscheidungen"):
            self._freigabe_versuch(wahl, rolle)
        if wahl % 4 != 0:
            self.vorwaerts(wahl, ausgabe, flag)
            return
        ak = Akteur(rolle)
        n = _nutzer(rolle)
        self.rolle = rolle
        aid = self.a.id
        offen = [x for x in self.laeufe() if x.zustand in AKTIV]
        wartend = [x for x in offen if x.zustand is LaufZustand.WARTEND]
        laufend = [x for x in offen if x.zustand is LaufZustand.LAEUFT]
        ergebnis = [x for x in offen if x.zustand is LaufZustand.ERGEBNIS]
        d = self.d
        aktionen: list[Callable[[], object] | Aufbau] = [
            lambda: (
                d.chat_nachricht(ak, aid, "Text", nutzer=NUTZER),
                self._chat_antworten(aid),  # Chat-1b: die Nachricht wird beantwortet
            ),
            lambda: d.chat_entwurf(ak, aid, n),
            lambda: d.lauf_starten(
                ak,
                aid,
                LaufArt.KI if flag else LaufArt.PROGRAMM,
                n,
                self._unterlauf(wahl, False),
                modellprofil="schreiber",
            ),
            lambda: d.neu_starten(
                ak, aid, n, self._unterlauf(wahl, True), modellprofil="schreiber"
            ),
            (
                lambda: self._fuer_aufgabe(ausgabe),
                lambda g: d.handergebnis(ak, aid, g, n, self._unterlauf(wahl)),
            ),
            lambda: d.ueberspringen(ak, aid, "Eilt", n),
            lambda: d.deploy_ausloesen(ak, aid, n, "Grund" if flag else None),
            lambda: d.pausieren(ak, aid, n),
            lambda: d.fortsetzen(ak, aid, n),
            lambda: d.fortsetzen_in(ak, aid, "Grund", n),
            lambda: d.befund_entscheiden(
                ak, aid, self._offener_befund(), Wahl.BEHEBEN if flag else Wahl.GEWOLLT, "G", NUTZER
            ),
            lambda: d.rundengrenze_entscheiden(ak, aid, "ki" if flag else "hand", n),
            lambda: d.zurueckweisen(ak, aid, "Grund", n),
            lambda: d.abbrechen(ak, aid, "Grund", n) if wahl % 7 == 0 else d.pausieren(ak, aid, n),
            lambda: d.fehler_melden(ak, n, "Fehler", "Bericht"),
            lambda: d.zweig_vorbereitet(aid, "b" * 40),
            lambda: d.pr_gemergt(aid, "m" * 40, 7, kopf=self.sp.aufgaben[aid].kopf_commit),
            lambda: d.pr_geschlossen(aid, 7),
            lambda: d.pr_kopf_geaendert(aid, f"{wahl:040d}", 7),
            lambda: d.issue_geschlossen(aid) if wahl % 11 == 0 else d.issue_geoeffnet(aid),
        ]
        if wartend:
            aktionen.append(lambda: d.lauf_begonnen(aid, wartend[wahl % len(wartend)].id, BEGINN))
        if laufend:
            lauf = laufend[wahl % len(laufend)]
            aktionen.append(
                (
                    lambda: self._ausgabe_fuer(lauf.schritt, ausgabe),
                    lambda g: d.lauf_ergebnis(aid, lauf.id, g),
                )
            )
            aktionen.append(lambda: d.lauf_fehlgeschlagen(aid, lauf.id, "Fehler"))
            # `lauf` bindet hier schon, weil die Aktionen für `ergebnis` den Namen neu belegen.
            # A4m-2c: breit; trifft die Zufallsaktion einen Lauf der Art `programm`, lehnt der Kern
            # sie ab („Eine eingabe nur für KI-Läufe“, A4k-0b), und `_ereignis` zählt sie wie jede
            # andere abgelehnte Aktion.
            aktionen.append(
                (
                    lambda gebunden=lauf: self._ausgabe_fuer(gebunden.schritt, ausgabe),
                    lambda g, gebunden=lauf: self._ki_ergebnis_mit_paket(gebunden, g),
                )
            )
        if ergebnis:
            lauf = ergebnis[wahl % len(ergebnis)]
            aktionen.append(
                lambda: d.annehmen(ak, aid, lauf.id, n, geaenderte_felder=_mensch_felder(lauf))
            )
            aktionen.append(lambda: d.zurueckweisen(ak, aid, "Grund", n, lauf_id=lauf.id))
        # 03 §8 vollständig und der Wiederanlauf (03 §9; R2: kein Deploy wird wiederholt). Am
        # Ende angehängt: die festen Folgen (FOLGEN, K8f) wählen über den Index davor.
        aktionen += [
            lambda: d.aufgabe_aus_issue(ak, 100 + wahl % 50, n, "Titel", "Beschreibung"),
            lambda: d.folgeaufgabe_anlegen(ak, aid, n),
            lambda: d.worker_abbruch(aid, BEGINN + timedelta(days=1)),
        ]
        gescheitert = [x for x in self.laeufe() if x.zustand is LaufZustand.FEHLGESCHLAGEN]
        if gescheitert:
            alt = gescheitert[wahl % len(gescheitert)]
            aktionen.append(lambda: d.lauf_wiederholen(aid, alt.id))
        # A4m-1 (2): ein eigener Index; mit `wahl % 4 == 0` wären nur Vielfache von 4 erreichbar.
        gewaehlt = aktionen[idx % len(aktionen)]
        if isinstance(gewaehlt, tuple):
            self._ereignis(gewaehlt[1], gewaehlt[0])
        else:
            self._ereignis(gewaehlt)


@cache
def _blinde_quellen(schritt: str) -> frozenset[str]:
    """Die Blind-Regel der mitgelieferten Definition; Schritte ohne Definition haben keine."""
    kennung = grundkennung(schritt)
    if not (SCHRITTE / kennung / "schritt.toml").is_file():
        return frozenset()
    return frozenset(laden(SCHRITTE, kennung).blind)


@cache
def _definition(schritt: str) -> Definition | None:
    """Die mitgelieferte Definition des Schritts; Schritte ohne Definition geben `None`."""
    kennung = grundkennung(schritt)
    if not (SCHRITTE / kennung / "schritt.toml").is_file():
        return None
    return laden(SCHRITTE, kennung)


class _TestRohdaten:
    """Rohdaten zu jeder Quelle der Definition und zu jeder blinden Quelle: sonst nähme ein
    fehlender Blind-Filter nie eine blinde Quelle auf und R11 wäre leer wahr."""

    def __init__(self, d: Definition) -> None:
        namen = {q.quelle for q in d.paket} | set(d.blind)
        namen |= {q.quelle for f in d.fragen for q in f.quellen}
        self.roh: dict[str, str | list[str]] = {n: f"Text zu {n}" for n in sorted(namen)}

    def holen(self) -> dict[str, str | list[str]]:
        return dict(self.roh)

    def ergaenzen(self, frage: object, ausgabe: dict[str, Any]) -> dict[str, str | list[str]]:
        return {}


def _nur_weg_der_frage(feld: str, wert: Any, frage: str) -> Any:
    """`f-validieren` fragt je Weg (05 Z.521): die Antwort auf die Frage `frage` trägt in
    `validierungen` nur den Eintrag dieses Wegs (Programmregel eintrag-der-frage, A255); die
    Zusammenführung der Antworten ergibt wieder die fertige Ausgabe. Andere Felder unverändert."""
    if feld == "validierungen" and frage in ("minimal", "strukturell"):
        return [x for x in wert if x["art"] == frage]
    return wert


class _ScheinKi:
    """Antwortet mit den Feldern der fertigen Ausgabe, die das Schema der Anfrage kennt; je Frage
    eines Wegs nur mit dessen Eintrag (`_nur_weg_der_frage`)."""

    ist_schein = True

    def __init__(self, ausgabe: dict[str, Any]) -> None:
        self.ausgabe = ausgabe

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        felder = schema.get("properties")
        teil = {
            k: _nur_weg_der_frage(k, v, name)
            for k, v in self.ausgabe.items()
            if felder is None or k in felder
        }
        return Antwort(json.dumps(teil), 1, 1, 0)


def _r1(t: Treiber) -> None:
    """umsetzung nur nach angenommener Freigabe eines Menschen mit Rolle Leitung oder Admin."""
    laeufe = t.laeufe()
    for x in laeufe:
        if x.schritt.startswith("umsetzung") and x.art is not LaufArt.UEBERSPRUNGEN:
            _VB["R1"] += 1
            frei = [
                y
                for y in laeufe
                if y.schritt in ("plan-freigabe", "f-freigabe")
                and y.zustand is LaufZustand.ANGENOMMEN
                and y.art is LaufArt.MENSCH
                and RANG_NUTZER[y.entschieden_von] >= RANG[Rolle.LEITUNG]
            ]
            assert frei, "R1"


def _r2(t: Treiber) -> None:
    """deploy-live (programm) nur mit `ausgeloest_von` ab Leitung, nie ohne `deploy_ausloesen`."""
    for x in t.laeufe():
        if x.schritt == "deploy-live" and x.art is LaufArt.PROGRAMM:
            _VB["R2"] += 1
            assert x.ausgeloest_von is not None, "R2"
            assert RANG_NUTZER[x.ausgeloest_von] >= RANG[Rolle.LEITUNG], "R2"
    # Ohne Ereignis `deploy_ausloesen` entsteht kein solcher Lauf (A4m-3, ii:68): ein neuer Lauf
    # erscheint nur in einem zugelassenen Ereignis, dessen Aktion `deploy_ausloesen` aufruft.
    for (vorher, nachher), namen in zip(t.ereignisse, t.ereignis_namen, strict=True):
        alt = {x.id for ls in vorher[1].values() for x in ls}
        for ls in nachher[1].values():
            for x in ls:
                if x.id not in alt and x.schritt == "deploy-live" and x.art is LaufArt.PROGRAMM:
                    _VB["R2_ursache"] += 1
                    assert x.ausgeloest_von is not None, "R2"
                    assert "deploy_ausloesen" in namen, f"R2: Ursache {namen}"


def _r3(t: Treiber) -> None:
    """pull-request nur nach angenommenem `pruefungen` mit gleichem Commit wie `kopf_commit`.
    Ausgenommen sind PR-Läufe in `abgebrochen` (der Kopfwechsel bricht den Lauf ab, 03 Z.166)
    und in `fehlgeschlagen` oder `zurueckgewiesen` aus einem früheren Durchgang (Endzustände
    ohne Ausgang, 03 Z.28–35; der Kopfwechsel kann sie nicht mehr abbrechen, A725). Ein solcher
    PR-Lauf des laufenden Durchgangs zählt weiter."""
    a = t.sp.aufgaben[t.a.id]
    laeufe = t.laeufe()

    def ausgenommen(x: Lauf) -> bool:
        if x.zustand is LaufZustand.ABGEBROCHEN:
            return True
        frueher = x.runde != aktuelle_runde(a, x.schritt)
        ende = (LaufZustand.FEHLGESCHLAGEN, LaufZustand.ZURUECKGEWIESEN)
        return x.zustand in ende and frueher

    for x in laeufe:
        if x.schritt == "pull-request" and not ausgenommen(x):
            _VB["R3"] += 1
            assert any(
                y.schritt == "pruefungen"
                and y.zustand is LaufZustand.ANGENOMMEN
                and y.ausgabe["commit"] == a.kopf_commit
                for y in laeufe
            ), "R3"


def _r4(t: Treiber) -> None:
    """Ein Deploy-Lauf trägt als Commit immer `merge_commit`."""
    a = t.sp.aufgaben[t.a.id]
    for x in t.laeufe():
        # Jeder Deploy-Lauf der Art `programm` (auch wartend und fehlgeschlagen): der Commit steht
        # in `eingabe`, ein fehlgeschlagener Lauf hat keine Ausgabe (A96).
        if x.schritt in ("deploy-integration", "deploy-live") and x.art is LaufArt.PROGRAMM:
            _VB["R4"] += 1
            assert x.eingabe["commit"] == a.merge_commit and x.eingabe["commit"], "R4"


def _r5(t: Treiber) -> None:
    """`klasse` sinkt nie."""
    verlauf = t.klassen.setdefault(t.a.id, [])
    verlauf.append(t.sp.aufgaben[t.a.id].klasse.rang)
    if len(verlauf) >= 2:
        _VB["R5_vergleich"] += 1
        _VB["R5_anstieg"] += verlauf[-1] > verlauf[-2]
    assert verlauf == sorted(verlauf), "R5"


def _r6(t: Treiber) -> None:
    """Bei Sperrliste erreicht die Aufgabe `befunde` nur mit zwei angenommenen Diff-Reviews des
    Durchgangs, keiner davon übersprungen."""
    a = t.sp.aufgaben[t.a.id]
    laeufe = t.laeufe()
    if a.sperrliste and a.schritt in ("befunde", "entscheidungen", "umsetzung"):
        if any(x.schritt == "befunde" for x in laeufe if x.runde == a.durchgang):
            _VB["R6"] += 1
            for k in ("diff-review:1", "diff-review:2"):
                ok = [
                    x
                    for x in laeufe
                    if x.schritt == k
                    and x.runde == a.durchgang
                    and x.zustand is LaufZustand.ANGENOMMEN
                ]
                assert ok and all(x.art is not LaufArt.UEBERSPRUNGEN for x in ok), "R6"


def _entschieden(x: Lauf) -> bool:
    return x.zustand in (LaufZustand.ANGENOMMEN, LaufZustand.ZURUECKGEWIESEN) or (
        x.art is LaufArt.UEBERSPRUNGEN
    )


def _kommentarpflichtig(x: Lauf) -> bool:
    """R7 und 04 §5 Z.92: entschieden, `fehlgeschlagen` (A290), `abgebrochen` (A713, A718) oder
    im `ergebnis`, wo der Lauf auf einen Menschen wartet (A714; ein automatisch angenommener
    steht nach dem Ereignis schon in `angenommen`)."""
    return _entschieden(x) or x.zustand in (
        LaufZustand.FEHLGESCHLAGEN,
        LaufZustand.ABGEBROCHEN,
        LaufZustand.ERGEBNIS,
    )


def _r7(t: Treiber) -> None:
    """(1) Je Lauf, der in einen kommentarpflichtigen Zustand wechselt (Annahme, Zurückweisung,
    Überspringen, `fehlgeschlagen`, `abgebrochen`, wartendes `ergebnis`; außer `chat:nachricht`;
    04 §5 Z.92, A290, A713, A714) genau ein Eintrag `kommentar_anlegen` oder
    `kommentar_aendern`; (2) zusätzlich nur
    `kommentar_aendern` für einen vorher schon entschiedenen Lauf mit vorhandener Zeile
    `kommentar_anlegen`; (3) `kommentar_anlegen` je Lauf höchstens einmal;
    (4) Schlüssel eindeutig."""
    # Je Aufgabe: `aufgabe_aus_issue` und `folgeaufgabe_anlegen` legen weitere an, deren Läufe
    # und Outbox für sich gelten.
    for aid in sorted(t.sp.outbox):
        schluessel = [z.schluessel for z in t.sp.outbox_zeilen(aid)]
        assert len(schluessel) == len(set(schluessel)), "R7"
    for vorher, nachher in t.ereignisse:
        for aid in sorted(set(nachher[1]) | set(nachher[2])):
            _r7_ereignis(vorher, nachher, aid)


def _r7_ereignis(vorher: Stand, nachher: Stand, aid: int) -> None:
    """R7 für ein Ereignis und eine Aufgabe (`aid`)."""
    alt = {x.id: x for x in vorher[1].get(aid, ())}
    entschieden = {
        x.id
        for x in nachher[1].get(aid, ())
        if _kommentarpflichtig(x)
        and not x.schritt.startswith("chat:nachricht")
        and (x.id not in alt or alt[x.id].zustand is not x.zustand)
    }
    _VB["R7_ereignis"] += 1
    _VB["R7_entschieden"] += bool(entschieden)
    neu = nachher[2].get(aid, ())[len(vorher[2].get(aid, ())) :]
    # (2) Zusätzlich erlaubt ist NUR `kommentar_aendern` für einen Lauf, der vorher schon
    # entschieden war und für den schon eine Zeile `kommentar_anlegen` existiert
    # (`befund_entscheiden` ändert den Kommentar des Laufs, 04 Z.92, 03 §6 Z.179).
    vorher_entschieden = {i for i, x in alt.items() if _entschieden(x)}
    vorher_angelegt = {
        z.daten["lauf"]
        for z in vorher[2].get(aid, ())
        if z.aktion == "kommentar_anlegen" and "lauf" in z.daten
    }
    kommentare = [
        z.daten["lauf"]
        for z in neu
        if z.aktion in ("kommentar_anlegen", "kommentar_aendern")
        and "lauf" in z.daten
        and not (
            z.aktion == "kommentar_aendern"
            and z.daten["lauf"] in vorher_entschieden
            and z.daten["lauf"] in vorher_angelegt
        )
    ]
    assert sorted(kommentare) == sorted(entschieden), "R7"
    # A4m-3 (ii:73): `kommentar_aendern` nur, wenn es für den Lauf schon eine Zeile
    # `kommentar_anlegen` gibt (03 R7 „wenn es … schon … gibt“); sonst muss es `anlegen` sein.
    for z in neu:
        if z.aktion == "kommentar_aendern" and "lauf" in z.daten:
            _VB["R7_aendern"] += 1
            assert z.daten["lauf"] in vorher_angelegt, "R7: aendern ohne anlegen"
    # `kommentar_anlegen` höchstens einmal je Lauf, danach nur `kommentar_aendern`
    alle = [
        z.daten["lauf"]
        for z in nachher[2].get(aid, ())
        if z.aktion == "kommentar_anlegen" and "lauf" in z.daten
    ]
    assert len(alle) == len(set(alle)), "R7"


def _r8(t: Treiber) -> None:
    """Aus jedem Zustand einer aktiven Aufgabe ist ein Ereignis zulässig, aus beendeten keines."""
    a = t.sp.aufgaben[t.a.id]
    _VB["R8_aktiv"] += a.zustand is AufgabeZustand.AKTIV
    _VB["R8_beendet"] += a.zustand in (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN)
    if a.zustand is AufgabeZustand.AKTIV:
        assert a.schritt in SCHRITT_NACH_KENNUNG, "R8"
        assert _hat_ereignis(t, a), "R8"
        # A4m-3 (ii:74): je neuem Zustand wird ein zulässiges Ereignis wirklich ausgeführt.
        laeufe = t.laeufe()
        schluessel = (a.schritt, a.zustand.value, tuple(sorted(x.zustand.value for x in laeufe)))
        if schluessel not in t.r8_gesehen:
            t.r8_gesehen.add(schluessel)
            assert _ein_ereignis_gelingt(t.sp, a.id), f"R8: kein Ereignis in {schluessel}"
            _VB["R8_ausgefuehrt"] += 1
    elif a.zustand in (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN):
        assert not [x for x in t.laeufe() if x.zustand in AKTIV], "R8"


def _r9(t: Treiber) -> None:
    """Ein abgelehntes Ereignis ändert nichts (Aufgaben, Läufe, Outbox, Meldungen)."""
    _VB["R9_pruefung"] += 1
    assert not t.ablehnung_veraenderte, f"R9:{t.ablehnung_veraenderte}"


def _r10(t: Treiber) -> None:
    """`plan_runde` übersteigt `plan_grenze` nie und sinkt nie, `pruef_runde` übersteigt 3 nie."""
    a = t.sp.aufgaben[t.a.id]
    _VB["R10_pruefung"] += 1
    _VB["R10_plan_runde_ueber_0"] += a.plan_runde > 0
    _VB["R10_pruef_runde_ueber_0"] += a.pruef_runde > 0
    assert a.plan_runde <= a.plan_grenze, "R10"
    assert a.pruef_runde <= MAX_PRUEF_RUNDE, "R10"
    verlauf = t.runden.setdefault(t.a.id, [])
    verlauf.append(a.plan_runde)
    assert verlauf == sorted(verlauf), "R10"


def _r11(t: Treiber) -> None:
    """Kein KI-Lauf trägt in seiner `eingabe` eine Quelle, die die Blind-Regel seiner Definition
    ausschließt. Geprüft wird jeder KI-Lauf, der ein Paket hat (Aktion „KI-Ergebnis mit Paket“)."""
    for x in t.laeufe():
        if x.art is LaufArt.KI and x.eingabe is not None:
            namen = {q["name"] for paket in x.eingabe for q in paket["quellen"]}
            verboten = namen & _blinde_quellen(x.schritt)
            _VB["R11"] += 1
            if t.paket and _blinde_quellen(x.schritt) and x.id not in t.blind_laeufe:
                t.blind_laeufe.add(x.id)  # A137: je LAUF mit blinder Quelle, Schalter an
                _VB["R11_blind_lauf"] += 1
            assert not verboten, f"R11: {sorted(verboten)}"
            if ZAEHLUNG and x.id not in t.r11_gesehen:
                t.r11_gesehen.add(x.id)
                _R11_PAKETE["Laeufe"] += 1
                _R11_PAKETE["mit_blinder_Quelle_in_Definition"] += bool(_blinde_quellen(x.schritt))


def _r12(t: Treiber) -> None:
    """Ein Schritt der Zeile „niemand“ hat nie einen von Hand ausgelösten übersprungenen Lauf."""
    for x in t.laeufe():
        if x.art is LaufArt.UEBERSPRUNGEN and x.ausgeloest_von is not None:
            _VB["R12"] += 1
            assert grundkennung(x.schritt) not in NIE_UEBERSPRINGEN, "R12"


REGELN: dict[str, Callable[[Treiber], None]] = {
    "R1": _r1,
    "R2": _r2,
    "R3": _r3,
    "R4": _r4,
    "R5": _r5,
    "R6": _r6,
    "R7": _r7,
    "R8": _r8,
    "R9": _r9,
    "R10": _r10,
    "R11": _r11,
    "R12": _r12,
}


def _lauf_je_aufgabe(t: Treiber) -> None:
    """02 Z.190 (A4t-2): nie zwei aktive Läufe (`wartend`, `laeuft`) je Aufgabe. Ausnahmen nur die
    Unterläufe von `audit` und `diff-review` aus `erwartet` (keine zweite Liste), jeder Lauf mit
    eigener Kennung und alle aus derselben Runde, wie es `anlage_ablehnung` verlangt."""
    for a in t.sp.aufgaben.values():
        aktive = [x for x in t.sp.laeufe(a.id) if x.zustand in KETTE_AKTIV]
        if len(aktive) < 2:
            continue
        _VB["L1_mehrere_aktiv"] += 1  # mehr als ein aktiver Lauf gesehen (erlaubte Ausnahme)
        erlaubt = erwartet(a, t.d._stand(a), a.schritt) if a.schritt in _UNTERLAEUFE else ()
        kennungen = [x.schritt for x in aktive]
        assert (
            all(k in erlaubt for k in kennungen)
            and len(set(kennungen)) == len(kennungen)
            and len({x.runde for x in aktive}) == 1
        ), f"L1: zwei aktive Läufe im Schritt {a.schritt}: {[(x.schritt, x.runde) for x in aktive]}"


def _ein_ereignis_gelingt(sp: MemSpeicher, aid: int) -> bool:
    """R8 (A4m-3, A276): führt auf einer Kopie des Speichers der Reihe nach Ereignisse aus, bis
    eines zugelassen wird. Zuerst die Programmereignisse eines offenen Laufs, dann `pausieren`
    und `abbrechen` durch die Leitung. Der Lauf des Treibers bleibt unberührt."""
    n = _nutzer(Rolle.LEITUNG)
    leitung = Akteur(Rolle.LEITUNG)
    kandidaten: list[Callable[[Dienst], object]] = []
    for x in sp.laeufe(aid):
        if x.zustand is LaufZustand.WARTEND:
            kandidaten.append(lambda d, x=x: d.lauf_begonnen(aid, x.id, BEGINN))
        elif x.zustand in (LaufZustand.LAEUFT, LaufZustand.ERGEBNIS):
            kandidaten.append(lambda d, x=x: d.lauf_fehlgeschlagen(aid, x.id, "R8"))
    kandidaten.append(lambda d: d.pausieren(leitung, aid, n))
    kandidaten.append(lambda d: d.abbrechen(leitung, aid, "R8", n))
    for aufruf in kandidaten:
        kopie = copy.deepcopy(sp)
        try:
            with kopie.ereignis():
                aufruf(Dienst(kopie, hauptzweig=MemHauptzweig(), ki_wege=KI_WEGE))
        except Abgelehnt:
            continue
        return True
    return False


def _hat_ereignis(t: Treiber, a: Aufgabe) -> bool:
    """Ein zulässiges Ereignis gibt es (R8), wenn ein Lauf offen ist (Programmereignis) oder der
    Schritt von KI, Mensch oder Programm ausgeführt werden kann (Ereignis eines Menschen)."""
    offen = any(x.zustand in AKTIV for x in t.sp.laeufe(a.id))
    return offen or bool(SCHRITT_NACH_KENNUNG[a.schritt].ausfuehrer - {LaufArt.UEBERSPRUNGEN})


FOLGEN = st.lists(
    st.tuples(
        st.integers(0, 10_000),
        st.sampled_from(ROLLEN),
        ausgaben,
        st.booleans(),
        st.integers(0, 10_000),
    ),
    max_size=120,
)
# A4m-2f (A142): nur für `test_regel_entscheidungen`. Dasselbe Tupel wie `FOLGEN`, bewusst
# wiederholt und nicht herausgezogen: `FOLGEN` ist allen Regeltests gemeinsam, ihre Ströme bleiben
# so unverändert. Mindestlänge 5, fest im Code (Messung 1c: Median ohne Mindestlänge 3 bis 4).
FOLGEN_ENTSCHEIDUNGEN = st.lists(
    st.tuples(
        st.integers(0, 10_000),
        st.sampled_from(ROLLEN),
        ausgaben,
        st.booleans(),
        st.integers(0, 10_000),
    ),
    min_size=5,
    max_size=120,
)


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=200, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
    ziel=st.sampled_from(["chat", "plan-freigabe", "umsetzung"]),
)
def test_regel(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
    ziel: str,
) -> None:
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, ziel)


def _lauf(
    pruefe: Callable[[Treiber], None],
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
    ziel: str,
) -> None:
    t = Treiber(klasse, sperre, True)
    t.vorlauf(ziel, pruefe)
    _folge(t, pruefe, folge)


def _folge(
    t: Treiber,
    pruefe: Callable[[Treiber], None],
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
) -> None:
    zuletzt = t.sp.aufgaben[t.a.id].schritt
    t.in_folge = True
    for wahl, rolle, ausgabe, flag, idx in folge:
        t.schritt(wahl, rolle, ausgabe, flag, idx)
        jetzt = t.sp.aufgaben[t.a.id].schritt
        _EINTRITT[jetzt] += jetzt != zuletzt
        # A4m-2e (a): `umsetzung` nach `f-freigabe` in der Folge betreten.
        _VB["F5_folge"] += zuletzt == "f-freigabe" and jetzt == "umsetzung"
        if t.freigabe == "entscheidungen" and jetzt == "plankorrektur" != zuletzt:
            _VB["E_plankorrektur"] += 1  # A4m-2f: plankorrektur in der Folge betreten
        zuletzt = jetzt
        pruefe(t)


# A4m-2c0: Zwischenspeicher für den Vorlauf. Der Vorlauf hängt nur an (Ziel, Klasse, Sperre): er
# zieht nichts aus Hypothesis, nutzt keine Uhr, keinen Zufall und keine Umgebung (`vorwaerts(0,
# gut, False)` mit festen Werten, `FestUhr`, feste Zeitpunkte im `MemSpeicher`). Er wird je
# Schlüssel einmal mit ALLEN Regeln gerechnet; jede Regel merkt sich ihren eigenen Fehler im
# Aufbau und löst ihn im Fall SEINER Regel aus. Der Speicher gibt nie das gespeicherte Objekt
# heraus, nur eine tiefe Kopie. Nur die Hypothesis-Tests nutzen ihn, der Zählertest nicht.
@cache
def _vorlauf_gemerkt(
    ziel: str, klasse: Klasse, sperre: tuple[str, ...]
) -> tuple[Treiber, dict[str, tuple[Any, ...]]]:
    t = Treiber(klasse, sperre, True)
    fehler: dict[str, tuple[Any, ...]] = {}

    def pruefe_alle(treiber: Treiber) -> None:
        for name, pruefe in REGELN.items():
            if name not in fehler:
                try:
                    pruefe(treiber)
                except AssertionError as grund:
                    fehler[name] = grund.args

    t.vorlauf(ziel, pruefe_alle)
    return t, fehler


def _vorlauf_kopie(
    ziel: str, klasse: Klasse, sperre: tuple[str, ...]
) -> tuple[Treiber, dict[str, tuple[Any, ...]]]:
    t, fehler = _vorlauf_gemerkt(ziel, klasse, sperre)
    return copy.deepcopy(t), dict(fehler)


def _lauf_gemerkt(
    regel: str,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
    ziel: str,
) -> None:
    """Wie `_lauf` mit der Regel `regel`, der Vorlauf kommt aus dem Zwischenspeicher."""
    t, fehler = _vorlauf_kopie(ziel, klasse, sperre)
    if regel in fehler:
        raise AssertionError(*fehler[regel])
    _folge(t, REGELN[regel], folge)


def _alle_regeln(t: Treiber) -> None:
    for pruefe in REGELN.values():
        pruefe(t)


# A4m-2a: Schwellen „gehaltvoll“ (A4m-1): Zähler der Vorbedingung in einem festen Lauf.
_SCHWELLEN = {
    "R1": 10,
    "R5_anstieg": 10,
    "R7_entschieden": 10,
    "R8_aktiv": 10,
    "R9_pruefung": 10,
    "R10_plan_runde_ueber_0": 10,
    "R12": 10,
    "R6": 10,
    "R3": 10,
    "R2": 20,  # A4m-2c: doppelter Abstand zu den übrigen (gemessen 4737)
    "R4": 20,  # A4m-2c: gemessen 11403
    "R8_beendet": 20,  # A4m-2d: gemessen 4557
    "L1_mehrere_aktiv": 10,  # A4t-2: gemessen 3109 in zwei Läufen (Reserve weit über 2 ×)
    # A4j-2a2a-i2: gemessen W 2991, k7 148 (k7 = `befunde_aufbauen` mit falscher Runde, ergibt
    # nicht 0, sondern 148); Schwelle 500 liegt zwischen 2 × k7 und W / 2.
    "R10_pruef_runde_ueber_0": 500,
}
# A4m-2e: F1 bis F4 = im Vorlauf `fehler` erreicht, je Schlüssel einmal, Schwelle 10. F5_folge
# (umsetzung nach f-freigabe) und R1_abgelehnt (Annahme von f-freigabe durch eine Rolle unter
# Leitung abgelehnt) zählen in der Folge, Schwelle 10 (Phase 1b: bei 50 Beispielen mindestens 23
# und 26). Die Zurückweisungen an f-freigabe (`F_freigabe_zurueckgewiesen`) haben Schwelle 1.
# Diese Schwellen gelten nur für den eigenen `fehler`-Lauf; die obigen werden vor ihm geprüft.
_SCHWELLEN_FEHLER = {
    "F1": 10,
    "F2": 10,
    "F3": 10,
    "F4": 10,
    "F5_folge": 10,
    "R1_abgelehnt": 10,
    # Gemessen (phase1b-schwellen.md (b)): Minimum 2, 4 und 6 bei 25, 50 und 75 Beispielen; die
    # Schwelle 1 hält bei jeder gemessenen Zahl mit Reserve.
    "F_freigabe_zurueckgewiesen": 1,
}
_FEHLER_SCHLUESSEL = set(_SCHWELLEN_FEHLER)  # Zähler nur des Laufs
# A4m-2f: `entscheidungen` hat einen EIGENEN Lauf (Seed +6), 50 Beispiele, Mindestlänge 5 (A141,
# A142). Gemessen (1b-neu, drei Seeds, 50 Beispiele, kleinste Werte): E_betreten 50,
# E_plankorrektur 50, E_leitung_antworten 18, E_abgelehnt 52, R11_blind_lauf 372: Schwelle 10 trägt.
# E_leitung_leer_freigabe 6 bis 7 (Seed +6: 7), bei 25 Beispielen mindestens 2: Schwelle 1 (Vorbild
# A130), denn der Zweig schwankt stark (1b: 0 bis 48 je Beispielzahl). K3 (A220): derselbe Versuch
# (leere antworten durch Leitung oder höher) wird seit Programmregel 9 abgelehnt und heißt
# E_leer_abgelehnt; die Schwelle 1 bleibt (nicht neu gemessen, der Hauptagent misst im Treiberlauf).
_SCHWELLEN_ENTSCHEIDUNGEN = {
    "E_betreten": 10,
    "E_plankorrektur": 10,
    "E_leitung_antworten": 10,
    "E_leer_abgelehnt": 1,
    "E_abgelehnt": 10,
    "R11_blind_lauf": 10,
}
_ENTSCHEIDUNGEN_SCHLUESSEL = set(_SCHWELLEN_ENTSCHEIDUNGEN)  # Zähler nur des Laufs
_ZAEHL_BEISPIELE = 50
_ZAEHL_BEISPIELE_DEPLOY = 50  # A4m-2c: gemeinsamer Lauf für beide Deploy-Ziele
_ZAEHL_SEED = 20261209


# A4m-2a (Phase 2b): Die festen Läufe des Zählertests laufen NICHT über Hypothesis. Hypothesis
# mischt Zahlen und Zeichenketten aller geladenen Nicht-Standardbibliotheks-Module in seine
# Eingaben (providers._get_local_constants); der Zufallsstrom hing so vom Importstand des
# Prozesses ab (R12 66 gegen 6). Ein eigenes `random.Random` mit festem Seed hängt nur vom Seed ab.
def _zufallsausgabe(r: random.Random) -> dict[str, Any]:
    """Dieselben Wirkungswerte wie `ausgaben`; jedes Feld ist mit Wahrscheinlichkeit 1/2 da."""
    feld: dict[str, Callable[[], Any]] = {
        "bestanden": lambda: r.choice([True, True, True, False]),
        "belegt": lambda: r.choice([0, 0, 0, 0, 1, 2, 3]),
        "offen": lambda: r.choice([0, 0, 0, 0, 1, 2, 3]),
        "beantwortet": lambda: r.randint(0, 2),
        "offene_entscheidungen": lambda: r.randint(0, 2),
        "gescheitert": lambda: [
            (r.random() < 0.5, r.random() < 0.5) for _ in range(r.randint(0, 2))
        ],
        "funde": lambda: [r.choice(SPERR_KATEGORIEN) for _ in range(r.randint(0, 2))],
        "absicht": lambda: r.choice(ABSICHTEN),
    }
    return {k: erzeuge() for k, erzeuge in feld.items() if r.random() < 0.5}


def _zufallsfolge(r: random.Random) -> list[tuple[int, Rolle | None, dict[str, Any], bool, int]]:
    return [
        (
            r.randint(0, 10_000),
            r.choice(ROLLEN),
            _zufallsausgabe(r),
            r.random() < 0.5,
            r.randint(0, 10_000),
        )
        for _ in range(r.randint(0, 120))
    ]


def _fester_lauf(
    seed: int,
    sperren: list[tuple[str, ...]],
    ziele: list[str],
    beispiele: int = _ZAEHL_BEISPIELE,
) -> None:
    r = random.Random(seed)
    for n in range(beispiele):
        folge = _zufallsfolge(r)
        klasse = r.choice(list(Klasse))
        sperre = r.choice(sperren)
        ziel = r.choice(ziele)
        try:
            _lauf(_alle_regeln, folge, klasse, sperre, ziel)
        except AssertionError as fehler:
            fehler.add_note(f"fester Lauf seed={seed} Beispiel={n} {klasse} {sperre} {ziel}")
            raise


def test_zaehler_gehaltvolle_regeln() -> None:
    """Die Regeln, die der Treiber gehaltvoll erreicht, sind nicht leer wahr: zwei feste Läufe
    (eigenes `random.Random`, kein Hypothesis, daher unabhängig vom Importstand) zählen die
    Vorbedingungen als Differenz zum Stand davor, unabhängig von der Reihenfolge der Tests."""
    vorher = Counter(_VB)
    _fester_lauf(
        _ZAEHL_SEED,
        [(), ("datenbank",), ("deploy", "auth")],
        ["chat", "plan-freigabe", "umsetzung"],
    )
    _fester_lauf(_ZAEHL_SEED + 1, [("datenbank",), ("deploy", "auth")], ["befunde-offen"])
    _fester_lauf(
        _ZAEHL_SEED + 2, [(), ("datenbank",), ("deploy", "auth")], ["pull-request"]
    )  # A4m-2b: R3
    # A4m-2c: EIN gemeinsamer Lauf für beide Deploy-Ziele (R2, R4); Seed +3 gehört dem Test des
    # Zwischenspeichers.
    _fester_lauf(
        _ZAEHL_SEED + 4,
        [(), ("datenbank",), ("deploy", "auth")],
        ["deploy-integration", "deploy-live", "rueckblick"],  # A4m-2d: R8_beendet
        _ZAEHL_BEISPIELE_DEPLOY,
    )
    zu_klein = {
        k: _VB[k] - vorher[k] for k, grenze in _SCHWELLEN.items() if _VB[k] - vorher[k] < grenze
    }
    assert not zu_klein, f"Zähler unter der Schwelle: {zu_klein}"
    # A4m-2e: `fehler` hat einen EIGENEN Lauf mit eigenem Seed (F1 bis F4 im Vorlauf, F5_folge,
    # R1_abgelehnt, Zurückweisungen in der Folge). Er zählt in dieselben Zähler, daher: Stand
    # vorher sichern, Lauf, danach alle schon vorhandenen Schlüssel auf den Stand vorher zurück.
    # Es bleiben nur die neuen Schlüssel des Laufs; die alten Summen und Schwellen bleiben rein.
    vb0, ei0 = Counter(_VB), Counter(_EINTRITT)
    _fester_lauf(_ZAEHL_SEED + 5, [(), ("datenbank",), ("deploy", "auth")], ["fehler"])
    fehler_zu_klein = {
        k: _VB[k] - vb0[k] for k, g in _SCHWELLEN_FEHLER.items() if _VB[k] - vb0[k] < g
    }
    for zaehler, stand in ((_VB, vb0), (_EINTRITT, ei0)):
        for k in stand.keys() - _FEHLER_SCHLUESSEL:
            zaehler[k] = stand[k]
    assert not fehler_zu_klein, f"Fehler-Zähler unter der Schwelle: {fehler_zu_klein}"
    # A4m-2f: eigener Lauf für `entscheidungen`, gleiches Muster; die alten Schwellen und die
    # Fehler-Schwellen sehen ihn nicht.
    vb0, ei0 = Counter(_VB), Counter(_EINTRITT)
    _fester_lauf(_ZAEHL_SEED + 6, [(), ("datenbank",), ("deploy", "auth")], ["entscheidungen"])
    entsch_zu_klein = {
        k: _VB[k] - vb0[k] for k, g in _SCHWELLEN_ENTSCHEIDUNGEN.items() if _VB[k] - vb0[k] < g
    }
    for zaehler, stand in ((_VB, vb0), (_EINTRITT, ei0)):
        for k in stand.keys() - _ENTSCHEIDUNGEN_SCHLUESSEL:
            zaehler[k] = stand[k]
    assert not entsch_zu_klein, f"Entscheidungen-Zähler unter der Schwelle: {entsch_zu_klein}"


# A4m-2a: gemessen (Seed 1 und 2): bei 25 Beispielen hält R6 in beiden Läufen mindestens 20
# (47 und 39), bei 50 ebenso (124 und 37). 25 ist die kleinste gemessene Zahl, die Laufzeit der
# Datei bleibt unter 300 s. `test_regel` bleibt bei 200.
# A4k-0e (Messung 8b, neuer Treiberstrom nach A135): R6 bei 25 = 34/27, 30 = 12/30 (Seed 1 unter
# 20), 40 = 36/33, 50 = 99/30. 25 trägt nur zufällig, denn sein Nachbar 30 fällt durch. 40 ist
# die kleinste Zahl, deren nächstgrößerer gemessener Nachbar (50) ebenfalls trägt.
_BEISPIELE_BEFUNDE_OFFEN = 40


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_BEFUNDE_OFFEN, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
)
def test_regel_befunde_offen(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
) -> None:
    """A4m-2a: Startzustand `befunde` mit offenen Befunden (offen > 0), danach die Folge."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, "befunde-offen")


@pytest.mark.parametrize("wahl", [Wahl.BEHEBEN, Wahl.GEWOLLT])
def test_treiber_entscheidet_einen_offenen_befund(wahl: Wahl) -> None:
    """A4j-2a2b-2 Z3-3: Ausgabe `belegt` 0, `offen` 1: nach der Annahme bleibt der Schritt
    `befunde` und ein Satz ist offen. Nach `beheben` folgt `umsetzung`, nach `gewollt`
    `pull-request` (kette.py `_befunde`, Z.716–737)."""
    t, fehler = _vorlauf_kopie("befunde-offen", Klasse.NORMAL, ())
    gut = {"bestanden": True, "belegt": 0, "offen": 1, "beantwortet": 0}
    gut |= {"offene_entscheidungen": 0, "gescheitert": [], "funde": []}
    t.ereignisse, t.ereignis_namen = [], []
    for _ in range(2):  # lauf_begonnen, lauf_ergebnis (nimmt mit der Annahme an)
        t.vorwaerts(0, gut, False)
    runde = aktuelle_runde(t.sp.aufgaben[t.a.id], "befunde")
    laeufe = t.sp.laeufe(t.a.id)
    zustaende = [x.zustand for x in laeufe if x.schritt == "befunde" and x.runde == runde]
    assert zustaende[-1] is LaufZustand.ANGENOMMEN  # der befunde-Lauf der Runde ist angenommen
    assert not [x for x in laeufe if x.zustand in KETTE_AKTIV]  # kein Lauf aktiv (D:483)
    fp = t._offener_befund()
    assert fp != "0" * 16  # nach der Annahme steht ein offener Satz im Speicher
    assert t.sp.aufgaben[t.a.id].schritt == "befunde"  # vor der Entscheidung
    vorher = _VB["befund_entscheidung_angenommen"]
    ak, aid = Akteur(Rolle.LEITUNG), t.a.id
    t._ereignis(lambda: t.d.befund_entscheiden(ak, aid, fp, wahl, "G", NUTZER))
    assert _VB["befund_entscheidung_angenommen"] > vorher
    satz = next(x for x in t.sp.befunde(aid, runde) if x.fingerabdruck == fp)
    assert (satz.status, satz.entschieden_von) == (wahl.status, NUTZER)
    erwartet = "umsetzung" if wahl is Wahl.BEHEBEN else "pull-request"
    assert t.sp.aufgaben[aid].schritt == erwartet
    for pruefe in REGELN.values():  # R1 bis R12, darunter R9
        pruefe(t)
    assert not fehler


# A4m-2b: Beispielzahl von `test_regel_pull_request` (Messung im Beleg A4m-2b).
_BEISPIELE_PULL_REQUEST = 25


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_PULL_REQUEST, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
)
# A725: von Hypothesis gefunden (K8d Teil 2). Der Lauf `pull-request` schlägt fehl (Aktion
# `lauf_fehlgeschlagen`), danach meldet der Abgleich einen neuen Kopf (`pr_kopf_geaendert`).
@example(
    folge=[(1, None, {}, False, 0), (0, None, {}, False, 297), (0, None, {}, False, 218)],
    klasse=Klasse.UNBESTIMMT,
    sperre=(),
)
def test_regel_pull_request(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
) -> None:
    """A4m-2b: Startzustand `pull-request` (alle Befunde entschieden), danach die Folge."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, "pull-request")


# A4m-2c: Beispielzahl von `test_regel_deploy` (Messung im Beleg A4m-2c).
_BEISPIELE_DEPLOY = 30


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_DEPLOY, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
    ziel=st.sampled_from(["deploy-integration", "deploy-live"]),
)
def test_regel_deploy(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
    ziel: str,
) -> None:
    """A4m-2c: Startzustand `deploy-integration` oder `deploy-live` (Vorlauf über `pull-request`
    und `pr_gemergt`), danach die Folge; macht R2 und R4 gehaltvoll."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, ziel)


# A4m-2d: Beispielzahl von `test_regel_rueckblick`; gemessen: Abschlüsse bei 60 in Seed 1 und 2
# 39 und 38 (bei 30: 24 und 20, bei 40: 33 und 12, also ohne Reserve).
_BEISPIELE_RUECKBLICK = 60


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_RUECKBLICK, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
)
def test_regel_rueckblick(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
) -> None:
    """A4m-2d: Startzustand `rueckblick` (betreten: Lauf offen, Aufgabe aktiv); die Folge schließt
    die Aufgabe ab, `_r8` prüft dann, dass kein offener Lauf bleibt."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, "rueckblick")


# A4m-2e: Beispielzahl von `test_regel_fehler`, gemessen in Phase 1b (phase1b-schwellen.md (a)):
# bei 100 liegt die Ablehnung unter Leitung in beiden Seeds über der Marke 20 (a1 47 und 37, a2 89
# und 81); die Zahlen 60 und 40 fallen darunter. Laufzeit bei 100: rund 50 s, hingenommen.
_BEISPIELE_FEHLER = 100


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_FEHLER, deadline=None)
# Festes Gegenbeispiel für R1: ein ENTWICKLER gibt `f-freigabe` per `handergebnis` frei. Die
# Zufallssuche fand diesen Bruch nur in 3 von 5 Läufen (Beleg A4m-2e, Phase 2).
@example(
    folge=[(0, None, {}, False, 0), (0, Rolle.ENTWICKLER, {}, False, 0)],
    klasse=Klasse.UNBESTIMMT,
    sperre=(),
)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
)
def test_regel_fehler(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
) -> None:
    """A4m-2e: Startzustand Fehlerkette, `f-freigabe` BETRETEN (`fehler_melden`, F1 bis F4; die
    Forgejo-Attrappe ordnet die Issue-Nummer zu), danach die Folge mit zufälliger Rolle: dort
    fällt die Entscheidung über die Freigabe; macht R1 für `f-freigabe` gehaltvoll."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, "fehler")


# A4m-2f (A141, A142): Messung 1c: Mindestlänge 5, Marke (Entscheidungen betreten und eine
# Leitungsentscheidung angenommen) bei 50 Beispielen Seed 1/2: 24/23, Nachbar 80: 38/45;
# die Testfunktion kostet etwa +39 bis +42 s.
_BEISPIELE_ENTSCHEIDUNGEN = 50


@pytest.mark.parametrize("zeile", faelle("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln"))
@settings(max_examples=_BEISPIELE_ENTSCHEIDUNGEN, deadline=None)
@given(
    folge=FOLGEN_ENTSCHEIDUNGEN,
    klasse=st.sampled_from(list(Klasse)),
    sperre=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
)
def test_regel_entscheidungen(
    zeile: Zeile,
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]],
    klasse: Klasse,
    sperre: tuple[str, ...],
) -> None:
    """A4m-2f: Startzustand `entscheidungen` BETRETEN (eine offene Entscheidung, KI-Läufe mit
    Paket), danach die Folge mit zufälliger Rolle: dort fallen Antworten und Weiterleitung. Ein
    festes Gegenbeispiel gibt es nicht: der feste Fall von `fehler` (R1 an `f-freigabe`) lässt
    sich auf `entscheidungen` nicht übertragen, dort fehlt die Zurückweisung (A136)."""
    _lauf_gemerkt(zeile.name, folge, klasse, sperre, "entscheidungen")


# A4m-2c0: Belege für den Zwischenspeicher. Alle fünf Ziele der Hypothesis-Tests, alle Klassen,
# alle drei Sperren.
_SCHLUESSEL = [
    (ziel, klasse, sperre)
    for ziel in ("chat", "plan-freigabe", "umsetzung", "befunde-offen", "pull-request")
    for klasse in Klasse
    for sperre in ((), ("datenbank",), ("deploy", "auth"))
]


def _zustand(t: Treiber) -> tuple[Any, ...]:
    """Alle Zustandsfelder des Treibers als vergleichbarer Wert (nicht die Objektkennung)."""
    return (
        vars(t.sp),
        t.a,
        t.klassen,
        t.runden,
        t.ablehnung_veraenderte,
        t.ereignisse,
        t.r11_gesehen,
    )


def test_vorlauf_aus_zwischenspeicher_gleicht_frischem_vorlauf() -> None:
    """(a) Je (Ziel, Klasse, Sperre): Kopie aus dem Speicher == frisch gerechneter Vorlauf
    (Aufgaben, Läufe, Stand und die Merkfelder des Treibers); kein Regelfehler im Aufbau."""
    for ziel, klasse, sperre in _SCHLUESSEL:
        kopie, fehler = _vorlauf_kopie(ziel, klasse, sperre)
        frisch = Treiber(klasse, sperre, True)
        frisch.vorlauf(ziel, _alle_regeln)
        assert _zustand(kopie) == _zustand(frisch), (ziel, klasse, sperre)
        assert not fehler, (ziel, klasse, sperre, fehler)


def test_zwischenspeicher_bleibt_nach_ganzem_lauf_unveraendert() -> None:
    """(6) Der gespeicherte Zustand ist nach ganzen Läufen unverändert (Abzug vorher und nachher);
    der Speicher gibt eine Kopie heraus, nie das gespeicherte Objekt."""
    r = random.Random(_ZAEHL_SEED + 3)
    for ziel in ("chat", "plan-freigabe", "umsetzung", "befunde-offen", "pull-request"):
        schluessel = (ziel, Klasse.GROSS, ("deploy", "auth"))
        gespeichert = _vorlauf_gemerkt(*schluessel)[0]
        vorher = _zustand(copy.deepcopy(gespeichert))
        kopie = _vorlauf_kopie(*schluessel)[0]
        assert kopie is not gespeichert and kopie.sp is not gespeichert.sp
        _folge(kopie, _alle_regeln, _zufallsfolge(r) + _zufallsfolge(r))
        assert _vorlauf_gemerkt(*schluessel)[0] is gespeichert
        assert _zustand(gespeichert) == vorher, ziel
        # nicht leer wahr: der Lauf hat die Kopie wirklich verändert
        assert _zustand(kopie) != vorher, ziel


@settings(max_examples=200, deadline=None)
@given(folge=FOLGEN, klasse=st.sampled_from(list(Klasse)))
def test_kette_f_hat_keinen_chat(
    folge: list[tuple[int, Rolle | None, dict[str, Any], bool, int]], klasse: Klasse
) -> None:
    t = Treiber(klasse, (), False)
    for wahl, rolle, ausgabe, flag, idx in folge:
        t.schritt(wahl, rolle, ausgabe, flag, idx)
        for a in t.sp.aufgaben.values():
            if a.kette is Kette.FEHLER:
                assert a.schritt != "chat"


def test_r7_zweiter_kommentar_zum_selben_lauf_wird_zur_aenderung() -> None:
    """Die Zufallsfolgen erreichen `kommentar_aendern` nie (je Lauf höchstens eine Entscheidung);
    der Mechanismus aus R7 wird darum hier an Beispielen belegt."""
    t = Treiber(list(Klasse)[0], (), False)
    aid = t.a.id
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "k:1:a", {"lauf": 1}))
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "k:1:b", {"lauf": 1}))
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "k:2:a", {"lauf": 2}))
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "chatverlauf:1", {}))
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "chatverlauf:2", {}))
    t.d._outbox(aid, OutboxEintrag("kommentar_anlegen", "k:1:b", {"lauf": 1}))  # gleicher Schlüssel
    aktionen = [(z.schluessel, z.aktion) for z in t.sp.outbox_zeilen(aid)]
    assert aktionen == [
        ("k:1:a", "kommentar_anlegen"),
        ("k:1:b", "kommentar_aendern"),
        ("k:2:a", "kommentar_anlegen"),
        ("chatverlauf:1", "kommentar_anlegen"),
        ("chatverlauf:2", "kommentar_anlegen"),
    ]


def test_forgejo_attrappe_ordnet_issue_nr_nur_mit_outbox_zeile_zu() -> None:
    """Die Attrappe (A4m-2e) setzt `issue_nr` nur, wenn eine Outbox-Zeile `issue_anlegen` vorliegt;
    ohne die Zeile bleibt sie leer. Fällt die Hilfe weg oder ordnet sie sonst zu, fällt der Fall."""
    t = Treiber(Klasse.TRIVIAL, (), False)
    aid = t.a.id
    assert not any(z.aktion == "issue_anlegen" for z in t.sp.outbox_zeilen(aid))
    # Ohne Zeile: nichts zugeordnet.
    assert _forgejo_attrappe(t.sp, aid, 7) is False
    assert t.sp.aufgabe_sperren(aid).issue_nr is None
    # Mit Zeile: Nummer gesetzt, Aufgabe über die Nummer auffindbar.
    t.d._outbox(aid, OutboxEintrag("issue_anlegen", f"issue:{aid}"))
    assert _forgejo_attrappe(t.sp, aid, 7) is True
    assert t.sp.aufgabe_sperren(aid).issue_nr == 7
    assert t.sp.aufgabe_zu_issue(7) is not None
    # Eine gesetzte Nummer bleibt unberührt.
    assert _forgejo_attrappe(t.sp, aid, 8) is False
    assert t.sp.aufgabe_sperren(aid).issue_nr == 7


def test_r9_ergebnis_fuer_nicht_aktuellen_schritt_aendert_nichts() -> None:
    """T-002: `lauf_ergebnis` für einen Lauf, dessen Schritt nicht mehr der aktuelle ist, wird
    abgelehnt und lässt Aufgaben, Läufe, Outbox und Meldungen unverändert (R9). Der Fall stammt aus
    der Abnahme B1, wo ihn der Zufall fand."""
    t = Treiber(Klasse.TRIVIAL, (), False)
    aid = t.a.id
    fremd = "chat" if t.a.schritt != "chat" else "triage"
    lauf = t.sp.lauf_anlegen(
        Lauf(id=0, aufgabe_id=aid, schritt=fremd, art=LaufArt.KI, zustand=LaufZustand.LAEUFT)
    )
    vorher = _stand(t.sp)
    with pytest.raises(Abgelehnt, match="nicht aktuell"):
        t.d.lauf_ergebnis(aid, lauf.id, _ausgabe_mit_kopf(fremd, {}))
    assert _stand(t.sp) == vorher


def test_r9_annehmen_bei_wartender_chat_nachricht_bricht_sie_ab() -> None:
    """V-10 (P01), seit K8e (A726): Neben dem Entwurf im Ergebnis wartet eine neue Chat-Nachricht.
    Bis K8e wurde `annehmen` abgelehnt (A156: Lücke). Jetzt beendet die Annahme des Schritts
    `chat` (03 Z.84: „Nur dessen Annahme durch E+ gilt als Annahme des Schritts `chat`.“) die
    wartende Nachricht als `abgebrochen`, und der Treiber sieht keine Verletzung (R9, L1). Der
    Zufallsweg trifft diesen Zustand nie, darum stellt der Zusatz ihn gezielt her."""
    t = Treiber(Klasse.TRIVIAL, (), False)
    aid = t.a.id
    ak = Akteur(Rolle.ENTWICKLER)
    assert t.a.schritt == "chat"
    t._ereignis(lambda: t.d.chat_nachricht(ak, aid, "Text", nutzer=NUTZER))
    t._chat_antworten(aid)
    t._ereignis(lambda: t.d.chat_entwurf(ak, aid, _nutzer(Rolle.ENTWICKLER)))
    entwurf = t.laeufe()[-1]
    t._ereignis(lambda: t.d.lauf_begonnen(aid, entwurf.id, BEGINN))
    t._ereignis(lambda: t.d.lauf_ergebnis(aid, entwurf.id, voll("chat")))
    t._ereignis(lambda: t.d.chat_nachricht(ak, aid, "noch etwas", nutzer=NUTZER))
    nachricht = t.laeufe()[-1]
    assert (nachricht.schritt, nachricht.zustand) == ("chat:nachricht", LaufZustand.WARTEND)
    abgelehnt = _VB["R9_abgelehnt"]
    t._ereignis(lambda: t.d.annehmen(ak, aid, entwurf.id, _nutzer(Rolle.ENTWICKLER)))
    assert _VB["R9_abgelehnt"] == abgelehnt, "annehmen wurde abgelehnt"
    assert not t.ablehnung_veraenderte
    zustand = {x.id: x.zustand for x in t.laeufe()}
    assert zustand[entwurf.id] is LaufZustand.ANGENOMMEN
    assert zustand[nachricht.id] is LaufZustand.ABGEBROCHEN
    assert t.sp.aufgabe_sperren(aid).schritt == "triage"
    _r9(t)
    _lauf_je_aufgabe(t)


def _treiber_bei_befunde() -> Treiber:
    t = Treiber(Klasse.TRIVIAL, (), False)
    t.sp.aufgabe_speichern(replace(t.sp.aufgaben[t.a.id], schritt="befunde"))
    return t


def test_r9_sieht_den_befundbestand_ein_abgelehntes_ereignis_hinterlaesst_keinen_satz() -> None:
    """A4j-2a2a0b, Fall 1: ein Ereignis legt einen Satz an und wird danach abgelehnt. Der Dienst
    hat dafür keinen Weg (`befund_anlegen` steht nur in `_befunde_speichern`, danach wirft nichts
    `Abgelehnt`), darum die Transaktion des Speichers selbst. Rotproben: stellt `ereignis()` die
    Sätze nicht zurück, wird R9 rot (Fall 1); fehlt der fünfte Teil in `_stand`, bleibt es grün."""
    t = _treiber_bei_befunde()
    a = t.sp.aufgaben[t.a.id]

    def anlegen_dann_ablehnen() -> None:
        with t.sp.ereignis():
            befunde_aufbauen(t.sp, a, befunde_liste(1, 0))
            raise Abgelehnt("Probe")

    abgelehnt = _VB["R9_abgelehnt"]
    t._ereignis(anlegen_dann_ablehnen)
    assert _VB["R9_abgelehnt"] == abgelehnt + 1, "das Ereignis wurde nicht abgelehnt"
    assert not t.ablehnung_veraenderte


def test_speicher_nimmt_angelegte_saetze_bei_ablehnung_zurueck() -> None:
    """A4j-2a2a0b: die Transaktion des Speichers (03 §9) stellt `befund_saetze` bei einer Ausnahme
    wieder her. Rotprobe: stellt `ereignis()` sie nicht zurück, fällt dieser Fall (Fall 1 urteilt
    nur über R9)."""
    t = _treiber_bei_befunde()
    a = t.sp.aufgaben[t.a.id]
    with pytest.raises(Abgelehnt), t.sp.ereignis():
        befunde_aufbauen(t.sp, a, befunde_liste(1, 0))
        raise Abgelehnt("Probe")
    assert not t.sp.befund_saetze


def test_r9_abgelehntes_lauf_ergebnis_an_befunde_mit_aufbau_aendert_nichts() -> None:
    """A4j-2a2a0b, Fall 2: der Aufbau der Sätze liegt vor `vorher`. Das abgelehnte `lauf_ergebnis`
    (Lauf eines fremden Schritts) bleibt für R9 ohne Änderung, obwohl die Sätze nach dem Aufbau im
    Speicher stehen. Rotprobe: steht der Aufbau wieder im Lambda nach `vorher`, wird R9 rot."""
    t = _treiber_bei_befunde()
    aid = t.a.id
    lauf = t.sp.lauf_anlegen(
        Lauf(id=0, aufgabe_id=aid, schritt="triage", art=LaufArt.KI, zustand=LaufZustand.LAEUFT)
    )
    abgelehnt = _VB["R9_abgelehnt"]
    t._ereignis(
        lambda g: t.d.lauf_ergebnis(aid, lauf.id, g),
        lambda: t._ausgabe_fuer("befunde", {"belegt": 1}),
    )
    assert _VB["R9_abgelehnt"] == abgelehnt + 1, "lauf_ergebnis wurde nicht abgelehnt"
    assert t.sp.befund_saetze, "der Aufbau hat keine Sätze angelegt"
    assert not t.ablehnung_veraenderte


_TRIAGE_AUSGABEN = st.fixed_dictionaries(
    {
        "klasse": st.sampled_from([k.value for k in Klasse if k is not Klasse.UNBESTIMMT]),
        "begruendung": st.just("b"),
        "sperrliste": st.lists(st.sampled_from(SPERR), max_size=4),
        "unklarheiten": st.just([]),
    }
)


@settings(max_examples=200, deadline=None)
@given(
    folge=st.lists(
        st.tuples(_TRIAGE_AUSGABEN, st.lists(st.sampled_from(SPERR), max_size=2).map(tuple)),
        max_size=8,
    ),
    start=st.sampled_from([(), ("datenbank",), ("deploy", "auth")]),
    klasse=st.sampled_from(list(Klasse)),
)
def test_triage_kuerzt_die_sperrliste_nie_und_senkt_die_klasse_nie(
    folge: list[tuple[dict[str, Any], tuple[str, ...]]],
    start: tuple[str, ...],
    klasse: Klasse,
) -> None:
    """T-002 (A4f, A87): Über beliebige Folgen angenommener, schemagültiger `triage`-Ausgaben
    (auch mit `werkzeug_treffer`) ist die `sperrliste` nachher eine Obermenge von vorher, ohne
    Doppelte und mit der alten Liste als Anfang; die Klasse sinkt nie (R5)."""
    a = Aufgabe(id=1, schritt="triage", klasse=klasse, sperrliste=start)
    for ausgabe, treffer in folge:
        lauf = Lauf(
            id=1,
            aufgabe_id=1,
            schritt="triage",
            art=LaufArt.KI,
            zustand=LaufZustand.ANGENOMMEN,
            ausgabe=ausgabe,
        )
        felder = wirkung(a, lauf, KetteStand(werkzeug_treffer=treffer)).felder
        neu = tuple(felder["sperrliste"])
        assert neu[: len(a.sperrliste)] == a.sperrliste
        assert set(neu) >= set(a.sperrliste)
        assert len(neu) == len(set(neu))
        assert klassen_max(a.klasse, felder["klasse"]) is felder["klasse"]
        a = replace(a, schritt="triage", sperrliste=neu, klasse=felder["klasse"])
