"""Tabellen 07 Abschnitt 3: ssh-Befehlszeile, ferne Befehlsformen, Sitzung, Zeitlimit.

Ein Prozess-Ersatz namens `ssh` steht vor dem echten im Suchpfad. Er zeichnet seine Argumente
auf und führt den fernen Befehl in einer lokalen Shell aus, so wie es der ferne Rechner täte.
Damit läuft die Maskierung vollständig durch, ohne dass je eine Verbindung entsteht.
"""

import os
import socket
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from schwabencode_kern.ssh import (
    STEUERPFAD_GRENZE,
    SshFehler,
    SshSitzung,
    SshVerbindung,
    ausfuehren,
    fernbefehl,
    hostschluessel_abrufen,
    prozess_ausfuehren,
    sitzung,
    ssh_argv,
    steuerpfad_pruefen,
)
from schwabencode_kern.ssh import (
    testen as verbindung_testen,
)

SCHLUESSEL = "PRIVATER-TESTSCHLUESSEL-0001"
HOSTZEILE = "[example.org]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItestwert"

FALSCH_SSH = """#!/bin/sh
{ printf '%s\\n' "$@"; printf '%s\\n' '---'; } >> "$SSH_AUFZEICHNUNG"
for a in "$@"; do
  if [ "$a" = "-O" ]; then exit 0; fi
  letztes=$a
done
exec sh -c "$letztes"
"""

FALSCH_KEYSCAN = """#!/bin/sh
printf '%s\\n' "$@" >> "$SSH_AUFZEICHNUNG"
if [ "$KEYSCAN_MODUS" = "leer" ]; then
  echo "# kein Schluessel" >&2
  exit 1
fi
echo "# example.org:2222 SSH-2.0-Test" >&2
echo "[example.org]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItestwert"
echo "[example.org]:2222 ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAAAtestwert"
"""


@dataclass
class Ersatz:
    aufzeichnung: Path
    daten: Path

    def aufrufe(self) -> list[list[str]]:
        text = self.aufzeichnung.read_text(encoding="utf-8") if self.aufzeichnung.exists() else ""
        return [block.split("\n")[:-1] for block in text.split("---\n") if block]


@pytest.fixture
def ersatz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ersatz:
    bin_ordner = tmp_path / "bin"
    bin_ordner.mkdir()
    for name, inhalt in (("ssh", FALSCH_SSH), ("ssh-keyscan", FALSCH_KEYSCAN)):
        datei = bin_ordner / name
        datei.write_text(inhalt, encoding="utf-8")
        datei.chmod(0o755)
    aufzeichnung = tmp_path / "aufzeichnung.txt"
    monkeypatch.setenv("PATH", f"{bin_ordner}:{os.environ['PATH']}")
    monkeypatch.setenv("SSH_AUFZEICHNUNG", str(aufzeichnung))
    return Ersatz(aufzeichnung, tmp_path / "daten")


def verbindung() -> SshVerbindung:
    return SshVerbindung("example.org", 2222, "bot", SCHLUESSEL, HOSTZEILE)


def test_ssh_befehlszeile_ist_die_aus_07_abschnitt_3() -> None:
    lauf = SshSitzung(verbindung(), Path("/s"), Path("/k"))
    assert ssh_argv(lauf, "FERN") == [
        *["ssh", "-F", "/dev/null", "-i", "/s/schluessel", "-p", "2222"],
        *["-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes"],
        *["-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=/s/known_hosts"],
        *["-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30"],
        *["-o", "ServerAliveCountMax=4", "-o", "ControlMaster=auto"],
        *["-o", "ControlPath=/k/%C", "-o", "ControlPersist=60"],
        "bot@example.org",
        "--",
        "FERN",
    ]


def test_echtes_openssh_nimmt_alle_optionen_an(tmp_path: Path) -> None:
    # Die Option -G wertet die Optionen aus und gibt die Einstellungen aus, ohne zu verbinden.
    lauf = SshSitzung(verbindung(), tmp_path, tmp_path)
    argv = ssh_argv(lauf, "true")
    ergebnis = prozess_ausfuehren([argv[0], "-G", *argv[1:]], zeitlimit_s=20)
    assert ergebnis.exit_code == 0, ergebnis.ausgabe
    zeilen = set(ergebnis.ausgabe.splitlines())
    assert {"stricthostkeychecking true", "batchmode yes", "identitiesonly yes"} <= zeilen
    assert {"port 2222", "user bot", "hostname example.org", "controlpersist 60"} <= zeilen
    assert f"userknownhostsfile {tmp_path}/known_hosts" in zeilen


PROGRAMM = "timeout --signal=TERM --kill-after=10 60"

# (argv, verzeichnis, umgebung, erwartete ferne Zeile)
FERNBEFEHLE: list[tuple[list[str], str | None, dict[str, str] | None, str]] = [
    (["ls", "-l"], None, None, f"{PROGRAMM} ls -l"),
    (["echo", "a b"], None, None, f"{PROGRAMM} echo 'a b'"),
    (["echo", "x;y", "$(id)", "`id`"], None, None, f"{PROGRAMM} echo 'x;y' '$(id)' '`id`'"),
    (["echo", "a'b"], None, None, f"{PROGRAMM} echo 'a'\"'\"'b'"),
    (["echo", "a\nb"], None, None, f"{PROGRAMM} echo 'a\nb'"),
    (
        ["ls"],
        "/arbeit",
        None,
        f"""{PROGRAMM} sh -c 'cd "$1" && shift && exec "$@"' sh /arbeit ls""",
    ),
    (["ls"], None, {"A": "b c"}, f"{PROGRAMM} env 'A=b c' ls"),
    (
        ["ls"],
        "/a b",
        {"A": "1"},
        f"""{PROGRAMM} sh -c 'cd "$1" && shift && exec "$@"' sh '/a b' env A=1 ls""",
    ),
]


@pytest.mark.parametrize(("argv", "verzeichnis", "umgebung", "erwartet"), FERNBEFEHLE)
def test_fernbefehl_formen(
    argv: list[str], verzeichnis: str | None, umgebung: dict[str, str] | None, erwartet: str
) -> None:
    assert fernbefehl(argv, zeitlimit_s=60, verzeichnis=verzeichnis, umgebung=umgebung) == erwartet


@pytest.mark.parametrize(
    ("argv", "zeitlimit", "umgebung"),
    [
        ([], 60, None),
        (["-rf"], 60, None),
        (["ls"], 0, None),
        (["ls"], 60, {"1A": "x"}),
        (["ls"], 60, {"A B": "x"}),
        (["ls"], 60, {"A=B": "x"}),
    ],
)
def test_fernbefehl_lehnt_ab(
    argv: list[str], zeitlimit: int, umgebung: dict[str, str] | None
) -> None:
    with pytest.raises(ValueError):
        fernbefehl(argv, zeitlimit_s=zeitlimit, umgebung=umgebung)


@pytest.mark.parametrize(
    ("host", "port", "benutzer", "hostschluessel", "gueltig"),
    [
        ("example.org", 22, "bot", HOSTZEILE, True),
        ("sshziel", 2222, "sc-bot", HOSTZEILE + "\n", True),
        ("::1", 22, "bot", HOSTZEILE, True),
        ("-oProxyCommand=x", 22, "bot", HOSTZEILE, False),
        ("a b", 22, "bot", HOSTZEILE, False),
        ("", 22, "bot", HOSTZEILE, False),
        ("example.org", 0, "bot", HOSTZEILE, False),
        ("example.org", 65536, "bot", HOSTZEILE, False),
        ("example.org", 22, "-bot", HOSTZEILE, False),
        ("example.org", 22, "", HOSTZEILE, False),
        ("example.org", 22, "bot", HOSTZEILE + "\n" + HOSTZEILE, False),
    ],
)
def test_verbindung_pruefung(
    host: str, port: int, benutzer: str, hostschluessel: str, gueltig: bool
) -> None:
    if gueltig:
        SshVerbindung(host, port, benutzer, SCHLUESSEL, hostschluessel)
    else:
        with pytest.raises(ValueError):
            SshVerbindung(host, port, benutzer, SCHLUESSEL, hostschluessel)


def test_schluessel_steht_nicht_in_der_darstellung() -> None:
    assert SCHLUESSEL not in repr(verbindung())


def test_sitzung_legt_dateien_mit_rechten_an_und_loescht_sie(ersatz: Ersatz) -> None:
    with sitzung(verbindung(), ersatz.daten) as lauf:
        assert lauf.verzeichnis.parent == ersatz.daten / "tmp"
        assert stat.S_IMODE(lauf.verzeichnis.stat().st_mode) == 0o700
        assert stat.S_IMODE(lauf.schluesseldatei.stat().st_mode) == 0o600
        assert lauf.schluesseldatei.read_text(encoding="utf-8") == SCHLUESSEL + "\n"
        assert lauf.known_hosts.read_text(encoding="utf-8") == HOSTZEILE + "\n"
        assert lauf.steuerverzeichnis.parent == Path(tempfile.gettempdir())
        assert stat.S_IMODE(lauf.steuerverzeichnis.stat().st_mode) == 0o700
        assert f"ControlPath={lauf.steuerverzeichnis}/%C" in ssh_argv(lauf, "true")
        verzeichnis, steuer = lauf.verzeichnis, lauf.steuerverzeichnis
    assert not verzeichnis.exists()
    assert not steuer.exists()
    # Zuletzt wurde die Steuerverbindung beendet (`ssh -O exit`).
    letzter = ersatz.aufrufe()[-1]
    assert letzter[letzter.index("-O") + 1] == "exit"
    assert letzter[-1] == "bot@example.org"


def _steuerpfad(lauf: SshSitzung) -> str:
    argv = ssh_argv(lauf, "true")
    return next(a for a in argv if a.startswith("ControlPath=")).removeprefix("ControlPath=")


def test_steuersocket_passt_auch_bei_langem_datenverzeichnis(ersatz: Ersatz) -> None:
    """07 §3 `ControlPath=<verzeichnis>/%C`: ssh legt den Socket als `<pfad>.<16 Zeichen>` an.

    Gebunden wird ein echter Unix-Socket an genau dieser längsten Stelle (%C sind 40 Hexzeichen),
    der Kernel lässt dort höchstens 107 Zeichen zu.
    """
    daten = ersatz.daten / ("lang-" * 30)
    with sitzung(verbindung(), daten) as lauf:
        assert len(str(lauf.verzeichnis)) > 150
        pfad = _steuerpfad(lauf).replace("%C", "c" * 40) + ".abcdefghijklmnop"
        # Python bindet noch 108 Bytes ohne Nullbyte, ssh verlangt Platz für das Nullbyte.
        assert len(os.fsencode(pfad)) <= STEUERPFAD_GRENZE
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(pfad)
        assert stat.S_IMODE(Path(pfad).parent.stat().st_mode) == 0o700


def test_startpruefung_nimmt_eine_kurze_basis_an(tmp_path: Path) -> None:
    assert steuerpfad_pruefen(Path("/tmp")) == Path("/tmp")
    grenzfall = Path("/" + "a" * 36)  # 37 Zeichen: der längste Pfad hat genau 107 Bytes
    assert steuerpfad_pruefen(grenzfall) == grenzfall


def test_startpruefung_scheitert_verstaendlich_bei_zu_langer_basis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(SshFehler, match=r"wäre 108 Bytes lang.*höchstens 107.*TMPDIR"):
        steuerpfad_pruefen(Path("/" + "a" * 37))
    lang = tmp_path / ("x" * 80)
    lang.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(lang))
    with pytest.raises(SshFehler, match="TMPDIR"):
        steuerpfad_pruefen()
    daten = tmp_path / "daten"
    with pytest.raises(SshFehler), sitzung(verbindung(), daten):
        pass
    assert not daten.exists()  # nichts angelegt, kein Schlüssel auf der Platte


def test_sitzung_raeumt_auch_nach_einem_fehler_auf(ersatz: Ersatz) -> None:
    with pytest.raises(RuntimeError), sitzung(verbindung(), ersatz.daten) as lauf:
        verzeichnis, steuer = lauf.verzeichnis, lauf.steuerverzeichnis
        raise RuntimeError("Abbruch")
    assert not verzeichnis.exists()
    assert not steuer.exists()


def test_sitzung_raeumt_auf_auch_wenn_das_beenden_der_verbindung_wirft(
    ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    def wirft(*_args: object, **_kwargs: object) -> None:
        raise OSError("ssh nicht startbar")

    monkeypatch.setattr("schwabencode_kern.ssh.prozess_ausfuehren", wirft)
    verzeichnis = None
    with (
        pytest.raises(OSError, match="nicht startbar"),
        sitzung(verbindung(), ersatz.daten) as lauf,
    ):
        verzeichnis = lauf.verzeichnis
    assert verzeichnis is not None and not verzeichnis.exists()


def test_fehler_beim_loeschen_verdeckt_den_ursprungsfehler_nicht(
    ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    def rmtree_streng(pfad: Path, ignore_errors: bool = False, **_kw: object) -> None:
        if not ignore_errors:
            raise PermissionError("nicht löschbar")

    monkeypatch.setattr("schwabencode_kern.ssh.shutil.rmtree", rmtree_streng)
    with pytest.raises(RuntimeError, match="Abbruch"), sitzung(verbindung(), ersatz.daten):
        raise RuntimeError("Abbruch")


def ausgabe_von(
    ersatz: Ersatz,
    argv: list[str],
    eingabe: bytes | None = None,
    verzeichnis: str | None = None,
    umgebung: dict[str, str] | None = None,
) -> str:
    with sitzung(verbindung(), ersatz.daten) as lauf:
        ergebnis = ausfuehren(lauf, argv, eingabe, verzeichnis=verzeichnis, umgebung=umgebung)
    assert ergebnis.exit_code == 0, ergebnis.ausgabe
    return ergebnis.ausgabe


@pytest.mark.parametrize(
    "arg",
    ["a b", "a'b", 'a"b', "a;b", "$(touch MARKE)", "`touch MARKE`", "a\nb", "a && touch MARKE"],
)
def test_argument_kommt_als_ein_argument_an(ersatz: Ersatz, tmp_path: Path, arg: str) -> None:
    marke = tmp_path / "MARKE"
    argument = arg.replace("MARKE", str(marke))
    assert ausgabe_von(ersatz, ["printf", "%s", argument]) == argument
    assert not marke.exists()


def test_eingabe_geht_ueber_stdin(ersatz: Ersatz) -> None:
    assert ausgabe_von(ersatz, ["cat"], eingabe=b"hallo \xc3\xa4") == "hallo ä"


def test_exit_code_wird_durchgereicht(ersatz: Ersatz) -> None:
    with sitzung(verbindung(), ersatz.daten) as lauf:
        ergebnis = ausfuehren(lauf, ["sh", "-c", "echo fehler >&2; exit 3"])
    assert (ergebnis.exit_code, ergebnis.ausgabe, ergebnis.zeitlimit_erreicht) == (
        3,
        "fehler\n",
        False,
    )


def test_verzeichnis_und_umgebung_wirken(ersatz: Ersatz, tmp_path: Path) -> None:
    ziel = tmp_path / "ziel mit leerzeichen"
    ziel.mkdir()
    ausgabe = ausgabe_von(
        ersatz,
        ["sh", "-c", 'printf "%s|%s" "$PWD" "$X"'],
        verzeichnis=str(ziel),
        umgebung={"X": "a b"},
    )
    assert ausgabe == f"{ziel.resolve()}|a b"


def test_zeitlimit_beendet_den_fernen_prozess(ersatz: Ersatz, tmp_path: Path) -> None:
    zeuge = tmp_path / "zeuge.pid"
    with sitzung(verbindung(), ersatz.daten) as lauf:
        ergebnis = ausfuehren(
            lauf, ["sh", "-c", 'echo $$ > "$1"; exec sleep 60', "sh", str(zeuge)], zeitlimit_s=1
        )
    assert ergebnis.zeitlimit_erreicht is True
    assert ergebnis.dauer_ms < 10_000
    pid = int(zeuge.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_ausgabe_ist_auf_ein_megabyte_begrenzt(ersatz: Ersatz) -> None:
    ausgabe = ausgabe_von(ersatz, ["head", "-c", "1100000", "/dev/zero"])
    assert ausgabe.startswith("\x00" * 100)
    assert ausgabe.endswith("[Ausgabe nach 1 MB abgeschnitten]")
    assert len(ausgabe) < 1_048_576 + 100


def test_ausgabe_wird_beim_schreiben_begrenzt_und_nicht_auf_platte_gesammelt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def keine_datei(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("die Ausgabe darf nicht unbegrenzt in eine Datei laufen")

    monkeypatch.setattr("schwabencode_kern.ssh.tempfile.TemporaryFile", keine_datei)
    ergebnis = prozess_ausfuehren(["head", "-c", "5000000", "/dev/zero"], zeitlimit_s=60)
    # Der Rest wird gelesen und verworfen: der Prozess endet regulär, nicht an einer Pipe.
    assert ergebnis.exit_code == 0
    assert ergebnis.ausgabe.endswith("[Ausgabe nach 1 MB abgeschnitten]")
    assert len(ergebnis.ausgabe) < 1_048_576 + 100


def test_prozess_mit_eingabe_und_viel_ausgabe_verklemmt_nicht() -> None:
    eingabe = b"x" * 3_000_000
    ergebnis = prozess_ausfuehren(["cat"], eingabe=eingabe, zeitlimit_s=60)
    assert ergebnis.exit_code == 0
    assert not ergebnis.zeitlimit_erreicht
    assert ergebnis.ausgabe.startswith("xxx")


def test_verbindung_testen(ersatz: Ersatz) -> None:
    with sitzung(verbindung(), ersatz.daten) as lauf:
        assert verbindung_testen(lauf).exit_code == 0
    fern = ersatz.aufrufe()[0][-1]
    assert fern == "timeout --signal=TERM --kill-after=10 30 true"


def test_hostschluessel_abrufen(ersatz: Ersatz) -> None:
    zeilen = hostschluessel_abrufen("example.org", 2222)
    assert [z.split()[1] for z in zeilen] == ["ssh-ed25519", "ssh-rsa"]
    assert ersatz.aufzeichnung.read_text(encoding="utf-8").split() == ["-p", "2222", "example.org"]


def test_hostschluessel_abrufen_ohne_schluessel_scheitert(
    ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KEYSCAN_MODUS", "leer")
    with pytest.raises(SshFehler, match="kein Schluessel"):
        hostschluessel_abrufen("example.org", 22)


@pytest.mark.parametrize(("host", "port"), [("-oX=y", 22), ("a b", 22), ("example.org", 0)])
def test_hostschluessel_abrufen_lehnt_ungueltiges_ab(host: str, port: int) -> None:
    with pytest.raises(ValueError):
        hostschluessel_abrufen(host, port)


def test_prozess_ohne_eingabe_liest_nichts_vom_terminal() -> None:
    ergebnis = prozess_ausfuehren(["cat"], zeitlimit_s=10)
    assert (ergebnis.exit_code, ergebnis.ausgabe) == (0, "")


def test_prozess_zeitlimit_ohne_timeout_befehl() -> None:
    ergebnis = prozess_ausfuehren(["sleep", "30"], zeitlimit_s=0.5)
    assert ergebnis.zeitlimit_erreicht is True
