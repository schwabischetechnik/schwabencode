# SPDX-License-Identifier: EUPL-1.2
"""Umsetzung von Hand einreichen (05 §10.8 Z.413, A293): Prüfung des Commits gegen den
Aufgabenzweig, dann `Dienst.handergebnis` mit dem Beleg, beides im Request (A748).

Ablauf (Reihenfolge nach Plan W5c-2 §2.2, §9 und §11.2):
0. Aufgabe lesen. Ist die Version eine andere als die, die der Nutzer gesehen hat: `Konflikt`.
   Nicht aktiv, nicht in der Umsetzung oder kein Commit: Ablehnung, noch ohne Zugang und Netz.
1. Zugang zum Spiegel bauen. Fehlt etwas an der Forgejo-Verbindung: Ablehnung.
2. Spiegel aktualisieren, in `Forgejo.git_zugriff` (Marken, Schutzschalter; 04 Z.146).
3. `projekt.toml` vom Hauptzweig aus dem Spiegel lesen, mit dem Leser der Einrichtung (A698).
4. `handumsetzung_pruefen` mit dem Dienst aus `dienst_fuer` (Fabriken dort, A697).
5. `handergebnis` mit dem Beleg. Hat sich die Aufgabe während der Prüfung geändert, ohne dass
   Schritt, Zweig oder Kopf sich bewegt haben, laufen 4 und 5 genau einmal neu, mit frischem Beleg
   und frischer Version (A699). Sonst `Konflikt`.

Wohin eine Meldung gehört (A494, A740): Gründe der Prüfung, die an der Eingabe hängen, stehen am
Feld „Commit“ (`Ablehnung.am_feld`). Eine Sperre im Spiegel und alles, was nicht an der Eingabe
hängt, stehen oben (A747, A750). Ausnahme Schritt „Projektdatei“: Ein Repofehler ohne Sperre ist
`SpiegelNichtBereit`, die Middleware antwortet 409 (A1576). Kein Weg führt zu einem 500.
"""

import logging
import re
import traceback
from collections.abc import Callable, Mapping
from typing import Any, cast

from django.utils.translation import gettext as _

from schwabencode_kern import definition, forgejo, git
from schwabencode_kern import dienst as kern_dienst
from schwabencode_kern.dienst import Abgelehnt, Akteur, ProjektLadefehler, SpiegelNichtBereit
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.zustand import AufgabeZustand
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.projekte import einrichtung, verbindungen
from schwabencode_web.projekte.models import Projekt, Verbindung

logger = logging.getLogger(__name__)

KENNUNG = "umsetzung:hand"


def _forgejo(v: Verbindung) -> forgejo.Forgejo:
    # Zur Laufzeit nachgeschlagen: Tests setzen `verbindungen.werkzeuge` ein (wie zweig.py).
    return verbindungen.werkzeuge.forgejo(v)


# Modulattribute, zur Laufzeit nachgeschlagen: tests/web setzt einen `file://`-Ursprung und einen
# Schein-Forgejo ein (Plan W5c-2 §9 Befund 2).
zugang_fuer: Callable[[Projekt], git.GitZugang] = einrichtung.git_zugang
lesezugang_fuer: Callable[[Projekt], git.Lesezugang] = einrichtung.spiegel_zugang
forgejo_fuer: Callable[[Verbindung], forgejo.Forgejo] = _forgejo

# Eine Lockdatei von git (Refs, packed-refs): Ein anderer Vorgang schreibt gerade in den Spiegel.
# Die Wörter erzeugt git selbst (A750); ein Fehlgriff führt nur zur allgemeinen Meldung.
# Nur „<datei>.lock': File exists“ und „could not lock config file …: File exists“ (die
# Konfiguration schreibt `spiegel_aktualisieren` bei jedem Aufruf). „cannot lock ref … is at …
# but expected …“ ist ein CAS-Fehler, „Permission denied“ ein kaputter Spiegel: keine Sperre.
_SPERRE = re.compile(
    r"\.lock'?:\s*File exists|could not lock config file [^\n]*: File exists", re.I
)


def _ist_sperre(text: str) -> bool:
    return _SPERRE.search(text) is not None


class Konflikt(Exception):
    """Die Aufgabe ist nicht mehr auf dem Stand, den der Nutzer gesehen hat."""


class Ablehnung(Exception):
    """Eine Ablehnung für das Formular; `am_feld`: am Feld „Commit“ statt oben."""

    def __init__(self, text: str, *, am_feld: bool) -> None:
        super().__init__(text)
        self.text = text
        self.am_feld = am_feld


class ProjektdateiAblehnung(Ablehnung):
    """Die Projektdatei fehlt oder ist fehlerhaft."""


def _sperre() -> Ablehnung:
    return Ablehnung(
        _(
            "Das Repository wird gerade von einem anderen Vorgang benutzt. "
            "Bitte den Schritt in einem Moment erneut absenden."
        ),
        am_feld=False,
    )


def _repo_fehler(e: BaseException, wo: str) -> Ablehnung:
    """Ein roher Fehler des Repositorys: geschwärzt protokolliert, dem Nutzer nur der Hinweis,
    dass nichts ausgeführt wurde (BV 13.12.2026). Eine Sperre wird nicht so gemeldet."""
    if _ist_sperre(str(e)):
        return _sperre()
    ablauf = "".join(traceback.format_exception(e))
    logger.error("Handumsetzung, %s: %s", wo, schwaerzen(ablauf))
    return Ablehnung(
        _("Das Repository meldet einen Fehler, der Vorgang wurde nicht ausgeführt."),
        am_feld=False,
    )


def _vorpruefen(ka: KernAufgabe, erwartete_version: int, commit: Any) -> None:
    """Schritt 0, vor jedem Zugang und Netz (Plan §9 Befunde 3 und 4)."""
    if ka.version != erwartete_version:
        raise Konflikt
    if ka.zustand != AufgabeZustand.AKTIV:
        raise Ablehnung(_("Die Aufgabe ist nicht aktiv"), am_feld=False)
    if ka.schritt != "umsetzung":
        raise Ablehnung(_("Die Aufgabe steht nicht in der Umsetzung"), am_feld=False)
    if not commit:
        raise Ablehnung(_("Der Commit der Umsetzung fehlt"), am_feld=True)  # A91


def projektdatei(projekt: Projekt, zugang: git.Lesezugang) -> definition.Projektdatei:
    """`projekt.toml` vom Hauptzweig im Spiegel (A698), gelesen wie in Schritt 6 der Einrichtung.

    Fehlt der Hauptzweig im Spiegel oder scheitert das Lesen, ist der Spiegel nicht bereit:
    `SpiegelNichtBereit` mit festem Text (A1576), ohne rohen Repo-Text. Eine Sperre bleibt
    `Ablehnung`."""
    try:
        sha = git.commit_aufloesen(zugang, f"refs/remotes/origin/{projekt.hauptzweig}")
        if sha is None:
            raise SpiegelNichtBereit(f"Hauptzweig {projekt.hauptzweig} fehlt im Spiegel")
        text = einrichtung.repo_datei_lesen(zugang, sha, einrichtung.PROJEKTDATEI)
    except (git.GitFehler, OSError) as e:
        ablehnung = _repo_fehler(e, "Projektdatei")
        if _ist_sperre(str(e)):
            raise ablehnung from e
        raise SpiegelNichtBereit("Projektdatei im Spiegel nicht lesbar") from e
    grund = ""
    if text is None:
        grund = _("fehlt")
    else:
        lesung = definition.projektdatei_lesen(
            text, projekt.arbeitsort, einrichtung.erlaubte_befehle(projekt)
        )
        if lesung.projekt is not None:
            return lesung.projekt
        grund = _("%(n)s Fehler") % {"n": len(lesung.fehler)}
    raise ProjektdateiAblehnung(
        _("Die Projektdatei %(p)s ist auf dem Hauptzweig nicht lesbar: %(g)s")
        % {"p": einrichtung.PROJEKTDATEI, "g": grund},
        am_feld=True,
    )


def planbefehle(projekt: Projekt) -> frozenset[str]:
    zugang = lesezugang_fuer(projekt)
    try:
        datei = projektdatei(projekt, zugang)
    except ProjektdateiAblehnung as e:
        raise ProjektLadefehler(e.text) from e
    except Ablehnung as e:
        raise Abgelehnt(e.text) from e
    namen = frozenset(datei.befehle)
    if projekt.arbeitsort == "dev_ssh":
        erlaubt = einrichtung.erlaubte_befehle(projekt)
        if erlaubt:
            return namen.intersection(erlaubt)
    return namen


def _pruefen(
    d: kern_dienst.Dienst,
    ka: KernAufgabe,
    projekt: Projekt,
    zugang: git.GitZugang,
    datei: definition.Projektdatei,
    commit: str,
) -> kern_dienst.Handcommit:
    try:
        return kern_dienst.handumsetzung_pruefen(
            d,
            ka,
            d.s.laeufe(ka.id),
            commit,
            zugang=zugang,
            arbeitsort=projekt.arbeitsort,
            projektdatei=datei,
            erlaubte_befehle=einrichtung.erlaubte_befehle(projekt),
            zeitlimit_s=datei.sandbox.zeitlimit_befehl_s,
        )
    except Abgelehnt as e:
        ursache = e.__cause__
        if isinstance(ursache, (git.GitFehler, ValueError, OSError)):
            # Ein technischer Fehler, den der Kern nur einpackt („ließ sich nicht prüfen: …“):
            # kein Grund für das Feld, sondern Sperre oder Repo-Fehler mit Protokoll (A750).
            raise _repo_fehler(ursache, "Prüfung") from e
        raise Ablehnung(str(e), am_feld=True) from e  # A740: der Text des Kerns wörtlich
    except (git.GitFehler, OSError) as e:
        raise _repo_fehler(e, "Prüfung") from e


def _aufgabe_lesen(d: kern_dienst.Dienst, aufgabe_id: int) -> KernAufgabe:
    """Die Aufgabe ohne Sperre. Das Kern-Protokoll `Speicher` kennt nur das Lesen unter Sperre;
    `dienst_fuer` baut den Dienst immer mit `DjangoSpeicher`, der auch ohne Sperre liest. Nur
    eine Typangabe, zur Laufzeit derselbe Aufruf."""
    return cast(DjangoSpeicher, d.s).aufgabe_lesen(aufgabe_id)


def einreichen(
    projekt: Projekt,
    aufgabe_id: int,
    wert: Mapping[str, Any],
    ak: Akteur,
    nutzer: str,
    erwartete_version: int,
) -> None:
    """Reicht `umsetzung:hand` ein. Wirft `Konflikt`, `Ablehnung` oder `SpiegelNichtBereit`
    (vorübergehend, die Middleware antwortet 409), sonst ist der Lauf da."""
    d = dienst_fuer(projekt)
    ka = _aufgabe_lesen(d, aufgabe_id)
    commit = wert.get("commit")
    _vorpruefen(ka, erwartete_version, commit)
    try:
        zugang = zugang_fuer(projekt)
        f = forgejo_fuer(projekt.forgejo)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning("Handumsetzung, Zugang: %s", schwaerzen(str(e)))
        raise Ablehnung(
            _("Der Aufgabenzweig ließ sich nicht prüfen: Forgejo-Verbindung unvollständig"),
            am_feld=False,
        ) from e
    try:
        f.git_zugriff(
            lambda: git.spiegel_aktualisieren(zugang, laufende_zweige=(ka.zweig,)),
            (git.GitAblehnung,),
        )
    except forgejo.ForgejoFehler as e:
        raise Ablehnung(
            _("Forgejo hat den Abruf des Aufgabenzweigs abgelehnt: %(e)s")
            % {"e": schwaerzen(str(e))},
            am_feld=False,
        ) from e
    except (git.GitFehler, ValueError, OSError) as e:
        raise _repo_fehler(e, "Spiegel") from e
    datei = projektdatei(projekt, zugang)
    ausgabe = sf.ergaenzen(KENNUNG, wert)
    for versuch in (1, 2):
        beleg = _pruefen(d, ka, projekt, zugang, datei, str(commit))
        try:
            d.handergebnis(
                ak,
                aufgabe_id,
                ausgabe,
                nutzer,
                KENNUNG,
                erwartete_version=beleg.version,
                handcommit=beleg,
            )
        except Abgelehnt as e:
            neu = _aufgabe_lesen(d, aufgabe_id)
            if neu.version == beleg.version:
                # Der Stand ist derselbe: Der Kern lehnt aus einem anderen Grund ab (A740).
                raise Ablehnung(str(e), am_feld=True) from e
            if versuch == 2 or not _nur_nebenbei_geaendert(ka, neu):
                raise Konflikt from e
            ka = neu  # A699: einmal neu prüfen, mit frischem Beleg und frischer Version
        else:
            return


def _nur_nebenbei_geaendert(alt: KernAufgabe, neu: KernAufgabe) -> bool:
    """A699: Die Version ist gestiegen, aber Zustand, Schritt, Zweig und Kopf sind gleich, etwa
    nach einer Notiz aus dem Abgleich. Die Eingabe des Nutzers ist dann nicht falsch."""
    felder = ("zustand", "schritt", "zweig", "kopf_commit")
    return all(getattr(alt, f) == getattr(neu, f) for f in felder)
