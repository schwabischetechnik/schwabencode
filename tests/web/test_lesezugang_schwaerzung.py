# SPDX-License-Identifier: EUPL-1.2
"""Fix-Runde 2c-3: Schwaerzung der Lesewege W1 bis W3. Ein Spion auf `subprocess.run` zeichnet
`env` und `args` der Aufrufe aus `schwabencode_kern.git` auf: mindestens ein Aufruf, dann kein
Token. Fehlender Spiegel: `_lauf` wirft vor dem Start (A1630), null Aufrufe. Positivkontrolle
am Netzaufruf, dazu F4 und die Warnzeile von `spiegel_zugang`."""

import logging
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

import pytest

from schwabencode_kern import git
from schwabencode_kern.dienst import Abgelehnt, ProjektLadefehler, SpiegelNichtBereit
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.laeufe import spiegel
from schwabencode_web.projekte import einrichtung
from schwabencode_web.projekte.models import Projekt
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.schlagbaum import web_prozess  # noqa: F401 (Fixture)
from tests.hilfen.spiegel import CODE_SCHLUESSEL, ursprung_anlegen
from tests.hilfen.web_forgejo import GEHEIMNISSE, forgejo_verbindung
from tests.kern.pruefungen.test_kuerzen_geschwaerzt import ADRESSE, PASSWORT

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]

TOKEN = (GEHEIMNISSE["code_token"], CODE_SCHLUESSEL)

WEGE: dict[str, tuple[Callable[[Projekt], object], type[Exception]]] = {
    "W1": (lambda p: spiegel.definitionsordner(p), git.GitFehler),
    "W2": (lambda p: handumsetzung.planbefehle(p), SpiegelNichtBereit),
    "W3": (lambda p: spiegel.spiegel_hauptzweig(p), git.GitFehler),
}


@dataclass
class Aufrufe:
    liste: list[tuple[list[str], dict[str, str]]] = field(default_factory=list)


@contextmanager
def git_spion() -> Iterator[Aufrufe]:
    """Zeichnet nur Aufrufe auf, die aus `schwabencode_kern.git` kommen."""
    echt = subprocess.run
    aufrufe = Aufrufe()

    def spion(args: Any, *a: Any, **kw: Any) -> Any:
        if sys._getframe(1).f_globals.get("__name__") == git.__name__:
            aufrufe.liste.append((list(args), dict(kw.get("env") or {})))
        return echt(args, *a, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(subprocess, "run", spion)
        yield aufrufe


def _ohne_token(aufrufe: Aufrufe) -> None:
    for args, env in aufrufe.liste:
        assert "SC_GIT_SCHLUESSEL" not in env
        assert "GIT_ASKPASS" not in env
        assert not any(a.startswith("http.") for a in args)
        for wert in TOKEN:
            assert not any(wert in teil for teil in (*args, *env.values()))


def _texte_ohne_token(fehler: BaseException, protokoll: str) -> None:
    for wert in TOKEN:
        assert wert not in str(fehler)
        assert wert not in protokoll


def _projekt(**werte: Any) -> Projekt:
    return fabrik.projekt(kurz="p1", forgejo=forgejo_verbindung(), **werte)


@pytest.mark.parametrize("weg", sorted(WEGE))
def test_vorhandener_spiegel_kein_token_in_env_und_args(
    weg: str,
    tmp_path: Path,
    settings: Any,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
) -> None:
    ursprung_anlegen(tmp_path)
    settings.SC_DATENVERZEICHNIS = str(tmp_path / "daten")
    aufruf, _erwartet = WEGE[weg]
    with git_spion() as aufrufe, suppress(Abgelehnt):
        aufruf(_projekt(hauptzweig="main"))
    assert len(aufrufe.liste) >= 1
    _ohne_token(aufrufe)


@pytest.mark.parametrize("weg", sorted(WEGE))
def test_fehlender_hauptzweig_im_vorhandenen_spiegel(
    weg: str,
    tmp_path: Path,
    settings: Any,
    caplog: pytest.LogCaptureFixture,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
) -> None:
    ursprung_anlegen(tmp_path)
    settings.SC_DATENVERZEICHNIS = str(tmp_path / "daten")
    aufruf, erwartet = WEGE[weg]
    with git_spion() as aufrufe, pytest.raises(erwartet) as fehler:
        aufruf(_projekt(hauptzweig="fehlt"))
    assert len(aufrufe.liste) >= 1
    _ohne_token(aufrufe)
    _texte_ohne_token(fehler.value, caplog.text)


@pytest.mark.parametrize("weg", sorted(WEGE))
def test_fehlender_spiegel_startet_kein_git(
    weg: str,
    tmp_path: Path,
    settings: Any,
    caplog: pytest.LogCaptureFixture,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
) -> None:
    settings.SC_DATENVERZEICHNIS = str(tmp_path / "daten")
    aufruf, erwartet = WEGE[weg]
    with git_spion() as aufrufe, pytest.raises(erwartet) as fehler:
        aufruf(_projekt(hauptzweig="main"))
    assert aufrufe.liste == []
    _texte_ohne_token(fehler.value, caplog.text)


def test_positivkontrolle_der_netzaufruf_zeigt_den_schluessel(tmp_path: Path) -> None:
    ursprung = ursprung_anlegen(tmp_path)
    with git_spion() as aufrufe:
        git.spiegel_aktualisieren(ursprung.zugang)
    assert any(env.get("SC_GIT_SCHLUESSEL") == CODE_SCHLUESSEL for _args, env in aufrufe.liste)


# --- F4 und Warnzeile von `spiegel_zugang` ------------------------------------------------------


def test_f4_geheimnis_im_ausnahmetext_wird_in_der_warnzeile_geschwaerzt(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def kaputt(**_kw: Any) -> NoReturn:
        raise ValueError(f"ungueltig: {ADRESSE}")

    monkeypatch.setattr(git, "Spiegelzugang", kaputt)
    with caplog.at_level(logging.WARNING), pytest.raises(ProjektLadefehler) as fehler:
        einrichtung.spiegel_zugang(fabrik.projekt())
    assert PASSWORT not in caplog.text
    assert PASSWORT not in str(fehler.value)
    assert GESCHWAERZT in caplog.text


@pytest.mark.parametrize(
    "werte",
    [
        pytest.param({"kurz": "-ab"}, id="kurz"),
        pytest.param({"hauptzweig": "feature+x"}, id="hauptzweig"),
        pytest.param({"kurz": "-ab", "hauptzweig": "feature+x"}, id="beide"),
    ],
)
def test_warnzeile_nennt_weder_hauptzweig_noch_token(
    werte: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    # `kurz` steht im Text des Kerns, geprueft werden nur `hauptzweig` und das Token (A1629).
    projekt = fabrik.projekt(forgejo=forgejo_verbindung(), **werte)
    with caplog.at_level(logging.WARNING), pytest.raises(ProjektLadefehler):
        einrichtung.spiegel_zugang(projekt)
    assert "Spiegelzugang:" in caplog.text
    if "hauptzweig" in werte:
        assert werte["hauptzweig"] not in caplog.text
    for wert in TOKEN:
        assert wert not in caplog.text
