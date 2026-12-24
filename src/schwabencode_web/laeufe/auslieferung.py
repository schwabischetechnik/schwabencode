# SPDX-License-Identifier: EUPL-1.2
"""Schritte 13 bis 15 als Programmläufe (10 §1, §2, §4, §5).

- `pull_request`: R3 erneut, Zweig hochladen, den PR der Aufgabe weiterverwenden oder anlegen.
  Der Merge bleibt beim Menschen in Forgejo; die Anwendung mergt nie.
- `deploy`: die Vorprüfungen erneut (der Stand kann sich seit dem Klick geändert haben), dann
  `deploy.sh` und `smoke.sh` aus dem Spiegel im Stand von `merge_commit` per SSH über stdin.
  Je ausgeführtem Skript ein `Deployprotokoll` mit geschwärzter Ausgabe.
- `tatsachen`: was Git und SSH für die Vorprüfungen beantworten, außerhalb jeder Transaktion
  (A431); die Seite (09 §4 „Deploy“) und der Lauf benutzen dieselbe Stelle.

Live (10 §5): Ein Lauf `deploy-live` entsteht nur aus `deploy_ausloesen` eines Menschen mit P+.
Der Lauf prüft vor dem Einspielen erneut mit dem Menschen in `ausgeloest_von` und dessen Rolle von
jetzt; ohne Menschen besteht V6 auf Live nie, und es läuft kein Skript.
"""

import hashlib
from dataclasses import asdict
from pathlib import Path
from typing import Any

from django.conf import settings
from django.urls import reverse

from schwabencode_kern import deploy, forgejo, git, ssh
from schwabencode_kern.befund import BefundSatz, Status
from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.kette import Lauf
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web import rechte
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.laeufe import umsetzung
from schwabencode_web.projekte import verbindungen
from schwabencode_web.projekte.models import Projekt, Umgebung, Verbindung

PROTOKOLL_GRENZE = 200_000  # 02 §3 `Deployprotokoll.ausgabe`
KEIN_SMOKE = "kein Smoke-Test hinterlegt"


def umgebung_von(kennung: str) -> str:
    return "int" if kennung == "deploy-integration" else "live"


# --- Tatsachen (V1, V3, V4, V10) -----------------------------------------------------------------


def _ssh_testen(v: Verbindung) -> Befehlsergebnis:
    """„Verbindung testen“ (07 §3) für V4; das Ergebnis steht danach an der Verbindung."""
    zeilen = verbindungen.ssh_pruefen(v)
    verbindungen.pruefung_speichern(v, zeilen)
    ok = bool(zeilen) and all(z.ok for z in zeilen)
    return Befehlsergebnis(0 if ok else 1, "", 0, False)


def tatsachen(projekt: Projekt, a: KernAufgabe, art: str) -> deploy.Tatsachen:
    """Spiegel abrufen, dann `deploy.tatsachen_ermitteln` am Spiegel und, wenn der letzte Test
    fehlt, gescheitert oder älter als 24 Stunden ist, ein neuer SSH-Test (10 §3 V4)."""
    zugang, _, _ = umsetzung.spiegel_bereit(projekt, a)
    umgebung, daten = DjangoSpeicher(projekt).deploy_fakten(a.id, art)
    u = Umgebung.objects.select_related("ssh").get(projekt=projekt, art=art)
    aufgabe = deploy.DeployAufgabe(a.kopf_commit, a.merge_commit, a.sperrliste)
    voll = deploy.tatsachen_ermitteln(
        aufgabe, umgebung, daten, zugang=zugang, ssh_testen=lambda: _ssh_testen(u.ssh)
    )
    return deploy.als_tatsachen(aufgabe, umgebung, voll)


def akteur_des_laufs(x: m.Schrittlauf, projekt: Projekt) -> Akteur | None:
    """Der auslösende Mensch mit seiner Rolle von jetzt; ohne Menschen `None` (09 §2 Z.63)."""
    nutzer = x.ausgeloest_von
    if nutzer is None or not rechte.ist_aktiv(nutzer):
        return None  # ein deaktiviertes Konto hat keine Rolle, auch kein Instanz-Admin
    return Akteur(rechte.rolle_von(nutzer, projekt), ist_instanz_admin=nutzer.ist_instanz_admin)


# --- Schritt 13: Pull Request --------------------------------------------------------------------


def _letzter_angenommener(laeufe: list[Lauf], kennung: str) -> Lauf | None:
    passend = [
        x
        for x in laeufe
        if x.schritt == kennung
        and x.zustand is LaufZustand.ANGENOMMEN
        and x.art is not LaufArt.UEBERSPRUNGEN
    ]
    return passend[-1] if passend else None


def pr_text(
    a: KernAufgabe, laeufe: list[Lauf], befunde: tuple[BefundSatz, ...], verweis: str
) -> str:
    """Der Text des PR nach der Vorlage in 10 §1. Ohne `Closes` und `Fixes`: das Issue schließt
    die Anwendung selbst am Ende der Kette."""
    plan = a.plan or {}
    zeilen = [f"Bezug: #{a.issue_nr}", "", "## Ziel", str(plan.get("ziel") or ""), ""]
    zeilen.append("## Umsetzung")
    for s in plan.get("schritte") or ():
        lauf = _letzter_angenommener(laeufe, f"umsetzung:{s['nr']}")
        commit = str((lauf.ausgabe or {}).get("commit") or "") if lauf else ""
        zeilen.append(f"- {s['nr']}. {s['ziel']}: {commit[:12] or '–'}")
    for i, s in enumerate(a.nacharbeit or (), start=1):
        lauf = _letzter_angenommener(laeufe, f"umsetzung:n{i}")
        commit = str((lauf.ausgabe or {}).get("commit") or "") if lauf else ""
        zeilen.append(f"- n{i}. {s.get('ziel', '')}: {commit[:12] or '–'}")
    zeilen += ["", "## Prüfungen"]
    pruefung = next(
        (
            x
            for x in reversed(laeufe)
            if x.schritt == "pruefungen"
            and x.zustand is LaufZustand.ANGENOMMEN
            and (x.ausgabe or {}).get("commit") == a.kopf_commit
        ),
        None,
    )
    for p in (pruefung.ausgabe or {}).get("pruefungen", ()) if pruefung else ():
        ergebnis = "bestanden" if p["bestanden"] else "nicht bestanden"
        art = "sperrend" if p["sperrend"] else "nicht sperrend"
        zeilen.append(f"- {p['name']}: {ergebnis}, {art}")
    behoben = [b for b in befunde if b.status is Status.BEHOBEN]
    gewollt = [b for b in befunde if b.status in (Status.GEWOLLT, Status.ANGENOMMEN)]
    vermutet = [b for b in befunde if b.status is Status.VERMUTET]
    zeilen += ["", "## Befunde", f"- belegt und behoben: {len(behoben)}"]
    zeilen.append(f"- gewollt oder angenommen: {len(gewollt)}")
    zeilen += [f"  - {b.befund.titel}: {b.status_grund}" for b in gewollt]
    zeilen.append(f"- vermutet, nicht sperrend: {len(vermutet)}")
    zeilen += [
        f"  - {b.befund.datei or '–'}:{b.befund.zeile or '–'} {b.befund.titel}" for b in vermutet
    ]
    zeilen += ["", "## Sperrliste", ", ".join(a.sperrliste) or "nicht berührt", ""]
    zeilen.append(f"[Verlauf in Schwabencode]({verweis})")
    return "\n".join(zeilen)


def _ist_der_pr(p: Any, projekt: Projekt, a: KernAufgabe, zugang: git.GitZugang) -> bool:
    """Ein offener PR mit dem Arbeitszweig dieses Repos als Kopf und dem Hauptzweig als Basis;
    ein gleichnamiger Zweig eines Forks ist es nicht."""
    kopf, basis = p.get("head") or {}, p.get("base") or {}
    eigen = f"{projekt.repo_besitzer}/{projekt.repo_name}"
    return (
        kopf.get("ref") == a.zweig
        and (kopf.get("repo") or {}).get("full_name") == eigen
        and basis.get("ref") == zugang.hauptzweig
    )


def pull_request(
    dienst: Dienst, projekt: Projekt, a: KernAufgabe, geheim: tuple[str, ...]
) -> dict[str, Any]:
    """10 §1 Punkte 1 bis 4: Ausgabe `{pr_nr, pr_url, kopf_commit}`; der Dienst setzt `pr_nr`."""
    if not dienst.pr_zulaessig(a.id):
        raise ValueError("Kein angenommener Lauf pruefungen für kopf_commit (R3)")
    zugang, f, _ = umsetzung.spiegel_bereit(projekt, a)
    f.git_zugriff(lambda: git.hochladen(zugang, a.zweig), (git.GitAblehnung,))
    repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
    pr: Any = None
    if a.pr_nr is not None:
        pr = f.pr_lesen(repo, a.pr_nr)
    else:
        pr = next((p for p in f.offene_prs(repo) if _ist_der_pr(p, projekt, a, zugang)), None)
    if pr is None:
        sp = DjangoSpeicher(projekt)
        verweis = settings.SC_BASIS_URL.rstrip("/") + reverse(
            "aufgabe", kwargs={"kurz": projekt.kurz, "aufgabe_id": a.id}
        )
        text = pr_text(a, list(sp.laeufe(a.id)), sp.befunde(a.id, a.durchgang), verweis)
        pr = f.pr_anlegen(
            repo,
            schwaerzen(a.titel, bekannt=geheim),
            schwaerzen(text, bekannt=geheim),
            a.zweig,
            zugang.hauptzweig,
        )
    return {
        "pr_nr": int(pr["number"]),
        "pr_url": str(pr.get("html_url") or ""),
        "kopf_commit": a.kopf_commit,
    }


# --- Schritte 14 und 15: Deploy ------------------------------------------------------------------


def _skript_ausfuehren(
    sitzung: ssh.SshSitzung,
    x: m.Schrittlauf,
    projekt: Projekt,
    a: KernAufgabe,
    u: Umgebung,
    skript: m.Skript,
    inhalt: bytes,
    zeitlimit_s: int,
    geheim: tuple[str, ...],
    uhr: Uhr,
) -> int:
    assert a.issue_nr is not None
    zeile = deploy.skript_zeile(
        u.arbeitsverzeichnis, a.issue_nr, projekt.kurz, u.art, a.merge_commit, zeitlimit_s
    )
    beginn = uhr.jetzt()
    ergebnis = ssh.ausfuehren_zeile(sitzung, zeile, inhalt, zeitlimit_s=zeitlimit_s)
    m.Deployprotokoll.objects.create(
        aufgabe_id=a.id,
        lauf=x,
        umgebung=u,
        commit=a.merge_commit,
        skript=skript,
        skript_hash=hashlib.sha256(inhalt).hexdigest(),
        exit_code=ergebnis.exit_code,
        ausgabe=kuerzen_geschwaerzt(ergebnis.ausgabe, PROTOKOLL_GRENZE, bekannt=geheim, mitte=True),
        begonnen_am=beginn,
        beendet_am=uhr.jetzt(),
        ausgeloest_von=x.ausgeloest_von,
    )
    return ergebnis.exit_code


def deploy_lauf(
    dienst: Dienst,
    x: m.Schrittlauf,
    projekt: Projekt,
    a: KernAufgabe,
    uhr: Uhr,
    geheim: tuple[str, ...],
) -> dict[str, Any]:
    """10 §4 Punkte 1 bis 4; die Ausgabe nach `schritte/deploy-*/schema.json`. Annahme,
    `stand_commit` und `smoke_gescheitert` setzt der Dienst aus `bestanden` und den Exit-Codes."""
    art = umgebung_von(x.schritt)
    t = tatsachen(projekt, a, art)
    pruefungen = dienst.deploy_vorpruefen(
        akteur_des_laufs(x, projekt), a.id, t, ohne_lauf=x.pk, uebersteuert=bool(x.grund)
    )
    ausgabe: dict[str, Any] = {
        "umgebung": art,
        "commit": a.merge_commit,
        "vorpruefungen": [asdict(p) for p in pruefungen],
        "deploy_exit": None,
        "smoke_exit": None,
        "bestanden": False,
    }
    if deploy.gesperrt(pruefungen):
        return ausgabe  # Punkt 1: Lauf `fehlgeschlagen`, kein SSH-Aufruf
    zugang = handumsetzung.zugang_fuer(projekt)
    skript = git.datei_lesen(zugang, a.merge_commit, deploy.DEPLOY_SKRIPT)
    smoke = (
        git.datei_lesen(zugang, a.merge_commit, deploy.SMOKE_SKRIPT)
        if git.ist_datei(zugang, a.merge_commit, deploy.SMOKE_SKRIPT)
        else None
    )
    zeitlimit = handumsetzung.projektdatei(projekt, zugang).deploy_zeitlimit_s
    u = Umgebung.objects.select_related("ssh").get(projekt=projekt, art=art)
    verbindung = verbindungen.ssh_verbindung(u.ssh)
    with ssh.sitzung(verbindung, Path(settings.SC_DATENVERZEICHNIS)) as sitzung:
        code = _skript_ausfuehren(
            sitzung, x, projekt, a, u, m.Skript.DEPLOY, skript, zeitlimit, geheim, uhr
        )
        ausgabe["deploy_exit"] = code
        if code == 0 and smoke is not None:
            ausgabe["smoke_exit"] = _skript_ausfuehren(
                sitzung,
                x,
                projekt,
                a,
                u,
                m.Skript.SMOKE,
                smoke,
                deploy.SMOKE_ZEITLIMIT_S,
                geheim,
                uhr,
            )
    if code == 0 and smoke is None:
        jetzt = uhr.jetzt()
        m.Deployprotokoll.objects.create(
            aufgabe_id=a.id,
            lauf=x,
            umgebung=u,
            commit=a.merge_commit,
            skript=m.Skript.SMOKE,
            skript_hash="",
            exit_code=None,
            ausgabe=KEIN_SMOKE,
            begonnen_am=jetzt,
            beendet_am=jetzt,
            ausgeloest_von=x.ausgeloest_von,
        )
    ausgabe["bestanden"] = code == 0 and ausgabe["smoke_exit"] in (0, None)
    return ausgabe
