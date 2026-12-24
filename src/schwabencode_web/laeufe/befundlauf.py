# SPDX-License-Identifier: EUPL-1.2
"""Schritt 12 `befunde` als Programmlauf (05 §10.12, B6).

Die Sätze der aktuellen Runde hat der Kern beim Annehmen von `audit` und `diff-review` schon
zusammengeführt und frühere Entscheidungen übernommen (`_befunde_speichern`). Hier folgen die
Belegprüfung am Kopf des Arbeitszweigs, die Linsenprüfung über die Definition `befund-linse` (je
Linse eine eigene Anfrage, keine kennt die anderen) und die Abwägung des Programms. Die Linsen
sind keine Schrittläufe; ihre Rohausgaben hängen am Lauf `befunde`.
"""

import json
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from django.conf import settings

from schwabencode_kern import befund, git, paket
from schwabencode_kern.ausfuehrer import Laufergebnis, ScheinEinstellung, ausfuehren
from schwabencode_kern.befund import BefundSatz, Status
from schwabencode_kern.definition import Definition
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import grundkennung
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.laeufe import bruecke, spiegel, umsetzung
from schwabencode_web.laeufe.spiegel import Spiegelstand
from schwabencode_web.projekte.models import Projekt

PROFIL = "pruefer"  # 05 §10.12: KI-Anfragen mit dem Profil `pruefer`
UMFELD_ZEILEN = 10  # Kommentarzeilen um die Stelle für `absichtsbelege`
KEINE_ABSICHT = "keine Absichtsbelege gefunden"
MIN_LINSE_S = 60  # weniger Restzeit des Laufs: keine Linse mehr, der Fall geht an den Menschen


def _befund_text(s: BefundSatz) -> str:
    return json.dumps(befund.als_dict(s.befund), ensure_ascii=False, indent=2)


def _kommentare(stand: Spiegelstand, s: BefundSatz) -> list[str]:
    """Kommentarzeilen in der Nähe der Stelle (Begründungen im Code)."""
    datei, zeile = s.befund.datei, s.befund.zeile
    text = stand.dateizugriff.lies(datei) if datei else None
    if text is None or datei is None:
        return []
    zeilen = text.splitlines()
    mitte = (zeile or 1) - 1
    von, bis = max(0, mitte - UMFELD_ZEILEN), min(len(zeilen), mitte + UMFELD_ZEILEN + 1)
    return [
        f"{datei}:{n + 1}: {zeilen[n].strip()}"
        for n in range(von, bis)
        if zeilen[n].lstrip().startswith(("#", "//", "/*", "*", '"""'))
    ]


def absichtsbelege(stand: Spiegelstand, s: BefundSatz, nachrichten: Sequence[str]) -> str:
    """Die Quelle `absichtsbelege` (05 Z.158, Z.458): Tests, die Namen der Stelle nennen,
    Kommentare um die Stelle und die Betreffzeilen der Commits, die die Datei berühren."""
    namen = (
        paket.namen_aus_diff(f"+++ b/{s.befund.datei}\n+{s.befund.stelle}")
        if s.befund.datei
        else []
    )
    tests = [t for n in namen for t in stand.suchen(n) if "test" in t.datei.casefold()]
    teile = [*paket.treffer_text(tests), *_kommentare(stand, s), *(x.strip() for x in nachrichten)]
    return "\n".join(x for x in teile if x) or KEINE_ABSICHT


def _konsumenten(stand: Spiegelstand, s: BefundSatz) -> str:
    namen = (
        paket.namen_aus_diff(f"+++ b/{s.befund.datei}\n+{s.befund.stelle}")
        if s.befund.datei
        else []
    )
    treffer = paket.treffer_text(t for n in namen for t in stand.suchen(n))
    return "\n".join(treffer) or "keine Treffer"


class _Quelle:
    def __init__(self, roh: dict[str, str | Sequence[str]]) -> None:
        self._roh = roh

    def holen(self) -> dict[str, str | Sequence[str]]:
        return self._roh

    def ergaenzen(self, frage: Any, ausgabe: dict[str, Any]) -> dict[str, str | Sequence[str]]:
        return {}  # Protokoll der Rohdatenquelle; die Linsen haben keine Folgequellen


def _als_text(wert: str | Sequence[str]) -> str:
    return wert if isinstance(wert, str) else "\n".join(wert)


def auswerten(
    dienst: Dienst,
    x: Any,
    projekt: Projekt,
    a: KernAufgabe,
    uhr: Uhr,
    geheim: Sequence[str],
) -> tuple[dict[str, Any], list[str]]:
    """Ausgabe des Laufs `{befunde, belegt, offen}` und die Rohausgaben der Linsen."""
    basis, kopf = a.basis_commit, a.kopf_commit
    if not (basis and kopf):
        raise ValueError("Befunde ohne basis_commit oder kopf_commit")
    zugang, _, _ = umsetzung.spiegel_bereit(projekt, a)
    stand = spiegel.stand_bei(zugang, kopf)
    betreffe: dict[str, list[str]] = {}

    def betreffe_zu(datei: str) -> list[str]:
        if datei not in betreffe:
            betreffe[datei] = git.commit_betreffe(zugang, basis, kopf, datei)
        return betreffe[datei]

    pfade = [p for _, p in git.geaenderte_dateien(zugang, basis, kopf)]

    def g(text: str) -> str:
        return schwaerzen(text.replace("\x00", ""), bekannt=geheim)

    dateien = {
        p: paket.datei_text(p, g(t)) for p in pfade if (t := stand.dateizugriff.lies(p)) is not None
    }
    definition = dienst.definition("befund-linse")
    eigene = dienst.definition("befunde")
    zeitlimit_s = eigene.lauf.zeitlimit_s if eigene is not None else 0
    saetze = [
        s
        for s in DjangoSpeicher(projekt).befunde(a.id, a.durchgang)
        if grundkennung(s.quelle) != "plan-review"
    ]
    eintraege: list[dict[str, Any]] = []
    rohausgaben: list[str] = []
    for s in saetze:
        status, beleg = s.status, s.beleg
        linsen: list[dict[str, Any]] = []
        if s.entschieden_von or status in (Status.GEWOLLT, Status.ANGENOMMEN):
            pass  # die Entscheidung eines Menschen oder einer früheren Runde gilt (A169)
        elif s.befund.pruefung is not None and beleg is None:
            geprueft = befund.belegen(s.befund, stand.dateizugriff, bekannt=geheim)
            status, beleg = geprueft.status, geprueft.beleg
        if not s.entschieden_von and befund.braucht_linsen(status, s):
            if definition is None:
                raise ValueError("Definition befund-linse fehlt")
            # Nur die Datei des Befunds: ein geteiltes Paket gäbe sonst ein Urteil ohne sie.
            roh: dict[str, str | Sequence[str]] = {
                "befund": g(_befund_text(s)),
                "dateien_aus_diff": [dateien[s.befund.datei]] if s.befund.datei in dateien else [],
                "absichtsbelege": g(absichtsbelege(stand, s, betreffe_zu(s.befund.datei or ""))),
                "konsumenten": g(_konsumenten(stand, s)),
            }
            for frage in definition.fragen:
                rest = umsetzung.restzeit_s(x, zeitlimit_s, uhr)
                if rest < MIN_LINSE_S:
                    linsen = []  # ohne Zeit kein Urteil: der Mensch entscheidet (03 Z.91)
                    break
                erg = _linse(definition, frage.kennung, roh, x, projekt, a, uhr, geheim, rest)
                rohausgaben += list(erg.rohausgaben)
                # Die Zitat-Regel prüft gegen die Quellen dieser Linse (05 Z.463).
                text = "\n".join(_als_text(roh[q.quelle]) for q in frage.quellen if q.quelle in roh)
                linsen.append(befund.linse_werten(frage.kennung, erg.ausgabe, text))
            status = (
                befund.abwaegen({ln["linse"]: ln["urteil"] for ln in linsen})
                if len(linsen) == len(definition.fragen)
                else Status.UNENTSCHIEDEN
            )
        eintraege.append(
            {
                "fingerabdruck": s.fingerabdruck,
                "status": str(status),
                "linsen": linsen,
                "beleg": beleg,
            }
        )
    ausgabe = {
        "befunde": eintraege,
        "belegt": sum(1 for e in eintraege if e["status"] == Status.BELEGT),
        "offen": sum(1 for e in eintraege if e["status"] == Status.UNENTSCHIEDEN),
    }
    return ausgabe, rohausgaben


def _linse(
    definition: Definition,
    linse: str,
    roh: dict[str, str | Sequence[str]],
    x: Any,
    projekt: Projekt,
    a: KernAufgabe,
    uhr: Uhr,
    geheim: Sequence[str],
    rest_s: int,
) -> Laufergebnis:
    """Eine Linse, eine Anfrage: die Definition nur mit ihrer Frage (05 Z.455 „getrennt“), mit
    höchstens der Restzeit des Laufs `befunde` (sonst bräche ihn der Wiederanlauf ab)."""
    grenze = replace(definition.lauf, zeitlimit_s=min(definition.lauf.zeitlimit_s, rest_s))
    eine = replace(
        definition,
        fragen=tuple(f for f in definition.fragen if f.kennung == linse),
        lauf=grenze,
    )
    profil, schluessel = bruecke._profil(projekt, PROFIL)
    schein = ScheinEinstellung(
        bruecke._schein_wurzel() / "befund-linse",
        fall=bruecke.schein_fall(a.beschreibung),
        runde=x.runde,
    )
    gateway = bruecke.gateway_fuer(profil, schein, uhr=uhr, schein_erzwingen=settings.SC_SCHEIN_KI)
    return ausfuehren(
        eine,
        profil,
        _Quelle(roh),
        bruecke._Pruefgateway(gateway, x.pk),
        uhr,
        bruecke._Melder(x.pk),
        rahmen=bruecke._rahmen(),
        projektname=projekt.name,
        runde=x.runde,
        programmregeln=bruecke.haken("befund-linse"),
        bekannt=(*geheim, *schluessel),
    )
