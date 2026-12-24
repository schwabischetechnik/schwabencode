# SPDX-License-Identifier: EUPL-1.2
"""Arbeitszweig einer Aufgabe vorbereiten (03 Z.122, 00 Z.72): der Inhalt des Jobs
`aufgaben.zweig_vorbereiten`.

Spiegel aktualisieren, `basis_commit` = Kopf des Hauptzweigs (ein gesetzter bleibt), Zweig im
Spiegel auf `basis_commit` anlegen, nach Forgejo hochladen, dann `Dienst.zweig_vorbereitet`. Nur
öffentliche Funktionen aus `schwabencode_kern.git` und `Dienst`. Netzzugriffe von git laufen in
`Forgejo.git_zugriff` (vier Marken, Schutzschalter; 04 Z.146), wie bei der Einrichtung.

Gibt es den Zweig schon (Wiederholung nach einem Abbruch), bleibt er, und sein Kopf ist die Basis.
Scheitert ein Versuch, bekommen die Projekt-Admins eine Störung (gleicher Text nur einmal offen,
A433), und der Job scheitert. Vorübergehende Fehler wiederholt Procrastinate (A696).
"""

from collections.abc import Callable

from schwabencode_kern import forgejo, git
from schwabencode_kern.zustand import AufgabeZustand
from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.projekte import einrichtung, verbindungen
from schwabencode_web.projekte.models import Projekt, Verbindung

BEENDET = (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN)


def _forgejo(v: Verbindung) -> forgejo.Forgejo:
    # Zur Laufzeit nachgeschlagen: Tests setzen `verbindungen.werkzeuge` ein.
    return verbindungen.werkzeuge.forgejo(v)


def vorbereiten(
    aufgabe_id: int,
    *,
    zugang_fuer: Callable[[Projekt], git.GitZugang] = einrichtung.git_zugang,
    forgejo_fuer: Callable[[Verbindung], forgejo.Forgejo] = _forgejo,
) -> None:
    a = Aufgabe.objects.select_related("projekt__forgejo").get(pk=aufgabe_id)
    if a.zustand in BEENDET or not a.zweig:
        return
    projekt = a.projekt
    try:
        _vorbereiten(a, projekt, zugang_fuer(projekt), forgejo_fuer(projekt.forgejo))
    except Exception as fehler:
        text = f"Arbeitszweig für Aufgabe #{a.pk} nicht vorbereitet: {fehler}"
        forgejo_dienste._stoerung(forgejo_dienste._projekt_admins(projekt), text, projekt=projekt)
        raise


def _vorbereiten(a: Aufgabe, projekt: Projekt, zugang: git.GitZugang, f: forgejo.Forgejo) -> None:
    zweig = a.zweig

    def spiegel_aktualisieren() -> None:
        git.spiegel_aktualisieren(zugang, laufende_zweige=(zweig,))

    def hochladen() -> None:
        git.hochladen(zugang, zweig)

    f.git_zugriff(spiegel_aktualisieren, (git.GitAblehnung,))
    # Ohne `basis_commit` kann auf dem Zweig noch nichts committet sein: Gibt es ihn schon (ein
    # früherer Versuch scheiterte nach `zweig_anlegen`), ist sein Kopf die Basis, nicht ein
    # inzwischen weitergerückter Hauptzweig.
    basis = (
        a.basis_commit
        or git.commit_aufloesen(zugang, f"refs/heads/{zweig}")
        or git.commit_aufloesen(zugang, f"refs/remotes/origin/{projekt.hauptzweig}")
    )
    if not basis:
        raise git.GitFehler(f"Hauptzweig {projekt.hauptzweig} fehlt in Forgejo")
    git.zweig_anlegen(zugang, zweig, basis)
    f.git_zugriff(hochladen, (git.GitAblehnung,))
    dienst_fuer(projekt).zweig_vorbereitet(a.pk, basis)
