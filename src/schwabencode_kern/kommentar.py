# SPDX-License-Identifier: EUPL-1.2
"""Forgejo-Kommentar erzeugen und zurücklesen (docs/spec/04 §5) und Plan als Markdown (05 §8).

Alles hier ist rein.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from schwabencode_kern.kette import OFFEN_LAUF, Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.zustand import (
    Annahme,
    AufgabeZustand,
    Kette,
    Klasse,
    LaufZustand,
    Vorgabe,
    grundkennung,
    schritt,
)

MAX_BLOCK = 40000
MAX_LESBAR = 6000
KUERZUNG = "… gekürzt, vollständig in Schwabencode"
AUSSERHALB = "außerhalb des Planschritts geändert"  # 05 §10 `umsetzung` (Regel 12)
_MARKE = "<!-- schwabencode:v1\n"
_ENDE = "\n-->"
_BLOCK = re.compile(r"<!-- schwabencode:v1\n([^\n]*)\n-->\s*\Z")
_BINDESTRICH_FOLGE = re.compile(r"(?<=-)-|-(?=-)")
_SATZENDE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Block:
    """Der Maschinenblock eines Kommentars."""

    daten: dict[str, Any]


def _serialisieren(daten: dict[str, Any]) -> str:
    roh = json.dumps(daten, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return _BINDESTRICH_FOLGE.sub(r"\\u002d", roh)


def maschinenblock(daten: dict[str, Any]) -> str:
    """HTML-Kommentar mit genau einer Zeile JSON. Eine zu große `ausgabe` wird ausgelassen."""
    text = _serialisieren(daten)
    if len(text) > MAX_BLOCK and "ausgabe" in daten:
        text = _serialisieren({**daten, "ausgabe": {"ausgelassen": True}})
    return f"{_MARKE}{text}{_ENDE}"


def erzeugen(
    *,
    kopf: str,
    daten: dict[str, Any],
    lesbar: str = "",
    ausgefuehrt: str = "",
    erwaehnung: str = "",
    link: str = "",
) -> str:
    """Setzt den Kommentar zusammen: Kopf, Zeile „Ausgeführt von“, lesbarer Teil, Erwähnung,
    Verweis, Maschinenblock. Leere Teile entfallen."""
    teile = [kopf, ausgefuehrt, lesbar, erwaehnung]
    if link:
        teile.append(f"[In Schwabencode ansehen]({link})")
    teile.append(maschinenblock(daten))
    return "\n\n".join(t for t in teile if t)


def lesen(text: str) -> Block | None:
    """Liest den Maschinenblock am Ende des Kommentars, `None` wenn keiner da oder er kaputt ist."""
    treffer = _BLOCK.search(text)
    if treffer is None:
        return None
    try:
        daten = json.loads(treffer.group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(daten, dict):
        return None
    return Block(daten)


# ----------------------------------------------------------------------------- lesbarer Teil


def _kuerzen(text: str) -> str:
    if len(text) <= MAX_LESBAR:
        return text
    return kuerzen_geschwaerzt(text, MAX_LESBAR - len(KUERZUNG) - 1).rstrip() + "\n" + KUERZUNG


def _zusammenfassung(text: str) -> str:
    return " ".join(_SATZENDE.split(text.strip())[:3])


def _befund_zeile(b: Mapping[str, Any], status: str, grund: str = "", von: str = "") -> str:
    ort = ""
    if b.get("datei"):
        ort = f"{b['datei']}:{b['zeile']}: " if b.get("zeile") is not None else f"{b['datei']}: "
    zeilen = [f"- **[{b['schwere']} · {status}]** {ort}{b['titel']}"]
    zeilen.append(f"  - Folge: {b['folge']}")
    zeilen.append(f"  - Vorschlag: {b['vorschlag']}")
    if von:
        zeilen.append(
            f"  - Entschieden von {von}: {grund}" if grund else f"  - Entschieden von {von}"
        )
    return "\n".join(zeilen)


def _code_liste(werte: Sequence[Any]) -> str:
    return ", ".join(f"`{w}`" for w in werte) or "keine"


def _entwurf(ausgabe: Mapping[str, Any]) -> list[str]:
    """chat:entwurf (05 §10.0): Art und Titel, die Beschreibung, dann die Listen."""
    if "titel" not in ausgabe:
        return []
    art = "Epic" if ausgabe.get("art") == "epic" else "Aufgabe"
    unter = [f"**{u['titel']}:** {u['beschreibung']}" for u in ausgabe.get("unteraufgaben", ())]
    return [
        f"**{art}:** {ausgabe['titel']}",
        _zusammenfassung(str(ausgabe.get("beschreibung", ""))),
        "\n".join(_liste("Unteraufgaben", unter)).rstrip(),
        "\n".join(_liste("Offene Punkte", list(ausgabe.get("offene_punkte", ())))).rstrip(),
    ]


def _triage(ausgabe: Mapping[str, Any]) -> list[str]:
    """triage (05 §10.1): Begründung als Zusammenfassung, Klasse und Sperrliste als Liste."""
    if "klasse" not in ausgabe:
        return []
    return [
        _zusammenfassung(str(ausgabe.get("begruendung", ""))),
        f"- Klasse: `{ausgabe['klasse']}`\n"
        f"- Sperrliste: {_code_liste(ausgabe.get('sperrliste', ()))}",
        "\n".join(_liste("Unklarheiten", list(ausgabe.get("unklarheiten", ())))).rstrip(),
    ]


def _erkundung(ausgabe: Mapping[str, Any]) -> list[str]:
    """erkundung (05 §10.2): Urteil, Mechanismus heute, Treffer, Suchumfang und Begriffe."""
    if "urteil" not in ausgabe:
        return []
    treffer = [
        f"- `{t['datei']}:{t['zeile']}` `{t['signatur']}` ({t['passung']})"
        for t in ausgabe.get("treffer", ())
    ]
    heute = ausgabe.get("mechanismus_heute")
    begriffe = ", ".join(str(b) for b in ausgabe.get("begriffe", ()))
    return [
        f"- Urteil: `{ausgabe['urteil']}`",
        f"**Mechanismus heute:** {heute}" if heute else "",
        "\n".join(["**Treffer:**", *treffer]) if treffer else "Treffer: keine",
        f"**Suchumfang:** {ausgabe.get('suchumfang', '')}",
        f"**Suchbegriffe:** {begriffe}" if begriffe else "",
    ]


def _planentwurf(ausgabe: Mapping[str, Any]) -> list[str]:
    """planentwurf (05 §10.3): Die Ausgabe ist der Plan selbst (05 §8)."""
    return [plan_als_markdown(ausgabe).rstrip()] if "ziel" in ausgabe else []


def _pruefungen(ausgabe: Mapping[str, Any]) -> list[str]:
    """pruefungen (08 §11): Ergebnis, je Prüfung eine Zeile, die Sperrliste. Ausgaben und Treffer
    stehen nur in der Ausgabe des Laufs, nicht im Kommentar."""
    if "pruefungen" not in ausgabe:
        return []
    zeilen = [
        f"- `{p['name']}`: {'bestanden' if p['bestanden'] else 'gescheitert'}"
        + (" (sperrend)" if p.get("sperrend") else "")
        for p in ausgabe["pruefungen"]
    ]
    sperr = ", ".join(f"`{k}`" for k in ausgabe.get("sperrliste", ()))
    return [
        f"**Prüfungen:** {'bestanden' if ausgabe.get('bestanden') else 'nicht bestanden'}",
        "\n".join(zeilen),
        f"**Sperrliste:** {sperr}" if sperr else "",
    ]


# 04 §5 Z.116: die Darstellung je Kennung, deren Ausgabe keins der allgemeinen Felder
# `zusammenfassung`, `plan`, `befunde` hat (A724).
def _deploy(ausgabe: Mapping[str, Any]) -> list[str]:
    """deploy-integration und deploy-live (10 §5): Commit, Vorprüfungen, beide Exit-Codes. Wer
    ausgelöst hat, steht im Kopf des Kommentars."""
    if "vorpruefungen" not in ausgabe:
        return []

    def code(k: str) -> str:
        return "–" if ausgabe.get(k) is None else str(ausgabe[k])

    zeilen = [
        f"- `{p['name']}`: {'bestanden' if p['bestanden'] else 'nicht bestanden'}"
        + (" (sperrend)" if p.get("sperrend") else "")
        for p in ausgabe["vorpruefungen"]
    ]
    return [
        f"**Auslieferung auf `{ausgabe.get('umgebung', '')}`:** "
        f"{'bestanden' if ausgabe.get('bestanden') else 'nicht bestanden'}, "
        f"Commit `{ausgabe.get('commit', '')}`, deploy.sh {code('deploy_exit')}, "
        f"smoke.sh {code('smoke_exit')}",
        "\n".join(zeilen),
    ]


def _pull_request(ausgabe: Mapping[str, Any]) -> list[str]:
    """pull-request (10 §1): Nummer, Verweis und geprüfter Kopf; den Merge macht ein Mensch."""
    if "pr_nr" not in ausgabe:
        return []
    url = str(ausgabe.get("pr_url") or "")
    nr = f"[#{ausgabe['pr_nr']}]({url})" if url else f"#{ausgabe['pr_nr']}"
    return [
        f"**Pull Request:** {nr}, Kopf `{ausgabe.get('kopf_commit', '')}`. "
        "Den Merge führt ein Mensch in Forgejo aus."
    ]


_DARSTELLUNG: dict[str, Callable[[Mapping[str, Any]], list[str]]] = {
    "pull-request": _pull_request,
    "deploy-integration": _deploy,
    "deploy-live": _deploy,
    "chat:entwurf": _entwurf,
    "triage": _triage,
    "erkundung": _erkundung,
    "planentwurf": _planentwurf,
    "pruefungen": _pruefungen,
}


def lesbar(
    kennung: str,
    ausgabe: Mapping[str, Any],
    stati: Mapping[int, str] | None = None,
    *,
    gruende: Mapping[int, str] | None = None,
    entschieden_von: Mapping[int, str] | None = None,
    planschritt_dateien: Sequence[str] | None = None,
) -> str:
    """Markdown aus der Ausgabe eines Laufs: Zusammenfassung (höchstens drei Sätze), dann die
    Befunde als Liste. `stati` ordnet dem Index eines Befunds seinen Status zu, sonst `vermutet`;
    `gruende` und `entschieden_von` (`status_grund`, `entschieden_von` der Sätze, vom Aufrufer
    gelesen) ergänzen die Zeile um den Entscheider und seinen Grund. Bei `umsetzung` weist ein
    Absatz die `geaenderte_dateien` aus, die nicht in `planschritt_dateien` stehen (05 §10
    `umsetzung`, Regel 12: erlaubt, aber ausgewiesen, A235; ohne `planschritt_dateien` kein
    Vermerk, A236). Höchstens 6000 Zeichen (04 §5)."""
    absaetze: list[str] = []
    if ausgabe.get("zusammenfassung"):
        absaetze.append(_zusammenfassung(str(ausgabe["zusammenfassung"])))
    darstellung = _DARSTELLUNG.get(kennung)
    if darstellung is not None:
        absaetze += [x for x in darstellung(ausgabe) if x]
    if grundkennung(kennung) == "umsetzung" and planschritt_dateien is not None:
        im_schritt = set(planschritt_dateien)
        aussen = [d for d in ausgabe.get("geaenderte_dateien", ()) if d not in im_schritt]
        if aussen:
            absaetze.append(AUSSERHALB + ": " + ", ".join(f"`{d}`" for d in dict.fromkeys(aussen)))
    if kennung and "plan" in ausgabe and isinstance(ausgabe["plan"], dict):
        absaetze.append(plan_als_markdown(ausgabe["plan"]))
    if "befunde" in ausgabe:
        befunde = ausgabe["befunde"]
        if befunde:
            zeilen = [
                _befund_zeile(
                    b,
                    (stati or {}).get(i, "vermutet"),
                    (gruende or {}).get(i, ""),
                    (entschieden_von or {}).get(i, ""),
                )
                for i, b in enumerate(befunde)
            ]
            absaetze.append("\n".join(zeilen))
        else:
            absaetze.append("Keine Befunde.")
    return _kuerzen("\n\n".join(absaetze))


# ----------------------------------------------------------------------------- Plan


def _beweis(beweis: Mapping[str, Any] | None) -> str:
    if beweis is None:
        return "prüft ein Mensch"
    kommando = " ".join([beweis["befehl"], *beweis["argumente"]])
    return f"`{kommando}`, erwartet {beweis['erwartet']}"


def _liste(titel: str, punkte: list[str]) -> list[str]:
    return [f"**{titel}:**", *[f"- {p}" for p in punkte], ""] if punkte else []


def plan_als_markdown(plan: Mapping[str, Any]) -> str:
    """Lesbare Form des Plans für Forgejo und Eingabepakete (05 §8). Leere Abschnitte entfallen."""
    z: list[str] = [f"**Ziel:** {plan['ziel']}", ""]
    z += _liste("Nicht Teil der Aufgabe", list(plan.get("nicht_teil", [])))
    heute = plan.get("mechanismus_heute")
    if heute:
        stellen = ", ".join(f"`{f['datei']}:{f['zeile']}`" for f in heute["fundstellen"])
        z += [
            f"**Mechanismus heute** ({heute['urteil']}): {heute['beschreibung']}",
            f"Fundstellen: {stellen or 'keine'}. {heute['grund']}",
            "",
        ]
    z += _liste("Behauptungen", [b["text"] for b in plan.get("behauptungen", [])])
    if plan.get("schritte"):
        z.append("**Schritte:**")
        for s in plan["schritte"]:
            dateien = ", ".join(f"`{d}`" for d in s["dateien"])
            z.append(f"{s['nr']}. **[{s['art']}]** {s['ziel']} ({dateien}): {s['aenderung']}")
            z.append(f"   Beweis: {_beweis(s['beweis'])}")
        z.append("")
    if plan.get("akzeptanzkriterien"):
        z.append("**Akzeptanzkriterien:**")
        for k in plan["akzeptanzkriterien"]:
            z.append(f"{k['nr']}. {k['text']} (Beweis: {_beweis(k['beweis'])})")
        z.append("")
    for e in plan.get("offene_entscheidungen", []):
        z.append(f"**Offene Entscheidung {e['nr']}:** {e['frage']} ({e['warum']})")
        z += [f"- {o['titel']}: {o['folge']}" for o in e["optionen"]]
        z += [f"Empfehlung: {e['empfehlung']}. {e['begruendung']}", ""]
    z += _liste("Risiken", list(plan.get("risiken", [])))
    z += _liste("Sperrliste", list(plan.get("sperrliste", [])))
    return "\n".join(z).rstrip() + "\n"


# Schritte, vor denen die Klasse noch nicht feststeht (04 §3: `klasse/...` „nach der Triage“).
_VOR_DER_TRIAGE = frozenset({"chat", "triage"})
_MENSCH_ANNAHME = frozenset({Annahme.MENSCH_EPLUS, Annahme.MENSCH_PPLUS, Annahme.DURCH_MERGE})
# Schritte, in denen die Kette mit `entscheidung_offen` stehen bleibt (kette.py).
_ENTSCHEIDUNG_OFFEN_SCHRITTE = frozenset({"befunde", "pruefungen"})


def soll_etiketten(aufgabe: Aufgabe, laeufe: tuple[Lauf, ...] = ()) -> set[str]:
    """Etiketten, die ein Issue laut 04 §3 aus dem Stand der Aufgabe tragen soll.

    Nur die Etiketten der Tabelle in 04 §3; alle anderen gehören den Menschen. `laeufe` sind die
    Läufe der Aufgabe: Ein Ergebnis im aktuellen Schritt und Durchgang, das ein Mensch annehmen
    muss, lässt die Aufgabe auf einen Menschen warten (Annahme A62).
    """
    etiketten = {"schwabencode", f"kette/{aufgabe.kette.value}"}
    bekannt = aufgabe.schritt.split(":", 1)[0]
    etiketten.add(f"schritt/{bekannt}")
    # 04 §3 kennt nur `klasse/trivial|normal|gross`: ohne gesetzte Klasse gibt es kein Etikett.
    if (
        bekannt not in _VOR_DER_TRIAGE
        and aufgabe.kette == Kette.HAUPT
        and aufgabe.klasse is not Klasse.UNBESTIMMT
    ):
        etiketten.add(f"klasse/{aufgabe.klasse.value}")
    if aufgabe.zustand == AufgabeZustand.PAUSIERT:
        etiketten.add("pausiert")
    if aufgabe.zustand == AufgabeZustand.AKTIV and _wartet_auf_mensch(aufgabe, laeufe):
        etiketten.add("wartet-auf-mensch")
    return etiketten


def _wartet_auf_mensch(aufgabe: Aufgabe, laeufe: tuple[Lauf, ...]) -> bool:
    try:
        katalog = schritt(aufgabe.schritt)
    except KeyError:
        return False
    if katalog.vorgabe == Vorgabe.MENSCH:
        return True
    dieser = [
        lauf
        for lauf in laeufe
        if lauf.schritt.split(":", 1)[0] == katalog.kennung
        and lauf.runde == aktuelle_runde(aufgabe, lauf.schritt)
    ]
    if katalog.kennung in _ENTSCHEIDUNG_OFFEN_SCHRITTE:
        # Alle Läufe sind erledigt, die Kette steht trotzdem: offene Fälle oder Rundengrenze.
        return bool(dieser) and not any(lauf.zustand in OFFEN_LAUF for lauf in dieser)
    if katalog.annahme not in _MENSCH_ANNAHME:
        return False
    return any(lauf.zustand == LaufZustand.ERGEBNIS for lauf in dieser)
