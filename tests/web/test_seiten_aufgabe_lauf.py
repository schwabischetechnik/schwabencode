"""Aufgabenseite und Laufseite, nur lesend (09 §4 „Aufgabe“, „Lauf“; W5a).

Je Zustand der Masken 10-aufgabe-* und 11-lauf* ein Fall, dazu Schrittleiste, Unterlagen,
Laufverlauf und das Nachladen von Kopf und aktuellem Schritt über htmx.
"""

import re
from typing import Any

import pytest
from django.core.cache import cache

from schwabencode_kern.dienst import VERMERK_BAUSTUFE
from schwabencode_web.aufgaben.models import Aufgabe, Befund, Chatnachricht, Notiz, Werkzeugaufruf
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db


@pytest.fixture
def abfrage(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinAbfrage:
    cache.clear()
    schein = ScheinAbfrage(ergebnis=True)
    schein_einsetzen(monkeypatch, schein)
    return schein


@pytest.fixture
def b(abfrage: ScheinAbfrage) -> Besetzung:
    besetzt = besetzung()
    forgejo = besetzt.projekt.forgejo
    forgejo.einstellungen = {"basis_url": "https://forgejo.example.org/"}
    forgejo.save()
    return besetzt


def _aufgabe(b: Besetzung, **werte: Any) -> Aufgabe:
    werte.setdefault("titel", "Freigaben nach Projekt bündeln")
    werte.setdefault("issue_nr", 42)
    werte.setdefault("klasse", "normal")
    return fabrik.aufgabe(projekt=b.projekt, **werte)


def _seite(b: Besetzung, a: Aufgabe, wer: str = "leitung", **kopf: str) -> str:
    antwort = angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/a/{a.pk}/", **kopf)
    assert antwort.status_code == 200
    return antwort.content.decode()


def _block(text: str) -> str:
    """Der Block „aktueller Schritt“."""
    return text.split('id="aktueller-schritt"', 1)[1].split("</section>", 1)[0]


# --- Kopf und aktueller Schritt je Maskenzustand ------------------------------------------------


def test_laeuft(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="umsetzung", zweig="sc/42-freigaben")
    fabrik.lauf(
        aufgabe=a,
        schritt="umsetzung",
        nummer=9,
        zustand="laeuft",
        ausgeloest_von=b.nutzer("entwickler"),
    )
    text = _seite(b, a)
    assert "Freigaben nach Projekt bündeln" in text
    assert "Leitung" in text.split("<h1", 1)[0].split("<main", 1)[1]
    assert "Aktiv" in text and "normal" in text
    assert 'href="https://forgejo.example.org/werkstatt/' in text and "/issues/42" in text
    assert "/src/branch/sc/42-freigaben" in text
    assert "PR ausstehend" in text
    block = _block(text)
    assert "Läuft" in block and "Schritt 8 · Umsetzung" in block
    assert 'hx-trigger="every 5s"' in text


def test_annahme(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="triage")
    fabrik.lauf(aufgabe=a, schritt="triage", nummer=1, zustand="ergebnis")
    block = _block(_seite(b, a))
    assert "Ergebnis" in block and "Schritt 1 · Triage" in block
    assert "Annahme" in block
    assert "every 5s" not in _seite(b, a)


def test_fehlgeschlagen(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="umsetzung")
    fabrik.lauf(
        aufgabe=a,
        schritt="umsetzung",
        nummer=9,
        zustand="fehlgeschlagen",
        fehler="Zeitlimit erreicht",
    )
    block = _block(_seite(b, a))
    assert "Fehlgeschlagen" in block and "Zeitlimit erreicht" in block


def test_pausiert(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="umsetzung", zustand="pausiert", pause_grund="pr_geschlossen")
    text = _seite(b, a)
    assert "Pausiert" in _block(text)
    assert "ohne Merge geschlossen" in _block(text)


def test_leser_sieht_rolle_leser(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="plan-freigabe")
    text = _seite(b, a, "leser")
    assert "Leser" in text.split("<h1", 1)[0].split("<main", 1)[1]
    assert "Wartet auf Mensch" in _block(text)
    assert "Schritt 7 · Freigabe des Plans" in _block(text)


def test_instanz_admin_ohne_rolle(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="triage")
    text = _seite(b, a, "instanz_admin")
    assert "Instanz-Admin" in text.split("<h1", 1)[0].split("<main", 1)[1]


def test_abgeschlossen_mit_pr(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="rueckblick", zustand="abgeschlossen", pr_nr=77)
    fabrik.lauf(aufgabe=a, schritt="rueckblick", nummer=17, zustand="angenommen")
    text = _seite(b, a)
    assert "Abgeschlossen" in _block(text)
    assert "/pulls/77" in text


def test_rundengrenze(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="befunde", pruef_runde=3)
    fabrik.lauf(aufgabe=a, schritt="befunde", nummer=12, art="programm", zustand="angenommen")
    block = _block(_seite(b, a))
    assert "Wartet auf Mensch" in block and "Schritt 12" in block


def test_freigabe_fixplan_fehlerkette_sperrliste(b: Besetzung) -> None:
    a = _aufgabe(
        b, schritt="f-freigabe", kette="fehler", klasse="gross", sperrliste=["berechtigungen"]
    )
    text = _seite(b, a)
    assert "Fehlerkette" in text
    assert "Schritt F5" in _block(text)
    assert "Sperrliste" in text and "berechtigungen" in text


def test_audit_mit_unterlaeufen_laeuft_noch(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="audit")
    fabrik.lauf(aufgabe=a, schritt="audit:logik", nummer=1, zustand="laeuft")
    fabrik.lauf(aufgabe=a, schritt="audit:slop", nummer=2, zustand="angenommen")
    text = _seite(b, a)
    assert "Läuft" in _block(text)
    assert 'hx-trigger="every 5s"' in text


def test_htmx_liefert_nur_kopf(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="umsetzung")
    fabrik.lauf(aufgabe=a, schritt="umsetzung", nummer=1, zustand="laeuft")
    antwort = angemeldet(b.nutzer("leser")).get(
        f"/p/{b.projekt.kurz}/a/{a.pk}/", HTTP_HX_REQUEST="true"
    )
    text = antwort.content.decode()
    assert "<html" not in text and "Laufverlauf" not in text
    assert 'id="aktueller-schritt"' in text
    assert "HX-Request" in antwort["Vary"]


# --- Schrittleiste, Unterlagen, Laufverlauf -----------------------------------------------------


def test_schrittleiste_hauptkette(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="plan-review")
    fabrik.lauf(aufgabe=a, schritt="chat", nummer=1, zustand="angenommen")
    # A443: eine Zurückweisung trägt immer einen Grund (CheckConstraint lauf_grund_zurueckgewiesen).
    fabrik.lauf(
        aufgabe=a, schritt="triage", nummer=2, zustand="zurueckgewiesen", grund="Klasse zu niedrig"
    )
    fabrik.lauf(aufgabe=a, schritt="triage", nummer=3, zustand="angenommen")
    fabrik.lauf(
        aufgabe=a,
        schritt="erkundung",
        nummer=4,
        art="uebersprungen",
        zustand="angenommen",
        grund="klein",
    )
    fabrik.lauf(aufgabe=a, schritt="plan-review", nummer=5, zustand="laeuft")
    leiste = _seite(b, a).split("Schritte der Aufgabe", 1)[1].split("Unterlagen", 1)[0]
    eintraege = re.findall(r"(\d+|F\d) · ([^<]+)<", leiste)
    assert [nr for nr, _ in eintraege] == [str(i) for i in range(17)]
    assert "Übersprungen" in leiste and "Läuft" in leiste and "Offen" in leiste
    assert 'aria-current="step"' in leiste
    triage = leiste.split("1 · Triage", 1)[1].split("2 · ", 1)[0]
    assert "Angenommen" in triage


def test_schrittleiste_fehlerkette(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="f-sammeln", kette="fehler")
    leiste = _seite(b, a).split("Schritte der Aufgabe", 1)[1].split("Unterlagen", 1)[0]
    nummern = [nr for nr, _ in re.findall(r"(\d+|F\d) · ([^<]+)<", leiste)]
    assert nummern == ["F1", "F2", "F3", "F4", "F5"] + [str(i) for i in range(8, 17)]


def test_unterlagen_und_verlauf(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="befunde", plan={"ziel": "Freigaben je Projekt"})
    l1 = fabrik.lauf(
        aufgabe=a, schritt="planentwurf", nummer=1, zustand="angenommen", dauer_ms=240000
    )
    l2 = fabrik.lauf(aufgabe=a, schritt="diff-review:1", nummer=2, zustand="angenommen")
    Befund.objects.create(
        aufgabe=a,
        lauf=l2,
        fingerabdruck="f1",
        runde=1,
        quelle="diff-review",
        art="logik",
        schwere="kritisch",
        titel="Zähler falsch",
        stelle="a.py:3",
        folge="falsche Zahl",
        vorschlag="prüfen",
        status="belegt",
    )
    Notiz.objects.create(aufgabe=a, quelle="forgejo", autor_name="bernd", text="Bitte prüfen")
    Chatnachricht.objects.create(
        aufgabe=a,
        rolle="nutzer",
        nutzer=b.nutzer("entwickler"),
        text="Was genau soll gebündelt werden?",
    )
    Outbox.objects.create(
        projekt=b.projekt,
        aufgabe=a,
        aktion="kommentar_anlegen",
        nutzlast={},
        schluessel=f"a{a.pk}:1",
        folge=1,
        zustand="gescheitert",
        versuche=3,
        naechster_versuch_am=a.angelegt_am,
        letzter_fehler="Antwort 500",
    )
    text = _seite(b, a)
    assert "Freigaben je Projekt" in text
    assert "Zähler falsch" in text and "kritisch" in text and "belegt" in text
    assert "Bitte prüfen" in text and "bernd" in text
    assert "Was genau soll gebündelt werden?" in text
    assert "kommentar_anlegen" in text and "Antwort 500" in text
    verlauf = text.split("Laufverlauf", 1)[1]
    assert verlauf.index("#2") < verlauf.index("#1")
    assert f'href="/p/{b.projekt.kurz}/a/{a.pk}/lauf/{l1.nummer}/"' in verlauf
    assert "4 min" in verlauf


# --- Laufseite ---------------------------------------------------------------------------------


def _lauf(b: Besetzung, a: Aufgabe, nummer: int, wer: str = "leser") -> str:
    antwort = angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/a/{a.pk}/lauf/{nummer}/")
    assert antwort.status_code == 200
    return antwort.content.decode()


def test_lauf_ergebnis(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="plan-freigabe")
    lauf = fabrik.lauf(
        aufgabe=a,
        schritt="plankorrektur",
        nummer=7,
        zustand="angenommen",
        ausgeloest_von=b.nutzer("entwickler"),
        modellprofil="schreiber",
        modell="modell-a",
        dauer_ms=240000,
        token_eingabe=1200,
        token_ausgabe=300,
        definition_hash="sha256:3e619f2abc",
        eingabe_hash="sha256:ab42c17def",
        ausgabe={"ziel": "Offene Freigaben je Projekt zusammenfassen"},
        rohausgaben=['{"ziel":"Freigaben je Projekt"}'],
        protokoll=["Lauf gestartet"],
        kommentar_id=555,
    )
    Werkzeugaufruf.objects.create(
        lauf=lauf,
        nummer=1,
        werkzeug="lesen",
        argumente={"pfad": "a.py"},
        ergebnis="inhalt",
        erfolg=True,
        dauer_ms=12,
    )
    text = _lauf(b, a, 7)
    assert "Lauf 7 · Plankorrektur" in text
    assert "Angenommen" in text and "KI" in text
    assert b.nutzer("entwickler").anzeigename in text
    assert "4 min" in text and "modell-a" in text and "schreiber" in text
    assert "1200" in text and "300" in text
    assert "sha256:3e619f2abc" in text and "sha256:ab42c17def" in text
    assert "Offene Freigaben je Projekt zusammenfassen" in text
    assert "Freigaben je Projekt" in text and "Lauf gestartet" in text
    assert "a.py" in text and "lesen" in text
    assert "/issues/42#issuecomment-555" in text
    for reiter in ("Ergebnis", "Eingabepaket", "Rohausgaben", "Werkzeugaufrufe", "Protokoll"):
        assert reiter in text
    assert f'href="/p/{b.projekt.kurz}/a/{a.pk}/"' in text


def test_lauf_eingabepaket_gekuerzt(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="plankorrektur")
    eingabe = {
        "quellen": [
            {"name": "Aufgabe", "text": "Freigaben bündeln", "gekuerzt": False},
            {"name": "Verlauf", "text": "[gekürzt]", "gekuerzt": True},
        ],
        "frage": None,
        "teil": None,
    }
    fabrik.lauf(
        aufgabe=a,
        schritt="plankorrektur",
        nummer=3,
        zustand="laeuft",
        eingabe=eingabe,
        gekuerzt=True,
    )
    text = _lauf(b, a, 3)
    paket = text.split('id="eingabepaket"', 1)[1]
    assert "Aufgabe" in paket and "Freigaben bündeln" in paket
    verlauf = paket.split("Verlauf", 1)[1].split("</section>", 1)[0]
    assert "gekürzt" in verlauf
    assert "Gekürzt: ja" in text


@pytest.mark.parametrize(
    ("ausgabe", "vermerk"),
    [
        ({"commit": "c" * 40, "beweis_ausgabe": VERMERK_BAUSTUFE}, True),
        ({"commit": "c" * 40, "beweis_ausgabe": "pytest -q: 3 passed"}, False),
        (None, False),
    ],
)
def test_lauf_vermerk_baustufe(b: Besetzung, ausgabe: Any, vermerk: bool) -> None:
    """00 Z.72, A741: Eine Umsetzung von Hand ohne Beweise trägt den Vermerk auf der Laufseite;
    ein Lauf ohne Ausgabe zeigt die Seite ohne Vermerk."""
    a = _aufgabe(b, schritt="pruefungen")
    fabrik.lauf(
        aufgabe=a, schritt="umsetzung:hand", nummer=3, zustand="angenommen", ausgabe=ausgabe
    )
    text = _lauf(b, a, 3)
    assert ('id="vermerk-baustufe"' in text) is vermerk
    assert (f'<p id="vermerk-baustufe">{VERMERK_BAUSTUFE}</p>' in text) is vermerk


def test_lauf_fehler(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="umsetzung")
    fabrik.lauf(
        aufgabe=a,
        schritt="umsetzung",
        nummer=4,
        zustand="fehlgeschlagen",
        fehler="Zeitlimit erreicht",
    )
    text = _lauf(b, a, 4)
    assert "Fehlgeschlagen" in text
    assert re.search(r'role="alert"[^>]*>[^<]*Zeitlimit erreicht', text) or (
        "Zeitlimit erreicht" in text.split('role="alert"', 1)[1]
    )


@pytest.mark.parametrize("basis", ("javascript:alert(1)//", "", "ftp://forgejo.example.org"))
def test_untaugliche_basis_ergibt_keinen_verweis(b: Besetzung, basis: str) -> None:
    forgejo = b.projekt.forgejo
    forgejo.einstellungen = {"basis_url": basis}
    forgejo.save()
    a = _aufgabe(b, schritt="triage", zweig="sc/42", pr_nr=7)
    text = _seite(b, a)
    assert "javascript:" not in text
    assert "/issues/42" not in text and "/pulls/7" not in text
    assert "Issue #42" in text


def test_zweig_wird_im_verweis_maskiert(b: Besetzung) -> None:
    a = _aufgabe(b, schritt="triage", zweig='sc/42 "x"<y>')
    text = _seite(b, a)
    assert "/src/branch/sc/42%20%22x%22%3Cy%3E" in text
