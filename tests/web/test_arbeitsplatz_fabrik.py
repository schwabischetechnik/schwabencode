# SPDX-License-Identifier: EUPL-1.2
"""Arbeitsplatz-Fabrik des Workers (07 §4): die SSH-Sitzung lebt genau so lange wie der Platz."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from schwabencode_kern.arbeitsplatz import ArbeitsplatzFehler
from schwabencode_kern.definition import SandboxWerte
from schwabencode_kern.dienst import Arbeitsplatzwahl
from schwabencode_web.laeufe import arbeitsplatz as ap
from tests.hilfen import web_fabrik as fabrik

pytestmark = [pytest.mark.db, pytest.mark.django_db, pytest.mark.arbeitsplatz]

HOST = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


def _projekt(**werte: Any) -> Any:
    ssh = fabrik.verbindung(
        "ssh",
        einstellungen={
            "host": "sandbox.example.org",
            "port": 22,
            "benutzer": "sc",
            "hostschluessel": f"sandbox.example.org {HOST}",
        },
    )
    return fabrik.projekt(sandbox=ssh, **werte)


WAHL = Arbeitsplatzwahl(
    arbeitsort="sandbox",
    projekt_kennung="probe",
    aufgabe_id=1,
    lauf_nummer=1,
    befehle={"test": "pytest", "einrichten": "pip install -e ."},
    sandbox=SandboxWerte(abbild="python:3.13", speicher_mb=1024),
    erlaubte_befehle=(),
    container="sc-probe-1-1",
)


class Platz:
    def __init__(self, *argumente: Any) -> None:
        self.argumente = argumente
        self.abgebaut = False

    def abbauen(self) -> None:
        self.abgebaut = True


@pytest.fixture
def sitzungen(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    protokoll: list[str] = []

    @contextmanager
    def oeffnen(verbindung: Any, daten: Path) -> Iterator[str]:
        protokoll.append(f"auf {verbindung.host}")
        try:
            yield "SITZUNG"
        finally:
            protokoll.append("zu")

    monkeypatch.setattr(ap, "sitzung_oeffnen", oeffnen)
    monkeypatch.setattr(
        ap.verbindungen, "ssh_verbindung", lambda v: SimpleNamespace(host=v.einstellungen["host"])
    )
    monkeypatch.setattr(ap.einrichtung, "git_zugang", lambda p: "ZUGANG")
    monkeypatch.setattr(ap.git, "hauptzweig_buendel", lambda z: b"BUENDEL")
    monkeypatch.setattr(ap.git, "abbild_dateien", lambda z: {"pyproject.toml": b""})
    monkeypatch.setattr(ap, "SandboxArbeitsplatz", Platz)
    return protokoll


def test_fabriken_nur_mit_sandbox_rechner() -> None:
    assert set(ap.fabriken(_projekt())) == {"sandbox"}
    assert ap.fabriken(fabrik.projekt(arbeitsort="dev_ssh", sandbox=None)) == {}


def test_sitzung_schliesst_beim_abbauen(
    sitzungen: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    gesehen: list[Any] = []

    def vorbereiten(
        sitzung: Any, einstellung: Any, kennung: str, zweig: str, b: bytes, d: Any
    ) -> str:
        gesehen.append((sitzung, einstellung.einrichten, einstellung.speicher_mb, kennung, b))
        return "sc-vorbereitet-probe:0123456789abcdef"

    monkeypatch.setattr(ap, "abbild_vorbereiten", vorbereiten)
    platz = ap.sandbox_fabrik(_projekt())(WAHL)
    assert sitzungen == ["auf sandbox.example.org"]
    assert gesehen == [("SITZUNG", "pip install -e .", 1024, "probe", b"BUENDEL")]
    platz.abbauen()
    assert sitzungen == ["auf sandbox.example.org", "zu"]


def test_sitzung_schliesst_wenn_das_abbild_scheitert(
    sitzungen: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def scheitern(*argumente: Any) -> str:
        raise ArbeitsplatzFehler("einrichten gescheitert")

    monkeypatch.setattr(ap, "abbild_vorbereiten", scheitern)
    with pytest.raises(ArbeitsplatzFehler):
        ap.sandbox_fabrik(_projekt())(WAHL)
    assert sitzungen == ["auf sandbox.example.org", "zu"]


def test_aufraeumen_entfernt_nur_container_ohne_laufenden_lauf(
    monkeypatch: pytest.MonkeyPatch, sitzungen: list[str]
) -> None:
    """07 Z.111: ein Container eines laufenden Laufs bleibt, einer eines beendeten Laufs geht. Ein
    Container eines hier unbekannten Projekts bleibt (geteilter Sandbox-Rechner), Hand- und
    Vorbereitungscontainer erkennt das Muster nicht."""
    from schwabencode_kern import arbeitsplatz as kern_ap
    from schwabencode_kern.pruefungen.typen import Befehlsergebnis

    p = _projekt(sandbox_laufzeit="docker")
    a = fabrik.aufgabe(projekt=p)
    laeuft = fabrik.lauf(aufgabe=a, nummer=1, zustand="laeuft")
    fertig = fabrik.lauf(aufgabe=a, nummer=2, zustand="angenommen")
    namen = [
        f"sc-{p.kurz}-{a.pk}-{laeuft.nummer}",
        f"sc-{p.kurz}-{a.pk}-{fertig.nummer}",
        f"sc-fremd-{a.pk}-1",
        f"sc-{p.kurz}-{a.pk}-hand-12345678",
        f"sc-{p.kurz}-vorbereitung-1234567890123456-12345678",
    ]
    aufrufe: list[list[str]] = []

    def ausfuehren(sitzung: Any, argv: list[str], *_: Any, **__: Any) -> Befehlsergebnis:
        aufrufe.append(argv)
        return Befehlsergebnis(0, "\n".join(namen) + "\n" if argv[1] == "ps" else "", 1, False)

    monkeypatch.setattr(kern_ap.ssh, "ausfuehren", ausfuehren)

    assert ap.aufraeumen() == 1

    assert aufrufe[0][:2] == ["docker", "ps"]
    assert [x for x in aufrufe if x[1] == "rm"] == [["docker", "rm", "-f", namen[1]]]
    assert sitzungen == ["auf sandbox.example.org", "zu"]


def test_dienst_im_request_hat_keine_fabrik() -> None:
    """A1682 (Eigentümer 21.12.): Nur die Läufe im Worker bekommen die Sandbox-Fabrik; ein
    Request entschlüsselt so keinen SSH-Schlüssel des Sandbox-Rechners (01 Z.180)."""
    from schwabencode_web.aufgaben.speicher import dienst_fuer

    p = _projekt()
    assert dienst_fuer(p)._fabriken == {}
    assert set(dienst_fuer(p, mit_arbeitsplatz=True)._fabriken) == {"sandbox"}
