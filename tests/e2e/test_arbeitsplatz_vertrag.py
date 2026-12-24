"""Bindung der Vertragsreihe (07 §8) gegen den Container `sshziel` aus `compose.test.yml`.

Dev-SSH arbeitet in einem Verzeichnis unter dem Heim des Kontos `ziel`. Die Sandbox startet
ihre Container über SSH im Docker des Rechners (`sandbox_laufzeit = docker`, nur in der
Testumgebung ist der Steuerkanal in `sshziel` eingehängt). Als Sandbox-Abbild dient das
Testabbild `sc-test-python:lokal` aus `werkzeuge/testabbild/` (12 §3).

Der private Schlüssel liegt nur im flüchtigen Volumen `sshschluessel`, eingehängt unter
`/schluessel` (erzeugt von `werkzeuge/testschluessel.sh`). Der Hostschlüssel wird abgerufen.
"""

import itertools
import os
import secrets
import socket
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

import pytest

from schwabencode_kern import ssh
from schwabencode_kern.arbeitsplatz import (
    Arbeitsplatz,
    ArbeitsplatzFehler,
    SandboxArbeitsplatz,
    SandboxEinstellung,
    SshArbeitsplatz,
    abbild_vorbereiten,
    arbeitsverzeichnis_entfernen,
    container_name,
)
from schwabencode_kern.git import abbild_dateien, hauptzweig_buendel
from tests.hilfen.spiegel import ursprung_anlegen
from tests.kern.arbeitsplatz_vertrag import (
    Aufgebaut,
    SandboxVertrag,
    Vertrag,
    Vertragsumgebung,
    aufzeichnen_ssh,
)

pytestmark = pytest.mark.e2e

HOST = os.environ.get("SC_TEST_SSHZIEL", "sshziel")
SCHLUESSELDATEI = Path(os.environ.get("SC_TEST_SSHSCHLUESSEL", "/schluessel/test"))
SANDBOX_ABBILD = "sc-test-python:lokal"
SPEICHER_MB = 256
EINRICHTEN = "mkdir -p .eingerichtet && echo .eingerichtet >> .git/info/exclude"


@pytest.fixture(scope="module")
def sitzung(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ssh.SshSitzung]:
    assert SCHLUESSELDATEI.is_file(), f"{SCHLUESSELDATEI} fehlt (werkzeuge/testschluessel.sh)"
    zeilen = ssh.hostschluessel_abrufen(HOST, 22)
    hostzeile = next(z for z in zeilen if " ssh-ed25519 " in z)
    verbindung = ssh.SshVerbindung(
        HOST, 22, "ziel", SCHLUESSELDATEI.read_text(encoding="utf-8"), hostzeile
    )
    # Absichtlich lang: der Socket der Steuerverbindung liegt trotzdem unter einem kurzen Pfad
    # (A513), ein langes `SC_DATENVERZEICHNIS` lässt ssh nicht scheitern.
    daten = tmp_path_factory.mktemp("daten") / ("sehr-langes-datenverzeichnis-" * 4)
    with ssh.sitzung(verbindung, daten) as offen:
        assert len(str(offen.verzeichnis)) > 120
        ergebnis = ssh.testen(offen)
        assert ergebnis.exit_code == 0, ergebnis.ausgabe
        yield offen


def _pflicht(sitzung: ssh.SshSitzung, *argv: str) -> None:
    ergebnis = ssh.ausfuehren(sitzung, list(argv), zeitlimit_s=120)
    assert ergebnis.exit_code == 0, ergebnis.ausgabe


class TestVertragDevSsh(Vertrag):
    @pytest.fixture
    def umgebung(
        self, sitzung: ssh.SshSitzung, monkeypatch: pytest.MonkeyPatch
    ) -> Iterator[Vertragsumgebung]:
        basis = f"/home/ziel/vertrag-{secrets.token_hex(4)}"
        _pflicht(sitzung, "mkdir", "-p", basis)

        def erzeugen(befehle: Mapping[str, str], erlaubt: Collection[str]) -> Arbeitsplatz:
            return SshArbeitsplatz(sitzung, basis, 1, befehle, erlaubt)

        umgebung = Vertragsumgebung(erzeugen, [basis])
        aufzeichnen_ssh(monkeypatch, umgebung.aufrufe)
        yield umgebung
        arbeitsverzeichnis_entfernen(sitzung, basis, 1)
        _pflicht(sitzung, "rmdir", "--", basis)


class TestVertragSandbox(Vertrag, SandboxVertrag):
    @pytest.fixture
    def umgebung(
        self, sitzung: ssh.SshSitzung, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> Iterator[Vertragsumgebung]:
        projekt_id = f"vt{secrets.token_hex(4)}"
        einstellung = SandboxEinstellung(
            laufzeit="docker",
            abbild=SANDBOX_ABBILD,
            # Wie ein echtes `einrichten` (etwa `.venv`): das Ergebnis liegt in /arbeit und ist
            # für git ignoriert.
            einrichten=EINRICHTEN,
            netz_beim_einrichten=False,
            speicher_mb=SPEICHER_MB,
            cpus=1,
            zeitlimit_befehl_s=120,
        )
        ursprung = ursprung_anlegen(tmp_path / "abbildquelle", projekt_id)
        buendel, dateien = hauptzweig_buendel(ursprung.zugang), abbild_dateien(ursprung.zugang)
        abbild = abbild_vorbereiten(sitzung, einstellung, projekt_id, "main", buendel, dateien)
        laeufe = itertools.count(1)

        def erzeugen(befehle: Mapping[str, str], erlaubt: Collection[str]) -> Arbeitsplatz:
            name = container_name(projekt_id, 1, next(laeufe))
            return SandboxArbeitsplatz(sitzung, einstellung, abbild, name, befehle)

        umgebung = Vertragsumgebung(
            erzeugen,
            ["/arbeit", "/tmp", "/root", "/home", "/etc"],
            speicher_mb=SPEICHER_MB,
            netzziel=socket.gethostbyname(HOST),
            prozesse_alle=True,  # eigener PID-Namensraum nur für den Arbeitsplatz (A1173)
        )
        aufzeichnen_ssh(monkeypatch, umgebung.aufrufe)
        yield umgebung
        _pflicht(sitzung, "docker", "image", "rm", "-f", abbild)

    def test_ergebnis_von_einrichten_bleibt(self, aufgebaut: Aufgebaut) -> None:
        """07 §4 `aufbauen`: kein `git clean`, damit das Ergebnis von `einrichten` bleibt."""
        assert ".eingerichtet" in aufgebaut.ausgabe("liste").split()
        assert aufgebaut.platz.git("status", "--porcelain").ausgabe.strip() == ""


def test_vorbereitetes_abbild_wird_wiederverwendet_und_altes_entfernt(
    sitzung: ssh.SshSitzung, tmp_path: Path
) -> None:
    """07 §4 Vorbereitetes Abbild, Zeilen 2 bis 4, gegen echtes Docker."""
    projekt_id = f"vt{secrets.token_hex(4)}"
    ursprung = ursprung_anlegen(tmp_path, projekt_id)
    einstellung = SandboxEinstellung("docker", SANDBOX_ABBILD, "true", False, 256, 1, 120)

    def vorbereiten() -> str:
        z = ursprung.zugang
        return abbild_vorbereiten(
            sitzung, einstellung, projekt_id, "main", hauptzweig_buendel(z), abbild_dateien(z)
        )

    def abbilder() -> set[str]:
        ergebnis = ssh.ausfuehren(
            sitzung,
            ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"],
            zeitlimit_s=60,
        )
        return {
            z for z in ergebnis.ausgabe.split() if z.startswith(f"sc-vorbereitet-{projekt_id}:")
        }

    erstes = vorbereiten()
    try:
        assert vorbereiten() == erstes
        assert abbilder() == {erstes}
        ursprung.commit("pyproject.toml", "[project]\nname = 'neu'\n")
        zweites = vorbereiten()
        assert zweites != erstes
        assert abbilder() == {zweites}
    finally:
        for name in abbilder():
            _pflicht(sitzung, "docker", "image", "rm", "-f", name)


def test_einrichten_scheitert_mit_der_ausgabe(sitzung: ssh.SshSitzung, tmp_path: Path) -> None:
    projekt_id = f"vt{secrets.token_hex(4)}"
    ursprung = ursprung_anlegen(tmp_path, projekt_id)
    einstellung = SandboxEinstellung(
        "docker", SANDBOX_ABBILD, "echo Paket fehlt; exit 3", False, 256, 1, 120
    )
    z = ursprung.zugang
    with pytest.raises(ArbeitsplatzFehler, match="Paket fehlt"):
        abbild_vorbereiten(
            sitzung, einstellung, projekt_id, "main", hauptzweig_buendel(z), abbild_dateien(z)
        )
    rest = ssh.ausfuehren(
        sitzung, ["docker", "ps", "-a", "--format", "{{.Names}}"], zeitlimit_s=60
    ).ausgabe
    assert f"sc-{projekt_id}-" not in rest
