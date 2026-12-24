# SPDX-License-Identifier: EUPL-1.2
"""Arbeitsschleife, Modus „arbeiten“ (06 §4): Werkzeuge, Grenzen, Kürzung, Abschluss.

Sicherheitskritisch (Pfade, erlaubte Befehle, Schwärzung): Jede Ablehnung hat einen Zeugen, dass
im Arbeitsplatz nichts geschah (Datei unverändert, Markerdatei fehlt, `status --porcelain` leer).
"""

import json
import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import arbeitsschleife as s
from schwabencode_kern import ausfuehrer
from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz
from schwabencode_kern.ausfuehrer import Modellprofil, ScheinEinstellung
from schwabencode_kern.definition import Frage, laden
from schwabencode_kern.paket import Rohdaten
from tests.hilfen.uhr import FestUhr
from tests.kern.test_arbeitsplatz_lokal import Quelle, git_roh, quelle  # noqa: F401

WURZEL = Path(__file__).resolve().parents[2]
GEHEIM = "geheim-wert-9f8e7d6c5b4a"
BEFEHLE = {
    "test": "grep -q zwei a.txt",
    "rot": "exit 3",
    "einrichten": "touch einrichten.marke",
    "marke": "touch marke.txt",
    "zeigen": "printf '%s\\n' \"$@\"; echo " + GEHEIM,
    "viel": "head -c 9000 /dev/zero | tr '\\0' x; echo ENDE",
}
ERLAUBT = frozenset(BEFEHLE)
GRUEN = s.Beweis("test", (), "gruen")
VORGABE = s.Grenzen()


class Melder:
    def __init__(self) -> None:
        self.aufrufe: list[tuple[int, str, bool, str]] = []

    def werkzeug(
        self,
        nummer: int,
        werkzeug: str,
        argumente: Any,
        ergebnis: str,
        erfolg: bool,
        dauer_ms: int,
    ) -> None:
        self.aufrufe.append((nummer, werkzeug, erfolg, ergebnis))


@pytest.fixture
def platz(quelle: Quelle) -> Iterator[LokalArbeitsplatz]:  # noqa: F811
    p = LokalArbeitsplatz(BEFEHLE, ERLAUBT)
    p.aufbauen(quelle.buendel, "main", quelle.zweiter)
    yield p
    p.abbauen()


def _status(p: LokalArbeitsplatz) -> str:
    return p.git("status", "--porcelain").ausgabe.strip()


def runde(werkzeug: str, **argumente: Any) -> str:
    leer = dict.fromkeys(
        (
            "pfad",
            "ab_zeile",
            "zeilen",
            "muster",
            "alt",
            "neu",
            "befehl",
            "befehlsargumente",
            "zusammenfassung",
        )
    )
    return json.dumps({"ueberlegung": "", "werkzeug": werkzeug, "argumente": {**leer, **argumente}})


def skript(*antworten: str) -> tuple[s.Anfrage, list[Sequence[tuple[str, str]]]]:
    rest = list(antworten)
    gesehen: list[Sequence[tuple[str, str]]] = []

    def anfrage(verlauf: Sequence[tuple[str, str]], rest_s: int) -> s.Rundenantwort:
        gesehen.append(list(verlauf))
        return s.Rundenantwort(rest.pop(0) if rest else runde("fertig"), 10, 5)

    return anfrage, gesehen


def laufen(
    p: LokalArbeitsplatz,
    *antworten: str,
    beweis: s.Beweis | None = GRUEN,
    grenzen: s.Grenzen = VORGABE,
    budget: int = 10**6,
    melder: Melder | None = None,
) -> s.Schleifenergebnis:
    anfrage, _ = skript(*antworten)
    return s.schleife(
        p,
        system="SYS",
        eingabe="EIN",
        anfrage=anfrage,
        uhr=FestUhr(),
        melder=melder or Melder(),
        grenzen=grenzen,
        beweis=beweis,
        erlaubt=ERLAUBT,
        zeitlimit_befehl_s=30,
        budget_zeichen=budget,
        bekannt=(GEHEIM,),
    )


# --- aendern: Pfadregel (06 Z.126) ------------------------------------------------------------

ABGELEHNT = [
    "",
    ".",
    "../x",
    "/tmp/x",
    ".git/config",
    "a/.git/x",
    ".schwabencode/schritte/x.toml",
    "./.schwabencode/x",
    ".Schwabencode/x",
    "x\x00y",
    "x\ny",
]


@pytest.mark.parametrize("pfad", ABGELEHNT)
def test_aendern_lehnt_pfad_ab_ohne_wirkung(platz: LokalArbeitsplatz, pfad: str) -> None:
    text, erfolg = s.aendern(platz, {"pfad": pfad, "alt": "", "neu": "boese"})
    assert not erfolg and text
    assert _status(platz) == ""


def test_aendern_folgt_keinem_verweis_nach_aussen(platz: LokalArbeitsplatz, tmp_path: Path) -> None:
    draussen = tmp_path / "draussen.txt"
    draussen.write_text("vorher\n")
    os.symlink(draussen, platz.arbeitsverzeichnis / "v")
    m = Melder()
    with pytest.raises(s.GrenzeErreicht):
        laufen(
            platz,
            runde("aendern", pfad="v", alt="vorher", neu="nachher"),
            melder=m,
            grenzen=s.Grenzen(max_runden=1),
        )
    assert draussen.read_text() == "vorher\n"
    assert m.aufrufe[0][1:3] == ("aendern", False)


def test_aendern_anlegen_ersetzen_loeschen(platz: LokalArbeitsplatz) -> None:
    assert s.aendern(platz, {"pfad": "neu/b.txt", "alt": None, "neu": "b\n"}) == ("angelegt", True)
    assert s.aendern(platz, {"pfad": "neu/b.txt", "alt": "", "neu": "x"})[1] is False
    assert s.aendern(platz, {"pfad": "a.txt", "alt": "zwei", "neu": "drei"}) == ("geändert", True)
    assert platz.lesen("a.txt") == b"drei\n"
    assert s.aendern(platz, {"pfad": "a.txt", "alt": "fehlt", "neu": "y"})[1] is False
    s.aendern(platz, {"pfad": "c.txt", "alt": "", "neu": "q q\n"})
    assert s.aendern(platz, {"pfad": "c.txt", "alt": "q", "neu": "r"}) == (
        "alt kommt 2-mal vor, es muss genau einmal sein",
        False,
    )
    assert s.aendern(platz, {"pfad": "c.txt", "alt": "q q\n", "neu": ""}) == ("gelöscht", True)
    assert not (platz.arbeitsverzeichnis / "c.txt").exists()


# --- ausfuehren: erlaubte Namen, Argumentregel, Schwärzung (06 §4) ----------------------------


@pytest.mark.parametrize(
    "argumente",
    [
        {"befehl": "einrichten"},
        {"befehl": "unbekannt"},
        {"befehl": None},
        {"befehl": "marke", "befehlsargumente": ["a b"]},
        {"befehl": "marke", "befehlsargumente": ["$(touch x)"]},
        {"befehl": "marke", "befehlsargumente": ["a;b"]},
        {"befehl": "marke", "befehlsargumente": ["x\ny"]},
        {"befehl": "marke", "befehlsargumente": "a"},
    ],
)
def test_ausfuehren_lehnt_ab_ohne_wirkung(platz: LokalArbeitsplatz, argumente: Any) -> None:
    text, erfolg = s.ausfuehren(platz, argumente, erlaubt=ERLAUBT, zeitlimit_s=30)
    assert not erfolg and text
    assert _status(platz) == ""  # weder einrichten.marke noch marke.txt noch x


def test_ausfuehren_nur_erlaubte_namen(platz: LokalArbeitsplatz) -> None:
    text, erfolg = s.ausfuehren(platz, {"befehl": "marke"}, erlaubt={"test"}, zeitlimit_s=30)
    assert (text, erfolg) == ("Befehl nicht erlaubt: 'marke'", False)
    assert _status(platz) == ""


def test_ausfuehren_ausgabe_geschwaerzt_und_vom_ende_gekuerzt(platz: LokalArbeitsplatz) -> None:
    text, erfolg = s.ausfuehren(
        platz,
        {"befehl": "zeigen", "befehlsargumente": ["a=1"]},
        erlaubt=ERLAUBT,
        zeitlimit_s=30,
        bekannt=(GEHEIM,),
    )
    assert erfolg and text.startswith("Exit 0\n") and "a=1" in text and GEHEIM not in text
    lang, _ = s.ausfuehren(platz, {"befehl": "viel"}, erlaubt=ERLAUBT, zeitlimit_s=30)
    assert lang.endswith("ENDE\n") and len(lang) == len("Exit 0\n") + s.AUSGABE_GRENZE


# --- Schleife: Ablauf und Grenzen (06 §4) -----------------------------------------------------


def test_schleife_bis_fertig_mit_beweis(platz: LokalArbeitsplatz) -> None:
    m = Melder()
    erg = laufen(
        platz,
        runde("lesen", pfad="a.txt"),
        "kein JSON",
        runde("aendern", pfad="a.txt", alt="zwei", neu="zwei und mehr"),
        runde("fertig", zusammenfassung="erledigt"),
        melder=m,
    )
    assert (erg.zusammenfassung, erg.runden, len(erg.rohausgaben)) == ("erledigt", 4, 4)
    assert erg.beweis_ausgabe.startswith("`test`: Exit 0, erwartet gruen")
    assert [(n, w, e) for n, w, e, _ in m.aufrufe] == [
        (1, "lesen", True),
        (3, "aendern", True),
        (4, "fertig", True),
    ]


def test_ungueltige_runde_bekommt_reparaturhinweis(platz: LokalArbeitsplatz) -> None:
    anfrage, gesehen = skript("kein JSON", runde("fertig", zusammenfassung="z"))
    s.schleife(
        platz,
        system="S",
        eingabe="E",
        anfrage=anfrage,
        uhr=FestUhr(),
        melder=Melder(),
        grenzen=s.Grenzen(),
        beweis=None,
        erlaubt=ERLAUBT,
        zeitlimit_befehl_s=30,
        budget_zeichen=10**6,
    )
    assert gesehen[1][-2] == ("assistant", "kein JSON")
    assert gesehen[1][-1][1].startswith("Deine Antwort war ungültig")


def test_beweis_rot_geht_weiter_dann_grenze(platz: LokalArbeitsplatz) -> None:
    m = Melder()
    with pytest.raises(s.GrenzeErreicht, match="Beweis 2-mal nicht bestanden"):
        laufen(
            platz,
            runde("fertig", zusammenfassung="a"),
            runde("lesen", pfad="a.txt"),
            runde("fertig", zusammenfassung="b"),
            beweis=s.Beweis("rot", (), "gruen"),
            grenzen=s.Grenzen(max_beweisversuche=2),
            melder=m,
        )
    assert m.aufrufe[0][3].startswith("Beweis nicht bestanden: `rot`: Exit 3, erwartet gruen")


def test_nachstelltest_erwartet_rot(platz: LokalArbeitsplatz) -> None:
    erg = laufen(platz, runde("fertig", zusammenfassung="rot"), beweis=s.Beweis("rot", (), "rot"))
    assert erg.zusammenfassung == "rot"


def test_rundengrenze(platz: LokalArbeitsplatz) -> None:
    with pytest.raises(s.GrenzeErreicht, match="Rundengrenze erreicht") as e:
        laufen(
            platz,
            *[runde("lesen", pfad=f"x{i}") for i in range(5)],
            grenzen=s.Grenzen(max_runden=3),
        )
    assert len(e.value.rohausgaben) == 3


def test_gleiche_aufrufe(platz: LokalArbeitsplatz) -> None:
    with pytest.raises(s.GrenzeErreicht, match="3-mal in Folge"):
        laufen(platz, *[runde("lesen", pfad="a.txt")] * 3, grenzen=s.Grenzen(max_gleiche_aufrufe=2))


def test_zeitlimit(platz: LokalArbeitsplatz) -> None:
    uhr = FestUhr()

    def anfrage(verlauf: Sequence[tuple[str, str]], rest_s: int) -> s.Rundenantwort:
        uhr.vor(60)
        return s.Rundenantwort(runde("lesen", pfad=f"x{len(verlauf)}"), 1, 1)

    with pytest.raises(s.GrenzeErreicht, match="Zeitlimit des Laufs erreicht"):
        s.schleife(
            platz,
            system="S",
            eingabe="E",
            anfrage=anfrage,
            uhr=uhr,
            melder=Melder(),
            grenzen=s.Grenzen(zeitlimit_s=100),
            beweis=None,
            erlaubt=ERLAUBT,
            zeitlimit_befehl_s=30,
            budget_zeichen=10**6,
        )


def test_werkzeugergebnis_geschwaerzt(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("g.txt", f"schluessel = {GEHEIM}\n".encode())
    m = Melder()
    laufen(platz, runde("lesen", pfad="g.txt"), beweis=None, melder=m)
    assert GEHEIM not in m.aufrufe[0][3]


def test_kuerzen_aelteste_ergebnisse_zuerst() -> None:
    verlauf = [s._Eintrag("system", "S" * 10), s._Eintrag("user", "E" * 10)]
    for i in range(6):
        verlauf += [s._Eintrag("assistant", "a"), s._Eintrag("user", "R" * 100, "lesen", f"d{i}")]
    gekuerzt = s._verlauf_einpassen(verlauf, 400)
    assert gekuerzt[:2] == [("system", "S" * 10), ("user", "E" * 10)]
    assert [t for r, t in gekuerzt[3:7:2]] == [
        "[Ergebnis von lesen d0 ausgelassen]",
        "[Ergebnis von lesen d1 ausgelassen]",
    ]
    assert [t for _, t in gekuerzt[7::2]] == ["R" * 100] * 4  # die letzten vier Runden


# --- Abschluss: Commit und Zurücksetzen (06 §4, 07 §6) ---------------------------------------


def test_commit_nachricht() -> None:
    lang = "Ziel " * 30
    n = s.commit_nachricht(2, lang, 7, 13)
    kopf, leer, *marken = n.split("\n")
    assert kopf.startswith("Schritt 2: Ziel Ziel") and len(kopf) == 72 and leer == ""
    assert marken == ["Schwabencode-Aufgabe: #7", "Schwabencode-Lauf: 13"]


def test_festschreiben_und_zuruecksetzen(platz: LokalArbeitsplatz, quelle: Quelle) -> None:  # noqa: F811
    assert s.festschreiben(platz, "nichts") is None
    platz.schreiben("a.txt", b"drei\n")
    neu = s.festschreiben(platz, s.commit_nachricht(1, "drei", 1, 1))
    assert neu and neu != quelle.zweiter and _status(platz) == ""
    platz.schreiben("a.txt", b"vier\n")
    platz.schreiben("frei.txt", b"x")
    s.zuruecksetzen(platz, neu)
    assert platz.lesen("a.txt") == b"drei\n" and _status(platz) == ""


# --- ausfuehrer.arbeiten mit der Schein-KI (06 §2 „Arbeitsschleife“) --------------------------


class Roh:
    def holen(self) -> Rohdaten:
        return {
            "planschritt": "Schritt 1: a.txt sagt zwei",
            "akzeptanzkriterien": "AK",
            "befunde_belegt": "keine",
            "pruefergebnisse": "keine",
        }

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        return {}


@pytest.mark.parametrize("fall", ["standard", "ungueltig"])
def test_arbeiten_mit_schein_folge(platz: LokalArbeitsplatz, tmp_path: Path, fall: str) -> None:
    ordner = tmp_path / "schein"
    ordner.mkdir()
    folge = [
        json.loads(runde("lesen", pfad="a.txt")),
        json.loads(runde("fertig", zusammenfassung="ok")),
    ]
    (ordner / "folge.json").write_text(json.dumps(folge))
    uhr = FestUhr()
    profil = Modellprofil("schreiber", "m")
    gateway = ausfuehrer.gateway_fuer(profil, ScheinEinstellung(ordner, fall), uhr=uhr)
    m = Melder()
    erg = ausfuehrer.arbeiten(
        laden(WURZEL / "schritte", "umsetzung"),
        profil,
        Roh(),
        gateway,
        uhr,
        m,
        platz,
        beweis=s.Beweis("test", (), "gruen"),
        erlaubt=ERLAUBT,
        zeitlimit_befehl_s=30,
    )
    assert erg.ausgabe["zusammenfassung"] == "ok" and erg.ausgabe["commit"] is None
    assert erg.modell == "schein" and [w for _, w, _, _ in m.aufrufe] == ["lesen", "fertig"]
    assert len(erg.rohausgaben) == (3 if fall == "ungueltig" else 2)


# --- Befunde des kalten Reviews (Kalt-Review B5-Schleife, 21.12.) ------------------------------


def _abgelehnt(p: LokalArbeitsplatz, antwort: str) -> tuple[bool, str]:
    m = Melder()
    laufen(p, antwort, beweis=None, melder=m)
    return m.aufrufe[0][2], m.aufrufe[0][3]


@pytest.mark.parametrize(
    "antwort",
    [
        runde("suchen", muster="x", pfad="gibtsnicht"),
        runde("aendern", pfad="verz", alt=None, neu="x"),
        runde("aendern", pfad="neu.txt", alt=None, neu="\ud800"),
    ],
)
def test_werkzeugfehler_wird_ergebnis(platz: LokalArbeitsplatz, antwort: str) -> None:
    (platz.arbeitsverzeichnis / "verz").mkdir()
    erfolg, text = _abgelehnt(platz, antwort)
    assert not erfolg and text and _status(platz) == ""


def test_binaerdatei_wird_nicht_ueberschrieben(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("bild.png", b"\x89PNG\xff\xfe")
    assert s.aendern(platz, {"pfad": "bild.png", "alt": None, "neu": "ersetzt"})[1] is False
    assert platz.lesen("bild.png") == b"\x89PNG\xff\xfe"


def test_schwabencode_ueber_verweis_wird_nicht_festgeschrieben(platz: LokalArbeitsplatz) -> None:
    w = platz.arbeitsverzeichnis
    (w / ".schwabencode").mkdir()
    (w / ".schwabencode" / "projekt.toml").write_text("x=1\n")
    git_roh(w, "add", "-A")
    git_roh(w, "commit", "-q", "-m", "def")
    kopf = git_roh(w, "rev-parse", "HEAD")
    os.symlink(".schwabencode", w / "cfg")
    assert s.aendern(platz, {"pfad": "cfg/projekt.toml", "alt": "x=1", "neu": "x=2"})[1]
    with pytest.raises(s.GrenzeErreicht, match="unter .schwabencode/"):
        s.festschreiben(platz, "n")
    assert git_roh(w, "rev-parse", "HEAD") == kopf


def test_geschuetzt_geaendert() -> None:
    status = ' M a.txt\n?? .schwabencode/\nR  x -> .Schwabencode/y\n M "./.schwabencode/z w"\n'
    assert s.geschuetzt_geaendert(status) == [
        ".schwabencode/",
        ".Schwabencode/y",
        '"./.schwabencode/z w"',
    ]


@pytest.mark.parametrize("befehl", ["fehlt", "einrichten"])
def test_beweis_nicht_erlaubt_zaehlt_als_fehlversuch(platz: LokalArbeitsplatz, befehl: str) -> None:
    with pytest.raises(s.GrenzeErreicht, match="Beweis 1-mal nicht bestanden"):
        laufen(
            platz,
            runde("fertig", zusammenfassung="z"),
            beweis=s.Beweis(befehl, (), "gruen"),
            grenzen=s.Grenzen(max_beweisversuche=1),
        )
    assert _status(platz) == ""  # einrichten.marke entstand nicht


class Zaehlplatz(LokalArbeitsplatz):
    def __init__(self, *a: Any) -> None:
        super().__init__(*a)
        self.limits: list[int] = []

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Any:
        self.limits.append(zeitlimit_s)
        return super().ausfuehren(befehl, argumente, zeitlimit_s)


def test_befehle_gekappt_auf_restzeit(quelle: Quelle) -> None:  # noqa: F811
    p = Zaehlplatz(BEFEHLE, ERLAUBT)
    p.aufbauen(quelle.buendel, "main", quelle.zweiter)
    uhr = FestUhr()
    antworten = [runde("ausfuehren", befehl="marke"), runde("fertig", zusammenfassung="z")]

    def anfrage(verlauf: Sequence[tuple[str, str]], rest_s: int) -> s.Rundenantwort:
        uhr.vor(80)
        return s.Rundenantwort(antworten.pop(0), 1, 1)

    try:
        s.schleife(
            p,
            system="S",
            eingabe="E",
            anfrage=anfrage,
            uhr=uhr,
            melder=Melder(),
            grenzen=s.Grenzen(zeitlimit_s=200),
            beweis=GRUEN,
            erlaubt=ERLAUBT,
            zeitlimit_befehl_s=900,
            budget_zeichen=10**6,
        )
    finally:
        p.abbauen()
    assert p.limits == [120, 40]


PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    + "".join("MIIEow" + "A1b2C3d4E5f6G7h8" * 3 + "Zz\n" for _ in range(4))
    + "-----END RSA PRIVATE KEY-----\n"
)


@pytest.mark.parametrize(
    "antwort",
    [runde("lesen", pfad="k.pem", ab_zeile=2, zeilen=2), runde("suchen", muster="MIIEow")],
)
def test_mehrzeiliges_geheimnis_im_ausschnitt_geschwaerzt(
    platz: LokalArbeitsplatz, antwort: str
) -> None:
    platz.schreiben("k.pem", PEM.encode())
    erfolg, text = _abgelehnt(platz, antwort)
    assert erfolg and "A1b2C3d4" not in text


def test_zeitlimit_beim_anbieter_ist_grenze(platz: LokalArbeitsplatz) -> None:
    uhr = FestUhr()

    def anfrage(verlauf: Sequence[tuple[str, str]], rest_s: int) -> s.Rundenantwort:
        uhr.vor(rest_s)
        raise RuntimeError("Zeitlimit beim Anbieter")

    with pytest.raises(s.GrenzeErreicht, match="Zeitlimit des Laufs"):
        s.schleife(
            platz,
            system="S",
            eingabe="E",
            anfrage=anfrage,
            uhr=uhr,
            melder=Melder(),
            grenzen=s.Grenzen(zeitlimit_s=100),
            beweis=None,
            erlaubt=ERLAUBT,
            zeitlimit_befehl_s=30,
            budget_zeichen=10**6,
        )


def test_kuerzen_laesst_reparaturhinweis() -> None:
    verlauf = [s._Eintrag("system", "S"), s._Eintrag("user", "E")]
    verlauf += [s._Eintrag("assistant", "x"), s._Eintrag("user", "Deine Antwort war ungültig" * 9)]
    verlauf += [s._Eintrag("assistant", "a"), s._Eintrag("user", "R" * 100, "lesen", "d")] * 5
    gekuerzt = s._verlauf_einpassen(verlauf, 10)
    assert gekuerzt[3][1].startswith("Deine Antwort war ungültig")


def test_melder_bekommt_geschwaerzte_argumente(platz: LokalArbeitsplatz) -> None:
    gesehen: list[Any] = []

    class M(Melder):
        def werkzeug(self, nummer: int, werkzeug: str, argumente: Any, *rest: Any) -> None:
            gesehen.append(argumente)

    laufen(platz, runde("aendern", pfad="n.txt", alt=None, neu=GEHEIM), beweis=None, melder=M())
    assert GEHEIM not in json.dumps(gesehen)


def test_nul_im_geheimnis_wird_vor_dem_schwaerzen_entfernt(platz: LokalArbeitsplatz) -> None:
    """Kalt-Review B5: Ein Geheimnis mit eingestreutem NUL (etwa UTF-16) entginge den Mustern;
    erst NUL weg, dann schwärzen, für Melder und Verlauf der KI."""
    verschraenkt = "\x00".join(GEHEIM)
    platz.schreiben("u16.txt", f"token = {verschraenkt}\n".encode())
    m = Melder()
    anfrage, gesehen = skript(
        runde("lesen", pfad="u16.txt"),
        runde("ausfuehren", befehl="zeigen", befehlsargumente=[verschraenkt]),
    )
    s.schleife(
        platz,
        system="SYS",
        eingabe="EIN",
        anfrage=anfrage,
        uhr=FestUhr(),
        melder=m,
        grenzen=VORGABE,
        beweis=None,
        erlaubt=ERLAUBT,
        zeitlimit_befehl_s=30,
        budget_zeichen=10**6,
        bekannt=(GEHEIM,),
    )
    gemeldet = " ".join(e for _, _, _, e in m.aufrufe)
    assert m.aufrufe and GEHEIM not in gemeldet and "\x00" not in gemeldet
    assert all(GEHEIM not in t.replace("\x00", "") for v in gesehen for _, t in v)
