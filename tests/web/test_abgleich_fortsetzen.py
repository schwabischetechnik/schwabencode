# SPDX-License-Identifier: EUPL-1.2
"""K8d C6, Punkt 4 (plan.md 4 mit R14, A712, A446): Nach `fortsetzen` hängt die Aufgabe nicht
wieder in der Pause, solange `issue_oeffnen` noch in der Outbox steht.

Ablauf: Issue zu → Abgleich → pausiert; `fortsetzen` → `issue_oeffnen` offen; Abgleich mit noch
geschlossenem Issue → bleibt aktiv; senden; Abgleich mit offenem Issue → aktiv, keine neue Zeile,
kein Ereignis. Dazu: Ist `issue_oeffnen` gescheitert, pausiert ein geschlossenes Issue wieder."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Akteur
from schwabencode_kern.zustand import Rolle
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.forgejo import dienste, uebergabe
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen.web_forgejo import Aufbau, aufbau_mit_aufzeichnung
from tests.web.test_forgejo_abgleich import _forgejo_liest, _issue

pytestmark = pytest.mark.db

# Die echte Übergabestelle, gebunden vor der Aufzeichnung der Fixture `aufbau`.
_ZUSTELLEN_ECHT = uebergabe.ereignis_an_kern
LEITUNG = Akteur(Rolle.LEITUNG)


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


def _abgleich(aufbau: Aufbau, *, offen: bool) -> list[tuple[int, str]]:
    """Ein Abgleich im nächsten Takt; gibt die dabei neu aufgezeichneten Ereignisse zurück."""
    aufbau.uhr.vor(60)
    vorher = len(aufbau.ereignisse)
    _forgejo_liest(aufbau, issues=[_issue(5, "x", offen=offen)])
    assert aufbau.abgleich() == dienste.FERTIG  # der Lauf fand statt (Review K8d C6)
    return [(e.aufgabe_id, e.ereignis) for e in aufbau.ereignisse[vorher:]]


def _pausiert_und_fortgesetzt(aufbau: Aufbau) -> tuple[Aufgabe, Outbox]:
    aufgabe = aufbau.aufgabe(issue_nr=5)
    assert _abgleich(aufbau, offen=False) == [(aufgabe.pk, "issue_geschlossen")]
    assert _ZUSTELLEN_ECHT(aufbau.ereignisse[-1]) is None
    aufgabe.refresh_from_db()
    assert (aufgabe.zustand, aufgabe.pause_grund) == ("pausiert", "issue_geschlossen")
    assert Outbox.objects.filter(aufgabe=aufgabe, nutzlast__hinweis="pausiert").exists()
    speicher.dienst_fuer(aufbau.projekt).fortsetzen(LEITUNG, aufgabe.pk, "anna")
    (oeffnen,) = Outbox.objects.filter(aufgabe=aufgabe, aktion="issue_oeffnen")
    assert oeffnen.zustand == "offen"
    aufgabe.refresh_from_db()
    assert aufgabe.zustand == "aktiv"
    return aufgabe, oeffnen


def _zeilen(aufgabe: Any) -> list[int]:
    return list(Outbox.objects.filter(aufgabe=aufgabe).order_by("pk").values_list("pk", flat=True))


def test_fortsetzen_haengt_nicht_am_noch_geschlossenen_issue(aufbau: Aufbau) -> None:
    aufgabe, oeffnen = _pausiert_und_fortgesetzt(aufbau)
    # Forgejo hat das Issue noch nicht wieder geöffnet: kein neues `issue_geschlossen`.
    assert _abgleich(aufbau, offen=False) == []
    aufgabe.refresh_from_db()
    assert aufgabe.zustand == "aktiv"
    # Gesendet: Das Issue ist offen. Aktiv, keine neue Zeile, kein Ereignis.
    Outbox.objects.filter(pk=oeffnen.pk).update(zustand="gesendet")
    zeilen = _zeilen(aufgabe)
    assert _abgleich(aufbau, offen=True) == []
    aufgabe.refresh_from_db()
    assert aufgabe.zustand == "aktiv"
    assert _zeilen(aufgabe) == zeilen


@pytest.mark.parametrize("zustand", ["gesendet", "gescheitert"])
def test_ohne_offenes_wiederoeffnen_pausiert_ein_geschlossenes_issue(
    aufbau: Aufbau, zustand: str
) -> None:
    """A712: Ist `issue_oeffnen` gesendet und das Issue trotzdem zu, hat ein Mensch es wieder
    geschlossen; ist es gescheitert, bleibt das Issue zu. Beides ist wieder `issue_geschlossen`."""
    aufgabe, oeffnen = _pausiert_und_fortgesetzt(aufbau)
    Outbox.objects.filter(pk=oeffnen.pk).update(zustand=zustand)
    assert _abgleich(aufbau, offen=False) == [(aufgabe.pk, "issue_geschlossen")]
