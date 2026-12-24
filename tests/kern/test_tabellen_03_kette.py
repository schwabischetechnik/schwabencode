"""Tabellen aus 03 Zustandsmaschine als Testfälle: §2, §3, §4, §6, §7 und §8 (Bauauftrag §4.3).

Jede Zeile der Spec-Tabelle hat mindestens einen Fall mit der Kennung `zNN-…`. Die Erwartung wird
aus den Zellen der Zeile gelesen (Rollen, Arten, Spalten der Klassen, Anzahl der Arme); wo die
Spec nur Text kennt (Zeichnung des Laufzustands, Verhalten je Ereignis), steht sie im Test und
bindet sich über Zeilenname oder Zeilennummer an die Zeile. Eine neue Zeile ohne Handler ist rot.
"""

# ruff: noqa: B023  (die Lambdas laufen sofort in `_abgelehnt`, die Schleifenvariable ist gültig)
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.befund import Status, Wahl
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import (
    NIE_UEBERSPRINGEN,
    Aufgabe,
    Lauf,
    Stand,
    Wirkung,
    ebenen,
    eintritt,
    wirkung,
    zurueckweisung,
)
from schwabencode_kern.zustand import (
    AUFGABE_UEBERGAENGE,
    LAUF_UEBERGAENGE,
    SCHRITT_NACH_KENNUNG,
    SCHRITTE,
    Annahme,
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    Rolle,
    Vorgabe,
    aufgabe_uebergang_erlaubt,
    lauf_uebergang_erlaubt,
)
from tests.hilfen.ausgabe import nacharbeit, voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.commit import lauf_felder, mit_commit
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.speicher import NUTZER, MemHauptzweig, MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_handumsetzung import ausgestellt

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "chat:entwurf",
        "chat:nachricht",
        "diff-review:1",
        "diff-review:2",
        "erkundung",
        "f-sammeln",
        "f-ursache",
        "f-validieren",
        "f-wege",
        "plan-review",
        "planentwurf",
        "plankorrektur",
        "rueckblick",
        "triage",
        "umsetzung:1",
        "umsetzung:2",
        "umsetzung:n1",
    }
)

SPEC = "03-zustandsmaschine.md"
UE_ZUSTAND = "## 2. Zustände"
UE_HAUPT = "## 3. Hauptkette"
UE_FEHLER = "## 4. Fehlerkette"
UE_ENTSCH = "## 6. Menschliche Entscheidungen"
UE_KLASSE = "## 7. Klasse und Pflichtschritte"
UE_EREIGNIS = "## 8. Ereignisse von außen"

LESER = Akteur(Rolle.LESER)
ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)
ADMIN = Akteur(Rolle.ADMIN)
KOPF = "k" * 40
MERGE = "m" * 40


# --- Hilfen -------------------------------------------------------------------------------


_MIT_BESTANDEN = ("pruefungen", "deploy-integration", "deploy-live")
_WURZEL = Path(__file__).resolve().parents[2]


def _gemeinsam() -> dict[str, Any]:
    return {
        d.name.removesuffix(".schema.json"): json.loads(d.read_text(encoding="utf-8"))
        for d in (_WURZEL / "schritte" / "_gemeinsam").glob("*.schema.json")
    }


# Schritt-Ordner und Schein-Datei, aus denen die vollständige Grundausgabe eines Schritts kommt.
_SCHEIN_ORDNER = {"chat": "chat-entwurf"}


def _aufgeloest(kennung: str) -> dict[str, Any]:
    """Das AUFGELÖSTE Schema des Schritts (`$einbinden` → `_gemeinsam/`), auch mit Zusatz."""
    grund = kennung.partition(":")[0]
    ordner = _SCHEIN_ORDNER.get(grund, grund)
    roh = json.loads((_WURZEL / "schritte" / ordner / "schema.json").read_text(encoding="utf-8"))
    aufgeloest: dict[str, Any] = schema.aufloesen(roh, _gemeinsam())
    return aufgeloest


def _gueltig(kennung: str, ausgabe: dict[str, Any]) -> dict[str, Any]:
    assert schema.validieren(_aufgeloest(kennung), ausgabe) == [], kennung
    return ausgabe


def _schein_gueltig(schritt: str, datei: str, schema_schritt: str) -> dict[str, Any]:
    pfad = _WURZEL / "tests" / "hilfen" / "schein" / schritt / datei
    ausgabe: dict[str, Any] = json.loads(pfad.read_text(encoding="utf-8"))
    s = _aufgeloest(schema_schritt)
    assert schema.validieren(s, ausgabe) == [], (schritt, datei)
    return ausgabe


_SCHEIN_DATEI = {
    "plan-review": "kriterien.json",
    "diff-review": "wirkung.json",
    "f-validieren": "gesamt.json",  # beide Wege, Programmregel wege-arten (A255)
}


def _voll(kennung: str, **aender: Any) -> dict[str, Any]:
    """Vollständig schemagültige Ausgabe des Schritts `kennung` (auch mit Zusatz wie
    `audit:logik`), aus `tests/hilfen/schein/`. Ein Fall stellt nur das Feld ein, das er braucht
    (`aender`); die Eingabe bleibt schemagültig, geprüft gegen das aufgelöste Schema."""
    grund, _, zusatz = kennung.partition(":")
    ordner = _SCHEIN_ORDNER.get(grund, grund)
    if grund == "audit":
        datei = f"{zusatz or 'logik'}.json"
    else:
        datei = _SCHEIN_DATEI.get(grund, "antwort.json")
    if grund == "erkundung":  # die Schein-KI antwortet in zwei Teilen, das Schema gilt für beide
        basis = {
            **_schein_gueltig_teil(ordner, "begriffe.json"),
            **_schein_gueltig_teil(ordner, "bewertung.json"),
        }
    else:
        basis = _schein_gueltig_teil(ordner, datei)
    if grund == "f-ursache":  # 05 §10.F2: die Annahme verlangt einen gewählten Kandidaten
        basis["gewaehlt"] = 1
    return _gueltig(ordner, {**basis, **aender})


def _schein_gueltig_teil(ordner: str, datei: str) -> dict[str, Any]:
    pfad = _WURZEL / "tests" / "hilfen" / "schein" / ordner / datei
    teil: dict[str, Any] = json.loads(pfad.read_text(encoding="utf-8"))
    return teil


def _befunde_voll(belegt: int, offen: int) -> dict[str, Any]:
    """Ausgabe von `befunde` mit den Zahlen, die der Fall braucht; die Liste passt dazu."""
    return _voll("befunde", befunde=befunde_liste(belegt, offen), belegt=belegt, offen=offen)


def _gueltige_ausgabe(kennung: str) -> dict[str, Any]:
    """Schemagültige, bestandene Ausgabe (Schein-Antwort), geprüft gegen das aufgelöste Schema.

    deploy-*: nur `bestanden = true` wird angenommen (10 §3 Z.97–98, Lesart A)."""
    if kennung in _MIT_BESTANDEN:
        ausgabe = _voll(kennung, commit=KOPF if kennung == "pruefungen" else MERGE)
    else:
        ausgabe = _voll(kennung)
    s = _aufgeloest(kennung)
    assert schema.validieren(s, ausgabe) == [], kennung
    return ausgabe


def _annahme_ausgabe(kennung: str) -> dict[str, Any]:
    """Ausgabe für die Annahme von Hand, vollständig und schemagültig: `f-ursache` verlangt
    einen gewählten Kandidaten (05 §10.F2), `f-freigabe` den `weg` (05 §10.F5, Annahme A81)."""
    ausgabe = _voll(_unter(kennung))
    if kennung == "befunde":  # kein Satz trägt den Fingerabdruck der Schein-Liste: leere Liste
        ausgabe["befunde"] = befunde_liste(0, 0)
    s = _aufgeloest(kennung)
    assert schema.validieren(s, ausgabe) == [], kennung
    return ausgabe


def _fixplan_dazu(sp: MemSpeicher, a: Aufgabe) -> None:
    """Bei `f-freigabe` liegt der angenommene Lauf `f-validieren` mit dem Fixplan des Wegs
    `minimal` vor (schemagültig), sonst wird die Freigabe abgelehnt (A81)."""
    if a.schritt == "f-freigabe":
        ausgabe = _schein_gueltig("f-validieren", "minimal.json", "f-validieren")
        _lauf(sp, a, "f-validieren", LaufArt.KI, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)


def _eigene(sp: MemSpeicher, a: Aufgabe) -> list[Lauf]:
    """Die Läufe der Aufgabe ohne den vorbereiteten `f-validieren` (nur bei `f-freigabe`)."""
    vorbereitet = a.schritt == "f-freigabe"
    return [x for x in sp.laeufe(a.id) if not (vorbereitet and x.schritt == "f-validieren")]


def _params(
    ueberschrift: str, nr: int = 1, varianten: dict[int, tuple[str, ...]] | None = None
) -> list[Any]:
    """Ein Fall je Zeile, bei `varianten[zeilennr]` ein Fall je Variante (Kennung `zNN-…`)."""
    ergebnis = []
    for z in zeilen(SPEC, ueberschrift, nr):
        for v in (varianten or {}).get(z.nr, ("",)):
            ergebnis.append(pytest.param(z, v, id=zeile_id(z, v) if v else zeile_id(z)))
    return ergebnis


def _neu(projekt: Any = None) -> tuple[Dienst, MemSpeicher]:
    sp = MemSpeicher(projekt)
    return Dienst(sp, hauptzweig=MemHauptzweig(), ki_wege=KI_WEGE), sp


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    kette = Kette.FEHLER if schritt.startswith("f-") else Kette.HAUPT
    return sp.aufgabe_neu(Aufgabe(id=0, kette=kette, schritt=schritt, issue_nr=5, **kw))


def _lauf(
    sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, zustand: LaufZustand, **kw: Any
) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=kw.pop("runde", a.durchgang),
            **lauf_felder(schritt, kw),
        )
    )


def _a(schritt: str, **kw: Any) -> Aufgabe:
    kette = Kette.FEHLER if schritt.startswith("f-") else Kette.HAUPT
    return Aufgabe(id=1, kette=kette, schritt=schritt, issue_nr=5, **kw)


def _l(schritt: str, art: LaufArt = LaufArt.KI, **kw: Any) -> Lauf:
    zustand = kw.pop("zustand", LaufZustand.ANGENOMMEN)
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt=schritt,
        art=art,
        zustand=zustand,
        runde=kw.pop("runde", 0),
        **lauf_felder(schritt, kw),
    )


def _snap(sp: MemSpeicher) -> tuple[Any, ...]:
    return (
        dict(sp.aufgaben),
        {k: tuple(v) for k, v in sp.laeufe_je.items()},
        {k: tuple(v) for k, v in sp.outbox.items()},
        tuple(sp.meldungen),
    )


def _abgelehnt(sp: MemSpeicher, aufruf: Callable[[], object]) -> None:
    """Das Ereignis wird abgelehnt und hat nichts verändert (R9)."""
    vorher = _snap(sp)
    with pytest.raises(Abgelehnt):
        aufruf()
    assert _snap(sp) == vorher


def _rolle(zelle: str) -> Rolle:
    """Erste Rollenangabe `E+` oder `P+` einer Zelle."""
    treffer = re.search(r"([EP])\+", zelle)
    assert treffer, f"keine Rolle in {zelle!r}"
    return Rolle.ENTWICKLER if treffer.group(1) == "E" else Rolle.LEITUNG


def _darunter(rolle: Rolle) -> list[Akteur]:
    return [Akteur(r) for r in Rolle if r.rang < rolle.rang]


def _namen(zelle: str) -> list[str]:
    return re.findall(r"`([^`]+)`", zelle)


def _ohne(zelle: str) -> str:
    return zelle.replace("`", "")


# Unterlauf, unter dem ein Schritt von Hand oder per Lauf angelegt wird (03 §3 Unterläufe).
_UNTER = {
    "chat": "chat:entwurf",
    "umsetzung": "umsetzung:hand",
    "audit": "audit:logik",
    "diff-review": "diff-review:1",
}


def _unter(schritt: str) -> str:
    return _UNTER.get(schritt, schritt)


# --- §2 Zustände: Aufgabe -------------------------------------------------------------------


def _aufgabe_aktiv() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    assert a.zustand is AufgabeZustand.AKTIV
    ki = _bei(sp, "erkundung")
    d.lauf_starten(
        ENTW, ki.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber"
    )  # läuft durch die Kette, solange aktiv
    assert sp.laeufe(ki.id)[-1].zustand is LaufZustand.WARTEND


def _aufgabe_pausiert() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    d.pausieren(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT
    assert all(x.zustand is LaufZustand.ABGEBROCHEN for x in sp.laeufe(a.id))  # nichts läuft
    _abgelehnt(
        sp, lambda: d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    )
    d.fortsetzen(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV


def _aufgabe_abgeschlossen() -> None:
    d, sp = _neu()
    a = _bei(sp, "rueckblick")
    d.ueberspringen(ENTW, a.id, "Ende", nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGESCHLOSSEN
    assert any(z.aktion == "issue_schliessen" for z in sp.outbox[a.id])  # Issue geschlossen
    for aufruf in (
        lambda: d.pausieren(ENTW, a.id, nutzer="anna"),
        lambda: d.abbrechen(LEITUNG, a.id, "g", nutzer="anna"),
        lambda: d.fortsetzen(ENTW, a.id, nutzer="anna"),
    ):
        _abgelehnt(sp, aufruf)


def _aufgabe_abgebrochen() -> None:
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    _abgelehnt(sp, lambda: d.abbrechen(LEITUNG, a.id, " ", nutzer="anna"))  # mit Grund
    d.abbrechen(LEITUNG, a.id, "überholt", nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGEBROCHEN
    assert sp.aufgaben[a.id].pause_grund == ""  # A181: der Grund steht im Hinweis
    _abgelehnt(sp, lambda: d.fortsetzen(ENTW, a.id, nutzer="anna"))
    _abgelehnt(sp, lambda: d.abbrechen(LEITUNG, a.id, "nochmal", nutzer="anna"))


_AUFGABE_VERHALTEN: dict[str, Callable[[], None]] = {
    "aktiv": _aufgabe_aktiv,
    "pausiert": _aufgabe_pausiert,
    "abgeschlossen": _aufgabe_abgeschlossen,
    "abgebrochen": _aufgabe_abgebrochen,
}


@pytest.mark.parametrize(("z", "v"), _params(UE_ZUSTAND, 1))
def test_tab_aufgabenzustaende(z: Zeile, v: str) -> None:
    zustand = AufgabeZustand(z.name)
    ziele = {AufgabeZustand(x) for x in _namen(z.zellen[2])}  # „—“ heißt: keine
    assert AUFGABE_UEBERGAENGE[zustand] == ziele
    for nach in AufgabeZustand:
        assert aufgabe_uebergang_erlaubt(zustand, nach) == (nach in ziele)
    _AUFGABE_VERHALTEN[z.name]()


# --- §2 Zustände: Schrittlauf ---------------------------------------------------------------

# Zeichnung in der Spec (Pfeile), dort kein Tabellentext: wartend → laeuft/abgebrochen usw.
_LAUF_PFEILE: dict[str, set[str]] = {
    "wartend": {"laeuft", "abgebrochen"},
    "laeuft": {"ergebnis", "fehlgeschlagen", "abgebrochen"},
    "ergebnis": {"angenommen", "zurueckgewiesen", "fehlgeschlagen", "abgebrochen"},
}


def _lauf_wartend(d: Dienst, sp: MemSpeicher) -> Lauf:
    a = _bei(sp, "erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    return sp.laeufe(a.id)[-1]


def _lauf_verhalten(zustand: str) -> None:
    d, sp = _neu()
    if zustand == "wartend":
        assert _lauf_wartend(d, sp).zustand is LaufZustand.WARTEND  # in der Warteschlange
    elif zustand == "laeuft":
        lauf = _lauf_wartend(d, sp)
        assert d.lauf_begonnen(lauf.aufgabe_id, lauf.id, BEGINN)
        assert sp.laeufe(lauf.aufgabe_id)[-1].zustand is LaufZustand.LAEUFT
    elif zustand == "ergebnis":
        a = _bei(sp, "triage")  # Annahme durch Mensch: das Ergebnis wartet
        lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.LAEUFT)
        d.lauf_ergebnis(a.id, lauf.id, _voll("triage", klasse="normal"))
        assert sp.laeufe(a.id)[-1].zustand is LaufZustand.ERGEBNIS
        assert sp.aufgaben[a.id].schritt == "triage"
    elif zustand == "angenommen":
        a = _bei(sp, "triage")
        lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=_voll("triage"))
        d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ANGENOMMEN
        assert sp.aufgaben[a.id].schritt == "erkundung"  # die Kette geht weiter
    elif zustand == "zurueckgewiesen":
        a = _bei(sp, "triage")
        lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS)
        d.zurueckweisen(ENTW, a.id, "zu knapp", nutzer="anna", lauf_id=lauf.id)
        neu = sp.laeufe(a.id)[0]
        assert (neu.zustand, neu.grund) == (LaufZustand.ZURUECKGEWIESEN, "zu knapp")
        assert sp.aufgaben[a.id].schritt == "triage"
    elif zustand == "fehlgeschlagen":
        lauf = _lauf_wartend(d, sp)
        d.lauf_begonnen(lauf.aufgabe_id, lauf.id, BEGINN)
        d.lauf_fehlgeschlagen(lauf.aufgabe_id, lauf.id, "Zeit")
        neu = sp.laeufe(lauf.aufgabe_id)[0]
        assert (neu.zustand, neu.fehler, neu.grund) == (LaufZustand.FEHLGESCHLAGEN, "Zeit", "")
    else:
        assert zustand == "abgebrochen"
        lauf = _lauf_wartend(d, sp)  # wartend und laufend: Pause beendet beide
        d.pausieren(ENTW, lauf.aufgabe_id, nutzer="anna")
        assert sp.laeufe(lauf.aufgabe_id)[0].zustand is LaufZustand.ABGEBROCHEN
        b = _bei(sp, "erkundung")
        d.lauf_starten(ENTW, b.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
        d.lauf_begonnen(b.id, sp.laeufe(b.id)[0].id, BEGINN)
        d.pausieren(ENTW, b.id, nutzer="anna")
        assert sp.laeufe(b.id)[0].zustand is LaufZustand.ABGEBROCHEN


@pytest.mark.parametrize(("z", "v"), _params(UE_ZUSTAND, 2))
def test_tab_laufzustaende(z: Zeile, v: str) -> None:
    zustand = LaufZustand(z.name)
    ziele = {LaufZustand(x) for x in _LAUF_PFEILE.get(z.name, set())}
    assert LAUF_UEBERGAENGE[zustand] == ziele  # Endzustände: leer, sie sind endgültig
    for nach in LaufZustand:
        assert lauf_uebergang_erlaubt(zustand, nach) == (nach in ziele)
    text = (
        __import__("pathlib").Path(__file__).resolve().parents[2] / "docs" / "spec" / SPEC
    ).read_text(encoding="utf-8")
    assert z.name in text.split("```")[1]  # der Zustand kommt in der Zeichnung vor
    _lauf_verhalten(z.name)
    if zustand not in _LAUF_PFEILE:  # Endzustand: auf einen weiteren Wechsel folgt ein neuer Lauf
        d, sp = _neu()
        a = _bei(sp, "erkundung")
        lauf = _lauf(sp, a, "erkundung", LaufArt.KI, zustand)
        _abgelehnt(sp, lambda: d.lauf_fehlgeschlagen(a.id, lauf.id, "x"))
        assert d.lauf_begonnen(a.id, lauf.id, BEGINN) is False


def test_tab_laufzustaende_alle_zustaende_stehen_in_der_tabelle() -> None:
    assert {z.name for z in zeilen(SPEC, UE_ZUSTAND, 2)} == {s.value for s in LaufZustand}
    assert {z.name for z in zeilen(SPEC, UE_ZUSTAND, 1)} == {s.value for s in AufgabeZustand}


# --- §3 Hauptkette und §4 Fehlerkette: Katalog ----------------------------------------------

_VORGABE = {
    "ki": Vorgabe.KI,
    "mensch": Vorgabe.MENSCH,
    "programm": Vorgabe.PROGRAMM,
    "je Projekt": Vorgabe.JE_PROJEKT,
    "nie von selbst": Vorgabe.NIE,
}


def _annahme_aus(zelle: str) -> Annahme:
    if zelle == "automatisch":
        return Annahme.AUTOMATISCH
    if zelle.startswith("Mensch E+"):
        return Annahme.MENSCH_EPLUS
    if zelle.startswith("Mensch P+"):
        return Annahme.MENSCH_PPLUS
    if zelle.startswith("automatisch, bei offenen Fällen Mensch E+"):
        return Annahme.AUTOMATISCH_ODER_EPLUS
    if zelle.startswith("automatisch durch beobachteten Merge"):
        return Annahme.DURCH_MERGE
    raise AssertionError(f"unbekannte Annahme {zelle!r}")


def _arten_aus(zelle: str) -> frozenset[LaufArt]:
    return frozenset(LaufArt(x.strip()) for x in zelle.split(","))


def _katalog(z: Zeile, ueberschrift: str) -> None:
    nr, kennung, titel, ausfuehrer, vorgabe, annahme = (_ohne(c) for c in z.zellen)
    st = SCHRITT_NACH_KENNUNG[kennung]
    assert st.nr == nr
    assert st.titel == re.sub(r" \(.*\)$", "", titel)
    assert st.ausfuehrer == _arten_aus(ausfuehrer)
    assert st.vorgabe is _VORGABE[vorgabe]
    assert st.annahme is _annahme_aus(annahme)
    kette = Kette.FEHLER if nr.startswith("F") else Kette.HAUPT
    assert st.kette is kette
    # Reihenfolge und Vollständigkeit des Katalogs: Zeile i ist Schritt i der Kette.
    in_kette = [s.kennung for s in SCHRITTE if s.kette is kette]
    assert in_kette == [_ohne(r.zellen[1]) for r in zeilen(SPEC, ueberschrift)]
    assert in_kette[z.nr - 1] == kennung


def _vorgabe_lauf(z: Zeile) -> None:
    kennung, vorgabe = _ohne(z.zellen[1]), _ohne(z.zellen[4])
    st = SCHRITT_NACH_KENNUNG[kennung]
    stand = Stand(integration_automatisch=True)
    w = eintritt(_a(kennung), stand)
    laeufe = [(n.schritt.split(":")[0], n.art) for n in w.neue_laeufe]
    if kennung == "chat":  # §8 Vorgabe-Läufe: kein Lauf beim Erreichen, jede Nachricht ein Lauf
        assert w == Wirkung()
    elif vorgabe == "ki":
        assert laeufe and all(x == (kennung, LaufArt.KI) for x in laeufe)
    elif vorgabe == "programm":
        assert laeufe == [(kennung, LaufArt.PROGRAMM)]
    elif vorgabe == "mensch":
        assert not w.neue_laeufe
        art = {"plan-freigabe": "freigabe_offen", "f-freigabe": "freigabe_offen"}.get(
            kennung, "entscheidung_offen" if kennung == "entscheidungen" else "handarbeit_offen"
        )
        rolle = Rolle.LEITUNG if st.annahme is Annahme.MENSCH_PPLUS else Rolle.ENTWICKLER
        assert [(b.art, b.rolle) for b in w.benachrichtigungen] == [(art, rolle)]
    elif vorgabe == "je Projekt":  # nur Lauf, wenn `integration_automatisch`, sonst `deploy_bereit`
        assert laeufe == [(kennung, LaufArt.PROGRAMM)]
        aus = eintritt(_a(kennung), Stand(integration_automatisch=False))
        assert not aus.neue_laeufe
        assert [(b.art, b.rolle) for b in aus.benachrichtigungen] == [
            ("deploy_bereit", Rolle.ENTWICKLER)
        ]
    else:
        assert vorgabe == "nie von selbst"
        assert w == Wirkung()


def _ausfuehrer_pruefen(z: Zeile) -> None:
    kennung, erlaubt = _ohne(z.zellen[1]), _arten_aus(_ohne(z.zellen[3]))
    unter = _unter(kennung)
    # `umsetzung:hand` entsteht nur über handergebnis (K7, A295); gestartet wird `umsetzung:1`.
    start = "umsetzung:1" if kennung == "umsetzung" else unter
    for art in (LaufArt.KI, LaufArt.PROGRAMM):
        d, sp = _neu()
        a = _bei(sp, kennung, kopf_commit=KOPF)
        _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=KOPF)
        if kennung in ("chat", "deploy-integration", "deploy-live"):
            # Hier gilt chat_entwurf bzw. deploy_ausloesen, nicht lauf_starten (03 §8).
            _abgelehnt(
                sp,
                lambda: d.lauf_starten(
                    LEITUNG, a.id, art, nutzer="anna", modellprofil="schreiber", kennung=start
                ),
            )
            continue
        if art in erlaubt:
            d.lauf_starten(
                LEITUNG, a.id, art, nutzer="anna", modellprofil="schreiber", kennung=start
            )
            assert sp.laeufe(a.id)[-1].art is art
        else:
            _abgelehnt(
                sp,
                lambda: d.lauf_starten(
                    LEITUNG, a.id, art, nutzer="anna", modellprofil="schreiber", kennung=start
                ),
            )
    d, sp = _neu()
    a = _bei(sp, kennung, kopf_commit=KOPF)
    _fixplan_dazu(sp, a)
    if kennung == "chat":
        a = d.aufgabe_anlegen(ENTW, "anna")
        chat_nachricht_beantwortet(d, sp, a, "x")
        d.chat_entwurf(ENTW, a.id, nutzer="anna")  # Art ki
        assert sp.laeufe(a.id)[-1].art is LaufArt.KI
        assert LaufArt.KI in erlaubt
        d2, sp2 = _neu()
        b = d2.aufgabe_anlegen(ENTW, "anna")
        d2.handergebnis(LEITUNG, b.id, _voll("chat"), nutzer="anna")  # Art mensch
        assert sp2.laeufe(b.id)[0].art is LaufArt.MENSCH
    elif LaufArt.MENSCH in erlaubt:
        commit = KOPF if kennung == "umsetzung" else ""  # 05 §10.8: jeder umsetzung-Lauf hat einen
        d.handergebnis(
            LEITUNG,
            a.id,
            mit_commit(_annahme_ausgabe(kennung), commit),
            nutzer="anna",
            kennung=unter,
            # K7 (A293): von Hand nur mit Beleg; Zweig und Beweise prüft test_handumsetzung.
            handcommit=ausgestellt(sp.aufgaben[a.id], KOPF) if kennung == "umsetzung" else None,
        )
        assert _eigene(sp, a)[0].art is LaufArt.MENSCH  # Folgelauf kann danach hinzukommen
    else:
        _abgelehnt(
            sp,
            lambda: d.handergebnis(
                LEITUNG, a.id, _annahme_ausgabe(kennung), nutzer="anna", kennung=unter
            ),
        )
    if kennung in ("deploy-integration", "deploy-live"):
        assert erlaubt == {LaufArt.PROGRAMM}  # nur über deploy_ausloesen (Art programm)


def _annahme_pruefen(z: Zeile) -> None:
    kennung, zelle = _ohne(z.zellen[1]), _ohne(z.zellen[5])
    annahme = _annahme_aus(zelle)
    st = SCHRITT_NACH_KENNUNG[kennung]
    unter = _unter(kennung)
    art = (
        LaufArt.PROGRAMM
        if st.vorgabe in (Vorgabe.PROGRAMM, Vorgabe.JE_PROJEKT, Vorgabe.NIE)
        else LaufArt.KI
    )
    if annahme in (Annahme.MENSCH_EPLUS, Annahme.MENSCH_PPLUS):
        mind = _rolle(zelle)
        art = LaufArt.MENSCH if st.ausfuehrer == {LaufArt.MENSCH} else LaufArt.KI
        for ak in (*_darunter(mind), Akteur(mind)):
            d, sp = _neu()
            a = _bei(sp, kennung)
            _fixplan_dazu(sp, a)
            lauf = _lauf(sp, a, unter, art, LaufZustand.ERGEBNIS, ausgabe=_annahme_ausgabe(kennung))
            if ak.rolle is not None and ak.rolle.rang < mind.rang:
                _abgelehnt(sp, lambda: d.annehmen(ak, a.id, lauf.id, nutzer="anna"))
            else:
                d.annehmen(ak, a.id, lauf.id, nutzer="anna")
                assert _eigene(sp, a)[0].zustand is LaufZustand.ANGENOMMEN
        return
    # `umsetzung:hand` meldet nur ein Mensch (1b, A709): Geprüft wird die automatische Annahme
    # am KI-Weg `umsetzung:1` mit einem Plan aus einem Schritt.
    if kennung == "umsetzung":
        unter = "umsetzung:1"
    d, sp = _neu()
    plan = {"plan": {"ziel": "z", "schritte": [{"nr": 1}]}} if kennung == "umsetzung" else {}
    a = _bei(sp, kennung, kopf_commit=KOPF, merge_commit=MERGE, **plan)
    ausgabe = _gueltige_ausgabe(unter)
    lauf = _lauf(sp, a, unter, art, LaufZustand.LAEUFT, ausgabe=ausgabe)
    _abgelehnt(sp, lambda: d.annehmen(LEITUNG, a.id, lauf.id, nutzer="anna"))  # läuft automatisch
    if annahme is Annahme.AUTOMATISCH:
        d.lauf_ergebnis(a.id, lauf.id, mit_commit(ausgabe, KOPF if kennung == "umsetzung" else ""))
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ANGENOMMEN
    elif annahme is Annahme.DURCH_MERGE:
        d.lauf_ergebnis(a.id, lauf.id, ausgabe)
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ERGEBNIS  # wartet auf den Merge
        d.pr_gemergt(
            a.id, MERGE, ausgabe["pr_nr"], kopf=sp.aufgaben[a.id].kopf_commit
        )  # dieselbe Nummer wie im Ergebnis des Laufs
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ANGENOMMEN
        assert sp.aufgaben[a.id].schritt == "deploy-integration"
    else:
        assert annahme is Annahme.AUTOMATISCH_ODER_EPLUS
        (f1,) = befunde_aufbauen(sp, a, befunde_liste(0, 1), mit_stati=True)
        d.lauf_ergebnis(a.id, lauf.id, _befunde_voll(0, 1))  # offener Fall
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ANGENOMMEN
        assert sp.aufgaben[a.id].schritt == "befunde"
        assert [m.art for _, m in sp.meldungen] == ["entscheidung_offen"]
        _abgelehnt(sp, lambda: d.befund_entscheiden(LESER, a.id, f1, Wahl.GEWOLLT, "g", "u"))
        d.befund_entscheiden(ENTW, a.id, f1, Wahl.GEWOLLT, "g", "u")  # Mensch E+
        assert sp.aufgaben[a.id].schritt == "pull-request"
        d2, sp2 = _neu()
        b = _bei(sp2, kennung)
        l2 = _lauf(sp2, b, kennung, LaufArt.PROGRAMM, LaufZustand.LAEUFT)
        d2.lauf_ergebnis(b.id, l2.id, _befunde_voll(0, 0))  # sonst automatisch
        assert sp2.aufgaben[b.id].schritt == "pull-request"


@pytest.mark.parametrize(("z", "v"), _params(UE_HAUPT, 1))
def test_tab_hauptkette_katalog(z: Zeile, v: str) -> None:
    _katalog(z, UE_HAUPT)


@pytest.mark.parametrize(("z", "v"), _params(UE_HAUPT, 1))
def test_tab_hauptkette_vorgabe(z: Zeile, v: str) -> None:
    _vorgabe_lauf(z)


@pytest.mark.parametrize(("z", "v"), _params(UE_HAUPT, 1))
def test_tab_hauptkette_ausfuehrer(z: Zeile, v: str) -> None:
    _ausfuehrer_pruefen(z)


@pytest.mark.parametrize(("z", "v"), _params(UE_HAUPT, 1))
def test_tab_hauptkette_annahme(z: Zeile, v: str) -> None:
    _annahme_pruefen(z)


@pytest.mark.parametrize(("z", "v"), _params(UE_FEHLER, 1))
def test_tab_fehlerkette_katalog(z: Zeile, v: str) -> None:
    _katalog(z, UE_FEHLER)


@pytest.mark.parametrize(("z", "v"), _params(UE_FEHLER, 1))
def test_tab_fehlerkette_vorgabe(z: Zeile, v: str) -> None:
    _vorgabe_lauf(z)


@pytest.mark.parametrize(("z", "v"), _params(UE_FEHLER, 1))
def test_tab_fehlerkette_ausfuehrer(z: Zeile, v: str) -> None:
    _ausfuehrer_pruefen(z)


@pytest.mark.parametrize(("z", "v"), _params(UE_FEHLER, 1))
def test_tab_fehlerkette_annahme(z: Zeile, v: str) -> None:
    _annahme_pruefen(z)


def test_tab_fehlerkette_geht_in_schritt_8_weiter() -> None:
    """Unter der Tabelle: F5 führt in `umsetzung`, die Schritte 0 bis 7 entfallen."""
    ausgabe = _annahme_ausgabe("f-freigabe")  # A81: ohne Fixplan zum `weg` gibt es keine Wirkung
    stand = Stand(fixplaene={"minimal": {"schritte": ["fix"]}})
    w = wirkung(_a("f-freigabe"), _l("f-freigabe", LaufArt.MENSCH, ausgabe=ausgabe), stand)
    assert w.felder["schritt"] == "umsetzung"
    f = _a("f-sammeln")
    assert f.kette is Kette.FEHLER


# --- §3 Unterläufe --------------------------------------------------------------------------


def _unter_chat() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Bitte Login bauen")
    n = sp.laeufe(a.id)[-1]
    # 03 Z.84: Art ki; nach der Antwort automatisch angenommen.
    assert (n.schritt, n.art, n.zustand) == (
        "chat:nachricht",
        LaufArt.KI,
        LaufZustand.ANGENOMMEN,
    )
    assert not sp.outbox[a.id]  # ohne Forgejo-Kommentar
    assert wirkung(sp.aufgaben[a.id], n, Stand()) == Wirkung()  # ohne Wirkung auf die Kette
    assert sp.aufgaben[a.id].schritt == "chat"
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    e = sp.laeufe(a.id)[-1]
    assert e.schritt == "chat:entwurf"
    d.lauf_begonnen(a.id, e.id, BEGINN)
    d.lauf_ergebnis(a.id, e.id, _voll("chat"))
    assert sp.aufgaben[a.id].schritt == "chat"  # das Ergebnis allein ändert nichts
    _abgelehnt(sp, lambda: d.annehmen(LESER, a.id, e.id, nutzer="anna"))
    d.annehmen(ENTW, a.id, e.id, nutzer="anna")  # nur die Annahme des Entwurfs durch E+ gilt
    assert sp.aufgaben[a.id].schritt == "triage"


def _kein_umsetzung(w: Wirkung) -> bool:
    return not [n for n in w.neue_laeufe if n.schritt.startswith("umsetzung")]


def _unter_umsetzung() -> None:
    a = _a("umsetzung")
    w = wirkung(a, _l("umsetzung:1"), Stand(planschritte=3))
    assert [n.schritt for n in w.neue_laeufe] == ["umsetzung:2"] and not w.felder
    w = wirkung(a, _l("umsetzung:3", commit="c" * 40), Stand(planschritte=3))
    assert w.felder["schritt"] == "pruefungen" and _kein_umsetzung(w)
    n = _a("umsetzung", nacharbeit=nacharbeit(2))
    assert [x.schritt for x in wirkung(n, _l("umsetzung:n1"), Stand()).neue_laeufe] == [
        "umsetzung:n2"
    ]
    assert (
        wirkung(n, _l("umsetzung:n2", commit="c" * 40), Stand()).felder["schritt"] == "pruefungen"
    )
    hand = wirkung(a, _l("umsetzung:hand", LaufArt.MENSCH, commit=KOPF), Stand(planschritte=3))
    assert hand.felder["schritt"] == "pruefungen" and _kein_umsetzung(hand)  # deckt alle ab
    # Nacheinander: vom Plan kommt erst Lauf 1, Lauf 2 erst nach Annahme von 1; Aufgabe.schritt
    # trägt dabei immer die Kennung ohne Zusatz.
    d, sp = _neu()
    f = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1, 2]})
    d.handergebnis(LEITUNG, f.id, _voll("plan-freigabe"), nutzer="anna")
    assert [x.schritt for x in sp.laeufe(f.id) if x.art is LaufArt.KI] == ["umsetzung:1"]
    erster = sp.laeufe(f.id)[-1]
    d.lauf_begonnen(f.id, erster.id, BEGINN)
    d.lauf_ergebnis(f.id, erster.id, mit_commit(_voll("umsetzung"), KOPF))
    assert sp.laeufe(f.id)[-1].schritt == "umsetzung:2"
    assert sp.aufgaben[f.id].schritt == "umsetzung"


def _unter_audit() -> None:
    d, sp = _neu()
    a = _bei(sp, "audit")
    d.pausieren(ENTW, a.id, nutzer="anna")
    d.fortsetzen(ENTW, a.id, nutzer="anna")  # Eintritt: alle Ebenen zugleich in die Warteschlange
    namen = ["audit:db", "audit:logik", "audit:effizienz", "audit:redundanz", "audit:security"]
    namen.append("audit:slop")
    laeufe = [x for x in sp.laeufe(a.id) if x.zustand is LaufZustand.WARTEND]
    assert [x.schritt for x in laeufe] == namen
    assert sp.aufgaben[a.id].schritt == "audit"  # Kennung ohne Zusatz
    for i, lauf in enumerate(laeufe):
        assert sp.aufgaben[a.id].schritt == "audit"  # erst mit dem letzten angenommenen weiter
        d.lauf_begonnen(a.id, lauf.id, BEGINN)
        d.lauf_ergebnis(a.id, lauf.id, _voll(lauf.schritt))
        assert (sp.aufgaben[a.id].schritt == "diff-review") == (i == len(laeufe) - 1)
    # Läufe früherer Durchgänge zählen nicht für die aktuelle Runde.
    neu = _a("audit", klasse=Klasse.TRIVIAL, durchgang=1)
    alt = _l("audit:logik", runde=0)
    assert not wirkung(neu, _l("audit:slop", runde=1), Stand(laeufe=(alt,))).felder


def _unter_diff_review() -> None:
    for a, arme in (
        (_a("diff-review"), ["diff-review:1"]),
        (_a("diff-review", klasse=Klasse.GROSS), ["diff-review:1", "diff-review:2"]),
        (_a("diff-review", sperrliste=("auth",)), ["diff-review:1", "diff-review:2"]),
    ):
        w = eintritt(a, Stand())  # alle Arme zugleich in die Warteschlange
        assert [n.schritt for n in w.neue_laeufe] == arme
        assert all(n.art is LaufArt.KI for n in w.neue_laeufe)
        erste = [_l(x) for x in arme]
        assert wirkung(a, erste[-1], Stand(laeufe=tuple(erste[:-1]))).felder["schritt"] == "befunde"
        if len(arme) > 1:
            assert not wirkung(a, erste[0], Stand()).felder  # der zweite Arm fehlt noch
    d, sp = _neu()
    g = _bei(sp, "diff-review", klasse=Klasse.GROSS)
    d.pausieren(ENTW, g.id, nutzer="anna")
    d.fortsetzen(ENTW, g.id, nutzer="anna")
    assert [x.schritt for x in sp.laeufe(g.id) if x.zustand is LaufZustand.WARTEND] == [
        "diff-review:1",
        "diff-review:2",
    ]


_UNTERLAEUFE: dict[str, Callable[[], None]] = {
    "chat": _unter_chat,
    "umsetzung": _unter_umsetzung,
    "audit": _unter_audit,
    "diff-review": _unter_diff_review,
}


@pytest.mark.parametrize(("z", "v"), _params(UE_HAUPT, 2))
def test_tab_unterlaeufe(z: Zeile, v: str) -> None:
    assert z.name in SCHRITT_NACH_KENNUNG
    _UNTERLAEUFE[z.name]()


# --- §6 Menschliche Entscheidungen ----------------------------------------------------------


def _entsch_befund() -> None:
    for ak in _darunter(Rolle.ENTWICKLER):
        d, sp = _neu()
        a = _bei(sp, "befunde", durchgang=1)
        _lauf(
            sp,
            a,
            "befunde",
            LaufArt.PROGRAMM,
            LaufZustand.ANGENOMMEN,
            ausgabe=voll("befunde", belegt=0, offen=2),
        )
        _abgelehnt(sp, lambda: d.befund_entscheiden(ak, a.id, "0" * 16, Wahl.BEHEBEN, "", "u"))
    d, sp = _neu()
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, 2)
    f1, f2 = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=2, befunde=liste)
    _lauf(sp, a, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.befund_entscheiden(ENTW, a.id, f1, Wahl.GEWOLLT, "g", "u")  # nur ein Fall entschieden
    assert sp.aufgaben[a.id].schritt == "befunde"
    d.befund_entscheiden(ENTW, a.id, f2, Wahl.GEWOLLT, "g", "u")  # alle entschieden: Wirkung erneut
    assert sp.aufgaben[a.id].schritt == "pull-request"
    d, sp = _neu()
    b = _bei(sp, "befunde", durchgang=1)
    g1, g2 = befunde_aufbauen(sp, b, liste, mit_stati=True)
    _lauf(sp, b, "befunde", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.befund_entscheiden(ENTW, b.id, g1, Wahl.BEHEBEN, "", "u")  # „beheben“ setzt belegt
    d.befund_entscheiden(ENTW, b.id, g2, Wahl.GEWOLLT, "g", "u")
    assert (sp.aufgaben[b.id].schritt, len(sp.aufgaben[b.id].nacharbeit)) == ("umsetzung", 1)
    assert {x.fingerabdruck: x.status for x in sp.befunde(b.id, 1)}[g1] is Status.BELEGT
    # Jede Auswahl wird als Kommentar festgehalten.
    assert any(z.aktion.startswith("kommentar") for z in sp.outbox[b.id])
    t = _bei(sp, "triage")
    _abgelehnt(sp, lambda: d.befund_entscheiden(ENTW, t.id, f1, Wahl.GEWOLLT, "g", "u"))


def _grenze_bei(sp: MemSpeicher, schritt: str) -> Aufgabe:
    a = _bei(sp, schritt, pruef_runde=3, durchgang=1, kopf_commit=KOPF)
    if schritt == "befunde":
        liste = befunde_liste(2, 0)
        befunde_aufbauen(sp, a, liste, mit_stati=True)
        _lauf(
            sp,
            a,
            "befunde",
            LaufArt.PROGRAMM,
            LaufZustand.ANGENOMMEN,
            ausgabe=voll("befunde", belegt=2, offen=0, befunde=liste),
        )
    else:
        _lauf(
            sp,
            a,
            "pruefungen",
            LaufArt.PROGRAMM,
            LaufZustand.ZURUECKGEWIESEN,
            ausgabe=voll("pruefungen", commit=KOPF),
        )
    return a


def _entsch_rundengrenze(variante: str) -> None:
    wahl, schritt = variante.split("-")
    d, sp = _neu()
    a = _grenze_bei(sp, schritt)
    if wahl == "ki":
        _abgelehnt(sp, lambda: d.rundengrenze_entscheiden(LESER, a.id, "ki", nutzer="anna"))
        d.rundengrenze_entscheiden(ENTW, a.id, "ki", nutzer="anna")
        neu = sp.aufgaben[a.id]
        assert (neu.schritt, neu.durchgang, neu.pruef_runde) == ("umsetzung", 2, 3)
        assert sp.laeufe(a.id)[-1].schritt == "umsetzung:n1"
    elif wahl == "hand":
        d.rundengrenze_entscheiden(ENTW, a.id, "hand", nutzer="anna")
        neu = sp.aufgaben[a.id]
        assert (neu.schritt, neu.durchgang, neu.pruef_runde) == ("umsetzung", 2, 3)
        assert not [x for x in sp.laeufe(a.id) if x.schritt.startswith("umsetzung")]  # kein Lauf
        assert [m.art for _, m in sp.meldungen] == ["handarbeit_offen"]
    else:  # P+ zusätzlich: abbrechen
        _abgelehnt(sp, lambda: d.rundengrenze_entscheiden(ENTW, a.id, "abbrechen", nutzer="anna"))
        d.rundengrenze_entscheiden(LEITUNG, a.id, "abbrechen", nutzer="anna")
        assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGEBROCHEN
    # Vor der Grenze und außerhalb von `pruefungen` oder `befunde` gibt es keine Entscheidung.
    d, sp = _neu()
    f = _bei(sp, "audit", pruef_runde=3)
    _abgelehnt(sp, lambda: d.rundengrenze_entscheiden(LEITUNG, f.id, "ki", nutzer="anna"))
    g = _bei(sp, "pruefungen", pruef_runde=2)
    _abgelehnt(sp, lambda: d.rundengrenze_entscheiden(LEITUNG, g.id, "ki", nutzer="anna"))
    # Das Erreichen der Grenze benachrichtigt E+ (03 §5).
    meldung = wirkung(_a("befunde", pruef_runde=3), _l("befunde"), Stand(belegt=1))
    assert [(b.art, b.rolle) for b in meldung.benachrichtigungen] == [
        ("entscheidung_offen", Rolle.ENTWICKLER)
    ]


def _entsch_lauf_fehlgeschlagen() -> None:
    for schritt in ("erkundung", "plan-review", "audit:logik", "umsetzung:1", "rueckblick"):
        grund = schritt.split(":")[0]
        d, sp = _neu()
        a = _bei(sp, grund)
        lauf = _lauf(sp, a, schritt, LaufArt.KI, LaufZustand.FEHLGESCHLAGEN)
        _abgelehnt(
            sp,
            lambda: d.lauf_starten(
                LESER, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=schritt
            ),
        )
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung=schritt
        )  # „erneut“ (Modellprofil: siehe Meldung)
        neu = sp.laeufe(a.id)[-1]
        assert neu.id != lauf.id and neu.zustand is LaufZustand.WARTEND
        d2, sp2 = _neu()  # der andere Weg nach demselben Fehlschlag: „von Hand“
        b = _bei(sp2, grund)
        _lauf(sp2, b, schritt, LaufArt.KI, LaufZustand.FEHLGESCHLAGEN)
        hand = "umsetzung:hand" if grund == "umsetzung" else schritt
        d2.handergebnis(
            ENTW,
            b.id,
            mit_commit(_voll(hand), KOPF if grund == "umsetzung" else ""),
            nutzer="anna",
            kennung=hand,
            handcommit=ausgestellt(sp2.aufgaben[b.id], KOPF) if grund == "umsetzung" else None,
        )
        assert [x.art for x in sp2.laeufe(b.id)][1] is LaufArt.MENSCH
    for deploy in ("deploy-integration", "deploy-live"):  # ausgenommen: dafür gilt der Deploy-Weg
        d, sp = _neu()
        a = _bei(sp, deploy)
        _lauf(sp, a, deploy, LaufArt.PROGRAMM, LaufZustand.FEHLGESCHLAGEN)
        _abgelehnt(
            sp,
            lambda: d.lauf_starten(
                LEITUNG, a.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="schreiber"
            ),
        )


def _deploy_bereit(sp: MemSpeicher, schritt: str) -> Aufgabe:
    a = _bei(sp, schritt, kopf_commit=KOPF, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=KOPF)
    _lauf(sp, a, "pull-request", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    if schritt == "deploy-live":
        _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    return a


def _entsch_deploy() -> None:
    for schritt, mind in (("deploy-integration", Rolle.ENTWICKLER), ("deploy-live", Rolle.LEITUNG)):
        d, sp = _neu()
        a = _deploy_bereit(sp, schritt)
        d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")
        lauf = sp.laeufe(a.id)[-1]
        d.lauf_begonnen(a.id, lauf.id, BEGINN)
        d.lauf_fehlgeschlagen(a.id, lauf.id, "ssh weg")
        for ak in _darunter(mind):
            _abgelehnt(sp, lambda: d.folgeaufgabe_anlegen(ak, a.id, nutzer="anna"))
        d.deploy_ausloesen(
            Akteur(mind), a.id, nutzer="anna"
        )  # „erneut“: ein neues deploy_ausloesen
        assert sp.laeufe(a.id)[-1].art is LaufArt.PROGRAMM
        assert sp.laeufe(a.id)[-1].zustand is LaufZustand.WARTEND
        neuer = sp.laeufe(a.id)[-1]
        d.lauf_begonnen(a.id, neuer.id, BEGINN)
        d.lauf_fehlgeschlagen(a.id, neuer.id, "nochmal")
        folge = d.folgeaufgabe_anlegen(Akteur(mind), a.id, nutzer="anna")  # „Folgeaufgabe anlegen“
        assert folge.kette is Kette.FEHLER and folge.id != a.id
        assert sp.aufgaben[a.id].schritt == schritt  # bleibt im Deploy-Schritt stehen
        assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV


_ENTSCHEIDUNG: dict[int, tuple[str, Callable[..., None]]] = {
    1: ("Befund", lambda v: _entsch_befund()),
    2: ("Rundengrenze", _entsch_rundengrenze),
    3: ("Lauf", lambda v: _entsch_lauf_fehlgeschlagen()),
    4: ("Deploy", lambda v: _entsch_deploy()),
}


@pytest.mark.parametrize(
    ("z", "v"),
    _params(
        UE_ENTSCH,
        1,
        {
            2: (
                "ki-pruefungen",
                "ki-befunde",
                "hand-pruefungen",
                "hand-befunde",
                "abbrechen-befunde",
            )
        },
    ),
)
def test_tab_menschliche_entscheidungen(z: Zeile, v: str) -> None:
    anfang, handler = _ENTSCHEIDUNG[z.nr]
    assert z.name.startswith(anfang)
    assert _rolle(z.zellen[1]) is Rolle.ENTWICKLER  # Spalte Wer: E+ (bei Deploy Live P+)
    handler(v)


# --- §7 Klasse und Pflichtschritte ----------------------------------------------------------

_SPALTEN = ("trivial", "normal", "gross", "sperrliste")


def _spaltenzelle(z: Zeile, spalte: str) -> str:
    """Zelle der Klasse; „ebenso“ heißt: wie links davon; Sperrliste berührt: dritte Spalte."""
    i = {"trivial": 1, "normal": 2, "gross": 3, "sperrliste": 3}[spalte]
    while z.zellen[i] == "ebenso":
        i -= 1
    return z.zellen[i]


def _klassen_aufgabe(schritt: str, spalte: str) -> Aufgabe:
    if spalte == "sperrliste":  # eine triviale Aufgabe, deren Diff die Sperrliste berührt
        return _a(schritt, klasse=Klasse.TRIVIAL, sperrliste=("auth",))
    return _a(schritt, klasse=Klasse(spalte))


def _pflicht(z: Zeile, spalte: str) -> None:
    zelle = _ohne(_spaltenzelle(z, spalte))
    name = z.name
    a = _klassen_aufgabe(name if name != "audit-Ebenen" else "audit", spalte)
    if name in ("erkundung", "plan-review"):
        w = eintritt(a, Stand())
        if zelle.startswith("Programm überspringt"):
            assert [(n.schritt, n.art) for n in w.neue_laeufe] == [(name, LaufArt.UEBERSPRUNGEN)]
        else:
            assert zelle == "Pflicht"
            assert [(n.schritt, n.art) for n in w.neue_laeufe] == [(name, LaufArt.KI)]
    elif name == "entscheidungen":
        assert zelle.startswith("Pflicht, wenn offene Entscheidungen")
        offen = eintritt(a, Stand(offene_entscheidungen=1))
        assert not offen.neue_laeufe and offen.benachrichtigungen[0].art == "entscheidung_offen"
        leer = eintritt(a, Stand(offene_entscheidungen=0))
        assert [(n.art, n.grund) for n in leer.neue_laeufe] == [
            (LaufArt.UEBERSPRUNGEN, "keine offenen Entscheidungen")
        ]
    elif name == "plan-freigabe":
        assert zelle == "Pflicht"
        w = eintritt(a, Stand())
        assert not w.neue_laeufe and w.benachrichtigungen[0].art == "freigabe_offen"
        assert "plan-freigabe" in NIE_UEBERSPRINGEN
        d, sp = _neu()
        b = _bei(sp, "plan-freigabe", klasse=a.klasse, sperrliste=a.sperrliste)
        _abgelehnt(sp, lambda: d.ueberspringen(LEITUNG, b.id, "Eilt", nutzer="anna"))
    elif name == "audit-Ebenen":
        _pflicht_audit(a, zelle)
    else:
        assert name == "diff-review"
        _pflicht_diff_review(a, zelle)


def _pflicht_audit(a: Aufgabe, zelle: str) -> None:
    alle = ("db", "logik", "effizienz", "redundanz", "security", "slop")
    if "alle sechs" in zelle:
        assert ebenen(a, Stand(db_bezug=True)) == alle
        ohne_db = tuple(e for e in alle if e != "db")
        if "nur, wenn der Diff Datenbankbezug hat" in zelle:
            assert ebenen(a, Stand(db_bezug=False)) == ohne_db
        else:  # „alle sechs“ ohne Einschränkung
            assert ebenen(a, Stand(db_bezug=False)) == alle
    else:
        namen = tuple(x.strip() for x in zelle.split(","))  # Rückstriche schon entfernt
        assert namen == ebenen(a, Stand(db_bezug=True))
        assert namen == ebenen(a, Stand(db_bezug=False))
    erwartet = [f"audit:{e}" for e in ebenen(a, Stand(db_bezug=True))]
    assert [n.schritt for n in eintritt(a, Stand(db_bezug=True)).neue_laeufe] == erwartet


def _pflicht_diff_review(a: Aufgabe, zelle: str) -> None:
    grenze = re.search(r"mehr als (\d+)", zelle)
    if zelle.startswith("Programm überspringt"):
        assert grenze
        n = int(grenze.group(1))
        unter = eintritt(a, Stand(diff_zeilen=n))
        assert [(x.schritt, x.art) for x in unter.neue_laeufe] == [
            ("diff-review:1", LaufArt.UEBERSPRUNGEN)
        ]
        ueber = eintritt(a, Stand(diff_zeilen=n + 1))
        assert [(x.schritt, x.art) for x in ueber.neue_laeufe] == [("diff-review:1", LaufArt.KI)]
    else:
        anzahl = {"ein Arm": 1, "zwei Arme": 2}[zelle]
        w = eintritt(a, Stand(diff_zeilen=0))
        assert [x.schritt for x in w.neue_laeufe] == [
            f"diff-review:{i}" for i in range(1, anzahl + 1)
        ]
        assert all(x.art is LaufArt.KI for x in w.neue_laeufe)


@pytest.mark.parametrize(("z", "v"), _params(UE_KLASSE, 1, {i: _SPALTEN for i in range(1, 7)}))
def test_tab_pflichtschritte(z: Zeile, v: str) -> None:
    _pflicht(z, v)


def _skip_schritte(z: Zeile) -> list[str]:
    namen = _namen(z.zellen[0])
    if "F-Schritte" in z.zellen[0]:
        namen += [s.kennung for s in SCHRITTE if s.kette is Kette.FEHLER]
    return namen


def _ueberspringen_pruefen(z: Zeile, schritt: str) -> None:
    zelle = z.zellen[1]
    if zelle.strip().lower() == "niemand":
        for ak in (*(Akteur(r) for r in Rolle), Akteur(Rolle.LESER, ist_instanz_admin=True)):
            d, sp = _neu()
            a = _bei(sp, schritt)
            _abgelehnt(sp, lambda: d.ueberspringen(ak, a.id, "Eilt", nutzer="anna"))
        assert schritt in NIE_UEBERSPRINGEN
        return
    mind = _rolle(zelle)
    for ak in _darunter(mind):
        d, sp = _neu()
        a = _bei(sp, schritt)
        _abgelehnt(sp, lambda: d.ueberspringen(ak, a.id, "Eilt", nutzer="anna"))
    for ak in (Akteur(mind), ADMIN):
        d, sp = _neu()
        a = _bei(sp, schritt)
        _abgelehnt(sp, lambda: d.ueberspringen(ak, a.id, " ", nutzer="anna"))  # immer mit Grund
        d.ueberspringen(ak, a.id, "Eilt", nutzer="anna")
        gut = [x for x in sp.laeufe(a.id) if x.art is LaufArt.UEBERSPRUNGEN]
        assert gut and gut[-1].grund == "Eilt" and gut[-1].zustand is LaufZustand.ANGENOMMEN
    if "Sperrliste" in zelle and "Niemand" in zelle:  # bei berührter Sperrliste überspringt niemand
        for ak in (Akteur(mind), ADMIN, Akteur(Rolle.LESER, ist_instanz_admin=True)):
            d, sp = _neu()
            a = _bei(sp, schritt, sperrliste=("auth",))
            _abgelehnt(sp, lambda: d.ueberspringen(ak, a.id, "Eilt", nutzer="anna"))


def _ueberspringen_params() -> list[Any]:
    ergebnis = []
    for z in zeilen(SPEC, UE_KLASSE, 2):
        for s in _skip_schritte(z):
            ergebnis.append(pytest.param(z, s, id=zeile_id(z, s)))
    return ergebnis


@pytest.mark.parametrize(("z", "schritt"), _ueberspringen_params())
def test_tab_ueberspringen_von_hand(z: Zeile, schritt: str) -> None:
    _ueberspringen_pruefen(z, schritt)


# --- §8 Ereignisse von außen ----------------------------------------------------------------


def _wer_stimmt(z: Zeile, erwartet: str) -> None:
    assert erwartet in z.zellen[1], f"Spalte Wer der Zeile {z.name}: {z.zellen[1]!r}"


def _e_aufgabe_anlegen(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.aufgabe_anlegen(ak, "anna"))
    a = d.aufgabe_anlegen(Akteur(mind), "anna")
    assert (a.zustand, a.schritt, a.kette) == (AufgabeZustand.AKTIV, "chat", Kette.HAUPT)


def _e_aufgabe_aus_issue(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.aufgabe_aus_issue(ak, 7, "anna", "Titel", ""))
    a = d.aufgabe_aus_issue(Akteur(mind), 7, "anna", "Titel", "")
    assert (a.issue_nr, a.schritt) == (7, "triage")
    chat = sp.laeufe(a.id)[0]
    assert (chat.schritt, chat.art) == ("chat", LaufArt.UEBERSPRUNGEN)


def _e_fehler_melden(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.fehler_melden(ak, nutzer="anna", titel="Fehler", beschreibung=""))
    a = d.fehler_melden(Akteur(mind), nutzer="anna", titel="Fehler", beschreibung="")
    assert (a.kette, a.schritt) == (Kette.FEHLER, "f-sammeln")
    assert any(o.aktion == "issue_anlegen" for o in sp.outbox[a.id])


def _e_chat_nachricht(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.chat_nachricht(ak, a.id, "x", nutzer=NUTZER))
    _abgelehnt(sp, lambda: d.chat_nachricht(ENTW, a.id, " ", nutzer=NUTZER))  # Parameter `text`
    d.chat_nachricht(Akteur(mind), a.id, "hallo", nutzer=NUTZER)
    assert sp.laeufe(a.id)[-1].schritt == "chat:nachricht"
    # Der Text steht im Datensatz Chatnachricht, nicht mehr in der Ausgabe des Laufs (03 Z.84).
    assert sp.chatnachrichten(a.id)[-1].text == "hallo"
    d.pausieren(ENTW, a.id, nutzer="anna")
    _abgelehnt(sp, lambda: d.chat_nachricht(ENTW, a.id, "x", nutzer=NUTZER))  # nicht aktiv
    b = _bei(sp, "triage")
    _abgelehnt(
        sp, lambda: d.chat_nachricht(ENTW, b.id, "x", nutzer=NUTZER)
    )  # nicht im Schritt chat


def _e_chat_entwurf(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    _abgelehnt(sp, lambda: d.chat_entwurf(ENTW, a.id, nutzer="anna"))  # mindestens eine Nachricht
    chat_nachricht_beantwortet(d, sp, a, "x")
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.chat_entwurf(ak, a.id, nutzer="anna"))
    d.chat_entwurf(Akteur(mind), a.id, nutzer="anna")
    assert sp.laeufe(a.id)[-1].schritt == "chat:entwurf"
    d.pausieren(ENTW, a.id, nutzer="anna")
    _abgelehnt(sp, lambda: d.chat_entwurf(ENTW, a.id, nutzer="anna"))  # nicht aktiv


def _e_lauf_starten(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    for ak in _darunter(mind):
        _abgelehnt(
            sp,
            lambda: d.lauf_starten(ak, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber"),
        )
    _abgelehnt(
        sp,
        lambda: d.lauf_starten(
            ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="planentwurf"
        ),
    )  # nicht aktuell
    d.lauf_starten(Akteur(mind), a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    assert sp.laeufe(a.id)[-1].art is LaufArt.KI
    _abgelehnt(
        sp, lambda: d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    )  # wartender Lauf
    d.lauf_begonnen(a.id, sp.laeufe(a.id)[-1].id, BEGINN)
    _abgelehnt(
        sp, lambda: d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    )  # laufender Lauf
    for ausgeschlossen in ("chat", "deploy-integration", "deploy-live"):
        b = _bei(sp, ausgeschlossen)
        _abgelehnt(
            sp,
            lambda: d.lauf_starten(
                ENTW,
                b.id,
                LaufArt.KI,
                nutzer="anna",
                modellprofil="schreiber",
                kennung=_unter(ausgeschlossen),
            ),
        )


def _e_neu_starten(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = _bei(sp, "audit")
    _abgelehnt(
        sp,
        lambda: d.neu_starten(
            ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
        ),
    )  # nichts läuft
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
    )
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="audit:slop"
    )
    for ak in _darunter(mind):
        _abgelehnt(
            sp,
            lambda: d.neu_starten(
                ak, a.id, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
            ),
        )
    d.neu_starten(
        Akteur(mind), a.id, nutzer="anna", modellprofil="schreiber", kennung="audit:logik"
    )  # betrifft den gewählten Unterlauf
    je = {(x.schritt, x.zustand) for x in sp.laeufe(a.id)}
    assert ("audit:logik", LaufZustand.ABGEBROCHEN) in je
    assert ("audit:logik", LaufZustand.WARTEND) in je
    assert ("audit:slop", LaufZustand.WARTEND) in je
    assert ("audit:slop", LaufZustand.ABGEBROCHEN) not in je
    _abgelehnt(
        sp,
        lambda: d.neu_starten(
            ENTW, a.id, nutzer="anna", modellprofil="schreiber", kennung="umsetzung:1"
        ),
    )  # nicht aktuell
    for ausgeschlossen in ("chat", "deploy-integration", "deploy-live"):
        b = _bei(sp, ausgeschlossen)
        _abgelehnt(
            sp,
            lambda: d.neu_starten(
                ENTW, b.id, nutzer="anna", modellprofil="schreiber", kennung=_unter(ausgeschlossen)
            ),
        )


def _e_rundengrenze(z: Zeile) -> None:
    assert all(c == "Abschnitt 6" for c in z.zellen[1:4])  # alles Weitere steht in §6
    d, sp = _neu()
    a = _grenze_bei(sp, "befunde")
    d.rundengrenze_entscheiden(ENTW, a.id, "ki", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    kein = _bei(sp, "befunde")
    _abgelehnt(sp, lambda: d.rundengrenze_entscheiden(ENTW, kein.id, "ki", nutzer="anna"))


def _e_fortsetzen_in(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(
        a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit
    )  # Merge ohne abgeschlossene Prüfung
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.fortsetzen_in(ak, a.id, "gewollt", nutzer="anna"))
    _abgelehnt(sp, lambda: d.fortsetzen_in(LEITUNG, a.id, " ", nutzer="anna"))  # Grund Pflicht
    d.fortsetzen_in(Akteur(mind), a.id, "gewollt", nutzer="anna")
    neu = sp.aufgaben[a.id]
    assert (neu.zustand, neu.schritt) == (AufgabeZustand.AKTIV, "deploy-integration")
    b = _bei(sp, "pull-request", kopf_commit=KOPF, durchgang=2, pr_nr=4)
    pr = _voll("pull-request", pr_nr=4)
    _lauf(sp, b, "pull-request", LaufArt.PROGRAMM, LaufZustand.ERGEBNIS, ausgabe=pr)
    d.pr_geschlossen(b.id, 4)
    d.fortsetzen_in(LEITUNG, b.id, "nochmal", nutzer="anna")
    neu = sp.aufgaben[b.id]
    assert (neu.zustand, neu.schritt, neu.durchgang, neu.pr_nr) == (
        AufgabeZustand.AKTIV,
        "umsetzung",
        3,
        None,
    )
    assert not [x for x in sp.laeufe(b.id) if x.schritt.startswith("umsetzung")]  # ohne Lauf
    assert "handarbeit_offen" in [m.art for i, m in sp.meldungen if i == b.id]
    c = _bei(sp, "erkundung")
    _abgelehnt(sp, lambda: d.fortsetzen_in(LEITUNG, c.id, "g", nutzer="anna"))  # nicht pausiert
    d.pausieren(LEITUNG, c.id, nutzer="anna")
    _abgelehnt(sp, lambda: d.fortsetzen_in(LEITUNG, c.id, "g", nutzer="anna"))  # manuell pausiert


def _e_folgeaufgabe(z: Zeile) -> None:
    assert all(c == "Abschnitt 6" for c in (z.zellen[1], z.zellen[3]))
    assert "fehlgeschlagen" in z.zellen[2]
    d, sp = _neu()
    a = _bei(sp, "deploy-integration")
    _abgelehnt(
        sp, lambda: d.folgeaufgabe_anlegen(ENTW, a.id, nutzer="anna")
    )  # Deploy-Lauf nicht fehlgeschlagen
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.FEHLGESCHLAGEN)
    assert d.folgeaufgabe_anlegen(ENTW, a.id, nutzer="anna").kette is Kette.FEHLER
    b = _bei(sp, "erkundung")
    _abgelehnt(sp, lambda: d.folgeaufgabe_anlegen(LEITUNG, b.id, nutzer="anna"))


def _e_handergebnis(z: Zeile) -> None:
    assert _rolle(z.zellen[1]) is Rolle.ENTWICKLER
    assert "P+" in z.zellen[1] and all(s in z.zellen[1] for s in _namen(z.zellen[1]))
    for schritt in ("entscheidungen", "plan-freigabe", "f-freigabe"):  # hier P+
        d, sp = _neu()
        a = _bei(sp, schritt)
        _fixplan_dazu(sp, a)
        ausgabe = _annahme_ausgabe(schritt)
        _abgelehnt(sp, lambda: d.handergebnis(ENTW, a.id, ausgabe, nutzer="anna"))
        d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
        assert _eigene(sp, a)[0].art is LaufArt.MENSCH
        assert sp.aufgaben[a.id].schritt != schritt  # danach Annahme nach Tabelle
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    erkundung = _voll("erkundung")
    _abgelehnt(sp, lambda: d.handergebnis(LESER, a.id, erkundung, nutzer="anna"))
    _abgelehnt(
        sp,
        lambda: d.handergebnis(
            ENTW, a.id, _voll("planentwurf"), nutzer="anna", kennung="planentwurf"
        ),
    )  # Schritt nicht aktuell
    d.handergebnis(ENTW, a.id, erkundung, nutzer="anna")
    lauf = sp.laeufe(a.id)[0]
    assert (lauf.art, lauf.zustand) == (LaufArt.MENSCH, LaufZustand.ANGENOMMEN)
    assert sp.aufgaben[a.id].schritt == "planentwurf"
    p = _bei(sp, "pruefungen")
    pruefungen = _voll("pruefungen")
    _abgelehnt(
        sp, lambda: d.handergebnis(LEITUNG, p.id, pruefungen, nutzer="anna")
    )  # Art mensch nicht erlaubt


def _e_annehmen_zurueckweisen(z: Zeile) -> None:
    assert z.zellen[1] == "nach Spalte Annahme" and "Abschnitt 5" in z.zellen[3]
    assert "ergebnis" in z.zellen[2]
    d, sp = _neu()
    a = _bei(sp, "triage")
    triage = _voll("triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=triage)
    _abgelehnt(sp, lambda: d.annehmen(LESER, a.id, lauf.id, nutzer="anna"))
    _abgelehnt(sp, lambda: d.zurueckweisen(LESER, a.id, "g", nutzer="anna", lauf_id=lauf.id))
    d.zurueckweisen(ENTW, a.id, "zu knapp", nutzer="anna", lauf_id=lauf.id)
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.ZURUECKGEWIESEN
    _abgelehnt(
        sp, lambda: d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    )  # kein Lauf im Zustand ergebnis mehr
    b = _bei(sp, "triage")
    neu = _lauf(sp, b, "triage", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=triage)
    d.annehmen(ENTW, b.id, neu.id, nutzer="anna")
    assert sp.aufgaben[b.id].schritt == "erkundung"
    # Ein automatisch angenommener Schritt kann nicht zurückgewiesen werden.
    c = _bei(sp, "erkundung")
    auto = _lauf(sp, c, "erkundung", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=_voll("erkundung"))
    _abgelehnt(sp, lambda: d.zurueckweisen(LEITUNG, c.id, "g", nutzer="anna", lauf_id=auto.id))
    _abgelehnt(sp, lambda: d.annehmen(LEITUNG, c.id, auto.id, nutzer="anna"))
    w = zurueckweisung(_a("triage"), _l("triage"), Stand())  # Abschnitt 5: kein Schrittwechsel
    assert not w.felder


def _e_ueberspringen(z: Zeile) -> None:
    assert z.zellen[1] == "Abschnitt 7" and "Schritt ist aktuell" in z.zellen[2]
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    _abgelehnt(
        sp, lambda: d.ueberspringen(ENTW, a.id, "g", nutzer="anna", kennung="planentwurf")
    )  # nicht aktuell
    d.ueberspringen(ENTW, a.id, "bekannt", nutzer="anna")
    lauf = sp.laeufe(a.id)[0]  # danach beginnt der Folgeschritt mit eigenem Lauf
    assert (lauf.art, lauf.zustand, lauf.grund) == (
        LaufArt.UEBERSPRUNGEN,
        LaufZustand.ANGENOMMEN,
        "bekannt",
    )
    assert sp.aufgaben[a.id].schritt == "planentwurf"  # wirkt wie Annahme mit leerer Ausgabe
    assert wirkung(a, replace(lauf, ausgabe={}), Stand()).felder["schritt"] == "planentwurf"


def _e_deploy_ausloesen(z: Zeile) -> None:
    assert "Integration: E+" in z.zellen[1] and "Live: P+" in z.zellen[1]
    assert "uebersteuern_grund" in z.zellen[2] and "nur P+" in z.zellen[2]
    for schritt, mind in (("deploy-integration", Rolle.ENTWICKLER), ("deploy-live", Rolle.LEITUNG)):
        d, sp = _neu()
        a = _deploy_bereit(sp, schritt)
        for ak in _darunter(mind):
            _abgelehnt(sp, lambda: d.deploy_ausloesen(ak, a.id, nutzer="anna"))
        _abgelehnt(
            sp,
            lambda: d.deploy_ausloesen(ENTW, a.id, nutzer="anna", uebersteuern_grund="übersteuern"),
        )  # nur P+
        sp.deploy = (sp.deploy[0], replace(sp.deploy[1], merge_im_hauptzweig=False))
        _abgelehnt(
            sp, lambda: d.deploy_ausloesen(LEITUNG, a.id, nutzer="anna")
        )  # Vorprüfung sperrt
        sp.deploy = (sp.deploy[0], replace(sp.deploy[1], merge_im_hauptzweig=True))
        d.deploy_ausloesen(Akteur(mind), a.id, nutzer="anna")
        lauf = sp.laeufe(a.id)[-1]
        assert (lauf.schritt, lauf.art) == (schritt, LaufArt.PROGRAMM)
    d, sp = _neu()
    kein = _bei(sp, "erkundung")
    _abgelehnt(
        sp, lambda: d.deploy_ausloesen(LEITUNG, kein.id, nutzer="anna")
    )  # Schritt nicht aktuell
    live = _deploy_bereit(sp, "deploy-live")
    d.deploy_ausloesen(
        LEITUNG, live.id, nutzer="anna", uebersteuern_grund="dringend"
    )  # P+ darf mit Grund übersteuern
    assert sp.laeufe(live.id)[-1].art is LaufArt.PROGRAMM


def _e_pausieren(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber", kennung="erkundung"
    ) if False else None
    zweiter = _lauf(sp, a, "audit:slop", LaufArt.KI, LaufZustand.LAEUFT)
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.pausieren(ak, a.id, nutzer="anna"))
    d.pausieren(Akteur(mind), a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT
    assert {x.zustand for x in sp.laeufe(a.id)} == {LaufZustand.ABGEBROCHEN}  # wartend und laufend
    assert zweiter.id in {x.id for x in sp.laeufe(a.id)}
    _abgelehnt(sp, lambda: d.pausieren(ENTW, a.id, nutzer="anna"))  # nur aktiv


def _e_fortsetzen(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    d, sp = _neu()
    a = _bei(sp, "erkundung")
    _abgelehnt(sp, lambda: d.fortsetzen(ENTW, a.id, nutzer="anna"))  # nicht pausiert
    d.pausieren(ENTW, a.id, nutzer="anna")
    for ak in _darunter(mind):
        _abgelehnt(sp, lambda: d.fortsetzen(ak, a.id, nutzer="anna"))
    d.fortsetzen(Akteur(mind), a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV
    neu = sp.laeufe(a.id)[-1]  # Vorgabe-Lauf des aktuellen Schritts neu angelegt
    assert (neu.schritt, neu.art, neu.zustand) == ("erkundung", LaufArt.KI, LaufZustand.WARTEND)
    for grund in ("pr_geschlossen", "merge_ohne_pruefung"):
        b = _bei(sp, "erkundung", zustand=AufgabeZustand.PAUSIERT, pause_grund=grund)
        _abgelehnt(
            sp, lambda: d.fortsetzen(ENTW, b.id, nutzer="anna")
        )  # dafür gibt es nur fortsetzen_in


def _e_abbrechen(z: Zeile) -> None:
    mind = _rolle(z.zellen[1])
    for vorher in (AufgabeZustand.AKTIV, AufgabeZustand.PAUSIERT):
        d, sp = _neu()
        a = _bei(sp, "erkundung", zustand=vorher)
        _lauf(sp, a, "erkundung", LaufArt.KI, LaufZustand.WARTEND)
        for ak in _darunter(mind):
            _abgelehnt(sp, lambda: d.abbrechen(ak, a.id, "g", nutzer="anna"))
        _abgelehnt(sp, lambda: d.abbrechen(Akteur(mind), a.id, " ", nutzer="anna"))  # Grund Pflicht
        d.abbrechen(Akteur(mind), a.id, "überholt", nutzer="anna")
        assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGEBROCHEN
        assert any(o.aktion == "issue_schliessen" for o in sp.outbox[a.id])
        assert sp.laeufe(a.id)[0].zustand is LaufZustand.ABGEBROCHEN
    for nachher in (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN):
        d, sp = _neu()
        b = _bei(sp, "erkundung", zustand=nachher)
        _abgelehnt(sp, lambda: d.abbrechen(LEITUNG, b.id, "g", nutzer="anna"))


def _e_befund_entscheiden(z: Zeile) -> None:
    assert _rolle(z.zellen[1]) is Rolle.ENTWICKLER and z.zellen[2:] == (
        "Abschnitt 6",
        "Abschnitt 6",
    )
    d, sp = _neu()
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, 1)
    (f1,) = befunde_aufbauen(sp, a, liste, mit_stati=True)
    _lauf(
        sp,
        a,
        "befunde",
        LaufArt.PROGRAMM,
        LaufZustand.ANGENOMMEN,
        ausgabe=voll("befunde", belegt=0, offen=1, befunde=liste),
    )
    _abgelehnt(sp, lambda: d.befund_entscheiden(LESER, a.id, f1, Wahl.GEWOLLT, "g", "u"))
    d.befund_entscheiden(ENTW, a.id, f1, Wahl.GEWOLLT, "g", "u")
    assert sp.aufgaben[a.id].schritt == "pull-request"
    b = _bei(sp, "erkundung")
    _abgelehnt(sp, lambda: d.befund_entscheiden(ENTW, b.id, f1, Wahl.GEWOLLT, "g", "u"))  # Schritt


_EREIGNISSE: dict[str, Callable[[Zeile], None]] = {
    "aufgabe_anlegen": _e_aufgabe_anlegen,
    "aufgabe_aus_issue": _e_aufgabe_aus_issue,
    "fehler_melden": _e_fehler_melden,
    "chat_nachricht": _e_chat_nachricht,
    "chat_entwurf": _e_chat_entwurf,
    "lauf_starten": _e_lauf_starten,
    "neu_starten": _e_neu_starten,
    "rundengrenze_entscheiden": _e_rundengrenze,
    "fortsetzen_in": _e_fortsetzen_in,
    "folgeaufgabe_anlegen": _e_folgeaufgabe,
    "handergebnis": _e_handergebnis,
    "annehmen, zurueckweisen": _e_annehmen_zurueckweisen,
    "ueberspringen": _e_ueberspringen,
    "deploy_ausloesen": _e_deploy_ausloesen,
    "pausieren": _e_pausieren,
    "fortsetzen": _e_fortsetzen,
    "abbrechen": _e_abbrechen,
    "befund_entscheiden": _e_befund_entscheiden,
}


@pytest.mark.parametrize(("z", "v"), _params(UE_EREIGNIS, 1))
def test_tab_ereignisse(z: Zeile, v: str) -> None:
    _EREIGNISSE[z.name](z)  # eine Zeile ohne Handler ist rot: neue Ereignisse brauchen einen Test
