# SPDX-License-Identifier: EUPL-1.2
"""„Projekt einrichten“ (04 §8 Schritte 1–8, A489, A455 bis A458).

Läuft als Procrastinate-Job `projekte.einrichten` in der Warteschlange `standard`, je Projekt
höchstens einer (Sperre `projekt-einrichten-<id>`). Je Schritt eine Zeile der Ergebnisliste, nach
jeder Zeile in `Einrichtungslauf` gespeichert; beim ersten Fehler endet die Einrichtung. Erst
wenn alle Schritte gelingen, wird `eingerichtet_am` gesetzt. Forgejo nur über den Client der
Verbindung, git-Netzzugriffe nur über `Forgejo.git_zugriff` (vier Marken, Schutzschalter,
04 §7), `projekt.toml` nur über den Kern-Leser `definition.projektdatei_lesen`.
Netz-Werkzeuge kommen aus `verbindungen.werkzeuge` (Tests: Scheine).
"""

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from procrastinate.contrib.django.models import ProcrastinateJob
from procrastinate.exceptions import AlreadyEnqueued

from schwabencode_kern import definition, forgejo, git
from schwabencode_kern.dienst import ProjektLadefehler
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import SCHRITTE
from schwabencode_web import sichtbarkeit
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.dienste import EINRICHTUNG_NEU
from schwabencode_web.projekte.models import (
    Arbeitsort,
    Einrichtungslauf,
    EinrichtungZustand,
    Projekt,
    Umgebung,
    UmgebungArt,
)
from schwabencode_web.projekte.verbindungen import (
    Pruefzeile,
    fehlertext,
    forgejo_pruefen,
    geheimnisse_lesen,
    ssh_verbindung,
    werkzeuge,
)
from schwabencode_web.rechte import darf, verlangen

protokoll = logging.getLogger(__name__)

# Felder, deren Änderung `eingerichtet_am` leert (dienste.EINRICHTUNG_NEU), als Spalten.
GEPRUEFT = tuple(sorted(f"{f}_id" if f in ("forgejo", "sandbox") else f for f in EINRICHTUNG_NEU))
PROJEKTDATEI = ".schwabencode/projekt.toml"
SCHRITTORDNER = ".schwabencode/schritte"
GIT_MINDESTENS = (2, 30)
# 05 §9: je Werkzeug genau die Optionen, die 07 benutzt.
WERKZEUGE: tuple[tuple[str, ...], ...] = (
    ("git", "--version"),
    ("timeout", "--signal=TERM", "--kill-after=1", "5", "true"),
    ("realpath", "-m", "--", "/arbeit/x/y"),
    ("grep", "-rnIF", "--exclude-dir=.git", "-e", "x", "--", "/etc/hostname"),
    ("cat", "/dev/null"),
)
VORLAGE = """[projekt]
beschreibung = "Kurzbeschreibung des Projekts in zwei bis fünf Sätzen: Zweck, Sprache, Aufbau."

[befehle]
einrichten = ""          # Pflicht, darf leer sein
test = "pytest -q"       # Pflicht
lint = ""                # Pflicht, darf leer sein

[sandbox]
abbild = "python:3.13"   # Pflicht bei Arbeitsort sandbox, muss git enthalten
"""


@dataclass
class Ergebnis:
    repo_inhalte: bool  # Bedingung 2 oder E27: Inhalte aus dem Repo dürfen erscheinen (A472)
    zeilen: list[Pruefzeile] = field(default_factory=list)
    eingerichtet: bool = False
    vorlage: str = ""  # gesetzt, wenn projekt.toml fehlt
    projektdatei: str = ""  # gelesener Text, nur zur Anzeige mit Bedingung 2 oder E27
    schrittdateien: dict[str, str] = field(default_factory=dict)
    # Wird nach jeder neuen Zeile gerufen; der Job speichert so den Fortschritt (A455).
    gemeldet: Callable[["Ergebnis"], None] = lambda e: None


class _Abbruch(Exception):
    """Ein Schritt ist gescheitert; seine Zeile steht schon in der Liste."""


def _scheitern(e: Ergebnis, schritt: str, meldung: str) -> NoReturn:
    e.zeilen.append(Pruefzeile(schritt, False, meldung))
    e.gemeldet(e)
    raise _Abbruch


def _ok(e: Ergebnis, schritt: str, meldung: str = "") -> None:
    e.zeilen.append(Pruefzeile(schritt, True, meldung))
    e.gemeldet(e)


def _versuchen[T](e: Ergebnis, schritt: str, aufruf: Callable[[], T]) -> T:
    """Jeder Fehler eines Aufrufs wird die Zeile seines Schritts (Gesperrt, Netz, git, TLS)."""
    try:
        return aufruf()
    except _Abbruch:
        raise
    except Exception as fehler:
        _scheitern(e, schritt, fehlertext(fehler))


def _pem(wert: Any) -> str | None:
    """Leere PEM werden `None`: `GitZugang` unterscheidet „nicht gesetzt“ von einem Wert."""
    return str(wert or "") or None


def git_zugang(projekt: Projekt) -> git.GitZugang:
    v = projekt.forgejo
    e: Mapping[str, Any] = v.einstellungen
    g = geheimnisse_lesen(v)
    return git.GitZugang(
        datenverzeichnis=Path(settings.SC_DATENVERZEICHNIS),
        projekt_id=projekt.kurz,
        basis_url=str(e.get("basis_url") or ""),
        besitzer=projekt.repo_besitzer,
        repo=projekt.repo_name,
        bot_name=str(e.get("bot_name") or ""),
        schluessel=str(g.get("code_token") or ""),
        hauptzweig=projekt.hauptzweig,
        mtls_zertifikat=_pem(g.get("client_zertifikat_pem")),
        mtls_schluessel=_pem(g.get("client_schluessel_pem")),
        mtls_ca=_pem(g.get("ca_pem")),
        proxy_url=str(e.get("proxy_url") or "") or None,
    )


_GUTER_NAME = "gut"
_GUTER_ZWEIG = "main"


def _spiegelzugang_gueltig(daten: Path, kurz: str, zweig: str) -> bool:
    try:
        git.Spiegelzugang(datenverzeichnis=daten, projekt_id=kurz, hauptzweig=zweig)
    except ValueError:
        return False
    return True


def spiegel_zugang(projekt: Projekt) -> git.Spiegelzugang:
    """Lesezugang auf den Spiegel, ohne Verbindung und Geheimnis (A1624).

    `kurz` und `hauptzweig` sind in der DB freier als im Kern. Ein ungültiger Wert wird zur
    `ProjektLadefehler` (eine Ablehnung, endgültig, mit Störung für die Admins). Ihr Text ist fest:
    Projektname und Feldname, nie der Wert und nie der Text der Ausnahme (A1625). Der Feldname
    kommt aus der Prüfung jedes Felds gegen einen festen Gutwert des anderen. Jeder andere Fehler
    bleibt ein Programmfehler (A1627)."""
    daten = Path(settings.SC_DATENVERZEICHNIS)
    try:
        return git.Spiegelzugang(
            datenverzeichnis=daten, projekt_id=projekt.kurz, hauptzweig=projekt.hauptzweig
        )
    except ValueError as e:
        protokoll.warning("Spiegelzugang: %s", schwaerzen(str(e)))
        felder = [
            feld
            for feld, kurz, zweig in (
                ("kurz", projekt.kurz, _GUTER_ZWEIG),
                ("hauptzweig", _GUTER_NAME, projekt.hauptzweig),
            )
            if not _spiegelzugang_gueltig(daten, kurz, zweig)
        ]
        raise ProjektLadefehler(
            _("Projekt %(projekt)s: ungültige Angabe %(felder)s")
            % {"projekt": projekt.name, "felder": ", ".join(felder)}
        ) from e


def _recht(f: forgejo.Forgejo, repo: forgejo.Repo, s: forgejo.Schluessel, recht: str) -> bool:
    daten = f.repo(repo, s)
    rechte = daten.get("permissions") if isinstance(daten, dict) else None
    return isinstance(rechte, dict) and rechte.get(recht) is True


def _etiketten(f: forgejo.Forgejo, repo: forgejo.Repo) -> int:
    """Liest die Etiketten und legt fehlende an (04 §3); vorhandene bleiben unverändert."""
    vorhanden = {str(x.get("name")) for x in f.etiketten(repo)}
    fehlend = [n for n in forgejo.ETIKETT_FARBEN if n not in vorhanden]
    for name in fehlend:
        f.etikett_anlegen(repo, name, forgejo.ETIKETT_FARBEN[name])
    return len(fehlend)


def _schritte_1_bis_4(e: Ergebnis, f: forgejo.Forgejo, projekt: Projekt) -> None:
    for zeile in forgejo_pruefen(f, str(projekt.forgejo.einstellungen.get("bot_name") or "")):
        if not zeile.ok:
            _scheitern(e, zeile.schritt, zeile.meldung)
        _ok(e, zeile.schritt)
    repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
    schritt = _("3 Repository und Rechte (GET /repos/{o}/{r} mit beiden Schlüsseln)")
    if not _versuchen(e, schritt, lambda: _recht(f, repo, forgejo.Schluessel.KOMMENTAR, "pull")):
        _scheitern(e, schritt, _("Kommentar-Schlüssel ohne Leserecht (pull)"))
    if not _versuchen(e, schritt, lambda: _recht(f, repo, forgejo.Schluessel.CODE, "push")):
        _scheitern(e, schritt, _("Code-Schlüssel ohne Schreibrecht (push)"))
    _ok(e, schritt)
    schritt = _("4 Etiketten lesen und fehlende anlegen")
    angelegt = _versuchen(e, schritt, lambda: _etiketten(f, repo))
    _ok(e, schritt, _("%(n)s angelegt") % {"n": angelegt} if angelegt else "")


def erlaubte_befehle(projekt: Projekt) -> list[str]:
    """`Umgebung.erlaubte_befehle` von dev; in der Sandbox gilt die Liste nicht (05 §9). Auch für
    die Prüfung der Umsetzung von Hand (`aufgaben.handumsetzung`, A698): ein Leser."""
    if projekt.arbeitsort == Arbeitsort.SANDBOX:
        return []
    dev = Umgebung.objects.filter(projekt=projekt, art=UmgebungArt.DEV).first()
    return list(dev.erlaubte_befehle or []) if dev else []


def _schrittdateien(zugang: git.GitZugang, sha: str) -> dict[str, str]:
    """Überschriebene Schrittdefinitionen (05 „Überschreiben“) auf dem Hauptzweig, nur zur
    Anzeige. `git.py` kennt kein Auflisten; gelesen wird je möglichem Pfad aus dem Spiegel."""
    ordner = {s.kennung for s in SCHRITTE} - set(definition.ORDNER_ZU_SCHRITT.values())
    ordner |= set(definition.ORDNER_ZU_SCHRITT) | {definition.BEFUND_LINSE}
    pfade = [
        f"{SCHRITTORDNER}/{k}/{d}" for k in sorted(ordner) for d in ("schritt.toml", "prompt.md")
    ]
    pfade += [f"{SCHRITTORDNER}/audit/ebenen/{eb}.md" for eb in definition.EBENEN]
    gefunden = {}
    for pfad in pfade:
        inhalt = repo_datei_lesen(zugang, sha, pfad)
        if inhalt is not None:
            gefunden[pfad] = inhalt
    return gefunden


# `git show <commit>:<pfad>` mit LANG=C.UTF-8 (git.py): so meldet git einen fehlenden Pfad.
_PFAD_FEHLT = re.compile(r"path '[^']*' (does not exist in|exists on disk, but not in) ")


def repo_datei_lesen(zugang: git.Lesezugang, sha: str, pfad: str) -> str | None:
    """Datei aus dem Spiegel; `None` nur, wenn der Pfad im Commit fehlt. Jeder andere git-Fehler
    (Spiegel fehlt, Commit fehlt nach Force-Push, Zeitlimit) bleibt ein Fehler."""
    try:
        return werkzeuge.git_datei_lesen(zugang, sha, pfad).decode("utf-8", "replace")
    except git.GitFehler as fehler:
        if _PFAD_FEHLT.search(str(fehler)):
            return None
        raise


def _schritte_5_und_6(e: Ergebnis, f: forgejo.Forgejo, projekt: Projekt) -> definition.Projektdatei:
    schritt = _("5 git ls-remote und Hauptzweig")
    zugang = _versuchen(e, schritt, lambda: git_zugang(projekt))
    zweige = _versuchen(
        e,
        schritt,
        lambda: f.git_zugriff(lambda: werkzeuge.git_fern_pruefen(zugang), (git.GitAblehnung,)),
    )
    sha = zweige.get(projekt.hauptzweig)
    if not sha:
        _scheitern(e, schritt, _("Hauptzweig %(z)s fehlt") % {"z": projekt.hauptzweig})
    _ok(e, schritt)
    schritt = _("6 projekt.toml vom Hauptzweig lesen und prüfen")
    _versuchen(
        e,
        schritt,
        lambda: f.git_zugriff(lambda: werkzeuge.git_spiegel(zugang), (git.GitAblehnung,)),
    )
    text = _versuchen(e, schritt, lambda: repo_datei_lesen(zugang, sha, PROJEKTDATEI))
    if text is None:
        e.vorlage = VORLAGE
        _scheitern(e, schritt, _("%(p)s fehlt auf dem Hauptzweig") % {"p": PROJEKTDATEI})
    schrittdateien = _versuchen(e, schritt, lambda: _schrittdateien(zugang, sha))
    if e.repo_inhalte:
        e.projektdatei, e.schrittdateien = text, schrittdateien
    lesung = definition.projektdatei_lesen(text, projekt.arbeitsort, erlaubte_befehle(projekt))
    if lesung.projekt is None:
        if not e.repo_inhalte:  # Feldnamen und Meldungen können Text aus dem Repo enthalten
            n = len(lesung.fehler)
            _scheitern(e, schritt, _("%(n)s Fehler; Einzelheiten nur mit Leserecht") % {"n": n})
        meldung = "; ".join(
            f"{x.feld}: {x.meldung}" if x.feld else x.meldung for x in lesung.fehler
        )
        _scheitern(e, schritt, meldung)
    if lesung.projekt.sandbox.abbild.startswith("-"):
        # Das Abbild steht als Positionsargument vor `run`; ein „-“ machte es zur Option.
        _scheitern(e, schritt, _("sandbox.abbild darf nicht mit „-“ beginnen"))
    _ok(e, schritt)
    return lesung.projekt


def _git_version(ausgabe: str) -> tuple[int, int] | None:
    treffer = re.search(r"git version (\d+)\.(\d+)", ausgabe)
    return (int(treffer[1]), int(treffer[2])) if treffer else None


def _werkzeug_ok(name: str, exit_code: int, ausgabe: str) -> bool:
    if name == "grep":
        return exit_code in (0, 1)  # 1 heißt nur „kein Treffer“ (05 §9)
    if name == "git":
        version = _git_version(ausgabe)
        return exit_code == 0 and version is not None and version >= GIT_MINDESTENS
    return exit_code == 0


def _schritte_7_und_8(e: Ergebnis, projekt: Projekt, datei: definition.Projektdatei) -> None:
    if projekt.arbeitsort != Arbeitsort.SANDBOX or projekt.sandbox is None:
        _ok(e, _("7 Sandbox: entfällt (Arbeitsort dev_ssh)"))
        _ok(e, _("8 Werkzeuge des Abbilds: entfällt"))
        return
    lz, abbild, sandbox = projekt.sandbox_laufzeit, datei.sandbox.abbild, projekt.sandbox
    # `--init`: Ein Init-Prozess im Behälter räumt Kindprozesse ab, auch nach einem Zeitlimit.
    befehle = [[lz, "version"]] + [
        [lz, "run", "--rm", "--init", "--network", "none", abbild, *w] for w in WERKZEUGE
    ]
    schritt = _("7 Sandbox: SSH und %(lz)s version") % {"lz": lz}
    ergebnisse = _versuchen(
        e, schritt, lambda: werkzeuge.ssh_befehle(ssh_verbindung(sandbox), befehle)
    )
    for teil, was in zip(ergebnisse[:2], ("ssh", f"{lz} version"), strict=False):
        if teil.exit_code != 0:
            text = kuerzen_geschwaerzt(teil.ausgabe.strip(), 500, ende=True) or _(
                "Exit-Code %(c)s"
            ) % {"c": teil.exit_code}
            _scheitern(e, schritt, f"{was}: {text}")
    if len(ergebnisse) < 2:
        _scheitern(e, schritt, _("keine Antwort auf %(lz)s version") % {"lz": lz})
    _ok(e, schritt)
    schritt = _("8 Werkzeuge im Abbild %(a)s ohne Netz") % {
        "a": abbild if e.repo_inhalte else _("aus projekt.toml")
    }
    werkzeug_ergebnisse = ergebnisse[2:]
    if len(werkzeug_ergebnisse) < len(WERKZEUGE):
        _scheitern(e, schritt, _("Prüfung unvollständig"))
    gescheitert = [
        w[0]
        for w, r in zip(WERKZEUGE, werkzeug_ergebnisse, strict=False)
        if not _werkzeug_ok(w[0], r.exit_code, r.ausgabe)
    ]
    if gescheitert:
        _scheitern(e, schritt, _("gescheitert: %(w)s") % {"w": ", ".join(gescheitert)})
    _ok(e, schritt)


def _pruefen(e: Ergebnis, projekt: Projekt) -> None:
    """04 §8 Schritte 1–8. Setzt `eingerichtet_am` nur, wenn alle gelingen; ein Fehler lässt
    einen früheren Stempel stehen (A489). Die geprüften Werte gelten ab dem Beginn des Jobs."""
    geprueft = {f: getattr(projekt, f) for f in GEPRUEFT}
    try:
        f = _versuchen(e, _("1 Verbindung laden"), lambda: werkzeuge.forgejo(projekt.forgejo))
        _schritte_1_bis_4(e, f, projekt)
        datei = _schritte_5_und_6(e, f, projekt)
        _schritte_7_und_8(e, projekt, datei)
    except _Abbruch:
        return
    # Nur stempeln, wenn noch die geprüften Werte gelten: wer während des Laufs umstellt, hat
    # `eingerichtet_am` geleert (A476, A488), und das darf hier nicht überschrieben werden.
    if not Projekt.objects.filter(pk=projekt.pk, **geprueft).update(eingerichtet_am=timezone.now()):
        e.zeilen.append(
            Pruefzeile(_("Einrichtung"), False, _("Während der Prüfung geändert; bitte erneut."))
        )
        return
    e.eingerichtet = True


# --- Job (A455 bis A458) ----------------------------------------------------------------------

# Kurztitel je Schritt für die Anzeige des Fortschritts; die Zeilen selbst nennen mehr.
TITEL = {
    1: gettext_lazy("Verbindung und Erreichbarkeit"),
    2: gettext_lazy("Anmeldename beider Schlüssel"),
    3: gettext_lazy("Repository und Rechte"),
    4: gettext_lazy("Etiketten"),
    5: gettext_lazy("git ls-remote und Hauptzweig"),
    6: gettext_lazy("projekt.toml"),
    7: gettext_lazy("Sandbox"),
    8: gettext_lazy("Werkzeuge des Abbilds"),
}
_NUMMER = re.compile(r"(\d+) ")
AKTIVE_JOBS = ("todo", "doing")


class EinrichtungLaeuft(Exception):
    """Für das Projekt läuft schon eine Einrichtung oder wartet auf den Worker."""


def sperre(projekt_id: int) -> str:
    """Sperre je Projekt, wie `forgejo-abgleich-<id>`: höchstens ein Lauf wartend oder laufend."""
    return f"projekt-einrichten-{projekt_id}"


def laeuft_noch(lauf: Einrichtungslauf) -> bool:
    """Wartet oder läuft der Lauf wirklich? Nur, wenn auch sein Job noch offen ist. Ein Lauf, dessen
    Job tot ist (Worker beendet, Job gescheitert oder zurückgeholt), blockiert nicht (A456)."""
    if lauf.zustand == EinrichtungZustand.BEENDET or lauf.job_id is None:
        return False
    return ProcrastinateJob.objects.filter(id=lauf.job_id, status__in=AKTIVE_JOBS).exists()


def einrichtung_starten(nutzer: Nutzer, projekt: Projekt) -> Einrichtungslauf:
    """Reiht „Projekt einrichten“ als Job ein. Recht und Sicht werden VOR dem Lauf bestimmt; die
    Sicht des Starters gilt für die Meldungen des ganzen Laufs (A472, A457)."""
    from schwabencode_web.projekte import tasks  # tasks importiert dieses Modul

    verlangen(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN)
    repo_inhalte = sichtbarkeit.sichtbar(nutzer, projekt)
    with transaction.atomic():
        Projekt.objects.select_for_update().get(pk=projekt.pk)  # Starts je Projekt nacheinander
        lauf = Einrichtungslauf.objects.filter(projekt=projekt).first()
        if lauf is not None and laeuft_noch(lauf):
            raise EinrichtungLaeuft
        lauf = lauf or Einrichtungslauf(projekt=projekt)
        lauf.gestartet_von, lauf.gestartet_am, lauf.beendet_am = nutzer, timezone.now(), None
        lauf.zustand, lauf.repo_inhalte = EinrichtungZustand.WARTET, repo_inhalte
        lauf.zeilen, lauf.eingerichtet, lauf.vorlage = [], False, False
        lauf.projektdatei, lauf.schrittdateien = "", {}
        lauf.save()
        try:
            with transaction.atomic():
                lauf.job_id = tasks.einrichten.configure(
                    lock=sperre(projekt.pk), queueing_lock=sperre(projekt.pk)
                ).defer(lauf_id=lauf.pk)
        except AlreadyEnqueued:
            raise EinrichtungLaeuft from None
        lauf.save(update_fields=["job_id"])
    return lauf


def _sichern(lauf: Einrichtungslauf, e: Ergebnis) -> None:
    lauf.zeilen = [{"schritt": z.schritt, "ok": z.ok, "meldung": z.meldung} for z in e.zeilen]
    lauf.eingerichtet, lauf.vorlage = e.eingerichtet, bool(e.vorlage)
    if lauf.repo_inhalte:
        lauf.projektdatei, lauf.schrittdateien = e.projektdatei, e.schrittdateien
    lauf.save()


def lauf_ausfuehren(lauf_id: int) -> None:
    """Der Job: Schritte 1–8, nach jeder Zeile gespeichert (Autocommit, keine Transaktion um den
    Lauf). Ein erneut gestarteter Job beginnt von vorn (A458)."""
    lauf = Einrichtungslauf.objects.select_related("projekt", "gestartet_von").get(pk=lauf_id)
    projekt = lauf.projekt
    lauf.zustand, lauf.zeilen, lauf.beendet_am = EinrichtungZustand.LAEUFT, [], None
    lauf.save()
    e = Ergebnis(repo_inhalte=lauf.repo_inhalte, gemeldet=lambda e: _sichern(lauf, e))
    try:
        nutzer = lauf.gestartet_von
        if nutzer is None or not darf(nutzer, projekt, Aktion.PROJEKT_EINRICHTEN):
            e.zeilen.append(Pruefzeile(_("Recht"), False, _("Recht zum Einrichten fehlt.")))
        else:
            _pruefen(e, projekt)
    except Exception as fehler:
        protokoll.exception("Projekt einrichten %s gescheitert", projekt.kurz)
        meldung = fehlertext(fehler) if lauf.repo_inhalte else _("siehe Protokoll des Workers")
        e.zeilen.append(Pruefzeile(_("Einrichtung"), False, meldung))
        _beenden(lauf, e)
        raise
    _beenden(lauf, e)


def _beenden(lauf: Einrichtungslauf, e: Ergebnis) -> None:
    lauf.zustand, lauf.beendet_am = EinrichtungZustand.BEENDET, timezone.now()
    _sichern(lauf, e)


@dataclass
class Anzeige:
    """Der letzte Lauf, wie ihn der Betrachter sehen darf."""

    lauf: Einrichtungslauf
    zeilen: list[Pruefzeile]
    offen: list[str]  # noch nicht erreichte Schritte, „<n> <Kurztitel>“
    laeuft: bool
    abgebrochen: bool  # Zustand wartet/laeuft, aber der Job ist tot
    verborgen: bool  # Einzelheiten aus dem Repo für diesen Betrachter ausgeblendet
    vorlage: str
    repo_inhalte: bool


def _nummer(schritt: str) -> int | None:
    treffer = _NUMMER.match(schritt)
    return int(treffer[1]) if treffer else None


def anzeige(nutzer: Nutzer, projekt: Projekt) -> Anzeige | None:
    """Fortschritt für den Betrachter. Lief der Lauf mit Sicht des Starters, der Betrachter aber hat
    keine, erscheinen nur Nummer, Kurztitel und Ergebnis je Zeile (A457)."""
    lauf = Einrichtungslauf.objects.filter(projekt=projekt).select_related("gestartet_von").first()
    if lauf is None:
        return None
    zeilen = [Pruefzeile(str(z["schritt"]), bool(z["ok"]), str(z["meldung"])) for z in lauf.zeilen]
    sicht = lauf.repo_inhalte and sichtbarkeit.sichtbar(nutzer, projekt)
    verborgen = lauf.repo_inhalte and not sicht
    if verborgen:
        zeilen = [
            Pruefzeile(f"{n} {TITEL[n]}" if n in TITEL else _("Einrichtung"), z.ok)
            for z in zeilen
            for n in [_nummer(z.schritt)]
        ]
    aktiv = lauf.zustand != EinrichtungZustand.BEENDET
    laeuft = aktiv and laeuft_noch(lauf)
    erreicht = max((n for z in zeilen if (n := _nummer(z.schritt)) is not None), default=0)
    offen = [f"{n} {TITEL[n]}" for n in TITEL if n > erreicht] if aktiv else []
    return Anzeige(
        lauf=lauf,
        zeilen=zeilen,
        offen=offen,
        laeuft=laeuft,
        abgebrochen=aktiv and not laeuft,
        verborgen=verborgen,
        vorlage=VORLAGE if lauf.vorlage else "",
        repo_inhalte=sicht,
    )
