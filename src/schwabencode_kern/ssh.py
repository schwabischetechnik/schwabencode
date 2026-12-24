# SPDX-License-Identifier: EUPL-1.2
"""SSH als einziger Ausführungsweg zu fernen Rechnern (docs/spec/07 Abschnitt 3).

Aufruf des OpenSSH-Clients über `subprocess`, keine SSH-Bibliothek. Es gibt keine Funktion, die
eine fertige Shell-Zeile annimmt: der ferne Befehl entsteht immer aus einer Liste, in der jedes
Element mit `shlex.quote` maskiert wird.

`prozess_ausfuehren` ist die eine Stelle, die einen Prozess mit gemeinsamer, begrenzter Ausgabe
startet. `arbeitsplatz.py` benutzt sie für den lokalen Arbeitsplatz mit.
"""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen
from schwabencode_kern.pruefungen.typen import Befehlsergebnis

AUSGABE_GRENZE = 1_048_576  # 1 MB (07 Abschnitt 1)
# Reichweite der Zeilenregel am Leseschnitt (A831): Steht der letzte Umbruch weiter vorn, wird
# geschwärzt und um höchstens so viele Zeichen gekürzt. Länger als jeder Token und jeder
# einzeilige Schlüssel; mehrzeilige PEM-Blöcke erkennt `_ohne_angeschnittenes`. Die Zeilenregel
# verliert höchstens so viele Zeichen des geschwärzten Texts; die PEM-Regel verwirft zusätzlich
# ohne Obergrenze.
_ANGESCHNITTEN_MAX = 8192
# Rohe Ausgabe (Dateiinhalt, Bündel) schützt den Speicher des Workers mit einer eigenen Grenze.
ROH_GRENZE = 256 * 1_048_576
ZEITLIMIT_STANDARD_S = 300
# Der lokale Prozess darf den fernen `timeout` überleben: 10 s bis zum harten Beenden plus der
# Verbindungsaufbau. Danach wird er hart beendet, falls die Verbindung selbst hängt.
_NACHSPANN_S = 25
_TIMEOUT_EXIT_CODES = frozenset({124, 137})
_HELFER_WARTE_S = 5
# Ein Unix-Socket fasst 108 Bytes einschließlich des abschließenden Nullbytes (Linux, sun_path).
STEUERPFAD_GRENZE = 107
_STEUER_VORSILBE = "sc-"
# Was `sitzung` und ssh an die Basis hängen: `/sc-` + 8 Zeichen von mkdtemp, `/` + %C (40 Hex)
# und beim Anlegen des Sockets `.` + 16 Zufallszeichen (OpenSSH, mux.c).
_STEUERPFAD_ZUSATZ = len(f"/{_STEUER_VORSILBE}") + 8 + 1 + 40 + 1 + 16

_HOST = re.compile(r"[A-Za-z0-9._:][A-Za-z0-9._:-]*")
_BENUTZER = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class SshFehler(Exception):
    """Ein SSH-Hilfsaufruf (Hostschlüssel abrufen) ist gescheitert."""


@dataclass(frozen=True)
class SshVerbindung:
    host: str
    port: int
    benutzer: str
    schluessel: str = field(repr=False)  # privater Schlüssel im Klartext, nie in Protokollen
    hostschluessel: str  # genau eine known_hosts-Zeile

    def __post_init__(self) -> None:
        # Ein Wert mit führendem „-“ würde ssh als Option lesen.
        if not _HOST.fullmatch(self.host):
            raise ValueError("ungültiger Host")
        if not _BENUTZER.fullmatch(self.benutzer):
            raise ValueError("ungültiger Benutzername")
        if not 1 <= self.port <= 65535:
            raise ValueError("ungültiger Port")
        if "\n" in self.hostschluessel.strip():
            raise ValueError("Hostschlüssel muss genau eine Zeile sein")


@dataclass(frozen=True)
class SshSitzung:
    verbindung: SshVerbindung
    verzeichnis: Path  # Schlüssel und known_hosts, unter `<SC_DATENVERZEICHNIS>/tmp/`
    steuerverzeichnis: Path  # Socket der Steuerverbindung, kurzer Pfad (A513)

    @property
    def schluesseldatei(self) -> Path:
        return self.verzeichnis / "schluessel"

    @property
    def known_hosts(self) -> Path:
        return self.verzeichnis / "known_hosts"


def _geheim_schreiben(pfad: Path, text: str, modus: int) -> None:
    deskriptor = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modus)
    with os.fdopen(deskriptor, "w", encoding="utf-8") as datei:
        datei.write(text if text.endswith("\n") else text + "\n")


def _ohne_angeschnittenes(text: str) -> str:
    """Der Rest hinter dem Leseschnitt ist nie gelesen: Ein Geheimnis über den Schnitt wäre als
    Präfix weder als bekannter Wert noch als Muster erkennbar, und Muster, die die ZEILE bewerten
    (`zeile_braucht`), kennen ihren Kontext hinter dem Schnitt nicht. Darum fällt die ganze
    angeschnittene letzte Zeile weg, alles ab dem letzten Zeilenumbruch (A831). Eine Liste von
    Wortzeichen wäre nie vollständig. Steht in den letzten `_ANGESCHNITTEN_MAX` Zeichen kein
    Umbruch, wird erst geschwärzt, dann um höchstens so viele Zeichen gekürzt. Grenze dieses
    Rückfallwegs: Ein Wert, den eine Regel mit `zeile_braucht` nur mit dem Kontextwort hinter dem
    Schnitt erkennt, bleibt im behaltenen Teil der Zeile stehen (Kalt-Review t2-2 Runde 4, OFFEN
    an den Leitstand). Ein PEM-Block ohne Ende fällt ab `-----BEGIN` weg, ohne Obergrenze (A821).
    Steht dieses `-----BEGIN` mitten in einer ganz gelesenen Zeile, fällt ein Kontextwort dahinter
    mit dem Block weg, und ein Wert davor in derselben Zeile bleibt ungeschwärzt (ebenso OFFEN).
    Weglassen statt Raten am Schnitt."""
    zeilenende = text.rfind("\n")
    if zeilenende != -1 and zeilenende >= len(text) - _ANGESCHNITTEN_MAX:
        text = text[:zeilenende]
    else:  # kein Umbruch in Reichweite: erst schwärzen, dann kürzen (Kalt-Review Commit 2)
        # Die Grenze aus dem GESCHWÄRZTEN Text: Schwärzen verkürzt, eine Grenze aus der Länge
        # davor ließe das Angeschnittene stehen (Kalt-Review t2-2). Schwärzen ist idempotent.
        # Untergrenze: was der geschwärzte Text mit den geschwärzten ganzen Zeilen VOR der letzten
        # gemeinsam hat. Darin steht kein Zeichen der letzten Zeile und kein über die Zeilengrenze
        # reichender Treffer; so verschwinden die Zeilen davor nicht, wenn eine Schwärzung bis ans
        # Ende reicht. Eine Regel mit `zeile_braucht` sieht davor nur ganze Zeilen, ein Kontextwort
        # in der letzten Zeile verschiebt den Boden nicht. Der Text der letzten Zeile vor einer
        # solchen Schwärzung kann ganz wegfallen, höchstens `_ANGESCHNITTEN_MAX` Zeichen (A831).
        geschwaerzt = schwaerzen(text)
        davor = text[: max(zeilenende, 0)]
        boden = len(os.path.commonprefix([schwaerzen(davor), geschwaerzt]))
        grenze = max(boden, len(geschwaerzt) - _ANGESCHNITTEN_MAX)
        text = kuerzen_geschwaerzt(geschwaerzt, grenze)
    beginn = text.rfind("-----BEGIN")
    if beginn != -1 and "-----END" not in text[beginn:]:
        text = text[:beginn]
    return text


def _ausgabe_text(roh: bytes) -> str:
    """Byte→Zeichen-Grenze: geschnitten wird im Original bei `AUSGABE_GRENZE` Bytes, angeschnittene
    Spannen fallen weg (`_ohne_angeschnittenes`). Geschwärzt wird der Text beim Weitergeben. Der
    Hinweis steht auch dann, wenn vom Text davor nichts bleibt (A831)."""
    if len(roh) <= AUSGABE_GRENZE:
        return roh.decode("utf-8", errors="replace")
    gekuerzt = _ohne_angeschnittenes(roh[:AUSGABE_GRENZE].decode("utf-8", errors="replace"))
    return gekuerzt + "\n[Ausgabe nach 1 MB abgeschnitten]"


def prozess_ausfuehren(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    eingabe: bytes | None = None,
    zeitlimit_s: float | None = None,
    unter_timeout: bool = False,
) -> Befehlsergebnis:
    """Startet `argv` ohne Shell, stdout und stderr zusammen, höchstens 1 MB Ausgabe.

    Die Ausgabe wird beim Lesen begrenzt: ein Lese-Thread behält die ersten `AUSGABE_GRENZE` Bytes
    plus eines zur Erkennung des Überlaufs und liest den Rest nur, um ihn zu verwerfen. Damit füllt
    ein ausufernder Befehl weder Speicher noch Platte, und er wird nicht an einer vollen Pipe
    blockiert. `unter_timeout`: Der Befehl läuft unter `timeout`, dessen Exit-Codes 124 und 137
    bedeuten „Zeitlimit erreicht“.
    """
    anfang = time.monotonic()
    zeitlimit_erreicht = False
    prozess = subprocess.Popen(
        list(argv),
        cwd=cwd,
        env=None if env is None else dict(env),
        stdin=subprocess.DEVNULL if eingabe is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    behalten = bytearray()

    def lesen() -> None:
        assert prozess.stdout is not None
        while block := prozess.stdout.read(65536):
            if len(behalten) <= AUSGABE_GRENZE:
                behalten.extend(block[: AUSGABE_GRENZE + 1 - len(behalten)])

    def schreiben() -> None:
        assert prozess.stdin is not None and eingabe is not None
        try:
            prozess.stdin.write(eingabe)
        except OSError:  # Der Prozess hat die Eingabe nicht bis zum Ende gelesen.
            pass
        finally:
            try:
                prozess.stdin.close()
            except OSError:
                pass

    helfer = [threading.Thread(target=lesen, daemon=True)]
    if eingabe is not None:
        helfer.append(threading.Thread(target=schreiben, daemon=True))
    for h in helfer:
        h.start()
    try:
        exit_code = prozess.wait(timeout=zeitlimit_s)
        zeitlimit_erreicht = unter_timeout and exit_code in _TIMEOUT_EXIT_CODES
    except subprocess.TimeoutExpired:
        prozess.kill()
        prozess.wait()
        exit_code = -1
        zeitlimit_erreicht = True
    for h in helfer:
        h.join(_HELFER_WARTE_S)  # Enkelprozesse können die Pipe offen halten: nicht ewig warten
    dauer_ms = int((time.monotonic() - anfang) * 1000)
    return Befehlsergebnis(exit_code, _ausgabe_text(bytes(behalten)), dauer_ms, zeitlimit_erreicht)


@dataclass(frozen=True)
class Rohergebnis:
    """Ergebnis mit roher Standardausgabe (Bündel, Dateiinhalte), getrennt von der Fehlerausgabe."""

    exit_code: int
    stdout: bytes
    fehler: str  # stderr, höchstens 1 MB
    zeitlimit_erreicht: bool
    abgeschnitten: bool  # stdout war länger als die Grenze


def prozess_roh(
    argv: Sequence[str],
    *,
    eingabe: bytes | None = None,
    zeitlimit_s: float,
    grenze: int = ROH_GRENZE,
    unter_timeout: bool = False,
) -> Rohergebnis:
    """Wie `prozess_ausfuehren`, aber stdout roh und getrennt; höchstens `grenze` Bytes.

    Was über die Grenze geht, wird gelesen und verworfen, `abgeschnitten` sagt es dem Aufrufer.
    """
    prozess = subprocess.Popen(
        list(argv),
        stdin=subprocess.DEVNULL if eingabe is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    ausgabe, fehler = bytearray(), bytearray()

    def sammeln(strom: IO[bytes], ziel: bytearray, maximum: int) -> None:
        while block := strom.read(65536):
            if len(ziel) <= maximum:
                ziel.extend(block[: maximum + 1 - len(ziel)])

    def schreiben() -> None:
        assert prozess.stdin is not None and eingabe is not None
        try:
            prozess.stdin.write(eingabe)
        except OSError:  # Der Prozess hat die Eingabe nicht bis zum Ende gelesen.
            pass
        finally:
            try:
                prozess.stdin.close()
            except OSError:
                pass

    assert prozess.stdout is not None and prozess.stderr is not None
    helfer = [
        threading.Thread(target=sammeln, args=(prozess.stdout, ausgabe, grenze), daemon=True),
        threading.Thread(
            target=sammeln, args=(prozess.stderr, fehler, AUSGABE_GRENZE), daemon=True
        ),
    ]
    if eingabe is not None:
        helfer.append(threading.Thread(target=schreiben, daemon=True))
    for h in helfer:
        h.start()
    try:
        exit_code = prozess.wait(timeout=zeitlimit_s)
        zeitlimit_erreicht = unter_timeout and exit_code in _TIMEOUT_EXIT_CODES
    except subprocess.TimeoutExpired:
        prozess.kill()
        prozess.wait()
        exit_code, zeitlimit_erreicht = -1, True
    for h in helfer:
        h.join(_HELFER_WARTE_S)
    abgeschnitten = len(ausgabe) > grenze
    del ausgabe[
        grenze:
    ]  # an Ort und Stelle: ein Bündel liegt nur zweimal im Speicher, nicht dreimal
    return Rohergebnis(
        exit_code, bytes(ausgabe), _ausgabe_text(bytes(fehler)), zeitlimit_erreicht, abgeschnitten
    )


def _basis_argv(sitzung: SshSitzung) -> list[str]:
    v = sitzung.verbindung
    return [
        "ssh",
        "-F",
        "/dev/null",
        "-i",
        str(sitzung.schluesseldatei),
        "-p",
        str(v.port),
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={sitzung.known_hosts}",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=4",
        "-o",
        "ControlMaster=auto",
        "-o",
        f"ControlPath={sitzung.steuerverzeichnis}/%C",
        "-o",
        "ControlPersist=60",
    ]


def ssh_argv(sitzung: SshSitzung, fernbefehl_zeile: str) -> list[str]:
    """Die Befehlszeile aus 07 Abschnitt 3; `fernbefehl_zeile` kommt aus `fernbefehl`."""
    v = sitzung.verbindung
    return [*_basis_argv(sitzung), f"{v.benutzer}@{v.host}", "--", fernbefehl_zeile]


def fernbefehl(
    argv: Sequence[str],
    *,
    zeitlimit_s: int,
    verzeichnis: str | None = None,
    umgebung: Mapping[str, str] | None = None,
) -> str:
    """Baut die ferne Shell-Zeile: `timeout` steht unmittelbar vor einem Programm.

    Mit `verzeichnis` entsteht `sh -c 'cd "$1" && shift && exec "$@"' sh <verzeichnis> …`, mit
    `umgebung` wird das Programm über `env NAME=wert …` gestartet (07 Abschnitt 3).
    """
    if not argv:
        raise ValueError("leerer Befehl")
    if argv[0].startswith("-"):
        raise ValueError("der Programmname darf nicht mit „-“ beginnen")
    if zeitlimit_s < 1:
        raise ValueError("Zeitlimit muss mindestens 1 Sekunde sein")
    programm = list(argv)
    if umgebung:
        for name in umgebung:
            if not _VARIABLE.fullmatch(name):
                raise ValueError(f"ungültiger Variablenname: {name!r}")
        programm = ["env", *(f"{n}={w}" for n, w in umgebung.items()), *programm]
    if verzeichnis is not None:
        programm = ["sh", "-c", 'cd "$1" && shift && exec "$@"', "sh", verzeichnis, *programm]
    kommando = ["timeout", "--signal=TERM", "--kill-after=10", str(zeitlimit_s), *programm]
    return " ".join(shlex.quote(teil) for teil in kommando)


def steuerpfad_pruefen(basis: Path | None = None) -> Path:
    """Startprüfung: passt der Socket der Steuerverbindung unter `basis` in einen Unix-Socket?

    `basis` ist das Verzeichnis, unter dem `sitzung` das Steuerverzeichnis anlegt, ohne Angabe das
    Temp-Verzeichnis des Systems (`TMPDIR`). Gerechnet wird der längste Pfad, den ssh anlegt:
    `<basis>/sc-XXXXXXXX/<%C, 40 Zeichen>.<16 Zeichen>`. Liefert `basis`, sonst `SshFehler`.
    """
    basis = Path(tempfile.gettempdir()) if basis is None else basis
    laenge = len(os.fsencode(basis)) + _STEUERPFAD_ZUSATZ
    if laenge > STEUERPFAD_GRENZE:
        raise SshFehler(
            f"Der Socket der SSH-Steuerverbindung unter {basis} wäre {laenge} Bytes lang, "
            f"ein Unix-Socket erlaubt höchstens {STEUERPFAD_GRENZE}. Setze TMPDIR auf ein "
            f"Verzeichnis mit höchstens {STEUERPFAD_GRENZE - _STEUERPFAD_ZUSATZ} Zeichen."
        )
    return basis


@contextmanager
def sitzung(verbindung: SshVerbindung, datenverzeichnis: Path) -> Iterator[SshSitzung]:
    """Schlüssel und `known_hosts` für die Dauer eines Laufs in einem 0700-Verzeichnis.

    Der Socket der Steuerverbindung liegt in einem eigenen 0700-Verzeichnis mit kurzem Pfad unter
    dem Temp-Verzeichnis des Systems, damit ein langes Datenverzeichnis ssh nicht scheitern lässt.
    """
    steuerbasis = steuerpfad_pruefen()
    basis = datenverzeichnis / "tmp"
    basis.mkdir(mode=0o700, parents=True, exist_ok=True)
    verzeichnis = Path(tempfile.mkdtemp(prefix="ssh-", dir=basis))  # mkdtemp legt 0700 an
    try:
        steuer = Path(tempfile.mkdtemp(prefix=_STEUER_VORSILBE, dir=steuerbasis))
    except BaseException:
        shutil.rmtree(verzeichnis, ignore_errors=True)
        raise
    lauf = SshSitzung(verbindung, verzeichnis, steuer)
    try:
        _geheim_schreiben(lauf.schluesseldatei, verbindung.schluessel, 0o600)
        _geheim_schreiben(lauf.known_hosts, verbindung.hostschluessel.strip(), 0o600)
        yield lauf
    finally:
        # Die Steuerverbindung hält den Socket im Verzeichnis offen; erst beenden, dann löschen.
        # Das Löschen steht in einem eigenen `finally` und läuft mit `ignore_errors`: der
        # Schlüssel darf nicht liegen bleiben, und ein Löschfehler verdeckt keinen Ursprungsfehler.
        try:
            v = verbindung
            beenden = [*_basis_argv(lauf), "-O", "exit", f"{v.benutzer}@{v.host}"]
            prozess_ausfuehren(beenden, zeitlimit_s=_NACHSPANN_S)
        finally:
            shutil.rmtree(verzeichnis, ignore_errors=True)
            shutil.rmtree(steuer, ignore_errors=True)


def ausfuehren(
    lauf: SshSitzung,
    argv: Sequence[str],
    eingabe: bytes | None = None,
    *,
    zeitlimit_s: int = ZEITLIMIT_STANDARD_S,
    verzeichnis: str | None = None,
    umgebung: Mapping[str, str] | None = None,
) -> Befehlsergebnis:
    zeile = fernbefehl(argv, zeitlimit_s=zeitlimit_s, verzeichnis=verzeichnis, umgebung=umgebung)
    return prozess_ausfuehren(
        ssh_argv(lauf, zeile),
        eingabe=eingabe,
        zeitlimit_s=zeitlimit_s + _NACHSPANN_S,
        unter_timeout=True,
    )


def ausfuehren_roh(
    lauf: SshSitzung,
    argv: Sequence[str],
    eingabe: bytes | None = None,
    *,
    zeitlimit_s: int = ZEITLIMIT_STANDARD_S,
    verzeichnis: str | None = None,
) -> Rohergebnis:
    """Wie `ausfuehren`, aber mit roher Standardausgabe (Dateiinhalte, Bündel)."""
    zeile = fernbefehl(argv, zeitlimit_s=zeitlimit_s, verzeichnis=verzeichnis)
    return prozess_roh(
        ssh_argv(lauf, zeile),
        eingabe=eingabe,
        zeitlimit_s=zeitlimit_s + _NACHSPANN_S,
        unter_timeout=True,
    )


def ausfuehren_zeile(
    lauf: SshSitzung, zeile: str, eingabe: bytes | None, *, zeitlimit_s: int
) -> Befehlsergebnis:
    """Führt eine fertig maskierte ferne Zeile aus (10 §2, `deploy.skript_zeile`), mit `eingabe`
    auf stdin. Die Zeile trägt ihr eigenes `timeout` mit `--kill-after=30`; der Nachspann hier
    liegt darüber, damit das ferne `timeout` zuerst greift."""
    return prozess_ausfuehren(
        ssh_argv(lauf, zeile),
        eingabe=eingabe,
        zeitlimit_s=zeitlimit_s + 30 + _NACHSPANN_S,
        unter_timeout=True,
    )


def testen(lauf: SshSitzung) -> Befehlsergebnis:
    """„Verbindung testen“: führt `true` aus; Erfolg ist Exit-Code 0."""
    return ausfuehren(lauf, ["true"], zeitlimit_s=30)


def hostschluessel_abrufen(host: str, port: int) -> list[str]:
    """`ssh-keyscan`: die Schlüsselzeilen, die der Admin prüft und bestätigt (07 Abschnitt 3)."""
    if not _HOST.fullmatch(host) or not 1 <= port <= 65535:
        raise ValueError("ungültiger Host oder Port")
    ergebnis = prozess_ausfuehren(["ssh-keyscan", "-p", str(port), host], zeitlimit_s=30)
    zeilen = [z for z in ergebnis.ausgabe.splitlines() if z and not z.startswith("#")]
    if ergebnis.exit_code != 0 or not zeilen:
        raise SshFehler(ergebnis.ausgabe.strip() or "kein Hostschlüssel erhalten")
    return zeilen
