"""04 §9 Abgleich als Job gegen PostgreSQL (Marke db): `seit`, Fehlerzähler, Sperre nach 5 Fehlern,
Anwendung der Reaktionen der Tabelle in der Datenbank, Planer nach `SC_ABGLEICH_TAKT_S`.

Die Regeln der Tabelle selbst prüft `tests/kern/test_forgejo_abgleich_tabelle.py` an der reinen
Funktion. Hier: Lesen aus Forgejo, Stand aus der Datenbank, Schreiben der Reaktionen. Die Zeilen
1, 5 und 6 der Tabelle wirken im Betrieb erst ab W4 (A425); hier sind sie auf Dienstebene
abgedeckt."""

import json
import re
import ssl
from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any

import httpx
import pytest
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern import forgejo, kommentar
from schwabencode_kern.dienst import Abgelehnt, Akteur, SpiegelNichtBereit
from schwabencode_kern.kommentar import maschinenblock
from schwabencode_kern.zustand import Rolle
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.models import Notiz, Schrittlauf
from schwabencode_web.forgejo import dienste, tasks, uebergabe
from schwabencode_web.forgejo.models import Abgleichstand, Outbox, Ratenstand
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.forgejo_schein import seiten
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.web_forgejo import BOT, Aufbau, aufbau_mit_aufzeichnung, aufbauen, repo_pfad

pytestmark = pytest.mark.db

# Die echte Übergabestelle, gebunden vor der Aufzeichnung der Fixture `aufbau` (z02).
_ZUSTELLEN_ECHT = uebergabe.ereignis_an_kern


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


def _issue(nr: int, text: str = "", offen: bool = True, etiketten: tuple[str, ...] = ()) -> Any:
    return {
        "number": nr,
        "state": "open" if offen else "closed",
        "body": text,
        "labels": [{"name": n} for n in ("schwabencode", *etiketten)],
    }


def _kommentar(kid: int, nr: int, autor: str, text: str) -> Any:
    return {
        "id": kid,
        "issue_url": f"https://forgejo.example.org/werkstatt/r/issues/{nr}",
        "user": {"login": autor},
        "body": text,
    }


def _forgejo_liest(
    aufbau: Aufbau, issues: Sequence[Any] = (), kommentare: Sequence[Any] = ()
) -> None:
    pfad = repo_pfad(aufbau.projekt)
    aufbau.schein.regeln.insert(0, _regel("GET", f"{pfad}/issues", issues))
    aufbau.schein.regeln.insert(0, _regel("GET", f"{pfad}/issues/comments", kommentare))


def _regel(methode: str, pfad: str, eintraege: Sequence[Any]) -> Any:
    antwort = seiten(eintraege)

    def regel(r: httpx.Request) -> Any:
        if r.method == methode and r.url.path.removeprefix("/api/v1") == pfad:
            return antwort(r)
        return None

    return regel


def _since(aufbau: Aufbau) -> list[str]:
    return [r.url.params["since"] for r in aufbau.schein.anfragen if "since" in r.url.params]


# --- Ablauf, `seit`, Zähler ---------------------------------------------------------------------


def test_erster_lauf_liest_seit_eingerichtet_am_mit_zwei_anfragen(aufbau: Aufbau) -> None:
    beginn = aufbau.uhr.jetzt()
    assert aufbau.abgleich() == dienste.FERTIG
    eingerichtet = aufbau.projekt.eingerichtet_am
    assert eingerichtet is not None
    assert _since(aufbau) == [eingerichtet.strftime("%Y-%m-%dT%H:%M:%SZ")] * 2
    assert len(aufbau.schein.anfragen) == 2, "ein Projekt ohne Änderungen kostet zwei Anfragen"
    stand = Abgleichstand.objects.get(projekt=aufbau.projekt)
    assert (stand.zuletzt_am, stand.fehler_in_folge) == (beginn, 0)


def test_folgelauf_liest_seit_zuletzt_minus_120_s(aufbau: Aufbau) -> None:
    zuletzt = aufbau.uhr.jetzt() - timedelta(minutes=1)
    Abgleichstand.objects.create(projekt=aufbau.projekt, zuletzt_am=zuletzt, fehler_in_folge=2)
    aufbau.abgleich()
    erwartet = (zuletzt - timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert _since(aufbau) == [erwartet] * 2
    assert Abgleichstand.objects.get().fehler_in_folge == 0


@pytest.mark.parametrize("werte", [{"aktiv": False}, {"eingerichtet_am": None}])
def test_nur_eingerichtete_aktive_projekte(aufbau: Aufbau, werte: dict[str, Any]) -> None:
    for feld, wert in werte.items():
        setattr(aufbau.projekt, feld, wert)
    aufbau.projekt.save()
    assert aufbau.abgleich() == dienste.AUSGELASSEN
    assert aufbau.schein.anfragen == []


def test_prs_nur_fuer_aktive_und_pausierte_ohne_merge(aufbau: Aufbau) -> None:
    aufbau.aufgabe(issue_nr=1, pr_nr=31)
    aufbau.aufgabe(issue_nr=2, pr_nr=32, zustand="pausiert")
    aufbau.aufgabe(issue_nr=3, pr_nr=33, merge_commit="abc")
    aufbau.aufgabe(issue_nr=4, pr_nr=34, zustand="abgeschlossen")
    aufbau.abgleich()
    prs = sorted(p for p in aufbau.schein.pfade() if "/pulls/" in p)
    pfad = repo_pfad(aufbau.projekt)
    assert prs == [f"GET {pfad}/pulls/31", f"GET {pfad}/pulls/32"]


def test_fehler_zaehlen_und_sperren_nach_fuenf(aufbau: Aufbau) -> None:
    aufbau.schein.regeln.insert(0, lambda r: httpx.Response(500, text="kaputt"))
    for n in range(1, 5):
        assert aufbau.abgleich() == dienste.FEHLER
        stand = Abgleichstand.objects.get()
        assert (stand.fehler_in_folge, stand.gesperrt_bis) == (n, None)
        assert "500" in stand.letzter_fehler
        aufbau.uhr.vor(60)
    assert aufbau.abgleich() == dienste.FEHLER
    stand = Abgleichstand.objects.get()
    assert stand.gesperrt_bis == aufbau.uhr.jetzt() + timedelta(minutes=15)
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.projekt_admin)
    assert meldung.ereignis == "stoerung" and meldung.projekt_id == aufbau.projekt.pk
    vorher = len(aufbau.schein.anfragen)
    aufbau.uhr.vor(60)
    assert aufbau.abgleich() == dienste.GESPERRT
    assert len(aufbau.schein.anfragen) == vorher


def test_offener_schutzschalter_zaehlt_nicht_als_fehler(aufbau: Aufbau) -> None:
    Ratenstand.objects.create(
        verbindung=aufbau.projekt.forgejo,
        marken=5,
        zuletzt_am=aufbau.uhr.jetzt(),
        gesperrt_bis=aufbau.uhr.jetzt() + timedelta(minutes=10),
    )
    assert aufbau.abgleich() == dienste.SCHUTZSCHALTER
    stand = Abgleichstand.objects.get()
    assert (stand.fehler_in_folge, stand.zuletzt_am) == (0, None)
    assert aufbau.schein.anfragen == []


# --- Anwendung der Reaktionen (Tabelle 04 §9) ---------------------------------------------------


def test_marke_ordnet_issue_nr_zu_fuer_aufgabe_und_epic(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe()
    epic = fabrik.epic(projekt=aufbau.projekt)
    _forgejo_liest(
        aufbau,
        issues=[
            _issue(21, forgejo.marke_schreiben("aufgabe", aufgabe.pk, "haupt") + "\nText"),
            _issue(22, forgejo.marke_schreiben("epic", epic.pk) + "\nListe"),
        ],
    )
    aufbau.abgleich()
    aufgabe.refresh_from_db()
    epic.refresh_from_db()
    assert (aufgabe.issue_nr, epic.issue_nr) == (21, 22)


def test_kommentar_eines_menschen_wird_notiz_und_wird_aktualisiert(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _forgejo_liest(aufbau, kommentare=[_kommentar(801, 5, "erika", "Bitte auch X")])
    aufbau.abgleich()
    notiz = Notiz.objects.get(forgejo_kommentar_id=801)
    assert (notiz.aufgabe_id, notiz.quelle, notiz.autor_name) == (aufgabe.pk, "forgejo", "erika")
    aufbau.schein.regeln.clear()
    _forgejo_liest(aufbau, kommentare=[_kommentar(801, 5, "erika", "Bitte auch X und Y")])
    aufbau.uhr.vor(60)
    aufbau.abgleich()
    assert Notiz.objects.get(forgejo_kommentar_id=801).text == "Bitte auch X und Y"
    assert Notiz.objects.count() == 1


def test_aelterer_kommentar_ersetzt_gesetzte_kommentar_id(aufbau: Aufbau) -> None:
    """04 §6, Pflichtpunkt: Die Wiederholung hat einen zweiten Kommentar angelegt und
    `kommentar_id` auf ihn gesetzt. Der Abgleich setzt sie auf den älteren; der jüngere bleibt
    unverändert, es entsteht keine Korrektur an ihm."""
    aufgabe = aufbau.aufgabe(issue_nr=5)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=3)
    block = "Lauf 3\n" + maschinenblock({"lauf": 3, "schritt": "chat"})
    aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": block}, lauf=lauf)
    Outbox.objects.update(zustand="gesendet", antwort={"id": 902})
    Schrittlauf.objects.filter(pk=lauf.pk).update(kommentar_id=902)
    _forgejo_liest(
        aufbau,
        kommentare=[_kommentar(901, 5, BOT, block), _kommentar(902, 5, BOT, "geändert\n" + block)],
    )
    aufbau.abgleich()
    lauf.refresh_from_db()
    assert lauf.kommentar_id == 901
    assert Outbox.objects.count() == 1


def test_verlorene_antwort_ordnet_den_aelteren_kommentar_zu(aufbau: Aufbau) -> None:
    """04 §6: zwei Bot-Kommentare desselben Laufs; der ältere gilt, die offene Zeile wird danach
    ohne zweite Anfrage `gesendet`."""
    aufgabe = aufbau.aufgabe(issue_nr=5)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=3)
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "Lauf 3"}, lauf=lauf)
    block = "Lauf 3\n" + maschinenblock({"lauf": 3, "schritt": "chat"})
    _forgejo_liest(
        aufbau, kommentare=[_kommentar(902, 5, BOT, block), _kommentar(901, 5, BOT, block)]
    )
    aufbau.abgleich()
    lauf.refresh_from_db()
    assert lauf.kommentar_id == 901
    vorher = len(aufbau.schein.anfragen)
    aufbau.senden()
    zeile.refresh_from_db()
    assert zeile.zustand == "gesendet" and len(aufbau.schein.anfragen) == vorher


def test_ereignisse_gehen_an_die_uebergabe(aufbau: Aufbau) -> None:
    aktiv = aufbau.aufgabe(issue_nr=5)
    gemergt = aufbau.aufgabe(issue_nr=6, pr_nr=40)
    _forgejo_liest(aufbau, issues=[_issue(5, "x", offen=False)])
    pfad = repo_pfad(aufbau.projekt)
    aufbau.schein.wenn(
        "GET",
        f"{pfad}/pulls/40",
        lambda r: httpx.Response(
            200,
            json={
                "number": 40,
                "state": "closed",
                "merged": True,
                "merge_commit_sha": "f00d",
                "head": {"sha": "beef"},
            },
        ),
    )
    aufbau.abgleich()
    assert [(e.aufgabe_id, e.ereignis, dict(e.daten)) for e in aufbau.ereignisse] == [
        (aktiv.pk, "issue_geschlossen", {}),
        (gemergt.pk, "pr_gemergt", {"merge_commit_sha": "f00d", "kopf": "beef", "pr_nr": 40}),
    ]


def test_beendete_aufgabe_wieder_geoeffnet_hinweis_nur_einmal(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5, zustand="abgeschlossen")
    _forgejo_liest(aufbau, issues=[_issue(5, "x")])
    aufbau.abgleich()
    aufbau.uhr.vor(60)
    aufbau.abgleich()
    zeile = Outbox.objects.get()
    assert (zeile.aktion, zeile.schluessel) == (
        "kommentar_anlegen",
        f"a{aufgabe.pk}:0:kommentar_anlegen:1",
    )
    assert forgejo.HINWEIS_BEENDET in zeile.nutzlast["text"]
    notiz = Notiz.objects.get()
    assert (notiz.quelle, notiz.text) == ("anwendung", forgejo.NOTIZ_BEENDET_OFFEN)


def _gesendet(
    aufbau: Aufbau, aufgabe: Any, aktion: str, nutzlast: dict[str, Any], **kw: Any
) -> Outbox:
    zeile = aufbau.zeile(aufgabe, aktion, nutzlast, **kw)
    Outbox.objects.filter(pk=zeile.pk).update(zustand="gesendet")
    return zeile


def test_z01_etiketten_zurueckgesetzt_ohne_doppelte_zeile(aufbau: Aufbau) -> None:
    """Zeile 1: Soll aus der jüngsten gesendeten `etiketten_setzen`; fremde Etiketten bleiben; ein
    zweiter Lauf, solange die Korrektur unterwegs ist, legt nichts Neues an."""
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _gesendet(aufbau, aufgabe, "etiketten_setzen", {"etiketten": ["schwabencode", "schritt/chat"]})
    _forgejo_liest(aufbau, issues=[_issue(5, "x", etiketten=("pausiert", "eigenes"))])
    aufbau.abgleich()
    aufbau.uhr.vor(60)
    aufbau.abgleich()
    neu = Outbox.objects.filter(zustand="offen").order_by("folge")
    assert [(z.aktion, z.schluessel) for z in neu] == [
        ("etiketten_setzen", f"a{aufgabe.pk}:0:etiketten_setzen:2"),
        ("kommentar_anlegen", f"a{aufgabe.pk}:0:kommentar_anlegen:1"),
    ]
    assert neu[0].nutzlast["etiketten"] == ["eigenes", "schritt/chat", "schwabencode"]
    assert neu[0].nutzlast["abgleich"] == "etiketten"


def test_z01_etiketten_hinweis_hoechstens_einmal_je_stunde(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _gesendet(aufbau, aufgabe, "etiketten_setzen", {"etiketten": ["schwabencode"]})
    _forgejo_liest(aufbau, issues=[_issue(5, "x", etiketten=("pausiert",))])
    aufbau.abgleich()
    Outbox.objects.update(zustand="gesendet")
    Outbox.objects.filter(aktion="etiketten_setzen", nutzlast__abgleich="etiketten").update(
        nutzlast={"etiketten": ["schwabencode"]}
    )
    aufbau.uhr.vor(30 * 60)
    aufbau.abgleich()
    hinweise = Outbox.objects.filter(nutzlast__abgleich="etiketten-hinweis")
    assert hinweise.count() == 1
    assert Outbox.objects.filter(zustand="offen", aktion="etiketten_setzen").count() == 1
    Outbox.objects.update(zustand="gesendet")
    aufbau.uhr.vor(31 * 60)
    aufbau.abgleich()
    assert hinweise.count() == 2


def test_z05_kommentar_eines_laufs_wird_zurueckgesetzt(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=2, kommentar_id=700)
    _gesendet(aufbau, aufgabe, "kommentar_anlegen", {"text": "Soll"}, lauf=lauf)
    _forgejo_liest(aufbau, kommentare=[_kommentar(700, 5, BOT, "von Hand geändert")])
    aufbau.abgleich()
    zeile = Outbox.objects.get(zustand="offen")
    assert (zeile.aktion, zeile.schluessel, zeile.lauf_id) == (
        "kommentar_aendern",
        f"a{aufgabe.pk}:2:kommentar_aendern:1",
        lauf.pk,
    )
    assert zeile.nutzlast["text"] == "Soll"
    aufbau.senden()
    patch = aufbau.schein.anfragen[-1]
    assert (patch.method, patch.url.path.endswith("/issues/comments/700")) == ("PATCH", True)


def test_z06_beschreibung_wird_wiederhergestellt(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    marke = forgejo.marke_schreiben("aufgabe", aufgabe.pk, "haupt")
    soll = f"{marke}\n## Ausgangslage\nText"
    _gesendet(aufbau, aufgabe, "issue_anlegen", {"titel": "T", "text": soll, "etiketten": []})
    _forgejo_liest(aufbau, issues=[_issue(5, "Erste Zeile von Hand\n## Ausgangslage\nText")])
    aufbau.abgleich()
    zeile = Outbox.objects.get(zustand="offen")
    assert zeile.aktion == "issue_aendern"
    assert zeile.nutzlast["text"].startswith(marke + "\n")


def test_z06_offene_beschreibung_wird_nicht_verglichen(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _gesendet(aufbau, aufgabe, "issue_anlegen", {"titel": "T", "text": "Soll", "etiketten": []})
    aufbau.zeile(aufgabe, "issue_aendern", {"text": "neues Soll"})
    _forgejo_liest(aufbau, issues=[_issue(5, "ganz anders")])
    aufbau.abgleich()
    assert Outbox.objects.filter(aktion="issue_aendern").count() == 1


def test_z01_veraltetes_soll_wird_nicht_angehaengt(
    aufbau: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kommt zwischen Lesen des Solls und Schreiben eine neue Zeile (z. B. pausieren), entfällt die
    Korrektur mit dem alten Soll; der nächste Lauf vergleicht neu (A430)."""
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _gesendet(aufbau, aufgabe, "etiketten_setzen", {"etiketten": ["schwabencode"]})
    _forgejo_liest(aufbau, issues=[_issue(5, "x", etiketten=("pausiert",))])
    echt = forgejo.abgleich_reaktionen

    def dazwischen(eingabe: forgejo.AbgleichEingabe) -> list[forgejo.Reaktion]:
        aufbau.zeile(aufgabe, "etiketten_setzen", {"etiketten": ["schwabencode", "pausiert"]})
        return echt(eingabe)

    monkeypatch.setattr(forgejo, "abgleich_reaktionen", dazwischen)
    assert aufbau.abgleich() == dienste.FERTIG
    assert Outbox.objects.filter(nutzlast__has_key="abgleich").count() == 0


def test_geloeschter_pr_haelt_den_abgleich_nicht_an(aufbau: Aufbau) -> None:
    aufbau.aufgabe(issue_nr=1, pr_nr=31)
    neu = aufbau.aufgabe()
    _forgejo_liest(aufbau, issues=[_issue(9, forgejo.marke_schreiben("aufgabe", neu.pk, "haupt"))])
    aufbau.schein.wenn(
        "GET", f"{repo_pfad(aufbau.projekt)}/pulls/31", lambda r: httpx.Response(404)
    )
    assert aufbau.abgleich() == dienste.FERTIG
    neu.refresh_from_db()
    assert neu.issue_nr == 9
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.projekt_admin)
    assert "PR #31" in meldung.text
    aufbau.uhr.vor(60)
    aufbau.abgleich()
    assert Benachrichtigung.objects.filter(nutzer=aufbau.projekt_admin).count() == 1


def test_zweiter_job_im_selben_takt_fragt_nicht(aufbau: Aufbau) -> None:
    assert aufbau.abgleich() == dienste.FERTIG
    vorher = len(aufbau.schein.anfragen)
    aufbau.uhr.vor(5)
    assert aufbau.abgleich() == dienste.AUSGELASSEN
    assert len(aufbau.schein.anfragen) == vorher


def test_unerwarteter_fehler_zaehlt_als_fehler(aufbau: Aufbau) -> None:
    aufbau.schein.antworten.append(ssl.SSLError("Zertifikat nicht ladbar"))
    assert aufbau.abgleich() == dienste.FEHLER
    stand = Abgleichstand.objects.get()
    assert stand.fehler_in_folge == 1 and "SSLError" in stand.letzter_fehler


def test_konfigurationsfehler_zaehlt_im_abgleich_und_im_schutzschalter(aufbau: Aufbau) -> None:
    """Ein ungültiges Serverzertifikat zählt im Abgleich und als Ablehnung (04 §7, A1694)."""
    mitte = RuntimeError("httpcore")  # wie httpx/httpcore: cause, dann context
    mitte.__context__ = ssl.SSLCertVerificationError(1, "certificate verify failed")
    fehler = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")
    fehler.__cause__ = mitte
    aufbau.schein.antworten.append(fehler)
    assert aufbau.abgleich() == dienste.FEHLER
    stand = Abgleichstand.objects.get()
    assert stand.fehler_in_folge == 1 and stand.letzter_fehler.startswith("Konfigurationsfehler")
    assert list(
        Ratenstand.objects.filter(ablehnungen_in_folge__gt=0).values_list(
            "ablehnungen_in_folge", flat=True
        )
    ) == [1]


def test_letzter_fehler_wird_vor_dem_kuerzen_geschwaerzt(aufbau: Aufbau) -> None:
    """Das Passwort einer Adresse reicht über die Grenze von 2000 Zeichen (K9, A760)."""
    passwort = "geheim" + "99xyz"
    adresse = "postgres:" + "//" + "konto" + ":" + passwort + "@" + "db/werk"
    schnitt = adresse.index(passwort) + len("gehei")  # so viel Adresse bliebe vor dem Schnitt
    vorlauf = "x " * ((2000 - len("RuntimeError: ") - schnitt) // 2)
    aufbau.schein.antworten.append(RuntimeError(vorlauf + adresse))
    assert aufbau.abgleich() == dienste.FEHLER
    stand = Abgleichstand.objects.get()
    assert len(stand.letzter_fehler) <= 2000 and "gehei" not in stand.letzter_fehler
    assert "[geschwärzt]" in stand.letzter_fehler


# --- Planer (SC_ABGLEICH_TAKT_S) ----------------------------------------------------------------


def test_abgleich_faellig_nach_takt_und_nach_fehler() -> None:
    jetzt = dienste.SystemUhr().jetzt()
    stand = Abgleichstand(zuletzt_am=jetzt - timedelta(seconds=59))
    assert dienste.abgleich_faellig(None, jetzt, 60)
    assert not dienste.abgleich_faellig(stand, jetzt, 60)
    stand.zuletzt_am = jetzt - timedelta(seconds=60)
    assert dienste.abgleich_faellig(stand, jetzt, 60)
    gesperrt = Abgleichstand(gesperrt_bis=jetzt + timedelta(seconds=1))
    assert not dienste.abgleich_faellig(gesperrt, jetzt, 60)
    fehler = Abgleichstand(fehler_in_folge=1, geaendert_am=jetzt - timedelta(seconds=10))
    assert not dienste.abgleich_faellig(fehler, jetzt, 60), "nach einem Fehler erst nach dem Takt"


def test_planer_reiht_je_projekt_einmal_ein(aufbau: Aufbau) -> None:
    ruhend = fabrik.projekt(eingerichtet_am=None)
    tasks.abgleich_planen()
    tasks.abgleich_planen()
    jobs = ProcrastinateJob.objects.filter(task_name="forgejo.abgleich")
    assert [j.args for j in jobs] == [{"projekt_id": aufbau.projekt.pk}]
    assert jobs.get().queueing_lock == f"forgejo-abgleich-{aufbau.projekt.pk}"
    # Je Projekt läuft höchstens ein Abgleich: nur er schreibt `offene_ereignisse` (A451).
    assert jobs.get().lock == f"forgejo-abgleich-{aufbau.projekt.pk}"
    assert ruhend.pk != aufbau.projekt.pk


# --- Kein Ereignis geht verloren (W4d, A451–A453) ------------------------------------------------
# Mit der echten Übergabestelle statt der Aufzeichnung. Der Schein beachtet `since` nicht: Jede
# Runde setzt ihre Leseregeln vorn ein.


@pytest.fixture
def echt(db: None) -> Aufbau:
    return aufbauen([])


def _offen(aufbau: Aufbau) -> list[tuple[int, str, int]]:
    stand = Abgleichstand.objects.get(projekt=aufbau.projekt)
    return [(e["aufgabe_id"], e["ereignis"], e["versuche"]) for e in stand.offene_ereignisse]


def _naechste_runde(aufbau: Aufbau, issues: Sequence[Any] = ()) -> None:
    _forgejo_liest(aufbau, issues=issues)
    aufbau.uhr.vor(60)
    assert aufbau.abgleich() == dienste.FERTIG


class _Dienst:
    """Ersetzt den Dienst des Kerns: zählt die Aufrufe und wirft `fehler`."""

    def __init__(self, fehler: Exception) -> None:
        self.fehler = fehler
        self.aufrufe: list[tuple[str, int]] = []

    def issue_geschlossen(self, aufgabe_id: int) -> None:
        self.aufrufe.append(("issue_geschlossen", aufgabe_id))
        raise self.fehler

    def pr_gemergt(self, aufgabe_id: int, sha: str, pr_nr: int | None, *, kopf: str) -> None:
        self.aufrufe.append(("pr_gemergt", aufgabe_id))
        raise self.fehler


def _dienst_wirft(monkeypatch: pytest.MonkeyPatch, fehler: Exception) -> _Dienst:
    d = _Dienst(fehler)
    monkeypatch.setattr(speicher, "dienst_fuer", lambda projekt: d)
    return d


def _stoerungen(aufbau: Aufbau, ereignis: str) -> list[Benachrichtigung]:
    return list(
        Benachrichtigung.objects.filter(
            ereignis="stoerung", erledigt_am__isnull=True, text__contains=ereignis
        ).order_by("nutzer_id")
    )


def test_w4d_erstes_zustellen_wirft_zweites_gelingt_wirkung_genau_einmal(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=5)
    echter = speicher.dienst_fuer
    wuerfe = [RuntimeError("Datenbank kurz weg")]

    def dienst(projekt: Any) -> Any:
        if wuerfe:
            raise wuerfe.pop()
        return echter(projekt)

    monkeypatch.setattr(speicher, "dienst_fuer", dienst)
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    assert echt.abgleich() == dienste.FERTIG
    a.refresh_from_db()
    assert a.zustand == "aktiv"
    assert _offen(echt) == [(a.pk, "issue_geschlossen", 1)]
    stand = Abgleichstand.objects.get()
    assert "RuntimeError" in stand.offene_ereignisse[0]["letzter_fehler"]
    for _ in range(
        2
    ):  # die nächste Runde liest das Issue nicht mehr; die übernächste ändert nichts
        _naechste_runde(echt)
        a.refresh_from_db()
        assert (a.zustand, a.pause_grund) == ("pausiert", "issue_geschlossen")
        assert Outbox.objects.filter(aufgabe=a, nutzlast__hinweis="pausiert").count() == 1
        assert _offen(echt) == []


def test_w4d_abgelehnt_wird_nicht_wiederholt(echt: Aufbau, monkeypatch: pytest.MonkeyPatch) -> None:
    a = echt.aufgabe(issue_nr=5)
    d = _dienst_wirft(monkeypatch, Abgelehnt("Die Aufgabe ist nicht aktiv"))
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    assert echt.abgleich() == dienste.FERTIG
    assert _offen(echt) == []
    _naechste_runde(echt)
    assert d.aufrufe == [("issue_geschlossen", a.pk)]


def test_w4d_stoerung_ab_dem_dritten_fehlschlag(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=5)
    d = _dienst_wirft(monkeypatch, RuntimeError("Kern kaputt"))
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    assert echt.abgleich() == dienste.FERTIG
    _naechste_runde(echt)
    assert _offen(echt) == [(a.pk, "issue_geschlossen", 2)]
    assert _stoerungen(echt, "issue_geschlossen") == []
    _naechste_runde(echt)
    meldungen = _stoerungen(echt, "issue_geschlossen")
    assert [m.nutzer_id for m in meldungen] == [echt.projekt_admin.pk]
    assert f"Aufgabe #{a.pk}" in meldungen[0].text and "RuntimeError" in meldungen[0].text
    assert meldungen[0].projekt_id == echt.projekt.pk
    _naechste_runde(echt)
    assert len(_stoerungen(echt, "issue_geschlossen")) == 1
    assert _offen(echt) == [(a.pk, "issue_geschlossen", 4)]
    assert len(d.aufrufe) == 4


def test_w4d_frische_beobachtung_ueberholt_gespeichertes_ereignis(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=5)
    d = _dienst_wirft(monkeypatch, RuntimeError("Kern kaputt"))
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    assert echt.abgleich() == dienste.FERTIG
    _naechste_runde(echt, issues=[_issue(5, offen=True)])  # wieder geöffnet, bevor es wirkte
    assert _offen(echt) == []
    assert len(d.aufrufe) == 1
    a.refresh_from_db()
    assert a.zustand == "aktiv"


def test_w4d_wieder_gelesenes_ereignis_behaelt_den_zaehler(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PRs werden jede Runde gelesen, ein Issue wegen der Überlappung von 120 s auch: Das frische
    Ereignis übernimmt den Zähler des gespeicherten, und es wird je Runde einmal zugestellt."""
    a = echt.aufgabe(issue_nr=6, pr_nr=40)
    d = _dienst_wirft(monkeypatch, RuntimeError("Kern kaputt"))
    gemergt = {
        "number": 40,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": "f00d",
        "head": {"sha": "beef"},
    }
    echt.schein.wenn(
        "GET", f"{repo_pfad(echt.projekt)}/pulls/40", lambda r: httpx.Response(200, json=gemergt)
    )
    assert echt.abgleich() == dienste.FERTIG
    for n in (2, 3):
        _naechste_runde(echt)
        assert _offen(echt) == [(a.pk, "pr_gemergt", n)]
    assert d.aufrufe == [("pr_gemergt", a.pk)] * 3
    assert len(_stoerungen(echt, "pr_gemergt")) == 1
    eintrag = Abgleichstand.objects.get().offene_ereignisse[0]
    assert eintrag["daten"] == {"merge_commit_sha": "f00d", "kopf": "beef", "pr_nr": 40}


def test_w4d_ereignis_steht_vor_der_zustellung_fest(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outbox-Muster: Die Liste steht mit `zuletzt_am` fest, bevor zugestellt wird. Stürzt der
    Worker beim Zustellen ab, stellt der nächste Lauf genau einmal erneut zu."""
    a = echt.aufgabe(issue_nr=5)
    gesehen: list[list[tuple[int, str, int]]] = []

    class Absturz(BaseException):
        pass

    def zustellen(ereignis: forgejo.EreignisReaktion) -> None:
        gesehen.append(_offen(echt))
        if len(gesehen) == 1:
            raise Absturz

    monkeypatch.setattr(uebergabe, "ereignis_an_kern", zustellen)
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    with pytest.raises(Absturz):
        echt.abgleich()
    assert _offen(echt) == [(a.pk, "issue_geschlossen", 0)]
    _naechste_runde(echt)
    assert gesehen == [[(a.pk, "issue_geschlossen", 0)]] * 2
    assert _offen(echt) == []


def _aufzeichnen(monkeypatch: pytest.MonkeyPatch) -> list[forgejo.EreignisReaktion]:
    zugestellt: list[forgejo.EreignisReaktion] = []
    monkeypatch.setattr(uebergabe, "ereignis_an_kern", zugestellt.append)
    return zugestellt


def _gespeichert(aufbau: Aufbau, aufgabe_id: int, ereignis: str, daten: dict[str, Any]) -> None:
    eintrag = {
        "aufgabe_id": aufgabe_id,
        "ereignis": ereignis,
        "daten": daten,
        "versuche": 1,
        "letzter_fehler": "RuntimeError: x",
    }
    Abgleichstand.objects.create(projekt=aufbau.projekt, offene_ereignisse=[eintrag])


def test_w4d_kein_zustellen_wenn_der_abgleich_scheitert(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=5)
    _gespeichert(echt, a.pk, "issue_geschlossen", {})
    zugestellt = _aufzeichnen(monkeypatch)
    echt.schein.regeln.insert(0, lambda r: httpx.Response(500, text="kaputt"))
    assert echt.abgleich() == dienste.FEHLER
    assert zugestellt == []
    assert _offen(echt) == [(a.pk, "issue_geschlossen", 1)]


def test_w4d_pr_ereignis_wartet_wenn_der_pr_nicht_lesbar_ist(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=1, pr_nr=31)
    _gespeichert(echt, a.pk, "pr_kopf_geaendert", {"kopf": "beef"})
    zugestellt = _aufzeichnen(monkeypatch)
    pfad = f"{repo_pfad(echt.projekt)}/pulls/31"
    echt.schein.wenn("GET", pfad, lambda r: httpx.Response(404))
    assert echt.abgleich() == dienste.FERTIG
    assert zugestellt == []
    assert _offen(echt) == [(a.pk, "pr_kopf_geaendert", 1)]


def test_w4d_frisch_gelesener_pr_ueberholt_gespeichertes_ereignis(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = echt.aufgabe(issue_nr=1, pr_nr=31, schritt="pull-request", kopf_commit="beef")
    # A1005: überholt nur durch das Lesen desselben PR; ohne Nummer gälte es nie als überholt.
    _gespeichert(echt, a.pk, "pr_kopf_geaendert", {"kopf": "beef", "pr_nr": 31})
    zugestellt = _aufzeichnen(monkeypatch)
    offen = {"number": 31, "state": "open", "merged": False, "head": {"sha": "beef"}}
    pfad = f"{repo_pfad(echt.projekt)}/pulls/31"
    echt.schein.wenn("GET", pfad, lambda r: httpx.Response(200, json=offen))
    assert echt.abgleich() == dienste.FERTIG
    assert zugestellt == []
    assert _offen(echt) == []


# --- Tabelle 04 §9 Zeile für Zeile (Bauauftrag §4 Punkt 3, werkzeuge/belege.py) -----------------
# Je Zeile der Spezifikation ein Fall `zNN-…`: Beobachtung im Schein-Forgejo herstellen, einen Lauf
# `abgleich` machen, die Reaktion aus der Spalte „Reaktion“ zusichern. Texte in „…“ kommen wörtlich
# aus der Tabelle; geprüft wird der Text, den der Versand an Forgejo schickt.

DATEI = "04-forgejo.md"
UEBERSCHRIFT = "## 9. Abgleich"


def _zitate(zeile: Zeile) -> list[str]:
    """Die Texte in „…“ der Spalte „Reaktion“."""
    return re.findall(r"„(.+?)“", zeile.zellen[1])


def _an_forgejo(zeile: Outbox) -> str:
    """Der Text aus der Aufbereitung dieser Zeile, ohne die Zeilenmarke, die der Versand von
    `kommentar_anlegen` voranstellt (A1001)."""
    return str(dienste.nutzlast_aufbereiten(zeile)["text"])


def _pr_liest(aufbau: Aufbau, nr: int, **felder: Any) -> None:
    daten = {"number": nr, "state": "open", "merged": False, "head": {"sha": "beef"}, **felder}
    pfad = f"{repo_pfad(aufbau.projekt)}/pulls/{nr}"
    aufbau.schein.wenn("GET", pfad, lambda r: httpx.Response(200, json=daten))


def _ereignisse(aufbau: Aufbau) -> list[tuple[int, str, dict[str, Any]]]:
    return [(e.aufgabe_id, e.ereignis, dict(e.daten)) for e in aufbau.ereignisse]


def _z01_etiketten(aufbau: Aufbau, zeile: Zeile) -> None:
    (hinweis,) = _zitate(zeile)
    aufgabe = aufbau.aufgabe(issue_nr=5)
    _gesendet(aufbau, aufgabe, "etiketten_setzen", {"etiketten": ["schwabencode", "schritt/chat"]})
    _forgejo_liest(aufbau, issues=[_issue(5, "x", etiketten=("pausiert", "eigenes"))])
    aufbau.abgleich()
    neu = list(Outbox.objects.filter(zustand="offen").order_by("folge"))
    assert [(z.aktion, z.nutzlast["abgleich"]) for z in neu] == [
        ("etiketten_setzen", "etiketten"),
        ("kommentar_anlegen", "etiketten-hinweis"),
    ]
    assert neu[0].nutzlast["etiketten"] == ["eigenes", "schritt/chat", "schwabencode"]
    text = _an_forgejo(neu[1])
    assert text.startswith(hinweis + "\n\n") and "@" not in text
    # Höchstens ein Hinweis je Issue und Stunde: nach 30 Minuten wieder von Hand geändert.
    hinweise = Outbox.objects.filter(nutzlast__abgleich="etiketten-hinweis")
    korrekturen = Outbox.objects.filter(nutzlast__abgleich="etiketten")
    Outbox.objects.update(zustand="gesendet")
    aufbau.uhr.vor(30 * 60)
    aufbau.abgleich()
    assert (korrekturen.count(), hinweise.count()) == (2, 1)
    Outbox.objects.update(zustand="gesendet")
    aufbau.uhr.vor(31 * 60)
    aufbau.abgleich()
    assert (korrekturen.count(), hinweise.count()) == (3, 2)


def _z02_issue_geschlossen(aufbau: Aufbau, zeile: Zeile) -> None:
    """Der Abgleich meldet das Ereignis; zugestellt wird es hier über die echte Übergabestelle
    (`aufbau` zeichnet sie sonst nur auf), damit Pause, Hinweis und Fortsetzen wirken."""
    (hinweis,) = _zitate(zeile)
    aufgabe = aufbau.aufgabe(issue_nr=5, schritt="triage")
    _forgejo_liest(aufbau, issues=[_issue(5, "x", offen=False)])
    aufbau.abgleich()
    assert _ereignisse(aufbau) == [(aufgabe.pk, "issue_geschlossen", {})]
    assert _ZUSTELLEN_ECHT(aufbau.ereignisse[0]) is None
    aufgabe.refresh_from_db()
    assert (aufgabe.zustand, aufgabe.pause_grund) == ("pausiert", "issue_geschlossen")
    (pause,) = Outbox.objects.filter(aufgabe=aufgabe, nutzlast__hinweis="pausiert")
    text = _an_forgejo(pause)
    assert text.startswith(hinweis + "\n\n"), text
    block = kommentar.lesen(text)
    assert block is not None, text
    assert block.daten["hinweis"] == "pausiert"
    assert block.daten["stand"]["pause_grund"] == "issue_geschlossen"
    # Eine Pause aus anderem Grund behält den allgemeinen Hinweis mit Kopf und Grund.
    andere = aufbau.aufgabe(issue_nr=6, schritt="triage")
    speicher.dienst_fuer(aufbau.projekt).pausieren(Akteur(Rolle.LEITUNG), andere.pk, "anna")
    (eigene,) = Outbox.objects.filter(aufgabe=andere, nutzlast__hinweis="pausiert")
    assert hinweis not in _an_forgejo(eigene)
    assert _an_forgejo(eigene).startswith("### Aufgabe pausiert\n\n")
    # `fortsetzen` erzeugt Outbox `issue_oeffnen`.
    speicher.dienst_fuer(aufbau.projekt).fortsetzen(Akteur(Rolle.LEITUNG), aufgabe.pk, "anna")
    oeffnen = Outbox.objects.filter(aufgabe=aufgabe, aktion="issue_oeffnen")
    assert oeffnen.count() == 1


def _z03_beendet_wieder_offen(aufbau: Aufbau, zeile: Zeile) -> None:
    (hinweis,) = _zitate(zeile)
    beendet = [
        aufbau.aufgabe(issue_nr=5, zustand="abgeschlossen"),
        aufbau.aufgabe(issue_nr=6, zustand="abgebrochen"),
    ]
    _forgejo_liest(aufbau, issues=[_issue(5, "x"), _issue(6, "x")])
    aufbau.abgleich()
    for aufgabe in beendet:
        outbox = list(Outbox.objects.filter(aufgabe=aufgabe))
        assert [z.aktion for z in outbox] == ["kommentar_anlegen"]
        assert _an_forgejo(outbox[0]).startswith(hinweis + "\n\n")
        notiz = Notiz.objects.get(aufgabe=aufgabe)
        assert (notiz.quelle, notiz.text) == ("anwendung", forgejo.NOTIZ_BEENDET_OFFEN)
    assert aufbau.ereignisse == []
    vorher = len(aufbau.schein.anfragen)
    aufbau.senden()
    gesendet = aufbau.schein.anfragen[vorher:]
    pfad = repo_pfad(aufbau.projekt)
    assert [(r.method, r.url.path.removeprefix("/api/v1")) for r in gesendet] == [
        ("POST", f"{pfad}/issues/5/comments"),
        ("POST", f"{pfad}/issues/6/comments"),
    ], "das Issue bleibt offen: keine Anfrage ändert seinen Zustand"
    # A1001: Die erste Zeile ist die Marke der Outbox-Zeile, danach folgt der Hinweis.
    koerper = [str(json.loads(r.content)["body"]).split("\n", 1) for r in gesendet]
    assert all(forgejo.zeilenmarke_lesen(k[0]) is not None for k in koerper)
    assert all(k[1].startswith(hinweis) for k in koerper)


def _z04_kommentar_eines_menschen(aufbau: Aufbau, zeile: Zeile) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    kette = (aufgabe.schritt, aufgabe.zustand, aufgabe.version)
    # Bedingung der Zeile: nur ein Mensch (nicht `bot_name`) an einem geführten Issue (5, nicht 99).
    _forgejo_liest(
        aufbau,
        kommentare=[
            _kommentar(801, 5, "erika", "Bitte auch X"),
            _kommentar(802, 5, BOT, "vom Bot"),
            _kommentar(803, 99, "erika", "an fremdem Issue"),
        ],
    )
    aufbau.abgleich()
    assert Notiz.objects.count() == 1
    notiz = Notiz.objects.get(forgejo_kommentar_id=801)
    assert (notiz.aufgabe_id, notiz.quelle, notiz.autor_name, notiz.text) == (
        aufgabe.pk,
        "forgejo",
        "erika",
        "Bitte auch X",
    )
    aufbau.schein.regeln.clear()
    _forgejo_liest(aufbau, kommentare=[_kommentar(801, 5, "erika", "Bitte auch X und Y")])
    aufbau.uhr.vor(60)
    aufbau.abgleich()
    assert list(Notiz.objects.values_list("forgejo_kommentar_id", "text")) == [
        (801, "Bitte auch X und Y")
    ]
    aufgabe.refresh_from_db()
    assert (aufgabe.schritt, aufgabe.zustand, aufgabe.version) == kette
    assert (Outbox.objects.count(), Schrittlauf.objects.count(), aufbau.ereignisse) == (0, 0, [])


def _z05_laufkommentar_geaendert(aufbau: Aufbau, zeile: Zeile) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    lauf = fabrik.lauf(aufgabe=aufgabe, nummer=2, kommentar_id=700)
    _gesendet(aufbau, aufgabe, "kommentar_anlegen", {"text": "Erster Text"}, lauf=lauf)
    _gesendet(aufbau, aufgabe, "kommentar_aendern", {"text": "Soll"}, lauf=lauf)
    hinweis = _gesendet(aufbau, aufgabe, "kommentar_anlegen", {"text": "H", "hinweis": "pausiert"})
    Outbox.objects.filter(pk=hinweis.pk).update(antwort={"id": 701})
    _forgejo_liest(
        aufbau,
        kommentare=[
            _kommentar(700, 5, BOT, "von Hand geändert"),
            _kommentar(701, 5, BOT, "Hinweis von Hand geändert"),
        ],
    )
    aufbau.abgleich()
    korrektur = Outbox.objects.get(zustand="offen")
    assert (korrektur.aktion, korrektur.lauf_id, korrektur.nutzlast["text"]) == (
        "kommentar_aendern",
        lauf.pk,
        "Soll",
    ), "Soll ist die letzte gesendete Zeile des Laufs; der Hinweis wird nicht verglichen"
    aufbau.senden()
    patch = aufbau.schein.anfragen[-1]
    assert (patch.method, patch.url.path.endswith("/issues/comments/700")) == ("PATCH", True)
    assert json.loads(patch.content)["body"] == "Soll"


def _z06_beschreibung(aufbau: Aufbau, zeile: Zeile) -> None:
    plan_soll = f"{forgejo.PLAN_ANFANG}\nPlan A\n{forgejo.PLAN_ENDE}"
    plan_hand = f"{forgejo.PLAN_ANFANG}\nPlan von Hand\n{forgejo.PLAN_ENDE}"
    a, b = aufbau.aufgabe(issue_nr=5), aufbau.aufgabe(issue_nr=6)
    marke_a = forgejo.marke_schreiben("aufgabe", a.pk, "haupt")
    marke_b = forgejo.marke_schreiben("aufgabe", b.pk, "haupt")
    for aufgabe, marke in ((a, marke_a), (b, marke_b)):
        soll = f"{marke}\n## Ausgangslage\nText\n{plan_soll}"
        _gesendet(aufbau, aufgabe, "issue_anlegen", {"titel": "T", "text": soll, "etiketten": []})
    rumpf = "## Ausgangslage\nText von Hand ergänzt\n"
    _forgejo_liest(
        aufbau,
        issues=[
            _issue(5, f"{marke_a}\n{rumpf}{plan_hand}\nNachsatz"),  # Plan-Bereich weicht ab
            _issue(6, f"Erste Zeile von Hand\n{rumpf}{plan_soll}"),  # erste Zeile weicht ab
        ],
    )
    aufbau.abgleich()
    erwartet = {
        a.pk: f"{marke_a}\n{rumpf}{plan_soll}\nNachsatz",
        b.pk: f"{marke_b}\nErste Zeile von Hand\n{rumpf}{plan_soll}",
    }
    offen = Outbox.objects.filter(zustand="offen").order_by("aufgabe_id")
    assert [(z.aufgabe_id, z.aktion, z.nutzlast["text"]) for z in offen] == [
        (pk, "issue_aendern", text) for pk, text in sorted(erwartet.items())
    ]


def _z07_pr_gemergt(aufbau: Aufbau, zeile: Zeile) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=6, pr_nr=40)
    _pr_liest(aufbau, 40, state="closed", merged=True, merge_commit_sha="f00d")
    aufbau.abgleich()
    assert _ereignisse(aufbau) == [
        (aufgabe.pk, "pr_gemergt", {"merge_commit_sha": "f00d", "kopf": "beef", "pr_nr": 40})
    ]


def _z08_pr_geschlossen(aufbau: Aufbau, zeile: Zeile) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=6, pr_nr=40)
    _pr_liest(aufbau, 40, state="closed", merged=False)
    aufbau.abgleich()
    assert _ereignisse(aufbau) == [(aufgabe.pk, "pr_geschlossen", {"pr_nr": 40})]


def _z09_pr_kopf(aufbau: Aufbau, zeile: Zeile) -> None:
    im_pr = aufbau.aufgabe(issue_nr=6, pr_nr=40, schritt="pull-request", kopf_commit="beef")
    aufbau.aufgabe(issue_nr=7, pr_nr=41, kopf_commit="beef")  # anderer Schritt: kein Ereignis
    _pr_liest(aufbau, 40, head={"sha": "cafe"})
    _pr_liest(aufbau, 41, head={"sha": "cafe"})
    aufbau.abgleich()
    assert _ereignisse(aufbau) == [(im_pr.pk, "pr_kopf_geaendert", {"kopf": "cafe", "pr_nr": 40})]


def _z10_marke_aufgabe(aufbau: Aufbau, zeile: Zeile) -> None:
    neu, alt = aufbau.aufgabe(), aufbau.aufgabe(issue_nr=3)
    _forgejo_liest(
        aufbau,
        issues=[
            _issue(21, forgejo.marke_schreiben("aufgabe", neu.pk, "haupt") + "\nText"),
            _issue(23, forgejo.marke_schreiben("aufgabe", alt.pk, "haupt") + "\nText"),
        ],
    )
    aufbau.abgleich()
    neu.refresh_from_db()
    alt.refresh_from_db()
    assert (neu.issue_nr, alt.issue_nr) == (21, 3)


def _z11_marke_epic(aufbau: Aufbau, zeile: Zeile) -> None:
    neu = fabrik.epic(projekt=aufbau.projekt)
    alt = fabrik.epic(projekt=aufbau.projekt, issue_nr=4)
    _forgejo_liest(
        aufbau,
        issues=[
            _issue(22, forgejo.marke_schreiben("epic", neu.pk) + "\nListe"),
            _issue(24, forgejo.marke_schreiben("epic", alt.pk) + "\nListe"),
        ],
    )
    aufbau.abgleich()
    neu.refresh_from_db()
    alt.refresh_from_db()
    assert (neu.issue_nr, alt.issue_nr) == (22, 4)


_FAELLE: dict[int, Callable[[Aufbau, Zeile], None]] = {
    1: _z01_etiketten,
    2: _z02_issue_geschlossen,
    3: _z03_beendet_wieder_offen,
    4: _z04_kommentar_eines_menschen,
    5: _z05_laufkommentar_geaendert,
    6: _z06_beschreibung,
    7: _z07_pr_gemergt,
    8: _z08_pr_geschlossen,
    9: _z09_pr_kopf,
    10: _z10_marke_aufgabe,
    11: _z11_marke_epic,
}
# Jede Zeile der Tabelle, auch eine neue, hat einen Fall oder wird rot.


@pytest.mark.parametrize(
    "zeile", [pytest.param(z, id=zeile_id(z)) for z in zeilen(DATEI, UEBERSCHRIFT)]
)
def test_abgleich_zeile(zeile: Zeile, aufbau: Aufbau) -> None:
    fall = _FAELLE.get(zeile.nr)
    assert fall is not None, f"Zeile {zeile.nr} ({zeile.name}) hat keinen Fall"
    fall(aufbau, zeile)


def test_w4d_spiegel_nicht_bereit_bleibt_offen_und_wird_zur_stoerung(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1578: `SpiegelNichtBereit` ist vorübergehend. Das Ereignis bleibt in `offene_ereignisse`
    (`versuche` +1), beim 3. Fehlschlag sieht der Projektadmin eine Benachrichtigung (nicht nur ein
    Protokoll), und es gibt keine Obergrenze: Der 4. Versuch bleibt offen."""

    class _OhneSpiegel:
        def issue_geschlossen(self, aufgabe_id: int) -> None:
            raise SpiegelNichtBereit("Hauptzweig main fehlt im Spiegel")

    a = echt.aufgabe(issue_nr=5)
    monkeypatch.setattr(speicher, "dienst_fuer", lambda projekt: _OhneSpiegel())
    _forgejo_liest(echt, issues=[_issue(5, offen=False)])
    assert echt.abgleich() == dienste.FERTIG
    for versuche in (1, 2, 3, 4):
        if versuche > 1:
            _naechste_runde(echt)
        assert _offen(echt) == [(a.pk, "issue_geschlossen", versuche)]
        assert len(_stoerungen(echt, "issue_geschlossen")) == (versuche >= 3)
    (meldung,) = _stoerungen(echt, "issue_geschlossen")
    assert meldung.nutzer_id == echt.projekt_admin.pk
    assert "3-mal gescheitert" in meldung.text and "Spiegel nicht bereit" in meldung.text
