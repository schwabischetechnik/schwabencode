# SPDX-License-Identifier: EUPL-1.2
"""Fix-Runde 2c-2: Die Lesewege W1 bis W3 gehen über `spiegel_zugang` (A1624, A1568).

- Spion: Im web-Prozess entschlüsselt keiner der drei Wege ein Geheimnis (Schlagbaum, 01 §8).
  Die Positivkontrolle zeigt, dass derselbe Aufbau mit dem alten Zugang gezählt wird.
- `spiegel_zugang`: ein im Kern ungültiges `kurz` oder `hauptzweig` ist eine `ProjektLadefehler`
  mit festem Text (Projekt und Feldname, nie der Wert).
- Webweg je W1 bis W3: Antwort 4xx statt 500, die Störung für die Admins entsteht (`_meldend`)."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern import git
from schwabencode_kern.dienst import ProjektLadefehler, SpiegelNichtBereit
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.laeufe import spiegel
from schwabencode_web.projekte import einrichtung
from schwabencode_web.projekte.geheimnisse import EntschluesselnInWeb
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.uebersicht import neue_aufgabe
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.schlagbaum import Spion, verbotene_versuche, web_prozess  # noqa: F401 (Fixtures)
from tests.hilfen.web_seiten import Besetzung
from tests.web.handlung_hilfen import aufgabe, bereit, senden, text, version

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]

UNGUELTIG = [
    pytest.param({"kurz": "-ab"}, "kurz", id="kurz"),
    pytest.param({"hauptzweig": "feature+x"}, "hauptzweig", id="hauptzweig"),
    pytest.param({"kurz": "-ab", "hauptzweig": "feature+x"}, "kurz, hauptzweig", id="beide"),
]


# --- spiegel_zugang ----------------------------------------------------------------------------


@pytest.mark.parametrize(("werte", "felder"), UNGUELTIG)
def test_ungueltige_angabe_ist_projektladefehler_mit_festem_text(
    werte: dict[str, str], felder: str
) -> None:
    """A1624, A1625: Die Klasse ist genau `ProjektLadefehler` (nur sie löst die Störung aus), keine
    `SpiegelNichtBereit`. Der Text nennt Projekt und Feldname, nie den Wert."""
    projekt = fabrik.projekt(**werte)
    with pytest.raises(ProjektLadefehler) as info:
        einrichtung.spiegel_zugang(projekt)
    assert type(info.value) is ProjektLadefehler
    assert not isinstance(info.value, SpiegelNichtBereit)
    assert str(info.value) == f"Projekt {projekt.name}: ungültige Angabe {felder}"
    for wert in werte.values():
        assert wert not in str(info.value)
    assert isinstance(info.value.__cause__, ValueError)


def test_gueltige_angabe_gibt_den_lesezugang(tmp_path: Any) -> None:
    projekt = fabrik.projekt(hauptzweig="main")
    zugang = einrichtung.spiegel_zugang(projekt)
    assert isinstance(zugang, git.Spiegelzugang)
    assert (zugang.projekt_id, zugang.hauptzweig) == (projekt.kurz, "main")


def test_nur_valueerror_wird_gewandelt(monkeypatch: pytest.MonkeyPatch) -> None:
    """A1627: Ein anderer Fehler beim Bau des Zugangs ist ein Programmfehler und geht roh weiter."""

    def kaputt(**_kw: Any) -> git.Spiegelzugang:
        raise KeyError("programmfehler")

    monkeypatch.setattr(git, "Spiegelzugang", kaputt)
    with pytest.raises(KeyError):
        einrichtung.spiegel_zugang(fabrik.projekt())


# --- Spion: kein Geheimnis im web-Prozess ------------------------------------------------------


def _w1_neu(p: Projekt, _mp: pytest.MonkeyPatch) -> object:
    return spiegel.definitionsordner(p)


def _w1_alt(p: Projekt, mp: pytest.MonkeyPatch) -> object:
    mp.setattr(einrichtung, "spiegel_zugang", einrichtung.git_zugang)
    return spiegel.definitionsordner(p)


def _w2_neu(p: Projekt, _mp: pytest.MonkeyPatch) -> object:
    return handumsetzung.planbefehle(p)


def _w2_alt(p: Projekt, mp: pytest.MonkeyPatch) -> object:
    mp.setattr(handumsetzung, "lesezugang_fuer", einrichtung.git_zugang)
    return handumsetzung.planbefehle(p)


def _w3_neu(p: Projekt, _mp: pytest.MonkeyPatch) -> object:
    return spiegel.spiegel_hauptzweig(p)


def _w3_alt(p: Projekt, _mp: pytest.MonkeyPatch) -> object:
    return spiegel.spiegel_hauptzweig(p, lesezugang_fuer=einrichtung.git_zugang)


# Weg: (neuer Aufruf, Aufruf mit dem alten Zugang, Ausnahme, wenn der Hauptzweig im Spiegel fehlt)
WEGE: dict[str, tuple[Callable[..., object], Callable[..., object], type[Exception]]] = {
    "W1": (_w1_neu, _w1_alt, git.GitFehler),
    "W2": (_w2_neu, _w2_alt, SpiegelNichtBereit),
    "W3": (_w3_neu, _w3_alt, git.GitFehler),
}


@pytest.mark.parametrize("weg", sorted(WEGE))
def test_lesewege_entschluesseln_im_web_prozess_nichts(
    weg: str,
    monkeypatch: pytest.MonkeyPatch,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """Der Hauptzweig fehlt im Spiegel: der Aufruf ist über den Zugang hinaus gelaufen und hat
    dennoch kein Geheimnis angefasst."""
    monkeypatch.setattr(git, "commit_aufloesen", lambda zugang, ref: None)
    projekt = fabrik.projekt(hauptzweig="main")
    neu, _alt, erwartet = WEGE[weg]
    with pytest.raises(erwartet):
        neu(projekt, monkeypatch)
    assert verbotene_versuche.versuche == 0


@pytest.mark.parametrize("weg", sorted(WEGE))
def test_positivkontrolle_der_alte_zugang_wird_gezaehlt(
    weg: str,
    monkeypatch: pytest.MonkeyPatch,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """Derselbe Aufbau mit `git_zugang` stößt an den Schlagbaum: der Spion zählt. Ohne diese Probe
    wäre `versuche == 0` oben auch bei einem blinden Spion grün."""
    monkeypatch.setattr(git, "commit_aufloesen", lambda zugang, ref: None)
    projekt = fabrik.projekt(hauptzweig="main")
    _neu, alt, _erwartet = WEGE[weg]
    with pytest.raises(EntschluesselnInWeb):
        alt(projekt, monkeypatch)
    assert verbotene_versuche.versuche >= 1


# --- Webweg: 4xx statt 500, Störung für die Admins ---------------------------------------------


def _ohne(monkeypatch: pytest.MonkeyPatch, *, w1: bool, w2: bool) -> None:
    """Stellt die beiden anderen Wege ab, damit nur der geprüfte Weg an den Zugang kommt."""
    if w1:
        monkeypatch.setattr(spiegel, "definitionsordner", lambda p: None)
    if w2:
        monkeypatch.setattr(handumsetzung, "planbefehle", lambda p: None)


def _pruefen(
    antwort: Any, b: Besetzung, felder: str, werte: dict[str, str], status: int = 409
) -> None:
    fest = f"Projekt {b.projekt.name}: ungültige Angabe {felder}"
    assert antwort.status_code == status
    assert fest in text(antwort)
    meldung = Benachrichtigung.objects.get(ereignis="stoerung", projekt=b.projekt)
    assert fest in meldung.text
    for wert in werte.values():
        assert wert not in meldung.text
    if "hauptzweig" in werte:  # `kurz` steht rechtmäßig in jeder Adresse der Seite
        assert werte["hauptzweig"] not in text(antwort)


def _hand(
    monkeypatch: pytest.MonkeyPatch, werte: dict[str, str], schritt: str
) -> tuple[Besetzung, KernAufgabe, Any]:
    b = bereit(monkeypatch, **werte)
    a = aufgabe(b, schritt)
    daten = sf.formdaten(sf.formschema_fuer(schritt), voll(schritt))
    return b, a, {**daten, "erwartete_version": str(version(a))}


@pytest.mark.parametrize(("werte", "felder"), UNGUELTIG)
def test_w1_aus_issue_ungueltige_angabe_ist_4xx_mit_stoerung(
    monkeypatch: pytest.MonkeyPatch, werte: dict[str, str], felder: str
) -> None:
    """R2 Befund 1 (ersetzt den Test zum unvollständigen Zugang): Anlegen aus einem Issue endet
    mit 400 (die Ansicht beantwortet jede Ablehnung so) und festem Text, es entsteht keine
    Aufgabe, und die Admins bekommen die Störung."""
    issue = {"title": "Zähler", "body": "Text", "state": "open", "pull_request": None}
    monkeypatch.setattr(neue_aufgabe.anschluss, "lesen", lambda projekt, nr: issue)
    _ohne(monkeypatch, w1=False, w2=True)
    b = bereit(monkeypatch, **werte)
    daten = {"nr": 12, "aktion": "uebernehmen"}
    antwort = senden(b, "entwickler", f"/p/{b.projekt.kurz}/aus-issue/", daten)
    _pruefen(antwort, b, felder, werte, status=400)  # `_antwort` der Ansicht: jede Ablehnung 400
    assert not Aufgabe.objects.filter(projekt=b.projekt).exists()


@pytest.mark.parametrize(("werte", "felder"), UNGUELTIG)
def test_w2_handformular_planentwurf_ungueltige_angabe_ist_4xx_mit_stoerung(
    monkeypatch: pytest.MonkeyPatch, werte: dict[str, str], felder: str
) -> None:
    _ohne(monkeypatch, w1=True, w2=False)
    b, a, daten = _hand(monkeypatch, werte, "planentwurf")
    vorher = version(a)
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/planentwurf/hand/"
    antwort = senden(b, "entwickler", url, daten)
    _pruefen(antwort, b, felder, werte)
    assert version(a) == vorher


@pytest.mark.parametrize(("werte", "felder"), UNGUELTIG)
def test_w3_handformular_plan_review_ungueltige_angabe_ist_4xx_mit_stoerung(
    monkeypatch: pytest.MonkeyPatch, werte: dict[str, str], felder: str
) -> None:
    _ohne(monkeypatch, w1=True, w2=True)
    b, a, daten = _hand(monkeypatch, werte, "plan-review")
    vorher = version(a)
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/plan-review/hand/"
    antwort = senden(b, "entwickler", url, daten)
    _pruefen(antwort, b, felder, werte)
    assert version(a) == vorher
