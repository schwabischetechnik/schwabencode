# SPDX-License-Identifier: EUPL-1.2
"""Auswertung eines Messlaufs (docs/spec/11-messung-m0.md Abschnitt 6).

Zuordnung und Kennzahlen sind rein. `einlesen` liest die Laufordner, die `messen` geschrieben hat.
"""

import json
import math
import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOLERANZ_ZEILEN = 5
_STELLE = re.compile(r"^(?P<datei>.+?):(?P<zeile>\d+)")


@dataclass(frozen=True)
class Zuordnung:
    """`getroffen`: Indizes der getroffenen erwarteten Befunde. `fehlalarm`: Indizes der
    gemeldeten Befunde, die keinen erwarteten treffen."""

    getroffen: tuple[int, ...]
    fehlalarm: tuple[int, ...]

    @property
    def fehlalarme(self) -> int:
        return len(self.fehlalarm)


def _text(wert: Any) -> str:
    return wert if isinstance(wert, str) else ""


def _trifft(erwartet: Mapping[str, Any], gemeldet: Mapping[str, Any], plan: bool) -> bool:
    stichwort = _text(erwartet.get("stichwort")).lower()
    texte = " ".join(_text(gemeldet.get(k)) for k in ("titel", "stelle", "folge")).lower()
    if plan:
        return (
            gemeldet.get("datei") == erwartet.get("abschnitt")
            and bool(stichwort)
            and stichwort in texte
        )
    if gemeldet.get("datei") != erwartet.get("datei"):
        return False
    zeile = gemeldet.get("zeile")
    if isinstance(zeile, int) and not isinstance(zeile, bool):
        von = int(erwartet["zeile_von"]) - TOLERANZ_ZEILEN
        bis = int(erwartet["zeile_bis"]) + TOLERANZ_ZEILEN
        return von <= zeile <= bis
    return bool(stichwort) and stichwort in texte


def zuordnen(
    erwartet: Sequence[Mapping[str, Any]],
    gemeldet: Sequence[Mapping[str, Any]],
    *,
    plan: bool = False,
) -> Zuordnung:
    """Ordnet gemeldete Befunde den erwarteten zu (11 §6).

    Jeder erwartete Befund wird höchstens einmal getroffen. Gezählt wird die größte mögliche
    Paarung, damit das Ergebnis nicht von der Reihenfolge der Meldungen abhängt. Eine Meldung,
    die einen erwarteten Befund trifft, aber in der Paarung keinen Platz hat, ist eine weitere
    Meldung zur selben Stelle: weder Treffer noch Fehlalarm."""
    kanten = [[i for i, e in enumerate(erwartet) if _trifft(e, g, plan)] for g in gemeldet]
    partner: dict[int, int] = {}  # erwarteter Index -> gemeldeter Index

    def erweitern(g: int, besucht: set[int]) -> bool:
        for e in kanten[g]:
            if e in besucht:
                continue
            besucht.add(e)
            if e not in partner or erweitern(partner[e], besucht):
                partner[e] = g
                return True
        return False

    for g in range(len(gemeldet)):
        erweitern(g, set())
    fehlalarm = tuple(g for g, k in enumerate(kanten) if not k)
    return Zuordnung(tuple(sorted(partner)), fehlalarm)


@dataclass(frozen=True)
class Ursachenwertung:
    treffer: bool
    unter_drei: bool
    absicht: bool


def _im_bereich(erwartet: Mapping[str, Any], datei: Any, zeile: Any) -> bool:
    if datei != erwartet.get("datei") or not isinstance(zeile, int):
        return False
    von = int(erwartet["zeile_von"]) - TOLERANZ_ZEILEN
    return von <= zeile <= int(erwartet["zeile_bis"]) + TOLERANZ_ZEILEN


def _stelle(text: Any) -> tuple[str, int] | None:
    treffer = _STELLE.match(_text(text).strip())
    return (treffer["datei"], int(treffer["zeile"])) if treffer else None


def ursache_bewerten(erwartet: Mapping[str, Any], ausgabe: Mapping[str, Any]) -> Ursachenwertung:
    """`f-ursache` (11 §6): Treffer über `wo` oder die Stelle des Kandidaten mit Rang 1."""
    roh = ausgabe.get("wo")
    wo: dict[str, Any] = roh if isinstance(roh, dict) else {}
    kandidaten = sorted(
        (k for k in ausgabe.get("kandidaten") or [] if isinstance(k, dict)),
        key=lambda k: k.get("rang", 0),
    )
    stellen = [_stelle(k.get("stelle")) for k in kandidaten[:3]]
    im = [s is not None and _im_bereich(erwartet, *s) for s in stellen]
    treffer = _im_bereich(erwartet, wo.get("datei"), wo.get("zeile")) or bool(im[:1] and im[0])
    return Ursachenwertung(treffer, any(im), ausgabe.get("absicht") == erwartet.get("absicht"))


@dataclass(frozen=True)
class Laufwert:
    """Ein ausgewerteter Lauf eines Falls."""

    fall_id: str
    pruefart: str
    kategorie: str
    schwierigkeit: str
    teil: str
    lauf: int
    erwartet: int
    getroffen: tuple[int, ...]
    gemeldet: int
    fehlalarme: int
    widerlegt: int
    gescheitert: bool
    reparaturen: int
    gekuerzt: bool
    dauer_ms: int
    token_eingabe: int
    token_ausgabe: int
    unter_drei: bool | None = None
    absicht: bool | None = None

    @property
    def sauber(self) -> bool:
        return self.kategorie == "sauber"


def _quote(zaehler: float, nenner: float) -> float | None:
    return zaehler / nenner if nenner else None


def _trefferquote(laeufe: Sequence[Laufwert]) -> float | None:
    return _quote(sum(len(x.getroffen) for x in laeufe), sum(x.erwartet for x in laeufe))


def _je(laeufe: Sequence[Laufwert], schluessel: Callable[[Laufwert], str]) -> dict[str, float]:
    gruppen: dict[str, list[Laufwert]] = defaultdict(list)
    for x in laeufe:
        if x.erwartet:
            gruppen[schluessel(x)].append(x)
    return {k: q for k, v in sorted(gruppen.items()) if (q := _trefferquote(v)) is not None}


def _streuung(laeufe: Sequence[Laufwert]) -> dict[str, float | None]:
    """Je erwartetem Befund eines Falls: in allen, manchen oder keinem Lauf getroffen."""
    je_fall: dict[str, list[Laufwert]] = defaultdict(list)
    for x in laeufe:
        je_fall[x.fall_id].append(x)
    stufen = {"immer": 0, "manchmal": 0, "nie": 0}
    for liste in je_fall.values():
        for befund in range(max(x.erwartet for x in liste)):
            n = sum(befund in x.getroffen for x in liste)
            stufen["immer" if n == len(liste) else "nie" if n == 0 else "manchmal"] += 1
    gesamt = sum(stufen.values())
    return {k: _quote(v, gesamt) for k, v in stufen.items()}


def _p90(werte: Sequence[float]) -> float | None:
    if not werte:
        return None
    geordnet = sorted(werte)
    return geordnet[math.ceil(0.9 * len(geordnet)) - 1]


def _median(werte: Sequence[float]) -> float | None:
    return float(statistics.median(werte)) if werte else None


def kennzahlen(laeufe: Sequence[Laufwert]) -> dict[str, Any]:
    """Kennzahlen je Modell und Prüfart (11 §6, Tabelle). Leere Nenner ergeben `None`."""
    n = len(laeufe)
    mit_fehler = [x for x in laeufe if not x.sauber]
    sauber = [x for x in laeufe if x.sauber]
    sekunden = [x.dauer_ms / 1000 for x in laeufe]
    fehlalarme = sum(x.fehlalarme for x in laeufe)
    ursache = [x for x in laeufe if x.unter_drei is not None]
    return {
        "faelle": len({x.fall_id for x in laeufe}),
        "laeufe": n,
        "trefferquote": _trefferquote(laeufe),
        "trefferquote_kategorie": _je(laeufe, lambda x: x.kategorie),
        "trefferquote_schwierigkeit": _je(laeufe, lambda x: x.schwierigkeit),
        "fehlalarme_je_fall": _quote(fehlalarme, n),
        "fehlalarme_je_fall_fehler": _quote(sum(x.fehlalarme for x in mit_fehler), len(mit_fehler)),
        "fehlalarme_je_fall_sauber": _quote(sum(x.fehlalarme for x in sauber), len(sauber)),
        "sauber_ohne_meldung": _quote(
            sum(1 for x in sauber if not x.gescheitert and x.gemeldet == 0), len(sauber)
        ),
        "streuung": _streuung(laeufe),
        "reparatur_quote": _quote(sum(1 for x in laeufe if x.reparaturen > 0), n),
        "gescheitert_quote": _quote(sum(1 for x in laeufe if x.gescheitert), n),
        "kuerzung": _quote(sum(1 for x in laeufe if x.gekuerzt), n),
        "dauer_median_s": _median(sekunden),
        "dauer_p90_s": _p90(sekunden),
        "token_eingabe_median": _median([x.token_eingabe for x in laeufe]),
        "token_ausgabe_median": _median([x.token_ausgabe for x in laeufe]),
        "token_je_s": _quote(sum(x.token_ausgabe for x in laeufe), sum(sekunden)),
        "belegpruefung_wirkung": _quote(sum(x.widerlegt for x in laeufe), fehlalarme),
        "ursache_unter_drei": _quote(sum(1 for x in ursache if x.unter_drei), len(ursache)),
        "ursache_absicht": _quote(sum(1 for x in ursache if x.absicht), len(ursache)),
    }


# ----------------------------------------------------------------------------- Laufordner lesen


def laufwert(mess: Mapping[str, Any], ausgabe: Mapping[str, Any] | None) -> Laufwert:
    """Bewertet einen Lauf aus `mess.json` (mit Fallkopf und Erwartung) und `ausgabe.json`."""
    fall = mess["fall"]
    pruefart = str(fall["pruefart"])
    erwartet = mess["erwartet"]
    gescheitert = bool(mess.get("gescheitert")) or ausgabe is None
    belege = list(mess.get("belegpruefung") or [])
    unter_drei: bool | None = None
    absicht: bool | None = None
    getroffen: tuple[int, ...] = ()
    fehlalarm: tuple[int, ...] = ()
    gemeldet = 0
    if pruefart == "f-ursache":
        anzahl = 1
        if not gescheitert and ausgabe is not None:
            w = ursache_bewerten(erwartet["ursache"], ausgabe)
            getroffen, unter_drei, absicht = ((0,) if w.treffer else ()), w.unter_drei, w.absicht
        else:
            unter_drei, absicht = False, False
    else:
        liste = list(erwartet.get("befunde") or [])
        anzahl = len(liste)
        if not gescheitert and ausgabe is not None:
            befunde = [b for b in ausgabe.get("befunde") or [] if isinstance(b, dict)]
            gemeldet = len(befunde)
            z = zuordnen(liste, befunde, plan=pruefart == "plan-review")
            getroffen, fehlalarm = z.getroffen, z.fehlalarm
    widerlegt = sum(1 for i in fehlalarm if i < len(belege) and belege[i] == "trifft_nicht_zu")
    return Laufwert(
        fall_id=str(fall["id"]),
        pruefart=pruefart,
        kategorie=str(fall["kategorie"]),
        schwierigkeit=str(fall["schwierigkeit"]),
        teil=str(fall["teil"]),
        lauf=int(mess["lauf"]),
        erwartet=anzahl,
        getroffen=getroffen,
        gemeldet=gemeldet,
        fehlalarme=len(fehlalarm),
        widerlegt=widerlegt,
        gescheitert=gescheitert,
        reparaturen=int(mess.get("reparaturversuche", 0)),
        gekuerzt=bool(mess.get("gekuerzt")),
        dauer_ms=int(mess.get("dauer_ms", 0)),
        token_eingabe=int(mess.get("token_eingabe", 0)),
        token_ausgabe=int(mess.get("token_ausgabe", 0)),
        unter_drei=unter_drei,
        absicht=absicht,
    )


def _json(pfad: Path) -> Any:
    return json.loads(pfad.read_text(encoding="utf-8"))


def einlesen(ausgabe: Path) -> dict[str, list[Laufwert]]:
    """Alle Läufe unter `<ausgabe>/<modell>/<pruefart>/<fall>/lauf-<n>/`, je Modell."""
    ergebnis: dict[str, list[Laufwert]] = {}
    for modell in sorted(p for p in ausgabe.iterdir() if p.is_dir()):
        werte = []
        for mess_datei in sorted(modell.glob("*/*/lauf-*/mess.json")):
            ausgabe_datei = mess_datei.with_name("ausgabe.json")
            werte.append(
                laufwert(
                    _json(mess_datei), _json(ausgabe_datei) if ausgabe_datei.is_file() else None
                )
            )
        if werte:
            ergebnis[modell.name] = werte
    return ergebnis


def kopf_lesen(ausgabe: Path, modell: str) -> dict[str, dict[str, Any]]:
    """Die Köpfe der Messläufe eines Modells je Teil (`messung-<teil>.json`)."""
    return {
        p.stem.removeprefix("messung-"): _json(p)
        for p in sorted((ausgabe / modell).glob("messung-*.json"))
    }
