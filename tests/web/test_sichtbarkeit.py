"""Sichtbarkeit von Projekten (09 §2, E4, E27; Tests nach 09 §9).

Die Repo-Abfrage ist ein Schein (`tests/hilfen/web_seiten.py`), es geht keine Anfrage an Forgejo.
"""

from unittest import mock

import pytest
from django.core.cache import cache

from schwabencode_web import sichtbarkeit
from schwabencode_web.projekte.models import Rolle
from schwabencode_web.sichtbarkeit import AbfrageFehler, TokenUngueltig
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    ScheinInstanz,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _leerer_cache(db: None) -> None:
    cache.clear()


@pytest.fixture
def b() -> Besetzung:
    return besetzung()


def _einsetzen(
    monkeypatch: pytest.MonkeyPatch,
    instanz: ScheinInstanz | None = None,
    ergebnis: bool = True,
    fehler: Exception | None = None,
) -> ScheinAbfrage:
    abfrage = ScheinAbfrage(ergebnis=ergebnis, fehler=fehler)
    schein_einsetzen(monkeypatch, abfrage, instanz)
    return abfrage


def _schluessel(b: Besetzung, wer: str) -> tuple[str, str]:
    n = b.nutzer(wer)
    return f"sicht:{n.pk}:{b.projekt.pk}", f"sicht-zuletzt:{n.pk}:{b.projekt.pk}"


# --- Bedingung 1 und 2 -----------------------------------------------------------------------


@pytest.mark.parametrize("wer", ["leser", "entwickler", "leitung", "admin", "instanz_admin"])
def test_mit_rolle_und_leserecht_sichtbar(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, wer: str
) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    assert sichtbarkeit.sichtbar(b.nutzer(wer), b.projekt)
    assert abfrage.aufrufe == [(b.nutzer(wer).pk, b.projekt.pk)]


@pytest.mark.parametrize("wer", ["leser", "admin", "instanz_admin"])
def test_ohne_leserecht_unsichtbar(b: Besetzung, monkeypatch: pytest.MonkeyPatch, wer: str) -> None:
    _einsetzen(monkeypatch, ergebnis=False)
    assert not sichtbarkeit.sichtbar(b.nutzer(wer), b.projekt)


def test_ohne_rolle_unsichtbar_und_keine_abfrage(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    assert not sichtbarkeit.sichtbar(b.fremder, b.projekt)
    assert abfrage.aufrufe == []


def test_rolle_in_anderem_projekt_zaehlt_nicht(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    _einsetzen(monkeypatch, ergebnis=True)
    anderes = fabrik.projekt()
    assert not sichtbarkeit.sichtbar(b.nutzer("admin"), anderes)


def test_inaktiver_nutzer_sieht_nichts(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    assert not sichtbarkeit.sichtbar(b.inaktiv, b.projekt)
    assert abfrage.aufrufe == []


# --- Cache -----------------------------------------------------------------------------------


def test_zweiter_aufruf_aus_dem_cache(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    assert sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert len(abfrage.aufrufe) == 1


def test_negatives_ergebnis_wird_gecacht(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=False)
    assert not sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    abfrage.ergebnis = True
    assert not sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert len(abfrage.aufrufe) == 1


def test_schluessel_und_zeiten(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    _einsetzen(monkeypatch, ergebnis=True)
    kurz, lang = _schluessel(b, "leser")
    with mock.patch.object(sichtbarkeit.cache, "set", wraps=cache.set) as setzen:
        sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert sorted(setzen.call_args_list) == sorted(
        [mock.call(kurz, True, timeout=600), mock.call(lang, True, timeout=86400)]
    )
    assert cache.get(kurz) is True and cache.get(lang) is True


def test_cache_je_nutzer_getrennt(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    sichtbarkeit.sichtbar(b.nutzer("admin"), b.projekt)
    assert len(abfrage.aufrufe) == 2


def test_nach_ablauf_wird_neu_gefragt(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    cache.delete(_schluessel(b, "leser")[0])  # die 10 Minuten sind um
    abfrage.ergebnis = False
    assert not sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert len(abfrage.aufrufe) == 2
    assert cache.get(_schluessel(b, "leser")[1]) is False


# --- Fehlerfall ------------------------------------------------------------------------------


def test_fehler_nimmt_das_letzte_bekannte_ergebnis(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    cache.delete(_schluessel(b, "leser")[0])
    abfrage.fehler = AbfrageFehler("Forgejo antwortet 502")
    assert sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)


def test_fehler_ohne_letztes_ergebnis_unsichtbar(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    _einsetzen(monkeypatch, fehler=AbfrageFehler("Netz"))
    assert not sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    # Ein Fehler wird nicht als Ergebnis gemerkt: der nächste Aufruf fragt wieder.
    assert cache.get(_schluessel(b, "leser")[0]) is None


def test_fehler_nach_24_stunden_unsichtbar(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    abfrage = _einsetzen(monkeypatch, ergebnis=True)
    sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    for schluessel in _schluessel(b, "leser"):
        cache.delete(schluessel)
    abfrage.fehler = AbfrageFehler("gesperrt")
    assert not sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)


def test_ungueltiges_token_laeuft_durch(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    _einsetzen(monkeypatch, fehler=TokenUngueltig("401"))
    with pytest.raises(TokenUngueltig):
        sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)


def test_angeschlossen_ohne_token_heisst_neu_anmelden(b: Besetzung) -> None:
    """Seit W3b hängt die Repo-Abfrage am Client der Anmeldung (Fälle in test_anmeldung.py).
    Ein Nutzer ohne gespeichertes Token sieht nichts und muss sich neu anmelden (09 §1)."""
    with pytest.raises(TokenUngueltig):
        sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)


# --- Ersatzregel E27 -------------------------------------------------------------------------


def test_fremde_instanz_nur_ueber_rollen(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    instanz = ScheinInstanz(fremd={b.projekt.forgejo_id})
    abfrage = _einsetzen(monkeypatch, instanz, ergebnis=False)
    assert sichtbarkeit.sichtbar(b.nutzer("leser"), b.projekt)
    assert not sichtbarkeit.sichtbar(b.fremder, b.projekt)
    assert abfrage.aufrufe == []
    assert sichtbarkeit.nur_ueber_rollen(b.projekt)


def test_gleiche_instanz_nicht_nur_ueber_rollen(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    _einsetzen(monkeypatch)
    assert not sichtbarkeit.nur_ueber_rollen(b.projekt)


# --- Liste der sichtbaren Projekte -----------------------------------------------------------


def test_sichtbare_projekte(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    _einsetzen(monkeypatch, ergebnis=True)
    zweites = fabrik.projekt()
    fabrik.projekt()  # ohne Rolle
    Rolle.objects.create(projekt=zweites, nutzer=b.nutzer("leser"), rolle="leser")
    assert [p.pk for p in sichtbarkeit.sichtbare_projekte(b.nutzer("leser"))] == sorted(
        [b.projekt.pk, zweites.pk]
    )
