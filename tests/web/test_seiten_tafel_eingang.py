"""Tafel, Eingangsliste und Konto (09 §4 „Übersicht“, „Start“, „Mein Konto“, §6, §7; W5a).

Je Zustand der Masken ein Fall: 05-tafel (gefüllt, leer, leser, viele), 01-start (gefüllt, leer,
stoerung), 03-konto (Kanäle). Dazu das Nachladen über htmx und der Zähler der Kopfzeile.
"""

import re
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from schwabencode_web.aufgaben.models import Deployprotokoll
from schwabencode_web.konten.models import Kanaleinstellung
from schwabencode_web.projekte.models import Modellprofil, Umgebung
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db

SPALTEN = (
    "Planung",
    "Plan-Prüfung",
    "Freigabe",
    "Umsetzung",
    "Prüfung",
    "Pull Request",
    "Auslieferung",
    "Rückblick",
)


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
    forgejo.einstellungen = {"basis_url": "https://forgejo.example.org"}
    forgejo.save()
    return besetzt


def _tafel(b: Besetzung, wer: str = "leser", **kopf: str) -> str:
    antwort = angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/", **kopf)
    assert antwort.status_code == 200
    return antwort.content.decode()


def _spalte(text: str, titel: str) -> str:
    """Der HTML-Abschnitt einer Spalte der Tafel."""
    teile = re.split(r"<h3[^>]*>", text)
    for teil in teile[1:]:
        if teil.startswith(titel + "<") or teil.startswith(titel + " "):
            return teil
    raise AssertionError(f"Spalte {titel} fehlt")


# --- Tafel -----------------------------------------------------------------------------------


def test_tafel_leer(b: Besetzung) -> None:
    text = _tafel(b)
    positionen = [text.index(f">{s}<") for s in SPALTEN]
    assert positionen == sorted(positionen)
    assert text.count("Noch keine Aufgabe in diesem Schritt.") == len(SPALTEN)
    assert "Kein Stand" in text
    assert 'hx-trigger="every 15s"' in text


def test_tafel_gefuellt_spalten_und_zeichen(b: Besetzung) -> None:
    p = b.projekt
    planung = fabrik.aufgabe(
        projekt=p, titel="Suchergebnisse sortieren", schritt="triage", issue_nr=38, klasse="normal"
    )
    fabrik.lauf(aufgabe=planung, schritt="triage", nummer=1, zustand="ergebnis")
    laeuft = fabrik.aufgabe(projekt=p, titel="Filter behalten", schritt="plan-review")
    fabrik.lauf(aufgabe=laeuft, schritt="plan-review", nummer=1, zustand="laeuft")
    fehl = fabrik.aufgabe(projekt=p, titel="Fokus setzen", schritt="diff-review", klasse="gross")
    fabrik.lauf(aufgabe=fehl, schritt="diff-review:1", nummer=1, zustand="fehlgeschlagen")
    pause = fabrik.aufgabe(
        projekt=p,
        titel="Hinweise entfernen",
        schritt="audit",
        zustand="pausiert",
        pause_grund="nutzer",
    )
    fix = fabrik.aufgabe(
        projekt=p, titel="Trefferliste korrigieren", schritt="f-ursache", kette="fehler"
    )
    freigabe = fabrik.aufgabe(
        projekt=p, titel="Freigaben bündeln", schritt="f-freigabe", kette="fehler"
    )
    fabrik.aufgabe(projekt=p, titel="Erledigt", schritt="rueckblick", zustand="abgeschlossen")
    text = _tafel(b)
    planung_html = _spalte(text, "Planung")
    assert "Suchergebnisse sortieren" in planung_html
    assert "Wartet auf Mensch" in planung_html
    assert 'href="https://forgejo.example.org/werkstatt/' in planung_html
    assert "/issues/38" in planung_html
    assert f'href="/p/{p.kurz}/a/{planung.pk}/"' in planung_html
    assert "Triage · normal" in planung_html
    assert "Trefferliste korrigieren" in planung_html and "Fehlerkette" in planung_html
    assert "Läuft" in _spalte(text, "Plan-Prüfung")
    assert "Freigaben bündeln" in _spalte(text, "Freigabe")
    pruefung = _spalte(text, "Prüfung")
    assert "Fehlgeschlagen" in pruefung and "Fokus setzen" in pruefung
    assert "Pausiert" in pruefung and "Hinweise entfernen" in pruefung
    assert "Erledigt" not in text
    # Offene Freigaben in der Kopfleiste
    assert f'href="/p/{p.kurz}/a/{freigabe.pk}/"' in text.split("Aufgaben nach Schritt")[0]
    assert fix.pk != pause.pk != laeuft.pk


def test_tafel_audit_mit_unterlaeufen_laeuft(b: Besetzung) -> None:
    """Kalt-Review W5a: Endet ein Unterlauf vor dem anderen, läuft der Schritt noch (A464)."""
    a = fabrik.aufgabe(projekt=b.projekt, titel="Zwei Ebenen", schritt="audit")
    fabrik.lauf(aufgabe=a, schritt="audit:logik", nummer=1, zustand="laeuft")
    fabrik.lauf(aufgabe=a, schritt="audit:slop", nummer=2, zustand="angenommen")
    pruefung = _spalte(_tafel(b), "Prüfung")
    assert "Läuft" in pruefung
    assert "Wartet auf Mensch" not in pruefung


def test_tafel_alte_runde_zaehlt_nicht(b: Besetzung) -> None:
    a = fabrik.aufgabe(projekt=b.projekt, titel="Zweite Runde", schritt="audit")
    fabrik.lauf(aufgabe=a, schritt="audit:db", nummer=1, runde=1, zustand="fehlgeschlagen")
    fabrik.lauf(aufgabe=a, schritt="audit:logik", nummer=2, runde=2, zustand="laeuft")
    assert "Fehlgeschlagen" not in _spalte(_tafel(b), "Prüfung")


def test_tafel_viele_karten_klappen_ein(b: Besetzung) -> None:
    for i in range(8):
        fabrik.aufgabe(projekt=b.projekt, titel=f"Aufgabe Nummer {i}", schritt="triage")
    planung = _spalte(_tafel(b), "Planung")
    assert "+5 weitere" in planung
    vor, nach = planung.split("<details", 1)
    assert vor.count("Aufgabe Nummer") == 3
    assert nach.count("Aufgabe Nummer") == 5


@pytest.mark.parametrize("wer", ("leser", "entwickler", "admin", "instanz_admin"))
def test_tafel_hinweis_fuer_leser(b: Besetzung, wer: str) -> None:
    text = _tafel(b, wer)
    hinweis = "Aufgaben anlegen können"
    if wer == "leser":
        assert hinweis in text
        for name in ("entwickler", "leitung", "admin"):
            assert b.nutzer(name).anzeigename in text
        assert b.nutzer("leser").anzeigename not in text.split(hinweis, 1)[1].split("</p>")[0]
    else:
        assert hinweis not in text


@pytest.mark.parametrize("wer", ("leser", "entwickler", "leitung", "admin", "instanz_admin"))
def test_tafel_verweis_fehler_melden_fuer_e_plus(b: Besetzung, wer: str) -> None:
    """A639: „Fehler melden“ auf der Tafel für E+ (`FEHLER_MELDEN`), nicht für L."""
    verweis = f'href="/p/{b.projekt.kurz}/fehler/"'
    text = _tafel(b, wer)
    if wer == "leser":
        assert verweis not in text
    else:
        assert text.count(verweis) == 1
        assert ">Fehler melden</a>" in text


def test_tafel_umgebungen_und_warteschlange(b: Besetzung) -> None:
    p = b.projekt
    ssh = fabrik.verbindung("ssh")
    integ = Umgebung.objects.create(
        projekt=p,
        art="int",
        ssh=ssh,
        arbeitsverzeichnis="/srv/a",
        stand_commit="ab42c17aaaaaaaa",
        stand_am=timezone.now(),
    )
    ausgeliefert = fabrik.aufgabe(
        projekt=p, titel="Ausgeliefert", schritt="rueckblick", issue_nr=37
    )
    lauf = fabrik.lauf(
        aufgabe=ausgeliefert,
        schritt="deploy-integration",
        nummer=1,
        art="programm",
        zustand="angenommen",
    )
    jetzt = timezone.now()
    Deployprotokoll.objects.create(
        aufgabe=ausgeliefert,
        lauf=lauf,
        umgebung=integ,
        commit="ab42c17aaaaaaaa",
        skript="deploy",
        skript_hash="x",
        exit_code=0,
        ausgabe="",
        begonnen_am=jetzt,
        beendet_am=jetzt,
    )
    llm = fabrik.verbindung("llm")
    Modellprofil.objects.filter(projekt__isnull=True, name="schreiber").update(verbindung=llm)
    if not Modellprofil.objects.filter(projekt__isnull=True, name="schreiber").exists():
        Modellprofil.objects.create(name="schreiber", verbindung=llm)
    a = fabrik.aufgabe(projekt=p, titel="Wartet in der Schlange", schritt="triage", issue_nr=43)
    andere = fabrik.aufgabe(titel="Anderes Projekt", schritt="triage")
    fabrik.lauf(
        aufgabe=andere, schritt="triage", nummer=1, zustand="wartend", modellprofil="schreiber"
    )
    fabrik.lauf(aufgabe=a, schritt="triage", nummer=1, zustand="wartend", modellprofil="schreiber")
    l2 = fabrik.aufgabe(projekt=p, titel="Läuft schon", schritt="triage")
    fabrik.lauf(aufgabe=l2, schritt="triage", nummer=1, zustand="laeuft", modellprofil="schreiber")
    # Gegenfall (A541): ein wartender Lauf außerhalb der Positivliste zählt nicht mit.
    nie = fabrik.aufgabe(projekt=p, titel="Startet nie", schritt="umsetzung", issue_nr=44)
    fabrik.lauf(
        aufgabe=nie, schritt="umsetzung:hand", nummer=1, zustand="wartend", modellprofil="schreiber"
    )
    kopf = _tafel(b).split("Aufgaben nach Schritt")[0]
    assert "ab42c17" in kopf and "ab42c17a" not in kopf
    assert "#37" in kopf
    assert "1 läuft" in kopf and "1 wartet" in kopf
    assert "Platz 2" in kopf  # der Lauf des anderen Projekts steht davor
    assert "Anderes Projekt" not in kopf


def test_tafel_htmx_liefert_nur_den_teil(b: Besetzung) -> None:
    fabrik.aufgabe(projekt=b.projekt, titel="Im Teil", schritt="triage")
    antwort = angemeldet(b.nutzer("leser")).get(f"/p/{b.projekt.kurz}/", HTTP_HX_REQUEST="true")
    text = antwort.content.decode()
    assert "Im Teil" in text
    assert "<html" not in text
    assert 'hx-trigger="every 15s"' in text
    assert "HX-Request" in antwort["Vary"]


# --- Eingangsliste auf der Startseite ----------------------------------------------------------


def _start(b: Besetzung, wer: str = "entwickler") -> str:
    antwort = angemeldet(b.nutzer(wer)).get("/")
    assert antwort.status_code == 200
    return antwort.content.decode()


def test_start_leer(b: Besetzung) -> None:
    text = _start(b)
    assert "Wartet auf mich" in text
    assert "Nichts wartet auf dich." in text
    assert "Meine Projekte" in text and b.projekt.name in text


def test_start_gefuellt_aelteste_oben(b: Besetzung) -> None:
    n = b.nutzer("entwickler")
    p = b.projekt
    alt = fabrik.aufgabe(projekt=p, titel="Alte Aufgabe", schritt="triage", issue_nr=38)
    neu = fabrik.aufgabe(projekt=p, titel="Neue Aufgabe", schritt="entscheidungen")
    e1 = Benachrichtigung.objects.create(
        nutzer=n,
        projekt=p,
        aufgabe=neu,
        ereignis="entscheidung_offen",
        schritt="entscheidungen",
        text="x",
    )
    e2 = Benachrichtigung.objects.create(
        nutzer=n, projekt=p, aufgabe=alt, ereignis="annahme_offen", schritt="triage", text="y"
    )
    Benachrichtigung.objects.filter(pk=e2.pk).update(
        angelegt_am=timezone.now() - timedelta(hours=2)
    )
    Benachrichtigung.objects.create(
        nutzer=n,
        projekt=p,
        aufgabe=alt,
        ereignis="handarbeit_offen",
        schritt="triage",
        text="z",
        erledigt_am=timezone.now(),
    )
    text = _start(b)
    assert "Nichts wartet auf dich." not in text
    assert text.index("Alte Aufgabe") < text.index("Neue Aufgabe")
    assert "Annahme offen" in text and "Entscheidung offen" in text
    assert "Handarbeit" not in text  # erledigt
    assert f'href="/p/{p.kurz}/a/{alt.pk}/"' in text
    assert "Triage" in text
    assert re.search(r"\d\d\.\d\d\.\d{4} \d\d:\d\d", text)
    assert e1.pk


def test_start_unsichtbares_projekt_ausgeblendet(b: Besetzung, abfrage: ScheinAbfrage) -> None:
    n = b.nutzer("entwickler")
    a = fabrik.aufgabe(projekt=b.projekt, titel="Geheimer Titel", schritt="triage")
    Benachrichtigung.objects.create(
        nutzer=n,
        projekt=b.projekt,
        aufgabe=a,
        ereignis="annahme_offen",
        schritt="triage",
        text="Geheimer Text",
    )
    abfrage.ergebnis = False
    text = _start(b)
    assert "Geheimer Titel" not in text and "Geheimer Text" not in text
    assert b.projekt.name not in text.split("</header>", 1)[1]


def test_start_stoerung_oben_und_gelesen(b: Besetzung) -> None:
    n = b.nutzer("admin")
    a = fabrik.aufgabe(projekt=b.projekt, titel="Wartende Aufgabe", schritt="plan-freigabe")
    Benachrichtigung.objects.create(
        nutzer=n,
        projekt=b.projekt,
        aufgabe=a,
        ereignis="freigabe_offen",
        schritt="plan-freigabe",
        text="f",
    )
    stoerung = Benachrichtigung.objects.create(
        nutzer=n, ereignis="stoerung", text="Forgejo-Verbindung gesperrt."
    )
    text = _start(b, "admin")
    assert "Forgejo-Verbindung gesperrt." in text
    assert text.index("Forgejo-Verbindung gesperrt.") < text.index("Wartende Aufgabe")
    assert f'action="/eingang/{stoerung.pk}/gelesen/"' in text
    client = angemeldet(n)
    assert client.get(f"/eingang/{stoerung.pk}/gelesen/").status_code == 405
    antwort = client.post(f"/eingang/{stoerung.pk}/gelesen/")
    assert antwort.status_code == 302 and antwort["Location"] == "/"
    stoerung.refresh_from_db()
    assert stoerung.erledigt_am is not None
    assert "Forgejo-Verbindung gesperrt." not in _start(b, "admin")


def test_gelesen_nur_eigene_stoerung(b: Besetzung) -> None:
    fremd = Benachrichtigung.objects.create(
        nutzer=b.nutzer("leitung"), ereignis="stoerung", text="s"
    )
    a = fabrik.aufgabe(projekt=b.projekt, schritt="triage")
    keine_stoerung = Benachrichtigung.objects.create(
        nutzer=b.nutzer("admin"),
        projekt=b.projekt,
        aufgabe=a,
        ereignis="annahme_offen",
        schritt="triage",
        text="a",
    )
    client = angemeldet(b.nutzer("admin"))
    assert client.post(f"/eingang/{fremd.pk}/gelesen/").status_code == 404
    assert client.post(f"/eingang/{keine_stoerung.pk}/gelesen/").status_code == 404
    assert angemeldet(None).post(f"/eingang/{fremd.pk}/gelesen/").status_code == 302
    fremd.refresh_from_db()
    keine_stoerung.refresh_from_db()
    assert fremd.erledigt_am is None and keine_stoerung.erledigt_am is None


def test_start_meine_projekte_zahlen(b: Besetzung) -> None:
    p = b.projekt
    fabrik.aufgabe(projekt=p, schritt="triage")
    fabrik.aufgabe(projekt=p, schritt="plan-freigabe")
    fabrik.aufgabe(projekt=p, schritt="rueckblick", zustand="abgeschlossen")
    text = _start(b)
    assert "2 aktive Aufgaben" in text
    assert "1 offene Freigabe" in text
    assert f'href="/p/{p.kurz}/"' in text


def test_kopfzeile_zaehler(b: Besetzung) -> None:
    n = b.nutzer("entwickler")
    a = fabrik.aufgabe(projekt=b.projekt, schritt="triage")
    Benachrichtigung.objects.create(
        nutzer=n, projekt=b.projekt, aufgabe=a, ereignis="annahme_offen", schritt="triage", text="a"
    )
    Benachrichtigung.objects.create(nutzer=n, ereignis="stoerung", text="s")
    text = angemeldet(n).get("/konto/").content.decode()
    kopf = text.split("</header>")[0]
    assert re.search(r'href="/"[^>]*>[^<]*Wartet auf mich[^<]*<span[^>]*>\(?2\)?', kopf)


# --- Konto -----------------------------------------------------------------------------------


@override_settings(SC_SMTP_URL="smtp://u:p@mail.example.org:587", SC_TELEGRAM_TOKEN="")
def test_konto_kanaele(b: Besetzung) -> None:
    n = b.nutzer("leitung")
    Kanaleinstellung.objects.create(nutzer=n, kanal="email", ziel=b"verschluesselt", aktiv=True)
    text = angemeldet(n).get("/konto/").content.decode()
    kanaele = text.split("Kanäle", 1)[1]
    assert "E-Mail" in kanaele and "Telegram" in kanaele and "Webhook" in kanaele
    email = kanaele.split("E-Mail", 1)[1].split("Telegram", 1)[0]
    assert "aktiv" in email and "Ziel gesetzt" in email
    telegram = kanaele.split("Telegram", 1)[1].split("Webhook", 1)[0]
    assert "SC_TELEGRAM_TOKEN" in telegram
    webhook = kanaele.split("Webhook", 1)[1]
    assert "Nicht eingerichtet" in webhook
    assert "verschluesselt" not in text
