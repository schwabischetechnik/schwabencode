# SPDX-License-Identifier: EUPL-1.2
"""Schritt 9 `pruefungen` als Programmlauf (08 §1, §2, §11; 06 §6).

Der Arbeitsplatz wird aus genau `kopf_commit` aufgebaut. Dort laufen die Projektbefehle
(`pruefbefehle_ausfuehren`), `suche` und `lesen` der Prüfungen gehen ebenfalls dorthin. Diff, alte
und neue Fassungen und Commit-Nachrichten kommen aus dem Spiegel (`basis_commit..kopf_commit`).
Das Ergebnis meldet `lauf_ergebnis`, jeden Fehler `_abschluss` der Brücke (wie bei KI-Läufen).
"""

from schwabencode_kern import git
from schwabencode_kern.dienst import (
    aufgabentext,
    pruefausgabe,
    pruefbefehle_ausfuehren,
    pruefeingabe_aus,
    pruefplan,
)
from schwabencode_kern.pruefungen.lauf import alle_ausfuehren
from schwabencode_kern.pruefungen.sperrliste import diff_tatsachen
from schwabencode_kern.pruefungen.typen import Dateiaenderung
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import LaufArt
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.forgejo.dienste import SystemUhr
from schwabencode_web.laeufe import auslieferung, befundlauf, bruecke, umsetzung
from schwabencode_web.projekte.verbindungen import projektgeheimnisse

DEPLOY = frozenset({"deploy-integration", "deploy-live"})
SCHRITTE = frozenset({"pruefungen", "befunde", "pull-request", *DEPLOY})


def _fassung(zugang: git.GitZugang, commit: str, pfad: str) -> str | None:
    if not git.ist_datei(zugang, commit, pfad):
        return None
    return git.datei_lesen(zugang, commit, pfad).decode("utf-8", errors="replace")


def ausfuehren(lauf_id: int, *, uhr: Uhr | None = None) -> None:
    """Startet einen wartenden Programmlauf (`pruefungen`, `befunde`, `pull-request` und die
    Deploys) und führt ihn aus; jeder andere Lauf: ohne Wirkung (idempotent, 03 §9)."""
    uhr = uhr or SystemUhr()
    x = m.Schrittlauf.objects.select_related("aufgabe__projekt").get(pk=lauf_id)
    if x.art != LaufArt.PROGRAMM or x.schritt not in SCHRITTE:
        return
    projekt = x.aufgabe.projekt
    dienst = dienst_fuer(projekt, mit_arbeitsplatz=x.schritt == "pruefungen")
    if not dienst.lauf_begonnen(x.aufgabe_id, x.pk, uhr.jetzt()):
        return
    x.refresh_from_db()
    with bruecke._abschluss(dienst, x, uhr) as st:
        st.geheim = projektgeheimnisse(projekt)
        a = DjangoSpeicher(projekt).aufgabe_lesen(x.aufgabe_id)
        if x.schritt == "pull-request" or x.schritt in DEPLOY:
            if x.schritt == "pull-request":
                ausgabe = auslieferung.pull_request(dienst, projekt, a, st.geheim)
            else:
                ausgabe = auslieferung.deploy_lauf(dienst, x, projekt, a, uhr, st.geheim)
            st.im_ergebnis = True
            dienst.lauf_ergebnis(
                x.aufgabe_id, x.pk, bruecke._ohne_nul(ausgabe), beendet_am=uhr.jetzt()
            )
            return
        if x.schritt == "befunde":
            ausgabe, roh = befundlauf.auswerten(dienst, x, projekt, a, uhr, st.geheim)
            st.rohausgaben = tuple(bruecke._ohne_nul(roh))
            st.im_ergebnis = True
            dienst.lauf_ergebnis(
                x.aufgabe_id, x.pk, bruecke._ohne_nul(ausgabe), beendet_am=uhr.jetzt()
            )
            return
        basis, kopf = a.basis_commit, a.kopf_commit
        if not (basis and kopf):
            raise ValueError("Prüfungen ohne basis_commit oder kopf_commit")
        zugang, _, datei = umsetzung.spiegel_bereit(projekt, a)
        dateien = tuple(
            Dateiaenderung(pfad, _fassung(zugang, basis, pfad), _fassung(zugang, kopf, pfad))
            for _, pfad in git.geaenderte_dateien(zugang, basis, kopf)
        )
        ort, _ = umsetzung.platz_aufbauen(dienst, x, a, zugang, datei, kopf)
        try:
            definition = dienst.definition(x.schritt)
            zeitlimit = definition.lauf.zeitlimit_s if definition is not None else 600
            ergebnisse = pruefbefehle_ausfuehren(
                ort, datei, lambda: umsetzung.restzeit_s(x, zeitlimit, uhr)
            )
            eingabe = pruefeingabe_aus(
                ort,
                datei,
                plan=pruefplan(a),
                aufgabentext=aufgabentext(a),
                diff=git.diff(zugang, basis, kopf),
                dateien=dateien,
                commit_nachrichten=tuple(git.commit_nachrichten(zugang, basis, kopf)),
                befehlsergebnisse=ergebnisse,
                bekannt=st.geheim,
            )
            bericht = alle_ausfuehren(eingabe)
        finally:
            umsetzung.abbauen(ort, x.pk, st.geheim)
        st.im_ergebnis = True
        dienst.lauf_ergebnis(
            x.aufgabe_id,
            x.pk,
            bruecke._ohne_nul(
                pruefausgabe(
                    kopf,
                    bericht,
                    bekannt=st.geheim,
                    tatsachen=diff_tatsachen([d.pfad for d in dateien], eingabe.diff),
                )
            ),
            beendet_am=uhr.jetzt(),
        )
