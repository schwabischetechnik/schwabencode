# SPDX-License-Identifier: EUPL-1.2
from pathlib import Path

import pytest

from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.laeufe import arbeitsplatz, spiegel
from tests.hilfen.spiegel import Ursprung, ursprung_anlegen

pytestmark = pytest.mark.db


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "echter_spiegel: liest aus dem Projektspiegel")
    config.addinivalue_line("markers", "arbeitsplatz: echte Arbeitsplatz-Fabriken des Workers")


@pytest.fixture(autouse=True)
def quellen_ohne_spiegel(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("echter_spiegel") is None:
        monkeypatch.setattr(spiegel, "definitionsordner", lambda p: None)
        monkeypatch.setattr(handumsetzung, "planbefehle", lambda p: None)


@pytest.fixture(autouse=True)
def ohne_sandbox(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Webtests haben keinen Sandbox-Rechner: der Dienst bekommt keine Fabriken (Beweise wie in
    B3 „nicht ausgeführt“), außer der Test verlangt sie mit dem Marker `arbeitsplatz`."""
    if request.node.get_closest_marker("arbeitsplatz") is None:
        monkeypatch.setattr(arbeitsplatz, "fabriken", lambda p: {})


@pytest.fixture
def planspiegel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ursprung:
    ursprung = ursprung_anlegen(tmp_path)
    monkeypatch.setattr(handumsetzung, "zugang_fuer", lambda p: ursprung.zugang)
    monkeypatch.setattr(handumsetzung, "lesezugang_fuer", lambda p: ursprung.zugang)
    monkeypatch.setattr(spiegel.einrichtung, "git_zugang", lambda p: ursprung.zugang)
    monkeypatch.setattr(spiegel.einrichtung, "spiegel_zugang", lambda p: ursprung.zugang)
    return ursprung
