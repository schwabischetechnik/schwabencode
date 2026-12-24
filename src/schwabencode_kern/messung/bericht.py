# SPDX-License-Identifier: EUPL-1.2
"""Bericht und Vergleich der Messung (docs/spec/11-messung-m0.md Abschnitt 6 und 7)."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from schwabencode_kern.messung import empfehlung as e
from schwabencode_kern.messung.auswerten import Laufwert, einlesen, kennzahlen, kopf_lesen
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen

MEISTE_FEHLALARME = 10

_ZEILEN = (
    ("Fälle", "faelle"),
    ("Läufe", "laeufe"),
    ("Trefferquote", "trefferquote"),
    ("Fehlalarme je Fall (alle)", "fehlalarme_je_fall"),
    ("Fehlalarme je Fall (mit Fehler)", "fehlalarme_je_fall_fehler"),
    ("Fehlalarme je Fall (sauber)", "fehlalarme_je_fall_sauber"),
    ("Anteil sauberer Läufe ohne Meldung", "sauber_ohne_meldung"),
    ("Läufe mit Reparatur", "reparatur_quote"),
    ("Gescheiterte Läufe", "gescheitert_quote"),
    ("Kürzung", "kuerzung"),
    ("Dauer Median (s)", "dauer_median_s"),
    ("Dauer 90. Perzentil (s)", "dauer_p90_s"),
    ("Token Eingabe (Median)", "token_eingabe_median"),
    ("Token Ausgabe (Median)", "token_ausgabe_median"),
    ("Token je Sekunde", "token_je_s"),
    ("Wirkung der Belegprüfung", "belegpruefung_wirkung"),
)
_URSACHE_ZEILEN = (
    ("Richtiger Bereich unter den drei Kandidaten", "ursache_unter_drei"),
    ("Absicht richtig", "ursache_absicht"),
)


def zahl(wert: Any) -> str:
    if wert is None:
        return "—"
    if isinstance(wert, int):
        return str(wert)
    return f"{float(wert):.2f}".replace(".", ",")


def _gruppen(laeufe: Sequence[Laufwert]) -> dict[str, dict[str, list[Laufwert]]]:
    """Teil → Prüfart → Läufe."""
    ergebnis: dict[str, dict[str, list[Laufwert]]] = defaultdict(lambda: defaultdict(list))
    for x in laeufe:
        ergebnis[x.teil][x.pruefart].append(x)
    return ergebnis


def _meiste_fehlalarme(laeufe: Sequence[Laufwert]) -> list[dict[str, Any]]:
    summe: dict[tuple[str, str], int] = defaultdict(int)
    for x in laeufe:
        summe[(x.pruefart, x.fall_id)] += x.fehlalarme
    geordnet = sorted(((-n, p, f) for (p, f), n in summe.items() if n > 0))
    return [  # Jeder Eintrag ganz, die Kennung des Falls geschwärzt (A821).
        {"pruefart": p, "fall": schwaerzen(f), "fehlalarme": -n}
        for n, p, f in geordnet[:MEISTE_FEHLALARME]
    ]


def _nie_getroffen(laeufe: Sequence[Laufwert]) -> list[dict[str, str]]:
    je_fall: dict[tuple[str, str], list[Laufwert]] = defaultdict(list)
    for x in laeufe:
        je_fall[(x.pruefart, x.fall_id)].append(x)
    return [
        {"pruefart": p, "fall": f}
        for (p, f), liste in sorted(je_fall.items())
        if any(x.erwartet for x in liste) and not any(x.getroffen for x in liste)
    ]


def _modell(ausgabe: Path, modell: str, laeufe: Sequence[Laufwert]) -> dict[str, Any]:
    teile: dict[str, Any] = {}
    for teil, arten in sorted(_gruppen(laeufe).items()):
        teile[teil] = {}
        for pruefart, liste in sorted(arten.items()):
            k = kennzahlen(liste)
            u = e.urteil_aus(k)
            teile[teil][pruefart] = {**k, "urteil": u, "hinweise": e.hinweise(k, u)}
    abst, zur = teile.get("abstimmung", {}), teile.get("zurueckgehalten", {})
    return {
        "kopf": kopf_lesen(ausgabe, modell),
        "teile": teile,
        "meiste_fehlalarme": _meiste_fehlalarme(laeufe),
        "nie_getroffen": _nie_getroffen(laeufe),
        "ueberangepasst": sorted(
            a
            for a in set(abst) & set(zur)
            if e.ueberangepasst(abst[a]["trefferquote"], zur[a]["trefferquote"])
        ),
    }


def auswerten(ausgabe: Path, jetzt: datetime) -> dict[str, Any]:
    """Die Zahlen des Berichts (`bericht.json`)."""
    modelle = {m: _modell(ausgabe, m, liste) for m, liste in einlesen(ausgabe).items()}
    abstimmung = {m: d["teile"].get("abstimmung", {}) for m, d in modelle.items()}
    bestes = e.bestes_modell(abstimmung)
    profilblock = None
    if bestes is not None:
        kopf = modelle[bestes]["kopf"].get("abstimmung", {})
        profilblock = {
            "modell": kopf.get("modell", bestes),
            "kontextfenster": "laut Angabe des Anbieters eintragen",
            "eingabe_budget": kopf.get("eingabe_budget"),
            "ausgabe_budget": kopf.get("ausgabe_budget"),
        }
    return {
        "erstellt": jetzt.isoformat(timespec="seconds"),
        "modelle": modelle,
        "empfehlung": {
            "pruefer": bestes,
            "nicht_gemessen": list(e.NICHT_GEMESSENE_PROFILE),
            "modellprofil": profilblock,
        },
    }


def _tabelle(kopfzeile: Sequence[str], zeilen: Sequence[Sequence[str]]) -> list[str]:
    return [
        "| " + " | ".join(kopfzeile) + " |",
        "|" + "---|" * len(kopfzeile),
        *("| " + " | ".join(z) + " |" for z in zeilen),
    ]


def _kopf_md(kopf: Mapping[str, Any]) -> list[str]:
    hashes = ", ".join(f"`{k}` {v}" for k, v in sorted((kopf.get("hashes") or {}).items()))
    return [
        f"- Datum der Messung: {kopf.get('beginn', '—')}",
        f"- Modell: {kopf.get('modell', '—')}",
        f"- Anbieter-Adresse: {kopf.get('adresse') or '—'}",
        f"- Schema-Modus: {kopf.get('schema_modus', '—')}",
        f"- Budgets: Eingabe {kopf.get('eingabe_budget')}, Ausgabe {kopf.get('ausgabe_budget')}, "
        f"Zeichen je Token {zahl(kopf.get('zeichen_je_token'))}",
        f"- Schrittdefinitionen: {hashes or '—'}",
        f"- Fälle: {kopf.get('faelle', '—')}, Läufe je Fall: {kopf.get('laeufe', '—')}",
    ]


def markdown(daten: Mapping[str, Any]) -> str:
    """Der Bericht als Markdown (11 §6 „Bericht“)."""
    z = ["# Bericht der Messung M0", "", f"Erstellt: {daten['erstellt']}", ""]
    if not daten["modelle"]:
        z += ["Keine Läufe gefunden.", ""]
    for modell, d in daten["modelle"].items():
        z += [f"## Modell `{modell}`", ""]
        for teil, kopf in d["kopf"].items():
            z += [f"### Kopf, Teil `{teil}`", "", *_kopf_md(kopf), ""]
        for teil, arten in d["teile"].items():
            for pruefart, k in arten.items():
                z += [f"### `{pruefart}` (Teil `{teil}`): Urteil **{k['urteil']}**", ""]
                zeilen = [[name, zahl(k[s])] for name, s in _ZEILEN]
                if pruefart == "f-ursache":
                    zeilen += [[name, zahl(k[s])] for name, s in _URSACHE_ZEILEN]
                for gruppe, werte in (
                    ("Kategorie", k["trefferquote_kategorie"]),
                    ("Schwierigkeit", k["trefferquote_schwierigkeit"]),
                ):
                    zeilen += [[f"Trefferquote {gruppe} `{n}`", zahl(w)] for n, w in werte.items()]
                zeilen += [[f"Streuung „{n}“", zahl(w)] for n, w in k["streuung"].items()]
                z += _tabelle(["Kennzahl", "Wert"], zeilen) + [""]
                z += [f"- Hinweis: {h}" for h in k["hinweise"]] + ([""] if k["hinweise"] else [])
        z += ["### Die zehn Fälle mit den meisten Fehlalarmen", ""]
        meiste = [[x["pruefart"], x["fall"], str(x["fehlalarme"])] for x in d["meiste_fehlalarme"]]
        z += (_tabelle(["Prüfart", "Fall", "Fehlalarme"], meiste) if meiste else ["keine"]) + [""]
        z += ["### Fälle „nie getroffen“", ""]
        nie = [f"- `{x['pruefart']}` {x['fall']}" for x in d["nie_getroffen"]]
        z += (nie or ["keine"]) + [""]
        for pruefart in d["ueberangepasst"]:
            z += [f"- `{pruefart}`: {e.UEBERANGEPASST}", ""]
    emp = daten["empfehlung"]
    z += ["## Empfehlung", ""]
    z += [f"- Profil `pruefer`: {emp['pruefer'] or 'kein gemessenes Modell'}"]
    z += [
        f"- Profile {', '.join(f'`{p}`' for p in emp['nicht_gemessen'])}: in M0 nicht gemessen. "
        "Bis zu einer eigenen Messung dasselbe Modell wie für `pruefer`.",
        "",
    ]
    if emp["modellprofil"]:
        p = emp["modellprofil"]
        z += [
            "Werte für die Seite „Modellprofile“:",
            "",
            "```",
            f"Modellname:      {p['modell']}",
            f"Kontextfenster:  {p['kontextfenster']}",
            f"Eingabebudget:   {p['eingabe_budget']}",
            f"Ausgabebudget:   {p['ausgabe_budget']}",
            "```",
            "",
        ]
    return "\n".join(z)


def vergleichen(ausgabe: Path) -> str:
    """Modelle × Prüfarten für Trefferquote, Fehlalarme je Fall und Dauer (Teil `abstimmung`)."""
    je_modell = {
        m: {a: kennzahlen(liste) for a, liste in _gruppen(laeufe).get("abstimmung", {}).items()}
        for m, laeufe in einlesen(ausgabe).items()
    }
    arten = sorted({a for werte in je_modell.values() for a in werte})
    zeilen = [
        [
            f"`{m}`",
            *(
                " / ".join(
                    zahl(werte[a][s])
                    for s in ("trefferquote", "fehlalarme_je_fall", "dauer_median_s")
                )
                if a in werte
                else "—"
                for a in arten
            ),
        ]
        for m, werte in je_modell.items()
    ]
    return "\n".join(
        [
            "# Vergleich der Modelle",
            "",
            "Je Zelle: Trefferquote / Fehlalarme je Fall / Dauer Median in Sekunden.",
            "",
            *_tabelle(["Modell", *(f"`{a}`" for a in arten)], zeilen),
            "",
        ]
    )
