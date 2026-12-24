# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 8: Sperrlisten-Kategorien aus Aufgabentext und Diff (docs/spec/08 Abschnitt 9)."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase

from schwabencode_kern.pruefungen.abhaengigkeiten import ist_abhaengigkeitsdatei
from schwabencode_kern.pruefungen.ausnahme import ist_ausweg, zusammenfassung
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, Diff, geaenderte_zeilen, lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.migration import SQL, pfad_ist_migration
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

# Reihenfolge der Ausgabe.
KATEGORIEN = (
    "datenbank",
    "berechtigung",
    "zahlung",
    "deploy",
    "abhaengigkeiten",
    "geheimnisse",
    "produktionsdaten",
    "schwabencode",
    "projekt",
    "ausnahme",
)

_STICHWOERTER: dict[str, tuple[str, ...]] = {
    "datenbank": ("migration", "schema", "tabelle", "spalte", "datenbank", "index"),
    "berechtigung": (
        "anmeldung",
        "login",
        "berechtigung",
        "rechte",
        "rolle",
        "passwort",
        "oauth",
        "sitzung",
    ),
    "zahlung": ("zahlung", "rechnung", "bezahl", "abrechnung", "preis"),
    "deploy": ("deploy", "auslieferung", "release", "live stellen", "server"),
    "abhaengigkeiten": (
        "abhängigkeit",
        "abhaengigkeit",
        "paket",
        "bibliothek",
        "update",
        "upgrade",
    ),
    "geheimnisse": ("geheimnis", "schlüssel", "schluessel", "token", "zugangsdaten", "zertifikat"),
    "produktionsdaten": (
        "produktionsdaten",
        "live-daten",
        "echtdaten",
        "kundendaten",
        "backup",
        "löschen von daten",
        "loeschen von daten",
    ),
}

_PFADWOERTER: dict[str, frozenset[str]] = {
    "berechtigung": frozenset(
        {
            "auth",
            "login",
            "permission",
            "policy",
            "policies",
            "rollen",
            "rechte",
            "acl",
            "oauth",
            "session",
        }
    ),
    "zahlung": frozenset(
        {"payment", "zahlung", "billing", "invoice", "rechnung", "checkout", "stripe", "paypal"}
    ),
    "deploy": frozenset({"deploy", "ansible", "terraform", "k8s", "helm"}),
    "geheimnisse": frozenset({"secrets", "credentials", "vault"}),
}
_DEPLOY_PFADE = (".schwabencode/deploy.sh", ".schwabencode/smoke.sh")
_DEPLOY_PRAEFIXE = (".forgejo/", ".gitea/", ".github/workflows/")
_DEPLOY_NAMEN = ("compose*.y*ml", "docker-compose*.y*ml")

_DATENBANKZEILE = (
    re.compile(r"(?i)\b(?:select|insert|update|delete)\b.+\b(?:from|into|set)\b"),
    re.compile(r"->where\("),
    re.compile(r"\.objects\."),
    re.compile(r"\.query\("),
    re.compile(r"\bJOIN\b"),
)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def aus_text(text: str) -> tuple[str, ...]:
    """Kategorien aus Stichwörtern des Aufgabentexts (Triage)."""
    klein = text.lower()
    return tuple(k for k in KATEGORIEN if any(w in klein for w in _STICHWOERTER.get(k, ())))


def _woerter(pfad: str) -> frozenset[str]:
    """Pfadbestandteile als Wörter, auch aus CamelCase; Mehrzahl-s zählt wie Einzahl."""
    teile = re.split(r"[^a-z0-9]+", _CAMEL.sub(" ", pfad).lower())
    return frozenset(_einzahl(t) for t in teile)


def _einzahl(wort: str) -> str:
    return wort.removesuffix("s")


def _hat_pfad(pfad: str, vorgabe: str) -> bool:
    return pfad == vorgabe or pfad.endswith("/" + vorgabe)


def _gruende_pfad(pfad: str, projektmuster: Collection[str]) -> dict[str, str]:
    name = pfad.rsplit("/", 1)[-1]
    woerter = _woerter(pfad)
    gefunden: dict[str, str] = {}
    if pfad_ist_migration(pfad):
        gefunden["datenbank"] = pfad
    for kategorie, schluessel in _PFADWOERTER.items():
        if woerter & {_einzahl(s) for s in schluessel}:
            gefunden[kategorie] = pfad
    if (
        any(_hat_pfad(pfad, p) for p in _DEPLOY_PFADE)
        or name.startswith("Dockerfile")
        or any(fnmatchcase(name, m) for m in _DEPLOY_NAMEN)
        or any(pfad.startswith(p) or "/" + p in pfad for p in _DEPLOY_PRAEFIXE)
    ):
        gefunden["deploy"] = pfad
    if ist_abhaengigkeitsdatei(pfad):
        gefunden["abhaengigkeiten"] = pfad
    if (
        name == ".env"
        or name.startswith(".env.")
        or fnmatchcase(name, "*.pem")
        or fnmatchcase(name, "*.key")
    ):
        gefunden["geheimnisse"] = pfad
    if pfad.startswith(".schwabencode/") or "/.schwabencode/" in pfad:
        gefunden["schwabencode"] = pfad
    if any(fnmatchcase(pfad, m) for m in projektmuster):
        gefunden["projekt"] = pfad
    return gefunden


def gruende(
    dateien: Sequence[str], diff: Diff, projektmuster: Collection[str]
) -> dict[str, list[Treffer]]:
    """Je beruehrter Kategorie die Stellen, die sie ausgelöst haben."""
    ergebnis: dict[str, list[Treffer]] = {}
    for pfad in dict.fromkeys([*dateien, *diff.pfade]):
        for kategorie, grund in _gruende_pfad(pfad, projektmuster).items():
            ergebnis.setdefault(kategorie, []).append(treffer(grund, 0, "Pfad", kategorie))
    for z in diff.zeilen:
        if z.art != "+":
            continue
        if SQL.search(z.text, 0, ZEILENGRENZE):
            ergebnis.setdefault("datenbank", []).append(
                treffer(z.datei, z.nummer, z.text, "datenbank")
            )
        if ist_ausweg(z.text):  # sucht selbst nur bis ZEILENGRENZE
            ergebnis.setdefault("ausnahme", []).append(
                treffer(z.datei, z.nummer, z.text, "ausnahme")
            )
    return ergebnis


def aus_diff(
    dateien: Sequence[str], diff: str, projektmuster: Collection[str] = ()
) -> tuple[str, ...]:
    """Kategorien, die der Diff beruehrt (Schritt 9), in fester Reihenfolge."""
    beruehrt = gruende(dateien, lesen_diff(diff), projektmuster)
    return tuple(k for k in KATEGORIEN if k in beruehrt)


def datenbankbezug(dateien: Sequence[str], diff: str) -> bool:
    """Wahl der Audit-Ebene `db` bei Klasse `normal` (08 Abschnitt 9, letzter Absatz)."""
    gelesen = lesen_diff(diff)
    if "datenbank" in gruende(dateien, gelesen, ()):
        return True
    return any(
        m.search(z.text, 0, ZEILENGRENZE)
        for z in gelesen.zeilen
        if z.art == "+"
        for m in _DATENBANKZEILE
    )


@dataclass(frozen=True)
class DiffTatsachen:
    """Was die Kette aus dem Diff braucht (A441): `db_bezug` für die Audit-Ebene `db` (03 Z.190,
    08 §9) und `diff_zeilen` für `diff-review` bei Klasse `trivial` (03 Z.191)."""

    db_bezug: bool
    diff_zeilen: int


def diff_tatsachen(dateien: Sequence[str], diff: str) -> DiffTatsachen:
    """Rein. Die Brücke (B4) ruft sie mit Pfaden und Diff von Schritt 9 (A284)."""
    return DiffTatsachen(datenbankbezug(dateien, diff), geaenderte_zeilen(diff))


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    """Der Bericht trägt je Kategorie die Treffer; ihre `regel` ist der Kategoriename."""
    gelesen = lesen_diff(eingabe.diff)
    pfade = [a.pfad for a in eingabe.dateien]
    beruehrt = gruende(pfade, gelesen, eingabe.sperrliste_pfade)
    fundstellen = [t for k in KATEGORIEN for t in beruehrt.get(k, [])]
    kategorien = [k for k in KATEGORIEN if k in beruehrt]
    hinweis = "Kategorien: " + ", ".join(kategorien) if kategorien else "keine Kategorie beruehrt"
    return Pruefung(
        "sperrliste",
        "muster",
        False,
        True,
        0,
        zusammenfassung(fundstellen, hinweise=[hinweis]),
        tuple(fundstellen),
    )
