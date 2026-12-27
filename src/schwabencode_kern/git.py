# SPDX-License-Identifier: EUPL-1.2
"""git im Worker: der Spiegel eines Projekts (docs/spec/07 Abschnitt 2).

Alle Aufrufe laufen über `_lauf`. Der Code-Schlüssel steht nur in der Umgebung des einen
Netzaufrufs, der ihn braucht: nie in der Adresse, nie in `.git/config`, nie in einer Fehlermeldung.
Marken der Ratenbegrenzung und den Schutzschalter nimmt der Aufrufer (04 Abschnitt 7).

Ein Arbeitsplatz bekommt den Code nur als Bündel (`buendel_erzeugen`, `hauptzweig_buendel`,
`stand_buendel`) und
liefert seine Commits als Bündel zurück (`buendel_einspielen`); der Schlüssel bleibt hier.
"""

import fnmatch
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import InitVar, dataclass, field
from pathlib import Path

from schwabencode_kern.arbeitsplatz import (
    ABBILD_DATEIEN,
    GIT_WARTUNG_IM_VORDERGRUND,
    REF_MUSTER,
    muster_suchbar,
)
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.pruefungen.typen import Treffer

ZEITLIMIT_S = 300
# Marke im Text jedes Commits der Arbeitsschleife (05 §10.8, `arbeitsschleife.commit_nachricht`)
LAUF_MARKE = "Schwabencode-Lauf:"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# Im Betrieb nur HTTPS zu Forgejo (07 §2). Ein `@` in der Adresse wäre ein Zugang in der Adresse
# und ist verboten. `file` gilt nur, wenn Testcode `test_erlaubt_file=True` übergibt.
_ADRESSE = re.compile(r"https://[^@\s]*")
_ADRESSE_TEST = re.compile(r"(?:https|file)://[^@\s]*")
# Eine 401 auf den Bot-Schlüssel meldet git mit askpass ohne Zahl: „Authentication failed for“.
_ABLEHNUNG = re.compile(r"\b(?:400|401|403)\b|Authentication failed for")
# Vorübergehende Netzfehler, wie git (libcurl, GnuTLS, OpenSSL) sie in stderr meldet. Gemessen in
# S08 (A813): „Could not connect to server“ (ECONNREFUSED) und das abgebrochene TLS (EOF).
_NETZFEHLER = re.compile(
    r"Could not connect to server|Failed to connect to|Could not resolve host|Connection timed out|"
    r"Connection reset by peer|Connection refused|TLS connection was non-properly terminated|"
    r"unexpected eof while reading|HTTP/2 stream \d+ was not closed cleanly|\b50[234]\b"
)
# Gescheiterter TLS-Aufbau, wie git (libcurl mit GnuTLS oder OpenSSL) ihn meldet. Gemessen am
# Testcontainer (A1694): fremde CA „server verification failed“, fehlendes Client-Zertifikat unter
# TLS 1.2 „GnuTLS, handshake failed“, unter TLS 1.3 „Send failure: Broken pipe“. Geprüft erst nach
# `_NETZFEHLER`: ein abgebrochenes TLS bleibt vorübergehend (S8).
_TLS_FEHLER = re.compile(
    r"server verification failed|SSL certificate problem|GnuTLS, handshake failed|"
    r"gnutls_handshake\(\) failed|SSL routines|OpenSSL SSL_connect|certificate subject name|"
    r"Send failure: Broken pipe"
)
_GREP_ZEILE = re.compile(r"(?P<datei>.*?):(?P<zeile>\d+):(?P<text>.*)", re.DOTALL)

_ASKPASS = """#!/bin/sh
case "$1" in
  Username*) printf '%s\\n' "$SC_GIT_NAME" ;;
  *) printf '%s\\n' "$SC_GIT_SCHLUESSEL" ;;
esac
"""


class GitFehler(Exception):
    """Ein git-Aufruf ist gescheitert. Der Text ist von Geheimnissen bereinigt."""


class GitAblehnung(GitFehler):
    """Forgejo oder die Kante davor hat den Aufruf mit HTTP 400, 401 oder 403 abgewiesen."""


class GitTlsFehler(GitAblehnung):
    """Der TLS-Aufbau zu Forgejo ist gescheitert (Serverzertifikat, Handshake, Client-Zertifikat).
    Zählt für den Schutzschalter wie 400/401/403 (04 §7), wird aber als Konfigurationsfehler
    gemeldet (`forgejo.Forgejo.git_zugriff`)."""


class GitNetzfehler(GitFehler):
    """Ein Netzaufruf von git ist an einem vorübergehenden Fehler gescheitert: keine Verbindung,
    abgebrochenes TLS, Zeitlimit. Der Lauf wird wiederholt (`ausfuehrer.wiederholbar`, R7)."""


@dataclass(frozen=True)
class GitZugang:
    datenverzeichnis: Path
    projekt_id: str
    basis_url: str
    besitzer: str
    repo: str
    bot_name: str
    schluessel: str = field(repr=False)
    hauptzweig: str
    mtls_zertifikat: str | None = None
    mtls_schluessel: str | None = field(default=None, repr=False)
    mtls_ca: str | None = None
    proxy_url: str | None = None
    # Nur für Tests mit einem lokalen Ursprung. Weder Konfiguration noch Umgebung setzen das.
    test_erlaubt_file: InitVar[bool] = field(default=False, kw_only=True)

    def __post_init__(self, test_erlaubt_file: bool) -> None:
        for wert in (self.projekt_id, self.besitzer, self.repo):
            if not _NAME.fullmatch(wert):
                raise ValueError(f"ungültiger Name: {wert!r}")
        if not REF_MUSTER.fullmatch(self.hauptzweig):
            raise ValueError("ungültiger Hauptzweig")
        muster = _ADRESSE_TEST if test_erlaubt_file else _ADRESSE
        if not muster.fullmatch(self.basis_url):
            raise ValueError(
                "basis_url muss mit https:// beginnen und darf keinen Zugang enthalten"
            )
        if not self.bot_name or not self.schluessel:
            raise ValueError("bot_name und schluessel sind Pflicht")
        if (self.mtls_zertifikat is None) != (self.mtls_schluessel is None):
            raise ValueError("mTLS braucht Zertifikat und Schlüssel zusammen")
        if self.proxy_url is not None and "@" in self.proxy_url:
            # `-c http.proxy=…` steht im argv jedes Netzaufrufs, sichtbar für `ps` (07 §2).
            raise ValueError("proxy_url darf keinen Zugang enthalten")

    @property
    def spiegel(self) -> Path:
        return self.datenverzeichnis / "spiegel" / f"{self.projekt_id}.git"

    @property
    def fern_url(self) -> str:
        return f"{self.basis_url.rstrip('/')}/{self.besitzer}/{self.repo}.git"


@dataclass(frozen=True)
class Spiegelzugang:
    """Lesezugang auf den Spiegel, ohne Schlüssel und ohne Netz: nur lokale git-Aufrufe."""

    datenverzeichnis: Path
    projekt_id: str
    hauptzweig: str

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.projekt_id):
            raise ValueError(f"ungültiger Name: {self.projekt_id!r}")
        if not REF_MUSTER.fullmatch(self.hauptzweig):
            raise ValueError("ungültiger Hauptzweig")

    @property
    def spiegel(self) -> Path:
        return self.datenverzeichnis / "spiegel" / f"{self.projekt_id}.git"


type Lesezugang = GitZugang | Spiegelzugang


@dataclass(frozen=True)
class Commit:
    sha: str
    betreff: str


def _bereinigen(zugang: Lesezugang, text: str) -> str:
    bekannt = (zugang.schluessel,) if isinstance(zugang, GitZugang) else ()
    return schwaerzen(text, bekannt=bekannt)


def _datei_schreiben(pfad: Path, text: str, modus: int) -> None:
    deskriptor = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modus)
    with os.fdopen(deskriptor, "w", encoding="utf-8") as datei:
        datei.write(text if text.endswith("\n") else text + "\n")


def _basisumgebung(zugang: Lesezugang) -> dict[str, str]:
    heim = zugang.datenverzeichnis / "githeim"
    heim.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(heim),
        "LANG": "C.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_LITERAL_PATHSPECS": "1",
        **GIT_WARTUNG_IM_VORDERGRUND,  # keine verwaisten Wartungsprozesse (A297)
    }


@contextmanager
def _netzzugang(zugang: GitZugang) -> Iterator[tuple[list[str], dict[str, str]]]:
    """Optionen und Umgebung für einen Netzaufruf; die Dateien leben nur so lange."""
    basis = zugang.datenverzeichnis / "tmp"
    basis.mkdir(mode=0o700, parents=True, exist_ok=True)
    ordner = Path(tempfile.mkdtemp(prefix="git-", dir=basis))  # mkdtemp legt 0700 an
    try:
        optionen: list[str] = []
        if zugang.mtls_zertifikat is not None and zugang.mtls_schluessel is not None:
            zertifikat, schluessel = ordner / "zertifikat.pem", ordner / "schluessel.pem"
            _datei_schreiben(zertifikat, zugang.mtls_zertifikat, 0o600)
            _datei_schreiben(schluessel, zugang.mtls_schluessel, 0o600)
            optionen += ["-c", f"http.sslCert={zertifikat}", "-c", f"http.sslKey={schluessel}"]
        if zugang.mtls_ca is not None:
            ca = ordner / "ca.pem"
            _datei_schreiben(ca, zugang.mtls_ca, 0o600)
            optionen += ["-c", f"http.sslCAInfo={ca}"]
        if zugang.proxy_url is not None:
            optionen += ["-c", f"http.proxy={zugang.proxy_url}"]
        askpass = ordner / "askpass.sh"
        _datei_schreiben(askpass, _ASKPASS, 0o700)
        umgebung = {
            "GIT_ASKPASS": str(askpass),
            "SC_GIT_NAME": zugang.bot_name,
            "SC_GIT_SCHLUESSEL": zugang.schluessel,
        }
        yield optionen, umgebung
    finally:
        shutil.rmtree(ordner)


def _lauf(
    zugang: Lesezugang, argumente: list[str], *, netz: bool = False, im_spiegel: bool = True
) -> tuple[int, bytes, str]:
    """Der eine Weg, auf dem git startet: (Exit-Code, stdout, bereinigte Fehlerausgabe)."""
    umgebung = _basisumgebung(zugang)
    cwd = zugang.datenverzeichnis
    if im_spiegel:
        if not zugang.spiegel.is_dir():
            raise GitFehler("Der Spiegel fehlt; zuerst spiegel_aktualisieren aufrufen")
        cwd = zugang.spiegel
    try:
        if netz:
            if not isinstance(zugang, GitZugang):
                raise TypeError("Ein Netzaufruf braucht den vollen Zugang")
            with _netzzugang(zugang) as (optionen, zusatz):
                lauf = subprocess.run(
                    ["git", *optionen, *argumente],
                    cwd=cwd,
                    env={**umgebung, **zusatz},
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=ZEITLIMIT_S,
                    check=False,
                )
        else:
            lauf = subprocess.run(
                ["git", *argumente],
                cwd=cwd,
                env=umgebung,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=ZEITLIMIT_S,
                check=False,
            )
    except subprocess.TimeoutExpired:
        meldung = f"git {argumente[0]}: Zeitlimit von {ZEITLIMIT_S} s erreicht"
        raise (GitNetzfehler if netz else GitFehler)(meldung) from None
    fehler = _bereinigen(zugang, lauf.stderr.decode("utf-8", errors="replace"))
    return lauf.returncode, lauf.stdout, fehler


def _pflicht(
    zugang: Lesezugang, argumente: list[str], *, netz: bool = False, im_spiegel: bool = True
) -> bytes:
    code, ausgabe, fehler = _lauf(zugang, argumente, netz=netz, im_spiegel=im_spiegel)
    if code == 0:
        return ausgabe
    meldung = f"git {argumente[0]} gescheitert: {fehler.strip()}"
    if netz and _ABLEHNUNG.search(fehler):
        raise GitAblehnung(meldung)
    if netz and _NETZFEHLER.search(fehler):
        raise GitNetzfehler(meldung)
    if netz and _TLS_FEHLER.search(fehler):
        raise GitTlsFehler(meldung)
    raise GitFehler(meldung)


def _ref(wert: str) -> str:
    """Zweig- oder Commit-Name; ein führendes „-“ würde git als Option lesen."""
    if not REF_MUSTER.fullmatch(wert):
        raise ValueError(f"ungültiger Zweig- oder Commit-Name: {wert!r}")
    return wert


def _ref_vorhanden(zugang: Lesezugang, ref: str) -> bool:
    code, _, fehler = _lauf(zugang, ["show-ref", "--verify", "--quiet", ref])
    if code not in (0, 1):
        raise GitFehler(f"git show-ref gescheitert: {fehler.strip()}")
    return code == 0


def _aufloesen(zugang: Lesezugang, ref: str) -> str:
    kennung = _pflicht(zugang, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
    return kennung.decode("utf-8").strip()


def commit_aufloesen(zugang: Lesezugang, name: str) -> str | None:
    """Die volle Kennung des Commits `name` (Kurzform oder Ref) im Spiegel, `None`, wenn es ihn
    nicht gibt. Unterscheidet „unbekannt“ von „nicht auf dem Zweig“ (K7, A294). Nur Exit 1 von
    `rev-parse --verify --quiet` ohne Fehlerausgabe heißt „gibt es nicht“. Ein fehlender
    Spiegel, Exit 1 mit Fehlerausgabe (etwa ein kaputter Ref) und jeder andere Exit (128: kein
    Repository) sind `GitFehler`. Grenzen in A708: ein Ref auf ein fehlendes Objekt und eine
    mehrdeutige Kurzkennung enden still mit Exit 1."""
    code, ausgabe, fehler = _lauf(
        zugang, ["rev-parse", "--verify", "--quiet", f"{_ref(name)}^{{commit}}"]
    )
    if code == 1 and not fehler.strip():
        return None
    if code != 0:
        raise GitFehler(f"git rev-parse gescheitert: {fehler.strip()}")
    return ausgabe.decode("utf-8").strip()


def spiegel_aktualisieren(zugang: GitZugang, laufende_zweige: Iterable[str] = ()) -> None:
    """Legt den Spiegel an und holt die Zweige aus Forgejo nach `refs/remotes/origin/`.

    Arbeitszweige unter `refs/heads/` bleiben unberührt. Fehlt der Zweig einer laufenden Aufgabe
    (neuer Spiegel nach Datenverlust), wird er aus `refs/remotes/origin/<zweig>` angelegt.
    """
    zweige = [_ref(z) for z in laufende_zweige]
    if not zugang.spiegel.is_dir():
        zugang.spiegel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _pflicht(zugang, ["init", "--bare", "-q", str(zugang.spiegel)], im_spiegel=False)
    # Immer setzen: so folgt der Spiegel einer geänderten Adresse und bleibt ohne Zugang darin.
    _pflicht(zugang, ["config", "remote.origin.url", zugang.fern_url])
    _pflicht(
        zugang,
        ["fetch", "--prune", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*"],
        netz=True,
    )
    for zweig in zweige:
        if not _ref_vorhanden(zugang, f"refs/heads/{zweig}") and _ref_vorhanden(
            zugang, f"refs/remotes/origin/{zweig}"
        ):
            _pflicht(zugang, ["branch", zweig, f"refs/remotes/origin/{zweig}"])


def fern_pruefen(zugang: GitZugang) -> dict[str, str]:
    """Zweige in Forgejo (Name → Commit), nur bei „Projekt einrichten“, noch ohne Spiegel."""
    ausgabe = _pflicht(
        zugang, ["ls-remote", "--heads", zugang.fern_url], netz=True, im_spiegel=False
    ).decode("utf-8", errors="replace")
    zweige: dict[str, str] = {}
    for zeile in ausgabe.splitlines():
        kennung, _, name = zeile.partition("\t")
        if name.startswith("refs/heads/"):
            zweige[name.removeprefix("refs/heads/")] = kennung
    return zweige


def letzte_commits(zugang: Lesezugang, pfad: str, anzahl: int) -> list[Commit]:
    """Die letzten Commits des Hauptzweigs, die `pfad` berühren, neueste zuerst."""
    if not 1 <= anzahl <= 1000:
        raise ValueError("anzahl muss zwischen 1 und 1000 liegen")
    ausgabe = _pflicht(
        zugang,
        [
            *["log", "-n", str(anzahl), "--format=%H%x09%s"],
            *[f"refs/remotes/origin/{zugang.hauptzweig}", "--", pfad],
        ],
    ).decode("utf-8", errors="replace")
    commits = []
    for zeile in ausgabe.splitlines():
        kennung, _, betreff = zeile.partition("\t")
        commits.append(Commit(kennung, betreff))
    return commits


@dataclass(frozen=True)
class DatierterCommit:
    sha: str
    datum: str  # Committer-Datum `JJJJ-MM-TT` (`%cs`)
    betreff: str


def letzte_commits_datiert(
    zugang: Lesezugang, pfade: Sequence[str], anzahl: int
) -> list[DatierterCommit]:
    """Für die Quelle `letzte_commits` (05 Z.160 „Hash, Datum, Betreff“): die letzten Commits des
    Hauptzweigs, die einen der `pfade` berühren, neueste zuerst, in einem Aufruf. Neben
    `letzte_commits` (07 §2, ohne Datum) und nicht an seiner Stelle (A589)."""
    if isinstance(pfade, str):
        raise TypeError("pfade ist eine Folge von Pfaden, kein Text")
    if not 1 <= anzahl <= 1000:
        raise ValueError("anzahl muss zwischen 1 und 1000 liegen")
    if not pfade:
        return []
    ausgabe = _pflicht(
        zugang,
        [
            *["log", "-n", str(anzahl), "--format=%H%x09%cs%x09%s"],
            *[f"refs/remotes/origin/{zugang.hauptzweig}", "--", *pfade],
        ],
    ).decode("utf-8", errors="replace")
    commits = []
    for zeile in ausgabe.splitlines():
        kennung, _, rest = zeile.partition("\t")
        datum, _, betreff = rest.partition("\t")
        commits.append(DatierterCommit(kennung, datum, betreff))
    return commits


def zweig_abholen(zugang: GitZugang, zweig: str, basis_commit: str) -> None:
    """Übernimmt Handarbeit aus Forgejo in den Arbeitszweig des Spiegels.

    Der neue Stand muss vom bisherigen Kopf oder von `basis_commit` abstammen, sonst ersetzte ein
    fremder Verlauf die Arbeit der Aufgabe.
    """
    _ref(zweig)
    _ref(basis_commit)
    fern = f"refs/remotes/origin/{zweig}"
    lokal = f"refs/heads/{zweig}"
    if not _ref_vorhanden(zugang, fern):
        raise GitFehler(f"Zweig {zweig} fehlt in Forgejo")
    neu = _aufloesen(zugang, fern)
    abstammung = ist_vorfahre(zugang, basis_commit, neu)
    if not abstammung and _ref_vorhanden(zugang, lokal):
        abstammung = ist_vorfahre(zugang, _aufloesen(zugang, lokal), neu)
    if not abstammung:
        raise GitFehler(f"Zweig {zweig} stammt weder vom bisherigen Kopf noch von basis_commit ab")
    _pflicht(zugang, ["branch", "-f", zweig, fern])


def datei_lesen(zugang: Lesezugang, commit: str, pfad: str) -> bytes:
    return _pflicht(zugang, ["show", f"{_ref(commit)}:{pfad}"])


def suchen(zugang: Lesezugang, commit: str, muster: str, pfad: str) -> list[Treffer]:
    """Wortsuche (`-F`, ohne Beachtung der Groß-/Kleinschreibung) im Stand `commit`."""
    ref = _ref(commit)
    if not muster_suchbar(muster):
        return []
    code, ausgabe, fehler = _lauf(
        zugang, ["grep", "-n", "-I", "-F", "-i", "-e", muster, ref, "--", pfad]
    )
    if code not in (0, 1):
        raise GitFehler(f"git grep gescheitert: {fehler.strip()}")
    treffer = []
    for zeile in ausgabe.decode("utf-8", errors="replace").splitlines():
        if (m := _GREP_ZEILE.fullmatch(zeile.removeprefix(f"{commit}:"))) is not None:
            treffer.append(Treffer(m["datei"], int(m["zeile"]), m["text"], ""))
    return treffer


# 05 Z.355: Diese Ordner durchsucht die Suche nach Begriffen nie, auf jeder Tiefe.
_OHNE_ORDNER = (".git", "node_modules", "vendor", "dist", "build")
SUCHE_HOECHSTENS = 15


def suchen_begriff(
    zugang: Lesezugang, commit: str, begriff: str, *, hoechstens: int = SUCHE_HOECHSTENS
) -> list[Treffer]:
    """Suche nach einem Begriff im Stand `commit` (05 Z.355): feste Zeichenkette, ohne Beachtung
    der Groß-/Kleinschreibung, ohne die Ordner aus `_OHNE_ORDNER`, höchstens `hoechstens` Treffer
    insgesamt in der Reihenfolge von `git grep` (A589).

    Die Ordner werden hier ausgefiltert, nicht per Pathspec-Magie: `_basisumgebung` setzt
    `GIT_LITERAL_PATHSPECS`, damit ein Pfad nie als Muster gilt, und dann wirkt `:(exclude)`
    nicht."""
    ref = _ref(commit)
    if not muster_suchbar(begriff):
        return []
    code, ausgabe, fehler = _lauf(
        zugang, ["grep", "-n", "-I", "-F", "-i", "-e", begriff, ref, "--", "."]
    )
    if code not in (0, 1):
        raise GitFehler(f"git grep gescheitert: {fehler.strip()}")
    treffer = []
    for zeile in ausgabe.decode("utf-8", errors="replace").splitlines():
        m = _GREP_ZEILE.fullmatch(zeile.removeprefix(f"{commit}:"))
        if m is None or any(t in _OHNE_ORDNER for t in m["datei"].split("/")[:-1]):
            continue
        treffer.append(Treffer(m["datei"], int(m["zeile"]), m["text"], ""))
        if len(treffer) >= hoechstens:
            break
    return treffer


def dateiliste(zugang: Lesezugang, commit: str) -> list[str]:
    """Die gewöhnlichen Dateien (Modus 100644 und 100755) im Stand `commit`, ohne Verweise und
    Untermodule (A589)."""
    ausgabe = _pflicht(zugang, ["ls-tree", "-r", "-z", _ref(commit)])
    pfade = []
    for eintrag in ausgabe.decode("utf-8", errors="replace").split("\0"):
        kopf, _, pfad = eintrag.partition("\t")
        if pfad and kopf.split(" ", 1)[0] in ("100644", "100755"):
            pfade.append(pfad)
    return pfade


def dateien_unter(zugang: Lesezugang, commit: str, pfad: str) -> list[tuple[str, str, str]]:
    """Gewoehnliche Dateien unter dem Verzeichnis als (Repo-Pfad, Blob-ID, Modus)."""
    ordner = pfad.rstrip("/") + "/"
    ausgabe = _pflicht(zugang, ["ls-tree", "-r", "-z", _ref(commit), "--", ordner])
    dateien = []
    for eintrag in ausgabe.split(b"\0"):
        if eintrag:
            kopf, name = eintrag.split(b"\t", 1)
            modus, _, blob = kopf.decode("ascii").split()
            if modus in ("100644", "100755"):
                dateien.append((name.decode("utf-8", "surrogateescape"), blob, modus))
    return dateien


def diff(zugang: GitZugang, basis: str, kopf: str) -> str:
    # `--no-renames` wie bei `geaenderte_dateien`: beide Sichten zeigen dieselben Dateien.
    ausgabe = _pflicht(
        zugang,
        [
            *("-c", "core.quotePath=false"),
            *("diff", "--no-color", "--no-renames", "-U3"),
            f"{_ref(basis)}..{_ref(kopf)}",
        ],
    )
    return ausgabe.decode("utf-8", errors="replace")


def geaenderte_dateien(zugang: GitZugang, basis: str, kopf: str) -> list[tuple[str, str]]:
    """(Status, Pfad) je Datei. Umbenennungen zählen als Löschen plus Anlegen (`--no-renames`)."""
    ausgabe = _pflicht(
        zugang,
        ["diff", "--name-status", "--no-renames", "-z", f"{_ref(basis)}..{_ref(kopf)}"],
    ).decode("utf-8", errors="replace")
    teile = ausgabe.split("\0")
    return [(teile[i], teile[i + 1]) for i in range(0, len(teile) - 1, 2)]


def dateien_je_commit(zugang: GitZugang, basis: str, kopf: str) -> list[str]:
    """Jede Datei, die irgendein Commit in `basis..kopf` berührt, auch wenn ein späterer Commit
    die Änderung zurücknimmt; Merges gegen jeden Elternteil (`-m`). Sortiert, ohne Doppel."""
    ausgabe = _pflicht(
        zugang,
        ["log", "--format=", "--name-only", "--no-renames", "-m", "-z"]
        + [f"{_ref(basis)}..{_ref(kopf)}"],
    ).decode("utf-8", errors="replace")
    return sorted({t.strip("\n") for t in ausgabe.split("\0")} - {""})


def commit_betreffe(zugang: GitZugang, basis: str, kopf: str, pfad: str) -> list[str]:
    """Nur die Betreffzeilen der Commits `basis..kopf`, die `pfad` berühren, älteste zuerst
    (05 Z.158, Quelle `absichtsbelege`). Der übrige Text bleibt draußen: dort kann stehen, was
    der Umsetzende über seine Arbeit urteilt, und das sieht die Linse nicht (Blind-Regel). Ohne
    die eigenen Commits der Arbeitsschleife (Zeile `Schwabencode-Lauf:` im Text, 05 §10.8): Ihr
    Betreff `Schritt <nr>: <ziel>` ist Plantext, und `plan` ist für die Linse blind (A1699)."""
    if not pfad:
        return []
    ausgabe = _pflicht(
        zugang,
        ["log", "--reverse", "--format=%s%x1f%b%x00", f"{_ref(basis)}..{_ref(kopf)}", "--", pfad],
    ).decode("utf-8", errors="replace")
    betreffe = []
    for eintrag in ausgabe.split("\0"):
        betreff, _, text = eintrag.partition("\x1f")
        if any(z.startswith(LAUF_MARKE) for z in text.splitlines()):
            continue
        if betreff.strip():
            betreffe.append(betreff.strip())
    return betreffe


def commit_nachrichten(zugang: GitZugang, basis: str, kopf: str) -> list[str]:
    """Die Nachrichten der Commits `basis..kopf`, älteste zuerst (Schritt 9, 08 §11)."""
    ausgabe = _pflicht(
        zugang, ["log", "--reverse", "--format=%B%x00", f"{_ref(basis)}..{_ref(kopf)}"]
    ).decode("utf-8", errors="replace")
    return [n.strip() for n in ausgabe.split("\0") if n.strip()]


def zweig_anlegen(zugang: GitZugang, zweig: str, commit: str) -> bool:
    """Legt den Arbeitszweig an, wenn es ihn noch nicht gibt. Wahr, wenn er neu entstand."""
    if _ref_vorhanden(zugang, f"refs/heads/{_ref(zweig)}"):
        return False
    _pflicht(zugang, ["branch", zweig, _ref(commit)])
    return True


def hochladen(zugang: GitZugang, zweig: str) -> None:
    """`git push origin <zweig>`, nie mit `--force`; der Hauptzweig wird nie hochgeladen."""
    if _ref(zweig) == zugang.hauptzweig:
        raise GitFehler("Der Hauptzweig wird nie hochgeladen")
    spezifikation = f"refs/heads/{zweig}:refs/heads/{zweig}"
    _pflicht(zugang, ["push", "origin", spezifikation], netz=True)


def hauptzweig_buendel(zugang: GitZugang) -> bytes:
    """Der Hauptzweig aus Forgejo als Bündel, nur für den Bau des vorbereiteten Abbilds (07 §4)."""
    return _pflicht(zugang, ["bundle", "create", "-", f"refs/remotes/origin/{zugang.hauptzweig}"])


def buendel_erzeugen(zugang: GitZugang, zweig: str) -> bytes:
    """Der Arbeitszweig als Bündel für den Aufbau eines Arbeitsplatzes.

    Mit vollem Ref-Namen, damit `<zweig>` nie auf einen gleichnamigen Zweig unter
    `refs/remotes/` fällt; im Bündel steht der Kopf als `refs/heads/<zweig>`.
    """
    return _pflicht(zugang, ["bundle", "create", "-", f"refs/heads/{_ref(zweig)}"])


_NULL_KENNUNG = "0" * 40  # `update-ref`: der Ref darf es vorher nicht geben


def zweig_setzen(zugang: GitZugang, zweig: str, neu: str, alt: str | None) -> bool:
    """Setzt den Arbeitszweig per Compare-and-swap auf `neu`, nur wenn er noch auf `alt` steht
    (`None`: es gibt ihn nicht). `False`, wenn ihn inzwischen jemand bewegt hat (K8 1a, A702).
    Der Hauptzweig wird nie gesetzt."""
    if _ref(zweig) == zugang.hauptzweig:
        raise GitFehler("Der Hauptzweig wird nie gesetzt")
    erwartet = _ref(alt) if alt is not None else _NULL_KENNUNG
    ref = f"refs/heads/{zweig}"
    code, _, fehler = _lauf(zugang, ["update-ref", ref, _ref(neu), erwartet])
    if code == 0:
        return True
    if commit_aufloesen(zugang, ref) != alt:
        return False
    raise GitFehler(f"git update-ref gescheitert: {fehler.strip()}")


def stand_buendel(zugang: GitZugang, zweig: str, commit: str) -> tuple[str, bytes]:
    """Ein Bündel genau des Commits `commit` für die Beweise der Handprüfung, ohne den
    Arbeitszweig anzufassen (K8 1a, A702). Dazu dient der Hilfszweig `<zweig>.pruefung`, fester
    Name je Aufgabe. Den Punkt erzeugt `kette.zweigname` nie, so trifft er keinen Aufgabenzweig.
    Ein liegen gebliebener Hilfszweig wird überschrieben. Gelöscht wird nur per CAS. Scheitert
    das, bleibt er stehen und wird protokolliert, denn ein liegen gebliebener Hilfszweig ist
    harmlos. Gibt den Kurznamen (für `Arbeitsplatz.aufbauen`) und das Bündel zurück."""
    name = f"{_ref(zweig)}.pruefung"
    ref = f"refs/heads/{name}"
    _pflicht(zugang, ["update-ref", ref, _ref(commit)])
    try:
        return name, _pflicht(zugang, ["bundle", "create", "-", ref])
    finally:
        try:
            code, _, fehler = _lauf(zugang, ["update-ref", "-d", ref, commit])
        except GitFehler as e:
            code, fehler = -1, str(e)
        if code != 0:
            logging.getLogger(__name__).warning(
                "Hilfszweig %s nicht gelöscht: %s", name, fehler.strip()
            )


def buendel_einspielen(zugang: GitZugang, daten: bytes, zweig: str) -> None:
    """Übernimmt die Commits eines Arbeitsplatzes in den Arbeitszweig des Spiegels.

    Ohne `+`: git nimmt nur an, was den Zweig vorwärts bewegt. Der Hauptzweig wird nie gesetzt.
    Die Bündeldatei liegt nur für die Dauer des Aufrufs in einem 0700-Verzeichnis.
    """
    if _ref(zweig) == zugang.hauptzweig:
        raise GitFehler("Der Hauptzweig wird nie aus einem Bündel gesetzt")
    basis = zugang.datenverzeichnis / "tmp"
    basis.mkdir(mode=0o700, parents=True, exist_ok=True)
    ordner = Path(tempfile.mkdtemp(prefix="buendel-", dir=basis))
    try:
        datei = ordner / "b.bundle"
        datei.write_bytes(daten)
        ref = f"refs/heads/{zweig}"
        _pflicht(zugang, ["fetch", "-q", str(datei), f"{ref}:{ref}"])
    finally:
        shutil.rmtree(ordner, ignore_errors=True)


def abbild_dateien(zugang: GitZugang) -> dict[str, bytes]:
    """Die Dateien der festen Liste aus 07 §4 in der Wurzel des Hauptzweigs, Name → Inhalt."""
    stand = f"refs/remotes/origin/{zugang.hauptzweig}"
    namen = _pflicht(zugang, ["ls-tree", "-z", "--name-only", stand]).decode("utf-8", "replace")
    return {
        name: datei_lesen(zugang, stand, name)
        for name in sorted(namen.split("\0"))
        if any(fnmatch.fnmatchcase(name, muster) for muster in ABBILD_DATEIEN)
    }


def ist_vorfahre(zugang: GitZugang, a: str, b: str) -> bool:
    code, _, fehler = _lauf(zugang, ["merge-base", "--is-ancestor", _ref(a), _ref(b)])
    if code not in (0, 1):
        raise GitFehler(f"git merge-base gescheitert: {fehler.strip()}")
    return code == 0


def ist_datei(zugang: GitZugang, commit: str, pfad: str) -> bool:
    """Ob `pfad` im Stand `commit` eine gewöhnliche Datei ist: kein Verzeichnis, kein Verweis
    (10 §3 V3, A291). `git show` gelingt auch für einen Baum."""
    zeile = _pflicht(zugang, ["ls-tree", _ref(commit), "--", pfad]).decode("utf-8")
    modus, _, rest = zeile.partition(" ")
    return modus in ("100644", "100755") and rest.rstrip("\n").endswith(f"\t{pfad}")
