# SPDX-License-Identifier: EUPL-1.2
"""K7 Punkt 1: `umsetzung:hand` nur mit geprüftem Commit (05 §10.8 Z.413, A293–A296).

`handumsetzung_pruefen` prüft am Spiegel, außerhalb der Transaktion, ob der genannte Commit
existiert, auf dem Aufgabenzweig liegt und vom bisherigen Kopf abstammt, und lässt danach die
Beweise der abgedeckten Planschritte im Arbeitsplatz laufen. `handergebnis` nimmt eine
Handumsetzung nur mit diesem Beleg an. Der Ursprung ist ein nacktes Repository wie in `test_git.py`.
"""

import ast
import inspect
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import pytest

from schwabencode_kern import dienst as dienst_modul
from schwabencode_kern.arbeitsplatz import Arbeitsplatz, ArbeitsplatzFehler, LokalArbeitsplatz
from schwabencode_kern.definition import projektdatei_lesen
from schwabencode_kern.dienst import (
    BEWEISE_AUSGEFUEHRT,
    BEWEISE_BAUSTUFE,
    VERMERK_BAUSTUFE,
    Abgelehnt,
    Akteur,
    ArbeitsplatzFabrik,
    Arbeitsplatzwahl,
    Dienst,
    Handcommit,
    handumsetzung_pruefen,
    offene_planschritte,
)
from schwabencode_kern.git import spiegel_aktualisieren, zweig_anlegen
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.ssh import SshFehler
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_dienst_arbeitsplatz import TOML
from tests.kern.test_git import Welt, nackter_ursprung, roh, zugang_fuer

LEITUNG = Akteur(Rolle.LEITUNG)
ZWEIG = "schwabencode/5-hand"
_TEST_B = {"befehl": "test", "argumente": ["b.txt"]}


def _schritt(nr: int, art: str, erwartet: str) -> dict[str, Any]:
    return {
        "nr": nr,
        "art": art,
        "ziel": f"Schritt {nr}",
        "dateien": ["b.txt"],
        "aenderung": "x",
        "beweis": {**_TEST_B, "erwartet": erwartet},
    }


# Nachstelltest (rot), dann zweimal derselbe grüne Beweis: läuft genau einmal (A295).
SCHRITTE = (
    _schritt(1, "nachstelltest", "rot"),
    _schritt(2, "aenderung", "gruen"),
    _schritt(3, "aenderung", "gruen"),
)
PLAN: dict[str, Any] = {"ziel": "z", "schritte": list(SCHRITTE)}


@dataclass
class PlatzErsatz:
    """Zeichnet Aufbau, Befehle und Abbau auf und antwortet mit dem vorgegebenen Exit-Code."""

    exit_code: int = 0
    aufgebaut: list[tuple[str, str]] = field(default_factory=list)
    befehle: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    abgebaut: bool = False
    ausgabe: str = "letzte Zeile der Ausgabe"

    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        assert buendel
        self.aufgebaut.append((zweig, commit))

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        self.befehle.append((befehl, tuple(argumente)))
        return Befehlsergebnis(self.exit_code, self.ausgabe, 5, False)

    def abbauen(self) -> None:
        self.abgebaut = True


PROJEKTDATEI = projektdatei_lesen(TOML, "sandbox").projekt
assert PROJEKTDATEI is not None


@dataclass
class Lage:
    welt: Welt
    alt: str  # Commit auf main vor der Basis
    basis: str
    d: Dienst  # mit der Fabrik `sandbox`, die den zuletzt gesetzten Ersatz-Platz öffnet
    sp: MemSpeicher
    a: Aufgabe
    platz: list[Any]
    wahlen: list[Arbeitsplatzwahl]

    def mit(
        self,
        d: Dienst,
        commit: str,
        arbeitsort: str = "sandbox",
        erlaubte_befehle: tuple[str, ...] = (),
    ) -> Handcommit:
        """Der Aufruf, wie W5 ihn macht: Die Fabriken kommen aus dem Dienst (K8c 0b, A704)."""
        assert PROJEKTDATEI is not None
        return handumsetzung_pruefen(
            d,
            self.sp.aufgaben[self.a.id],
            tuple(self.sp.laeufe(self.a.id)),
            commit,
            zugang=self.welt.zugang,
            arbeitsort=arbeitsort,
            projektdatei=PROJEKTDATEI,
            erlaubte_befehle=erlaubte_befehle,
            zeitlimit_s=60,
        )

    def hand(self, pfad: str = "b.txt", inhalt: str = "zwei\n") -> str:
        """Der Mensch arbeitet in seiner Kopie und lädt den Zweig hoch; danach der Abruf."""
        c = self.welt.commit(pfad, inhalt, zweig=ZWEIG)
        spiegel_aktualisieren(self.welt.zugang)
        return c

    def neu_aufsetzen(self) -> str:
        """Erzwungener Push: ein neuer Verlauf direkt über der Basis."""
        roh(self.welt.arbeit, "checkout", "-q", ZWEIG)
        roh(self.welt.arbeit, "reset", "-q", "--hard", self.basis)
        return self.hand("d.txt", "neu\n")

    def lokal(self) -> str:
        return self.welt.spiegel_ref(f"refs/heads/{ZWEIG}")

    def pruefen(
        self, commit: str, platz: PlatzErsatz | None = None, **felder: Any
    ) -> tuple[Handcommit, PlatzErsatz]:
        p = platz or PlatzErsatz()
        if felder:
            self.sp.aufgaben[self.a.id] = replace(self.sp.aufgaben[self.a.id], **felder)
        self.platz.append(p)
        return self.mit(self.d, commit), p


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    fern = tmp_path / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(tmp_path, "clone", "-q", str(fern), "arbeit")
    roh(tmp_path / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(tmp_path, zugang_fuer(tmp_path))


@pytest.fixture
def lage(welt: Welt) -> Lage:
    alt = welt.commit("a.txt", "eins\n")
    basis = welt.commit("a.txt", "zwei\n")
    welt.neuer_zweig(ZWEIG, basis)
    spiegel_aktualisieren(welt.zugang)
    zweig_anlegen(welt.zugang, ZWEIG, basis)  # Job `zweig_vorbereiten` vor `umsetzung:1`
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="umsetzung",
            issue_nr=5,
            titel="Hand",
            zweig=ZWEIG,
            basis_commit=basis,
            plan=PLAN,
            durchgang=1,
            projekt="demo",
        )
    )
    platz: list[Any] = []
    wahlen: list[Arbeitsplatzwahl] = []

    def oeffnen(wahl: Arbeitsplatzwahl) -> Arbeitsplatz:
        wahlen.append(wahl)
        return cast(Arbeitsplatz, platz[-1])

    return Lage(welt, alt, basis, Dienst(sp, fabriken={"sandbox": oeffnen}), sp, a, platz, wahlen)


def _abgelehnt(lage: Lage, commit: str, muster: str, **felder: Any) -> PlatzErsatz:
    platz = PlatzErsatz()
    vorher = lage.lokal()
    with pytest.raises(Abgelehnt, match=muster):
        lage.pruefen(commit, platz, **felder)
    assert lage.lokal() == vorher  # nichts am Arbeitszweig geschrieben
    assert not platz.aufgebaut  # kein Arbeitsplatz, keine Beweise
    return platz


def _hand_einreichen(lage: Lage, commit: str, beleg: Handcommit | None, **kw: Any) -> None:
    lage.d.handergebnis(
        LEITUNG,
        lage.a.id,
        voll("umsetzung", commit=commit),
        nutzer="anna",
        kennung=kw.pop("kennung", "umsetzung:hand"),
        handcommit=beleg,
        **kw,
    )


# --- gültiger Fall ------------------------------------------------------------------------------


def test_gueltiger_commit_wird_kopf(lage: Lage) -> None:
    c = lage.hand()
    beleg, platz = lage.pruefen(c[:10])
    assert (beleg.genannt, beleg.commit) == (c[:10], c)
    assert beleg.geaenderte_dateien == ("b.txt",)
    assert platz.aufgebaut == [(HILFSZWEIG, c)]  # Bündel genau des Commits (A702)
    assert platz.befehle == [("test", ("b.txt",))]  # rot läuft nicht, gleicher Beweis einmal
    assert platz.abgebaut
    assert "Schritt 2" in beleg.beweis_ausgabe and "Exit 0" in beleg.beweis_ausgabe
    assert lage.lokal() == c  # nach grünen Beweisen per CAS gesetzt (A702)
    assert _hilfsref_weg(lage)
    _hand_einreichen(lage, c[:10], beleg)
    a = lage.sp.aufgaben[lage.a.id]
    assert (a.schritt, a.kopf_commit) == ("pruefungen", c)
    (hand,) = [x for x in lage.sp.laeufe(a.id) if x.schritt == "umsetzung:hand"]
    assert hand.art is LaufArt.MENSCH and hand.zustand is LaufZustand.ANGENOMMEN
    assert hand.ausgabe["commit"] == c
    assert hand.ausgabe["geaenderte_dateien"] == ["b.txt"]
    assert hand.ausgabe["beweis_ausgabe"] == beleg.beweis_ausgabe


def test_beweis_laeuft_echt_am_genannten_commit(lage: Lage) -> None:
    """LokalArbeitsplatz: `test -f b.txt` gilt nur im Stand des Handcommits. Zuerst ist die
    Spitze ein Commit ohne b.txt (rot), dann einer mit b.txt (grün)."""

    def pruefen(commit: str) -> Handcommit:
        lage.platz.append(LokalArbeitsplatz({"test": "test -f"}, {"test"}))
        return lage.mit(lage.d, commit)

    ohne = lage.hand("d.txt", "ohne b\n")
    with pytest.raises(Abgelehnt, match="Beweis von Schritt 2 nicht bestanden"):
        pruefen(ohne)
    assert lage.lokal() == lage.basis  # roter Beweis: Arbeitszweig bleibt (A702)
    c = lage.hand()
    assert pruefen(c).commit == c
    assert lage.lokal() == c


# --- 1a (K8): Spitze, Hilfsreferenz, CAS nach grünen Beweisen (A702) ----------------------------

HILFSZWEIG = f"{ZWEIG}.pruefung"


def _hilfsref_weg(lage: Lage) -> bool:
    refs = roh(lage.welt.zugang.spiegel, "for-each-ref", "--format=%(refname)", "refs/heads/")
    return f"refs/heads/{HILFSZWEIG}" not in refs.split()


def test_commit_unter_der_spitze_wird_abgelehnt(lage: Lage) -> None:
    c1 = lage.hand()
    lage.hand("b.txt", "drei\n")
    _abgelehnt(lage, c1, f"ist nicht die Spitze des Aufgabenzweigs {ZWEIG}")


@dataclass
class Schieber(PlatzErsatz):
    """Bewegt während der Beweise etwas: Forgejo samt Abruf, oder den Arbeitszweig."""

    tun: Callable[[], None] = lambda: None

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        self.tun()
        return super().ausfuehren(befehl, argumente, zeitlimit_s)


def test_spiegel_bewegt_sich_zwischen_pruefung_und_schreiben(lage: Lage) -> None:
    c = lage.hand()
    neu: list[str] = []
    platz = Schieber(tun=lambda: neu.append(lage.hand("b.txt", "drei\n")))
    vorher = lage.lokal()
    with pytest.raises(Abgelehnt, match="Aufgabenzweig hat sich inzwischen geändert"):
        lage.pruefen(c, platz)
    assert lage.lokal() == vorher and _hilfsref_weg(lage) and platz.abgebaut
    beleg, _ = lage.pruefen(neu[0])  # neue Prüfung des neuen Stands
    assert lage.lokal() == neu[0]
    _hand_einreichen(lage, neu[0], beleg)
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == neu[0]


def test_arbeitszweig_bewegt_sich_waehrend_der_beweise(lage: Lage) -> None:
    c = lage.hand()
    spiegel = lage.welt.zugang.spiegel
    platz = Schieber(tun=lambda: roh(spiegel, "update-ref", f"refs/heads/{ZWEIG}", lage.alt))
    with pytest.raises(Abgelehnt, match="Arbeitszweig hat sich während der Prüfung geändert"):
        lage.pruefen(c, platz)
    assert lage.lokal() == lage.alt  # nicht überschrieben
    assert _hilfsref_weg(lage)


def test_roter_beweis_laesst_den_arbeitszweig_stehen(lage: Lage) -> None:
    c = lage.hand()
    with pytest.raises(Abgelehnt, match="nicht bestanden"):
        lage.pruefen(c, PlatzErsatz(exit_code=1))
    assert lage.lokal() == lage.basis and _hilfsref_weg(lage)


def test_gruener_beweis_setzt_den_arbeitszweig_auf_den_commit(lage: Lage) -> None:
    c = lage.hand()
    beleg, _ = lage.pruefen(c)
    _hand_einreichen(lage, c, beleg)
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == lage.lokal() == c


def test_abweichender_arbeitszweig_wird_durch_den_bewiesenen_stand_ersetzt(lage: Lage) -> None:
    """R4: Ein nicht angenommener Stand im Arbeitszweig (etwa ein KI-Rest) ist keine Sackgasse."""
    c = lage.hand()
    roh(lage.welt.zugang.spiegel, "update-ref", f"refs/heads/{ZWEIG}", lage.alt)
    beleg, _ = lage.pruefen(c)
    assert lage.lokal() == c == beleg.commit


def test_fehlender_arbeitszweig_wird_angelegt(lage: Lage) -> None:
    """`lokal is None` (Spiegel neu angelegt): Das CAS mit der Null-Kennung legt den Zweig an."""
    c = lage.hand()
    roh(lage.welt.zugang.spiegel, "update-ref", "-d", f"refs/heads/{ZWEIG}")
    beleg, _ = lage.pruefen(c)
    assert lage.lokal() == c == beleg.commit


def test_erneute_pruefung_desselben_commits_gelingt(lage: Lage) -> None:
    """Lehnt `handergebnis` nach dem CAS ab, gelingt dieselbe Prüfung erneut (lokal == voll)."""
    c = lage.hand()
    lage.pruefen(c)
    beleg, _ = lage.pruefen(c)
    _hand_einreichen(lage, c, beleg)
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == c


def test_nacharbeit_ueber_handumsetzung_pruefen(lage: Lage) -> None:
    """Testlücke aus dem K7-Review: Nacharbeit nach einem ersten Kopf, über den echten Weg."""
    c1 = lage.hand()
    lage.pruefen(c1)  # erster Durchgang: Arbeitszweig auf c1
    c2 = lage.hand("b.txt", "drei\n")
    nach = {"kopf_commit": c1, "nacharbeit": (SCHRITTE[1],), "durchgang": 2}
    beleg2, platz = lage.pruefen(c2, **nach)
    assert platz.befehle == [("test", ("b.txt",))]
    assert (beleg2.commit, beleg2.geaenderte_dateien) == (c2, ("b.txt",))
    assert lage.lokal() == c2
    _hand_einreichen(lage, c2, beleg2)
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == c2


# --- F1 (K8b): ohne Arbeitsplatz-Fabrik in B3 (00 Z.72) -----------------------------------------


def _ohne_fabrik(lage: Lage, commit: str) -> Handcommit:
    """B3: Der Dienst hat gar keine Fabrik (A704)."""
    return lage.mit(Dienst(lage.sp), commit)


def test_ohne_fabrik_beleg_mit_vermerk(lage: Lage) -> None:
    """Ohne Fabrik entfallen nur die Beweise: Beleg mit Bindung und Vermerk, Lauf mit Vermerk."""
    c = lage.hand()
    beleg = _ohne_fabrik(lage, c[:10])
    a = lage.sp.aufgaben[lage.a.id]
    assert (beleg.aufgabe_id, beleg.version, beleg.zweig) == (a.id, a.version, ZWEIG)
    assert (beleg.genannt, beleg.commit) == (c[:10], c)
    assert beleg.geaenderte_dateien == ("b.txt",)
    assert beleg.beweise == BEWEISE_BAUSTUFE
    assert beleg.beweis_ausgabe == VERMERK_BAUSTUFE
    assert "Schritt 9 prüft im Worker" in VERMERK_BAUSTUFE
    assert lage.lokal() == c and not lage.wahlen
    Dienst(lage.sp).handergebnis(  # derselbe Dienst ohne Fabrik nimmt ihn an
        LEITUNG,
        lage.a.id,
        voll("umsetzung", commit=c[:10]),
        nutzer="anna",
        kennung="umsetzung:hand",
        handcommit=beleg,
    )
    a = lage.sp.aufgaben[lage.a.id]
    assert (a.schritt, a.kopf_commit) == ("pruefungen", c)
    (hand,) = [x for x in lage.sp.laeufe(a.id) if x.schritt == "umsetzung:hand"]
    assert hand.ausgabe["beweis_ausgabe"] == VERMERK_BAUSTUFE


@pytest.mark.parametrize("fall", ["unbekannt", "fremder_zweig", "kein_nachfahre"])
def test_ohne_fabrik_volle_zweigpruefung(lage: Lage, fall: str) -> None:
    """Wächter (Auflage a): Zweig- und Abstammungsprüfung laufen auch ohne Fabrik."""
    lage.hand()
    if fall == "unbekannt":
        commit, muster = "abcdef1234567", "gibt es nicht"
    elif fall == "fremder_zweig":
        lage.welt.neuer_zweig("seite", lage.basis)
        commit = lage.welt.commit("c.txt", "fremd\n", zweig="seite")
        spiegel_aktualisieren(lage.welt.zugang)
        muster = "liegt nicht auf dem Aufgabenzweig"
    else:
        commit, muster = lage.alt, "stammt nicht vom bisherigen Kopf"
    vorher = lage.lokal()
    with pytest.raises(Abgelehnt, match=muster):
        _ohne_fabrik(lage, commit)
    assert lage.lokal() == vorher


def test_mit_fabrik_kein_beleg_ohne_beweise(lage: Lage) -> None:
    """Auflage c: Mit Fabrik laufen die Beweise. Scheitert der Platz, gibt es keinen Beleg."""
    c = lage.hand()
    beleg, platz = lage.pruefen(c)
    assert beleg.beweise == BEWEISE_AUSGEFUEHRT and platz.befehle
    assert beleg.beweis_ausgabe != VERMERK_BAUSTUFE

    class Kaputt(PlatzErsatz):
        def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
            raise ArbeitsplatzFehler("kein Container")

    with pytest.raises(Abgelehnt, match="Die Beweise ließen sich nicht ausführen"):
        lage.pruefen(c, Kaputt())


def test_fabrik_fuer_anderen_arbeitsort_gibt_keinen_beleg(lage: Lage) -> None:
    """Befund 1 (K8b-Review): Ab B5 prüft eine Installation, der nur eine Fabrik fehlt, NICHT
    still ohne Beweise. Der Weg ohne Beweise gilt nur, wenn gar keine Fabrik konfiguriert ist."""
    c = lage.hand()
    vorher = lage.lokal()
    nur_ssh = Dienst(lage.sp, fabriken={"dev_ssh": lambda w: cast(Arbeitsplatz, PlatzErsatz())})
    with pytest.raises(Abgelehnt, match="Kein Arbeitsplatz für Arbeitsort 'sandbox'"):
        lage.mit(nur_ssh, c)
    assert lage.lokal() == vorher and _hilfsref_weg(lage)


def test_handergebnis_lehnt_baustufe_ab_wenn_fabrik_konfiguriert(lage: Lage) -> None:
    """Vorgabe des Leitstands zu (b): Ein Beleg „Baustufe“ gilt nicht bei einem Dienst mit
    Fabrik, auch wenn er echt ausgestellt ist (erzwungen über einen Dienst ohne Fabrik)."""
    c = lage.hand()
    beleg = _ohne_fabrik(lage, c)
    assert beleg.beweise == BEWEISE_BAUSTUFE
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, c, beleg),
        "Mit Arbeitsplatz gilt kein Beleg ohne Beweise",
    )


@pytest.mark.parametrize(
    "fehler",
    [
        ArbeitsplatzFehler("Sandbox nicht erreichbar"),
        ValueError("ungültiger Containername"),
        SshFehler("Verbindung abgebrochen"),
        OSError("kein Speicher"),
    ],
)
def test_oeffnen_scheitert_wird_abgelehnt(lage: Lage, fehler: Exception) -> None:
    """Befund 4 (K8b-Review) und Review K8c (b) Befund 3: Jeder Fehler der Fabrik beim Öffnen
    wird `Abgelehnt`, ohne Abbau und ohne Beleg."""
    c = lage.hand()

    def kaputt(wahl: Arbeitsplatzwahl) -> Arbeitsplatz:
        raise fehler

    vorher = lage.lokal()
    with pytest.raises(Abgelehnt, match="Die Beweise ließen sich nicht ausführen"):
        lage.mit(Dienst(lage.sp, fabriken={"sandbox": kaputt}), c)
    assert lage.lokal() == vorher


def test_die_wahl_traegt_arbeitsort_befehle_und_laufnummer(lage: Lage) -> None:
    """Review K8c (b) Befund 4: Die Fabrik bekommt Arbeitsort, erlaubte Befehle (bei dev_ssh,
    leer hieße dort „alle“). Befund 6 (K8c, A706): `lauf_nummer` 0 und ein eigener Hand-Name
    statt der geratenen Nummer des künftigen Laufs."""
    c = lage.hand()
    lage.platz.append(PlatzErsatz())
    wahlen: list[Arbeitsplatzwahl] = []

    def ssh(wahl: Arbeitsplatzwahl) -> Arbeitsplatz:
        wahlen.append(wahl)
        return cast(Arbeitsplatz, lage.platz[-1])

    lage.mit(Dienst(lage.sp, fabriken={"dev_ssh": ssh}), c, "dev_ssh", ("test",))
    (wahl,) = wahlen
    assert (wahl.arbeitsort, wahl.aufgabe_id, wahl.lauf_nummer) == ("dev_ssh", lage.a.id, 0)
    assert re.fullmatch(rf"sc-{lage.a.projekt}-{lage.a.id}-hand-[0-9a-f]{{8}}", wahl.container)
    assert wahl.erlaubte_befehle == ("test",) and wahl.befehle["test"] == "pytest -q"


def test_der_dienst_haelt_eine_eigene_kopie_der_fabriken(lage: Lage) -> None:
    """Review K8c (b) Befund 5: Leert jemand die übergebene Abbildung später, bleibt die
    Konfiguration des Dienstes, und es gibt weiter keinen Weg ohne Beweise."""
    c = lage.hand()
    fabriken: dict[str, ArbeitsplatzFabrik] = {"sandbox": lambda w: cast(Arbeitsplatz, platz)}
    platz = PlatzErsatz()
    d = Dienst(lage.sp, fabriken=fabriken)
    fabriken.clear()
    beleg = lage.mit(d, c)
    assert beleg.beweise == BEWEISE_AUSGEFUEHRT and platz.befehle


def test_keine_vorgabe_fuer_die_wahl_des_arbeitsplatzes() -> None:
    """Zusatz zu den Verhaltenstests: kein Parameter, über den ein Aufrufer die Beweise
    abschaltet, und keine Vorgabe für Arbeitsort, Projektdatei und erlaubte Befehle."""
    parameter = inspect.signature(handumsetzung_pruefen).parameters
    assert "platz_oeffnen" not in parameter and "fabriken" not in parameter
    for name in ("arbeitsort", "projektdatei", "erlaubte_befehle"):
        assert parameter[name].default is inspect.Parameter.empty


# Seit B5 übergibt jede Stelle `fabriken=` (A704); im web-Prozess ist der Wert leer (A1682).
_DIENST_OHNE_FABRIKEN: set[str] = set()


def _ist_dienst(knoten: ast.Call) -> bool:
    f = knoten.func
    return (isinstance(f, ast.Name) and f.id == "Dienst") or (
        isinstance(f, ast.Attribute) and f.attr == "Dienst"
    )


def test_kein_aufruf_erzwingt_den_weg_ohne_beweise() -> None:
    """Wächter (Befund 1, positiv gefasst nach Review K8c (b) Befund 1): Kein Aufruf unter src/
    übergibt `platz_oeffnen=` oder `**`-Argumente an den Dienst, und jeder `Dienst(` trägt
    `fabriken=`."""
    wurzel = Path(__file__).resolve().parents[2] / "src"
    dateien = sorted(wurzel.rglob("*.py"))
    assert dateien, "src/ nicht gefunden"
    treffer, ohne = [], set()
    for datei in dateien:
        rel = str(datei.relative_to(wurzel))
        for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            if not isinstance(knoten, ast.Call):
                continue
            namen = [kw.arg for kw in knoten.keywords]
            if "platz_oeffnen" in namen:
                treffer.append(f"{rel}:{knoten.lineno} platz_oeffnen=")
            if _ist_dienst(knoten) and None in namen:
                treffer.append(f"{rel}:{knoten.lineno} Dienst(**…)")
            if _ist_dienst(knoten) and "fabriken" not in namen:
                ohne.add(rel)
    assert treffer == []
    assert ohne == _DIENST_OHNE_FABRIKEN


# --- je Ablehnungsgrund ein Test ----------------------------------------------------------------


def test_fremder_zweig_wird_abgelehnt(lage: Lage) -> None:
    lage.hand()
    lage.welt.neuer_zweig("seite", lage.basis)
    fremd = lage.welt.commit("c.txt", "fremd\n", zweig="seite")
    spiegel_aktualisieren(lage.welt.zugang)
    _abgelehnt(lage, fremd, f"liegt nicht auf dem Aufgabenzweig {ZWEIG}")


def test_unbekannter_commit_wird_abgelehnt(lage: Lage) -> None:
    lage.hand()
    _abgelehnt(lage, "abcdef1234567", "Den Commit abcdef1234567 gibt es nicht")


def test_lauf_ergebnis_sperrt_umsetzung_hand(lage: Lage) -> None:
    """1b (plan.md mit R7, A709): `umsetzung:hand` meldet nur ein Mensch über `handergebnis`.
    Ein laufender KI-Lauf mit dieser Kennung (Altbestand, seit K10 legt `_lauf_zu` keinen mehr
    an) wird über `lauf_ergebnis` abgelehnt, bevor sich etwas ändert."""
    lauf = lage.sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=lage.a.id,
            schritt="umsetzung:hand",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=1,
        )
    )
    outbox = lage.sp.outbox_zeilen(lage.a.id)
    _unveraendert(
        lage,
        lambda: lage.d.lauf_ergebnis(lage.a.id, lauf.id, voll("umsetzung", commit="c" * 40)),
        "umsetzung:hand meldet nur ein Mensch über handergebnis",
    )
    assert lage.sp.outbox_zeilen(lage.a.id) == outbox


def test_ohne_spiegel_laesst_sich_nicht_pruefen(lage: Lage) -> None:
    """3.3 (A708): Fehlt der Spiegel, landet beim Menschen „ließ sich nicht prüfen“, nicht
    „Den Commit … gibt es nicht“. Kein Arbeitsplatz wird geöffnet."""
    c = lage.hand()
    shutil.rmtree(lage.welt.zugang.spiegel)
    platz = PlatzErsatz()
    lage.platz.append(platz)
    with pytest.raises(Abgelehnt, match="Der Aufgabenzweig ließ sich nicht prüfen: .*Spiegel"):
        lage.mit(lage.d, c)
    assert lage.wahlen == []  # die Fabrik wurde nicht aufgerufen (Codex K8d Befund 13)
    assert not platz.aufgebaut


@pytest.mark.parametrize("name", ["main", "HEAD~1", "-x", "", "abc12", "g" * 40])
def test_keine_commit_kennung_wird_abgelehnt(lage: Lage, name: str) -> None:
    _abgelehnt(lage, name, "keine Commit-Kennung")


def test_kein_nachfahre_der_basis_wird_abgelehnt(lage: Lage) -> None:
    """`alt` liegt auf dem Zweig (Vorfahre der Basis), stammt aber nicht von ihr ab."""
    lage.hand()
    _abgelehnt(lage, lage.alt, "stammt nicht vom bisherigen Kopf")


def test_kein_nachfahre_des_kopfs_wird_abgelehnt(lage: Lage) -> None:
    c1 = lage.hand()
    c2 = lage.hand("b.txt", "drei\n")
    _abgelehnt(lage, c1, "stammt nicht vom bisherigen Kopf", kopf_commit=c2, durchgang=2)


@pytest.mark.parametrize("vorher_aus", ["kopf", "ki-unterlauf"])
def test_neuaufsatz_ueber_der_basis_wird_vor_dem_schreiben_abgelehnt(
    lage: Lage, vorher_aus: str
) -> None:
    """Plan-Review F1/S1: Der bisherige Stand ist der Kopf oder der Commit eines angenommenen
    KI-Unterlaufs dieses Durchgangs; ein erzwungener Neuaufsatz über der Basis verwirft ihn."""
    c1 = lage.hand()
    spiegel_aktualisieren(lage.welt.zugang)
    roh(lage.welt.zugang.spiegel, "branch", "-f", ZWEIG, c1)  # die KI-Arbeit im Spiegel
    if vorher_aus == "kopf":
        lage.sp.aufgaben[lage.a.id] = replace(lage.sp.aufgaben[lage.a.id], kopf_commit=c1)
    else:
        lage.sp.lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=lage.a.id,
                schritt="umsetzung:1",
                art=LaufArt.KI,
                zustand=LaufZustand.ANGENOMMEN,
                runde=1,
                ausgabe=voll("umsetzung", commit=c1),
            )
        )
    d = lage.neu_aufsetzen()
    _abgelehnt(lage, d, "stammt nicht vom bisherigen Kopf")


def test_fremder_verlauf_ohne_basis_wird_abgelehnt(lage: Lage) -> None:
    roh(lage.welt.arbeit, "checkout", "-q", "--orphan", "waise")
    waise = lage.welt.commit("w.txt", "w\n", zweig="waise")
    roh(lage.welt.arbeit, "push", "-q", "--force", "origin", f"{waise}:refs/heads/{ZWEIG}")
    spiegel_aktualisieren(lage.welt.zugang)
    _abgelehnt(lage, waise, "stammt nicht vom bisherigen Kopf")


def test_roter_beweis_wird_abgelehnt_und_platz_abgebaut(lage: Lage) -> None:
    c = lage.hand()
    platz = PlatzErsatz(exit_code=1)
    with pytest.raises(Abgelehnt, match=r"Beweis von Schritt 2 nicht bestanden: `test b\.txt`"):
        lage.pruefen(c, platz)
    assert platz.abgebaut
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == ""


# Testwert für die Musterregel `zuweisung`, ohne Herstellervorsilbe (A302).
_MUSTERWERT = "Qw8Er5Ty2Ui9Op4As7Df1Gh"
_GEHEIME_AUSGABE = f'api_key = "{_MUSTERWERT}"' + "e" * 1995
# Erst schwärzen, dann die letzten 2000 Zeichen (A299, K8c 0a): Vom Wert bleibt nichts.
_ENDE = (GESCHWAERZT + "e" * 1995)[-2000:]


def test_beweisausgabe_wird_vor_dem_kuerzen_geschwaerzt(lage: Lage) -> None:
    """Befund 2 (K8b-Review): Ohne Schwärzen blieben die letzten Zeichen des Werts stehen."""
    c = lage.hand()
    beleg, _ = lage.pruefen(c, PlatzErsatz(ausgabe=_GEHEIME_AUSGABE))
    assert beleg.beweis_ausgabe == "Schritt 2: `test b.txt`, Exit 0\n" + _ENDE


def test_roter_beweis_meldet_die_ausgabe_geschwaerzt(lage: Lage) -> None:
    c = lage.hand()
    with pytest.raises(Abgelehnt) as fehler:
        lage.pruefen(c, PlatzErsatz(exit_code=1, ausgabe=_GEHEIME_AUSGABE))
    assert str(fehler.value).endswith("Exit 1\n" + _ENDE)


def test_pruefung_bei_aktivem_lauf_wird_abgelehnt(lage: Lage) -> None:
    c = lage.hand()
    lage.sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=lage.a.id,
            schritt="umsetzung:1",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=1,
        )
    )
    _abgelehnt(lage, c, "Es läuft schon ein Lauf")


def test_ohne_vorbereiteten_zweig_wird_abgelehnt(lage: Lage) -> None:
    _abgelehnt(lage, lage.basis, "Aufgabenzweig ist noch nicht vorbereitet", basis_commit="")


# --- abgedeckte Planschritte --------------------------------------------------------------------


def _angenommen(kennung: str, runde: int) -> Lauf:
    return Lauf(
        id=0,
        aufgabe_id=1,
        schritt=kennung,
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        runde=runde,
    )


def test_offene_planschritte() -> None:
    a = Aufgabe(id=1, schritt="umsetzung", plan=PLAN, durchgang=2)

    def nr(schritte: tuple[Any, ...]) -> list[int]:
        return [x["nr"] for x in schritte]

    assert nr(offene_planschritte(a, ())) == [1, 2, 3]
    assert nr(offene_planschritte(a, (_angenommen("umsetzung:1", 2),))) == [2, 3]
    assert nr(offene_planschritte(a, (_angenommen("umsetzung:1", 1),))) == [1, 2, 3]  # alt
    nach = replace(a, nacharbeit=SCHRITTE[1:])
    assert nr(offene_planschritte(nach, (_angenommen("umsetzung:n1", 2),))) == [3]


# --- handergebnis verlangt den Beleg ------------------------------------------------------------


def ausgestellt(a: Aufgabe, commit: str) -> Handcommit:
    """Ein als ausgestellt eingetragener Beleg für Kern-Tests ohne Spiegel (z. B. die Tabellen
    aus 03). Der Aufrufer hält den Rückgabewert, solange er ihn braucht (schwache Schlüssel).
    Eingetragen wird über dieselbe Stelle wie in `handumsetzung_pruefen` (R2)."""
    return dienst_modul._ausstellen(
        Handcommit(a.id, a.version, a.zweig, commit, commit, (), "", BEWEISE_AUSGEFUEHRT)
    )


def _unveraendert(lage: Lage, aufruf: Callable[[], None], muster: str, aufgabe_id: int = 0) -> None:
    nr = aufgabe_id or lage.a.id
    vorher = (lage.sp.aufgaben[nr], tuple(lage.sp.laeufe(nr)))
    with pytest.raises(Abgelehnt, match=muster):
        aufruf()
    assert (lage.sp.aufgaben[nr], tuple(lage.sp.laeufe(nr))) == vorher


def _echt(lage: Lage) -> tuple[str, Handcommit]:
    c = lage.hand()
    beleg, _ = lage.pruefen(c)
    return c, beleg


@pytest.mark.parametrize(
    "feld", ["beweis_ausgabe", "beweise", "commit", "geaenderte_dateien", "genannt"]
)
def test_umgeschriebener_beleg_wird_abgelehnt(lage: Lage, feld: str) -> None:
    """3.1 (A710, Plan-Review K8d R1): Das Register vergleicht den ganzen Inhalt. Ein echter
    Beleg, dessen Feld nachträglich umgeschrieben wird (gleiche Identität), gilt nicht mehr.
    Als anderer Commit dient ein echter der Testwelt (`lage.alt`), kein gebauter Wert."""
    c, beleg = _echt(lage)
    wert = {
        "commit": lage.alt,
        "genannt": lage.alt,
        "geaenderte_dateien": ("anders.txt",),
        "beweis_ausgabe": "alles grün",
        "beweise": BEWEISE_BAUSTUFE,
    }[feld]
    object.__setattr__(beleg, feld, wert)
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, c, beleg),
        "Der Beleg stammt nicht aus handumsetzung_pruefen",
    )


def test_register_nur_in_dienst() -> None:
    """Wächter zu 3.1: Das Register und seine Helfer kennt nur dienst.py (als Name, als Attribut
    eines Moduls oder als Import, auch mit Alias), und unter src/ schreibt niemand mit
    `object.__setattr__` in ein eingefrorenes Objekt (Review K8d C4, Befund 1)."""
    src = Path(__file__).resolve().parents[2] / "src"
    namen = {"_AUSGESTELLT", "_ausstellen", "_inhalt"}
    register: set[str] = set()
    setattr_: list[str] = []
    for datei in sorted(src.rglob("*.py")):
        pfad = datei.relative_to(src).as_posix()
        for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            if (
                (isinstance(knoten, ast.Name) and knoten.id in namen)
                or (isinstance(knoten, ast.Attribute) and knoten.attr in namen)
                or (isinstance(knoten, ast.alias) and knoten.name in namen)
            ):
                register.add(pfad)
            if (
                isinstance(knoten, ast.Attribute)
                and knoten.attr == "__setattr__"
                and isinstance(knoten.value, ast.Name)
                and knoten.value.id == "object"
            ):
                setattr_.append(pfad)
    assert register == {"schwabencode_kern/dienst.py"} and setattr_ == []


def test_kein_beleg_ist_abgelehnt_nicht_typeerror(lage: Lage) -> None:
    """Review K8d C4, Befund 2: Ein Objekt ohne schwache Referenz als Beleg ist `Abgelehnt`."""
    c = lage.hand()
    falsch: Any = ("kein", "Beleg")
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, c, falsch),
        "Der Beleg stammt nicht aus handumsetzung_pruefen",
    )


@dataclass
class AbbauKaputt(PlatzErsatz):
    """Wie `PlatzErsatz`, aber `abbauen` scheitert."""

    def abbauen(self) -> None:
        raise OSError("harmlos-abbau-7")


class _StrKaputt(OSError):
    def __str__(self) -> str:
        raise ValueError("str kaputt")


@dataclass
class AbbauGanzKaputt(PlatzErsatz):
    """`abbauen` wirft eine Ausnahme, deren Text sich nicht bilden lässt."""

    def abbauen(self) -> None:
        raise _StrKaputt()


def test_abbau_fehler_ohne_text_gibt_trotzdem_den_beleg(
    lage: Lage, caplog: pytest.LogCaptureFixture
) -> None:
    """Review K8d C4, Befund 4: Auch eine Ausnahme ohne bildbaren Text überdeckt nichts."""
    c = lage.hand()
    with caplog.at_level("ERROR", logger="schwabencode_kern.dienst"):
        beleg, _ = lage.pruefen(c, AbbauGanzKaputt())
    assert beleg.beweise == BEWEISE_AUSGEFUEHRT
    assert "Arbeitsplatz nicht abgebaut: _StrKaputt" in caplog.text


def test_abbau_fehler_nach_rotem_beweis_behaelt_den_grund(
    lage: Lage, caplog: pytest.LogCaptureFixture
) -> None:
    """3.2 (A711): Ein Fehler beim Abbauen überdeckt den Grund der Ablehnung nicht."""
    c = lage.hand()
    with caplog.at_level("ERROR", logger="schwabencode_kern.dienst"):
        with pytest.raises(Abgelehnt, match="Beweis von Schritt 2 nicht bestanden"):
            lage.pruefen(c, AbbauKaputt(exit_code=1))
    assert [r.levelname for r in caplog.records] == ["ERROR"]
    assert "Arbeitsplatz nicht abgebaut" in caplog.text


def test_abbau_fehler_nach_gruenen_beweisen_gibt_den_beleg(
    lage: Lage, caplog: pytest.LogCaptureFixture
) -> None:
    c = lage.hand()
    with caplog.at_level("ERROR", logger="schwabencode_kern.dienst"):
        beleg, _ = lage.pruefen(c, AbbauKaputt())
    assert beleg.beweise == BEWEISE_AUSGEFUEHRT
    assert "Arbeitsplatz nicht abgebaut" in caplog.text
    _hand_einreichen(lage, c, beleg)  # der Beleg gilt
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == c


def test_abbauprotokoll_geht_ueber_die_schwaerzung(
    lage: Lage, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan-Review K8d R4 (A719): Anschlusstest ohne Wert in Geheimnisform. Der Eintrag läuft
    über `dienst.schwaerzen` und trägt keinen Traceback."""
    monkeypatch.setattr(
        dienst_modul, "schwaerzen", lambda t: "MARKE:" + t.replace("harmlos-abbau-7", "ERSETZT")
    )
    c = lage.hand()
    with caplog.at_level("ERROR", logger="schwabencode_kern.dienst"):
        lage.pruefen(c, AbbauKaputt())
    assert "MARKE:" in caplog.text and "ERSETZT" in caplog.text
    assert "harmlos-abbau-7" not in caplog.text and "Traceback" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


def test_handergebnis_ohne_beleg_wird_abgelehnt(lage: Lage) -> None:
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, "c" * 40, None),
        "Der Commit ist nicht gegen den Aufgabenzweig geprüft",
    )


def test_beleg_einer_anderen_aufgabe_wird_abgelehnt(lage: Lage) -> None:
    """Auflage Leitstand 3a: gleiche Aufgabe."""
    c, beleg = _echt(lage)
    b = lage.sp.aufgabe_neu(replace(lage.sp.aufgaben[lage.a.id], id=0))
    _unveraendert(
        lage,
        lambda: lage.d.handergebnis(
            LEITUNG,
            b.id,
            voll("umsetzung", commit=c),
            nutzer="anna",
            kennung="umsetzung:hand",
            handcommit=beleg,
        ),
        "Stand hat sich geändert",
        aufgabe_id=b.id,
    )


def test_beleg_eines_anderen_commits_wird_abgelehnt(lage: Lage) -> None:
    """Auflage Leitstand 3b: gleicher Commit."""
    c, beleg = _echt(lage)
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, lage.basis, beleg),
        "geprüfte Commit ist ein anderer",
    )


def test_beleg_nach_versionswechsel_wird_abgelehnt(lage: Lage) -> None:
    """Auflage Leitstand 3c (TOCTOU): Hat sich die Aufgabe seit der Prüfung bewegt, neu prüfen."""
    c, beleg = _echt(lage)
    a = lage.sp.aufgaben[lage.a.id]
    lage.sp.aufgaben[lage.a.id] = replace(a, version=a.version + 1)
    _unveraendert(lage, lambda: _hand_einreichen(lage, c, beleg), "Stand hat sich geändert")


def test_selbst_gebauter_oder_veraenderter_beleg_wird_abgelehnt(lage: Lage) -> None:
    """Auflage Leitstand 1: Den Beleg kann das Web nicht selbst bauen, auch nicht per `replace`."""
    c, beleg = _echt(lage)
    a = lage.sp.aufgaben[lage.a.id]
    gebaut = Handcommit(a.id, a.version, a.zweig, c, c, (), "", BEWEISE_AUSGEFUEHRT)
    for falsch in (gebaut, replace(beleg, beweis_ausgabe="alles grün")):

        def einreichen(f: Handcommit = falsch) -> None:
            _hand_einreichen(lage, c, f)

        _unveraendert(lage, einreichen, "Der Beleg stammt nicht aus handumsetzung_pruefen")
    _hand_einreichen(lage, c, beleg)  # der echte gilt weiter
    assert lage.sp.aufgaben[lage.a.id].kopf_commit == c


def test_handergebnis_in_umsetzung_nur_als_umsetzung_hand(lage: Lage) -> None:
    beleg = ausgestellt(lage.sp.aufgaben[lage.a.id], "c" * 40)
    _unveraendert(
        lage,
        lambda: _hand_einreichen(lage, "c" * 40, beleg, kennung="umsetzung:1"),
        "Von Hand gilt umsetzung:hand",
    )


def test_beleg_an_anderer_kennung_wird_abgelehnt() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="erkundung", issue_nr=5))
    beleg = ausgestellt(a, "c" * 40)
    with pytest.raises(Abgelehnt, match="Ein Handcommit gehört nur zu umsetzung:hand"):
        Dienst(sp).handergebnis(LEITUNG, a.id, voll("erkundung"), nutzer="anna", handcommit=beleg)
    assert not sp.laeufe(a.id)


@pytest.mark.parametrize("weg", ["lauf_starten", "neu_starten"])
def test_umsetzung_hand_entsteht_nur_ueber_handergebnis(lage: Lage, weg: str) -> None:
    """Plan-Review F3: ein KI- oder Programmlauf `umsetzung:hand` wäre ein Weg zum Kopf ohne
    Prüfung; nach 05 §10.8 Z.413 entsteht der Lauf erst beim Absenden des Formulars."""
    f = getattr(lage.d, weg)
    _unveraendert(
        lage,
        lambda: f(
            LEITUNG,
            lage.a.id,
            nutzer="anna",
            kennung="umsetzung:hand",
            modellprofil="k",
            **({"art": LaufArt.KI} if weg == "lauf_starten" else {}),
        ),
        "umsetzung:hand entsteht nur über handergebnis",
    )


def test_handcommit_entsteht_nur_in_dienst() -> None:
    """S4 (A296): Den Beleg erzeugt nur `handumsetzung_pruefen`; kein anderes Modul baut ihn."""
    wurzel = Path(__file__).resolve().parents[2] / "src"
    treffer = sorted(
        str(p.relative_to(wurzel))
        for p in wurzel.rglob("*.py")
        if "Handcommit(" in p.read_text(encoding="utf-8")
    )
    assert treffer == ["schwabencode_kern/dienst.py"]
