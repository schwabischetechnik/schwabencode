# SPDX-License-Identifier: EUPL-1.2
"""Vorprüfungen des Deploy-Gates (docs/spec/10 §3, V1–V10). `vorpruefungen` ist rein und
bekommt nur Tatsachen.

Was Git oder SSH erst beantworten (Vorfahre-Beziehung, Skript im Stand, Test der Verbindung),
stellt `tatsachen_ermitteln` vorher fest, über `git.py` am Spiegel und einen SSH-Test, den der
Aufrufer bindet. Ein- und Ausgabe steckt dabei nur in diesen Bausteinen (01 §3).
"""

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from schwabencode_kern import git
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.rollen import Aktion, Kontext, darf
from schwabencode_kern.ssh import SshFehler
from schwabencode_kern.zustand import Rolle

SSH_TEST_GUELTIG = timedelta(hours=24)
_AKTIV = frozenset({"wartend", "laeuft"})


@dataclass(frozen=True)
class Vorpruefung:
    name: str
    bestanden: bool
    sperrend: bool
    text: str


@dataclass(frozen=True)
class DeployAufgabe:
    kopf_commit: str
    merge_commit: str
    sperrliste: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeployUmgebung:
    art: str  # `int` oder `live`
    stand_commit: str = ""


@dataclass(frozen=True)
class DeployLauf:
    """Ein Lauf der Aufgabe, soweit die Vorprüfungen ihn brauchen."""

    schritt: str
    zustand: str
    art: str = "programm"
    commit: str = ""
    umgebung: str = ""
    grund: str = ""


@dataclass(frozen=True)
class Projektdaten:
    jetzt: datetime
    merge_im_hauptzweig: bool = False
    deploy_sh_vorhanden: bool = False
    ssh_test_ok: bool = False
    ssh_test_zeit: datetime | None = None
    rolle: Rolle | None = None
    ist_instanz_admin: bool = False
    automatisch_int: bool = False
    hat_int_umgebung: bool = True
    gescheiterte_outbox: int = 0
    stand_ist_vorfahre: bool = True
    stand_uebersteuert: bool = False
    # V5 über alle Aufgaben: ein Deploy-Lauf einer ANDEREN Aufgabe auf dieselbe Umgebung ist
    # `wartend` oder `laeuft` (die eigenen stehen in `laeufe`).
    andere_deploys_aktiv: bool = False
    # Ein Deploy-Lauf einer anderen Aufgabe wartet nur (Sperre je Umgebung, 10 §4). Er zählt beim
    # Auslösen, nicht in der Nachprüfung des Laufs, der die Sperre schon hat.
    andere_deploys_wartend: bool = False


@dataclass(frozen=True)
class Tatsachen:
    """Was Git und SSH für einen Deploy beantwortet haben (V1, V3, V4, V10), ermittelt vor dem
    Ereignis und außerhalb seiner Transaktion (A431), dazu der Stand, für den sie gelten. Passt
    der Stand nicht mehr zur Aufgabe oder Umgebung, gelten sie nicht (`Dienst.deploy_vorpruefen`).
    """

    umgebung: str  # `int` oder `live`: die Umgebung, für die sie ermittelt wurden
    merge_commit: str
    stand_commit: str
    merge_im_hauptzweig: bool
    deploy_sh_vorhanden: bool
    stand_ist_vorfahre: bool
    ssh_test_ok: bool
    ssh_test_zeit: datetime | None


def als_tatsachen(aufgabe: DeployAufgabe, umgebung: DeployUmgebung, p: Projektdaten) -> Tatsachen:
    """Die Tatsachen aus dem Ergebnis von `tatsachen_ermitteln`."""
    return Tatsachen(
        umgebung.art,
        aufgabe.merge_commit,
        umgebung.stand_commit,
        p.merge_im_hauptzweig,
        p.deploy_sh_vorhanden,
        p.stand_ist_vorfahre,
        p.ssh_test_ok,
        p.ssh_test_zeit,
    )


def _v1(a: DeployAufgabe, p: Projektdaten) -> Vorpruefung:
    ok = bool(a.merge_commit) and p.merge_im_hauptzweig
    text = (
        "merge_commit liegt im Hauptzweig"
        if ok
        else "merge_commit fehlt oder liegt nicht im Hauptzweig des Spiegels"
    )
    return Vorpruefung("v1_merge_im_hauptzweig", ok, True, text)


def _v2(a: DeployAufgabe, laeufe: list[DeployLauf]) -> Vorpruefung:
    ok = bool(a.merge_commit) and any(
        x.schritt == "pruefungen" and x.zustand == "angenommen" and x.commit == a.kopf_commit
        for x in laeufe
    )
    text = (
        "Prüfungen für den gemergten Kopf-Commit angenommen"
        if ok
        else "Kein angenommener Prüfungslauf für den gemergten Kopf-Commit"
    )
    return Vorpruefung("v2_pruefungen_angenommen", ok, True, text)


def _v3(p: Projektdaten) -> Vorpruefung:
    text = (
        "deploy.sh liegt im Stand von merge_commit"
        if p.deploy_sh_vorhanden
        else "deploy.sh fehlt im Stand von merge_commit"
    )
    return Vorpruefung("v3_deploy_skript", p.deploy_sh_vorhanden, True, text)


def _v4(p: Projektdaten) -> Vorpruefung:
    frisch = p.ssh_test_zeit is not None and p.jetzt - p.ssh_test_zeit < SSH_TEST_GUELTIG
    ok = p.ssh_test_ok and frisch
    text = (
        "Verbindungstest erfolgreich und jünger als 24 Stunden"
        if ok
        else "Verbindungstest fehlt, ist älter als 24 Stunden oder gescheitert; "
        "er wird jetzt ausgeführt"
    )
    return Vorpruefung("v4_ssh_getestet", ok, True, text)


def _v5(u: DeployUmgebung, laeufe: list[DeployLauf], p: Projektdaten) -> Vorpruefung:
    belegt = p.andere_deploys_aktiv or [
        x
        for x in laeufe
        if x.schritt.startswith("deploy-") and x.umgebung == u.art and x.zustand in _AKTIV
    ]
    text = f"Auf {u.art} läuft schon ein Deploy" if belegt else f"Kein anderer Deploy auf {u.art}"
    return Vorpruefung("v5_kein_paralleler_deploy", not belegt, True, text)


def _v6(u: DeployUmgebung, p: Projektdaten) -> Vorpruefung:
    if u.art == "int" and p.automatisch_int:
        return Vorpruefung("v6_rolle", True, True, "Automatischer Lauf auf int")
    kontext = Kontext(umgebung=u.art, ist_instanz_admin=p.ist_instanz_admin)
    ok = darf(p.rolle, Aktion.DEPLOY_AUSLOESEN, kontext)
    noetig = "Leitung" if u.art == "live" else "Entwickler"
    text = "Rolle reicht" if ok else f"Für {u.art} ist mindestens die Rolle {noetig} nötig"
    return Vorpruefung("v6_rolle", ok, True, text)


def _v7(laeufe: list[DeployLauf], a: DeployAufgabe, p: Projektdaten) -> Vorpruefung:
    name = "v7_integration_zuerst"
    gelaufen = any(
        x.schritt == "deploy-integration"
        and x.zustand == "angenommen"
        and x.art != "uebersprungen"
        and x.commit == a.merge_commit
        for x in laeufe
    )
    if gelaufen:
        return Vorpruefung(name, True, True, "deploy-integration lief mit demselben Commit")
    uebersprungen = [
        x for x in laeufe if x.schritt == "deploy-integration" and x.art == "uebersprungen"
    ]
    if not p.hat_int_umgebung:
        return Vorpruefung(name, False, False, "Warnung: das Projekt hat keine Umgebung int")
    if uebersprungen:
        grund = uebersprungen[-1].grund
        return Vorpruefung(
            name, False, False, f"Warnung: deploy-integration übersprungen, Grund: {grund}"
        )
    return Vorpruefung(name, False, True, "deploy-integration lief nicht mit diesem Commit")


def _v8(p: Projektdaten) -> Vorpruefung:
    text = (
        "Keine gescheiterte Outbox-Zeile"
        if p.gescheiterte_outbox == 0
        else f"{p.gescheiterte_outbox} gescheiterte Outbox-Zeile(n) der Aufgabe"
    )
    return Vorpruefung("v8_outbox", p.gescheiterte_outbox == 0, False, text)


def _v9(a: DeployAufgabe) -> Vorpruefung:
    beruehrt = bool({"deploy", "schwabencode"} & set(a.sperrliste))
    text = (
        "Diese Aufgabe hat die Auslieferung selbst geändert; siehe die beiden Diff-Review-Läufe"
        if beruehrt
        else "Der Diff berührt die Auslieferung nicht"
    )
    return Vorpruefung("v9_sperrliste", not beruehrt, False, text)


def _v10(u: DeployUmgebung, p: Projektdaten) -> Vorpruefung:
    name = "v10_kein_neuerer_stand"
    if not u.stand_commit or p.stand_ist_vorfahre:
        return Vorpruefung(name, True, True, "Kein neuerer Stand auf der Umgebung")
    if p.stand_uebersteuert:
        return Vorpruefung(name, False, False, "Bewusstes Zurückgehen, übersteuert")
    return Vorpruefung(name, False, True, "Auf der Umgebung liegt ein neuerer Stand")


def vorpruefungen(
    aufgabe: DeployAufgabe,
    umgebung: DeployUmgebung,
    laeufe: list[DeployLauf],
    projektdaten: Projektdaten,
) -> list[Vorpruefung]:
    """Alle Vorprüfungen für diese Umgebung in der Reihenfolge V1…V10 (V7 nur für `live`).

    `laeufe` sind die Läufe der Aufgabe und die laufenden Deploy-Läufe der Umgebung, ohne den
    Lauf, der gerade gestartet wird."""
    if umgebung.art not in ("int", "live"):
        raise ValueError(f"Deploy gibt es nur für int und live, nicht für {umgebung.art!r}")
    p = projektdaten
    ergebnis = [
        _v1(aufgabe, p),
        _v2(aufgabe, laeufe),
        _v3(p),
        _v4(p),
        _v5(umgebung, laeufe, p),
        _v6(umgebung, p),
    ]
    if umgebung.art == "live":
        ergebnis.append(_v7(laeufe, aufgabe, p))
    ergebnis += [_v8(p), _v9(aufgabe), _v10(umgebung, p)]
    return ergebnis


def gesperrt(pruefungen: list[Vorpruefung]) -> bool:
    """Ist mindestens eine sperrende Vorprüfung nicht bestanden?"""
    return any(x.sperrend and not x.bestanden for x in pruefungen)


# 10 §2: `commit` muss die volle Kennung sein, sonst wird nichts ausgeführt.
_VOLLER_COMMIT = re.compile(r"[0-9a-f]{40}")
DEPLOY_SKRIPT = ".schwabencode/deploy.sh"
SMOKE_SKRIPT = ".schwabencode/smoke.sh"
SMOKE_ZEITLIMIT_S = 300
_SKRIPT_AUFRUF = 'cd "$1" && shift && exec env SC_AUFGABE="$1" SC_PROJEKT="$2" bash -s -- "$3" "$4"'


def skript_zeile(
    verzeichnis: str, issue_nr: int, kurz: str, umgebung: str, commit: str, zeitlimit_s: int
) -> str:
    """Die ferne Zeile aus 10 §2, jeder Teil einzeln maskiert; das Skript kommt über stdin.

    Ein `commit`, der nicht die volle Kennung ist, eine Umgebung außer `int` und `live`, ein
    relatives Verzeichnis oder ein Zeitlimit unter einer Sekunde: `ValueError`, es entsteht keine
    Zeile und damit kein SSH-Aufruf."""
    if _VOLLER_COMMIT.fullmatch(commit) is None:
        raise ValueError(f"Kein voller Commit: {commit!r}")
    if umgebung not in ("int", "live"):
        raise ValueError(f"Deploy gibt es nur für int und live, nicht für {umgebung!r}")
    if not verzeichnis.startswith("/"):
        raise ValueError("Das Arbeitsverzeichnis muss absolut sein")
    if zeitlimit_s < 1:
        raise ValueError("Zeitlimit muss mindestens 1 Sekunde sein")
    teile = [
        "timeout",
        "--signal=TERM",
        "--kill-after=30",
        str(zeitlimit_s),
        "sh",
        "-c",
        _SKRIPT_AUFRUF,
        "sh",
        verzeichnis,
        str(int(issue_nr)),
        kurz,
        umgebung,
        commit,
    ]
    return " ".join(shlex.quote(t) for t in teile)


def _git_ja(frage: Callable[[], bool]) -> bool:
    """Was git nicht beantworten kann (unbekannter Commit, ungültiger Name), gilt als „nein“:
    die Vorprüfung scheitert, statt ungeprüft durchzulassen (A442)."""
    try:
        return frage()
    except (git.GitFehler, ValueError):
        return False


def tatsachen_ermitteln(
    aufgabe: DeployAufgabe,
    umgebung: DeployUmgebung,
    daten: Projektdaten,
    *,
    zugang: git.GitZugang,
    ssh_testen: Callable[[], Befehlsergebnis],
) -> Projektdaten:
    """Ergänzt die Tatsachen, die nur Git und SSH kennen (10 §3 V1, V3, V4, V10; A291).

    Rechnet am Spiegel in seinem jetzigen Stand; ihn vorher zu aktualisieren (10 §4 Schritt 2),
    ist Sache des Aufrufers, ebenso das Festhalten eines neuen SSH-Tests an der Umgebung.
    `ssh_testen` ist „Verbindung testen“ der Umgebung, im Betrieb `lambda: ssh.testen(sitzung)`.
    Läuft außerhalb der Transaktion eines Ereignisses (A431). Alle anderen Felder bleiben.
    """
    merge = aufgabe.merge_commit
    gueltig = _VOLLER_COMMIT.fullmatch(merge) is not None
    kopf = f"refs/remotes/origin/{zugang.hauptzweig}"
    im_hauptzweig = gueltig and _git_ja(lambda: git.ist_vorfahre(zugang, merge, kopf))
    skript = gueltig and _git_ja(lambda: git.ist_datei(zugang, merge, DEPLOY_SKRIPT))
    stand = umgebung.stand_commit
    vorfahre = not stand or (gueltig and _git_ja(lambda: git.ist_vorfahre(zugang, stand, merge)))
    ok, zeit = daten.ssh_test_ok, daten.ssh_test_zeit
    frisch = zeit is not None and daten.jetzt - zeit < SSH_TEST_GUELTIG
    if not (ok and frisch):  # V4: sonst wird er jetzt ausgeführt
        try:
            ok = ssh_testen().exit_code == 0
        except (SshFehler, OSError):
            ok = False
        zeit = daten.jetzt
    return replace(
        daten,
        merge_im_hauptzweig=im_hauptzweig,
        deploy_sh_vorhanden=skript,
        stand_ist_vorfahre=vorfahre,
        ssh_test_ok=ok,
        ssh_test_zeit=zeit,
    )
