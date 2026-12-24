# SPDX-License-Identifier: EUPL-1.2
"""@-Erwähnung im Kommentar zum Ereignis (04 §5 „Erwähnung“, 09 §6 Nr. 1, E18; A448–A450).

Der Speicher merkt sich je äußerstem Ereignis die zuletzt angelegte Kommentarzeile und die
Empfänger der Benachrichtigungen; am Ende des Ereignisses, noch in der Transaktion, steht die
Erwähnung in `nutzlast["kern"]["erwaehnung"]` dieser Zeile. Der Versand setzt daraus `@name: …`.
Gegen PostgreSQL."""

from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern.forgejo import EreignisReaktion
from schwabencode_kern.kette import Aufgabe, Benachrichtigung, Lauf, OutboxEintrag
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben.speicher import KERN, DjangoSpeicher
from schwabencode_web.forgejo import uebergabe
from schwabencode_web.forgejo.aufbereitung import aufbereiten
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.projekte.models import Rolle as RolleZeile
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll

pytestmark = pytest.mark.db

ANNA = "anna"
KOPF = "a" * 40
MERGE = "c" * 40


class Absicht(Exception):
    """Bricht ein Ereignis ab wie eine Ablehnung des Dienstes."""


@pytest.fixture
def sp(db: None) -> DjangoSpeicher:
    p = fabrik.projekt(eingerichtet_am=timezone.now())
    fabrik.nutzer(ANNA)
    for name, rolle in (("lea", "leser"), ("emil", "entwickler"), ("lina", "leitung")):
        RolleZeile.objects.create(projekt=p, nutzer=fabrik.nutzer(name), rolle=rolle)
    return DjangoSpeicher(p)


def _bei(sp: DjangoSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt=schritt, angelegt_von=ANNA, projekt=sp.projektzeile.kurz, issue_nr=5, **kw
        )
    )


def _lauf(sp: DjangoSpeicher, a: Aufgabe, nummer: int = 1) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="triage",
            art=LaufArt.KI,
            zustand=LaufZustand.ANGENOMMEN,
            runde=1,
            nummer=nummer,
            ausgabe=voll("triage"),
        )
    )


def _kommentar(sp: DjangoSpeicher, a: Aufgabe, lauf: Lauf) -> None:
    sp.outbox_anlegen(
        a.id,
        OutboxEintrag("kommentar_anlegen", f"kommentar:{lauf.id}:angenommen", {"lauf": lauf.id}),
    )


def _zeile(lauf: Lauf) -> Outbox:
    return Outbox.objects.get(lauf_id=lauf.id)


FREIGABE = Benachrichtigung("freigabe_offen", Rolle.ENTWICKLER, "Bitte den Plan freigeben.")


def test_laufkommentar_nennt_die_empfaenger(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "plan-freigabe")
    lauf = _lauf(sp, a)
    with sp.ereignis():
        _kommentar(sp, a, lauf)
        sp.benachrichtigung_anlegen(a.id, FREIGABE)
    zeile = _zeile(lauf)
    assert zeile.nutzlast[KERN]["erwaehnung"] == {
        "nutzer": ["emil", "lina"],
        "meldungen": [{"art": "freigabe_offen", "text": "Bitte den Plan freigeben."}],
    }
    text = aufbereiten(zeile)["text"]
    assert "\n\n@emil @lina: Bitte den Plan freigeben.\n\n" in text
    assert text.index("@emil @lina") < text.index("<!-- schwabencode:v1")


def test_ohne_benachrichtigung_keine_erwaehnung(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a)
    with sp.ereignis():
        _kommentar(sp, a, lauf)
    zeile = _zeile(lauf)
    assert "erwaehnung" not in zeile.nutzlast[KERN]
    assert "@emil" not in aufbereiten(zeile)["text"]


def test_erwaehnung_des_zweiten_ereignisses_nicht_in_der_zeile_des_ersten(
    sp: DjangoSpeicher,
) -> None:
    a = _bei(sp, "plan-freigabe")
    erster, zweiter = _lauf(sp, a, 1), _lauf(sp, a, 2)
    with sp.ereignis():
        _kommentar(sp, a, erster)
    with sp.ereignis():  # nur eine Benachrichtigung, keine eigene Kommentarzeile
        sp.benachrichtigung_anlegen(a.id, FREIGABE)
    assert "erwaehnung" not in _zeile(erster).nutzlast[KERN]
    with sp.ereignis():
        _kommentar(sp, a, zweiter)
        sp.benachrichtigung_anlegen(a.id, FREIGABE)
    assert "erwaehnung" not in _zeile(erster).nutzlast[KERN]
    assert _zeile(zweiter).nutzlast[KERN]["erwaehnung"]["nutzer"] == ["emil", "lina"]


def test_abgelehntes_ereignis_hinterlaesst_keine_erwaehnung(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "plan-freigabe")
    lauf = _lauf(sp, a)
    with pytest.raises(Absicht), sp.ereignis():
        _kommentar(sp, a, lauf)
        sp.benachrichtigung_anlegen(a.id, FREIGABE)
        raise Absicht
    assert not Outbox.objects.filter(lauf_id=lauf.id).exists()
    # Auch die Merker sind leer: das nächste Ereignis erbt die Empfänger nicht.
    with sp.ereignis():
        _kommentar(sp, a, lauf)
    assert "erwaehnung" not in _zeile(lauf).nutzlast[KERN]


def test_stoerung_wird_nicht_erwaehnt(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a)
    with sp.ereignis():
        _kommentar(sp, a, lauf)
        sp.benachrichtigung_anlegen(a.id, Benachrichtigung("stoerung", Rolle.LESER, "kaputt"))
    assert "erwaehnung" not in _zeile(lauf).nutzlast[KERN]


def test_hinweis_zum_merge_ohne_pruefung_nennt_die_leitung(sp: DjangoSpeicher) -> None:
    """Über den Dienst: `pr_gemergt` außerhalb von `pull-request` meldet `entscheidung_offen`
    an P+ und schreibt danach den Hinweis „pausiert“, der die Erwähnung trägt."""
    a = _bei(sp, "umsetzung", kopf_commit=KOPF, pr_nr=7)
    uebergabe.ereignis_an_kern(
        EreignisReaktion(a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "pr_nr": 7})
    )
    (zeile,) = Outbox.objects.filter(aufgabe_id=a.id, nutzlast__hinweis="pausiert")
    assert zeile.nutzlast[KERN]["erwaehnung"]["nutzer"] == ["lina"]
    text = aufbereiten(zeile)["text"]
    assert "@lina: Merge ohne abgeschlossene Prüfung" in text
    assert text.index("@lina") < text.index("<!-- schwabencode:v1")
    # 04 §5 Z.115: der Abgleich ist Programm, kein `@abgleich`.
    assert "**Von:** Programm" in text and "@abgleich" not in text


def test_aufforderung_je_art_ohne_text(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "entscheidungen")
    lauf = _lauf(sp, a)
    with sp.ereignis():
        _kommentar(sp, a, lauf)
        sp.benachrichtigung_anlegen(a.id, Benachrichtigung("entscheidung_offen", Rolle.LEITUNG))
    assert "\n\n@lina: Bitte Entscheidungen treffen.\n\n" in aufbereiten(_zeile(lauf))["text"]
