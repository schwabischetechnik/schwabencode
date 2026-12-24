# SPDX-License-Identifier: EUPL-1.2
"""Umsetzung von Hand im Formular (05 §10.8 Z.413, A293, A697–A699, A740; Maske
12-handformular-umsetzung): Prüfung gegen den Aufgabenzweig im Request, Beleg an `handergebnis`,
Ablehnungen am Feld „Commit“, Vermerk „Beweise nicht ausgeführt (Baustufe)“ in B3."""

import ast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import dienst as kern_dienst
from schwabencode_kern.zustand import AufgabeZustand
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.speicher import dienst_fuer
from tests.hilfen.ausgabe import voll
from tests.hilfen.spiegel import Ursprung, git_roh
from tests.web.handlung_hilfen import aufgabe, bereit, senden
from tests.web.handumsetzung_hilfen import Aufbau, aufbauen, zeile_von

pytestmark = pytest.mark.db

WEB = Path(__file__).resolve().parents[2] / "src" / "schwabencode_web"


@pytest.fixture
def u(db: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Aufbau:
    return aufbauen(monkeypatch, tmp_path)


def _text(antwort: Any) -> str:
    return str(antwort.content.decode())


def _am_feld(antwort: Any, text: str) -> None:
    """Maske 12: der Fehler steht am Feld „Commit“, das Feld ist als ungültig markiert."""
    inhalt = _text(antwort)
    assert antwort.status_code == 409, inhalt[-1500:]
    assert text in inhalt, inhalt[-1500:]
    feld = inhalt[inhalt.index('name="/commit"') - 400 : inhalt.index('name="/commit"') + 400]
    assert 'aria-invalid="true"' in feld, feld


@pytest.mark.echter_spiegel
def test_handergebnis_planentwurf_meldet_lesefehler(
    db: None, planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    planspiegel.commit(".schwabencode/projekt.toml", "[befehle")
    b = bereit(monkeypatch)
    a = aufgabe(b, "planentwurf")
    daten = sf.formdaten(sf.formschema_fuer("planentwurf"), voll("planentwurf"))
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/planentwurf/hand/"
    antwort = senden(b, "entwickler", url, {**daten, "erwartete_version": str(a.version)})
    assert antwort.status_code == 409 and antwort.context["fehlerzahl"] == 0
    text = "Die Projektdatei .schwabencode/projekt.toml ist auf dem Hauptzweig nicht lesbar: "
    text += "1 Fehler"
    assert antwort.context["meldung"] == text and text in _text(antwort)


def test_umsetzung_hand_mit_pruefung_wird_angenommen(u: Aufbau) -> None:
    commit = u.commit_auf_dem_zweig()
    antwort = u.senden(commit[:12])
    assert antwort.status_code == 302, _text(antwort)[-1500:]
    z = zeile_von(u)
    assert z.kopf_commit == commit
    lauf = m.Schrittlauf.objects.get(aufgabe=z, schritt="umsetzung:hand")
    assert (lauf.art, lauf.zustand) == ("mensch", "angenommen")
    assert lauf.ausgabe["commit"] == commit
    assert lauf.ausgabe["geaenderte_dateien"] == ["rechner/neu.py"]
    assert lauf.ausgabe["beweis_ausgabe"] == kern_dienst.VERMERK_BAUSTUFE
    # Netzweg: die Spiegel-Aktualisierung lief durch das Tor der Verbindung (04 Z.146).
    assert u.tore == ["git_zugriff"]


def _fremder_commit(u: Aufbau) -> str:
    return u.ursprung.commit("FREMD.md", "auf main\n", zweig="main")


@pytest.mark.parametrize(
    ("fall", "text"),
    [
        ("fremder_zweig", "liegt nicht auf dem Aufgabenzweig"),
        ("unbekannt", "gibt es nicht"),
        ("keine_kennung", "ist keine Commit-Kennung"),
        ("kein_nachfahre", "stammt nicht vom bisherigen Kopf"),
        ("nicht_die_spitze", "ist nicht die Spitze des Aufgabenzweigs"),
    ],
)
def test_ablehnung_der_pruefung_steht_am_feld_commit(u: Aufbau, fall: str, text: str) -> None:
    """A740: Der Grund des Kerns steht wörtlich am Feld, Status 409, nichts geändert, die Eingabe
    bleibt im Formular."""
    if fall == "fremder_zweig":
        commit = _fremder_commit(u)
    elif fall == "unbekannt":
        commit = "d" * 40
    elif fall == "keine_kennung":
        commit = "kein-commit"
    else:
        aelter = u.commit_auf_dem_zweig("rechner/a.py")
        neuer = u.commit_auf_dem_zweig("rechner/b.py", "b = 2\n")
        if fall == "kein_nachfahre":  # der bisherige Kopf ist schon der neuere Commit
            m.Aufgabe.objects.filter(pk=u.aufgabe_id).update(kopf_commit=neuer)
        commit = aelter
    vorher = u.stand()
    antwort = u.senden(commit)
    _am_feld(antwort, text)
    assert u.stand() == vorher
    assert f'value="{commit}"' in _text(antwort)


def test_zweig_nicht_vorbereitet_steht_am_feld(u: Aufbau) -> None:
    m.Aufgabe.objects.filter(pk=u.aufgabe_id).update(basis_commit="")
    commit = u.commit_auf_dem_zweig()
    antwort = u.senden(commit)
    _am_feld(antwort, "Der Aufgabenzweig ist noch nicht vorbereitet")


def test_aktiver_lauf_steht_am_feld(u: Aufbau) -> None:
    commit = u.commit_auf_dem_zweig()
    z = zeile_von(u)
    m.Schrittlauf.objects.create(
        aufgabe=z, nummer=99, schritt="umsetzung", art="ki", zustand="laeuft", runde=1, eingabe={}
    )
    _am_feld(u.senden(commit), "Es läuft schon ein Lauf")


def test_fehlender_commit_wird_ohne_netz_abgelehnt(u: Aufbau) -> None:
    """A91, Plan §9 Befund 4: kein Commit → Ablehnung vor jedem Zugang und Netz."""
    vorher = u.stand()
    antwort = u.senden(None)
    assert antwort.status_code == 409
    assert "Der Commit der Umsetzung fehlt" in _text(antwort)
    assert u.tore == [] and u.stand() == vorher


def test_veraltete_version_ist_konflikt_ohne_netz(u: Aufbau) -> None:
    commit = u.commit_auf_dem_zweig()
    z = zeile_von(u)
    antwort = u.senden(commit, version_=z.version - 1)
    assert antwort.status_code == 409
    assert "inzwischen geändert" in _text(antwort)
    assert u.tore == []


def test_projektdatei_fehlt_auf_dem_hauptzweig(u: Aufbau) -> None:
    git_roh(u.ursprung.arbeit, "checkout", "-q", "main")
    git_roh(u.ursprung.arbeit, "rm", "-q", ".schwabencode/projekt.toml")
    git_roh(u.ursprung.arbeit, "commit", "-q", "-m", "ohne projekt.toml")
    git_roh(u.ursprung.arbeit, "push", "-q", "origin", "main")
    commit = u.commit_auf_dem_zweig()
    vorher = u.stand()
    _am_feld(u.senden(commit), "ist auf dem Hauptzweig nicht lesbar")
    assert u.stand() == vorher


def test_unvollstaendige_verbindung_ist_kein_500(
    u: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    def kaputt(_p: Any) -> Any:
        raise ValueError("Geheimnis fehlt")

    monkeypatch.setattr(handumsetzung, "zugang_fuer", kaputt)
    antwort = u.senden(u.commit_auf_dem_zweig())
    assert antwort.status_code == 409
    assert "Forgejo-Verbindung unvollständig" in _text(antwort)


# --- Wiederholung (A699, BV 13.12.2026) ---------------------------------------------------------


def _aendern(u: Aufbau, *, version_plus: bool, **felder: Any) -> None:
    """Ändert die Aufgabe über den Speicher, wie es ein anderer Vorgang täte (der Speicher
    schreibt die Version, die er bekommt; der Dienst zählt sie sonst hoch)."""
    s = dienst_fuer(u.b.projekt).s
    a = s.aufgabe_lesen(u.aufgabe_id)
    s.aufgabe_speichern(replace(a, version=a.version + int(version_plus), **felder))


def _gezaehlt(monkeypatch: pytest.MonkeyPatch, nach_der_pruefung: Any) -> list[Any]:
    """Zählt die Prüfungen; nach der ersten ändert `nach_der_pruefung` die Aufgabe."""
    original = kern_dienst.handumsetzung_pruefen
    belege: list[Any] = []

    def pruefen(d: Any, a: Any, *args: Any, **kw: Any) -> Any:
        beleg = original(d, a, *args, **kw)
        belege.append(beleg)
        if len(belege) == 1:
            nach_der_pruefung()
        return beleg

    monkeypatch.setattr(kern_dienst, "handumsetzung_pruefen", pruefen)
    return belege


def test_version_aendert_sich_waehrend_der_pruefung_einmal_neu_pruefen(
    u: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nur die Version steigt (etwa eine Notiz): genau eine zweite Prüfung, dann angenommen, der
    angenommene Beleg trägt die frische Version."""

    def nebenbei() -> None:
        _aendern(u, version_plus=True)  # Version +1, sonst nichts (wie nach einer Notiz)

    belege = _gezaehlt(monkeypatch, nebenbei)
    commit = u.commit_auf_dem_zweig()
    version = zeile_von(u).version
    antwort = u.senden(commit)
    assert antwort.status_code == 302, _text(antwort)[-1500:]
    assert len(belege) == 2
    assert belege[0].version == version and belege[1].version == version + 1
    assert zeile_von(u).kopf_commit == commit


@pytest.mark.parametrize("feld", ["zustand", "schritt", "zweig", "kopf_commit"])
def test_aenderung_an_schritt_zweig_oder_kopf_ist_konflikt_ohne_wiederholung(
    u: Aufbau, monkeypatch: pytest.MonkeyPatch, feld: str
) -> None:
    neu = {
        "zustand": AufgabeZustand.PAUSIERT,
        "schritt": "pruefungen",
        "zweig": "anderer-zweig",
        "kopf_commit": "e" * 40,
    }[feld]

    def stoerend() -> None:
        _aendern(u, version_plus=True, **{feld: neu})

    belege = _gezaehlt(monkeypatch, stoerend)
    antwort = u.senden(u.commit_auf_dem_zweig())
    assert antwort.status_code == 409
    assert "inzwischen geändert" in _text(antwort)
    assert len(belege) == 1
    assert not m.Schrittlauf.objects.filter(aufgabe_id=u.aufgabe_id, schritt="umsetzung:hand")


# --- Wächter ------------------------------------------------------------------------------------


def test_im_web_steht_kein_platz_oeffnen() -> None:
    treffer = [p for p in WEB.rglob("*.py") if "platz_oeffnen" in p.read_text(encoding="utf-8")]
    assert treffer == []


def test_dienst_wird_nur_in_speicher_gebaut() -> None:
    """A697: eine Stelle baut Dienste (`Dienst(` und `modul.Dienst(`)."""
    orte = []
    for p in WEB.rglob("*.py"):
        for knoten in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not isinstance(knoten, ast.Call):
                continue
            f = knoten.func
            if (isinstance(f, ast.Name) and f.id == "Dienst") or (
                isinstance(f, ast.Attribute) and f.attr == "Dienst"
            ):
                orte.append(p.relative_to(WEB).as_posix())
    assert orte == ["aufgaben/speicher.py"]


def test_pruefung_und_einreichen_mit_demselben_dienst(
    u: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K8c R6 (A697): Prüfung und `handergebnis` sehen dieselben Fabriken, weil derselbe Dienst
    aus `dienst_fuer` beide ausführt; in B3 hat er keine (Beleg mit Vermerk)."""
    gesehen: list[Any] = []
    original = kern_dienst.handumsetzung_pruefen

    def pruefen(d: Any, *args: Any, **kw: Any) -> Any:
        gesehen.append(d)
        return original(d, *args, **kw)

    monkeypatch.setattr(kern_dienst, "handumsetzung_pruefen", pruefen)
    eingereicht: list[Any] = []
    handergebnis = kern_dienst.Dienst.handergebnis

    def merken(self: Any, *args: Any, **kw: Any) -> Any:
        eingereicht.append(self)
        return handergebnis(self, *args, **kw)

    monkeypatch.setattr(kern_dienst.Dienst, "handergebnis", merken)
    assert u.senden(u.commit_auf_dem_zweig()).status_code == 302
    assert len(gesehen) == 1 and eingereicht == gesehen
    assert dict(gesehen[0]._fabriken) == {}
