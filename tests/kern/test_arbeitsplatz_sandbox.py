"""Tabellen 07 Abschnitt 4: vorbereitetes Abbild und Arbeitscontainer der Sandbox.

Die Befehlsformen prüft ein Ersatz des fernen Rechners (`tests/hilfen/fernrechner.py`). Das
Verhalten gegen echtes Docker prüft die Vertragsreihe in `tests/e2e/`.
"""

import hashlib
import logging
import re
import threading
from pathlib import Path

import pytest

from schwabencode_kern import dienst
from schwabencode_kern.arbeitsplatz import (
    _SKRIPT_LESEN,
    _SKRIPT_LOESCHEN,
    _SKRIPT_SCHREIBEN,
    _SKRIPT_SUCHEN_SANDBOX,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    PfadAusserhalb,
    SandboxArbeitsplatz,
    SandboxEinstellung,
    abbild_name,
    abbild_schluessel,
    abbild_vorbereiten,
    container_name,
)
from schwabencode_kern.pruefungen.typen import Treffer
from tests.hilfen.fernrechner import Aufruf, Fernrechner, fernrechner, sitzung_ohne_verbindung

NAME = "sc-p1-7-2"
ABBILD = "sc-vorbereitet-p1:0123456789abcdef"
# Punkt 9 (A701): Jeder exec trägt die git-Werte aus A297 (Wartung im Vordergrund), wörtlich.
GIT_WERTE = [
    *("-e", "GIT_CONFIG_COUNT=2"),
    *("-e", "GIT_CONFIG_KEY_0=maintenance.autoDetach", "-e", "GIT_CONFIG_VALUE_0=false"),
    *("-e", "GIT_CONFIG_KEY_1=gc.autoDetach", "-e", "GIT_CONFIG_VALUE_1=false"),
]

# Jede Schreibweise von `.git` (A1594), als Glob in einfachen Anführungszeichen.
GIT_AUS = "--exclude-dir='[.][gG][iI][tT]'"
GIT_AUS_DATEI = "--exclude='[.][gG][iI][tT]'"


def ex(name: str = NAME, *, eingabe: bool = False) -> list[str]:
    """Der Anfang jedes exec: `docker exec [-i] -e … <name>`."""
    return ["docker", "exec", *(["-i"] if eingabe else []), *GIT_WERTE, name]


def _exec_ziel(argv: list[str]) -> str:
    """Der Container eines `exec`: das erste Wort nach den Optionen; `-e` nimmt einen Wert."""
    i = 2
    while argv[i].startswith("-"):
        i += 2 if argv[i] == "-e" else 1
    return argv[i]


def einstellung(**aenderung: object) -> SandboxEinstellung:
    werte: dict[str, object] = {
        "laufzeit": "docker",
        "abbild": "docker.io/library/python:3.13",
        "einrichten": "pip install -e .",
    }
    werte.update(aenderung)
    return SandboxEinstellung(**werte)  # type: ignore[arg-type]


@pytest.fixture
def fern(monkeypatch: pytest.MonkeyPatch) -> Fernrechner:
    return fernrechner(monkeypatch)


@pytest.fixture
def platz(fern: Fernrechner, tmp_path: Path) -> SandboxArbeitsplatz:
    return SandboxArbeitsplatz(
        sitzung_ohne_verbindung(tmp_path),
        einstellung(),
        ABBILD,
        NAME,
        {"test": "pytest -q", "lint": "ruff check"},
    )


# --- Namen und Einstellung ---------------------------------------------------------------------


def test_container_name() -> None:
    assert container_name("p1", 7, 2) == "sc-p1-7-2"


@pytest.mark.parametrize("projekt_id", ["P1", "-p", "", "p 1"])
def test_namen_lehnen_ungueltiges_ab(projekt_id: str) -> None:
    with pytest.raises(ValueError):
        container_name(projekt_id, 7, 2)
    with pytest.raises(ValueError):
        abbild_name(projekt_id, "0" * 64)


@pytest.mark.parametrize(
    "aenderung",
    [
        {"laufzeit": "lxc"},
        {"abbild": "-x"},
        {"abbild": "a b"},
        {"speicher_mb": 0},
        {"cpus": 0},
        {"zeitlimit_befehl_s": 0},
    ],
)
def test_einstellung_lehnt_ungueltiges_ab(aenderung: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        einstellung(**aenderung)


# --- Vorbereitetes Abbild, Zeile 1: Schlüssel --------------------------------------------------


def test_z1_schluessel_ueber_abbild_einrichten_und_dateien() -> None:
    dateien = {"uv.lock": b"sperre\n", "pyproject.toml": b"[project]\n"}
    erwartet = hashlib.sha256()
    erwartet.update(b"docker.io/library/python:3.13\0pip install -e .\0")
    for name in ("pyproject.toml", "uv.lock"):  # Reihenfolge der festen Liste
        erwartet.update(f"{name}\0{len(dateien[name])}\0".encode() + dateien[name])
    schluessel = abbild_schluessel("docker.io/library/python:3.13", "pip install -e .", dateien)
    assert schluessel == erwartet.hexdigest()
    assert abbild_name("p1", schluessel) == f"sc-vorbereitet-p1:{schluessel[:16]}"


def test_z1_schluessel_aendert_sich_mit_jedem_bestandteil() -> None:
    basis = ("abbild:1", "einrichten", {"go.mod": b"a"})
    schluessel = {
        abbild_schluessel(*basis),
        abbild_schluessel("abbild:2", "einrichten", {"go.mod": b"a"}),
        abbild_schluessel("abbild:1", "einrichten neu", {"go.mod": b"a"}),
        abbild_schluessel("abbild:1", "einrichten", {"go.mod": b"b"}),
        abbild_schluessel("abbild:1", "einrichten", {"go.sum": b"a"}),
        abbild_schluessel("abbild:1", "einrichten", {}),
    }
    assert len(schluessel) == 6


def test_z1_dateien_ausserhalb_der_liste_zaehlen_nicht() -> None:
    assert abbild_schluessel("a", "e", {"README.md": b"x"}) == abbild_schluessel("a", "e", {})


# --- Vorbereitetes Abbild, Zeilen 2 bis 4 ------------------------------------------------------


def _vorbereiten(fern: Fernrechner, tmp_path: Path, **aenderung: object) -> str:
    return abbild_vorbereiten(
        sitzung_ohne_verbindung(tmp_path),
        einstellung(**aenderung),
        "p1",
        "main",
        b"BUENDEL",
        {"pyproject.toml": b"[project]\n"},
    )


@pytest.mark.parametrize(
    ("laufzeit", "pruefung"), [("docker", ["image", "inspect"]), ("podman", ["image", "exists"])]
)
def test_z2_vorhandenes_abbild_wird_benutzt(
    fern: Fernrechner, tmp_path: Path, laufzeit: str, pruefung: list[str]
) -> None:
    name = _vorbereiten(fern, tmp_path, laufzeit=laufzeit)
    assert name.startswith("sc-vorbereitet-p1:")
    assert fern.argvs() == [[laufzeit, *pruefung, name]]


def _ohne_abbild(aufruf: Aufruf) -> tuple[int, bytes]:
    if aufruf.argv[1:3] == ["image", "inspect"]:
        return 1, b"No such image"
    if aufruf.argv[1:3] == ["image", "ls"]:
        return 0, b"sc-vorbereitet-p1:alt0000000000000\n"
    return 0, b""


@pytest.mark.parametrize(("netz", "netzoption"), [(True, []), (False, ["--network", "none"])])
def test_z3_bau_des_abbilds(
    fern: Fernrechner, tmp_path: Path, netz: bool, netzoption: list[str]
) -> None:
    fern.antwort = _ohne_abbild
    name = _vorbereiten(fern, tmp_path, netz_beim_einrichten=netz, zeitlimit_befehl_s=600)
    erster = len(fern.aufrufe)
    bau = fern.argvs()[1][4]
    assert re.fullmatch(rf"sc-p1-vorbereitung-{name.rsplit(':', 1)[1]}-[0-9a-f]{{8}}", bau)
    assert _vorbereiten(fern, tmp_path, netz_beim_einrichten=netz) == name
    zweiter = fern.argvs()[erster + 1]
    assert zweiter[1] == "run" and zweiter[4] != bau  # je Bau ein eigener Name (A512)
    del fern.aufrufe[erster:]
    exec_ = ex(bau)
    assert fern.argvs() == [
        ["docker", "image", "inspect", name],
        [
            *["docker", "run", "-d", "--name", bau, *netzoption, "--init"],
            *["--memory", "4096m", "--cpus", "2", "--pids-limit", "512"],
            *["--cap-drop", "ALL", "--security-opt", "no-new-privileges"],
            *["--workdir", "/arbeit", "docker.io/library/python:3.13", "sleep", "infinity"],
        ],
        [*ex(bau, eingabe=True), "sh", "-c", "cat > /tmp/b.bundle"],
        [*exec_, "git", "init", "-q", "/arbeit"],
        [
            *exec_,
            "git",
            "-C",
            "/arbeit",
            "fetch",
            "-q",
            "/tmp/b.bundle",
            "refs/remotes/origin/main",
        ],
        [*exec_, "git", "-C", "/arbeit", "checkout", "-q", "-B", "main", "FETCH_HEAD"],
        [*exec_, "rm", "-f", "/tmp/b.bundle"],
        [
            *exec_,
            "timeout",
            "--signal=TERM",
            "--kill-after=10",
            "600",
            "sh",
            "-c",
            "pip install -e .",
        ],
        ["docker", "image", "inspect", name],  # inzwischen von einem anderen Bau fertig? (A512)
        ["docker", "commit", bau, name],
        ["docker", "rm", "-f", bau],
        ["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", "sc-vorbereitet-p1"],
        ["docker", "image", "rm", "sc-vorbereitet-p1:alt0000000000000"],
    ]
    assert fern.aufrufe[2].eingabe == b"BUENDEL"


def test_z3_gescheitertes_einrichten_laesst_den_lauf_scheitern(
    fern: Fernrechner, tmp_path: Path
) -> None:
    def antwort(aufruf: Aufruf) -> tuple[int, bytes]:
        if "pip install -e ." in aufruf.argv:
            return 1, b"Paket nicht gefunden"
        return _ohne_abbild(aufruf)

    fern.antwort = antwort
    with pytest.raises(ArbeitsplatzFehler, match="Paket nicht gefunden"):
        _vorbereiten(fern, tmp_path)
    befehle = [a[1] for a in fern.argvs()]
    assert "commit" not in befehle
    assert fern.argvs()[-1][:3] == ["docker", "rm", "-f"]


def test_z4_neues_abbild_bleibt_und_gescheitertes_entfernen_stoert_nicht(
    fern: Fernrechner, tmp_path: Path
) -> None:
    def antwort(aufruf: Aufruf) -> tuple[int, bytes]:
        if aufruf.argv[1:3] == ["image", "ls"]:
            name = next(a.argv[3] for a in fern.aufrufe if a.argv[1] == "commit")
            alt = "localhost/sc-vorbereitet-p1:alt0000000000000"
            return 0, f"{name}\n{alt}\n<none>:<none>\n".encode()
        if aufruf.argv[1:3] == ["image", "rm"]:
            return 1, b"image is in use"
        return _ohne_abbild(aufruf)

    fern.antwort = antwort
    name = _vorbereiten(fern, tmp_path)
    entfernt = [a[3] for a in fern.argvs() if a[1:3] == ["image", "rm"]]
    assert entfernt == ["localhost/sc-vorbereitet-p1:alt0000000000000"]
    assert name not in entfernt


class _Docker:
    """Ein Docker mit Zustand: Container-Namen sind eindeutig, `rm -f` entfernt jeden Namen.

    Der erste `einrichten`-Aufruf hält an, bis der Test ihn weiterlaufen lässt.
    """

    def __init__(self) -> None:
        self.container: set[str] = set()
        self.commits: list[str] = []
        self._sperre = threading.Lock()
        self.haelt = threading.Event()
        self.weiter = threading.Event()
        self._angehalten = False

    def antwort(self, aufruf: Aufruf) -> tuple[int, bytes]:
        a = aufruf.argv
        with self._sperre:
            if a[1:3] == ["image", "inspect"]:
                return (0, b"[]") if a[3] in self.commits else (1, b"No such image")
            if a[1] == "run":
                name = a[a.index("--name") + 1]
                if name in self.container:
                    return 125, b"Conflict. The container name is already in use"
                self.container.add(name)
                return 0, b"id\n"
            if a[1] == "rm":
                self.container.discard(a[-1])
                return 0, b""
            ziel = _exec_ziel(a) if a[1] == "exec" else a[2]
            if a[1] in ("exec", "commit") and ziel not in self.container:
                return 1, b"No such container"
            if a[1] == "commit":
                self.commits.append(a[3])
            anhalten = "pip install -e ." in a and not self._angehalten
            self._angehalten = self._angehalten or anhalten
        if anhalten:
            self.haelt.set()
            assert self.weiter.wait(10)
        return 0, b""


def test_z3_gleichzeitige_vorbereitung_entfernt_keinen_fremden_container(
    fern: Fernrechner, tmp_path: Path
) -> None:
    """Zwei Läufe eines Projekts bauen gleichzeitig: keiner räumt den Container des anderen ab."""
    docker = _Docker()
    fern.antwort = docker.antwort
    fehler: list[BaseException] = []

    def erster() -> None:
        try:
            _vorbereiten(fern, tmp_path)
        except BaseException as f:  # noqa: BLE001 - der Test wertet ihn aus
            fehler.append(f)

    faden = threading.Thread(target=erster)
    faden.start()
    try:
        assert docker.haelt.wait(10)
        fremd = set(docker.container)
        assert len(fremd) == 1
        try:
            _vorbereiten(fern, tmp_path)
        except ArbeitsplatzFehler:
            pass  # Ob der zweite Bau scheitert, ist gleich; er darf nur nichts Fremdes löschen.
        assert fremd <= docker.container, "der fremde Vorbereitungscontainer wurde entfernt"
    finally:
        docker.weiter.set()
        faden.join(10)
    assert fehler == []
    assert docker.container == set()
    assert len(docker.commits) == 1  # kein zweites Tag, also kein Abbild ohne Tag (A512)


# --- Arbeitscontainer --------------------------------------------------------------------------


def test_aufbauen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    platz.aufbauen(b"BUENDEL", "sc/aufgabe-7", "abc1234")
    git = [*ex(), "git", "-C", "/arbeit"]
    assert fern.argvs() == [
        [
            *["docker", "run", "-d", "--name", NAME, "--network", "none", "--init"],
            *["--memory", "4096m", "--cpus", "2", "--pids-limit", "512"],
            *["--cap-drop", "ALL", "--security-opt", "no-new-privileges"],
            *["--workdir", "/arbeit", ABBILD, "sleep", "infinity"],
        ],
        [*ex(eingabe=True), "sh", "-c", "cat > /tmp/b.bundle"],
        [*git, "fetch", "-q", "/tmp/b.bundle", "sc/aufgabe-7"],
        [*git, "checkout", "-q", "-f", "-B", "sc/aufgabe-7", "FETCH_HEAD"],
        [*git, "reset", "-q", "--hard", "abc1234"],
        [*git, "config", "user.name", "Schwabencode"],
        [*git, "config", "user.email", "schwabencode@localhost"],
    ]
    assert fern.aufrufe[1].eingabe == b"BUENDEL"
    assert not any("clean" in a for a in fern.argvs())


def test_aufbauen_scheitert_mit_der_ausgabe(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (128, b"fatal: kaputt") if "fetch" in a.argv else (0, b"")
    with pytest.raises(ArbeitsplatzFehler, match="kaputt"):
        platz.aufbauen(b"B", "sc/a", "abc1234")


@pytest.mark.parametrize(
    ("zweig", "commit"), [("-x", "abc1234"), ("sc/a", "HEAD"), ("a b", "abc1")]
)
def test_aufbauen_lehnt_ungueltiges_ab(
    fern: Fernrechner, platz: SandboxArbeitsplatz, zweig: str, commit: str
) -> None:
    with pytest.raises(ArbeitsplatzFehler):
        platz.aufbauen(b"B", zweig, commit)
    assert fern.aufrufe == []


def skriptaufruf(skript: str, pfad: str, *, eingabe: bool = False) -> list[str]:
    """V1: Prüfung und Zugriff in EINEM `sh -c` (`$1` = Baum, `$2` = Pfad), ein Aufruf je Befehl."""
    return [*ex(eingabe=eingabe), "sh", "-c", skript, "sh", "/arbeit", pfad]


def test_lesen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"\x00\xffbinaer")
    assert platz.lesen("a/b.txt") == b"\x00\xffbinaer"
    assert fern.argvs() == [skriptaufruf(_SKRIPT_LESEN, "a/b.txt")]


def test_lesen_einer_fehlenden_datei_scheitert(
    fern: Fernrechner, platz: SandboxArbeitsplatz
) -> None:
    fern.antwort = lambda a: (1, b"No such file")
    with pytest.raises(ArbeitsplatzFehler):
        platz.lesen("fehlt.txt")


def test_lesen_ueber_der_grenze_scheitert(
    fern: Fernrechner, platz: SandboxArbeitsplatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    from schwabencode_kern import ssh

    monkeypatch.setattr(ssh, "ROH_GRENZE", 3)
    fern.antwort = lambda a: (0, b"vier")
    with pytest.raises(ArbeitsplatzFehler, match="Grenze"):
        platz.lesen("gross.bin")


def test_schreiben(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    platz.schreiben("neu/datei.txt", b"Inhalt")
    assert fern.argvs() == [skriptaufruf(_SKRIPT_SCHREIBEN, "neu/datei.txt", eingabe=True)]
    assert fern.aufrufe[0].eingabe == b"Inhalt"


def test_loeschen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    platz.loeschen("alt.txt")
    assert fern.argvs() == [skriptaufruf(_SKRIPT_LOESCHEN, "alt.txt")]


def test_suchen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    zeilen = "".join(f"./a.py:{i}:treffer {i}\n" for i in range(1, 61)).encode()
    fern.antwort = lambda a: (0, zeilen)
    treffer = platz.suchen("treffer", ".")
    assert fern.argvs() == [skriptaufruf(_SKRIPT_SUCHEN_SANDBOX, ".", eingabe=True)]
    assert fern.aufrufe[0].eingabe == b"treffer\n"
    assert len(treffer) == 50
    assert treffer[0] == Treffer("a.py", 1, "treffer 1", "")
    # Die früheren grep-Optionen im argv stehen jetzt im Skript (Muster per stdin, A1450).
    for teil in ("LC_ALL=C", "grep -rnIFH", GIT_AUS, GIT_AUS_DATEI, "-f - -- "):
        assert teil in _SKRIPT_SUCHEN_SANDBOX, teil


def test_suchen_ohne_treffer_und_mit_fehler(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (1, b"")
    assert platz.suchen("nichts", "src") == []
    fern.antwort = lambda a: (2, b"grep: kaputt")
    with pytest.raises(ArbeitsplatzFehler):
        platz.suchen("x", "src")


def test_ausfuehren(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"3 passed")
    ergebnis = platz.ausfuehren("test", ["tests/a b.py", "$(x)"], 120)
    zeile = "pytest -q 'tests/a b.py' '$(x)'"
    assert fern.argvs() == [
        [
            *ex(),
            "timeout",
            "--signal=TERM",
            "--kill-after=10",
            "120",
            "sh",
            "-c",
            zeile,
        ]
    ]
    assert fern.aufrufe[0].zeitlimit_s > 120 + 10  # das äußere Zeitlimit lässt `timeout` Zeit
    assert ergebnis.ausgabe == "3 passed"
    assert not ergebnis.zeitlimit_erreicht


def test_ausfuehren_mit_zeitlimit(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (124, b"")
    assert platz.ausfuehren("test", [], 5).zeitlimit_erreicht


@pytest.mark.parametrize("befehl", ["deploy", "rm -rf /", ""])
def test_ausfuehren_nur_befehle_der_liste(
    fern: Fernrechner, platz: SandboxArbeitsplatz, befehl: str
) -> None:
    with pytest.raises(BefehlNichtErlaubt):
        platz.ausfuehren(befehl, [], 10)
    assert fern.aufrufe == []


def test_git(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    platz.git("commit", "-m", "Nachricht mit ' und ;")
    assert fern.argvs() == [
        [*ex(), "git", "-C", "/arbeit", "commit", "-m", "Nachricht mit ' und ;"]
    ]


@pytest.mark.parametrize("argumente", [("push",), ("reset", "--hard", "HEAD~1"), ("clean", "-fdx")])
def test_git_nur_feste_aufrufe(
    fern: Fernrechner, platz: SandboxArbeitsplatz, argumente: tuple[str, ...]
) -> None:
    with pytest.raises(BefehlNichtErlaubt):
        platz.git(*argumente)
    assert fern.aufrufe == []


def test_buendel_holen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"# v2 git bundle\n\x00roh")
    assert platz.buendel_holen("sc/a", "abc1234") == b"# v2 git bundle\n\x00roh"
    assert fern.argvs() == [
        [*ex(), "git", "-C", "/arbeit", "bundle", "create", "-", "abc1234..sc/a"]
    ]


def test_buendel_holen_scheitert(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (128, b"fatal: Refusing to create empty bundle")
    with pytest.raises(ArbeitsplatzFehler, match="empty bundle"):
        platz.buendel_holen("sc/a", "abc1234")
    with pytest.raises(ArbeitsplatzFehler):
        platz.buendel_holen("-x", "abc1234")


def test_abbauen(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    platz.abbauen()
    assert fern.argvs() == [["docker", "rm", "-f", NAME]]


def test_abbauen_mit_fehlerstatus_wirft(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    """A722 (Codex K8d Befund 6): Ein Exit ≠ 0 von `rm -f` wird nicht verschluckt."""
    fern.antwort = lambda a: (1, b"Error response from daemon: harmlos-abbau-8")
    with pytest.raises(ArbeitsplatzFehler, match="Abbau gescheitert: .*harmlos-abbau-8"):
        platz.abbauen()


def test_abbau_fehlerstatus_wird_in_der_handpruefung_protokolliert(
    fern: Fernrechner, platz: SandboxArbeitsplatz, caplog: pytest.LogCaptureFixture
) -> None:
    """A711 mit A722: Der Abbau der Handprüfung (`dienst._abbauen`) protokolliert auch einen
    Fehlerstatus der Laufzeit, statt ihn still zu übergehen; er wirft nicht weiter."""
    fern.antwort = lambda a: (1, b"Error response from daemon: harmlos-abbau-8")
    with caplog.at_level(logging.ERROR, logger=dienst.__name__):
        dienst._abbauen(platz)
    assert "Arbeitsplatz nicht abgebaut: ArbeitsplatzFehler: Abbau gescheitert" in caplog.text


# --- Pfadprüfung im Container ------------------------------------------------------------------


@pytest.mark.parametrize("methode", ["lesen", "schreiben", "loeschen", "suchen"])
def test_exit_9_ist_pfad_ausserhalb(
    fern: Fernrechner, platz: SandboxArbeitsplatz, methode: str
) -> None:
    fern.antwort = lambda a: (9, b"")
    aufrufe = {
        "lesen": lambda: platz.lesen("verweis/x"),
        "schreiben": lambda: platz.schreiben("verweis/x", b""),
        "loeschen": lambda: platz.loeschen("verweis/x"),
        "suchen": lambda: platz.suchen("x", "verweis"),
    }
    with pytest.raises(PfadAusserhalb):
        aufrufe[methode]()
    assert len(fern.aufrufe) == 1  # nach der Prüfung läuft nichts mehr


def test_anderer_fehler_der_pfadpruefung(fern: Fernrechner, platz: SandboxArbeitsplatz) -> None:
    fern.antwort = lambda a: (125, b"No such container")
    with pytest.raises(ArbeitsplatzFehler, match="No such container"):
        platz.lesen("a.txt")


@pytest.mark.parametrize(
    "pfad", ["../x", "/etc/passwd", "a/../../x", "a\x00b", "", "a\nb", "a\rb", "a\tb", "a\x7fb"]
)
def test_pfadregel_vor_jedem_aufruf(
    fern: Fernrechner, platz: SandboxArbeitsplatz, pfad: str
) -> None:
    with pytest.raises(PfadAusserhalb):
        platz.lesen(pfad)
    assert fern.aufrufe == []


def test_podman_statt_docker(fern: Fernrechner, tmp_path: Path) -> None:
    platz = SandboxArbeitsplatz(
        sitzung_ohne_verbindung(tmp_path), einstellung(laufzeit="podman"), ABBILD, NAME, {}
    )
    platz.abbauen()
    assert fern.argvs() == [["podman", "rm", "-f", NAME]]


def test_jeder_exec_traegt_die_git_werte_und_run_init(
    fern: Fernrechner, platz: SandboxArbeitsplatz, tmp_path: Path
) -> None:
    """Punkt 9 (A701): Im Container ist sonst `sleep infinity` PID 1 und sammelt keine Waisen ein.
    Wurzel: Die git-Wartung läuft in jedem exec im Vordergrund (A297). Netz: `--init`."""
    fern.antwort = _ohne_abbild
    _vorbereiten(fern, tmp_path)
    fern.antwort = lambda a: (0, b"")
    platz.aufbauen(b"B", "sc/a", "abc1234")
    platz.lesen("a.txt")
    platz.schreiben("b.txt", b"x")
    platz.loeschen("b.txt")
    platz.suchen("x", ".")
    platz.ausfuehren("test", [], 10)
    platz.git("status", "--porcelain")
    platz.buendel_holen("sc/a", "abc1234")
    argvs = fern.argvs()
    ausfuehrungen = [a for a in argvs if a[1] == "exec"]
    starts = [a for a in argvs if a[1] == "run"]
    assert len(ausfuehrungen) > 15 and len(starts) == 2
    for a in ausfuehrungen:
        name = a.index(_exec_ziel(a))
        assert a[name - len(GIT_WERTE) : name] == GIT_WERTE, a
    for a in starts:
        assert "--init" in a[: a.index("--memory")], a
