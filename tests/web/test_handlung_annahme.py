# SPDX-License-Identifier: EUPL-1.2
"""Annahme eines Laufs (09 §4 „Annahme“, Masken 13-annahme*; W5b-2).

Je Maskenzustand ein Fall (Triage mit geänderten Feldern, Chat-Entwurf als Aufgabe und als Epic,
Ursache, Ablehnung des Dienstes am Formular), dazu Rechte, veraltete Version und Zurückweisen."""

import json
from pathlib import Path

import pytest

from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.kette import Lauf
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import handlungsformulare as hf
from schwabencode_web.aufgaben import models as m
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import (
    aufgabe,
    bereit,
    ergebnis,
    lauf,
    lauf_zeile,
    senden,
    text,
    version,
    zeile,
)

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _adresse(b: Besetzung, aufgabe_id: int, nummer: int, zusatz: str = "") -> str:
    return f"/p/{b.projekt.kurz}/a/{aufgabe_id}/lauf/{nummer}/annahme/{zusatz}"


def _triage(b: Besetzung) -> tuple[KernAufgabe, Lauf]:
    # Eine zweite Aufgabe mit Läufen davor, damit `Schrittlauf.pk` nicht die Nummer ist.
    andere = aufgabe(b, "erkundung", issue_nr=7)
    for _ in range(3):
        lauf(b, andere, "erkundung", LaufZustand.ANGENOMMEN)
    a = aufgabe(b, "triage")
    t = lauf(b, a, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage", klasse="normal"))
    return a, t


def test_triage_mit_geaenderter_klasse_annehmen(b: Besetzung) -> None:
    a, t = _triage(b)
    assert lauf_zeile(t).nummer == 1 and lauf_zeile(t).pk != 1
    seite = angemeldet(b.nutzer("entwickler")).get(_adresse(b, a.id, 1))
    assert seite.status_code == 200
    inhalt = text(seite)
    assert "csrfmiddlewaretoken" in inhalt and 'name="erwartete_version"' in inhalt
    assert 'name="klasse"' in inhalt and 'name="sperrliste"' in inhalt
    assert "Zurückweisen" in inhalt
    daten = {"erwartete_version": version(a), "klasse": "gross", "begruendung": "anders"}
    antwort = senden(b, "entwickler", _adresse(b, a.id, 1), daten)
    assert antwort.status_code == 302
    gespeichert = lauf_zeile(t)
    assert gespeichert.zustand == LaufZustand.ANGENOMMEN
    assert ergebnis(gespeichert)["klasse"] == "gross"
    assert ergebnis(gespeichert)["begruendung"] == "anders"
    assert zeile(a).schritt != "triage"


def test_nur_geaenderte_felder_gehen_an_den_dienst() -> None:
    ausgabe = voll("triage", klasse="normal", sperrliste=["datenbank"], unklarheiten=["a", "b"])
    form = hf.AnnahmeFormular(
        "triage",
        ausgabe,
        data={
            "erwartete_version": "3",
            "klasse": "normal",
            "begruendung": ausgabe["begruendung"],
            "sperrliste": ["datenbank"],
            "unklarheiten": "a\nb\n",
        },
    )
    assert form.is_valid(), form.errors
    assert form.geaendert() == {}


def test_unveraendert_abgesendet_bleibt_ohne_aenderung_trotz_crlf_und_umbruch() -> None:
    """Browser senden CRLF; ein Eintrag mit Umbruch kommt zerlegt zurück (Kalt-Review W5b-2)."""
    entwurf = voll(
        "chat-entwurf",
        art="epic",
        unteraufgaben=[
            {"titel": "U1", "beschreibung": "Zeile1\nZeile2"},
            {"titel": "U2", "beschreibung": "x"},
        ],
        offene_punkte=["Klären:\n- A\n- B"],
    )
    form = hf.AnnahmeFormular(
        "chat:entwurf",
        entwurf,
        data={
            "erwartete_version": "1",
            "art": "epic",
            "titel": entwurf["titel"],
            "beschreibung": entwurf["beschreibung"].replace("\n", "\r\n"),
            "unter_titel_0": "U1",
            "unter_beschreibung_0": "Zeile1\r\nZeile2",
            "unter_titel_1": "U2",
            "unter_beschreibung_1": "x",
            "offene_punkte": "Klären:\r\n- A\r\n- B",
        },
    )
    assert form.is_valid(), form.errors
    assert form.geaendert() == {}


def test_auswahlen_folgen_dem_schema() -> None:
    def enum(ordner: str, *pfad: str) -> list[str]:
        knoten = json.loads(Path(f"schritte/{ordner}/schema.json").read_text())["properties"]
        for teil in pfad:
            knoten = knoten[teil]
        return list(knoten["enum"])

    assert [w for w, _t in hf.KLASSEN] == enum("triage", "klasse")
    assert [w for w, _t in hf.SPERRLISTE] == enum("triage", "sperrliste", "items")
    assert [w for w, _t in hf.ENTWURFSARTEN] == enum("chat-entwurf", "art")
    assert [w for w, _t in hf.ABSICHTEN] == enum("f-ursache", "absicht")
    assert [w for w, _t in hf.WEGE] == enum("f-freigabe", "weg")


def test_zurueckweisen_braucht_einen_grund(b: Besetzung) -> None:
    a, t = _triage(b)
    adresse = _adresse(b, a.id, 1, "zurueckweisen/")
    leer = senden(b, "entwickler", adresse, {"erwartete_version": version(a), "grund": " "})
    assert leer.status_code == 400
    assert lauf_zeile(t).zustand == LaufZustand.ERGEBNIS
    daten = {"erwartete_version": version(a), "grund": "Klasse passt nicht"}
    assert senden(b, "entwickler", adresse, daten).status_code == 302
    assert lauf_zeile(t).zustand == LaufZustand.ZURUECKGEWIESEN
    assert lauf_zeile(t).grund == "Klasse passt nicht"


@pytest.mark.parametrize("zusatz", ["", "zurueckweisen/"])
def test_veraltete_version_gibt_konflikt_statt_ueberschreiben(b: Besetzung, zusatz: str) -> None:
    a, t = _triage(b)
    daten = {"erwartete_version": version(a) - 1, "klasse": "gross", "grund": "alt"}
    antwort = senden(b, "entwickler", _adresse(b, a.id, 1, zusatz), daten)
    assert antwort.status_code == 400
    assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert lauf_zeile(t).zustand == LaufZustand.ERGEBNIS
    assert ergebnis(lauf_zeile(t))["klasse"] == "normal"


@pytest.mark.parametrize(
    ("wer", "status"),
    [("leser", 403), ("fremder", 404), ("entwickler", 200), ("instanz_admin", 200)],
)
@pytest.mark.parametrize("zusatz", ["", "zurueckweisen/"])
def test_rechte(b: Besetzung, wer: str, status: int, zusatz: str) -> None:
    a, t = _triage(b)
    client = angemeldet(b.nutzer(wer))
    if zusatz:
        antwort = client.post(_adresse(b, a.id, 1, zusatz), {"erwartete_version": 0})
        erwartet = 400 if status == 200 else status  # Version 0 ist veraltet
    else:
        antwort = client.get(_adresse(b, a.id, 1))
        erwartet = status
    assert antwort.status_code == erwartet
    if status == 403:
        assert "Nötige Rolle: Entwickler" in text(antwort)
    assert lauf_zeile(t).zustand == LaufZustand.ERGEBNIS


def test_ohne_ergebnis_oder_bei_automatischer_annahme_keine_seite(b: Besetzung) -> None:
    a = aufgabe(b, "erkundung")
    lauf(b, a, "erkundung", LaufZustand.ERGEBNIS, ausgabe=voll("erkundung"))
    client = angemeldet(b.nutzer("leitung"))
    assert client.get(_adresse(b, a.id, 1)).status_code == 404
    t = aufgabe(b, "triage", issue_nr=8)
    lauf(b, t, "triage", LaufZustand.LAEUFT)
    assert client.get(_adresse(b, t.id, 1)).status_code == 404
    assert client.get(_adresse(b, t.id, 9)).status_code == 404


def test_chatentwurf_als_aufgabe_mit_geaendertem_titel(b: Besetzung) -> None:
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    entwurf = voll("chat-entwurf", art="aufgabe", unteraufgaben=[], titel="Alt")
    e = lauf(b, a, "chat:entwurf", LaufZustand.ERGEBNIS, ausgabe=entwurf)
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a.id, 1)))
    assert 'name="titel"' in inhalt and 'name="unter_titel_0"' in inhalt
    assert 'name="unter_titel_2"' not in inhalt  # keine Einträge: zwei leere Zeilen
    daten = {
        "erwartete_version": version(a),
        "art": "aufgabe",
        "titel": "Freigaben bündeln",
        "beschreibung": entwurf["beschreibung"],
        "offene_punkte": "\n".join(entwurf["offene_punkte"]),
    }
    assert senden(b, "entwickler", _adresse(b, a.id, 1), daten).status_code == 302
    assert lauf_zeile(e).zustand == LaufZustand.ANGENOMMEN
    assert ergebnis(lauf_zeile(e))["titel"] == "Freigaben bündeln"


def test_chatentwurf_als_epic_legt_unteraufgaben_an(b: Besetzung) -> None:
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    entwurf = voll("chat-entwurf", art="aufgabe", unteraufgaben=[])
    lauf(b, a, "chat:entwurf", LaufZustand.ERGEBNIS, ausgabe=entwurf)
    daten = {
        "erwartete_version": version(a),
        "art": "epic",
        "titel": "Freigaben",
        "beschreibung": "Mehrere Teile",
        "unter_titel_0": "Liste gruppieren",
        "unter_beschreibung_0": "nach Projekt",
        "unter_titel_1": "Zähler",
        "unter_beschreibung_1": "nur offene",
        "offene_punkte": "",
    }
    antwort = senden(b, "entwickler", _adresse(b, a.id, 1), daten)
    assert antwort.status_code == 302, text(antwort)
    aufgaben = m.Aufgabe.objects.filter(projekt=b.projekt).exclude(issue_nr=7)
    assert aufgaben.count() == 2
    assert {x.titel for x in aufgaben} == {"Liste gruppieren", "Zähler"}
    assert len({x.epic_id for x in aufgaben}) == 1 and aufgaben[0].epic_id is not None


def test_ursache_nur_gewaehlt_und_absicht_aenderbar(b: Besetzung) -> None:
    a = aufgabe(b, "f-ursache", kette="fehler")
    ursache = voll("f-ursache")
    u = lauf(b, a, "f-ursache", LaufZustand.ERGEBNIS, ausgabe=ursache)
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a.id, 1)))
    assert 'name="gewaehlt"' in inhalt and 'name="absicht"' in inhalt
    assert 'name="was"' not in inhalt
    raenge = [k["rang"] for k in ursache["kandidaten"]]
    daten = {"erwartete_version": version(a), "gewaehlt": raenge[-1], "absicht": "gewollt"}
    assert senden(b, "entwickler", _adresse(b, a.id, 1), daten).status_code == 302
    gespeichert = ergebnis(lauf_zeile(u))
    assert gespeichert["gewaehlt"] == raenge[-1] and gespeichert["absicht"] == "gewollt"


def test_ablehnung_des_dienstes_steht_am_formular(b: Besetzung) -> None:
    """Maske 13-annahme-fehler: ein Epic mit nur einer Unteraufgabe lehnt der Dienst ab."""
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    e = lauf(b, a, "chat:entwurf", LaufZustand.ERGEBNIS, ausgabe=voll("chat-entwurf"))
    daten = {
        "erwartete_version": version(a),
        "art": "epic",
        "titel": "Epic",
        "beschreibung": "x",
        "unter_titel_0": "nur eine",
        "unter_beschreibung_0": "y",
    }
    antwort = senden(b, "entwickler", _adresse(b, a.id, 1), daten)
    assert antwort.status_code == 400
    assert 'role="alert"' in text(antwort)
    assert lauf_zeile(e).zustand == LaufZustand.ERGEBNIS
