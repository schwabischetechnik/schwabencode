# SPDX-License-Identifier: EUPL-1.2
"""Die Übergabestelle `forgejo.uebergabe.ereignis_an_kern` am echten Speicher (W4c, A420).

Je Ereignis aus 04 §6 und §9: die Wirkung am Zustand, die zweite Zustellung desselben Ereignisses
(Abgleich nach verlorener Antwort) ändert nichts mehr, eine Ablehnung des Dienstes wird
protokolliert und ändert nichts. Gegen PostgreSQL."""

import logging
from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern import git
from schwabencode_kern.dienst import SpiegelNichtBereit
from schwabencode_kern.forgejo import EreignisReaktion
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo import uebergabe
from schwabencode_web.forgejo.aufbereitung import aufbereiten
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.laeufe import platz
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.spiegel import Ursprung
from tests.kern.pruefungen.test_kuerzen_geschwaerzt import ADRESSE, PASSWORT

pytestmark = pytest.mark.db

ANNA = "anna"
KOPF = "a" * 40
NEUER_KOPF = "b" * 40
MERGE = "c" * 40


@pytest.fixture
def sp(db: None) -> DjangoSpeicher:
    p = fabrik.projekt(eingerichtet_am=timezone.now())
    fabrik.nutzer(ANNA)
    return DjangoSpeicher(p)


def _bei(sp: DjangoSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    kw.setdefault("issue_nr", 5)
    return sp.aufgabe_neu(
        Aufgabe(id=0, schritt=schritt, angelegt_von=ANNA, projekt=sp.projektzeile.kurz, **kw)
    )


def _pr_im_ergebnis(sp: DjangoSpeicher, **kw: Any) -> Aufgabe:
    """A1007: Der Lauf im Ergebnis hat `Aufgabe.pr_nr` gesetzt (10 §1 Z.15)."""
    kw.setdefault("pr_nr", 42)
    a = _bei(sp, "pull-request", kopf_commit=KOPF, **kw)
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="pull-request",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.durchgang,
            nummer=1,
            ausgabe=voll("pull-request", pr_nr=42),
        )
    )
    return a


def _bild(sp: DjangoSpeicher, aufgabe_id: int) -> tuple[Any, ...]:
    """Alles, was ein Ereignis an der Aufgabe ändern kann."""
    a = sp.aufgabe_lesen(aufgabe_id)
    laeufe = tuple((x.id, x.schritt, x.zustand) for x in sp.laeufe(aufgabe_id))
    zeilen = Outbox.objects.filter(aufgabe_id=aufgabe_id).count()
    return (a, laeufe, zeilen)


def _zweimal(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture, ereignis: EreignisReaktion, grund: str
) -> tuple[Any, Any, Any]:
    """Zweimal zugestellt: Die zweite Zustellung lehnt der Kern mit `grund` ab (A446), und es
    gibt keinen Fehler, den `ereignis_an_kern` nur protokolliert hätte."""
    vorher = _bild(sp, ereignis.aufgabe_id)
    uebergabe.ereignis_an_kern(ereignis)
    nach_erstem = _bild(sp, ereignis.aufgabe_id)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(ereignis)
    assert f"abgelehnt: {grund}" in caplog.text
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)
    return vorher, nach_erstem, _bild(sp, ereignis.aufgabe_id)


# --- issue_geschlossen (04 §9, 03 Z.232) -------------------------------------------------------


def test_issue_geschlossen_pausiert_die_aufgabe(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "triage")
    uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {}))
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.zustand, neu.pause_grund) == (AufgabeZustand.PAUSIERT, "issue_geschlossen")
    hinweise = Outbox.objects.filter(aufgabe_id=a.id, nutzlast__hinweis="pausiert")
    assert hinweise.count() == 1


def test_issue_geschlossen_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "triage")
    ereignis = EreignisReaktion(a.id, "issue_geschlossen", {})
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Die Aufgabe ist nicht aktiv")
    assert erst != vorher and zweit == erst


def test_issue_geschlossen_abgelehnt_wird_protokolliert(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "triage", zustand=AufgabeZustand.ABGESCHLOSSEN)
    vorher = _bild(sp, a.id)
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {}))
    assert _bild(sp, a.id) == vorher
    assert "abgelehnt" in caplog.text and "nicht aktiv" in caplog.text


# --- pr_gemergt (04 §9, 03 §5 Z.132) -----------------------------------------------------------


def test_pr_gemergt_nimmt_den_pr_lauf_an(sp: DjangoSpeicher) -> None:
    a = _pr_im_ergebnis(sp)
    uebergabe.ereignis_an_kern(
        EreignisReaktion(a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "kopf": KOPF, "pr_nr": 42})
    )
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.merge_commit, neu.pr_nr) == (MERGE, 42)
    assert neu.schritt != "pull-request"
    (pr,) = [x for x in sp.laeufe(a.id) if x.schritt == "pull-request"]
    assert pr.zustand is LaufZustand.ANGENOMMEN


def test_pr_gemergt_ohne_kopf_pausiert(sp: DjangoSpeicher) -> None:
    """A1002: Ein Ereignis ohne `kopf` (festgehalten vor diesem Stand, A451) ist nicht lesbar."""
    a = _pr_im_ergebnis(sp)
    uebergabe.ereignis_an_kern(
        EreignisReaktion(a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "pr_nr": 42})
    )
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.zustand, neu.pause_grund, neu.merge_commit) == (
        AufgabeZustand.PAUSIERT,
        "merge_ohne_pruefung",
        MERGE,
    )


def test_pr_gemergt_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _pr_im_ergebnis(sp)
    ereignis = EreignisReaktion(
        a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "kopf": KOPF, "pr_nr": 42}
    )
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Merge schon bekannt")
    assert erst != vorher and zweit == erst


def test_merge_ohne_pruefung_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    # A1007: Der Merge ist der des PR der Aufgabe (`pr_nr` 42), nur außerhalb von pull-request.
    a = _bei(sp, "umsetzung", kopf_commit=KOPF, pr_nr=42)
    ereignis = EreignisReaktion(a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "pr_nr": 42})
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Nichts zu tun")
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.zustand, neu.pause_grund) == (AufgabeZustand.PAUSIERT, "merge_ohne_pruefung")
    assert erst != vorher and zweit == erst


def test_pr_gemergt_ohne_pr_lauf_abgelehnt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=42)  # A1007: Nummer gebunden
    vorher = _bild(sp, a.id)
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(
            EreignisReaktion(
                a.id, "pr_gemergt", {"merge_commit_sha": MERGE, "kopf": KOPF, "pr_nr": 42}
            )
        )
    assert _bild(sp, a.id) == vorher
    assert "Kein Pull-Request-Lauf im Ergebnis" in caplog.text


# --- pr_geschlossen (04 §9) --------------------------------------------------------------------


def test_pr_geschlossen_weist_den_pr_lauf_zurueck(sp: DjangoSpeicher) -> None:
    a = _pr_im_ergebnis(sp)
    uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "pr_geschlossen", {"pr_nr": 42}))
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.zustand, neu.pause_grund) == (AufgabeZustand.PAUSIERT, "pr_geschlossen")
    (pr,) = [x for x in sp.laeufe(a.id) if x.schritt == "pull-request"]
    assert pr.zustand is LaufZustand.ZURUECKGEWIESEN


def test_pr_geschlossen_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _pr_im_ergebnis(sp)
    ereignis = EreignisReaktion(a.id, "pr_geschlossen", {"pr_nr": 42})
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Die Aufgabe ist nicht aktiv")
    assert erst != vorher and zweit == erst


def test_pr_geschlossen_ausserhalb_des_pr_schritts_abgelehnt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "umsetzung", pr_nr=42)  # A1007: Nummer gebunden, geprüft wird der Schritt
    vorher = _bild(sp, a.id)
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "pr_geschlossen", {"pr_nr": 42}))
    assert _bild(sp, a.id) == vorher
    assert "Kein Pull-Request-Schritt" in caplog.text


# --- pr_kopf_geaendert (04 §9) -----------------------------------------------------------------


def test_pr_kopf_geaendert_beginnt_neuen_durchgang(sp: DjangoSpeicher) -> None:
    a = _pr_im_ergebnis(sp)
    uebergabe.ereignis_an_kern(
        EreignisReaktion(a.id, "pr_kopf_geaendert", {"kopf": NEUER_KOPF, "pr_nr": 42})
    )
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.schritt, neu.kopf_commit, neu.durchgang) == ("pruefungen", NEUER_KOPF, 1)


def test_pr_kopf_geaendert_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _pr_im_ergebnis(sp)
    ereignis = EreignisReaktion(a.id, "pr_kopf_geaendert", {"kopf": NEUER_KOPF, "pr_nr": 42})
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Kein Pull-Request-Schritt")
    assert erst != vorher and zweit == erst


def test_pr_kopf_unveraendert_abgelehnt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _pr_im_ergebnis(sp)
    vorher = _bild(sp, a.id)
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(
            EreignisReaktion(a.id, "pr_kopf_geaendert", {"kopf": KOPF, "pr_nr": 42})
        )
    assert _bild(sp, a.id) == vorher
    assert "Der Kopf ist unverändert" in caplog.text


# --- issue_anlegen_gescheitert (04 §6): angeschlossen in W4e (A447, A673) ----------------------


def test_issue_anlegen_gescheitert_pausiert_die_aufgabe(sp: DjangoSpeicher) -> None:
    a = _bei(sp, "triage", issue_nr=None)
    fehler = uebergabe.ereignis_an_kern(
        EreignisReaktion(a.id, "issue_anlegen_gescheitert", {"fehler": "422"})
    )
    assert fehler is None
    neu = sp.aufgabe_lesen(a.id)
    assert (neu.zustand, neu.pause_grund) == (AufgabeZustand.PAUSIERT, "issue_anlegen_gescheitert")
    (hinweis,) = Outbox.objects.filter(aufgabe_id=a.id, nutzlast__hinweis="pausiert")
    # 04 §5 Z.115, A450: Der Versand ist Programm, kein `@outbox` (Kalt-Review W4e).
    text = aufbereiten(hinweis)["text"]
    assert "**Von:** Programm" in text and "@outbox" not in text


def test_issue_anlegen_gescheitert_zweimal_zugestellt(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "triage", issue_nr=None)
    ereignis = EreignisReaktion(a.id, "issue_anlegen_gescheitert", {"fehler": "422"})
    vorher, erst, zweit = _zweimal(sp, caplog, ereignis, "Die Aufgabe ist nicht aktiv")
    assert erst != vorher and zweit == erst


def test_fehler_eines_ereignisses_wird_protokolliert_und_wirft_nicht(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "triage")
    with caplog.at_level(logging.ERROR, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(EreignisReaktion(a.id + 1000, "issue_geschlossen", {}))
    assert "gescheitert" in caplog.text
    uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {}))
    assert sp.aufgabe_lesen(a.id).zustand is AufgabeZustand.PAUSIERT


def test_rueckgabe_nur_bei_ausnahme_ein_fehlertext(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    """Der Abgleich hält nur ein gescheitertes Ereignis fest (A451): Eine Ausnahme ergibt den
    Fehlertext, Erfolg und `Abgelehnt` (fachlich endgültig) ergeben `None`."""
    a = _bei(sp, "triage")
    fehler = uebergabe.ereignis_an_kern(EreignisReaktion(a.id + 1000, "issue_geschlossen", {}))
    assert fehler is not None and fehler.startswith("DoesNotExist: ")
    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {})) is None
    assert sp.aufgabe_lesen(a.id).zustand is AufgabeZustand.PAUSIERT, "zugestellt"
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {})) is None
    assert "abgelehnt" in caplog.text
    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_umbenannt", {})) is None


def test_unbekanntes_ereignis_aendert_nichts(
    sp: DjangoSpeicher, caplog: pytest.LogCaptureFixture
) -> None:
    a = _bei(sp, "triage")
    vorher = _bild(sp, a.id)
    with caplog.at_level(logging.WARNING, logger=uebergabe.__name__):
        uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_umbenannt", {}))
    assert _bild(sp, a.id) == vorher
    assert "unbekannt" in caplog.text


RUECKBLICK = ".schwabencode/schritte/rueckblick/schritt.toml"


def _merge_aufbau(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> tuple[DjangoSpeicher, Aufgabe, EreignisReaktion]:
    """Der Merge führt nach `rueckblick`, dessen Definition der Dienst im Spiegel liest (A1576)."""
    monkeypatch.setattr(platz, "KENNUNGEN", platz.KENNUNGEN | {"rueckblick"})
    planspiegel.commit(RUECKBLICK, "[modell]\ntemperatur = 0.4")
    sp = DjangoSpeicher(fabrik.projekt(hauptzweig="main", eingerichtet_am=timezone.now()))
    fabrik.nutzer(ANNA)
    a = _pr_im_ergebnis(sp)
    daten = {"merge_commit_sha": MERGE, "kopf": KOPF, "pr_nr": 42}
    return sp, a, EreignisReaktion(a.id, "pr_gemergt", daten)


@pytest.mark.django_db
@pytest.mark.echter_spiegel
def test_merge_erreicht_den_rueckblick_wenn_der_spiegel_bereit_ist(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    """Positivkontrolle zu T2: derselbe Aufbau ohne die Patchung von `commit_aufloesen`."""
    sp, a, ereignis = _merge_aufbau(monkeypatch, planspiegel)
    assert uebergabe.ereignis_an_kern(ereignis) is None
    assert sp.aufgabe_lesen(a.id).schritt == "rueckblick"


@pytest.mark.django_db
@pytest.mark.echter_spiegel
def test_pr_gemergt_bei_nicht_bereitem_spiegel_geht_nicht_verloren(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung, caplog: pytest.LogCaptureFixture
) -> None:
    """A1578: Fehlt der Hauptzweig im Spiegel, kommt ein Text zurück (der Abgleich hält das
    Ereignis fest), kein `None`. Als Unterklasse von `Abgelehnt` verschwände es still. WARNING
    ohne Traceback."""
    sp, a, ereignis = _merge_aufbau(monkeypatch, planspiegel)
    monkeypatch.setattr(git, "commit_aufloesen", lambda zugang, ref: None)
    with caplog.at_level(logging.INFO, logger=uebergabe.__name__):
        fehler = uebergabe.ereignis_an_kern(ereignis)
    assert fehler is not None and "Spiegel nicht bereit" in fehler
    meldungen = [r for r in caplog.records if r.name == uebergabe.__name__]
    assert [r.levelno for r in meldungen] == [logging.WARNING]
    assert meldungen[0].exc_info is None
    neu = sp.aufgabe_lesen(a.id)
    assert neu.schritt == "pull-request" and not neu.merge_commit, "nichts übernommen"


class _Scheitert:
    """Ein Dienst, dessen `issue_geschlossen` mit `fehler` endet."""

    def __init__(self, fehler: Exception) -> None:
        self._fehler = fehler

    def issue_geschlossen(self, aufgabe_id: int) -> None:
        raise self._fehler


@pytest.mark.parametrize(
    "fehler",
    [SpiegelNichtBereit(ADRESSE), RuntimeError(f"Zugang {ADRESSE}")],
    ids=["spiegel-nicht-bereit", "programmfehler"],
)
def test_uebergabe_schwaerzt_den_rueckgabetext(
    sp: DjangoSpeicher, monkeypatch: pytest.MonkeyPatch, fehler: Exception
) -> None:
    """B-S1 (A1579): Der Text geht in Störung und Abgleichstand, also geschwärzt (nie roh)."""
    a = _bei(sp, "triage")
    monkeypatch.setattr(uebergabe.speicher, "dienst_fuer", lambda projekt: _Scheitert(fehler))
    text = uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "issue_geschlossen", {}))
    assert text is not None and GESCHWAERZT in text
    assert PASSWORT not in text and ADRESSE not in text
