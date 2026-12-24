# SPDX-License-Identifier: EUPL-1.2
"""Die Quellen der KI-Prüfkette (B6): `audit:<ebene>` und `diff-review:<n>` (05 §10.10, §10.11).

Alles kommt aus dem Spiegel, Diff `basis_commit..kopf_commit`, Dateien und Suchtreffer am Kopf
des Arbeitszweigs. Nur der
Worker ruft das (`spiegel_bereit` entschlüsselt den Zugang). Die Werkzeugtreffer je Ebene
bildet diese Stelle aus denselben Prüfungen wie Schritt 9. Blind sind die Läufe ohnehin: Der
Paketbau nimmt nur die Quellen der Definition auf und lehnt jede blinde ab (paket.py
`_pruefen_blind`); hier entsteht keine Quelle aus Aufgabentext, Chat, Plan oder Erkundung.
"""

from collections.abc import Mapping, Sequence

from schwabencode_kern import git, paket
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.pruefungen.lauf import alle_ausfuehren
from schwabencode_kern.pruefungen.typen import Dateiaenderung, Pruefeingabe, Treffer
from schwabencode_web.laeufe import platz, spiegel, umsetzung
from schwabencode_web.projekte.models import Projekt


def ist_pruefkette(schritt: str) -> bool:
    return platz.PRUEFKETTE.fullmatch(schritt) is not None


def ebene(schritt: str) -> str | None:
    """Die Ebene eines Audit-Laufs (der Zusatz der Kennung), sonst `None`."""
    kopf, _, zusatz = schritt.partition(":")
    return zusatz if kopf == "audit" else None


def _werkzeug_treffer(
    zugang: git.GitZugang, stand: spiegel.Spiegelstand, basis: str, diff: str, pfade: Sequence[str]
) -> Mapping[str, tuple[Treffer, ...]]:
    """Die Kandidaten je Ebene aus den Prüfungen am Spiegel, ohne Arbeitsplatz und Befehle, wie
    M0 sie bildet (`messung.messen._werkzeug_treffer`, 08 §11). Die Befehle von Schritt 9 tragen
    keine Kandidaten bei."""

    def alt(pfad: str) -> str | None:
        if not git.ist_datei(zugang, basis, pfad):
            return None
        return git.datei_lesen(zugang, basis, pfad).decode("utf-8", errors="replace")

    eingabe = Pruefeingabe(
        plan=(),
        aufgabentext="",
        diff=diff,
        dateien=tuple(Dateiaenderung(p, alt(p), stand.dateizugriff.lies(p)) for p in pfade),
        commit_nachrichten=(),
        befehlsergebnisse={},
        sperrend=(),
        zusatz=(),
        sperrliste_pfade=(),
        suche=stand.suchen,
        lesen=stand.dateizugriff.lies,
    )
    return alle_ausfuehren(eingabe).werkzeug_treffer


def rohdaten(
    projekt: Projekt, a: KernAufgabe, schritt: str, geheim: Sequence[str]
) -> dict[str, str | Sequence[str]]:
    """Die Rohdaten eines Laufs der Prüfkette; jeder Text aus dem Repo geschwärzt."""
    basis, kopf = a.basis_commit, a.kopf_commit
    if not (basis and kopf):
        raise ValueError("Prüfkette ohne basis_commit oder kopf_commit")
    zugang, _, _ = umsetzung.spiegel_bereit(projekt, a)
    stand = spiegel.stand_bei(zugang, kopf)

    def g(text: str) -> str:
        return schwaerzen(text.replace("\x00", ""), bekannt=geheim)

    roh_diff = git.diff(zugang, basis, kopf)
    diff = g(roh_diff)
    pfade = [pfad for _, pfad in git.geaenderte_dateien(zugang, basis, kopf)]
    roh: dict[str, str | Sequence[str]] = {
        "diff": diff,
        "dateien_aus_diff": [
            paket.datei_text(p, g(t))
            for p in pfade
            if (t := stand.dateizugriff.lies(p)) is not None
        ],
        "konsumenten": [
            g(z)
            for z in paket.treffer_text(
                t for n in paket.namen_aus_diff(diff) for t in stand.suchen(n)
            )
        ],
    }
    e = ebene(schritt)
    if e is not None:
        treffer = _werkzeug_treffer(zugang, stand, basis, roh_diff, pfade).get(e, ())
        roh["werkzeug_treffer"] = [g(z) for z in paket.werkzeug_treffer_text(treffer)]
    return roh
