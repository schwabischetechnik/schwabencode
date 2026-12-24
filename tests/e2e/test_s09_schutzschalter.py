"""S09 Schutzschalter (12 §4 S9, 04 §7, plan-w5c-2 §3.2 mit §9 Befund 15).

Das Projekt bekommt einen eigenen Kommentar-Schlüssel von sc-bot (`s09-<uuid>`, Bereiche wie der
Kommentar-Schlüssel aus werkzeuge/forgejo_einrichten.py). Der gemeinsame Schlüssel der Testwerte
bleibt heil, und kein anderer Test hängt an der Reihenfolge.

Ablauf: Eine Aufgabe kommt über die Seiten bis zum Ergebnis der Triage. Ihre Kommentare erscheinen
im Issue (Positivprobe: Der Schlüssel wirkt). Dann wird der Schlüssel in Forgejo widerrufen, und
bert nimmt die Triage an. Die Outbox sendet, und jede Anfrage wird abgelehnt (401). Nach der
dritten Ablehnung ist die Verbindung gesperrt, und die Instanz-Admins haben die Störung
„Forgejo-Verbindung … gesperrt bis …“. Weitere Sendeversuche erreichen Forgejo nicht mehr: Der
Zähler der Weiterleitung (`bytes_hin`) bleibt stehen.
"""

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest

from schwabencode_kern import forgejo
from schwabencode_web.aufgaben.models import Schrittlauf
from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo.dienste import outbox_senden_einmal
from schwabencode_web.forgejo.models import Outbox, OutboxZustand, Ratenstand
from schwabencode_web.projekte.geheimnisse import entschluesseln
from schwabencode_web.uebersicht.models import Benachrichtigung, Ereignis
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    annehmen,
    aufgabe_bis,
    forgejo_als,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_aufraeumen,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

BOT = "sc-bot"
# Wie BOT_TOKENS["kommentar"] in werkzeuge/forgejo_einrichten.py (13 §2).
BEREICHE = ["write:issue", "read:repository", "read:user"]


@pytest.fixture
def eigener_schluessel(werte: dict[str, Any]) -> Iterator[dict[str, Any]]:  # noqa: F811
    """Ein neuer Kommentar-Schlüssel von sc-bot nur für diesen Test. Der Test widerruft ihn; ist
    er danach noch da (Test vorher gescheitert), löscht ihn das Aufräumen. Reste eines hart
    abgebrochenen Laufs (`s09-…`) werden vorher entfernt: Das Test-Forgejo lebt bis `runter`."""
    with forgejo_als(BOT, werte) as f:
        liste = f.get(f"/users/{BOT}/tokens", params={"limit": 50})
        assert liste.status_code == 200, liste.status_code
        for alt in liste.json():
            if str(alt.get("name", "")).startswith("s09-"):
                weg = f.delete(f"/users/{BOT}/tokens/{alt['id']}")
                assert weg.status_code in (204, 404), weg.status_code
        antwort = f.post(
            f"/users/{BOT}/tokens", json={"name": f"s09-{uuid.uuid4().hex}", "scopes": BEREICHE}
        )
        assert antwort.status_code == 201, f"Schlüssel anlegen: {antwort.status_code}"
        schluessel = antwort.json()
    yield schluessel
    with forgejo_als(BOT, werte) as f:
        weg = f.delete(f"/users/{BOT}/tokens/{schluessel['id']}")
        assert weg.status_code in (204, 404), weg.status_code


def _offene_zeilen(aufgabe_id: int) -> list[tuple[int, int]]:
    return list(
        Outbox.objects.filter(aufgabe_id=aufgabe_id, zustand=OutboxZustand.OFFEN)
        .order_by("folge", "pk")
        .values_list("pk", "versuche")
    )


def _bis_zum_naechsten_versuch(uhr: ScheinUhr, aufgabe_id: int) -> None:
    """Stellt die Uhr auf `naechster_versuch_am` der ersten offenen Zeile (plus 1 s): Die Outbox
    sendet je Aufgabe streng nach `folge`, die erste offene Zeile hält die übrigen auf."""
    faellig = (
        Outbox.objects.filter(aufgabe_id=aufgabe_id, zustand=OutboxZustand.OFFEN)
        .order_by("folge", "pk")
        .values_list("naechster_versuch_am", flat=True)
        .first()
    )
    assert faellig is not None, "keine offene Zeile"
    uhr.vor(max(0.0, (faellig - uhr.jetzt()).total_seconds()) + 1)


def test_S09_schutzschalter(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    eigener_schluessel: dict[str, Any],
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(
        als("anna", werte), werte, w, ca_pem, kommentar_token=eigener_schluessel["sha1"]
    )
    v = projekt.forgejo
    # Nur das Ergebnis des Vergleichs in die Zusicherung: Scheitert sie, stünden sonst beide
    # Schlüssel im Klartext im Testbericht.
    eigener = entschluesseln(v.geheimnisse)["kommentar_token"] == eigener_schluessel["sha1"]
    assert eigener, "die Verbindung trägt nicht den eigenen Kommentar-Schlüssel"
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()

    # --- Positivprobe: Mit dem eigenen Schlüssel erscheinen die Kommentare im Issue ---
    a = aufgabe_bis(clients, projekt, "triage", werte, uhr)
    kommentare = issue_kommentare(werte, projekt, a.issue_nr)
    assert [k for k in kommentare if k["user"]["login"] == BOT], "kein Kommentar von sc-bot"
    assert not _offene_zeilen(a.pk), "vor dem Widerruf ist alles gesendet"
    stand = Ratenstand.objects.get(verbindung=v)
    assert (stand.ablehnungen_in_folge, stand.gesperrt_bis) == (0, None)

    # --- Widerruf in Forgejo, dann entsteht neue Arbeit für die Outbox ---
    with forgejo_als(BOT, werte) as f:
        weg = f.delete(f"/users/{BOT}/tokens/{eigener_schluessel['id']}")
        assert weg.status_code == 204, weg.status_code
    triage = Schrittlauf.objects.get(aufgabe=a, schritt="triage", zustand="ergebnis")
    annehmen(clients, projekt, triage, "bert")
    jobs_abarbeiten()
    assert _offene_zeilen(a.pk), "die Annahme erzeugt Zeilen für Forgejo"

    # --- Drei Sendeversuche, jeder erreicht Forgejo und wird abgelehnt ---
    for nr in (1, 2, 3):
        _bis_zum_naechsten_versuch(uhr, a.pk)
        vorher = w.bytes_hin
        bericht = outbox_senden_einmal(uhr)
        assert bericht.wiederholt == 1 and not bericht.gesendet, (nr, bericht)
        assert w.bytes_hin > vorher, f"Versuch {nr} hat Forgejo nicht erreicht"
        stand = Ratenstand.objects.get(verbindung=v)
        assert stand.ablehnungen_in_folge == nr, (nr, stand.ablehnungen_in_folge)
        fehler = Outbox.objects.get(pk=_offene_zeilen(a.pk)[0][0]).letzter_fehler
        assert fehler.startswith("Abgelehnt: ") and ": 401 " in fehler, fehler

    # --- Nach der dritten: gesperrt, Störung an die Instanz-Admins ---
    # Erste Sperre: 15 Minuten ab der dritten Ablehnung (04 §7), Stufe 1.
    assert stand.gesperrt_bis is not None and stand.letzte_ablehnung_am is not None
    assert stand.gesperrt_bis - stand.letzte_ablehnung_am == forgejo.SPERRE_ERST
    assert stand.sperrstufe == 1
    meldungen = list(
        Benachrichtigung.objects.filter(ereignis=Ereignis.STOERUNG).values_list(
            "nutzer__username", "text"
        )
    )
    assert len(meldungen) == 1, meldungen
    wer, text = meldungen[0]
    assert wer == "anna", "die Instanz-Admins (nur anna) bekommen die Störung"
    # 04 §7: „Forgejo-Verbindung <name> gesperrt bis <Zeit>: <letzter Fehler>“.
    assert text.startswith(f"Forgejo-Verbindung {v.name} gesperrt bis "), text
    assert ": 401 " in text.split(" gesperrt bis ", 1)[1], text

    # --- Weitere Sendeversuche und der Abgleich erreichen Forgejo nicht mehr (04 §7) ---
    zeilen = _offene_zeilen(a.pk)
    for _ in range(2):
        _bis_zum_naechsten_versuch(uhr, a.pk)
        assert uhr.jetzt() < stand.gesperrt_bis, "der Versuch liegt noch in der Sperre"
        vorher = w.bytes_hin
        bericht = outbox_senden_einmal(uhr)
        assert bericht.gesperrt == {v.pk} and bericht.wiederholt == 0, bericht
        assert abgleich_einmal(projekt, uhr) == dienste.SCHUTZSCHALTER
        assert w.bytes_hin == vorher, "trotz Sperre eine Anfrage an Forgejo"
        uhr.vor(timedelta(minutes=1).total_seconds())
    assert _offene_zeilen(a.pk) == zeilen, "gesperrt bleiben die Zeilen unverändert offen"
    assert Ratenstand.objects.get(verbindung=v).ablehnungen_in_folge == 3
