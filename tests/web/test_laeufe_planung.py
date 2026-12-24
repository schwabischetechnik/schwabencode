# SPDX-License-Identifier: EUPL-1.2
"""Abnahme B4c P3 (plan-b4c-p23 §4.4, §7, §10; Auflagen 2 und 3 des Leitstands): Die 8 Schritte
der Positivliste laufen mit der Schein-KI und den Quellen aus einem echten Spiegel bis zum
erwarteten Ergebnis nach 03 (A595). Je Schritt endet eine fehlende Pflichtquelle sauber als
Programmfehler: `fehlgeschlagen`, Verbindung frei, Kommentar und Benachrichtigung, ohne
Wiederholung."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest

from schwabencode_kern import git
from schwabencode_kern.definition import laden
from schwabencode_kern.dienst import Akteur
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import Kette, Klasse, LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.laeufe import bruecke, platz
from schwabencode_web.laeufe.spiegel import (
    Spiegelfabrik,
    Spiegelstand,
    spiegel_hauptzweig,
    stand_lesen,
)
from schwabencode_web.projekte.models import Modellprofil, Projekt
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.ausgabe import voll
from tests.hilfen.spiegel import Ursprung, ursprung_anlegen
from tests.hilfen.web_seiten import Besetzung
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, name, zeile

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True)]

WURZEL = Path(__file__).resolve().parents[2]
PROJEKTDATEI = WURZEL / "tests" / "hilfen" / "testprojekt" / ".schwabencode" / "projekt.toml"
SCHRITTE = (
    "erkundung",
    "planentwurf",
    "plan-review",
    "plankorrektur",
    "f-sammeln",
    "f-ursache",
    "f-wege",
    "f-validieren",
)
# Der Inhalt, den die Schein-Antworten nennen (F-8, E13), dazu die Projektdatei.
DATEIEN = {
    "README.md": "# Beispiel\n\nDie Begrüßung nennt den Namen.\n",
    "src/beispiel.py": 'def begruessung(name):\n    return f"hallo {name}"\n',
    "src/seite.py": "from beispiel import begruessung\n\nprint(begruessung('Welt'))\n",
    "src/namen.py": "NAMEN = ['anna']\n",
    "tests/test_beispiel.py": "from beispiel import begruessung\n",
}
SCHEIN_FALL = "SCHEIN-FALL: standard"
FEHLERTEXT = (
    f"{SCHEIN_FALL}\n"
    "In `src/beispiel.py` liefert begruessung(name) bei leerem Namen ein Leerzeichen."
)
BESCHREIBUNG = "Ein kleines Python-Paket rechner"  # aus der Projektdatei
KONSUMENT = "src/seite.py:1: from beispiel import begruessung"


@dataclass
class Umgebung:
    b: Besetzung
    ursprung: Ursprung

    @property
    def fabrik(self) -> Spiegelfabrik:
        return lambda p: stand_lesen(self.ursprung.zugang, p.hauptzweig)


@pytest.fixture
def u(transactional_db: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Umgebung:
    b = bereit(monkeypatch)
    for profil in ("klein", "pruefer", "schreiber"):  # die Instanzprofile (Migration 0002)
        Modellprofil.objects.get_or_create(projekt=None, name=profil)
    ursprung = ursprung_anlegen(tmp_path)
    for pfad, inhalt in {
        **DATEIEN,
        ".schwabencode/projekt.toml": PROJEKTDATEI.read_text(encoding="utf-8"),
    }.items():
        ursprung.commit(pfad, inhalt)

    def leser(p: Projekt) -> Any:
        return partial(spiegel_hauptzweig, p, lesezugang_fuer=lambda _p: ursprung.zugang)

    monkeypatch.setattr(speicher, "hauptzweigleser", leser)
    return Umgebung(b, ursprung)


def _wartender(a: KernAufgabe, schritt: str) -> m.Schrittlauf:
    return m.Schrittlauf.objects.get(
        aufgabe_id=a.id, schritt=schritt, art=LaufArt.KI, zustand=LaufZustand.WARTEND
    )


def _ausfuehren(a: KernAufgabe, schritt: str, fabrik: Spiegelfabrik | None) -> m.Schrittlauf:
    x = _wartender(a, schritt)
    bruecke.lauf_starten_und_ausfuehren(x.pk, spiegel_fabrik=fabrik)
    x.refresh_from_db()
    return x


def _eingabe(x: m.Schrittlauf) -> str:
    return json.dumps(x.eingabe, ensure_ascii=False)


def _annehmen(u: Umgebung, a: KernAufgabe, x: m.Schrittlauf, **felder: Any) -> None:
    dienst_fuer(u.b.projekt).annehmen(
        Akteur(Rolle.ENTWICKLER),
        a.id,
        x.pk,
        name(u.b, "entwickler"),
        geaenderte_felder=felder or None,
    )


def test_positivliste_hat_die_8_schritte() -> None:
    assert platz.PLANUNG == frozenset(SCHRITTE)
    assert platz.PLANUNG <= platz.KENNUNGEN


# --- Hauptkette: erkundung → planentwurf → plan-review ----------------------------------------


def test_hauptkette_bis_plan_freigabe(u: Umgebung) -> None:
    """erkundung, planentwurf und plan-review laufen nacheinander mit der Schein-KI; jeden
    Folgelauf legt der Kern von selbst an (KI-Weg, K10). Ziel nach 03 und E9: plan-freigabe."""
    a = aufgabe(u.b, "erkundung", klasse=Klasse.NORMAL)
    lauf(u.b, a, "erkundung", LaufZustand.WARTEND, modellprofil="klein")

    x = _ausfuehren(a, "erkundung", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    # treffer_suche zu den Begriffen der Schein-KI (Begrüßung, greeting, Gruß, hallo)
    assert "README.md:3: Die Begrüßung nennt den Namen." in _eingabe(x)
    assert "src/beispiel.py:2: return f" in _eingabe(x)
    assert BESCHREIBUNG in _eingabe(x)  # projektbeschreibung (Frage begriffe)
    assert zeile(a).schritt == "planentwurf"

    x = _ausfuehren(a, "planentwurf", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    assert BESCHREIBUNG in _eingabe(x)  # projektbeschreibung
    assert "### src/beispiel.py" in _eingabe(x)  # dateien_aus_plan aus erkundung.treffer
    z = zeile(a)
    assert z.plan_entwurf and z.schritt == "plan-review"

    x = _ausfuehren(a, "plan-review", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    eingabe = _eingabe(x)
    assert "README.md" in eingabe and "trifft_zu" in eingabe  # behauptungen_pruefung
    assert "src/seite.py:1: from beispiel import begruessung" in eingabe  # konsumenten
    assert "### tests/test_beispiel.py" in eingabe  # dateien_aus_plan aus den Planschritten
    assert zeile(a).schritt == "plan-freigabe"
    entsch = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="entscheidungen")
    assert (entsch.art, entsch.zustand) == (LaufArt.UEBERSPRUNGEN, LaufZustand.ANGENOMMEN)


def test_plankorrektur_bis_plan_review(u: Umgebung) -> None:
    """plankorrektur: angenommen, `plan_runde + 1`, Aufgabe wieder in plan-review (03)."""
    a = aufgabe(
        u.b, "plankorrektur", klasse=Klasse.NORMAL, plan_runde=1, plan_entwurf=voll("planentwurf")
    )
    lauf(u.b, a, "entscheidungen", LaufZustand.ANGENOMMEN, runde=1, ausgabe=voll("entscheidungen"))
    lauf(u.b, a, "plankorrektur", LaufZustand.WARTEND, modellprofil="schreiber", runde=1)

    x = _ausfuehren(a, "plankorrektur", u.fabrik)

    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    assert "### src/beispiel.py" in _eingabe(x)  # dateien_aus_plan aus den Planschritten
    z = zeile(a)
    assert (z.schritt, z.plan_runde) == ("plan-review", 2)


# --- Fehlerkette: f-sammeln → f-ursache → f-wege → f-validieren --------------------------------


def test_fehlerkette_bis_f_freigabe(u: Umgebung) -> None:
    a = aufgabe(u.b, "f-sammeln", kette=Kette.FEHLER, beschreibung=FEHLERTEXT)
    lauf(u.b, a, "f-sammeln", LaufZustand.WARTEND, modellprofil="klein")

    x = _ausfuehren(a, "f-sammeln", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    eingabe = _eingabe(x)
    assert "src/beispiel.py:1: def begruessung(name):" in eingabe  # treffer_suche
    assert "src/beispiel.py geändert" in eingabe  # letzte_commits der Trefferdateien
    assert BESCHREIBUNG in eingabe  # projektbeschreibung
    assert SCHEIN_FALL not in eingabe  # fehlerbericht ohne die Zeile des Fallnamens (06 §2)
    assert zeile(a).schritt == "f-ursache"

    x = _ausfuehren(a, "f-ursache", u.fabrik)
    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler  # Annahme E+ (03 F2)
    eingabe = _eingabe(x)
    assert "### src/beispiel.py" in eingabe  # dateien_aus_plan aus sammlung
    assert "src/beispiel.py geändert" in eingabe  # letzte_commits derselben
    assert SCHEIN_FALL not in eingabe
    _annehmen(u, a, x, gewaehlt=1)
    assert zeile(a).schritt == "f-wege"

    x = _ausfuehren(a, "f-wege", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    eingabe = _eingabe(x)
    assert "### src/beispiel.py" in eingabe  # dateien_aus_plan aus ursache.wo
    assert KONSUMENT in eingabe  # konsumenten des Stamms beispiel
    assert zeile(a).schritt == "f-validieren"

    x = _ausfuehren(a, "f-validieren", u.fabrik)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    eingabe = _eingabe(x)
    assert KONSUMENT in eingabe  # konsumenten
    assert "### src/namen.py" in eingabe  # dateien_aus_plan aus wege[].dateien
    assert BESCHREIBUNG in eingabe  # projektbeschreibung
    assert zeile(a).schritt == "f-freigabe"


def test_kipaths_ausserhalb_des_baums_brechen_f_ursache_nicht(u: Umgebung) -> None:
    """Ein Pfad aus der KI-Ausgabe, den der Baum nicht kennt (Traceback-Pfad, `..`), geht nicht
    an `git log`: f-ursache läuft weiter, die optionale Quelle bleibt ohne ihn (Kalt-Review)."""
    a = aufgabe(u.b, "f-ursache", kette=Kette.FEHLER, beschreibung=FEHLERTEXT)
    stellen = [
        {"datei": "/srv/app/src/beispiel.py", "zeile": 1, "grund": "Traceback"},
        {"datei": "../ausserhalb.py", "zeile": 1, "grund": "Pfad nach oben"},
        {"datei": "src/beispiel.py", "zeile": 1, "grund": "Hier."},
    ]
    sammlung = voll("f-sammeln", betroffene_stellen=stellen)
    lauf(u.b, a, "f-sammeln", LaufZustand.ANGENOMMEN, ausgabe=sammlung)
    lauf(u.b, a, "f-ursache", LaufZustand.WARTEND, modellprofil="pruefer")

    x = _ausfuehren(a, "f-ursache", u.fabrik)

    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler
    assert "src/beispiel.py geändert" in _eingabe(x)


# --- Gegentests: fehlende Pflichtquelle → Programmfehler ---------------------------------------


def _kein_spiegel(u: Umgebung) -> Spiegelfabrik:
    return lambda p: stand_lesen(u.ursprung.zugang, "gibtsnicht")


def _aufgabe_im_schritt(u: Umgebung, schritt: str) -> KernAufgabe:
    """Die Aufgabe im Schritt `schritt` OHNE Vorgänger-Läufe, mit Plan nur dort, wo er keine
    Pflichtquelle des Gegentests ist."""
    fehler = schritt.startswith("f-")
    kw: dict[str, Any] = {"kette": Kette.FEHLER, "beschreibung": FEHLERTEXT} if fehler else {}
    if schritt == "plan-review":
        kw |= {"plan_runde": 1, "plan_entwurf": voll("planentwurf")}
    return aufgabe(u.b, schritt, klasse=Klasse.NORMAL, **kw)


GEGENTESTS: list[tuple[str, Callable[[Umgebung], Spiegelfabrik], str]] = [
    ("erkundung", _kein_spiegel, "GitFehler: Hauptzweig gibtsnicht fehlt im Spiegel"),
    ("planentwurf", lambda u: u.fabrik, "Pflichtquelle 'erkundung' fehlt"),
    ("plan-review", _kein_spiegel, "GitFehler: Hauptzweig gibtsnicht fehlt im Spiegel"),
    ("plankorrektur", lambda u: u.fabrik, "Pflichtquelle 'plan' fehlt"),
    ("f-sammeln", _kein_spiegel, "GitFehler: Hauptzweig gibtsnicht fehlt im Spiegel"),
    ("f-ursache", lambda u: u.fabrik, "Pflichtquelle 'sammlung' fehlt"),
    ("f-wege", lambda u: u.fabrik, "Pflichtquelle 'ursache' fehlt"),
    ("f-validieren", _kein_spiegel, "GitFehler: Hauptzweig gibtsnicht fehlt im Spiegel"),
]


def _sauber_gescheitert(a: KernAufgabe, schritt: str, x: m.Schrittlauf, text: str) -> None:
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert text in x.fehler and "AttributeError" not in x.fehler
    assert not m.Schrittlauf.objects.filter(zustand=LaufZustand.LAEUFT).exists()  # A534
    assert Benachrichtigung.objects.filter(aufgabe_id=a.id, ereignis="lauf_fehlgeschlagen")
    assert Outbox.objects.filter(aufgabe_id=a.id, aktion="kommentar_anlegen", lauf=x.pk)
    assert list(m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt=schritt)) == [x]


@pytest.mark.parametrize(("schritt", "fabrik", "text"), GEGENTESTS, ids=[g[0] for g in GEGENTESTS])
def test_fehlende_pflichtquelle_ist_programmfehler(
    u: Umgebung, schritt: str, fabrik: Callable[[Umgebung], Spiegelfabrik], text: str
) -> None:
    a = _aufgabe_im_schritt(u, schritt)
    profil = {"erkundung": "klein", "f-sammeln": "klein", "plan-review": "pruefer"}
    lauf(u.b, a, schritt, LaufZustand.WARTEND, modellprofil=profil.get(schritt, "schreiber"))

    x = _ausfuehren(a, schritt, fabrik(u))

    _sauber_gescheitert(a, schritt, x, text)


@pytest.mark.parametrize(
    ("schritt", "quelle"),
    [
        ("erkundung", "treffer_suche"),
        ("plan-review", "behauptungen_pruefung"),
        ("f-sammeln", "treffer_suche"),
        ("f-validieren", "konsumenten"),
    ],
)
def test_fabrik_fehlt_ist_pflichtquelle_fehlt(u: Umgebung, schritt: str, quelle: str) -> None:
    """§7: Ohne Spiegelfabrik fehlen die Spiegelquellen; nichts wird auf `None` aufgerufen. Die
    Vorgänger sind da, damit genau die Spiegelquelle fehlt (Kalt-Review: erkundung und
    f-validieren endeten im Gegentest oben schon am Spiegel, nicht am Paket)."""
    a = _aufgabe_im_schritt(u, schritt)
    if schritt == "f-validieren":
        lauf(u.b, a, "f-ursache", LaufZustand.ANGENOMMEN, ausgabe=voll("f-ursache"))
        lauf(u.b, a, "f-wege", LaufZustand.ANGENOMMEN, ausgabe=voll("f-wege"))
    profil = {"plan-review": "pruefer", "f-validieren": "schreiber"}.get(schritt, "klein")
    lauf(u.b, a, schritt, LaufZustand.WARTEND, modellprofil=profil)

    x = _ausfuehren(a, schritt, None)

    _sauber_gescheitert(a, schritt, x, f"PaketFehler: Pflichtquelle {quelle!r} fehlt")


class _Suchspion:
    def __init__(self) -> None:
        self.gesucht: list[str] = []

    def suchen(self, begriff: str) -> list[Any]:
        self.gesucht.append(begriff)
        return []


def test_begriffe_der_ki_ohne_leere_und_kurze() -> None:
    """Kalt-Review: `git grep -e ""` träfe jede Zeile. Begriffe der KI zählen erst ab 3 Zeichen,
    wie die Begriffe aus dem Fehlerbericht (A586); leere Namen sucht die Brücke nie."""
    spion = _Suchspion()
    quelle = bruecke._Quelle({}, cast(Spiegelstand, spion))
    frage = next(f for f in laden(bruecke.SCHRITTE, "erkundung").fragen if f.kennung == "begriffe")

    quelle.ergaenzen(frage, {"begriffe": ["", "  ", "ab", " hallo ", "Gruß"]})

    assert spion.gesucht == ["hallo", "Gruß"]
    assert bruecke._treffer(cast(Spiegelstand, spion), ["", " ", "a"]) == []
    assert spion.gesucht == ["hallo", "Gruß", "a"]


# --- git show in der Annahmetransaktion (Abschlussliste B4) ------------------------------------


def test_annahme_plan_review_liest_jede_datei_einmal(
    u: Umgebung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die Belegprüfung bei der Annahme liest unter `select_for_update` jede Datei mit einem
    eigenen `git show`. Gemessen: so viele Aufrufe wie verschiedene gelesene Dateien, auch wenn
    zwei Behauptungen dieselbe Datei prüfen und ein Glob drei Dateien trifft."""
    pruefungen = [
        {"art": "muster_vorhanden", "pfad": "README.md", "muster": "Begrüßung", "erwartet": None},
        {"art": "muster_fehlt", "pfad": "README.md", "muster": "Abschied", "erwartet": None},
        {"art": "muster_vorhanden", "pfad": "src/*.py", "muster": "begruessung", "erwartet": None},
    ]
    plan = voll(
        "planentwurf",
        behauptungen=[{"text": f"Behauptung {i}", "pruefung": p} for i, p in enumerate(pruefungen)],
    )
    a = aufgabe(u.b, "plan-review", klasse=Klasse.NORMAL, plan_runde=1, plan_entwurf=plan)
    gelesen: list[str] = []
    echt = git.datei_lesen

    def zaehlen(zugang: git.GitZugang, commit: str, pfad: str) -> bytes:
        gelesen.append(pfad)
        return echt(zugang, commit, pfad)

    monkeypatch.setattr(git, "datei_lesen", zaehlen)

    dienst_fuer(u.b.projekt).handergebnis(
        Akteur(Rolle.ENTWICKLER),
        a.id,
        voll("plan-review"),
        kennung="plan-review",
        nutzer=name(u.b, "entwickler"),
    )

    assert sorted(gelesen) == ["README.md", "src/beispiel.py", "src/namen.py", "src/seite.py"]
    assert zeile(a).schritt != "plan-review"
