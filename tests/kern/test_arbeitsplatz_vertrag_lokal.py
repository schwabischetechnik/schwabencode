"""Bindung der Vertragsreihe (07 §8) ohne Dienste: lokaler Arbeitsplatz und Dev-SSH.

Für Dev-SSH steht ein Programm namens `ssh` vor dem echten im Suchpfad. Es führt den fernen
Befehl in einer lokalen Shell aus, wie es der ferne Rechner täte; die Maskierung läuft also
vollständig durch. Gegen einen echten SSH-Server läuft dieselbe Reihe in `tests/e2e/`.
"""

import os
from collections.abc import Collection, Mapping
from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import (
    GIT_WARTUNG_IM_VORDERGRUND,
    Arbeitsplatz,
    LokalArbeitsplatz,
    SshArbeitsplatz,
)
from tests.hilfen.fernrechner import sitzung_ohne_verbindung
from tests.kern.arbeitsplatz_vertrag import (
    Vertrag,
    Vertragsumgebung,
    aufzeichnen_lokal,
    aufzeichnen_ssh,
)

SSH_ERSATZ = """#!/bin/sh
for a in "$@"; do
  if [ "$a" = "-O" ]; then exit 0; fi
  letztes=$a
done
exec sh -c "$letztes"
"""


class TestVertragLokal(Vertrag):
    @pytest.fixture
    def umgebung(self, monkeypatch: pytest.MonkeyPatch) -> Vertragsumgebung:
        orte: list[str] = []

        def erzeugen(befehle: Mapping[str, str], erlaubt: Collection[str]) -> Arbeitsplatz:
            platz = LokalArbeitsplatz(befehle, erlaubt)
            orte.append(str(platz.arbeitsverzeichnis.parent))
            return platz

        umgebung = Vertragsumgebung(erzeugen, orte)
        aufzeichnen_lokal(monkeypatch, umgebung.aufrufe)
        return umgebung


class TestVertragDevSshErsatz(Vertrag):
    @pytest.fixture
    def umgebung(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Vertragsumgebung:
        programme = tmp_path / "bin"
        programme.mkdir()
        (programme / "ssh").write_text(SSH_ERSATZ, encoding="utf-8")
        (programme / "ssh").chmod(0o755)
        monkeypatch.setenv("PATH", f"{programme}:{os.environ['PATH']}")
        # Der Ersatz startet git hier mit der Umgebung von pytest: Wartung im Vordergrund (A297).
        for name, wert in GIT_WARTUNG_IM_VORDERGRUND.items():
            monkeypatch.setenv(name, wert)
        basis = tmp_path / "dev"
        basis.mkdir()
        sitzung = sitzung_ohne_verbindung(tmp_path)

        def erzeugen(befehle: Mapping[str, str], erlaubt: Collection[str]) -> Arbeitsplatz:
            return SshArbeitsplatz(sitzung, str(basis), 1, befehle, erlaubt)

        umgebung = Vertragsumgebung(erzeugen, [str(basis)])
        aufzeichnen_ssh(monkeypatch, umgebung.aufrufe)
        return umgebung
