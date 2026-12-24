# SPDX-License-Identifier: EUPL-1.2
"""Der Stand des Hauptzweigs aus dem lokalen Spiegel (A576, A594; plan-b4c-p23 §1, §7, §10).

- `spiegel_hauptzweig(projekt)` ist der `dienst.Hauptzweigleser` im Betrieb; `dienst_fuer` bindet
  ihn an jeden Dienst. Er liest nur den Spiegel, ohne fetch und ohne Netz: Die Annahme läuft in
  der Ereignistransaktion (A584). Fehlt der Spiegel oder der Hauptzweig darin, wirft er
  `GitFehler` und gibt nie `None` zurück (A577); der Dienst macht daraus eine Ablehnung.
- `spiegel_oeffnen(projekt)` ist der Spiegel eines KI-Laufs der Brücke: einmal fetch über den
  Schutzschalter (vier Marken, 06 §6 Schritt 4), dann derselbe Stand für den ganzen Lauf.
"""

import errno
import hashlib
import os
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from schwabencode_kern import git
from schwabencode_kern.befund import Dateiliste
from schwabencode_kern.definition import LadeFehler
from schwabencode_kern.pruefungen.typen import Treffer
from schwabencode_web.projekte import einrichtung
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.projekte.verbindungen import werkzeuge

LETZTE_COMMITS = 20  # 05 Z.160


@dataclass(frozen=True)
class Spiegelstand:
    """Ein aufgelöster Commit des Hauptzweigs im Spiegel. Jede Datei wird höchstens einmal
    gelesen (`git show`), auch wenn mehrere Prüfungen sie brauchen."""

    zugang: git.Lesezugang
    commit: str
    dateizugriff: Dateiliste

    def suchen(self, begriff: str) -> list[Treffer]:
        return git.suchen_begriff(self.zugang, self.commit, begriff)

    def letzte_commits(self, pfade: Sequence[str]) -> list[git.DatierterCommit]:
        """Liest `refs/remotes/origin/<hz>`, nicht `commit` (git.py; OFFEN an BV, §10.1 R6)."""
        return git.letzte_commits_datiert(self.zugang, list(pfade), LETZTE_COMMITS)

    def projektdatei(self) -> str | None:
        return self.dateizugriff.lies(einrichtung.PROJEKTDATEI)


def stand_lesen(zugang: git.Lesezugang, hauptzweig: str) -> Spiegelstand:
    """Der Stand von `refs/remotes/origin/<hauptzweig>`, ohne fetch. Gelesen wird eine Datei erst
    bei Bedarf, als UTF-8 mit Ersatzzeichen; ist sie nicht lesbar, `None`."""
    commit = git.commit_aufloesen(zugang, f"refs/remotes/origin/{hauptzweig}")
    if commit is None:
        raise git.GitFehler(f"Hauptzweig {hauptzweig} fehlt im Spiegel")
    return stand_bei(zugang, commit)


def stand_bei(zugang: git.Lesezugang, commit: str) -> Spiegelstand:
    """Der Stand eines Commits im Spiegel (B6: der Kopf des Arbeitszweigs für die Prüfkette)."""

    @cache
    def lesen(pfad: str) -> str | None:
        try:
            return git.datei_lesen(zugang, commit, pfad).decode("utf-8", errors="replace")
        except git.GitFehler:
            return None

    return Spiegelstand(zugang, commit, Dateiliste(git.dateiliste(zugang, commit), lesen))


def definitionsordner(projekt: Projekt) -> Path | None:
    """Legt Definitionen unter ihrer Inhaltsadresse per tmp und rename ab.

    Bei ungueltigem Pfad oder Kollision folgt LadeFehler. GitFehler gehen nach oben. Der Zugang
    ist ein reiner Lesezugang ohne Verbindung (A1624); ein ungültiges `kurz` oder `hauptzweig` wirft
    dort die `ProjektLadefehler`.
    """
    zugang = einrichtung.spiegel_zugang(projekt)
    commit = git.commit_aufloesen(zugang, f"refs/remotes/origin/{projekt.hauptzweig}")
    if commit is None:
        raise git.GitFehler(f"Hauptzweig {projekt.hauptzweig} fehlt im Spiegel")
    praefix = ".schwabencode/schritte/"
    dateien = git.dateien_unter(zugang, commit, praefix)
    if not dateien:
        return None

    zeilen = []
    dateinamen: set[Path] = set()
    ordner: set[Path] = set()
    for pfad, blob, modus in dateien:
        relativ = pfad.removeprefix(praefix)
        if not pfad.startswith(praefix) or any(t in ("", ".", "..") for t in relativ.split("/")):
            raise LadeFehler(pfad, "", "ungültiger Definitionspfad")
        name = Path(relativ)
        if name in dateinamen or name in ordner or not dateinamen.isdisjoint(name.parents):
            raise LadeFehler(pfad, "", "Kollision im Definitionspfad")
        dateinamen.add(name)
        ordner.update(name.parents)
        zeilen.append(f"{modus} {blob}\t{pfad}\0".encode("utf-8", "surrogateescape"))
    basis = zugang.datenverzeichnis / "definitionen"
    ziel = basis / hashlib.sha256(b"".join(sorted(zeilen))).hexdigest()
    if ziel.is_dir():
        return ziel

    basis.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tmp-", dir=basis) as tmp:
        for pfad, _, _ in dateien:
            datei = Path(tmp) / pfad.removeprefix(praefix)
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_bytes(git.datei_lesen(zugang, commit, pfad))
        try:
            os.rename(tmp, ziel)
        except OSError as fehler:
            if fehler.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not ziel.is_dir():
                raise
    return ziel


def spiegel_hauptzweig(
    projekt: Projekt,
    *,
    lesezugang_fuer: Callable[[Projekt], git.Lesezugang] = einrichtung.spiegel_zugang,
) -> Dateiliste:
    """Die gewöhnlichen Dateien von `refs/remotes/origin/<hauptzweig>` im Spiegel (A577)."""
    return stand_lesen(lesezugang_fuer(projekt), projekt.hauptzweig).dateizugriff


def spiegel_oeffnen(projekt: Projekt) -> Spiegelstand:
    """Spiegel aktualisieren (fetch nach vier Marken, Muster einrichtung.py Schritt 6), dann den
    Stand des Hauptzweigs auflösen (A594). `Gesperrt` und `GitFehler` gehen nach oben; die
    Brücke beendet den Lauf damit als `fehlgeschlagen`."""
    zugang = einrichtung.git_zugang(projekt)
    werkzeuge.forgejo(projekt.forgejo).git_zugriff(
        lambda: werkzeuge.git_spiegel(zugang), (git.GitAblehnung,)
    )
    return stand_lesen(zugang, projekt.hauptzweig)


Spiegelfabrik = Callable[[Projekt], Spiegelstand]
