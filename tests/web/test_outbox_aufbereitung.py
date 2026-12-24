# SPDX-License-Identifier: EUPL-1.2
"""Outbox-Text aus Lauf, Befund-Sätzen und Aufgabe (04 §4, §5; A425, A444) und das Soll des
Abgleichs aus der gesendeten Zeile (04 §9, Zeilen 1, 5, 6). Gegen PostgreSQL, ohne Netz."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern import forgejo, kommentar
from schwabencode_kern.befund import BefundSatz, Status, Wahl, aus_dict, fingerabdruck
from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, OutboxEintrag
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo.aufbereitung import KEIN_PLAN, aufbereiten
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befund_fuer, befunde_liste
from tests.hilfen.web_forgejo import BOT, Aufbau, aufbau_mit_aufzeichnung
from tests.web.test_forgejo_abgleich import _forgejo_liest, _issue, _kommentar

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-sammeln"})

pytestmark = pytest.mark.db

LEITUNG = Akteur(Rolle.LEITUNG)
ANNA = "anna"
ENDE = datetime(2026, 12, 13, 10, 3, 12, tzinfo=UTC)


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    a = aufbau_mit_aufzeichnung(monkeypatch)
    a.projekt.eingerichtet_am = timezone.now()
    a.projekt.save(update_fields=["eingerichtet_am"])
    fabrik.nutzer(ANNA)
    return a


def _sp(aufbau: Aufbau) -> DjangoSpeicher:
    return DjangoSpeicher(aufbau.projekt)


def _audit(sp: DjangoSpeicher) -> tuple[Aufgabe, Lauf, str]:
    """Ein angenommener Lauf `audit:logik` mit einem Befund, dessen Satz `belegt` ist."""
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="audit",
            klasse=Klasse.NORMAL,
            durchgang=1,
            issue_nr=5,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
        )
    )
    ausgabe = voll("audit:logik")
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="audit:logik",
            art=LaufArt.KI,
            zustand=LaufZustand.ANGENOMMEN,
            runde=1,
            nummer=3,
            ausgabe=ausgabe,
            modellprofil="pruefer",
            modell="beispiel-modell",
            ausgeloest_von=ANNA,
            dauer_ms=192000,
            beendet_am=ENDE,
        )
    )
    fp = fingerabdruck(aus_dict(ausgabe["befunde"][0]), "code")
    sp.befund_anlegen(
        BefundSatz(
            a.id,
            lauf.id,
            (),
            fp,
            1,
            "audit:logik",
            aus_dict(ausgabe["befunde"][0]),
            None,
            Status.BELEGT,
        )
    )
    sp.outbox_anlegen(
        a.id,
        OutboxEintrag("kommentar_anlegen", f"kommentar:{lauf.id}:angenommen", {"lauf": lauf.id}),
    )
    return a, lauf, fp


def test_laufkommentar_mit_kopf_lesbarem_teil_und_maschinenblock(aufbau: Aufbau) -> None:
    sp = _sp(aufbau)
    a, lauf, fp = _audit(sp)
    zeile = Outbox.objects.get(lauf_id=lauf.id)
    assert zeile.nutzlast["lauf"] == lauf.id and "text" not in zeile.nutzlast
    # Die Aufgabe geht weiter, bevor die Zeile gesendet wird: `stand` bleibt der beim Anlegen.
    sp.aufgabe_speichern(replace(sp.aufgabe_sperren(a.id), durchgang=2, schritt="diff-review"))
    sp.lauf_aendern(replace(lauf, zustand=LaufZustand.ABGEBROCHEN))
    text = aufbereiten(zeile)["text"]
    assert f"/p/{aufbau.projekt.kurz}/a/{a.id}/lauf/3)" in text
    kopf = text.splitlines()[0]
    assert kopf.startswith("### Schritt ") and kopf.endswith(": logik · Runde 1 · angenommen")
    assert "**Ausgeführt von:** KI (Profil `pruefer`, Modell `beispiel-modell`)" in text
    assert "**Ausgelöst von:** @anna · **Dauer:** 3 min 12 s" in text
    # `lesbar` mit dem Status des Satzes, nicht der Vorgabe `vermutet` (04 §5).
    assert "- **[warnung · belegt]** src/beispiel.py:12: Leerer Name wird nicht abgefangen" in text
    block = kommentar.lesen(text)
    assert block is not None
    assert block.daten["lauf"] == 3  # `Schrittlauf.nummer`, nicht die Datenbank-ID (04 §5)
    assert block.daten["befunde"] == [fp]
    assert block.daten["stand"]["durchgang"] == 1
    assert block.daten["ausgeloest_von"] == ANNA


def test_entscheidungskommentar_zeigt_name_wahl_und_grund(aufbau: Aufbau) -> None:
    sp = _sp(aufbau)
    d = Dienst(sp, projekt_kurz=aufbau.projekt.kurz, ki_wege=KI_WEGE)
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="befunde", issue_nr=5, angelegt_von=ANNA, projekt=aufbau.projekt.kurz)
    )
    liste = befunde_liste(0, 1)
    ausgabe = voll("befunde", belegt=0, offen=1, befunde=liste)
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="befunde",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.ANGENOMMEN,
            nummer=1,
            ausgabe=ausgabe,
        )
    )
    fp = liste[0]["fingerabdruck"]
    sp.befund_anlegen(
        BefundSatz(
            a.id, lauf.id, (), fp, 0, "audit:logik", befund_fuer(0), None, Status.UNENTSCHIEDEN
        )
    )
    d.befund_entscheiden(LEITUNG, a.id, fp, Wahl.GEWOLLT, "so gewollt", ANNA)
    zeile = Outbox.objects.get(nutzlast__hinweis="befund_entschieden")
    text = aufbereiten(zeile)["text"]
    assert "**Wahl:** gewollt · **Entschieden von:** @anna · **Grund:** so gewollt" in text
    assert "- **[warnung · gewollt]** src/beispiel_0.py:1: Befund 0" in text
    assert "Entschieden von anna: so gewollt" in text
    block = kommentar.lesen(text)
    assert block is not None
    assert (block.daten["hinweis"], block.daten["wahl"], block.daten["befunde"]) == (
        "befund_entschieden",
        "gewollt",
        [fp],
    )


def test_issue_anlegen_mit_beschreibung_und_etiketten(aufbau: Aufbau) -> None:
    d = Dienst(_sp(aufbau), projekt_kurz=aufbau.projekt.kurz, ki_wege=KI_WEGE)
    a = d.fehler_melden(LEITUNG, ANNA, "Login kaputt", "Seite lädt nicht")
    zeile = Outbox.objects.get(aufgabe_id=a.id, aktion="issue_anlegen")
    n = aufbereiten(zeile)
    assert n["titel"] == "Login kaputt"
    assert n["text"].startswith("\n## Ausgangslage\n\nSeite lädt nicht\n\n")
    assert f"{forgejo.PLAN_ANFANG}\n{KEIN_PLAN}\n{forgejo.PLAN_ENDE}" in n["text"]
    assert {"schwabencode", "kette/fehler", f"schritt/{a.schritt}"} <= set(n["etiketten"])


def test_zeilen_ohne_kern_bleiben_unveraendert(aufbau: Aufbau) -> None:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    zeile = aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": "Soll"})
    assert aufbereiten(zeile) == {"text": "Soll"}


def _senden_ohne_netz(zeile: Outbox, antwort: dict[str, Any]) -> dict[str, Any]:
    """Was der Versand nach einer erfolgreichen Anfrage schreibt (`_Versand._gesendet`)."""
    nutzlast = dienste._vervollstaendigen(zeile, aufbereiten(zeile))
    dienste._Versand(dienste.SystemUhr(), lambda v: None, aufbereiten)._gesendet(  # type: ignore[arg-type, return-value]
        zeile, nutzlast, antwort
    )
    return nutzlast


def test_z05_soll_des_laufkommentars_ist_der_aufbereitete_text(aufbau: Aufbau) -> None:
    """A425 Zeile 5: das Soll ist der Text der letzten gesendeten Zeile des Laufs."""
    _, lauf, _ = _audit(_sp(aufbau))
    zeile = Outbox.objects.get(lauf_id=lauf.id)
    gesendet = _senden_ohne_netz(zeile, {"id": 700})
    assert m.Schrittlauf.objects.get(pk=lauf.id).kommentar_id == 700
    _forgejo_liest(aufbau, kommentare=[_kommentar(700, 5, BOT, "von Hand geändert")])
    aufbau.abgleich()
    korrektur = Outbox.objects.get(zustand="offen")
    assert (korrektur.aktion, korrektur.lauf_id) == ("kommentar_aendern", lauf.id)
    assert korrektur.nutzlast["text"] == gesendet["text"]
    assert "**[warnung · belegt]**" in korrektur.nutzlast["text"]


def test_z06_soll_der_beschreibung_ist_der_aufbereitete_text(aufbau: Aufbau) -> None:
    """A425 Zeile 6: Marke und Plan-Bereich kommen aus der gesendeten `issue_anlegen`."""
    d = Dienst(_sp(aufbau), projekt_kurz=aufbau.projekt.kurz, ki_wege=KI_WEGE)
    a = d.fehler_melden(LEITUNG, ANNA, "Login kaputt", "Seite lädt nicht")
    zeile = Outbox.objects.get(aufgabe_id=a.id, aktion="issue_anlegen")
    gesendet = _senden_ohne_netz(zeile, {"nummer": 5, "id": 55})
    assert m.Aufgabe.objects.get(pk=a.id).issue_nr == 5
    marke = forgejo.marke_schreiben("aufgabe", a.id, "fehler")
    assert gesendet["text"].startswith(f"{marke}\n\n## Ausgangslage")
    Outbox.objects.exclude(pk=zeile.pk).update(zustand="gesendet")
    _forgejo_liest(aufbau, issues=[_issue(5, "Von Hand\n## Ausgangslage\nSeite lädt nicht")])
    aufbau.abgleich()
    korrektur = Outbox.objects.get(zustand="offen", aktion="issue_aendern")
    assert korrektur.nutzlast["text"].startswith(marke + "\n")
    assert f"{forgejo.PLAN_ANFANG}\n{KEIN_PLAN}\n{forgejo.PLAN_ENDE}" in korrektur.nutzlast["text"]
