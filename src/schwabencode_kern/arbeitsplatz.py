# SPDX-License-Identifier: EUPL-1.2
"""Schnittstelle `Arbeitsplatz` und der lokale Arbeitsplatz (docs/spec/07 Abschnitte 1, 6, 7).

Der Orchestrator kennt nur die Schnittstelle. `LokalArbeitsplatz` arbeitet in einem temporären
Verzeichnis des Rechners und dient nur Tests und Messung; die Oberfläche bietet ihn nie an.
Er bekommt den Code-Schlüssel nie: Prozesse starten mit einer schmalen Umgebung.
"""

import contextlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Collection, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Treffer
from schwabencode_kern.ssh import prozess_ausfuehren

# Zweig- und Commit-Namen beginnen nie mit „-“, damit git sie nicht als Option liest.
REF_MUSTER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
COMMIT_MUSTER = re.compile(r"[0-9a-fA-F]{4,64}")

# Die automatische Wartung nach commit, fetch und push läuft im Vordergrund (A297). Losgelöst
# (Vorgabe seit git 2.47) gehörte sie keinem Aufrufer. Im Container würde sie zum Kind von
# PID 1, und ein Python-Prozess als PID 1 sammelt sie nie ein: Die Zombies häufen sich, bis
# keine Prozesse mehr starten. Die Wartung selbst bleibt, damit der Spiegel nicht verwildert.
# Wer git hier als Unterprozess startet (`git.py`, `LokalArbeitsplatz`), mischt die Werte in
# seine Umgebung.
GIT_WARTUNG_IM_VORDERGRUND: Mapping[str, str] = MappingProxyType(
    {
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "maintenance.autoDetach",
        "GIT_CONFIG_VALUE_0": "false",
        "GIT_CONFIG_KEY_1": "gc.autoDetach",
        "GIT_CONFIG_VALUE_1": "false",
    }
)

SUCHE_MAX_ZEILEN = 50
_GIT_ZEITLIMIT_S = 300
_NACHSPANN_S = 15  # 10 s bis zum harten Beenden durch `timeout` plus Reserve
_TREFFERZEILE = re.compile(r"(?P<datei>.*?):(?P<zeile>\d+):(?P<text>.*)")


class BefehlNichtErlaubt(Exception):
    """Unbekannter oder nicht erlaubter Befehlsname oder git-Aufruf; nichts wurde ausgeführt."""


class PfadAusserhalb(Exception):
    """Der Pfad verletzt die Pfadregel oder führt aus dem Arbeitsverzeichnis hinaus."""


class ArbeitsplatzFehler(Exception):
    """Eine Aufgabe des Arbeitsplatzes (Aufbau, Bündel) ist gescheitert."""


class Arbeitsplatz(Protocol):
    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        """Spielt das Bündel ein und setzt den Arbeitsstand auf `commit`."""

    def lesen(self, pfad: str) -> bytes:
        """Inhalt einer Datei im Arbeitsverzeichnis."""

    def schreiben(self, pfad: str, inhalt: bytes) -> None:
        """Schreibt eine Datei und legt fehlende Verzeichnisse an."""

    def loeschen(self, pfad: str) -> None:
        """Löscht eine Datei; eine fehlende Datei ist kein Fehler."""

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        """Wörtliche Suche (`-F`), höchstens 50 Treffer; Groß-/Kleinschreibung zählt."""

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        """`befehl` ist ein Name aus der Befehlsliste des Projekts, nie eine Befehlszeile."""

    def git(self, *argumente: str) -> Befehlsergebnis:
        """Nur die festen Aufrufe aus 07 Abschnitt 6."""

    def buendel_holen(self, zweig: str, basis: str) -> bytes:
        """Die Commits von `basis` bis `zweig` als git-Bündel."""

    def abbauen(self) -> None:
        """Entfernt den Arbeitsplatz. Scheitert das, `ArbeitsplatzFehler` (Sandbox, A722); der
        Aufrufer fängt ihn, wenn der Abbau nur Aufräumen ist (Handprüfung, A711)."""


def _hat_steuerzeichen(text: str) -> bool:
    """Dieselbe Menge wie `[[:cntrl:]]` in den Pfadskripten (LC_ALL=C): unter 0x20 und 0x7f."""
    return any(ord(zeichen) < 0x20 or ord(zeichen) == 0x7F for zeichen in text)


def pfad_pruefen(pfad: str) -> None:
    """Die Pfadregel aus 07 Abschnitt 1 (ohne die `realpath`-Prüfung, die das Zielsystem macht).
    Ebenfalls verboten sind Pfade, die das Dateisystem nicht kodieren kann (os.fsencode), und
    jede Pfadkomponente `.git` (wie `arbeitsschleife._lesepfad`): dort liegen Konfiguration und
    Verlauf des Arbeitsplatzes, nie Projektdateien. Ein Steuerzeichen (unter 0x20, dazu 0x7f,
    auch NUL) ist verboten (A1556): Die Skripte im Ziel lehnen es ebenso ab."""
    teile = pfad.split("/")
    if not pfad or pfad.startswith("/") or ".." in teile or ".git" in teile:
        raise PfadAusserhalb(f"Pfad nicht erlaubt: {pfad!r}")
    if _hat_steuerzeichen(pfad):
        raise PfadAusserhalb(f"Pfad nicht erlaubt: {pfad!r}")
    try:
        os.fsencode(pfad)
    except UnicodeEncodeError as fehler:
        raise PfadAusserhalb(f"Pfad nicht erlaubt: {pfad!r}") from fehler


def muster_suchbar(muster: str) -> bool:
    r"""Prüft das Suchmuster für Arbeitsplatz- und Git-Suchen.

    Muster mit NUL oder ohne Darstellung durch os.fsencode kann grep nicht als Argument
    erhalten (A1417); die Sandbox übergibt es per stdin und lehnt es für denselben Vertrag
    ab (A1450). Ein \n macht daraus eine Musterliste (A1434). Ein \r nimmt grep an, doch
    Arbeitsplatz- und Git-Suchen lehnen es als Zeilengrenze ab (A1434, A1454).
    """
    if "\x00" in muster or "\n" in muster or "\r" in muster:
        return False
    try:
        os.fsencode(muster)
    except UnicodeEncodeError:
        return False
    return True


def git_aufruf_pruefen(argumente: tuple[str, ...]) -> None:
    """Lässt nur die festen git-Aufrufe aus 07 Abschnitt 6 durch."""
    match argumente:
        case ("status", "--porcelain") | ("add", "-A") | ("rev-parse", "HEAD") | ("clean", "-fd"):
            return
        case ("commit", "-m", nachricht) if "\x00" not in nachricht:
            return
        case ("reset", "--hard", commit) | ("diff", "--stat", commit) if COMMIT_MUSTER.fullmatch(
            commit
        ):
            return
    raise BefehlNichtErlaubt("git-Aufruf nicht erlaubt: " + " ".join(argumente))


class LokalArbeitsplatz:
    def __init__(self, befehle: Mapping[str, str], erlaubt: Collection[str]) -> None:
        # Ohne `ALLOW_MISSING` meldet `realpath` einen Auflösungsfehler (Schleife, Datei als
        # Ordner) nicht: der Start wird verweigert, die Prüfung nicht abgeschwächt (A1662).
        if not hasattr(os.path, "ALLOW_MISSING"):
            raise ArbeitsplatzFehler(
                "os.path.ALLOW_MISSING fehlt: der lokale Arbeitsplatz braucht Python ab 3.13.4"
            )
        self._befehle = dict(befehle)
        self._erlaubt = frozenset(erlaubt)
        # `resolve`, damit der Vergleich mit `realpath` nicht an einem Verweis auf /tmp scheitert.
        self._wurzel = Path(tempfile.mkdtemp(prefix="sc-lokal-")).resolve()
        self.arbeitsverzeichnis = self._wurzel / "arbeit"
        self.arbeitsverzeichnis.mkdir()
        self._heim = self._wurzel / "heim"
        self._heim.mkdir()

    def _umgebung(self) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(self._heim),
            "LANG": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            **GIT_WARTUNG_IM_VORDERGRUND,  # keine verwaisten Wartungsprozesse (A297)
        }

    def _innen(self, aufgeloest: str) -> bool:
        try:
            teile = Path(aufgeloest).relative_to(self.arbeitsverzeichnis).parts
        except ValueError:
            return False
        return all(teil.casefold() != ".git" for teil in teile)  # auch `.GIT` (A1594)

    def im_baum(self, pfad: Path) -> bool:
        """Liegt der aufgelöste Pfad (realpath, `pfad` ist absolut) im Arbeitsbaum, ohne
        Komponente `.git` (A1546)? Ein Verweis auf `.git` umgeht sonst die Sperre der
        Pfadkomponente in `pfad_pruefen`."""
        return self._innen(os.path.realpath(pfad))

    def _aufloesen(self, pfad: str) -> Path:
        """Der eine aufgelöste Pfad p (A1639): was geprüft wird, ist das, worauf zugegriffen
        wird. Jeder Auflösungsfehler ist `PfadAusserhalb`: Schleife (ELOOP), Datei als Ordner
        (ENOTDIR) und ein Pfad ab 4096 Byte (ENAMETOOLONG, gemessen: 4095 geht, 4096 nicht)."""
        pfad_pruefen(pfad)
        try:
            ziel = os.path.realpath(self.arbeitsverzeichnis / pfad, strict=os.path.ALLOW_MISSING)
        except OSError as fehler:
            raise PfadAusserhalb(f"Pfad nicht auflösbar: {pfad!r}") from fehler
        if not self._innen(ziel) or _hat_steuerzeichen(ziel):  # auch ein Verweis darauf (A1663)
            raise PfadAusserhalb(f"Pfad verlässt das Arbeitsverzeichnis oder .git: {pfad!r}")
        return Path(ziel)

    def _git_pflicht(self, *argumente: str) -> None:
        ergebnis = prozess_ausfuehren(
            ["git", *argumente],
            cwd=self.arbeitsverzeichnis,
            env=self._umgebung(),
            zeitlimit_s=_GIT_ZEITLIMIT_S,
        )
        if ergebnis.exit_code != 0:
            raise ArbeitsplatzFehler(f"git {argumente[0]} gescheitert: {ergebnis.ausgabe.strip()}")

    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        if not REF_MUSTER.fullmatch(zweig) or not COMMIT_MUSTER.fullmatch(commit):
            raise ArbeitsplatzFehler("ungültiger Zweig oder Commit")
        datei = self._wurzel / "b.bundle"
        datei.write_bytes(buendel)
        if not (self.arbeitsverzeichnis / ".git").exists():
            self._git_pflicht("init", "-q")
        self._git_pflicht("fetch", "-q", str(datei), zweig)
        self._git_pflicht("checkout", "-q", "-B", zweig, "FETCH_HEAD")
        self._git_pflicht("reset", "-q", "--hard", commit)
        self._git_pflicht("config", "user.name", "Schwabencode")
        self._git_pflicht("config", "user.email", "schwabencode@localhost")

    def lesen(self, pfad: str) -> bytes:
        return self._aufloesen(pfad).read_bytes()

    def schreiben(self, pfad: str, inhalt: bytes) -> None:
        ziel = self._aufloesen(pfad)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(inhalt)

    def loeschen(self, pfad: str) -> None:
        # Der Verweis selbst wird entfernt (A1650): p und der aufgelöste Elternpfad r sind
        # geprüft, zugegriffen wird auf r/Blattname. Eine Schleife am Blatt scheitert schon
        # an p (Sandbox und SSH entfernen den Verweis, S2).
        self._aufloesen(pfad)
        kopf, _, blatt = pfad.rpartition("/")
        # Ein leeres Blatt (`v/`) oder `.` würde über pathlib auf das Ziel statt den Verweis zeigen.
        if blatt in ("", ".") or blatt.casefold() == ".git":
            raise PfadAusserhalb(f"Pfad nicht erlaubt: {pfad!r}")
        eltern = self._aufloesen(kopf or ".")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(eltern / blatt)

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        ziel = self._aufloesen(pfad)  # gesucht wird in p, nicht im Rohpfad (A1639)
        if not muster_suchbar(muster):
            return []
        rel = str(ziel.relative_to(self.arbeitsverzeichnis))
        ergebnis = prozess_ausfuehren(
            [
                "grep",
                "-rnIFH",
                "--exclude-dir=[.][gG][iI][tT]",  # jede Schreibweise, wie `casefold` (A1594)
                "--exclude=[.][gG][iI][tT]",
                "-e",
                muster,
                "--",
                rel if rel == "." else f"./{rel}",  # ein Pfad `-` wäre sonst stdin
            ],
            cwd=self.arbeitsverzeichnis,
            # LC_ALL=C: grep -I hält unter UTF-8 Byte 0xE4 für binär (0 Treffer); C zählt nur NUL.
            env={**self._umgebung(), "LC_ALL": "C"},
            zeitlimit_s=_GIT_ZEITLIMIT_S,
        )
        treffer: list[Treffer] = []
        for zeile in ergebnis.ausgabe.splitlines():
            if (m := _TREFFERZEILE.fullmatch(zeile)) is not None:
                datei = m.group("datei").removeprefix("./")
                treffer.append(Treffer(datei, int(m.group("zeile")), m.group("text"), ""))
                if len(treffer) == SUCHE_MAX_ZEILEN:
                    break
        if not treffer and ergebnis.exit_code > 1:
            raise ArbeitsplatzFehler(f"Suche gescheitert: {ergebnis.ausgabe.strip()}")
        return treffer

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        if befehl not in self._erlaubt or befehl not in self._befehle:
            raise BefehlNichtErlaubt(f"Befehl nicht erlaubt: {befehl!r}")
        if zeitlimit_s < 1:
            raise ValueError("Zeitlimit muss mindestens 1 Sekunde sein")
        zeile = " ".join([self._befehle[befehl], *(shlex.quote(a) for a in argumente)])
        return prozess_ausfuehren(
            ["timeout", "--signal=TERM", "--kill-after=10", str(zeitlimit_s), "sh", "-c", zeile],
            cwd=self.arbeitsverzeichnis,
            env=self._umgebung(),
            zeitlimit_s=zeitlimit_s + _NACHSPANN_S,
            unter_timeout=True,
        )

    def git(self, *argumente: str) -> Befehlsergebnis:
        git_aufruf_pruefen(argumente)
        return prozess_ausfuehren(
            ["git", *argumente],
            cwd=self.arbeitsverzeichnis,
            env=self._umgebung(),
            zeitlimit_s=_GIT_ZEITLIMIT_S,
        )

    def buendel_holen(self, zweig: str, basis: str) -> bytes:
        if not REF_MUSTER.fullmatch(zweig) or not REF_MUSTER.fullmatch(basis):
            raise ArbeitsplatzFehler("ungültiger Zweig oder ungültige Basis")
        # Roh und getrennt von stderr, weil auf stdout Bytes stehen, die kein Text sind.
        lauf = subprocess.run(
            ["git", "bundle", "create", "-", f"{basis}..{zweig}"],
            cwd=self.arbeitsverzeichnis,
            env=self._umgebung(),
            capture_output=True,
            timeout=_GIT_ZEITLIMIT_S,
            check=False,
        )
        if lauf.returncode != 0:
            raise ArbeitsplatzFehler("Bündel: " + lauf.stderr.decode("utf-8", errors="replace"))
        return lauf.stdout

    def abbauen(self) -> None:
        shutil.rmtree(self._wurzel, ignore_errors=True)


# --- Sandbox und Dev-SSH (07 Abschnitte 4 und 5) ----------------------------------------------
# Angehängt, ohne eine Zeile darüber zu ändern (Weisung des Leitstands); deshalb stehen die
# zusätzlichen Importe hier. Beide Umsetzungen laufen nur über `ssh.py`, nie über subprocess.

import fnmatch  # noqa: E402
import hashlib  # noqa: E402
import secrets  # noqa: E402
from dataclasses import dataclass  # noqa: E402

from schwabencode_kern import ssh  # noqa: E402

# Dateien des Hauptzweigs, die in den Schlüssel des vorbereiteten Abbilds eingehen (07 §4).
ABBILD_DATEIEN = (
    "pyproject.toml",
    "requirements*.txt",
    "uv.lock",
    "poetry.lock",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "composer.json",
    "composer.lock",
    "go.mod",
    "go.sum",
    "Cargo.toml",
    "Cargo.lock",
    "Gemfile",
    "Gemfile.lock",
)
ARBEIT = "/arbeit"
PFAD_AUSSERHALB_EXIT = 9
# V1 (F3-B1, A1639): Prüfung und Zugriff im selben `sh -c` an EINEM aufgelösten Pfad `p`.
# $1 = Baum, $2 = Pfad. `pr` löst auf (`realpath -m`, `.` bewahrt abschließende Zeilenumbrüche)
# und lehnt mit Exit 9 ab: Steuerzeichen (A1556), Orte außerhalb des Baums, `.git` in jeder
# Schreibweise (A1546, A1594) und Pfade ab 4096 Byte. `-ef` verlangt Einigkeit mit dem Kernel.
# `wc` und `-ef` sind aus Teil A vorausgesetzt. Fehlt realpath, scheitert es geschlossen (A1548).
_V1_VOR = (
    "LC_ALL=C; export LC_ALL; "
    'pr() { r=$(realpath -m -- "$1" && printf .) || exit 9; r=${r%?.}; '
    'case "$r" in *[[:cntrl:]]*) exit 9;; esac; '
    'case "$r" in "$v"|"$v"/*) ;; *) exit 9;; esac; '
    'case "${r#"$v"}" in */[.][gG][iI][tT]|*/[.][gG][iI][tT]/*) exit 9;; esac; '
    '[ "$(printf %s "$r" | wc -c)" -lt 4096 ] || exit 9; }; '
    'v=$(realpath -m -- "$1" && printf .) || exit 9; v=${v%?.}; '
    'case "$v" in *[[:cntrl:]]*) exit 9;; /?*) ;; *) exit 9;; esac; '
    'pr "$1/$2"; p=$r; '
    'if [ -e "$1/$2" ]; then [ "$p" -ef "$1/$2" ] || exit 9; elif [ -e "$p" ]; then exit 2; fi; '
)
_SKRIPT_LESEN = _V1_VOR + 'exec cat -- "$p"'
# `--`, damit ein Pfad mit führendem „-“ keine Option wird (A511).
_SKRIPT_SCHREIBEN = _V1_VOR + 'mkdir -p -- "${p%/*}" && exec cat > "$p"'
# Der Verweis selbst wird entfernt (A1593, A1650): p und der Elternpfad r sind geprüft,
# zugegriffen wird auf r/Blattname.
_SKRIPT_LOESCHEN = (
    _V1_VOR + 'case "${2##*/}" in [.][gG][iI][tT]) exit 9;; esac; '
    'case "$2" in */*) d=${2%/*};; *) d=.;; esac; pr "$1/$d"; exec rm -f -- "$r/${2##*/}"'
)
_SUCHEN_VOR = (
    _V1_VOR + 'r=${p#"$v"}; r=${r#/}; [ -n "$r" ] || r=.; cd -P -- "$v" || exit 9; '
    # jede Schreibweise von `.git` wie Lokal (A1594), auch eine gewöhnliche Datei `.git`
    "exec grep -rnIFH --exclude-dir='[.][gG][iI][tT]' --exclude='[.][gG][iI][tT]' "
)
# Sandbox: Muster per stdin, weil docker exec ungültiges UTF-8 in argv ersetzt (A1450).
_SKRIPT_SUCHEN_SANDBOX = _SUCHEN_VOR + '-f - -- "$r"'
_SKRIPT_SUCHEN_SSH = _SUCHEN_VOR + '-e "$3" -- "$r"'
_TIMEOUT = ("timeout", "--signal=TERM", "--kill-after=10")
_GIT_NUTZER = (("user.name", "Schwabencode"), ("user.email", "schwabencode@localhost"))
_LAUFZEITEN = frozenset({"podman", "docker"})
# Container- und Abbildnamen: Docker verlangt Kleinbuchstaben.
_NAME_KLEIN = re.compile(r"[a-z0-9][a-z0-9_.-]*")
_ABBILD = re.compile(r"[A-Za-z0-9]\S*")
_BASIS = re.compile(r"(?:/[^/\s\x00]+)+")
_ENTFERNBAR = re.compile(r"(?:/[^/\s\x00]+)+/sc-[1-9][0-9]*")


def befehlszeile(
    befehle: Mapping[str, str], erlaubt: Collection[str], befehl: str, argumente: list[str]
) -> str:
    """Befehlszeile zum Namen aus `[befehle]`, jedes Argument einzeln mit `shlex.quote` (07 §1)."""
    if befehl not in erlaubt or befehl not in befehle:
        raise BefehlNichtErlaubt(f"Befehl nicht erlaubt: {befehl!r}")
    return " ".join([befehle[befehl], *(shlex.quote(a) for a in argumente)])


def erlaubte_befehle(befehle: Mapping[str, str], liste: Collection[str]) -> frozenset[str]:
    """`Umgebung.erlaubte_befehle` (02): leer heißt alle Befehle aus `projekt.toml`."""
    if not liste:
        return frozenset(befehle)
    return frozenset(liste) & frozenset(befehle)


def _ausserhalb(exit_code: int, pfad: str | None) -> None:
    """Exit 9 des V1-Skripts heißt `PfadAusserhalb`; jeder andere Exit ≠ 0 bleibt Sache des
    Aufrufers (`ArbeitsplatzFehler`, A1659). Ohne `pfad` gibt es keine Pfadprüfung."""
    if pfad is not None and exit_code == PFAD_AUSSERHALB_EXIT:
        raise PfadAusserhalb(f"Pfad verlässt das Arbeitsverzeichnis oder .git: {pfad!r}")


def _treffer_lesen(ergebnis: Befehlsergebnis, pfad: str) -> list[Treffer]:
    _ausserhalb(ergebnis.exit_code, pfad)  # Exit 9 VOR `exit_code > 1`
    treffer: list[Treffer] = []
    for zeile in ergebnis.ausgabe.splitlines():
        if (m := _TREFFERZEILE.fullmatch(zeile)) is not None:
            datei = m.group("datei").removeprefix("./")
            treffer.append(Treffer(datei, int(m.group("zeile")), m.group("text"), ""))
            if len(treffer) == SUCHE_MAX_ZEILEN:
                break
    if not treffer and ergebnis.exit_code > 1:
        raise ArbeitsplatzFehler(f"Suche gescheitert: {ergebnis.ausgabe.strip()}")
    return treffer


def _pflicht(ergebnis: Befehlsergebnis, was: str, pfad: str | None = None) -> Befehlsergebnis:
    _ausserhalb(ergebnis.exit_code, pfad)
    if ergebnis.exit_code != 0:
        raise ArbeitsplatzFehler(f"{was} gescheitert: {ergebnis.ausgabe.strip()}")
    return ergebnis


def _roh_pflicht(ergebnis: ssh.Rohergebnis, was: str, pfad: str | None = None) -> bytes:
    _ausserhalb(ergebnis.exit_code, pfad)
    if ergebnis.exit_code != 0:
        raise ArbeitsplatzFehler(f"{was} gescheitert: {ergebnis.fehler.strip()}")
    if ergebnis.abgeschnitten:
        raise ArbeitsplatzFehler(f"{was}: Ausgabe über der Grenze von {ssh.ROH_GRENZE} Bytes")
    return ergebnis.stdout


def _aufbau_pruefen(zweig: str, commit: str) -> None:
    if not REF_MUSTER.fullmatch(zweig) or not COMMIT_MUSTER.fullmatch(commit):
        raise ArbeitsplatzFehler("ungültiger Zweig oder Commit")


def _buendel_pruefen(zweig: str, basis: str) -> str:
    if not REF_MUSTER.fullmatch(zweig) or not REF_MUSTER.fullmatch(basis):
        raise ArbeitsplatzFehler("ungültiger Zweig oder ungültige Basis")
    return f"{basis}..{zweig}"


# --- Sandbox (07 §4) ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SandboxEinstellung:
    """`Projekt.sandbox_laufzeit` und `[sandbox]` samt Befehl `einrichten` aus `projekt.toml`."""

    laufzeit: str
    abbild: str
    einrichten: str
    netz_beim_einrichten: bool = True
    speicher_mb: int = 4096
    cpus: float = 2
    zeitlimit_befehl_s: int = 900

    def __post_init__(self) -> None:
        if self.laufzeit not in _LAUFZEITEN:
            raise ValueError("sandbox_laufzeit ist podman oder docker")
        if not _ABBILD.fullmatch(self.abbild):
            raise ValueError(f"ungültiges Abbild: {self.abbild!r}")
        if self.speicher_mb < 1 or self.cpus <= 0 or self.zeitlimit_befehl_s < 1:
            raise ValueError("speicher_mb, cpus und zeitlimit_befehl_s müssen positiv sein")

    def grenzen(self) -> list[str]:
        """Die Optionen des Arbeitscontainers aus 07 §4 nach dem Netz, wörtlich."""
        return [
            *("--memory", f"{self.speicher_mb}m", "--cpus", f"{self.cpus:g}"),
            *("--pids-limit", "512", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"),
            *("--workdir", ARBEIT),
        ]


def _klein(wert: str, was: str) -> str:
    if not _NAME_KLEIN.fullmatch(wert):
        raise ValueError(f"ungültige {was}: {wert!r}")
    return wert


def container_name(projekt_id: str, aufgabe_id: int, lauf_nummer: int) -> str:
    """`sc-<projekt_id>-<aufgabe_id>-<lauf_nummer>` (07 §4)."""
    if aufgabe_id < 1 or lauf_nummer < 1:
        raise ValueError("Aufgabe und Lauf zählen ab 1")
    return f"sc-{_klein(projekt_id, 'Projektkennung')}-{aufgabe_id}-{lauf_nummer}"


def handcontainer_name(projekt_id: str, aufgabe_id: int) -> str:
    """`sc-<projekt_id>-<aufgabe_id>-hand-<8 hex>`: Container einer Prüfung von Hand (A706). Sie
    hat keinen Lauf, also keine Nummer; der Zufallsteil trennt gleichzeitige Prüfungen. Erkennbar
    ist der Name nur am ganzen Ende `-<aufgabe_id>-hand-<8 hex>`, denn ein Projekt darf selbst
    `-hand-` im Namen tragen."""
    if aufgabe_id < 1:
        raise ValueError("Aufgaben zählen ab 1")
    return f"sc-{_klein(projekt_id, 'Projektkennung')}-{aufgabe_id}-hand-{secrets.token_hex(4)}"


def abbild_name(projekt_id: str, schluessel: str) -> str:
    """`sc-vorbereitet-<projekt_id>:<erste 16 Zeichen des Schlüssels>`."""
    if not re.fullmatch(r"[0-9a-f]{64}", schluessel):
        raise ValueError("Schlüssel ist ein SHA-256 in Hex")
    return f"sc-vorbereitet-{_klein(projekt_id, 'Projektkennung')}:{schluessel[:16]}"


def abbild_schluessel(abbild: str, einrichten: str, dateien: Mapping[str, bytes]) -> str:
    """SHA-256 über Abbild, Befehlszeile `einrichten` und die Dateien der festen Liste.

    Kodierung: `abbild NUL einrichten NUL`, danach je Datei in der Reihenfolge der Liste
    `name NUL länge NUL inhalt`. Nur Dateien der Wurzel zählen, alles andere fällt heraus.
    """
    summe = hashlib.sha256(f"{abbild}\0{einrichten}\0".encode())
    for muster in ABBILD_DATEIEN:
        for name in sorted(n for n in dateien if "/" not in n and fnmatch.fnmatchcase(n, muster)):
            inhalt = dateien[name]
            summe.update(f"{name}\0{len(inhalt)}\0".encode() + inhalt)
    return summe.hexdigest()


def _exec_vorsatz(lz: str, name: str, *, eingabe: bool = False) -> list[str]:
    """`<lz> exec [-i] -e … <name>`: Jeder Befehl im Container läuft mit den git-Werten aus A297,
    auch git aus `einrichten`, Projekttests und Beweisen (Punkt 9 aus K8, A701). PID 1 ist dort
    ohne `--init` `sleep infinity` und sammelt keine Waisen ein."""
    werte = [x for k, v in GIT_WARTUNG_IM_VORDERGRUND.items() for x in ("-e", f"{k}={v}")]
    return [lz, "exec", *(["-i"] if eingabe else []), *werte, name]


def _fern(
    sitzung: ssh.SshSitzung,
    argv: list[str],
    eingabe: bytes | None = None,
    *,
    zeitlimit_s: int = _GIT_ZEITLIMIT_S,
    verzeichnis: str | None = None,
) -> Befehlsergebnis:
    return ssh.ausfuehren(sitzung, argv, eingabe, zeitlimit_s=zeitlimit_s, verzeichnis=verzeichnis)


# `sc-<projekt>-<aufgabe>-<lauf>` (07 §4); Hand- und Vorbereitungscontainer passen nicht: deren
# letzte Glieder sind keine kurzen Zahlen (`hand-<hex>`, `<16 hex>-<8 hex>`).
_LAUFCONTAINER = re.compile(
    r"sc-(?P<projekt>[a-z0-9][a-z0-9_.-]*)-(?P<aufgabe>[1-9][0-9]{0,8})-(?P<lauf>[1-9][0-9]{0,8})"
)


@dataclass(frozen=True)
class Laufcontainer:
    name: str
    projekt: str
    aufgabe_id: int
    lauf_nummer: int


def _laufzeit(laufzeit: str) -> str:
    if laufzeit not in _LAUFZEITEN:
        raise ValueError(f"unbekannte Container-Laufzeit: {laufzeit!r}")
    return laufzeit


def laufcontainer(sitzung: ssh.SshSitzung, laufzeit: str) -> list[Laufcontainer]:
    """Die Container eines Laufs auf dem Sandbox-Rechner, auch angehaltene (07 Z.111)."""
    argv = [_laufzeit(laufzeit), "ps", "-a", "--filter", "name=^sc-", "--format", "{{.Names}}"]
    gefunden = []
    for zeile in _pflicht(_fern(sitzung, argv), "Container auflisten").ausgabe.splitlines():
        if m := _LAUFCONTAINER.fullmatch(zeile.strip()):
            gefunden.append(Laufcontainer(m[0], m["projekt"], int(m["aufgabe"]), int(m["lauf"])))
    return gefunden


def container_entfernen(sitzung: ssh.SshSitzung, laufzeit: str, c: Laufcontainer) -> None:
    if not _LAUFCONTAINER.fullmatch(c.name):
        raise ValueError(f"kein Laufcontainer: {c.name!r}")
    _pflicht(_fern(sitzung, [_laufzeit(laufzeit), "rm", "-f", c.name]), "Container entfernen")


def abbild_vorbereiten(
    sitzung: ssh.SshSitzung,
    einstellung: SandboxEinstellung,
    projekt_id: str,
    hauptzweig: str,
    buendel: bytes,
    dateien: Mapping[str, bytes],
) -> str:
    """Liefert den Namen des vorbereiteten Abbilds und baut es, wenn es noch fehlt (07 §4).

    `buendel` kommt aus `git.hauptzweig_buendel`, `dateien` aus `git.abbild_dateien`: der
    Code-Schlüssel bleibt im Worker. Scheitert `einrichten`, scheitert der Aufruf mit der Ausgabe.
    """
    lz = einstellung.laufzeit
    if not REF_MUSTER.fullmatch(hauptzweig):
        raise ArbeitsplatzFehler("ungültiger Hauptzweig")
    schluessel = abbild_schluessel(einstellung.abbild, einstellung.einrichten, dateien)
    name = abbild_name(projekt_id, schluessel)
    pruefung = ["image", "exists"] if lz == "podman" else ["image", "inspect"]
    if _fern(sitzung, [lz, *pruefung, name]).exit_code == 0:
        return name
    # Je Bau eindeutig: ein gleichzeitiger Bau desselben Abbilds hat seinen eigenen Container, und
    # das `rm -f` unten trifft nur diesen (A505, A512).
    bau = f"sc-{projekt_id}-vorbereitung-{schluessel[:16]}-{secrets.token_hex(4)}"
    im_bau = _exec_vorsatz(lz, bau)
    netz = [] if einstellung.netz_beim_einrichten else ["--network", "none"]
    z = einstellung.zeitlimit_befehl_s
    try:
        # `--init`: ein init als PID 1 sammelt, was trotzdem verwaist (A701).
        start = [lz, "run", "-d", "--name", bau, *netz, "--init", *einstellung.grenzen()]
        _pflicht(_fern(sitzung, [*start, einstellung.abbild, "sleep", "infinity"]), "Start")
        einspielen = [*_exec_vorsatz(lz, bau, eingabe=True), "sh", "-c", "cat > /tmp/b.bundle"]
        _pflicht(_fern(sitzung, einspielen, buendel), "Bündel")
        for schritt in (
            ["git", "init", "-q", ARBEIT],
            [
                "git",
                "-C",
                ARBEIT,
                "fetch",
                "-q",
                "/tmp/b.bundle",
                f"refs/remotes/origin/{hauptzweig}",
            ],
            ["git", "-C", ARBEIT, "checkout", "-q", "-B", hauptzweig, "FETCH_HEAD"],
            ["rm", "-f", "/tmp/b.bundle"],
        ):
            _pflicht(_fern(sitzung, [*im_bau, *schritt]), schritt[0])
        befehl = [*im_bau, *_TIMEOUT, str(z), "sh", "-c", einstellung.einrichten]
        _pflicht(_fern(sitzung, befehl, zeitlimit_s=z + _NACHSPANN_S), "einrichten")
        # Ein gleichzeitiger Bau kann das Abbild inzwischen fertig haben. Ein zweiter `commit` auf
        # dasselbe Tag ließe ein Abbild ohne Tag zurück, das niemand mehr entfernt (A512).
        if _fern(sitzung, [lz, *pruefung, name]).exit_code != 0:
            _pflicht(_fern(sitzung, [lz, "commit", bau, name]), "commit")
    finally:
        _fern(sitzung, [lz, "rm", "-f", bau])
    _aeltere_abbilder_entfernen(sitzung, lz, projekt_id, name)
    return name


def _aeltere_abbilder_entfernen(
    sitzung: ssh.SshSitzung, lz: str, projekt_id: str, behalten: str
) -> None:
    """Entfernt ältere Abbilder des Projekts; eines in Gebrauch bleibt bis zum nächsten Bau."""
    repo = f"sc-vorbereitet-{projekt_id}"
    liste = _fern(sitzung, [lz, "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", repo])
    if liste.exit_code != 0:
        return
    for zeile in liste.ausgabe.splitlines():
        name, _, marke = zeile.strip().rpartition(":")
        if name.rsplit("/", 1)[-1] == repo and marke and f"{repo}:{marke}" != behalten:
            _fern(sitzung, [lz, "image", "rm", zeile.strip()])


class SandboxArbeitsplatz:
    """Arbeitscontainer auf dem Sandbox-Rechner, gesteuert über SSH (07 §4).

    In der Sandbox sind alle Befehle aus `projekt.toml` erlaubt (02 Umgebung).
    """

    def __init__(
        self,
        sitzung: ssh.SshSitzung,
        einstellung: SandboxEinstellung,
        abbild: str,
        name: str,
        befehle: Mapping[str, str],
    ) -> None:
        if not _ABBILD.fullmatch(abbild):
            raise ValueError(f"ungültiges Abbild: {abbild!r}")
        self._sitzung = sitzung
        self._einstellung = einstellung
        self._abbild = abbild
        self.name = _klein(name, "Containername")
        self._befehle = dict(befehle)

    def _exec(self, *argv: str, eingabe: bool = False) -> list[str]:
        return [*_exec_vorsatz(self._einstellung.laufzeit, self.name, eingabe=eingabe), *argv]

    def _skript(self, skript: str, pfad: str, *, eingabe: bool = False) -> list[str]:
        """Prüfung und Zugriff in EINEM Aufruf (V1): `$1` = Baum, `$2` = Pfad."""
        pfad_pruefen(pfad)
        return self._exec("sh", "-c", skript, "sh", ARBEIT, pfad, eingabe=eingabe)

    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        _aufbau_pruefen(zweig, commit)
        lz = self._einstellung.laufzeit
        start = [lz, "run", "-d", "--name", self.name, "--network", "none", "--init"]  # A701
        argv = [*start, *self._einstellung.grenzen(), self._abbild, "sleep", "infinity"]
        _pflicht(_fern(self._sitzung, argv), "Start")
        einspielen = self._exec("sh", "-c", "cat > /tmp/b.bundle", eingabe=True)
        _pflicht(_fern(self._sitzung, einspielen, buendel), "Bündel")
        git = ("git", "-C", ARBEIT)
        for schritt in (
            ("fetch", "-q", "/tmp/b.bundle", zweig),
            # `-f`: `einrichten` darf verfolgte Dateien geändert haben (etwa eine Sperrdatei),
            # `reset --hard` verwirft das ohnehin; Unverfolgtes bleibt (A511).
            ("checkout", "-q", "-f", "-B", zweig, "FETCH_HEAD"),
            ("reset", "-q", "--hard", commit),
            *(("config", schluessel, wert) for schluessel, wert in _GIT_NUTZER),
        ):
            _pflicht(_fern(self._sitzung, self._exec(*git, *schritt)), f"git {schritt[0]}")

    def lesen(self, pfad: str) -> bytes:
        roh = ssh.ausfuehren_roh(self._sitzung, self._skript(_SKRIPT_LESEN, pfad))
        return _roh_pflicht(roh, "Lesen", pfad)

    def schreiben(self, pfad: str, inhalt: bytes) -> None:
        argv = self._skript(_SKRIPT_SCHREIBEN, pfad, eingabe=True)
        _pflicht(_fern(self._sitzung, argv, inhalt), "Schreiben", pfad)

    def loeschen(self, pfad: str) -> None:
        argv = self._skript(_SKRIPT_LOESCHEN, pfad)
        _pflicht(_fern(self._sitzung, argv), "Löschen", pfad)

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        argv = self._skript(_SKRIPT_SUCHEN_SANDBOX, pfad, eingabe=True)
        if not muster_suchbar(muster):
            return []
        # -f liest eine Zeile je Muster; sicher, weil muster_suchbar \n ablehnt (A1434).
        return _treffer_lesen(_fern(self._sitzung, argv, os.fsencode(muster) + b"\n"), pfad)

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        zeile = befehlszeile(self._befehle, self._befehle, befehl, argumente)
        if zeitlimit_s < 1:
            raise ValueError("Zeitlimit muss mindestens 1 Sekunde sein")
        argv = self._exec(*_TIMEOUT, str(zeitlimit_s), "sh", "-c", zeile)
        return _fern(self._sitzung, argv, zeitlimit_s=zeitlimit_s + _NACHSPANN_S)

    def git(self, *argumente: str) -> Befehlsergebnis:
        git_aufruf_pruefen(argumente)
        return _fern(self._sitzung, self._exec("git", "-C", ARBEIT, *argumente))

    def buendel_holen(self, zweig: str, basis: str) -> bytes:
        bereich = _buendel_pruefen(zweig, basis)
        argv = self._exec("git", "-C", ARBEIT, "bundle", "create", "-", bereich)
        return _roh_pflicht(ssh.ausfuehren_roh(self._sitzung, argv), "Bündel")

    def abbauen(self) -> None:
        # Ein Fehlerstatus ist ein `ArbeitsplatzFehler` (A722); der Aufrufer entscheidet, ob er
        # nur protokolliert (Handprüfung, A711). Einen stehen gebliebenen Container räumt künftig
        # der Aufräumjob (OFFEN, A706).
        argv = [self._einstellung.laufzeit, "rm", "-f", self.name]
        _pflicht(_fern(self._sitzung, argv), "Abbau")


# --- Dev-SSH (07 §5) ---------------------------------------------------------------------------


def _verzeichnis_je_aufgabe(basis: str, aufgabe_id: int) -> str:
    """`<basis>/sc-<aufgabe_id>`; die Basis ist ein absoluter Pfad ohne `.`, `..` und Leerraum."""
    rein = basis.rstrip("/")
    if not _BASIS.fullmatch(rein) or any(t in (".", "..") for t in rein.split("/")):
        raise ValueError(f"ungültiges Arbeitsverzeichnis: {basis!r}")
    if aufgabe_id < 1:
        raise ValueError("Aufgaben zählen ab 1")
    return f"{rein}/sc-{aufgabe_id}"


class SshArbeitsplatz:
    """Ein Verzeichnis je Aufgabe auf der Dev-Umgebung, über SSH (07 §5).

    `erlaubt` kommt aus `erlaubte_befehle(befehle, Umgebung.erlaubte_befehle)`. Das Verzeichnis
    bleibt zwischen den Läufen einer Aufgabe bestehen; `abbauen` tut nichts.
    """

    def __init__(
        self,
        sitzung: ssh.SshSitzung,
        basis: str,
        aufgabe_id: int,
        befehle: Mapping[str, str],
        erlaubt: Collection[str],
    ) -> None:
        self._sitzung = sitzung
        self.verzeichnis = _verzeichnis_je_aufgabe(basis, aufgabe_id)
        self._befehle = dict(befehle)
        self._erlaubt = frozenset(erlaubt)

    def _hier(self, argv: list[str], eingabe: bytes | None = None) -> Befehlsergebnis:
        return _fern(self._sitzung, argv, eingabe, verzeichnis=self.verzeichnis)

    def _skript(self, skript: str, pfad: str, *rest: str) -> list[str]:
        """Prüfung und Zugriff in EINEM Aufruf (V1): `$1` = Verzeichnis, `$2` = Pfad."""
        pfad_pruefen(pfad)
        return ["sh", "-c", skript, "sh", self.verzeichnis, pfad, *rest]

    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None:
        _aufbau_pruefen(zweig, commit)
        v = self.verzeichnis
        datei = f"{v}.bundle"
        # Vorhanden ist nur ein eigenes Repository in genau diesem Verzeichnis. Ein Rest ohne
        # Repository (abgebrochener Klon) würde git sonst das umgebende Repository finden lassen.
        eigen = _fern(self._sitzung, ["git", "-C", v, "rev-parse", "--git-dir"])
        vorhanden = eigen.exit_code == 0 and eigen.ausgabe.strip() == ".git"
        if not vorhanden:
            _verzeichnis_leeren(self._sitzung, v)
            _pflicht(_fern(self._sitzung, ["mkdir", "-p", "--", v.rpartition("/")[0]]), "Basis")
        _pflicht(_fern(self._sitzung, ["sh", "-c", 'cat > "$1"', "sh", datei], buendel), "Bündel")
        try:
            if vorhanden:
                for schritt in (
                    ["git", "fetch", "-q", datei, zweig],
                    # Wie in der Sandbox; heilt auch einen Klon, der vor dem Zweig abbrach (A514).
                    ["git", "checkout", "-q", "-f", "-B", zweig, "FETCH_HEAD"],
                    ["git", "reset", "-q", "--hard", commit],
                    ["git", "clean", "-q", "-fd"],
                ):
                    _pflicht(self._hier(schritt), " ".join(schritt[:2]))
            else:
                klon = ["git", "clone", "-q", "-b", zweig, datei, v]
                _pflicht(_fern(self._sitzung, klon), "git clone")
        finally:
            _fern(self._sitzung, ["rm", "-f", "--", datei])
        if not vorhanden:
            _pflicht(self._hier(["git", "reset", "-q", "--hard", commit]), "git reset")
        for schluessel, wert in _GIT_NUTZER:
            _pflicht(self._hier(["git", "config", schluessel, wert]), "git config")

    def lesen(self, pfad: str) -> bytes:
        roh = ssh.ausfuehren_roh(self._sitzung, self._skript(_SKRIPT_LESEN, pfad))
        return _roh_pflicht(roh, "Lesen", pfad)

    def schreiben(self, pfad: str, inhalt: bytes) -> None:
        argv = self._skript(_SKRIPT_SCHREIBEN, pfad)
        _pflicht(_fern(self._sitzung, argv, inhalt), "Schreiben", pfad)

    def loeschen(self, pfad: str) -> None:
        _pflicht(_fern(self._sitzung, self._skript(_SKRIPT_LOESCHEN, pfad)), "Löschen", pfad)

    def suchen(self, muster: str, pfad: str) -> list[Treffer]:
        argv = self._skript(_SKRIPT_SUCHEN_SSH, pfad, muster)
        if not muster_suchbar(muster):
            return []
        return _treffer_lesen(_fern(self._sitzung, argv), pfad)

    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis:
        zeile = befehlszeile(self._befehle, self._erlaubt, befehl, argumente)
        if zeitlimit_s < 1:
            raise ValueError("Zeitlimit muss mindestens 1 Sekunde sein")
        argv = ["sh", "-c", zeile]
        return _fern(self._sitzung, argv, zeitlimit_s=zeitlimit_s, verzeichnis=self.verzeichnis)

    def git(self, *argumente: str) -> Befehlsergebnis:
        git_aufruf_pruefen(argumente)
        return self._hier(["git", *argumente])

    def buendel_holen(self, zweig: str, basis: str) -> bytes:
        argv = ["git", "bundle", "create", "-", _buendel_pruefen(zweig, basis)]
        roh = ssh.ausfuehren_roh(self._sitzung, argv, verzeichnis=self.verzeichnis)
        return _roh_pflicht(roh, "Bündel")

    def abbauen(self) -> None:
        """Nichts: das Verzeichnis entfernt `arbeitsverzeichnis_entfernen` beim Ende der Aufgabe."""


def _verzeichnis_leeren(sitzung: ssh.SshSitzung, verzeichnis: str) -> None:
    """`rm -rf -- <verzeichnis>`, nur wenn der Pfad genau die Form `<basis>/sc-<aufgabe_id>` hat."""
    if not _ENTFERNBAR.fullmatch(verzeichnis):
        raise ValueError(f"Pfad hat nicht die Form <basis>/sc-<aufgabe_id>: {verzeichnis!r}")
    _pflicht(_fern(sitzung, ["rm", "-rf", "--", verzeichnis]), "Entfernen")


def arbeitsverzeichnis_entfernen(sitzung: ssh.SshSitzung, basis: str, aufgabe_id: int) -> None:
    """`rm -rf -- <basis>/sc-<aufgabe_id>`, nachdem geprüft ist, dass der Pfad genau diese Form hat.

    Kernfunktion des Jobs `arbeitsverzeichnis_entfernen` beim Ende einer Aufgabe (07 §5).
    """
    _verzeichnis_leeren(sitzung, _verzeichnis_je_aufgabe(basis, aufgabe_id))
