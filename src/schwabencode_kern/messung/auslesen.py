# SPDX-License-Identifier: EUPL-1.2
"""Echte Fälle aus Sitzungsprotokolle und Belegordnern auslesen (docs/spec/11 Abschnitt 4).

Die Texte werden unverändert kopiert, nur Treffer der Secret-Muster (08 §3) werden geschwärzt.
Jeder Fall trägt `geprueft = false`. Das Messprogramm misst ihn erst, wenn ein Mensch ihn
durchgesehen hat.
"""

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen

# Agent → Schlusszeile seines Ergebnisses (11 §4 Punkt 3)
SCHLUSSZEILE = {
    "cg-plan-reviewer": "PLAN REVIEW:",
    "cg-diff-reviewer": "REVIEW:",
    "cg-diff-leser": "REVIEW:",
    "cg-audit-layer": "LAYER",
}
_KURZ = {"plan-review": "pr", "diff-review": "dr", "audit-logik": "al", "audit-security": "as"}
_BEFUND = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\[?(?P<farbe>🔴|🟡)\]?\s*)?\[(?P<stufe>CONFIRMED|SUSPECTED)\]\s*(?P<rest>.*)$"
)
_STELLE = re.compile(r"(?P<datei>[A-Za-z0-9_./-]+\.[A-Za-z0-9]+):(?P<zeile>\d+)")
_FELD = re.compile(r"^\s+(?P<name>[A-Za-zÄÖÜäöüß]+):\s*(?P<wert>.+)$")
_SAUBER = re.compile(r"\bCLEAN\b|\b0 Befund\(e\)")
_ERGEBNIS = re.compile(r"<result>(.*?)</result>", re.S)
_ID = re.compile(r"\btoolu_[A-Za-z0-9_]+\b")
HINWEIS_PRIVAT = (
    "Die ausgelesenen Fälle können interne Namen enthalten (Projekte, Pfade, Hosts) und müssen "
    "deshalb privat bleiben. Geheimnisse nach den Mustern aus 08 sind geschwärzt; andere "
    "vertrauliche Angaben erkennt das Werkzeug nicht."
)


class AuslesenVerweigert(RuntimeError):
    """`--ziel` liegt in einem git-Arbeitsverzeichnis mit eigenem `korpus/`-Ordner."""


@dataclass
class Auslesebericht:
    je_agent: dict[str, dict[str, int]] = field(default_factory=dict)
    belegdateien: dict[str, int] = field(
        default_factory=lambda: {"gefunden": 0, "mit_befunden": 0, "sauber": 0}
    )
    ersatzregel: list[tuple[str, str]] = field(default_factory=list)  # (Protokoll, Aufruf)
    ohne_verwertbares_ergebnis: list[tuple[str, str]] = field(default_factory=list)
    faelle: list[Path] = field(default_factory=list)

    def zaehlen(self, agent: str, schluessel: str) -> None:
        zeile = self.je_agent.setdefault(
            agent,
            dict.fromkeys(
                ("gefunden", "mit_ergebnis", "mit_befunden", "sauber", "nicht_zuordenbar"), 0
            ),
        )
        zeile[schluessel] += 1


def ziel_pruefen(ziel: Path) -> None:
    """Verweigert ein Ziel innerhalb eines git-Arbeitsverzeichnisses, das selbst `korpus/` hat."""
    for ordner in (ziel.resolve(), *ziel.resolve().parents):
        if (ordner / ".git").exists() and (ordner / "korpus").is_dir():
            raise AuslesenVerweigert(
                f"--ziel {ziel} liegt im Arbeitsverzeichnis {ordner} mit eigenem korpus/: "
                "echte Fälle gehören in einen privaten Ordner außerhalb des Repos"
            )


# ----------------------------------------------------------------------------- Befunde lesen


def _schwere(farbe: str | None) -> str:
    return "kritisch" if farbe == "🔴" else "warnung"


def befunde_lesen(ergebnis: str) -> tuple[list[dict[str, Any]], bool]:
    """Bestätigte Befunde mit Stelle aus einem Ergebnistext; zweiter Wert: Ergebnis ist sauber."""
    befunde: list[dict[str, Any]] = []
    zeilen = ergebnis.splitlines()
    for i, zeile in enumerate(zeilen):
        m = _BEFUND.match(zeile)
        if m is None or m["stufe"] != "CONFIRMED":
            continue
        stelle = _STELLE.search(m["rest"])
        if stelle is None:
            continue
        nach = m["rest"][stelle.end() :].strip(" -—:–")
        felder = {}
        for folge in zeilen[i + 1 :]:
            f = _FELD.match(folge)
            if f is None:
                break
            felder[f["name"].lower()] = f["wert"].strip()
        stichwort = felder.get("titel") or nach or felder.get("folge", "")
        befunde.append(
            {
                "datei": stelle["datei"],
                "zeile_von": int(stelle["zeile"]),
                "zeile_bis": int(stelle["zeile"]),
                "art": "sonstiges",
                "schwere": _schwere(m["farbe"]),
                "stichwort": kuerzen_geschwaerzt(stichwort, 80),
            }
        )
    return befunde, not befunde and _SAUBER.search(ergebnis) is not None


def _hat_schlusszeile(text: str, agent: str) -> bool:
    kopf = SCHLUSSZEILE[agent]
    return any(z.strip().startswith(kopf) for z in text.splitlines())


def _pruefart(agent: str, auftrag: str) -> str | None:
    if agent == "cg-plan-reviewer":
        return "plan-review"
    if agent in ("cg-diff-reviewer", "cg-diff-leser"):
        return "diff-review"
    klein = auftrag.lower()
    if "security" in klein or "sicherheit" in klein:
        return "audit-security"
    if "logik" in klein or "logic" in klein:
        return "audit-logik"
    return None


# ----------------------------------------------------------------------------- Protokolle


def _texte(inhalt: Any) -> Iterator[str]:
    if isinstance(inhalt, str):
        yield inhalt
    elif isinstance(inhalt, list):
        for block in inhalt:
            if isinstance(block, dict) and block.get("type") == "text":
                yield str(block.get("text", ""))


def _bloecke(zeile: dict[str, Any]) -> list[Any]:
    inhalt = (zeile.get("message") or {}).get("content")
    return inhalt if isinstance(inhalt, list) else [inhalt] if isinstance(inhalt, str) else []


@dataclass
class _Aufruf:
    nr: int
    id: str
    agent: str
    auftrag: str
    ergebnis: str | None = None
    zuordnung: str = ""


def _protokoll_lesen(pfad: Path) -> tuple[list[_Aufruf], list[tuple[int, str]]]:
    """Aufrufe der Prüf-Agenten und Benachrichtigungen (Zeilennummer, Ergebnis) einer Datei."""
    aufrufe: list[_Aufruf] = []
    nach_id: dict[str, _Aufruf] = {}
    meldungen: list[tuple[int, str]] = []
    for nr, text in enumerate(pfad.read_text(encoding="utf-8").splitlines()):
        try:
            zeile = json.loads(text)
        except ValueError:
            continue
        if not isinstance(zeile, dict):
            continue
        for block in _bloecke(zeile):
            if isinstance(block, str):
                meldungen += [(nr, t) for t in [block] if "<task-notification>" in t]
                continue
            if not isinstance(block, dict):
                continue
            art = block.get("type")
            roh = block.get("input")
            eingabe: dict[str, Any] = roh if isinstance(roh, dict) else {}
            agent = str(eingabe.get("subagent_type", ""))
            if art == "tool_use" and agent in SCHLUSSZEILE:
                a = _Aufruf(nr, str(block.get("id", "")), agent, "")
                a.auftrag = str(eingabe.get("prompt", ""))
                aufrufe.append(a)
                nach_id[a.id] = a
            elif art == "tool_result" and block.get("tool_use_id") in nach_id:
                a = nach_id[block["tool_use_id"]]
                text = "\n".join(_texte(block.get("content")))
                if _hat_schlusszeile(text, a.agent):
                    a.ergebnis, a.zuordnung = text, "direkt"
            elif art == "text":
                meldungen += [
                    (nr, t) for t in [str(block.get("text", ""))] if "<task-notification>" in t
                ]
    return aufrufe, meldungen


def _zuordnen(aufrufe: list[_Aufruf], meldungen: list[tuple[int, str]]) -> None:
    """Regel (b) aus 11 §4: erst über die genannte `tool_use_id`, dann die Ersatzregel."""
    offen: list[tuple[int, str]] = []
    nach_id = {a.id: a for a in aufrufe}
    for nr, text in meldungen:
        m = _ERGEBNIS.search(text)
        if m is None:
            continue
        ids = [i for i in _ID.findall(text) if i in nach_id]
        a = nach_id[ids[0]] if ids else None
        if a is not None and a.ergebnis is None:
            a.ergebnis, a.zuordnung = m[1].strip(), "benachrichtigung"
        elif not ids:
            offen.append((nr, m[1].strip()))
    for a in aufrufe:
        if a.ergebnis is not None:
            continue
        for k, (nr, text) in enumerate(offen):
            if nr > a.nr and _hat_schlusszeile(text, a.agent):
                a.ergebnis, a.zuordnung = text, "ersatzregel"
                del offen[k]
                break


# ----------------------------------------------------------------------------- Schreiben


def _toml(werte: dict[str, Any]) -> str:
    """TOML aus Zeichenketten und Wahrheitswerten (JSON-Zeichenketten sind gültige TOML-Strings)."""
    zeilen = []
    for k, v in werte.items():
        wert = (
            ("true" if v else "false") if isinstance(v, bool) else json.dumps(v, ensure_ascii=False)
        )
        zeilen.append(f"{k} = {wert}")
    return "\n".join(zeilen) + "\n"


def _fall_schreiben(
    ziel: Path,
    pruefart: str,
    herkunft: str,
    aufruf: str,
    zuordnung: str,
    auftrag: str,
    befunde: list[dict[str, Any]],
) -> Path:
    marke = hashlib.sha256(f"{herkunft}\0{aufruf}".encode()).hexdigest()[:10]
    kennung = f"echt-{_KURZ[pruefart]}-{marke}"
    ordner = ziel / "faelle" / pruefart / kennung
    (ordner / "eingabe").mkdir(parents=True, exist_ok=True)
    kopf = {
        "id": kennung,
        "pruefart": pruefart,
        "projekt": "",
        "kategorie": "sauber" if not befunde else "sonstiges",
        "teil": "abstimmung",
        "quelle": "echt",
        "schwierigkeit": "mittel",
        "beschreibung": schwaerzen(f"Ausgelesen aus {herkunft}"),
        "geprueft": False,
        "herkunft": schwaerzen(herkunft),
        "aufruf": schwaerzen(aufruf),
        "zuordnung": zuordnung,
    }
    (ordner / "fall.toml").write_text(_toml(kopf), encoding="utf-8")
    (ordner / "eingabe" / "auftrag.md").write_text(schwaerzen(auftrag), encoding="utf-8")
    erwartet = {
        "befunde": [
            {k: schwaerzen(v) if isinstance(v, str) else v for k, v in b.items()} for b in befunde
        ]
    }
    (ordner / "erwartet.json").write_text(
        json.dumps(erwartet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return ordner


def _belegdatei(pfad: Path, ziel: Path, bericht: Auslesebericht) -> None:
    text = pfad.read_text(encoding="utf-8")
    bericht.belegdateien["gefunden"] += 1
    if not _hat_schlusszeile(text, "cg-diff-reviewer"):
        bericht.ohne_verwertbares_ergebnis.append((str(pfad), pfad.name))
        return
    kopf, _, rest = text.partition("## Befunde")
    befunde, sauber = befunde_lesen(rest)
    if not befunde and not sauber:
        bericht.ohne_verwertbares_ergebnis.append((str(pfad), pfad.name))
        return
    bericht.belegdateien["mit_befunden" if befunde else "sauber"] += 1
    bericht.faelle.append(
        _fall_schreiben(
            ziel, "diff-review", str(pfad), pfad.name, "belegordner", kopf.strip() + "\n", befunde
        )
    )


def auslesen(quelle: Path, ziel: Path) -> Auslesebericht:
    """Liest `*.jsonl` und `cg-diff-reviewer-review-*.md` unter `quelle` und schreibt Fälle."""
    ziel_pruefen(ziel)
    bericht = Auslesebericht()
    for pfad in sorted(quelle.rglob("*.jsonl")):
        aufrufe, meldungen = _protokoll_lesen(pfad)
        _zuordnen(aufrufe, meldungen)
        for a in aufrufe:
            bericht.zaehlen(a.agent, "gefunden")
            if a.ergebnis is None:
                bericht.zaehlen(a.agent, "nicht_zuordenbar")
                continue
            bericht.zaehlen(a.agent, "mit_ergebnis")
            befunde, sauber = befunde_lesen(a.ergebnis)
            pruefart = _pruefart(a.agent, a.auftrag)
            if pruefart is None or (not befunde and not sauber):
                bericht.ohne_verwertbares_ergebnis.append((str(pfad), a.id))
                continue
            bericht.zaehlen(a.agent, "mit_befunden" if befunde else "sauber")
            if a.zuordnung == "ersatzregel":
                bericht.ersatzregel.append((str(pfad), a.id))
            bericht.faelle.append(
                _fall_schreiben(ziel, pruefart, str(pfad), a.id, a.zuordnung, a.auftrag, befunde)
            )
    for pfad in sorted(quelle.rglob("cg-diff-reviewer-review-*.md")):
        _belegdatei(pfad, ziel, bericht)
    return bericht


def bericht_text(b: Auslesebericht) -> str:
    """Abschlussbericht (11 §4 Punkt 7)."""
    spalten = ("gefunden", "mit_ergebnis", "mit_befunden", "sauber", "nicht_zuordenbar")
    z = [
        "# Auslesen echter Fälle",
        "",
        "| Agent | gefunden | mit Ergebnis | mit Befunden | sauber | nicht zuordenbar |",
        "|---|---|---|---|---|---|",
    ]
    z += [
        f"| `{agent}` | " + " | ".join(str(werte[s]) for s in spalten) + " |"
        for agent, werte in sorted(b.je_agent.items())
    ]
    d = b.belegdateien
    z += [
        "",
        f"Belegordner: {d['gefunden']} Dateien, davon {d['mit_befunden']} mit Befunden, "
        f"{d['sauber']} sauber.",
        f"Geschriebene Fälle: {len(b.faelle)} (alle mit `geprueft = false`).",
        "",
        "Über die Ersatzregel zugeordnet (Regel (b) ist ungeprüft, bitte besonders durchsehen):",
    ]
    z += [f"- {schwaerzen(p)}: {a}" for p, a in b.ersatzregel] or ["- keine"]
    z += ["", "Mit Ergebnis, aber weder bestätigte Befunde noch sauber (kein Fall geschrieben):"]
    z += [f"- {schwaerzen(p)}: {a}" for p, a in b.ohne_verwertbares_ergebnis] or ["- keine"]
    z += ["", HINWEIS_PRIVAT, ""]
    return "\n".join(z)
