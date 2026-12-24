"""Ersatz für den fernen Rechner in den Formtests der Arbeitsplätze (docs/spec/07 §4, §5).

Ersetzt `ssh.prozess_ausfuehren` und `ssh.prozess_roh`. Jeder Aufruf wird zurück in die ferne
argv zerlegt: die ssh-Optionen und das umschließende `timeout` fallen weg, ein Verzeichnis aus
`ssh.fernbefehl` wird als `verzeichnis` notiert. Die Antwort liefert eine Funktion des Tests.
Es entsteht nie eine Verbindung.
"""

import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from schwabencode_kern import ssh
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.ssh import Rohergebnis, SshSitzung, SshVerbindung

_CD = 'cd "$1" && shift && exec "$@"'


@dataclass
class Aufruf:
    argv: list[str]
    eingabe: bytes | None
    zeitlimit_s: int  # das ferne Zeitlimit des äußeren `timeout`
    verzeichnis: str | None = None


Antwort = Callable[[Aufruf], tuple[int, bytes]]


def _zerlegen(argv: Sequence[str], eingabe: bytes | None) -> Aufruf:
    fern = shlex.split(argv[-1])
    assert fern[:3] == ["timeout", "--signal=TERM", "--kill-after=10"], fern
    zeitlimit, rest = int(fern[3]), fern[4:]
    if rest[:4] == ["sh", "-c", _CD, "sh"]:
        return Aufruf(rest[5:], eingabe, zeitlimit, rest[4])
    return Aufruf(rest, eingabe, zeitlimit)


@dataclass
class Fernrechner:
    antwort: Antwort = field(default=lambda aufruf: (0, b""))
    aufrufe: list[Aufruf] = field(default_factory=list)

    def argvs(self) -> list[list[str]]:
        return [a.argv for a in self.aufrufe]

    def _ausfuehren(
        self,
        argv: Sequence[str],
        *,
        eingabe: bytes | None = None,
        zeitlimit_s: float | None = None,
        unter_timeout: bool = False,
        **_: object,
    ) -> Befehlsergebnis:
        aufruf = _zerlegen(argv, eingabe)
        self.aufrufe.append(aufruf)
        code, ausgabe = self.antwort(aufruf)
        return Befehlsergebnis(code, ausgabe.decode("utf-8", "replace"), 1, code in (124, 137))

    def _roh(
        self,
        argv: Sequence[str],
        *,
        eingabe: bytes | None = None,
        zeitlimit_s: float,
        grenze: int | None = None,
        unter_timeout: bool = False,
    ) -> Rohergebnis:
        # Die Grenze zur Laufzeit lesen, damit ein Test sie senken kann.
        grenze = ssh.ROH_GRENZE if grenze is None else grenze
        aufruf = _zerlegen(argv, eingabe)
        self.aufrufe.append(aufruf)
        code, ausgabe = self.antwort(aufruf)
        fehler = "" if code == 0 else ausgabe.decode("utf-8", "replace")
        return Rohergebnis(code, ausgabe[:grenze], fehler, False, len(ausgabe) > grenze)


def fernrechner(monkeypatch: pytest.MonkeyPatch) -> Fernrechner:
    rechner = Fernrechner()
    monkeypatch.setattr(ssh, "prozess_ausfuehren", rechner._ausfuehren)
    monkeypatch.setattr(ssh, "prozess_roh", rechner._roh)
    return rechner


def sitzung_ohne_verbindung(ordner: Path) -> SshSitzung:
    """Eine Sitzung, deren Dateien nie gebraucht werden, weil der Ersatz antwortet."""
    verbindung = SshVerbindung(
        "example.org", 22, "bot", "PRIVATER-TESTSCHLUESSEL-0009", "example.org ssh-ed25519 AAAA"
    )
    return SshSitzung(verbindung, ordner, ordner)
