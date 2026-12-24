"""04 §6 Outbox, §7 Ratenstand in der Datenbank, §11 „kein Verlust bei 100 Ausfällen“, 01 §8
Geheimnisse und die Jobs aus `forgejo/tasks.py`. Geprüft gegen PostgreSQL (Marke db) und einen
Schein-Forgejo; keine Anfrage verlässt den Prozess."""

import json
import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from croniter import croniter
from cryptography.fernet import Fernet, InvalidToken
from django.db import transaction
from hypothesis import given
from hypothesis import strategies as st
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern import forgejo
from schwabencode_kern.kommentar import maschinenblock
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_web.forgejo import dienste, tasks, uebergabe
from schwabencode_web.forgejo.models import Outbox, Ratenstand
from schwabencode_web.projekte import geheimnisse
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_forgejo import (
    BOT,
    ETIKETTEN,
    GEHEIMNISSE,
    Aufbau,
    aufbau_mit_aufzeichnung,
    aufbauen,
    forgejo_verbindung,
    repo_pfad,
)
from tests.kern.pruefungen.test_kuerzen_geschwaerzt import ADRESSE, PASSWORT

pytestmark = pytest.mark.db


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


ISSUE = {"titel": "Login reparieren", "text": "## Ausgangslage\nText", "etiketten": ["kette/haupt"]}


def _kopf(r: httpx.Request) -> dict[str, Any]:
    return json.loads(r.content) if r.content else {}


# --- 01 §8 Geheimnisse ------------------------------------------------------------------------


def test_geheimnisse_hin_und_zurueck() -> None:
    geheim = geheimnisse.verschluesseln(GEHEIMNISSE)
    assert b"kommentar-wert-zum-test" not in geheim
    assert geheimnisse.entschluesseln(memoryview(geheim)) == GEHEIMNISSE


def test_geheimnisse_fremder_schluessel_scheitert() -> None:
    fremd = Fernet(Fernet.generate_key()).encrypt(b'{"a": 1}')
    with pytest.raises(InvalidToken):
        geheimnisse.entschluesseln(fremd)


def test_forgejo_fuer_nimmt_einstellungen_geheimnisse_und_vorgaben(aufbau: Aufbau) -> None:
    v = forgejo_verbindung(stoss=3, proxy_url="")
    f = dienste.forgejo_fuer(v, uhr=aufbau.uhr)
    assert f.v.basis_url == "https://forgejo.example.org"
    assert f.v.kommentar_token == GEHEIMNISSE["kommentar_token"]
    assert f.v.code_token == GEHEIMNISSE["code_token"]
    assert (f.v.stoss, f.v.anfragen_je_sekunde, f.v.zeitlimit_s) == (3, 2.0, 30.0)
    assert f.v.client_zertifikat_pem == "" and f.v.bot_name == "schwabencode-bot"


# --- 04 §7 Ratenstand in der Datenbank ----------------------------------------------------------


def test_ratenzeile_legt_fehlende_zeile_mit_vollem_eimer_an(aufbau: Aufbau) -> None:
    v = aufbau.projekt.forgejo
    zeile = dienste.RatenzeileDb(v.pk, aufbau.uhr, stoss=5)
    warten = zeile.aendern(lambda z: forgejo.marke_nehmen(z, aufbau.uhr.jetzt(), 2.0, 5))
    assert warten == 0.0
    stand = Ratenstand.objects.get(verbindung=v)
    assert stand.marken == Decimal("4.0000")
    assert stand.zuletzt_am == aufbau.uhr.jetzt()


def test_ratenzeile_traegt_den_schutzschalter(aufbau: Aufbau) -> None:
    """Drei 403 in Folge sperren die Verbindung in der Datenbank; danach geht nichts mehr hinaus,
    und die Instanz-Admins bekommen eine Störung (04 §7)."""
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.schein.antworten.extend(httpx.Response(403, text="verboten") for _ in range(3))
    for _ in range(3):
        aufbau.bis_faellig(Outbox.objects.get())
        aufbau.senden()
    stand = Ratenstand.objects.get(verbindung=aufbau.projekt.forgejo)
    assert stand.ablehnungen_in_folge == 3 and stand.sperrstufe == 1
    assert stand.gesperrt_bis is not None
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.instanz_admin)
    assert meldung.ereignis == "stoerung" and aufbau.projekt.forgejo.name in meldung.text
    vorher = len(aufbau.schein.anfragen)
    aufbau.bis_faellig(Outbox.objects.get())
    bericht = aufbau.senden()
    assert len(aufbau.schein.anfragen) == vorher
    assert bericht.gesperrt == {aufbau.projekt.forgejo.pk}
    assert Outbox.objects.get().versuche == 3


# --- 04 §6 outbox_anlegen: Schlüssel, Folge, Einreihen ------------------------------------------


def test_schluessel_folgt_04_6_mit_zaehler(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe()
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=4)
    a = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"}, lauf=lauf)
    b = aufbau.zeile(aufgabe, "kommentar_aendern", {"text": "y"}, lauf=lauf)
    c = aufbau.zeile(aufgabe, "kommentar_aendern", {"text": "z"}, lauf=lauf)
    d = aufbau.zeile(aufgabe, "etiketten_setzen", {"etiketten": []})
    assert [z.schluessel for z in (a, b, c, d)] == [
        f"a{aufgabe.pk}:4:kommentar_anlegen:1",
        f"a{aufgabe.pk}:4:kommentar_aendern:1",
        f"a{aufgabe.pk}:4:kommentar_aendern:2",
        f"a{aufgabe.pk}:0:etiketten_setzen:1",
    ]
    assert [z.folge for z in (a, b, c, d)] == [1, 2, 3, 4]


def test_epic_schluessel_und_eigene_folge(aufbau: Aufbau) -> None:
    epic = fabrik.epic(projekt=aufbau.projekt)
    aufbau.zeile(aufbau.aufgabe(), "etiketten_setzen", {"etiketten": []})
    zeile = dienste.outbox_anlegen(
        projekt=aufbau.projekt,
        epic=epic,
        aktion="issue_anlegen",
        nutzlast=ISSUE,
        jetzt=aufbau.uhr.jetzt(),
    )
    assert zeile is not None
    assert (zeile.schluessel, zeile.folge) == (f"e{epic.pk}:0:issue_anlegen:1", 1)


def test_gleicher_schluessel_wird_verworfen(aufbau: Aufbau) -> None:
    """Idempotenz (02 §4, A406): ein ausdrücklicher Zähler, der schon vergeben ist, legt nichts an
    und lässt die umgebende Transaktion benutzbar."""
    aufgabe = aufbau.aufgabe()
    with transaction.atomic():
        erste = aufbau.zeile(aufgabe, "issue_anlegen", ISSUE, zaehler=1)
        zweite = dienste.outbox_anlegen(
            projekt=aufbau.projekt,
            aufgabe=aufgabe,
            aktion="issue_anlegen",
            nutzlast=ISSUE,
            jetzt=aufbau.uhr.jetzt(),
            zaehler=1,
        )
        assert zweite is None
        assert Outbox.objects.count() == 1
    assert erste.folge == 1


def test_job_wird_nach_dem_commit_einmal_eingereiht(
    aufbau: Aufbau, django_capture_on_commit_callbacks
) -> None:
    aufgabe = aufbau.aufgabe()
    with django_capture_on_commit_callbacks(execute=True) as rueckrufe:
        aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    assert len(rueckrufe) == 1
    with django_capture_on_commit_callbacks(execute=True):
        aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"})
    jobs = ProcrastinateJob.objects.filter(task_name="forgejo.outbox_senden", status="todo")
    assert jobs.count() == 1, "queueing_lock: ein wartender Job genügt, AlreadyEnqueued abgefangen"
    assert jobs.get().queue_name == "forgejo"


def test_kein_job_ohne_commit(aufbau: Aufbau, django_capture_on_commit_callbacks) -> None:
    aufgabe = aufbau.aufgabe()
    with django_capture_on_commit_callbacks(execute=False) as rueckrufe:
        try:
            with transaction.atomic():
                aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
                raise RuntimeError("Zustandswechsel scheitert")
        except RuntimeError:
            pass
    assert rueckrufe == [] and Outbox.objects.count() == 0


# --- 04 §6 Versand ------------------------------------------------------------------------------


def test_issue_anlegen_schreibt_marke_und_etikett_schwabencode(aufbau: Aufbau) -> None:
    """Kalt-Review W2 Befund 1 und 2: Marke in der ersten Zeile, Etikett `schwabencode` gesetzt, die
    aufbereitete Nutzlast steht danach in der gesendeten Zeile (das Soll des Abgleichs)."""
    aufgabe = aufbau.aufgabe()
    zeile = aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    bericht = aufbau.senden()
    assert bericht.gesendet == 1
    post = next(r for r in aufbau.schein.anfragen if r.method == "POST")
    daten = _kopf(post)
    marke = forgejo.marke_schreiben("aufgabe", aufgabe.pk, "haupt")
    assert daten["body"] == f"{marke}\n{ISSUE['text']}"
    assert forgejo.marke_lesen(str(daten["body"])) == ("aufgabe", aufgabe.pk)
    assert sorted(daten["labels"]) == [1, 2]
    zeile.refresh_from_db()
    aufgabe.refresh_from_db()
    assert zeile.zustand == "gesendet" and aufgabe.issue_nr == 7
    assert zeile.antwort == {"nummer": 7, "id": 70}
    assert zeile.nutzlast["text"] == daten["body"]
    assert zeile.nutzlast["etiketten"] == ["kette/haupt", "schwabencode"]


def test_epic_issue_traegt_marke_epic(aufbau: Aufbau) -> None:
    epic = fabrik.epic(projekt=aufbau.projekt)
    dienste.outbox_anlegen(
        projekt=aufbau.projekt,
        epic=epic,
        aktion="issue_anlegen",
        nutzlast={"titel": "Epic", "text": "Liste", "etiketten": []},
        jetzt=aufbau.uhr.jetzt(),
    )
    aufbau.senden()
    post = next(r for r in aufbau.schein.anfragen if r.method == "POST")
    assert forgejo.marke_lesen(str(_kopf(post)["body"])) == ("epic", epic.pk)
    epic.refresh_from_db()
    assert epic.issue_nr == 7


def test_reihenfolge_je_aufgabe_und_folgezeilen_warten_auf_issue(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe()
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=1)
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "Lauf 1"}, lauf=lauf)
    aufbau.zeile(aufgabe, "kommentar_aendern", {"text": "Lauf 1, fertig"}, lauf=lauf)
    aufbau.zeile(aufgabe, "issue_schliessen", {})
    aufbau.senden()
    pfad = repo_pfad(aufbau.projekt)
    assert [p for p in aufbau.schein.pfade() if not p.endswith("/labels")] == [
        f"POST {pfad}/issues",
        f"POST {pfad}/issues/7/comments",
        f"PATCH {pfad}/issues/comments/500",
        f"PATCH {pfad}/issues/7",
    ]
    assert _kopf(aufbau.schein.anfragen[-1]) == {"state": "closed"}
    lauf.refresh_from_db()
    assert lauf.kommentar_id == 500
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}


def test_ohne_issue_nr_wartet_die_zeile(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"})
    bericht = aufbau.senden()
    assert aufbau.schein.anfragen == [] and bericht.gesendet == 0
    assert Outbox.objects.get().zustand == "offen"


def test_nicht_faellige_zeile_haelt_die_aufgabe_an_andere_nicht(aufbau: Aufbau) -> None:
    langsam, schnell = aufbau.aufgabe(issue_nr=11), aufbau.aufgabe(issue_nr=12)
    erste = aufbau.zeile(langsam, "kommentar_anlegen", {"text": "1"})
    aufbau.zeile(langsam, "kommentar_anlegen", {"text": "2"})
    aufbau.zeile(schnell, "kommentar_anlegen", {"text": "3"})
    Outbox.objects.filter(pk=erste.pk).update(
        naechster_versuch_am=aufbau.uhr.jetzt() + timedelta(minutes=5)
    )
    aufbau.senden()
    pfad = repo_pfad(aufbau.projekt)
    assert aufbau.schein.pfade() == [f"POST {pfad}/issues/12/comments"]


@pytest.mark.parametrize(
    ("versuche_vorher", "warten_s"), [(0, 60), (1, 120), (5, 1920), (6, 3600), (40, 3600)]
)
def test_backoff_nach_04_6(aufbau: Aufbau, versuche_vorher: int, warten_s: int) -> None:
    """`naechster_versuch_am` = jetzt + min(30 s · 2^versuche, 1 h) mit dem erhöhten Wert."""
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=3), "kommentar_anlegen", {"text": "x"})
    Outbox.objects.filter(pk=zeile.pk).update(versuche=versuche_vorher)
    aufbau.schein.antworten.append(httpx.Response(503, text="wartung"))
    bericht = aufbau.senden()
    zeile.refresh_from_db()
    assert bericht.wiederholt == 1 and zeile.zustand == "offen"
    assert zeile.versuche == versuche_vorher + 1
    assert zeile.naechster_versuch_am == aufbau.uhr.jetzt() + timedelta(seconds=warten_s)
    assert "503" in zeile.letzter_fehler


@pytest.mark.parametrize(
    "fehler", [httpx.ConnectError("weg"), httpx.ReadTimeout("zu langsam"), httpx.Response(429)]
)
def test_netzfehler_zeitlimit_429_bleiben_offen(
    aufbau: Aufbau, fehler: httpx.Response | Exception
) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=3), "kommentar_anlegen", {"text": "x"})
    aufbau.schein.antworten.append(fehler)
    aufbau.senden()
    zeile.refresh_from_db()
    assert (zeile.zustand, zeile.versuche) == ("offen", 1)


def test_retry_after_hat_vorrang(aufbau: Aufbau) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=3), "kommentar_anlegen", {"text": "x"})
    aufbau.schein.antworten.append(httpx.Response(429, headers={"Retry-After": "7"}))
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.naechster_versuch_am == aufbau.uhr.jetzt() + timedelta(seconds=7)


def test_404_scheitert_endgueltig_ohne_blockade(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=3)
    erste = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "1"})
    zweite = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "2"})
    aufbau.schein.antworten.append(httpx.Response(404, text="weg"))
    bericht = aufbau.senden()
    erste.refresh_from_db()
    zweite.refresh_from_db()
    assert (erste.zustand, zweite.zustand) == ("gescheitert", "gesendet")
    assert "404" in erste.letzter_fehler
    assert bericht.gescheitert == 1 and bericht.gesendet == 1
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.projekt_admin)
    # 02 §5: Aufgabe und Schritt bleiben bei `stoerung` leer; der Text nennt die Aufgabe.
    assert (meldung.ereignis, meldung.aufgabe_id, meldung.schritt) == ("stoerung", None, "")
    assert meldung.projekt_id == aufbau.projekt.pk and f"Aufgabe #{aufgabe.pk}" in meldung.text
    assert Benachrichtigung.objects.count() == 1, "nur die Admins des Projekts"
    assert aufbau.ereignisse == []


def test_gleiche_stoerung_nur_einmal_offen(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=3)
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "1"})
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "2"})
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "3"})
    aufbau.schein.antworten.extend([httpx.Response(409), httpx.Response(409), httpx.Response(422)])
    aufbau.senden()
    assert Outbox.objects.filter(zustand="gescheitert").count() == 3
    assert Benachrichtigung.objects.filter(nutzer=aufbau.projekt_admin).count() == 2


def test_unbekannte_aktion_wird_nicht_still_verworfen(aufbau: Aufbau) -> None:
    with pytest.raises(ValueError, match="issue_loeschen"):
        aufbau.zeile(aufbau.aufgabe(), "issue_loeschen", {})


def test_unbrauchbare_verbindung_laesst_zeilen_unberuehrt(aufbau: Aufbau) -> None:
    """Fehlt ein Geheimnis, ist keine Zeile schuld: Die Verbindung setzt aus, eine Störung an die
    Instanz-Admins, auch nach mehreren Läufen nur eine offene (A433)."""
    v = aufbau.projekt.forgejo
    v.geheimnisse = geheimnisse.verschluesseln({"kommentar_token": "nur-einer"})
    v.save()
    zeilen = [
        aufbau.zeile(aufbau.aufgabe(issue_nr=n), "kommentar_anlegen", {"text": "x"}) for n in (1, 2)
    ]
    aufbau.senden()
    bericht = aufbau.senden()
    assert bericht.gesperrt == {v.pk} and aufbau.schein.anfragen == []
    for zeile in zeilen:
        zeile.refresh_from_db()
        assert (zeile.zustand, zeile.versuche) == ("offen", 0)
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.instanz_admin)
    assert v.name in meldung.text and "nur-einer" not in meldung.text


def test_unerwarteter_fehler_haelt_die_schleife_nicht_an(aufbau: Aufbau) -> None:
    """Ein TLS-Fehler außerhalb von httpx (z. B. beim Laden des Zertifikats) wartet wie ein
    Netzfehler; die übrigen Aufgaben werden im selben Lauf gesendet."""
    kaputt = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    gut = aufbau.zeile(aufbau.aufgabe(issue_nr=2), "kommentar_anlegen", {"text": "y"})
    aufbau.schein.antworten.append(ssl.SSLError("Zertifikat nicht ladbar"))
    aufbau.senden()
    kaputt.refresh_from_db()
    gut.refresh_from_db()
    assert (kaputt.zustand, kaputt.versuche, gut.zustand) == ("offen", 1, "gesendet")
    assert "SSLError" in kaputt.letzter_fehler


# Zugangsdaten in einer Adresse; das Passwort reicht über die Grenze von 2000 Zeichen (K9, A760).
_PASSWORT = "geheim" + "99xyz"
_ADRESSE = "postgres:" + "//" + "konto" + ":" + _PASSWORT + "@" + "db/werk"


def _an_der_grenze(klasse: str) -> str:
    """Fehlertext, bei dem der Schnitt nach 2000 Zeichen mitten im Passwort läge."""
    schnitt = _ADRESSE.index(_PASSWORT) + len("gehei")  # so viel Adresse bliebe vor dem Schnitt
    return "x " * ((2000 - len(f"{klasse}: ") - schnitt) // 2) + _ADRESSE


@pytest.mark.parametrize(
    ("fehler", "zustand"),
    [
        (RuntimeError(_an_der_grenze("RuntimeError")), "offen"),  # _spaeter
        (ValueError(_an_der_grenze("ValueError")), "gescheitert"),  # _gescheitert
    ],
)
def test_letzter_fehler_wird_vor_dem_kuerzen_geschwaerzt(
    aufbau: Aufbau, fehler: Exception, zustand: str
) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    aufbau.schein.antworten.append(fehler)
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.zustand == zustand
    assert len(zeile.letzter_fehler) <= 2000 and "gehei" not in zeile.letzter_fehler
    assert "[geschwärzt]" in zeile.letzter_fehler


def _zertifikat_ungueltig() -> httpx.ConnectError:
    """Wie httpx/httpcore: ConnectError <- (cause) httpcore <- (context) ssl-Prüfung."""
    mitte = RuntimeError("httpcore")
    mitte.__context__ = ssl.SSLCertVerificationError(1, "certificate verify failed")
    fehler = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")
    fehler.__cause__ = mitte
    return fehler


def test_konfigurationsfehler_laesst_die_zeile_offen(aufbau: Aufbau) -> None:
    """Ein ungültiges Serverzertifikat verwirft keine Zeile, zählt aber als Ablehnung (04 §7,
    A1694): erst die dritte in Folge sperrt."""
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    aufbau.schein.antworten.append(_zertifikat_ungueltig())
    aufbau.senden()
    zeile.refresh_from_db()
    assert (zeile.zustand, zeile.versuche) == ("offen", 1)
    assert zeile.letzter_fehler.startswith("Konfigurationsfehler: ")
    stand = Ratenstand.objects.get(verbindung=aufbau.projekt.forgejo)
    assert (stand.ablehnungen_in_folge, stand.gesperrt_bis) == (1, None)


def test_issue_anlegen_gescheitert_geht_an_die_uebergabe(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "wartet"})
    aufbau.schein.regeln.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    assert [(e.aufgabe_id, e.ereignis) for e in aufbau.ereignisse] == [
        (aufgabe.pk, "issue_anlegen_gescheitert")
    ]
    assert list(Outbox.objects.order_by("folge").values_list("zustand", flat=True)) == [
        "gescheitert",
        "offen",
    ]


def test_issue_anlegen_gescheitert_pausiert_die_aufgabe_durchgehend(db: None) -> None:
    """Ohne Aufzeichnung: 422 auf `issue_anlegen` → Kern pausiert mit dem Grund (A447, A673)."""
    aufbau = aufbauen([])
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.schein.regeln.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    aufgabe.refresh_from_db()
    assert (aufgabe.zustand, aufgabe.pause_grund) == ("pausiert", "issue_anlegen_gescheitert")


def test_issue_anlegen_gescheitert_nicht_zugestellt_wird_stoerung(
    aufbau: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uebergabe, "ereignis_an_kern", lambda e: "RuntimeError: kaputt")
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.schein.regeln.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    texte = list(
        Benachrichtigung.objects.filter(nutzer=aufbau.projekt_admin).values_list("text", flat=True)
    )
    assert any("nicht pausiert werden: RuntimeError: kaputt" in t for t in texte), texte


def test_nicht_zugestellter_fehlertext_kommt_geschwaerzt_in_die_stoerung(
    db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B-S1 (A1579, Review B5): Der Text aus `ereignis_an_kern` steht in der Störung für die
    Admins, also darf er kein Geheimnis tragen."""

    class _Scheitert:
        def issue_anlegen_gescheitert(self, aufgabe_id: int) -> None:
            raise RuntimeError(f"Zugang {ADRESSE}")

    monkeypatch.setattr(uebergabe.speicher, "dienst_fuer", lambda projekt: _Scheitert())
    aufbau = aufbauen([])
    aufgabe = aufbau.aufgabe()
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.schein.regeln.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    texte = list(
        Benachrichtigung.objects.filter(nutzer=aufbau.projekt_admin).values_list("text", flat=True)
    )
    (gemeldet,) = [t for t in texte if "nicht pausiert werden" in t]
    assert GESCHWAERZT in gemeldet
    assert not any(PASSWORT in t or ADRESSE in t for t in texte), texte


# --- Zeilen ohne Issue (A674) -------------------------------------------------------------------


def test_kommentar_vor_issue_anlegen_wird_nachgezogen(aufbau: Aufbau) -> None:
    """Chat-Phase: Der Kommentar entsteht vor `issue_anlegen`. Er wartet sichtbar; sobald
    `issue_anlegen` da ist, geht es vor, und die Aufgabe hängt nicht."""
    aufgabe = aufbau.aufgabe()
    kommentar = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "pausiert"})
    aufbau.senden()
    kommentar.refresh_from_db()
    assert kommentar.zustand == "offen"
    assert kommentar.letzter_fehler == "Wartet auf das Issue: noch kein issue_anlegen"
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.senden()
    aufbau.senden()
    pfad = repo_pfad(aufbau.projekt)
    assert [p for p in aufbau.schein.pfade() if p.startswith("POST")] == [
        f"POST {pfad}/issues",
        f"POST {pfad}/issues/7/comments",
    ]
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}
    kommentar.refresh_from_db()
    assert kommentar.letzter_fehler == ""


def test_vorgezogenes_issue_anlegen_haelt_seine_wartezeit(aufbau: Aufbau) -> None:
    """Scheitert das vorgezogene `issue_anlegen` vorübergehend, wird es erst nach
    `naechster_versuch_am` wiederholt (04 §6); der Kommentar zeigt, worauf er wartet."""
    aufgabe = aufbau.aufgabe()
    kommentar = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "pausiert"})
    anlegen = aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    pfad = f"POST {repo_pfad(aufbau.projekt)}/issues"
    ausfall = aufbau.schein.regeln
    ausfall.insert(0, lambda r: httpx.Response(503) if r.method == "POST" else None)
    aufbau.senden()
    kommentar.refresh_from_db()
    assert kommentar.letzter_fehler == "Wartet auf das Issue: issue_anlegen wird gesendet"
    aufbau.senden()
    assert aufbau.schein.pfade().count(pfad) == 1, "nicht vor naechster_versuch_am"
    ausfall.pop(0)
    aufbau.bis_faellig(anlegen)
    aufbau.senden()
    aufbau.senden()
    assert aufbau.schein.pfade().count(pfad) == 2
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}


def test_zeile_ohne_issue_wartet_sichtbar_nach_gescheitertem_issue_anlegen(aufbau: Aufbau) -> None:
    """04 §6: gescheitertes `issue_anlegen` → die Folgezeilen warten sichtbar; nach „erneut
    senden“ (die Zeile wieder `offen`, W5b) fließt alles nach."""
    aufgabe = aufbau.aufgabe()
    anlegen = aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    kommentar = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"})
    abweisen = aufbau.schein.regeln
    abweisen.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    kommentar.refresh_from_db()
    assert kommentar.zustand == "offen"
    assert kommentar.letzter_fehler == "Wartet auf das Issue: issue_anlegen ist gescheitert"
    vorher = kommentar.geaendert_am
    aufbau.senden()
    kommentar.refresh_from_db()
    assert kommentar.geaendert_am == vorher, "gleicher Grund wird nicht neu geschrieben"
    abweisen.pop(0)
    Outbox.objects.filter(pk=anlegen.pk).update(zustand="offen")
    aufbau.senden()
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}
    assert Benachrichtigung.objects.filter(text__contains="Wartet").count() == 0


def test_fehlendes_pflichtfeld_ist_ein_programmfehler(aufbau: Aufbau) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(), "issue_anlegen", {"plan": True})
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.zustand == "gescheitert" and "titel" in zeile.letzter_fehler
    assert aufbau.schein.anfragen == []


def test_unbekanntes_verwaltetes_etikett_scheitert(aufbau: Aufbau) -> None:
    """Ein verwaltetes Etikett, das im Repo fehlt, kann nie gesetzt werden (A671)."""
    soll = {"etiketten": ["klasse/gross"]}
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", soll)
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.zustand == "gescheitert" and "klasse/gross" in zeile.letzter_fehler


def test_etiketten_setzen_behaelt_schwabencode(aufbau: Aufbau) -> None:
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    post = next(r for r in aufbau.schein.anfragen if r.method == "POST")
    assert sorted(_kopf(post)["labels"]) == [1, 4]


# --- etiketten_setzen als Differenz der verwalteten Etiketten (A454, A670–A672) --------------

FREMD = {"id": 90, "name": "fremd/mensch"}
FREMD_NEU = {"id": 91, "name": "fremd/neu"}


def _issue_mit_etiketten(
    aufbau: Aufbau,
    nr: int,
    namen: list[str],
    *,
    fremde: tuple[dict[str, Any], ...] = (FREMD,),
    nach_lesen: Callable[[list[dict[str, Any]]], None] | None = None,
    loeschen: Callable[[httpx.Request], httpx.Response | None] | None = None,
) -> list[dict[str, Any]]:
    """Schein-Issue mit Gedächtnis wie Forgejo: GET liest, POST fügt hinzu, DELETE entfernt eines.
    `nach_lesen(speicher)` läuft nach der Antwort auf das GET (ein Mensch handelt);
    `loeschen(request)` darf statt 204 eine eigene Antwort geben."""
    nach_id = {int(str(e["id"])): e for e in ETIKETTEN}
    speicher = [dict(e) for e in ETIKETTEN if e["name"] in namen] + [dict(f) for f in fremde]
    pfad = f"{repo_pfad(aufbau.projekt)}/issues/{nr}"

    def regel(r: httpx.Request) -> httpx.Response | None:
        p = r.url.path.removeprefix("/api/v1")
        if r.method == "GET" and p == pfad:
            antwort = httpx.Response(
                200, json={"number": nr, "labels": [dict(e) for e in speicher]}
            )
            if nach_lesen is not None:
                nach_lesen(speicher)
            return antwort
        if r.method == "POST" and p == f"{pfad}/labels":
            da = {e["id"] for e in speicher}
            speicher.extend(dict(nach_id[i]) for i in _kopf(r)["labels"] if i not in da)
            return httpx.Response(200, json=speicher)
        if r.method == "DELETE" and p.startswith(f"{pfad}/labels/"):
            if loeschen is not None and (eigene := loeschen(r)) is not None:
                return eigene
            weg = int(p.rsplit("/", 1)[1])
            speicher[:] = [e for e in speicher if e["id"] != weg]
            return httpx.Response(204)
        return None

    aufbau.schein.regeln.insert(0, regel)
    return speicher


def _namen(speicher: list[dict[str, Any]]) -> set[str]:
    return {str(e["name"]) for e in speicher}


def test_etikett_eines_menschen_bleibt(aufbau: Aufbau) -> None:
    speicher = _issue_mit_etiketten(aufbau, 2, ["schwabencode", "wartet-auf-mensch"])
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch"}
    assert all(r.method != "PUT" for r in aufbau.schein.anfragen)
    assert Outbox.objects.get().zustand == "gesendet"


def test_mensch_setzt_etikett_zwischen_lesen_und_senden(aufbau: Aufbau) -> None:
    speicher = _issue_mit_etiketten(
        aufbau,
        2,
        ["schwabencode", "wartet-auf-mensch"],
        nach_lesen=lambda s: s.append(dict(FREMD_NEU)),
    )
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch", "fremd/neu"}


def test_verwaltetes_etikett_nicht_mehr_soll_verschwindet(aufbau: Aufbau) -> None:
    speicher = _issue_mit_etiketten(aufbau, 2, ["schwabencode", "kette/haupt", "wartet-auf-mensch"])
    soll = {"etiketten": ["kette/haupt", "schritt/chat"]}
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", soll)
    aufbau.senden()
    pfad = f"{repo_pfad(aufbau.projekt)}/issues/2"
    repo_etiketten = f"GET {repo_pfad(aufbau.projekt)}/labels"
    assert [p for p in aufbau.schein.pfade() if p != repo_etiketten] == [
        f"GET {pfad}",
        f"POST {pfad}/labels",
        f"DELETE {pfad}/labels/5",
    ]
    assert _kopf(aufbau.schein.anfragen[-2]) == {"labels": [3]}
    assert _namen(speicher) == {"schwabencode", "kette/haupt", "schritt/chat", "fremd/mensch"}
    zeile = Outbox.objects.get()
    assert zeile.antwort == {"nummer": 2, "hinzugefuegt": ["schritt/chat"], "entfernt": [5]}


def test_wiederholtes_senden_ist_idempotent(aufbau: Aufbau) -> None:
    speicher = _issue_mit_etiketten(aufbau, 2, ["schwabencode", "wartet-auf-mensch"])
    aufgabe = aufbau.aufgabe(issue_nr=2)
    aufbau.zeile(aufgabe, "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.zeile(aufgabe, "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    pfad = f"{repo_pfad(aufbau.projekt)}/issues/2"
    schreibend = [p for p in aufbau.schein.pfade() if not p.startswith("GET")]
    assert schreibend == [f"POST {pfad}/labels", f"DELETE {pfad}/labels/5"]
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch"}
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}


def test_wiederholung_nach_ausfall_sendet_nur_den_rest(aufbau: Aufbau) -> None:
    """Fällt das DELETE vorübergehend aus, liest die Wiederholung neu und sendet nur das DELETE."""
    ausfaelle = [httpx.Response(503)]
    speicher = _issue_mit_etiketten(
        aufbau,
        2,
        ["schwabencode", "wartet-auf-mensch"],
        loeschen=lambda r: ausfaelle.pop() if ausfaelle else None,
    )
    zeile = aufbau.zeile(
        aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]}
    )
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.zustand == "offen" and zeile.versuche == 1
    aufbau.schein.anfragen.clear()
    aufbau.bis_faellig(zeile)
    aufbau.senden()
    pfad = f"{repo_pfad(aufbau.projekt)}/issues/2"
    assert aufbau.schein.pfade() == [f"GET {pfad}", f"DELETE {pfad}/labels/5"]
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch"}
    zeile.refresh_from_db()
    assert zeile.zustand == "gesendet"


@pytest.mark.parametrize("status", [404, 409, 422])
def test_entfernen_eines_schon_fehlenden_etiketts_gilt_als_erreicht(
    aufbau: Aufbau, status: int
) -> None:
    """Ein Mensch hat das Etikett zwischen Lesen und DELETE entfernt; Forgejo antwortet endgültig.
    Das Nachlesen zeigt: weg, also erreicht (A672)."""
    speicher: list[dict[str, Any]] = []

    def schon_weg(r: httpx.Request) -> httpx.Response:
        speicher[:] = [e for e in speicher if e["name"] != "wartet-auf-mensch"]
        return httpx.Response(status, json={})

    speicher = _issue_mit_etiketten(
        aufbau, 2, ["schwabencode", "wartet-auf-mensch"], loeschen=schon_weg
    )
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    assert Outbox.objects.get().zustand == "gesendet"
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch"}


@pytest.mark.parametrize("status", [404, 409, 422])
def test_entfernen_scheitert_wenn_das_etikett_bleibt(aufbau: Aufbau, status: int) -> None:
    """Endgültiger Fehler und das Etikett ist noch da: Die Zeile scheitert sichtbar, statt als
    gesendet zu gelten (Kalt-Review W4e)."""
    _issue_mit_etiketten(
        aufbau,
        2,
        ["schwabencode", "wartet-auf-mensch"],
        loeschen=lambda r: httpx.Response(status, json={}),
    )
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", {"etiketten": ["pausiert"]})
    aufbau.senden()
    zeile = Outbox.objects.get()
    assert zeile.zustand == "gescheitert" and str(status) in zeile.letzter_fehler


def test_fremde_namen_der_abgleichsnutzlast_werden_ignoriert(aufbau: Aufbau) -> None:
    """Die Abgleichsreaktion trägt fremde Namen mit (04 §9 Zeile 1); gesendet werden sie nie."""
    speicher = _issue_mit_etiketten(aufbau, 2, ["schwabencode"])
    soll = {"etiketten": ["fremd/x", "fremd/mensch", "pausiert"], "abgleich": "etiketten"}
    aufbau.zeile(aufbau.aufgabe(issue_nr=2), "etiketten_setzen", soll)
    aufbau.senden()
    post = next(r for r in aufbau.schein.anfragen if r.method == "POST")
    assert _kopf(post) == {"labels": [4]}
    assert _namen(speicher) == {"schwabencode", "pausiert", "fremd/mensch"}
    assert Outbox.objects.get().zustand == "gesendet"


_NAMEN = sorted(forgejo.VERWALTETE_ETIKETTEN) + ["fremd/a", "fremd/b", "bug"]


@given(
    soll=st.sets(st.sampled_from(_NAMEN)),
    ist=st.sets(st.sampled_from(_NAMEN)),
)
def test_differenz_beruehrt_nur_verwaltete(soll: set[str], ist: set[str]) -> None:
    """Angewandt ergibt die Differenz (ist − VERWALTET) ∪ (soll ∩ VERWALTET)."""
    ids = {n: i for i, n in enumerate(_NAMEN, start=1)}
    hinzu, weg = dienste.etiketten_differenz(soll, [{"id": ids[n], "name": n} for n in ist])
    namen_weg = {n for n in ist if ids[n] in weg}
    verwaltet = forgejo.VERWALTETE_ETIKETTEN
    assert set(hinzu) <= verwaltet and namen_weg <= verwaltet
    assert (ist - namen_weg) | set(hinzu) == (ist - verwaltet) | (soll & verwaltet)
    assert not set(hinzu) & ist


def test_zugeordnetes_issue_und_kommentar_werden_ohne_anfrage_gesendet(aufbau: Aufbau) -> None:
    """Hat der Abgleich `issue_nr` bzw. `kommentar_id` schon zugeordnet (verlorene Antwort, 04 §6),
    geht keine zweite Anfrage hinaus."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    lauf = fabrik.lauf(aufgabe=aufgabe, kommentar_id=900)
    aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"}, lauf=lauf)
    aufbau.senden()
    assert aufbau.schein.anfragen == []
    assert set(Outbox.objects.values_list("zustand", flat=True)) == {"gesendet"}
    # Kalt-Review: auch ohne Anfrage trägt die Zeile die aufbereitete Nutzlast mit Marke.
    issue_zeile = Outbox.objects.get(aktion="issue_anlegen")
    assert forgejo.marke_lesen(issue_zeile.nutzlast["text"]) == ("aufgabe", aufgabe.pk)
    assert "schwabencode" in issue_zeile.nutzlast["etiketten"]


def _kommentar_forgejo(aufbau: Aufbau, nr: int) -> list[dict[str, Any]]:
    """Schein-Forgejo mit Gedächtnis: POST legt an, GET liest die Kommentare des Issues."""
    gespeichert: list[dict[str, Any]] = []
    pfad = f"{repo_pfad(aufbau.projekt)}/issues/{nr}/comments"

    def anlegen(r: httpx.Request) -> httpx.Response:
        gespeichert.append(
            {"id": 700 + len(gespeichert), "body": _kopf(r)["body"], "user": {"login": BOT}}
        )
        return httpx.Response(201, json=gespeichert[-1])

    aufbau.schein.wenn("POST", pfad, anlegen)
    aufbau.schein.wenn("GET", pfad, lambda r: httpx.Response(200, json=gespeichert))
    return gespeichert


def _erster_post_verloren(aufbau: Aufbau, gespeichert: list[dict[str, Any]]) -> None:
    """Der erste POST legt den Kommentar in Forgejo an, die Antwort geht verloren (Zeitlimit)."""
    erster = [True]

    def verloren(r: httpx.Request) -> httpx.Response | Exception | None:
        if r.method == "POST" and erster[0]:
            erster[0] = False
            gespeichert.append({"id": 700, "body": _kopf(r)["body"], "user": {"login": BOT}})
            return httpx.ReadTimeout("Antwort verloren", request=r)
        return None

    aufbau.schein.regeln.insert(0, verloren)


def _marke(zeile: Outbox) -> tuple[int, str]:
    return zeile.pk, zeile.angelegt_am.astimezone(UTC).isoformat(timespec="microseconds")


def test_antwort_verloren_wiederholung_legt_keinen_zweiten_kommentar_an(aufbau: Aufbau) -> None:
    """Pflichtpunkt des Leitstands zu 04 §6: Der erste POST legt den Kommentar an, die Antwort
    geht verloren (Zeitlimit). Die Wiederholung findet ihn über die Zeilenmarke der Outbox-Zeile
    (A1001) und legt keinen zweiten an; `kommentar_id` zeigt auf den einen Kommentar (A484)."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=4)
    gespeichert = _kommentar_forgejo(aufbau, 9)
    text = "Ergebnis\n\n" + maschinenblock({"lauf": 4, "schritt": "triage"})
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text}, lauf=lauf)
    _erster_post_verloren(aufbau, gespeichert)
    aufbau.senden()
    zeile.refresh_from_db()
    assert (zeile.zustand, zeile.versuche) == ("offen", 1)
    aufbau.bis_faellig(zeile)
    aufbau.senden()
    zeile.refresh_from_db()
    lauf.refresh_from_db()
    assert len(gespeichert) == 1
    assert zeile.zustand == "gesendet" and zeile.antwort["ohne_anfrage"] is True
    assert lauf.kommentar_id == 700
    assert [p for p in aufbau.schein.pfade() if p.startswith("POST")] == [
        f"POST {repo_pfad(aufbau.projekt)}/issues/9/comments"
    ]


def test_wiederholung_ohne_vorhandenen_kommentar_legt_an(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=9)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=4)
    gespeichert = _kommentar_forgejo(aufbau, 9)
    fremd = "Hinweis\n\n" + maschinenblock({"hinweis": "pausiert", "von": "", "grund": ""})
    gespeichert.append({"id": 650, "body": fremd, "user": {"login": BOT}})
    text = "Ergebnis\n\n" + maschinenblock({"lauf": 4, "schritt": "triage"})
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text}, lauf=lauf)
    Outbox.objects.filter(pk=zeile.pk).update(versuche=1)
    aufbau.senden()
    lauf.refresh_from_db()
    assert len(gespeichert) == 2 and lauf.kommentar_id == 701


def test_erster_versuch_liest_nicht_nach(aufbau: Aufbau) -> None:
    """04 §6: Vor dem ersten Versuch fragt der Job nicht bei Forgejo nach."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=4)
    _kommentar_forgejo(aufbau, 9)
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "x"}, lauf=lauf)
    aufbau.senden()
    assert [p.split(" ")[0] for p in aufbau.schein.pfade()] == ["POST"]


def test_hinweis_ohne_lauf_antwort_verloren_genau_ein_kommentar(aufbau: Aufbau) -> None:
    """K8h S5 (A1001, Leitstand 14.12.): Eine Outbox-Zeile erzeugt höchstens einen Kommentar, auch
    ein Hinweis ohne `lauf` (etwa der Hinweis `stand`, A738). Versand nach dem Anlegen
    abgebrochen, Wiederholung, danach genau ein Kommentar zu dieser Zeile."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    gespeichert = _kommentar_forgejo(aufbau, 9)
    text = "Stand der Aufgabe\n\n" + maschinenblock({"hinweis": "stand", "von": "programm"})
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text})
    _erster_post_verloren(aufbau, gespeichert)
    aufbau.senden()
    zeile.refresh_from_db()
    assert (zeile.zustand, zeile.versuche) == ("offen", 1)
    aufbau.bis_faellig(zeile)
    aufbau.senden()
    zeile.refresh_from_db()
    assert len(gespeichert) == 1
    assert zeile.zustand == "gesendet" and zeile.antwort == {"id": 700, "ohne_anfrage": True}
    assert forgejo.zeilenmarke_lesen(gespeichert[0]["body"]) == _marke(zeile)


def test_wiederholung_uebernimmt_nicht_den_gleichen_hinweis_einer_anderen_zeile(
    aufbau: Aufbau,
) -> None:
    """K8h S5 (A1001): Der Schlüssel gilt je Zeile, nicht je Inhalt. Zwei Hinweise mit gleichem
    Text: Die Wiederholung des zweiten legt ihren eigenen Kommentar an."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    gespeichert = _kommentar_forgejo(aufbau, 9)
    text = "Stand der Aufgabe\n\n" + maschinenblock({"hinweis": "stand", "von": "programm"})
    erste = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text})
    aufbau.senden()
    zweite = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text})
    Outbox.objects.filter(pk=zweite.pk).update(versuche=1)
    aufbau.senden()
    zweite.refresh_from_db()
    assert zweite.antwort == {"id": 701}
    assert [forgejo.zeilenmarke_lesen(k["body"]) for k in gespeichert] == [
        _marke(erste),
        _marke(zweite),
    ]


def test_wiederholung_uebernimmt_keinen_kommentar_einer_frueheren_datenbank(
    aufbau: Aufbau,
) -> None:
    """Kalt-Review K8h S5 (A1001): Eine neue Datenbank vergibt Outbox-IDs erneut, die Kommentare in
    Forgejo bleiben. Ein alter Bot-Kommentar mit derselben ID, aber anderer Anlagezeit, gehört nicht
    zu dieser Zeile: Die Wiederholung legt ihren eigenen Kommentar an."""
    aufgabe = aufbau.aufgabe(issue_nr=9)
    gespeichert = _kommentar_forgejo(aufbau, 9)
    text = "Stand der Aufgabe\n\n" + maschinenblock({"hinweis": "stand", "von": "programm"})
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": text})
    alt = forgejo.zeilenmarke_schreiben(zeile.pk, "2020-01-01T00:00:00.000000+00:00")
    gespeichert.append({"id": 650, "body": f"{alt}\n{text}", "user": {"login": BOT}})
    Outbox.objects.filter(pk=zeile.pk).update(versuche=1)
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.antwort == {"id": 701}
    assert forgejo.zeilenmarke_lesen(gespeichert[-1]["body"]) == _marke(zeile)


def test_issue_aendern_text_bekommt_die_marke(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=4)
    zeile = aufbau.zeile(aufgabe, "issue_aendern", {"text": "## Ausgangslage\nneu"})
    aufbau.senden()
    zeile.refresh_from_db()
    patch = aufbau.schein.anfragen[-1]
    assert _kopf(patch)["body"] == zeile.nutzlast["text"]
    assert forgejo.marke_lesen(zeile.nutzlast["text"]) == ("aufgabe", aufgabe.pk)


def test_gesperrte_verbindung_laesst_andere_verbindungen_senden(aufbau: Aufbau) -> None:
    anderes = fabrik.projekt(forgejo=forgejo_verbindung(), eingerichtet_am=aufbau.uhr.jetzt())
    Ratenstand.objects.create(
        verbindung=aufbau.projekt.forgejo,
        marken=5,
        zuletzt_am=aufbau.uhr.jetzt(),
        gesperrt_bis=aufbau.uhr.jetzt() + timedelta(minutes=10),
    )
    gesperrt = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    frei = aufbau.zeile(
        fabrik.aufgabe(projekt=anderes, issue_nr=1), "kommentar_anlegen", {"text": "y"}
    )
    aufbau.senden()
    gesperrt.refresh_from_db()
    frei.refresh_from_db()
    assert (gesperrt.zustand, gesperrt.versuche) == ("offen", 0)
    assert frei.zustand == "gesendet"


def test_hundert_ausfaelle_ohne_verlust(aufbau: Aufbau) -> None:
    """04 §11: Ein Ausfall über 100 Versuche verliert keinen Schritt, die Reihenfolge hält."""
    aufgabe = aufbau.aufgabe()
    zeilen = [
        aufbau.zeile(aufgabe, "issue_anlegen", ISSUE),
        aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "1"}),
        aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "2"}),
    ]
    ausfall = [True]
    aufbau.schein.regeln.insert(
        0, lambda r: httpx.Response(503, text="Ausfall") if ausfall[0] else None
    )
    for _ in range(100):
        aufbau.bis_faellig(zeilen[0])
        aufbau.senden()
    zeilen[0].refresh_from_db()
    assert (zeilen[0].zustand, zeilen[0].versuche) == ("offen", 100)
    assert Outbox.objects.filter(zustand="offen").count() == 3
    ausfall[0] = False
    aufbau.bis_faellig(zeilen[0])
    aufbau.senden()
    assert (
        list(Outbox.objects.order_by("folge").values_list("zustand", flat=True)) == ["gesendet"] * 3
    )
    posts = [p for p in aufbau.schein.pfade()[-4:] if p.startswith("POST")]
    assert posts[-2:] == [f"POST {repo_pfad(aufbau.projekt)}/issues/7/comments"] * 2


# --- Jobs (01 §4 Warteschlange `forgejo`) -----------------------------------------------------


def _abstand(cron: str) -> float:
    """Sekunden zwischen zwei Läufen eines Takts (sechstes Feld: Sekunden, wie bei croniter)."""
    it = croniter(cron, datetime(2026, 12, 12, tzinfo=UTC))
    erster: float = it.get_next(float)
    return float(it.get_next(float)) - erster


def test_jobs_registriert_mit_warteschlange_und_takt() -> None:
    assert tasks.outbox_senden.queue == "forgejo"
    assert tasks.abgleich.queue == "forgejo"
    # Ein Sender für die ganze Instanz (04 §6), streng nach `folge`.
    assert tasks.outbox_senden.lock == tasks.outbox_senden.queueing_lock == "forgejo-outbox"
    takte = {p.task.name: p.cron for p in tasks.app.periodic_registry.periodic_tasks.values()}
    assert _abstand(takte["forgejo.outbox_senden"]) == 30.0
    assert _abstand(takte["forgejo.abgleich_planen"]) == 10.0
