# SPDX-License-Identifier: EUPL-1.2
"""K8h, letzte Nacharbeit nach Codex c4bb641 (V-15), Befund 5, gegen PostgreSQL.

Liefert Forgejo auf den Abruf von PR 8 eine Antwort mit einer anderen Nummer, ist diese Antwort
nicht die von PR 8. Sie wird behandelt wie ein nicht lesbarer PR (A433, Leitstand V-15): Störung
an die Admins, kein Ereignis für die Aufgabe, die Runde des Projekts zählt nicht als Fehler, und
die übrigen PRs derselben Runde werden gelesen."""

from typing import Any

import httpx
import pytest

from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo.models import Abgleichstand
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.web_forgejo import Aufbau, aufbau_mit_aufzeichnung, repo_pfad

pytestmark = pytest.mark.db

KOPF = "k" * 40


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


def _gemergt(nummer: object, merge: str) -> dict[str, Any]:
    return {
        "number": nummer,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": merge,
        "head": {"sha": KOPF},
    }


def _liest(aufbau: Aufbau, nr: int, antwort: dict[str, Any]) -> None:
    pfad = f"{repo_pfad(aufbau.projekt)}/pulls/{nr}"
    aufbau.schein.wenn("GET", pfad, lambda r: httpx.Response(200, json=antwort))


@pytest.mark.parametrize("nummer", [7, None, True, "8"], ids=["7", "fehlt", "true", "text"])
def test_b5_antwort_mit_anderer_nummer_wird_nicht_zugestellt(
    aufbau: Aufbau, nummer: object
) -> None:
    """Codex c4bb641 5: Abruf von PR 8, Antwort `number = 7` mit `merge_commit_sha = M7`.
    c4bb641 stellte `pr_gemergt(pr_nr = 8)` mit M7 zu. Bedingung (iii) des Leitstands: Die Runde
    ist FERTIG, nicht FEHLER, und PR 31 einer anderen Aufgabe derselben Runde wird gelesen."""
    falsch = aufbau.aufgabe(issue_nr=1, pr_nr=8, schritt="pull-request", kopf_commit=KOPF)
    richtig = aufbau.aufgabe(issue_nr=2, pr_nr=31, schritt="pull-request", kopf_commit=KOPF)
    antwort = _gemergt(7, "m7") if nummer == 7 else {**_gemergt(8, "m7"), "number": nummer}
    if nummer is None:
        del antwort["number"]
    _liest(aufbau, 8, antwort)
    _liest(aufbau, 31, _gemergt(31, "m31"))

    assert aufbau.abgleich() == dienste.FERTIG

    assert [(e.aufgabe_id, e.ereignis, dict(e.daten)) for e in aufbau.ereignisse] == [
        (richtig.pk, "pr_gemergt", {"merge_commit_sha": "m31", "kopf": KOPF, "pr_nr": 31})
    ]
    assert Abgleichstand.objects.get().fehler_in_folge == 0
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.projekt_admin, ereignis="stoerung")
    assert f"PR #8 der Aufgabe #{falsch.pk}" in meldung.text


def test_b5_antwort_mit_angefragter_nummer_wird_zugestellt(aufbau: Aufbau) -> None:
    """Gegenprobe: dieselbe Lage mit `number = 8` stellt den Merge von PR 8 zu, ohne Störung."""
    a = aufbau.aufgabe(issue_nr=1, pr_nr=8, schritt="pull-request", kopf_commit=KOPF)
    _liest(aufbau, 8, _gemergt(8, "m8"))

    assert aufbau.abgleich() == dienste.FERTIG

    assert [(e.aufgabe_id, e.ereignis, dict(e.daten)) for e in aufbau.ereignisse] == [
        (a.pk, "pr_gemergt", {"merge_commit_sha": "m8", "kopf": KOPF, "pr_nr": 8})
    ]
    assert not Benachrichtigung.objects.filter(ereignis="stoerung").exists()


def test_b5_stoerungstext_traegt_keinen_wert_aus_der_antwort(
    aufbau: Aufbau, caplog: pytest.LogCaptureFixture
) -> None:
    """Codex 7efe118 1, Regel 6 (01 §8): Der Störungstext nennt Feld und Typ der Antwortnummer,
    nicht ihren Wert. Ein verschachtelter Marker in `number` erreicht weder die Benachrichtigung
    noch das Protokoll. Die Runde bleibt FERTIG, PR 31 wird gelesen."""
    caplog.set_level("WARNING", logger=dienste.logger.name)
    marker = "Kiefernhainweg"
    falsch = aufbau.aufgabe(issue_nr=1, pr_nr=8, schritt="pull-request", kopf_commit=KOPF)
    richtig = aufbau.aufgabe(issue_nr=2, pr_nr=31, schritt="pull-request", kopf_commit=KOPF)
    _liest(aufbau, 8, {**_gemergt(8, "m7"), "number": {"feld": marker}})
    _liest(aufbau, 31, _gemergt(31, "m31"))

    assert aufbau.abgleich() == dienste.FERTIG

    assert [(e.aufgabe_id, e.ereignis, dict(e.daten)) for e in aufbau.ereignisse] == [
        (richtig.pk, "pr_gemergt", {"merge_commit_sha": "m31", "kopf": KOPF, "pr_nr": 31})
    ]
    meldung = Benachrichtigung.objects.get(nutzer=aufbau.projekt_admin, ereignis="stoerung")
    assert f"PR #8 der Aufgabe #{falsch.pk}" in meldung.text
    assert not [b.text for b in Benachrichtigung.objects.all() if marker in b.text]
    protokoll = [r.getMessage() for r in caplog.records if r.name == dienste.logger.name]
    # Positivkontrolle: Die Warnung zu PR 8 steht im Protokoll, sonst wäre die Prüfung blind.
    assert [z for z in protokoll if f"PR #8 der Aufgabe #{falsch.pk}" in z]
    assert not [z for z in protokoll if marker in z]


def test_mutant_b5_ohne_nummernvergleich_ist_rot(
    aufbau: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutant: `_pr_lesen` ohne Vergleich der Antwortnummer (Stand c4bb641). Der Merge von PR 7
    wird als `pr_gemergt(pr_nr = 8)` zugestellt → AssertionError."""

    def ohne_vergleich(f: Any, repo: Any, projekt: Any, a: Any) -> tuple[int, int, Any]:
        assert a.pr_nr is not None
        return a.pk, a.pr_nr, f.pr_lesen(repo, a.pr_nr)

    monkeypatch.setattr(dienste, "_pr_lesen", ohne_vergleich)
    with pytest.raises(AssertionError):
        test_b5_antwort_mit_anderer_nummer_wird_nicht_zugestellt(aufbau, 7)
