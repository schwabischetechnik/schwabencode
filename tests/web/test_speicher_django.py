# SPDX-License-Identifier: EUPL-1.2
"""`DjangoSpeicher` über die Vertragsreihe hinaus (W4a): Pflichten der Datenbank aus 02, die
Rücknahme eines abgelehnten Ereignisses am echten Speicher (03 §9, R9), der Stand des Dienstes aus
dem Speicher, Benachrichtigungen und die Tatsachen für Deploy und Projekt. Gegen PostgreSQL."""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from schwabencode_kern.befund import BefundSatz, Status, Wahl, fingerabdruck
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Benachrichtigung, Lauf, OutboxEintrag, Projekt
from schwabencode_kern.schnittstellen import Speicher
from schwabencode_kern.zustand import Kette, Klasse, LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.projekte.models import Rolle as RolleZeile
from schwabencode_web.projekte.models import Umgebung
from schwabencode_web.uebersicht.models import Benachrichtigung as BenachrichtigungZeile
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befund_fuer, befunde_liste
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"erkundung", "f-ursache", "f-wege", "triage", "umsetzung:n1"})

pytestmark = pytest.mark.db

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
ANNA = "anna"
JETZT = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)


class FesteUhr:
    def jetzt(self) -> datetime:
        return JETZT

    def schlafen(self, sekunden: float) -> None:
        return None


@pytest.fixture
def projekt(db: None) -> Any:
    p = fabrik.projekt(eingerichtet_am=timezone.now())
    fabrik.nutzer(ANNA)
    return p


@pytest.fixture
def sp(projekt: Any) -> DjangoSpeicher:
    return DjangoSpeicher(projekt, FesteUhr())


def _bei(s: Speicher, kurz: str, schritt: str, **kw: Any) -> Aufgabe:
    kw.setdefault("issue_nr", 5)
    return s.aufgabe_neu(Aufgabe(id=0, schritt=schritt, angelegt_von=ANNA, projekt=kurz, **kw))


def _lauf(s: Speicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    art = LaufArt.PROGRAMM if schritt in ("pruefungen", "pull-request", "befunde") else LaufArt.KI
    kw.setdefault("runde", a.durchgang)
    return s.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            nummer=len(s.laeufe(a.id)) + 1,
            **lauf_felder(schritt, kw),
        )
    )


def _bild() -> dict[str, list[dict[str, Any]]]:
    """Jede Zeile jeder Tabelle, in die der Speicher schreibt."""
    tabellen: dict[str, Any] = {
        "aufgabe": m.Aufgabe,
        "epic": m.Epic,
        "lauf": m.Schrittlauf,
        "befund": m.Befund,
        "weitere": m.Befund.weitere_laeufe.through,
        "chat": m.Chatnachricht,
        "notiz": m.Notiz,
        "outbox": Outbox,
        "benachrichtigung": BenachrichtigungZeile,
        "umgebung": Umgebung,
    }
    return {k: list(t.objects.order_by("pk").values()) for k, t in tabellen.items()}


# --- Pflichten der Datenbank (02) -----------------------------------------------------------


def test_angelegt_von_ist_in_der_datenbank_pflicht(sp: DjangoSpeicher, projekt: Any) -> None:
    """02 Z.153 „FS Nutzer“ ohne „leer erlaubt“; die leere Vorgabe gilt nur im Kern (A172)."""
    with pytest.raises(ValueError, match="Nutzerkennung fehlt"):
        sp.aufgabe_neu(Aufgabe(id=0, projekt=projekt.kurz))
    with pytest.raises(IntegrityError), transaction.atomic():
        m.Aufgabe.objects.create(projekt=projekt, kette="haupt", schritt="chat")
    assert not m.Aufgabe.objects.exists()


@pytest.mark.parametrize(
    ("zustand", "grund", "erlaubt"),
    [
        ("zurueckgewiesen", "", False),
        ("zurueckgewiesen", "zu grob", True),
        ("angenommen", "", True),
        ("fehlgeschlagen", "", True),
    ],
)
def test_grund_ist_bei_zurueckgewiesen_pflicht(
    projekt: Any, zustand: str, grund: str, erlaubt: bool
) -> None:
    """02 Z.173: `grund` Pflicht bei `zurueckgewiesen`, wie bei `uebersprungen` (A183, A443)."""
    a = fabrik.aufgabe(projekt=projekt)
    if erlaubt:
        fabrik.lauf(aufgabe=a, zustand=zustand, grund=grund)
        return
    with pytest.raises(IntegrityError, match="lauf_grund_zurueckgewiesen"), transaction.atomic():
        fabrik.lauf(aufgabe=a, zustand=zustand, grund=grund)


def test_lauf_ohne_paket_steht_als_json_null_in_der_pflichtspalte(sp: DjangoSpeicher) -> None:
    """A412, A436: `eingabe` bleibt NOT NULL (02 Z.178); „kein Paket“ ist JSON-null, nicht {}."""
    a = _bei(sp, sp.projektzeile.kurz, "pruefungen")
    ohne = _lauf(sp, a, "pruefungen", LaufZustand.WARTEND, eingabe=None)
    mit = _lauf(sp, a, "deploy-integration", LaufZustand.WARTEND, eingabe={"commit": "m" * 40})
    with connection.cursor() as c:
        c.execute(
            "SELECT id, jsonb_typeof(eingabe) FROM aufgaben_schrittlauf WHERE id IN (%s, %s)",
            [ohne.id, mit.id],
        )
        assert dict(c.fetchall()) == {ohne.id: "null", mit.id: "object"}
    with pytest.raises(IntegrityError), transaction.atomic():
        fabrik.lauf(aufgabe=m.Aufgabe.objects.get(pk=a.id), eingabe=None)


def test_lauf_aendern_laesst_kommentar_id_und_protokoll_stehen(sp: DjangoSpeicher) -> None:
    a = _bei(sp, sp.projektzeile.kurz, "triage")
    lauf = _lauf(sp, a, "triage", LaufZustand.WARTEND)
    m.Schrittlauf.objects.filter(pk=lauf.id).update(kommentar_id=901, protokoll=[{"t": 1}])
    sp.lauf_aendern(replace(lauf, zustand=LaufZustand.LAEUFT, begonnen_am=BEGINN))
    zeile = m.Schrittlauf.objects.get(pk=lauf.id)
    assert (zeile.kommentar_id, zeile.protokoll, zeile.zustand) == (901, [{"t": 1}], "laeuft")


def test_befund_haelt_pruefvorschlag_und_beleg_im_feld_beleg(sp: DjangoSpeicher) -> None:
    """A438: 02 Z.210 `beleg` = Belegprüfung (Vorschlag der KI) und ihr Ergebnis."""
    a = _bei(sp, sp.projektzeile.kurz, "audit")
    lauf = _lauf(sp, a, "audit:logik", LaufZustand.ANGENOMMEN)
    inhalt = replace(befund_fuer(0), pruefung=None)
    ohne = BefundSatz(a.id, lauf.id, (), "f" * 16, 0, "audit:logik", inhalt)
    sp.befund_anlegen(ohne)
    assert m.Befund.objects.get().beleg is None
    mit = replace(ohne, beleg={"treffer": 2})
    sp.befund_aendern(mit)
    assert m.Befund.objects.get().beleg == {"pruefung": None, "ergebnis": {"treffer": 2}}
    assert sp.befunde(a.id, 0) == (mit,)


def test_speicher_sieht_nur_sein_projekt(sp: DjangoSpeicher) -> None:
    fremd = DjangoSpeicher(fabrik.projekt(), FesteUhr())
    a = _bei(fremd, fremd.projektzeile.kurz, "triage", issue_nr=8)
    with pytest.raises(KeyError):
        sp.aufgabe_sperren(a.id)
    assert sp.aufgabe_zu_issue(8) is None
    assert sp.laeufe(a.id) == ()
    with pytest.raises(ValueError, match="Projekt"):
        sp.aufgabe_neu(Aufgabe(id=0, angelegt_von=ANNA, projekt=fremd.projektzeile.kurz))


# --- Rücknahme bei `Abgelehnt` am echten Speicher (03 §9, R9) -----------------------------------
# Dieselben Stellen wie `test_abgelehntes_ereignis_aendert_den_stand_nicht` am MemSpeicher
# (tests/kern/test_dienst_ereignisgrenze.py): die Ablehnung kommt, nachdem das Ereignis schon
# geschrieben hat. Je Fall eine Gegenprobe ohne die Ablehnung, die zeigt, dass geschrieben wird.

Fall = Callable[[DjangoSpeicher, bool], Callable[[], object]]


def _zweiter_lauf(schritt: str, folge: str, **kw: Any) -> Fall:
    """K8e (A726): Die Annahme bricht den zweiten Lauf des Schritts ab, statt an ihm zu scheitern.
    Die Ablehnung kommt vom Altbestand `folge` im Folgeschritt, nach dem Abbruch. Der zweite Lauf
    steht in beiden Fällen, die Gegenprobe ohne Ablehnung zeigt seinen Abbruch."""

    def aufbau(sp: DjangoSpeicher, ablehnen: bool) -> Callable[[], object]:
        d = Dienst(sp, projekt_kurz=sp.projektzeile.kurz, ki_wege=KI_WEGE)
        a = _bei(sp, sp.projektzeile.kurz, schritt, **kw)
        erg = _lauf(sp, a, schritt, LaufZustand.ERGEBNIS, ausgabe=voll(schritt))
        d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer=ANNA, modellprofil="schreiber")
        if ablehnen:
            _lauf(sp, a, folge, LaufZustand.WARTEND)
        return lambda: d.annehmen(ENTW, a.id, erg.id, nutzer=ANNA)

    return aufbau


def _befund_entscheiden(sp: DjangoSpeicher, ablehnen: bool) -> Callable[[], object]:
    """Q1: die Entscheidung schreibt den Befund-Satz und beendet den zweiten befunde-Lauf (K8f,
    A730); danach lehnt der Altbestand `umsetzung:n1` im Folgeschritt ab."""
    d = Dienst(sp, projekt_kurz=sp.projektzeile.kurz, ki_wege=KI_WEGE)
    a = _bei(sp, sp.projektzeile.kurz, "befunde")
    liste = befunde_liste(0, 1)
    ausgabe = voll("befunde", belegt=0, offen=1, befunde=liste)
    lauf = _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    fp = liste[0]["fingerabdruck"]
    assert fp == fingerabdruck(befund_fuer(0), "code")
    satz = BefundSatz(a.id, lauf.id, (), fp, 0, "audit:logik", befund_fuer(0), None)
    sp.befund_anlegen(replace(satz, status=Status.UNENTSCHIEDEN))
    d.lauf_starten(ENTW, a.id, LaufArt.PROGRAMM, nutzer=ANNA, modellprofil="schreiber")
    if ablehnen:
        _lauf(sp, a, "umsetzung:n1", LaufZustand.WARTEND)
    return lambda: d.befund_entscheiden(LEITUNG, a.id, fp, Wahl.BEHEBEN, "", ANNA)


_GLEICH = "Es läuft schon ein Lauf"
FAELLE = [
    pytest.param(_zweiter_lauf("triage", "erkundung"), _GLEICH, id="P02-triage"),
    pytest.param(
        _zweiter_lauf("f-ursache", "f-wege", kette=Kette.FEHLER), _GLEICH, id="P03-f-ursache"
    ),
    pytest.param(_befund_entscheiden, _GLEICH, id="Q1-befund-satz"),
]


@pytest.mark.parametrize(("aufbau", "text"), FAELLE)
def test_abgelehntes_ereignis_aendert_die_datenbank_nicht(
    sp: DjangoSpeicher, aufbau: Fall, text: str
) -> None:
    aufruf = aufbau(sp, True)
    vorher = _bild()
    with pytest.raises(Abgelehnt, match=re.escape(text)):
        aufruf()
    assert _bild() == vorher
    assert sp._tiefe == 0


@pytest.mark.parametrize(("aufbau", "text"), FAELLE)
def test_gegenprobe_ohne_ablehnung_schreibt(sp: DjangoSpeicher, aufbau: Fall, text: str) -> None:
    aufruf = aufbau(sp, False)
    vorher = _bild()
    aufruf()
    nachher = _bild()
    assert nachher["lauf"] != vorher["lauf"] or nachher["befund"] != vorher["befund"]
    assert nachher["aufgabe"] != vorher["aufgabe"]  # `version` ist gestiegen (A182)


@pytest.mark.parametrize(
    ("aufbau", "schritt"),
    [
        pytest.param(_zweiter_lauf("triage", "erkundung"), "triage", id="P02-triage"),
        pytest.param(
            _zweiter_lauf("f-ursache", "f-wege", kette=Kette.FEHLER), "f-ursache", id="P03"
        ),
        pytest.param(_befund_entscheiden, "befunde", id="Q1-befund-satz"),
    ],
)
def test_ohne_ablehnung_bricht_die_annahme_den_zweiten_lauf_ab(
    sp: DjangoSpeicher, aufbau: Fall, schritt: str
) -> None:
    """K8e (A726, Kalt-Review): Ohne den Altbestand gelingt die Annahme, und der zweite Lauf des
    Schritts endet `abgebrochen` in der Datenbank. Ohne den Abbruch würde sie abgelehnt."""
    aufbau(sp, False)()
    zustaende = list(
        m.Schrittlauf.objects.filter(schritt=schritt).values_list("zustand", flat=True)
    )
    assert sorted(zustaende) == ["abgebrochen", "angenommen"]


def test_befund_entscheiden_ohne_ablehnung_schreibt_den_satz(sp: DjangoSpeicher) -> None:
    _befund_entscheiden(sp, False)()
    zeile = m.Befund.objects.get()
    assert (zeile.status, zeile.entschieden_von.username) == ("belegt", ANNA)


def test_aufgabe_aus_issue_ueber_dienst_fuer(projekt: Any) -> None:
    d = dienst_fuer(projekt)
    a = d.aufgabe_aus_issue(LEITUNG, 7, ANNA, "Titel", "Beschreibung")
    assert (a.issue_nr, a.projekt, a.angelegt_von) == (7, projekt.kurz, ANNA)
    assert [x.schritt for x in d.s.laeufe(a.id)] == ["chat", "triage"]
    with pytest.raises(Abgelehnt, match="Nutzer fehlt"):
        d.aufgabe_aus_issue(LEITUNG, 8, " ", "Titel", "")
    projekt.eingerichtet_am = None
    projekt.save(update_fields=["eingerichtet_am"])
    vorher = _bild()
    with pytest.raises(Abgelehnt, match="nicht eingerichtet"):
        d.aufgabe_aus_issue(LEITUNG, 9, ANNA, "Titel", "")
    assert _bild() == vorher


# --- Stand des Dienstes aus dem Speicher (K3) -----------------------------------------------

_ENTSCHEIDUNG = {
    "nr": 1,
    "frage": "Wie lang darf der Name sein?",
    "warum": "Die Spalte hat eine Grenze.",
    "optionen": [
        {"titel": "auf 40 Zeichen kürzen", "folge": "kurz"},
        {"titel": "80 Zeichen", "folge": "lang"},
    ],
    "empfehlung": "auf 40 Zeichen kürzen",
    "begruendung": "reicht",
}


def _plan_stand(s: Speicher, kurz: str) -> Aufgabe:
    """Plankorrektur nach zurückgewiesener Freigabe, mit offener und beantworteter Entscheidung
    und einem belegten Plan-Befund der Runde."""
    a = _bei(s, kurz, "plankorrektur", plan_runde=1)
    entwurf = voll("planentwurf", offene_entscheidungen=[_ENTSCHEIDUNG])
    _lauf(s, a, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=entwurf, runde=1)
    review = _lauf(
        s, a, "plan-review", LaufZustand.ANGENOMMEN, ausgabe=voll("plan-review"), runde=1
    )
    _lauf(s, a, "entscheidungen", LaufZustand.ANGENOMMEN, ausgabe=voll("entscheidungen"), runde=1)
    _lauf(s, a, "plan-freigabe", LaufZustand.ZURUECKGEWIESEN, grund="zu grob", runde=1)
    satz = BefundSatz(
        a.id, review.id, (), "b" * 16, 1, "plan-review", befund_fuer(1), None, Status.BELEGT
    )
    s.befund_anlegen(satz)
    s.befund_anlegen(replace(satz, fingerabdruck="c" * 16, status=Status.WIDERLEGT))
    return a


def test_stand_mit_k3_feldern_laesst_sich_aus_dem_speicher_wiederherstellen(
    sp: DjangoSpeicher,
) -> None:
    mem = MemSpeicher()
    a_mem = _plan_stand(mem, "")
    a_db = _plan_stand(sp, sp.projektzeile.kurz)
    # Ein neuer Speicher und ein neuer Dienst: nichts kommt aus einem Zwischenspeicher.
    frisch = DjangoSpeicher(m.Aufgabe.objects.get(pk=a_db.id).projekt, FesteUhr())
    st_db = Dienst(frisch, ki_wege=KI_WEGE)._stand(frisch.aufgabe_sperren(a_db.id))
    st_mem = Dienst(mem, ki_wege=KI_WEGE)._stand(mem.aufgabe_sperren(a_mem.id))
    felder = ("offene_nummern", "beantwortete_nummern", "belegte_fingerabdruecke")
    assert [getattr(st_db, f) for f in felder] == [getattr(st_mem, f) for f in felder]
    assert st_db.plan_zurueckgewiesen is st_mem.plan_zurueckgewiesen is True
    assert (st_db.offene_nummern, st_db.beantwortete_nummern) == ((1,), (1,))
    assert st_db.belegte_fingerabdruecke == ("b" * 16,)
    assert st_db.belegt == st_mem.belegt == 1


# --- Benachrichtigung, Projekt, Deploy ----------------------------------------------------------


def test_benachrichtigung_an_alle_mit_der_rolle_und_ohne_doppel(
    sp: DjangoSpeicher, projekt: Any
) -> None:
    leser, entw, leitung = (fabrik.nutzer(n) for n in ("lea", "emil", "lina"))
    for n, r in ((leser, "leser"), (entw, "entwickler"), (leitung, "leitung")):
        RolleZeile.objects.create(projekt=projekt, nutzer=n, rolle=r)
    a = _bei(sp, projekt.kurz, "plan-freigabe")
    meldung = Benachrichtigung("freigabe_offen", Rolle.ENTWICKLER, "Plan freigeben")
    sp.benachrichtigung_anlegen(a.id, meldung)
    sp.benachrichtigung_anlegen(a.id, meldung)
    zeilen = BenachrichtigungZeile.objects.order_by("nutzer__username")
    assert [(z.nutzer.username, z.ereignis, z.schritt, z.text) for z in zeilen] == [
        ("emil", "freigabe_offen", "plan-freigabe", "Plan freigeben"),
        ("lina", "freigabe_offen", "plan-freigabe", "Plan freigeben"),
    ]
    sp.benachrichtigung_anlegen(
        a.id, Benachrichtigung("lauf_fehlgeschlagen", Rolle.ENTWICKLER, "kaputt", nutzer=ANNA)
    )
    assert BenachrichtigungZeile.objects.filter(nutzer__username=ANNA).count() == 1


def test_projekt_tatsachen_aus_der_datenbank(sp: DjangoSpeicher, projekt: Any) -> None:
    a = _bei(sp, projekt.kurz, "triage")
    assert sp.projekt(a.id) == Projekt(hat_int=False, hat_live=False)
    ssh = fabrik.verbindung("ssh")
    Umgebung.objects.create(projekt=projekt, art="int", ssh=ssh, arbeitsverzeichnis="/srv/a")
    projekt.vier_augen = True
    projekt.integration_automatisch = True
    projekt.save()
    assert sp.projekt(a.id) == Projekt(
        hat_int=True, hat_live=False, integration_automatisch=True, vier_augen=True
    )


def test_stand_commit_und_deploy_fakten(sp: DjangoSpeicher, projekt: Any) -> None:
    a = _bei(sp, projekt.kurz, "deploy-integration")
    ssh = fabrik.verbindung("ssh", zuletzt_geprueft_am=JETZT)
    Umgebung.objects.create(projekt=projekt, art="int", ssh=ssh, arbeitsverzeichnis="/srv/a")
    sp.stand_commit_setzen(a.id, "int", "m" * 40)
    u = Umgebung.objects.get()
    assert (u.stand_commit, u.stand_am) == ("m" * 40, JETZT)
    umgebung, daten = sp.deploy_fakten(a.id, "int")
    assert (umgebung.art, umgebung.stand_commit) == ("int", "m" * 40)
    assert (daten.jetzt, daten.ssh_test_zeit, daten.hat_int_umgebung) == (JETZT, JETZT, True)
    # A442: was nur Git, Skript oder SSH wissen, gilt als nicht erfüllt.
    assert not (daten.merge_im_hauptzweig or daten.deploy_sh_vorhanden or daten.ssh_test_ok)
    assert daten.stand_ist_vorfahre is False and daten.gescheiterte_outbox == 0
    with pytest.raises(KeyError):
        sp.stand_commit_setzen(a.id, "live", "m" * 40)


def test_epic_zeilen_und_titel(sp: DjangoSpeicher, projekt: Any) -> None:
    """A437: das Epic entsteht mit der auslösenden Aufgabe, die Zeile `epic:<id>` gibt den Titel."""
    d = Dienst(sp, projekt_kurz=projekt.kurz, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(ENTW, ANNA)
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), epic=a.id, klasse=Klasse.NORMAL))
    sp.outbox_anlegen(a.id, OutboxEintrag("issue_anlegen", f"epic:{a.id}", {"titel": "Großes"}))
    epic = m.Epic.objects.get()
    assert (epic.titel, epic.projekt_id) == ("Großes", projekt.pk)
    zeile = Outbox.objects.get()
    assert (zeile.epic_id, zeile.aufgabe_id, zeile.schluessel) == (
        epic.pk,
        None,
        f"e{epic.pk}:0:issue_anlegen:1",
    )
