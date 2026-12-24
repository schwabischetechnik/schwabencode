"""Handformulare der Schritte 1–4, 6 und 8 (09 §4 „Handformular“, E10; Baustein W5b-1).

Je Schritt: das Formular aus dem Ausgabeschema, die Beispielausgabe der Schein-KI darüber
abgesendet, Rechte (09 §2/§3), CSRF und eine veraltete `erwartete_version`. Dazu die Zustände der
Masken 12-handformular (leer) und 12-handformular-umsetzung (Fehler am Feld) und der Verweis
„Von Hand“ auf der Aufgabenseite.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.http import QueryDict
from django.test import Client

from schwabencode_kern import schema as kern_schema
from schwabencode_kern.dienst import VERMERK_BAUSTUFE
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.speicher import MemHauptzweig
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)
from tests.web.handumsetzung_hilfen import aufbauen

pytestmark = pytest.mark.db

SCHEIN = Path(__file__).resolve().parents[1] / "hilfen" / "schein"
# Laufkennung je Schritt; `umsetzung` reicht ein Mensch als `umsetzung:hand` ein (unterlaeufe).
KENNUNG = {
    "triage": "triage",
    "erkundung": "erkundung",
    "planentwurf": "planentwurf",
    "plan-review": "plan-review",
    "plankorrektur": "plankorrektur",
    "umsetzung": "umsetzung:hand",
    "audit": "audit:logik",
    "diff-review": "diff-review:1",
    "befunde": "befunde",
    "rueckblick": "rueckblick",
}


def beispiel(schritt: str) -> dict[str, Any]:
    """Die Beispielausgabe der Schein-KI; Teilantworten je Frage werden zusammengeführt (05 §1:
    Listen aneinandergehängt). `umsetzung` bekommt einen Commit, den der Mensch kennt (A91)."""
    gesamt: dict[str, Any] = {}
    for datei in sorted((SCHEIN / schritt).glob("*.json")):
        if datei.name == "folge.json" or "." in datei.stem:
            continue
        for feld, wert in json.loads(datei.read_text(encoding="utf-8")).items():
            if isinstance(wert, list) and isinstance(gesamt.get(feld), list):
                gesamt[feld] = gesamt[feld] + wert
            else:
                gesamt[feld] = wert
    if schritt == "umsetzung":
        gesamt["commit"] = "c0ffee1"
    return gesamt


def _post(daten: dict[str, list[str]], **mehr: str) -> dict[str, Any]:
    werte: dict[str, Any] = dict(daten)
    werte.update(mehr)
    return werte


@pytest.fixture
def abfrage(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinAbfrage:
    cache.clear()
    schein = ScheinAbfrage(ergebnis=True)
    schein_einsetzen(monkeypatch, schein)
    return schein


@pytest.fixture
def b(abfrage: ScheinAbfrage) -> Besetzung:
    return besetzung()


def _aufgabe(b: Besetzung, schritt: str, **werte: Any) -> Aufgabe:
    werte.setdefault("titel", "Freigaben nach Projekt bündeln")
    werte.setdefault("beschreibung", "Offene Freigaben sollen nach Projekt gruppiert sein.")
    werte.setdefault("issue_nr", 42)
    werte.setdefault("klasse", "normal")
    return fabrik.aufgabe(
        projekt=b.projekt, schritt=schritt, angelegt_von=b.nutzer("entwickler"), **werte
    )


def _url(b: Besetzung, a: Aufgabe, kennung: str) -> str:
    return f"/p/{b.projekt.kurz}/a/{a.pk}/schritt/{kennung}/hand/"


# --- Formular aus dem Schema --------------------------------------------------------------------


@pytest.mark.parametrize("schritt", list(KENNUNG))
def test_formular_aus_jedem_schema_und_beispiel_hin_und_zurueck(schritt: str) -> None:
    schema = sf.formschema_fuer(KENNUNG[schritt])
    wert = beispiel(schritt)
    daten = sf.formdaten(schema, wert)
    gelesen, fehler = sf.lesen(schema, _querydict(daten))
    assert fehler == {}
    assert gelesen == {k: wert[k] for k in schema["properties"]}
    voll = sf.schema_fuer(KENNUNG[schritt])
    if schritt != "umsetzung":
        assert schema is voll
    assert not kern_schema.validieren(voll, sf.ergaenzen(KENNUNG[schritt], gelesen))
    baum = sf.baum(schema, _querydict(daten), {})
    assert [k.name for k in baum.kinder] == [f"/{n}" for n in schema["properties"]]


def test_umsetzung_von_hand_zeigt_commit_und_zusammenfassung() -> None:
    """05 §10.8 Z.413: Formular `{commit, zusammenfassung}`; den Rest trägt das Programm ein."""
    schema = sf.formschema_fuer("umsetzung:hand")
    assert list(schema["properties"]) == ["commit", "zusammenfassung"]
    assert sf.ergaenzen("umsetzung:hand", {"commit": "c0ffee1", "zusammenfassung": "z"}) == {
        "zusammenfassung": "z",
        "geaenderte_dateien": [],
        "beweis_ausgabe": "",
        "commit": "c0ffee1",
    }


def test_schema_fehler_steht_am_feld() -> None:
    schema = sf.formschema_fuer("plan-review")
    wert = beispiel("plan-review")
    wert["befunde"][0]["titel"] = "x" * 121
    daten = sf.formdaten(schema, wert)
    daten["/befunde/0/zeile"] = ["drei"]
    _wert, fehler = sf.lesen(schema, _querydict(daten))
    assert set(fehler) == {"/befunde/0/titel", "/befunde/0/zeile"}
    assert "120" in fehler["/befunde/0/titel"][0]
    assert "ganze Zahl" in fehler["/befunde/0/zeile"][0]


def test_hand_schritte_sind_die_schritte_mit_mensch() -> None:
    assert set(sf.HAND_SCHRITTE) == set(KENNUNG)


def _querydict(daten: dict[str, list[str]]) -> QueryDict:
    q = QueryDict(mutable=True)
    for name, werte in daten.items():
        q.setlist(name, werte)
    return q


# --- Absenden über die Seite --------------------------------------------------------------------


# `umsetzung` braucht einen Aufgabenzweig mit echtem Commit (A293): eigener Aufbau in
# test_umsetzung_hand_mit_pruefung_wird_angenommen. `befunde` braucht gespeicherte Befunde der
# Runde (Fingerabdrücke): test_w5d_befunde.py.
@pytest.mark.parametrize("schritt", [s for s in KENNUNG if s not in ("umsetzung", "befunde")])
def test_beispielausgabe_wird_ueber_den_dienst_eingereicht(
    b: Besetzung, schritt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A585: plan-review wird nur mit Leser des Hauptzweigs angenommen; hier ohne Spiegel.
    monkeypatch.setattr(speicher, "hauptzweigleser", lambda _projekt: MemHauptzweig())
    a = _aufgabe(b, schritt)
    kennung = KENNUNG[schritt]
    schema = sf.formschema_fuer(kennung)
    daten = _post(sf.formdaten(schema, beispiel(schritt)), erwartete_version=str(a.version))
    antwort = angemeldet(b.nutzer("entwickler")).post(_url(b, a, kennung), daten)
    assert antwort.status_code == 302, antwort.content.decode()[-1500:]
    assert antwort["Location"] == f"/p/{b.projekt.kurz}/a/{a.pk}/"
    lauf = Schrittlauf.objects.get(aufgabe=a, schritt=kennung)
    assert (lauf.art, lauf.zustand) == ("mensch", "angenommen")
    assert lauf.ausgefuehrt_von == b.nutzer("entwickler")
    assert lauf.ausgabe == beispiel(schritt)
    a.refresh_from_db()
    assert a.version > 1


@pytest.mark.parametrize("schritt", list(KENNUNG))
@pytest.mark.parametrize(
    ("wer", "erwartet"),
    [("anonym", 302), ("inaktiv", 302), ("fremder", 404), ("leser", 403)],
)
def test_rechte_ohne_recht(b: Besetzung, schritt: str, wer: str, erwartet: int) -> None:
    a = _aufgabe(b, schritt)
    kennung = KENNUNG[schritt]
    client = angemeldet(None if wer == "anonym" else b.nutzer(wer))
    daten = _post(
        sf.formdaten(sf.formschema_fuer(kennung), beispiel(schritt)), erwartete_version="1"
    )
    assert client.get(_url(b, a, kennung)).status_code == erwartet
    assert client.post(_url(b, a, kennung), daten).status_code == erwartet
    if erwartet == 403:
        assert "Entwickler" in client.get(_url(b, a, kennung)).content.decode()
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()


@pytest.mark.parametrize("wer", ["entwickler", "leitung", "admin", "instanz_admin"])
def test_rechte_mit_recht(b: Besetzung, wer: str) -> None:
    a = _aufgabe(b, "triage")
    antwort = angemeldet(b.nutzer(wer)).get(_url(b, a, "triage"))
    assert antwort.status_code == 200
    assert "Ergebnis abgeben" in antwort.content.decode()


@pytest.mark.parametrize("schritt", list(KENNUNG))
def test_csrf_ist_an(b: Besetzung, schritt: str) -> None:
    a = _aufgabe(b, schritt)
    kennung = KENNUNG[schritt]
    client = Client(enforce_csrf_checks=True)
    client.force_login(b.nutzer("entwickler"))
    seite = client.get(_url(b, a, kennung)).content.decode()
    assert 'name="csrfmiddlewaretoken"' in seite
    daten = _post(
        sf.formdaten(sf.formschema_fuer(kennung), beispiel(schritt)), erwartete_version="1"
    )
    assert client.post(_url(b, a, kennung), daten).status_code == 403
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()


@pytest.mark.parametrize("schritt", list(KENNUNG))
def test_veraltete_version_ist_ein_konflikt(b: Besetzung, schritt: str) -> None:
    a = _aufgabe(b, schritt)
    Aufgabe.objects.filter(pk=a.pk).update(version=5)
    kennung = KENNUNG[schritt]
    daten = _post(
        sf.formdaten(sf.formschema_fuer(kennung), beispiel(schritt)), erwartete_version="4"
    )
    antwort = angemeldet(b.nutzer("entwickler")).post(_url(b, a, kennung), daten)
    assert antwort.status_code == 409
    text = antwort.content.decode()
    assert "inzwischen geändert" in text and "neu laden" in text
    assert 'role="alert"' in text
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()
    a.refresh_from_db()
    assert a.version == 5


def test_ablehnung_des_dienstes_steht_am_formular(b: Besetzung) -> None:
    """A91: angenommen wird eine Umsetzung nur mit Commit; das Schema erlaubt `null`."""
    a = _aufgabe(b, "umsetzung")
    wert = beispiel("umsetzung") | {"commit": None}
    daten = _post(sf.formdaten(sf.formschema_fuer("umsetzung:hand"), wert), erwartete_version="1")
    antwort = angemeldet(b.nutzer("entwickler")).post(_url(b, a, "umsetzung:hand"), daten)
    assert antwort.status_code == 409
    text = antwort.content.decode()
    assert "Der Commit der Umsetzung fehlt" in text
    assert "Die Funktion nimmt den Namen entgegen." in text  # Eingaben bleiben stehen
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()


def test_umsetzung_hand_mit_pruefung_wird_angenommen(
    db: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A293 (W5c-2): Die Beispielausgabe von `umsetzung`, mit einem echten Commit auf dem
    Aufgabenzweig statt des Beispiel-Commits, wird geprüft und angenommen. Der Kopf ist der
    geprüfte Commit, der Lauf trägt den Vermerk der Baustufe (Einzelfälle:
    tests/web/test_handumsetzung.py)."""
    u = aufbauen(monkeypatch, tmp_path)
    commit = u.commit_auf_dem_zweig()
    antwort = u.senden(commit[:7], wert=beispiel("umsetzung"))
    assert antwort.status_code == 302, antwort.content.decode()[-1500:]
    lauf = Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt="umsetzung:hand")
    assert (lauf.art, lauf.zustand) == ("mensch", "angenommen")
    assert lauf.ausgabe == beispiel("umsetzung") | {
        "commit": commit,
        "geaenderte_dateien": ["rechner/neu.py"],
        "beweis_ausgabe": VERMERK_BAUSTUFE,
    }
    assert Aufgabe.objects.get(pk=u.aufgabe_id).kopf_commit == commit


# --- Maskenzustände -----------------------------------------------------------------------------


def test_maske_12_leeres_formular_triage(b: Besetzung) -> None:
    a = _aufgabe(b, "triage")
    text = angemeldet(b.nutzer("entwickler")).get(_url(b, a, "triage")).content.decode()
    main = text.split("<main", 1)[1]
    assert "Triage von Hand" in main
    assert main.index("Eingabepaket") < main.index("Ergebnis abgeben")
    assert "Offene Freigaben sollen nach Projekt gruppiert sein." in main
    reihenfolge = [main.index(w) for w in ("Klasse", "Begründung", "Sperrliste", "Unklarheiten")]
    assert reihenfolge == sorted(reihenfolge)
    assert 'name="/klasse"' in main and '<option value="gross">' in main
    assert 'type="checkbox" name="/sperrliste" value="datenbank"' in main
    assert 'name="liste" value="+/unklarheiten"' in main and "formnovalidate" in main
    assert 'name="erwartete_version" value="1"' in main
    assert 'aria-invalid="true"' not in main


def test_maske_12_umsetzung_zwei_feldfehler(b: Besetzung) -> None:
    a = _aufgabe(b, "plan-review")
    schema = sf.formschema_fuer("plan-review")
    wert = beispiel("plan-review")
    wert["befunde"][0]["titel"] = "x" * 121
    daten = _post(sf.formdaten(schema, wert), erwartete_version="1")
    daten["/befunde/0/zeile"] = ["drei"]
    antwort = angemeldet(b.nutzer("entwickler")).post(_url(b, a, "plan-review"), daten)
    assert antwort.status_code == 200
    text = antwort.content.decode()
    assert text.count('aria-invalid="true"') == 2
    assert 'aria-describedby="fehler-/befunde/0/titel"' in text
    assert 'id="fehler-/befunde/0/zeile"' in text
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()


def test_maske_12_umsetzung_eingabepaket_aus_dem_letzten_lauf(b: Besetzung) -> None:
    a = _aufgabe(b, "umsetzung")
    eingabe = {
        "quellen": [
            {"name": "planschritt", "text": "Freigaben je Projekt gruppieren.", "gekuerzt": False}
        ]
    }
    fabrik.lauf(
        aufgabe=a,
        schritt="umsetzung:1",
        zustand="fehlgeschlagen",
        eingabe=eingabe,
        fehler="Zeitlimit",
    )
    text = angemeldet(b.nutzer("entwickler")).get(_url(b, a, "umsetzung:hand")).content.decode()
    assert "Umsetzung von Hand" in text
    assert "Freigaben je Projekt gruppieren." in text
    assert text.index("Eingabepaket") < text.index('name="/commit"')


def test_liste_eintrag_hinzufuegen_und_entfernen_ohne_absenden(b: Besetzung) -> None:
    a = _aufgabe(b, "triage")
    client = angemeldet(b.nutzer("entwickler"))
    url = _url(b, a, "triage")
    plus = client.post(
        url, {"#/unklarheiten": "0", "liste": "+/unklarheiten", "erwartete_version": "1"}
    )
    assert plus.status_code == 200
    assert 'name="/unklarheiten/0"' in plus.content.decode()
    zwei = {
        "#/unklarheiten": "2",
        "/unklarheiten/0": "erste",
        "/unklarheiten/1": "zweite",
        "liste": "-/unklarheiten/0",
        "erwartete_version": "1",
    }
    weg = client.post(url, zwei).content.decode()
    assert 'name="/unklarheiten/0"' in weg and 'value="zweite"' in weg
    assert 'name="/unklarheiten/1"' not in weg and "erste" not in weg
    assert not Schrittlauf.objects.filter(aufgabe=a).exists()


def test_schritt_nicht_aktuell_zeigt_kein_formular(b: Besetzung) -> None:
    a = _aufgabe(b, "plan-review")
    antwort = angemeldet(b.nutzer("entwickler")).get(_url(b, a, "triage"))
    assert antwort.status_code == 409
    assert "Ergebnis abgeben" not in antwort.content.decode()


@pytest.mark.parametrize(
    "kennung", ["entscheidungen", "plan-freigabe", "chat", "umsetzung", "triage:x", "unbekannt"]
)
def test_kein_handformular_fuer_andere_kennungen(b: Besetzung, kennung: str) -> None:
    a = _aufgabe(b, kennung.partition(":")[0] if kennung != "unbekannt" else "triage")
    assert angemeldet(b.nutzer("leitung")).get(_url(b, a, kennung)).status_code == 404


def test_aufgabe_aus_anderem_projekt_ist_404(b: Besetzung) -> None:
    fremd = fabrik.aufgabe(schritt="triage")
    url = f"/p/{b.projekt.kurz}/a/{fremd.pk}/schritt/triage/hand/"
    assert angemeldet(b.nutzer("leitung")).get(url).status_code == 404


# --- Verweis „Von Hand“ auf der Aufgabenseite (Maske 10) ----------------------------------------


def _kopf(b: Besetzung, a: Aufgabe, wer: str) -> str:
    text = angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/a/{a.pk}/").content.decode()
    return text.split('id="aktueller-schritt"', 1)[1].split("</section>", 1)[0]


def test_von_hand_fuer_entwickler_im_handschritt(b: Besetzung) -> None:
    a = _aufgabe(b, "umsetzung")
    assert f'href="{_url(b, a, "umsetzung:hand")}"' in _kopf(b, a, "entwickler")


def test_maske_10_leser_ohne_von_hand(b: Besetzung) -> None:
    a = _aufgabe(b, "triage")
    assert "/hand/" not in _kopf(b, a, "leser")


def test_maske_10_laeuft_ohne_von_hand(b: Besetzung) -> None:
    a = _aufgabe(b, "triage")
    fabrik.lauf(aufgabe=a, schritt="triage", zustand="laeuft")
    assert "/hand/" not in _kopf(b, a, "leitung")


@pytest.mark.parametrize("schritt", ["entscheidungen", "pruefungen"])
def test_maske_10_ohne_von_hand_ausserhalb_der_handschritte(b: Besetzung, schritt: str) -> None:
    a = _aufgabe(b, schritt)
    assert "/hand/" not in _kopf(b, a, "leitung")


def test_maske_10_pausiert_ohne_von_hand(b: Besetzung) -> None:
    a = _aufgabe(b, "triage", zustand="pausiert", pause_grund="nutzer")
    assert "/hand/" not in _kopf(b, a, "leitung")
