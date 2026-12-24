# SPDX-License-Identifier: EUPL-1.2
"""Schrittdefinitionen laden und prüfen (docs/spec/05 Abschnitt 1, Überschreiben in Abschnitt 9)."""

import hashlib
import json
import re
import tomllib
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from schwabencode_kern import schema as schema_modul
from schwabencode_kern.schema import SchemaFehler
from schwabencode_kern.zustand import SCHRITT_NACH_KENNUNG, Vorgabe

# Tabelle 05 Abschnitt 3. Dazu kommt `antwort:<frage>`.
QUELLENKATALOG: frozenset[str] = frozenset(
    {
        "issue_text",
        "chat",
        "projektbeschreibung",
        "erkundung",
        "plan",
        "planschritt",
        "akzeptanzkriterien",
        "behauptungen_pruefung",
        "entscheidungen",
        "befunde_belegt",
        "zurueckweisung",
        "dateien_aus_plan",
        "diff",
        "dateien_aus_diff",
        "konsumenten",
        "treffer_suche",
        "werkzeug_treffer",
        "pruefergebnisse",
        "befund",
        "absichtsbelege",
        "fehlerbericht",
        "letzte_commits",
        "sammlung",
        "ursache",
        "wege",
        "autor_urteil",
        "laufstatistik",
    }
)

PLATZHALTER = frozenset({"frage", "ebene", "pruefpunkte", "projektname", "runde"})
PROFILE = frozenset({"klein", "pruefer", "schreiber", "chat"})
ARTEN = frozenset({"ki", "mensch", "programm", "uebersprungen"})
EBENEN = ("db", "logik", "effizienz", "redundanz", "security", "slop")
# Ordner, deren Zeile in 03 anders heißt (05 Abschnitt 1, „Von der Laufkennung zum Ordner“).
ORDNER_ZU_SCHRITT = {"chat-nachricht": "chat", "chat-entwurf": "chat"}
BEFUND_LINSE = "befund-linse"
MIT_SCHLEIFE = frozenset({"umsetzung", "chat-nachricht"})

_KI_SCHLUESSEL = ("zerlegung", "ueberlauf", "blind", "modell", "budget", "paket", "frage")
_KOPF_SCHLUESSEL = ("kennung", "version", "titel", "ausfuehrer", "vorgabe_ausfuehrer", "lauf")
_ERLAUBT_OBEN = frozenset(_KI_SCHLUESSEL + _KOPF_SCHLUESSEL + ("schleife",))
_TRENNER = "\n---\n"


class LadeFehler(ValueError):
    """Ein Verstoß beim Laden, mit Datei und Feld (05 Abschnitt 1)."""

    def __init__(self, datei: Path | str, feld: str, text: str) -> None:
        super().__init__(f"{datei}: {feld}: {text}")
        self.datei = str(datei)
        self.feld = feld
        self.text = text


@dataclass(frozen=True)
class Modell:
    profil: str
    temperatur: float


@dataclass(frozen=True)
class Budget:
    eingabe_token: int
    ausgabe_token: int


@dataclass(frozen=True)
class LaufGrenzen:
    zeitlimit_s: int
    wiederholungen: int
    reparaturversuche: int


@dataclass(frozen=True)
class Schleife:
    max_runden: int
    max_beweisversuche: int
    max_gleiche_aufrufe: int


@dataclass(frozen=True)
class PaketQuelle:
    quelle: str
    pflicht: bool = False
    max_token: int | None = None


@dataclass(frozen=True)
class Frage:
    kennung: str
    text: str
    quellen: tuple[PaketQuelle, ...]
    felder: tuple[str, ...]


@dataclass(frozen=True)
class Definition:
    kennung: str
    version: int
    titel: str
    ausfuehrer: frozenset[str]
    vorgabe_ausfuehrer: str
    lauf: LaufGrenzen
    prompt: str
    schema: dict[str, Any]
    hash: str
    quelle: str  # `anwendung` oder `projekt` (02 Z.175, Läufe tragen `definition_quelle`)
    zerlegung: str | None = None
    ueberlauf: str | None = None
    blind: tuple[str, ...] = ()
    modell: Modell | None = None
    budget: Budget | None = None
    paket: tuple[PaketQuelle, ...] = ()
    fragen: tuple[Frage, ...] = ()
    schleife: Schleife | None = None
    ebenen: dict[str, str] = field(default_factory=dict)
    hash_teile: tuple[str, ...] = ()

    def hash_fuer(self, ebene: str | None) -> str:
        """Hash der Definition, bei `audit` je Ebene mit deren Prüfpunkten (05 Abschnitt 1)."""
        if ebene is None:
            return self.hash
        if ebene not in self.ebenen:
            raise KeyError(ebene)
        return _hash((*self.hash_teile, self.ebenen[ebene]))


def _normal(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _hash(teile: tuple[str, ...]) -> str:
    verkettet = _TRENNER.join(_normal(t) for t in teile)
    return "sha256:" + hashlib.sha256(verkettet.encode("utf-8")).hexdigest()


def _lesen(pfad: Path) -> str:
    try:
        return pfad.read_text(encoding="utf-8")
    except OSError as fehler:
        raise LadeFehler(pfad, "", f"Datei nicht lesbar: {fehler.strerror}") from fehler
    except UnicodeDecodeError as fehler:  # ValueError, kein OSError: eine Projektdatei ohne UTF-8
        raise LadeFehler(pfad, "", f"kein UTF-8: {fehler.reason}") from fehler


def _toml(pfad: Path, text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as fehler:
        raise LadeFehler(pfad, "", f"kein gültiges TOML: {fehler}") from fehler


def _ganzzahl(wert: Any, minimum: int) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool) and wert >= minimum


def _tabelle(d: dict[str, Any], name: str, erlaubt: set[str], datei: Path) -> dict[str, Any]:
    tab = d.get(name)
    if not isinstance(tab, dict):
        raise LadeFehler(datei, name, "Tabelle fehlt oder hat den falschen Typ")
    for schluessel in tab:
        if schluessel not in erlaubt:
            raise LadeFehler(datei, f"{name}.{schluessel}", "unbekanntes Feld")
    return tab


def _erwartete_vorgabe(schritt_kennung: str) -> str:
    vorgabe = SCHRITT_NACH_KENNUNG[schritt_kennung].vorgabe
    return vorgabe.value if vorgabe in (Vorgabe.KI, Vorgabe.MENSCH) else "programm"


def _arten_nach_03(ordner: str, datei: Path) -> tuple[frozenset[str], str]:
    """Erlaubte Arten und Vorgabe-Art des Schritts in 03 für diesen Ordner."""
    if ordner == BEFUND_LINSE:
        return frozenset({"ki"}), "ki"
    schritt = ORDNER_ZU_SCHRITT.get(ordner, ordner)
    if schritt not in SCHRITT_NACH_KENNUNG:
        raise LadeFehler(datei, "kennung", f"{ordner!r} hat keine Zeile in 03")
    return (
        frozenset(a.value for a in SCHRITT_NACH_KENNUNG[schritt].ausfuehrer),
        _erwartete_vorgabe(schritt),
    )


def _paketquellen(
    liste: Any,
    feld: str,
    datei: Path,
    blind: tuple[str, ...],
    antworten: set[str],
    *,
    namensform: bool = False,
) -> tuple[PaketQuelle, ...]:
    """Liest eine Quellenliste in der Form von `[[paket]]`. Mit `namensform` (nur bei
    `[[frage]].quellen`) ist ein bloßer Quellenname gleichbedeutend mit `{ quelle = <name> }`;
    Fehler bei der Quelle selbst tragen dann das Feld der Liste (05 §1)."""
    if not isinstance(liste, list):
        raise LadeFehler(datei, feld, "muss eine Liste sein")
    ergebnis = []
    quellfeld = feld if namensform else f"{feld}.quelle"
    for eintrag in liste:
        if namensform and isinstance(eintrag, str):
            eintrag = {"quelle": eintrag}
        if not isinstance(eintrag, dict):
            raise LadeFehler(datei, feld, "jeder Eintrag muss eine Tabelle sein")
        for schluessel in eintrag:
            if schluessel not in ("quelle", "pflicht", "max_token"):
                raise LadeFehler(datei, f"{feld}.{schluessel}", "unbekanntes Feld")
        name = eintrag.get("quelle")
        if not isinstance(name, str):
            raise LadeFehler(datei, f"{feld}.quelle", "Quelle fehlt")
        if name.startswith("antwort:"):
            if name[len("antwort:") :] not in antworten:
                raise LadeFehler(datei, quellfeld, f"{name!r} verweist auf keine frühere Frage")
        elif name not in QUELLENKATALOG:
            raise LadeFehler(datei, quellfeld, f"{name!r} steht nicht im Quellenkatalog")
        if name in blind:
            raise LadeFehler(datei, quellfeld, f"{name!r} steht in `blind`")
        pflicht = eintrag.get("pflicht", False)
        if not isinstance(pflicht, bool):
            raise LadeFehler(datei, f"{feld}.pflicht", "muss wahr oder falsch sein")
        max_token = eintrag.get("max_token")
        if max_token is not None and not _ganzzahl(max_token, 1):
            raise LadeFehler(datei, f"{feld}.max_token", "muss eine positive Ganzzahl sein")
        ergebnis.append(PaketQuelle(name, pflicht, max_token))
    return tuple(ergebnis)


def _fragen(
    roh: Any, datei: Path, blind: tuple[str, ...], schema_felder: set[str]
) -> tuple[Frage, ...]:
    if not isinstance(roh, list):
        raise LadeFehler(datei, "frage", "muss eine Liste von Tabellen sein")
    fragen: list[Frage] = []
    for eintrag in roh:
        if not isinstance(eintrag, dict):
            raise LadeFehler(datei, "frage", "jeder Eintrag muss eine Tabelle sein")
        for schluessel in eintrag:
            if schluessel not in ("kennung", "text", "quellen", "felder"):
                raise LadeFehler(datei, f"frage.{schluessel}", "unbekanntes Feld")
        kennung = eintrag.get("kennung")
        if not isinstance(kennung, str) or not kennung:
            raise LadeFehler(datei, "frage.kennung", "Kennung fehlt")
        if kennung in {f.kennung for f in fragen}:
            raise LadeFehler(datei, "frage.kennung", f"{kennung!r} kommt doppelt vor")
        text = eintrag.get("text")
        if not isinstance(text, str) or not text.strip():
            raise LadeFehler(datei, "frage.text", "Text fehlt")
        quellen = _paketquellen(
            eintrag.get("quellen", []),
            "frage.quellen",
            datei,
            blind,
            {f.kennung for f in fragen},
            namensform=True,
        )
        felder = eintrag.get("felder", [])
        if not isinstance(felder, list) or not all(isinstance(f, str) for f in felder):
            raise LadeFehler(datei, "frage.felder", "muss eine Liste von Namen sein")
        for feld in felder:
            if feld not in schema_felder:
                raise LadeFehler(datei, "frage.felder", f"{feld!r} steht nicht im Schema")
        fragen.append(Frage(kennung, text, quellen, tuple(felder)))
    return tuple(fragen)


def _felder_abdeckung(fragen: tuple[Frage, ...], schema_felder: set[str], datei: Path) -> None:
    """Jedes Wurzelfeld wird von genau einer Frage gefüllt oder von allen (05 Abschnitt 1)."""
    for feld in sorted(schema_felder):
        deckt = sum(1 for f in fragen if not f.felder or feld in f.felder)
        if deckt not in (1, len(fragen)):
            raise LadeFehler(
                datei, "frage.felder", f"{feld!r} wird von {deckt} von {len(fragen)} Fragen gefüllt"
            )


def _schema_laden(ordner: Path, wurzel: Path) -> tuple[dict[str, Any], str]:
    pfad = ordner / "schema.json"
    text = _lesen(pfad)
    try:
        roh = json.loads(text)
    except json.JSONDecodeError as fehler:
        raise LadeFehler(pfad, "schema", f"kein gültiges JSON: {fehler.msg}") from fehler
    gemeinsam: dict[str, Any] = {}
    for datei in sorted((wurzel / "_gemeinsam").glob("*.schema.json")):
        try:
            gemeinsam[datei.name.removesuffix(".schema.json")] = json.loads(_lesen(datei))
        except json.JSONDecodeError as fehler:
            raise LadeFehler(datei, "schema", f"kein gültiges JSON: {fehler.msg}") from fehler
    try:
        aufgeloest = schema_modul.aufloesen(roh, gemeinsam)
    except SchemaFehler as fehler:
        raise LadeFehler(pfad, "schema", str(fehler)) from fehler
    if not isinstance(aufgeloest, dict):
        raise LadeFehler(pfad, "schema", "Wurzel muss ein Objekt sein")
    beanstandet = schema_modul.streng_pruefen(aufgeloest)
    if beanstandet:
        raise LadeFehler(pfad, "schema", "; ".join(beanstandet))
    return aufgeloest, text


def schemaordner(kennung: str) -> str:
    """Ordner der Schrittdefinition, deren Schema die Ausgabe des Laufs `kennung` prüft: die
    Grundkennung, bei `chat` der Unterlauf (`chat:entwurf` → `chat-entwurf`)."""
    grund, _, zusatz = kennung.partition(":")
    return f"{grund}-{zusatz}" if grund == "chat" and zusatz else grund


def ausgabeschemata(wurzel: Path) -> dict[str, dict[str, Any]]:
    """Das aufgelöste Schema jeder Schrittdefinition unter `wurzel`, nach Ordnername. Dieselbe
    Auflösung wie bei `laden` (05 Abschnitt 1), damit Ausführer und Dienst gegen dasselbe prüfen."""
    return {
        ordner.name: _schema_laden(ordner, wurzel)[0]
        for ordner in sorted(wurzel.iterdir())
        if not ordner.name.startswith("_") and (ordner / "schema.json").is_file()
    }


def _prompt_pruefen(text: str, pfad: Path) -> None:
    for treffer in re.finditer(r"\{\{([^{}]*)\}\}", text):
        if treffer.group(1) not in PLATZHALTER:
            raise LadeFehler(pfad, "prompt", f"unbekannter Platzhalter {treffer.group(0)!r}")


def _pruefen(
    d: dict[str, Any],
    ordner_name: str,
    datei: Path,
    schema_felder: set[str],
    *,
    vorgabe_streng: bool,
) -> dict[str, Any]:
    """Prüft die Felder von `schritt.toml` und liefert die geprüften Werte."""
    for schluessel in d:
        if schluessel not in _ERLAUBT_OBEN:
            raise LadeFehler(datei, schluessel, "unbekanntes Feld")
    for pflicht in _KOPF_SCHLUESSEL:
        if pflicht not in d:
            raise LadeFehler(datei, pflicht, "Pflichtfeld fehlt")
    if d["kennung"] != ordner_name:
        raise LadeFehler(datei, "kennung", f"muss dem Ordnernamen {ordner_name!r} entsprechen")
    arten_03, vorgabe_03 = _arten_nach_03(ordner_name, datei)
    if not _ganzzahl(d["version"], 1):
        raise LadeFehler(datei, "version", "muss eine positive Ganzzahl sein")
    if not isinstance(d["titel"], str) or not d["titel"].strip():
        raise LadeFehler(datei, "titel", "Titel fehlt")
    arten = d["ausfuehrer"]
    if not isinstance(arten, list) or not all(a in ARTEN for a in arten):
        raise LadeFehler(datei, "ausfuehrer", "enthält eine unbekannte Art")
    if frozenset(arten) != arten_03:
        raise LadeFehler(datei, "ausfuehrer", f"muss zu 03 passen: {sorted(arten_03)}")
    vorgabe = d["vorgabe_ausfuehrer"]
    if vorgabe_streng and vorgabe != vorgabe_03:
        raise LadeFehler(datei, "vorgabe_ausfuehrer", f"muss zu 03 passen: {vorgabe_03!r}")
    if vorgabe not in arten_03:
        raise LadeFehler(datei, "vorgabe_ausfuehrer", f"03 erlaubt nur {sorted(arten_03)}")

    lauf = _tabelle(d, "lauf", {"zeitlimit_s", "wiederholungen", "reparaturversuche"}, datei)
    for name, minimum in (("zeitlimit_s", 1), ("wiederholungen", 0), ("reparaturversuche", 0)):
        if not _ganzzahl(lauf.get(name), minimum):
            raise LadeFehler(datei, f"lauf.{name}", f"muss eine Ganzzahl ab {minimum} sein")

    if ordner_name in MIT_SCHLEIFE:
        s = _tabelle(
            d, "schleife", {"max_runden", "max_beweisversuche", "max_gleiche_aufrufe"}, datei
        )
        for name in ("max_runden", "max_beweisversuche", "max_gleiche_aufrufe"):
            if not _ganzzahl(s.get(name), 1):
                raise LadeFehler(datei, f"schleife.{name}", "muss eine positive Ganzzahl sein")
    elif "schleife" in d:
        raise LadeFehler(
            datei, "schleife", "nur `umsetzung` und `chat-nachricht` haben eine Schleife"
        )

    if "ki" not in arten:
        for schluessel in _KI_SCHLUESSEL:
            if schluessel in d:
                raise LadeFehler(datei, schluessel, "entfällt bei Schritten ohne KI")
        return d

    if d.get("zerlegung") not in ("keine", "je_frage"):
        raise LadeFehler(datei, "zerlegung", "muss `keine` oder `je_frage` sein")
    if d.get("ueberlauf") not in ("kuerzen", "teilen"):
        raise LadeFehler(datei, "ueberlauf", "muss `kuerzen` oder `teilen` sein")
    blind = d.get("blind")
    if not isinstance(blind, list) or not all(b in QUELLENKATALOG for b in blind):
        raise LadeFehler(datei, "blind", "muss eine Liste von Quellen aus dem Katalog sein")
    modell = _tabelle(d, "modell", {"profil", "temperatur"}, datei)
    if modell.get("profil") not in PROFILE:
        raise LadeFehler(datei, "modell.profil", f"muss eines von {sorted(PROFILE)} sein")
    temperatur = modell.get("temperatur")
    if isinstance(temperatur, bool) or not isinstance(temperatur, int | float):
        raise LadeFehler(datei, "modell.temperatur", "muss eine Zahl sein")
    if "budget" in d:
        budget = _tabelle(d, "budget", {"eingabe_token", "ausgabe_token"}, datei)
        for name in ("eingabe_token", "ausgabe_token"):
            if not _ganzzahl(budget.get(name, 0), 0):
                raise LadeFehler(datei, f"budget.{name}", "muss eine Ganzzahl ab 0 sein")
    fragen_roh = d.get("frage", [])
    antworten = (
        {f.get("kennung") for f in fragen_roh if isinstance(f, dict)}
        if isinstance(fragen_roh, list)
        else set()
    )
    if not d.get("paket"):
        raise LadeFehler(datei, "paket", "ein KI-Schritt braucht mindestens eine Quelle")
    _paketquellen(d["paket"], "paket", datei, tuple(blind), {a for a in antworten if a})
    fragen = _fragen(fragen_roh, datei, tuple(blind), schema_felder) if "frage" in d else ()
    if d["zerlegung"] == "je_frage" and not fragen:
        raise LadeFehler(datei, "frage", "`je_frage` verlangt mindestens eine Frage")
    if fragen:
        _felder_abdeckung(fragen, schema_felder, datei)
    return d


def _ueberschreibung(
    projekt: Path, ordner_name: str, basis: dict[str, Any]
) -> tuple[dict[str, Any], str | None, dict[str, str], str | None]:
    """Liest die Projektüberschreibung (05 Abschnitt 9): TOML-Teil, Prompt, Ebenen, TOML-Text."""
    ziel = projekt / ordner_name
    toml_pfad = ziel / "schritt.toml"
    ueberlagert = dict(basis)
    toml_text: str | None = None
    if toml_pfad.is_file():
        toml_text = _lesen(toml_pfad)
        roh = _toml(toml_pfad, toml_text)
        for schluessel, wert in roh.items():
            if schluessel == "vorgabe_ausfuehrer":
                ueberlagert[schluessel] = wert
            elif schluessel in ("modell", "budget", "lauf", "schleife"):
                if not isinstance(wert, dict):
                    raise LadeFehler(toml_pfad, schluessel, "muss eine Tabelle sein")
                if schluessel not in basis:
                    raise LadeFehler(toml_pfad, schluessel, "dieser Schritt hat die Tabelle nicht")
                erlaubt = set(basis[schluessel])
                if schluessel == "budget":
                    erlaubt |= {"eingabe_token", "ausgabe_token"}
                for name in wert:
                    if name not in erlaubt:
                        raise LadeFehler(toml_pfad, f"{schluessel}.{name}", "nicht überschreibbar")
                ueberlagert[schluessel] = {**basis[schluessel], **wert}
            else:
                raise LadeFehler(toml_pfad, schluessel, "nicht überschreibbar")
    prompt_pfad = ziel / "prompt.md"
    prompt = _lesen(prompt_pfad) if prompt_pfad.is_file() else None
    if prompt is not None:
        _prompt_pruefen(prompt, prompt_pfad)
    ebenen: dict[str, str] = {}
    ebenen_ordner = ziel / "ebenen"
    if ebenen_ordner.is_dir():
        if ordner_name != "audit":
            raise LadeFehler(ebenen_ordner, "ebenen", "nur `audit` hat Ebenen")
        for datei in sorted(ebenen_ordner.glob("*.md")):
            if datei.stem not in EBENEN:
                raise LadeFehler(datei, "ebenen", f"unbekannte Ebene {datei.stem!r}")
            ebenen[datei.stem] = _lesen(datei)
    return ueberlagert, prompt, ebenen, toml_text


def laden(wurzel: Path, kennung: str, projekt: Path | None = None) -> Definition:
    """Lädt `wurzel/<kennung>/` und mischt, falls vorhanden, die Überschreibung des Projekts ein."""
    ordner = wurzel / kennung
    toml_pfad = ordner / "schritt.toml"
    toml_text = _lesen(toml_pfad)
    basis = _toml(toml_pfad, toml_text)
    sch, schema_text = _schema_laden(ordner, wurzel)
    felder = set(sch.get("properties", {}))
    _pruefen(basis, kennung, toml_pfad, felder, vorgabe_streng=True)

    ist_ki = "ki" in basis["ausfuehrer"]
    prompt = ""
    if ist_ki:
        prompt_pfad = ordner / "prompt.md"
        prompt = _lesen(prompt_pfad)
        _prompt_pruefen(prompt, prompt_pfad)

    ebenen: dict[str, str] = {}
    if kennung == "audit":
        for ebene in EBENEN:
            pfad = ordner / "ebenen" / f"{ebene}.md"
            if not pfad.is_file():
                raise LadeFehler(pfad, "ebenen", f"Ebene {ebene!r} fehlt")
            ebenen[ebene] = _lesen(pfad)

    quelle = "anwendung"
    d = basis
    hash_toml = toml_text
    if projekt is not None:
        ueberlagert, neuer_prompt, neue_ebenen, projekt_toml = _ueberschreibung(
            projekt, kennung, basis
        )
        if projekt_toml is not None or neuer_prompt is not None or neue_ebenen:
            quelle = "projekt"
        if projekt_toml is not None:
            d = _pruefen(
                ueberlagert,
                kennung,
                projekt / kennung / "schritt.toml",
                felder,
                vorgabe_streng=False,
            )
            hash_toml = toml_text + _TRENNER + projekt_toml
        if neuer_prompt is not None:
            prompt = neuer_prompt
        ebenen = {**ebenen, **neue_ebenen}

    teile = (hash_toml, prompt, schema_text)
    modell = d.get("modell")
    budget = d.get("budget") or {}
    s = d.get("schleife")
    fragen = _fragen(d["frage"], toml_pfad, tuple(d["blind"]), felder) if d.get("frage") else ()
    return Definition(
        kennung=d["kennung"],
        version=d["version"],
        titel=d["titel"],
        ausfuehrer=frozenset(d["ausfuehrer"]),
        vorgabe_ausfuehrer=d["vorgabe_ausfuehrer"],
        lauf=LaufGrenzen(**d["lauf"]),
        prompt=prompt,
        schema=sch,
        hash=_hash(teile),
        quelle=quelle,
        zerlegung=d.get("zerlegung"),
        ueberlauf=d.get("ueberlauf"),
        blind=tuple(d.get("blind", ())),
        modell=Modell(modell["profil"], float(modell["temperatur"])) if modell else None,
        budget=Budget(budget.get("eingabe_token", 0), budget.get("ausgabe_token", 0))
        if ist_ki
        else None,
        paket=_paketquellen(
            d["paket"], "paket", toml_pfad, tuple(d["blind"]), set(f.kennung for f in fragen)
        )
        if ist_ki
        else (),
        fragen=fragen,
        schleife=Schleife(**s) if s else None,
        ebenen=ebenen,
        hash_teile=teile,
    )


# ---------------------------------------------------------------------------
# Projektdatei `.schwabencode/projekt.toml` (05 §9)
# ---------------------------------------------------------------------------

ARBEITSORTE = frozenset({"sandbox", "dev_ssh"})
PFLICHTBEFEHLE = ("einrichten", "test", "lint")
_BEFEHLSNAME = re.compile(r"[a-z][a-z0-9_]{0,30}")
_PROJEKT_TABELLEN: dict[str, frozenset[str] | None] = {
    "projekt": frozenset({"beschreibung"}),
    "befehle": None,  # freie Namen, geprüft am Muster
    "sandbox": frozenset(
        {"abbild", "netz_beim_einrichten", "speicher_mb", "cpus", "zeitlimit_befehl_s"}
    ),
    "pruefungen": frozenset({"sperrend", "zusatz"}),
    "sperrliste": frozenset({"pfade"}),
    "deploy": frozenset({"zeitlimit_s"}),
}


DEPLOY_ZEITLIMIT_HOECHSTENS = 1800  # `[deploy].zeitlimit_s`, A1685


@dataclass(frozen=True)
class Feldfehler:
    """Ein Verstoß in `projekt.toml`: Feld als `tabelle.feld`, leer bei kaputtem TOML."""

    feld: str
    meldung: str


@dataclass(frozen=True)
class SandboxWerte:
    """`[sandbox]` mit den Vorgaben aus 05 §9; `abbild` leer, wenn nicht angegeben."""

    abbild: str = ""
    netz_beim_einrichten: bool = True
    speicher_mb: int = 4096
    cpus: int = 2
    zeitlimit_befehl_s: int = 900


@dataclass(frozen=True)
class Projektdatei:
    """Die gelesene und geprüfte `projekt.toml` (05 §9)."""

    beschreibung: str
    befehle: dict[str, str]
    sandbox: SandboxWerte
    sperrend: tuple[str, ...]
    zusatz: tuple[str, ...]
    sperrpfade: tuple[str, ...]
    deploy_zeitlimit_s: int


@dataclass(frozen=True)
class Projektlesung:
    """Ergebnis von `projektdatei_lesen`: entweder `projekt` oder mindestens ein Fehler."""

    projekt: Projektdatei | None
    fehler: tuple[Feldfehler, ...]


def _namensliste(wert: Any) -> bool:
    return isinstance(wert, list) and all(isinstance(x, str) for x in wert)


def projektdatei_lesen(
    text: str, arbeitsort: str, erlaubte_befehle: Collection[str] = ()
) -> Projektlesung:
    """Liest `projekt.toml` (Text vom Hauptzweig) und prüft sie nach 05 §9.

    Geprüft werden Pflichtfelder, unbekannte Tabellen und Felder, Typen, die Namen in
    `[befehle]` und dass jeder Name in `[pruefungen]` in `[befehle]` steht und am
    Arbeitsort erlaubt ist. `erlaubte_befehle` ist die Liste der Umgebung `dev`
    (02): leer heißt alle; in der Sandbox gilt sie nicht. Alle Fehler kommen je Feld
    zurück, nie als Ausnahme. Der Kern liest keine Datei: den Text holt der Aufrufer.
    """
    fehler: list[Feldfehler] = []

    def f(feld: str, meldung: str) -> None:
        fehler.append(Feldfehler(feld, meldung))

    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError as ausnahme:
        return Projektlesung(None, (Feldfehler("", f"kein gültiges TOML: {ausnahme}"),))
    if arbeitsort not in ARBEITSORTE:
        f("arbeitsort", f"{arbeitsort!r} ist kein Arbeitsort (sandbox, dev_ssh)")

    tabellen: dict[str, dict[str, Any]] = {}
    for name, wert in d.items():
        if name not in _PROJEKT_TABELLEN:
            f(name, "unbekannte Tabelle")
        elif not isinstance(wert, dict):
            f(name, "muss eine Tabelle sein")
        else:
            erlaubt = _PROJEKT_TABELLEN[name]
            for schluessel in wert:
                if erlaubt is not None and schluessel not in erlaubt:
                    f(f"{name}.{schluessel}", "unbekanntes Feld")
            tabellen[name] = wert
    for pflicht in ("projekt", "befehle"):
        if pflicht not in d:
            f(pflicht, "Pflichttabelle fehlt")

    projekt = tabellen.get("projekt", {})
    beschreibung = projekt.get("beschreibung")
    if "projekt" in tabellen and not (isinstance(beschreibung, str) and beschreibung.strip()):
        f("projekt.beschreibung", "Pflichtfeld fehlt oder ist leer")

    befehle: dict[str, str] = {}
    for name, zeile in tabellen.get("befehle", {}).items():
        if not _BEFEHLSNAME.fullmatch(name):
            f(f"befehle.{name}", "Name passt nicht auf ^[a-z][a-z0-9_]{0,30}$")
        elif not isinstance(zeile, str):
            f(f"befehle.{name}", "muss Text sein")
        else:
            befehle[name] = zeile
    if "befehle" in tabellen:
        for name in PFLICHTBEFEHLE:
            if name not in tabellen["befehle"]:
                f(f"befehle.{name}", "Pflichtfeld fehlt")
        if "test" in befehle and not befehle["test"].strip():
            f("befehle.test", "darf nicht leer sein")

    sb = tabellen.get("sandbox", {})
    vorgabe = SandboxWerte()
    abbild = sb.get("abbild", "")
    if not isinstance(abbild, str):
        f("sandbox.abbild", "muss Text sein")
    elif arbeitsort == "sandbox" and not abbild.strip():
        f("sandbox.abbild", "Pflicht bei Arbeitsort sandbox")
    elif abbild and (
        abbild.startswith("-") or any(z.isspace() or not z.isprintable() for z in abbild)
    ):
        # A280: geht als Argument an `<laufzeit> run`; ein führendes `-` wäre eine Option.
        f(
            "sandbox.abbild",
            "darf nicht mit - beginnen und keinen Leerraum oder Steuerzeichen enthalten",
        )
    netz = sb.get("netz_beim_einrichten", vorgabe.netz_beim_einrichten)
    if not isinstance(netz, bool):
        f("sandbox.netz_beim_einrichten", "muss wahr oder falsch sein")
    zahlen: dict[str, int] = {}
    for tabelle, feld, standard in (
        ("sandbox", "speicher_mb", vorgabe.speicher_mb),
        ("sandbox", "cpus", vorgabe.cpus),
        ("sandbox", "zeitlimit_befehl_s", vorgabe.zeitlimit_befehl_s),
        ("deploy", "zeitlimit_s", 1800),
    ):
        wert = tabellen.get(tabelle, {}).get(feld, standard)
        if not _ganzzahl(wert, 1):
            f(f"{tabelle}.{feld}", "muss eine positive Ganzzahl sein")
        elif (tabelle, feld) == ("deploy", "zeitlimit_s") and wert > DEPLOY_ZEITLIMIT_HOECHSTENS:
            # A1685: der Wiederanlauf misst einen Deploy-Lauf am Zeitlimit seiner Schrittdefinition
            # (2400 s); ein längeres Skript würde als „Worker-Abbruch“ beendet, obwohl es läuft.
            f(f"{tabelle}.{feld}", f"höchstens {DEPLOY_ZEITLIMIT_HOECHSTENS} Sekunden")
        zahlen[feld] = wert

    listen: dict[str, tuple[str, ...]] = {}
    leer: list[str] = []
    for tabelle, feld, ohne_angabe in (
        ("pruefungen", "sperrend", ["test", "lint"]),
        ("pruefungen", "zusatz", leer),
        ("sperrliste", "pfade", leer),
    ):
        liste = tabellen.get(tabelle, {}).get(feld, ohne_angabe)
        if not _namensliste(liste):
            f(f"{tabelle}.{feld}", "muss eine Liste von Texten sein")
            liste = []
        listen[feld] = tuple(liste)

    gilt_liste = arbeitsort == "dev_ssh" and len(erlaubte_befehle) > 0
    for feld in ("sperrend", "zusatz"):
        for name in listen[feld]:
            if name not in befehle:
                # Fehlt ein Pflichtbefehl, steht der Fehler schon an `befehle.<name>`.
                if name not in PFLICHTBEFEHLE:
                    f(f"pruefungen.{feld}", f"{name!r} steht nicht in [befehle]")
            elif gilt_liste and name not in erlaubte_befehle:
                f(f"pruefungen.{feld}", f"{name!r} ist am Arbeitsort nicht erlaubt")

    if fehler:
        return Projektlesung(None, tuple(fehler))
    return Projektlesung(
        Projektdatei(
            beschreibung=str(beschreibung),
            befehle=befehle,
            sandbox=SandboxWerte(
                abbild=str(abbild),
                netz_beim_einrichten=bool(netz),
                speicher_mb=zahlen["speicher_mb"],
                cpus=zahlen["cpus"],
                zeitlimit_befehl_s=zahlen["zeitlimit_befehl_s"],
            ),
            sperrend=listen["sperrend"],
            zusatz=listen["zusatz"],
            sperrpfade=listen["pfade"],
            deploy_zeitlimit_s=zahlen["zeitlimit_s"],
        ),
        (),
    )
