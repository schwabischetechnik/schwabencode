# SPDX-License-Identifier: EUPL-1.2
"""Handformulare der Schritte 1–4, 6 und 8 aus dem Ausgabeschema (09 §4 „Handformular“, E10).

Mensch und KI füllen dasselbe Schema. Das Formular entsteht aus dem aufgelösten Schema der
mitgelieferten Schrittdefinition, ohne eigene Felderliste:

- `object` → Gruppe je Eigenschaft, in der Reihenfolge des Schemas; `["object", "null"]` mit
  Kästchen „angeben“.
- `string` → Textfeld; `integer` → Zahlfeld; `boolean` → Kästchen; `enum` → Auswahlliste.
- Liste von `enum` → Kästchengruppe; jede andere Liste → Einträge mit „Eintrag hinzufügen“ und
  „Eintrag entfernen“ (Absendeknöpfe, ohne JavaScript benutzbar, Maske 12).
- Ein Skalar mit `null` im Typ ist leer gelassen `null`.

Feldnamen sind JSON-Zeiger (`/befunde/0/titel`). Die Länge einer Liste steht in `#<zeiger>`, das
Kästchen „angeben“ eines wahlweisen Objekts in `?<zeiger>`.

Geprüft wird mit dem Schema der Schrittdefinition (05 §5, dieselbe Prüfung wie `schema.validieren`
im Dienst); jeder Fehler steht am Feld seines Zeigers. Die Programmregeln prüft der Dienst beim
Einreichen (`Dienst.handergebnis`), ihre Ablehnung erscheint als Meldung am Formular.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from django.urls import reverse
from django.utils.translation import gettext as _
from jsonschema import Draft202012Validator

import schwabencode_kern
from schwabencode_kern.definition import ausgabeschemata, schemaordner
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import grundkennung
from schwabencode_web import rechte

HAND_SCHRITTE = (
    "triage",
    "erkundung",
    "planentwurf",
    "plan-review",
    "plankorrektur",
    "umsetzung",
    "audit",
    "diff-review",
    "befunde",
    "rueckblick",
)
"""Schritte mit `mensch` in `ausfuehrer` und Handformular (W5b-1; `rueckblick` seit B7 für S2
ganz). `chat`, `entscheidungen` und `plan-freigabe` haben eigene Formulare (W5b-2), A491."""

HAND_KENNUNG = {"umsetzung": "umsetzung:hand"}
"""Laufkennung, unter der ein Mensch den Schritt einreicht (03 Z.78–89, `kette.unterlaeufe`)."""

LISTE_HOECHSTENS = 200
"""Obergrenze für `#<zeiger>`, damit eine gefälschte Zahl keine riesige Seite erzeugt."""

# Beschriftungen der Felder, die sich aus dem Feldnamen nicht ergeben (Umlaute); sonst gilt der
# Feldname mit Leerzeichen statt Unterstrich (A492).
BESCHRIFTUNG = {
    "begruendung": "Begründung",
    "geaenderte_dateien": "Geänderte Dateien",
    "beweis_ausgabe": "Beweisausgabe",
    "aenderungen": "Änderungen",
    "pruefung": "Prüfung",
    "nicht_geprueft": "Nicht geprüft",
    "schluessel": "Schlüssel",
    "loesung": "Lösung",
    "fuer": "Für",
    "beruehrt": "Berührt",
    "massnahme": "Maßnahme",
    "gross": "groß",
}

# Hinweis unter der Überschrift je Schritt (Maske 12).
HINWEIS = {
    "triage": "Ordne die Aufgabe ein und begründe die Klasse.",
    "erkundung": "Halte fest, was es im Code schon gibt und wie es heute gelöst ist.",
    "planentwurf": "Schreibe den Plan mit Schritten, Akzeptanzkriterien und Beweisen.",
    "plan-review": "Prüfe den Plan und halte jeden Befund mit Stelle und Folge fest.",
    "plankorrektur": "Überarbeite den Plan nach den Befunden und Antworten.",
    "umsetzung": "Beschreibe die Umsetzung und nenne den Commit auf dem Aufgabenzweig.",
}


class Daten(Protocol):
    """Die abgesendeten Felder (`QueryDict`)."""

    def get(self, key: str, default: Any = ..., /) -> Any: ...

    def getlist(self, key: str, default: Any = ..., /) -> list[Any]: ...

    def __contains__(self, key: object, /) -> bool: ...


@cache
def _schemata() -> Mapping[str, dict[str, Any]]:
    wurzel = Path(schwabencode_kern.__file__).resolve().parents[2] / "schritte"
    return ausgabeschemata(wurzel)


def ist_handkennung(kennung: str) -> bool:
    """Gilt das Handformular für diese Laufkennung? Zusätze nur bei `umsetzung` (A188) und bei
    den Unterläufen der Prüfkette (B6: `audit:<ebene>`, `diff-review:<n>`)."""
    grund = grundkennung(kennung)
    if grund not in HAND_SCHRITTE:
        return False
    if grund in ("audit", "diff-review"):
        from schwabencode_web.laeufe.platz import PRUEFKETTE  # E8: wie in `speicher`

        return PRUEFKETTE.fullmatch(kennung) is not None
    return (":" in kennung) == (grund == "umsetzung")


def _offener_unterlauf(projekt: Any, aufgabe: Any) -> str:
    """Der erste im Durchgang erwartete Unterlauf der Prüfkette ohne angenommenen Lauf (B6), aus
    der Erwartung des Kerns, nicht aus vorhandenen Läufen; sonst leer."""
    from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer

    offen = dienst_fuer(projekt).offene_unterlaeufe(
        DjangoSpeicher(projekt).aufgabe_lesen(aufgabe.pk)
    )
    return offen[0] if offen else ""


def schema_fuer(kennung: str) -> dict[str, Any]:
    """Das aufgelöste Ausgabeschema des Laufs `kennung` (mitgelieferte Definition)."""
    return _schemata()[schemaordner(kennung)]


FORMULARFELDER = {"umsetzung": ("commit", "zusammenfassung")}
"""Schritte, deren Handformular nur einen Teil der Wurzelfelder zeigt (05 §10.8 Z.413 „Formular:
{commit, zusammenfassung}“; `geaenderte_dateien` und `beweis_ausgabe` trägt das Programm ein, A497).
Die übrigen Felder bekommt die Ausgabe leer (`ergaenzen`)."""


def formschema_fuer(kennung: str) -> dict[str, Any]:
    """Das Schema, aus dem das Formular entsteht: das Ausgabeschema, bei `FORMULARFELDER` nur mit
    diesen Wurzelfeldern in dieser Reihenfolge."""
    s = schema_fuer(kennung)
    felder = FORMULARFELDER.get(grundkennung(kennung))
    if felder is None:
        return s
    return s | {"required": list(felder), "properties": {f: s["properties"][f] for f in felder}}


def _leer(s: Mapping[str, Any]) -> Any:
    typen, null = _typen(s)
    if null:
        return None
    if "array" in typen:
        return []
    if "string" in typen:
        return ""
    raise ValueError(f"Kein leerer Wert für {s!r}")


def ergaenzen(kennung: str, wert: Mapping[str, Any]) -> dict[str, Any]:
    """Die Ausgabe nach dem vollen Schema: Felder, die das Formular nicht zeigt, leer."""
    s = schema_fuer(kennung)
    return {k: wert[k] if k in wert else _leer(ks) for k, ks in s["properties"].items()}


def beschriftung(name: str) -> str:
    if name in BESCHRIFTUNG:
        return _(BESCHRIFTUNG[name])
    text = name.replace("_", " ")
    return text[:1].upper() + text[1:]


# --- Schema lesen -------------------------------------------------------------------------------


def _typen(s: Mapping[str, Any]) -> tuple[set[str], bool]:
    """Typen ohne `null` und ob `null` erlaubt ist."""
    roh = s.get("type")
    typen = set(roh) if isinstance(roh, list) else ({roh} if isinstance(roh, str) else set())
    if "enum" in s:
        werte = list(s["enum"])
        return {"enum"}, None in werte or "null" in typen
    return typen - {"null"}, "null" in typen


def _optionen(s: Mapping[str, Any]) -> list[str]:
    return [str(w) for w in s.get("enum", []) if w is not None]


def _art(s: Mapping[str, Any]) -> str:
    typen, _null = _typen(s)
    if "enum" in typen:
        return "auswahl"
    if "object" in typen:
        return "objekt"
    if "array" in typen:
        return "mehrfach" if "enum" in s.get("items", {}) else "liste"
    if "integer" in typen:
        return "zahl"
    if "boolean" in typen:
        return "ja_nein"
    return "text"


def _einzeilig(s: Mapping[str, Any], im_listeneintrag: bool) -> bool:
    _t, null = _typen(s)
    return im_listeneintrag or null or "maxLength" in s or "pattern" in s


# --- Formularbaum zum Anzeigen ------------------------------------------------------------------


@dataclass
class Feld:
    art: str
    name: str
    beschriftung: str
    pflicht: bool = True
    wert: str = ""
    gewaehlt: list[str] = field(default_factory=list)
    optionen: list[tuple[str, str]] = field(default_factory=list)
    kinder: list["Feld"] = field(default_factory=list)
    fehler: list[str] = field(default_factory=list)
    angegeben: bool = True
    anzahl: int = 0
    einzeilig: bool = False
    entfernbar: bool = False
    hoechstens: int | None = None

    @property
    def fehler_id(self) -> str:
        return f"fehler-{self.name}"

    @property
    def mit_aufnahme(self) -> bool:
        return self.hoechstens is None or self.anzahl < self.hoechstens


def anzahl(daten: Daten, zeiger: str, s: Mapping[str, Any]) -> int:
    """Länge der Liste `zeiger`: aus `#<zeiger>`, sonst `minItems`."""
    roh = daten.get(f"#{zeiger}", None)
    try:
        n = int(roh) if roh is not None else int(s.get("minItems", 0))
    except (TypeError, ValueError):
        n = 0
    return max(0, min(n, int(s.get("maxItems", LISTE_HOECHSTENS)), LISTE_HOECHSTENS))


def baum(
    s: Mapping[str, Any],
    daten: Daten,
    fehler: Mapping[str, list[str]],
    zeiger: str = "",
    name: str = "",
    im_listeneintrag: bool = False,
) -> Feld:
    """Das Formular des Schemas `s` mit den Werten aus `daten` und den Fehlern je Zeiger."""
    art = _art(s)
    _t, null = _typen(s)
    f = Feld(
        art=art,
        name=zeiger,
        beschriftung=beschriftung(name) if name else "",
        pflicht=not null,
        fehler=list(fehler.get(zeiger, [])),
        einzeilig=_einzeilig(s, im_listeneintrag),
        entfernbar=im_listeneintrag,
    )
    if art == "objekt":
        f.angegeben = not null or f"?{zeiger}" in daten
        for kind, ks in s.get("properties", {}).items():
            f.kinder.append(baum(ks, daten, fehler, f"{zeiger}/{kind}", kind))
    elif art == "liste":
        f.anzahl = anzahl(daten, zeiger, s)
        f.hoechstens = s.get("maxItems")
        for i in range(f.anzahl):
            eintrag = baum(s["items"], daten, fehler, f"{zeiger}/{i}", "", im_listeneintrag=True)
            eintrag.beschriftung = _("Eintrag %(nr)d") % {"nr": i + 1}
            f.kinder.append(eintrag)
    elif art == "mehrfach":
        f.optionen = [(o, beschriftung(o)) for o in _optionen(s["items"])]
        f.gewaehlt = [str(w) for w in daten.getlist(zeiger, [])]
    elif art == "auswahl":
        f.optionen = [(o, beschriftung(o)) for o in _optionen(s)]
        f.wert = str(daten.get(zeiger, "") or "")
    elif art == "ja_nein":
        f.angegeben = zeiger in daten
    else:
        f.wert = str(daten.get(zeiger, "") or "")
    return f


# --- Abgesendete Felder lesen -------------------------------------------------------------------


def _lesen(s: Mapping[str, Any], daten: Daten, zeiger: str, fehler: dict[str, list[str]]) -> Any:
    art = _art(s)
    _t, null = _typen(s)
    if art == "objekt":
        if null and f"?{zeiger}" not in daten:
            return None
        return {
            k: _lesen(ks, daten, f"{zeiger}/{k}", fehler)
            for k, ks in s.get("properties", {}).items()
        }
    if art == "liste":
        return [
            _lesen(s["items"], daten, f"{zeiger}/{i}", fehler)
            for i in range(anzahl(daten, zeiger, s))
        ]
    if art == "mehrfach":
        gewaehlt = {str(w) for w in daten.getlist(zeiger, [])}
        return [w for w in s["items"]["enum"] if str(w) in gewaehlt]
    if art == "ja_nein":
        return zeiger in daten
    roh = str(daten.get(zeiger, "") or "").replace("\r\n", "\n")
    if art == "auswahl":
        if not roh:
            if null:
                return None
            fehler.setdefault(zeiger, []).append(_("Bitte einen Wert wählen."))
            return ""
        return next((w for w in s["enum"] if w is not None and str(w) == roh), roh)
    if art == "zahl":
        if not roh.strip():
            if null:
                return None
            fehler.setdefault(zeiger, []).append(_("Bitte eine ganze Zahl eingeben."))
            return None
        try:
            return int(roh.strip())
        except ValueError:
            fehler.setdefault(zeiger, []).append(_("Bitte eine ganze Zahl eingeben."))
            return roh
    if null and not roh:
        return None
    return roh


def _meldung(e: Any) -> str:
    """Deutsche Meldung zu einem Schemafehler; unbekannte Arten mit dem Text des Prüfers."""
    art, grenze = e.validator, e.validator_value
    texte = {
        "maxLength": _("Höchstens %(n)s Zeichen."),
        "minLength": _("Mindestens %(n)s Zeichen."),
        "maxItems": _("Höchstens %(n)s Einträge."),
        "minItems": _("Mindestens %(n)s Einträge."),
        "minimum": _("Mindestens %(n)s."),
        "maximum": _("Höchstens %(n)s."),
        "pattern": _("Die Eingabe hat nicht die verlangte Form."),
        "enum": _("Bitte einen der angebotenen Werte wählen."),
        "type": _("Die Eingabe hat den falschen Typ."),
    }
    if art in texte:
        return texte[art] % {"n": grenze} if "%(n)s" in texte[art] else texte[art]
    return str(e.message)


def lesen(s: dict[str, Any], daten: Daten) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Wert und Fehler je Zeiger. Erst die Umwandlung (Zahl, Auswahl), dann das Schema."""
    fehler: dict[str, list[str]] = {}
    wert = _lesen(s, daten, "", fehler)
    assert isinstance(wert, dict)
    umgewandelt = set(fehler)  # dort meldet das Schema nur dasselbe noch einmal
    for e in Draft202012Validator(s).iter_errors(wert):
        zeiger = "".join(f"/{p}" for p in e.absolute_path)
        if zeiger not in umgewandelt:
            fehler.setdefault(zeiger, []).append(_meldung(e))
    return wert, fehler


# --- Wert → Felder (Vorbelegung und Tests) ------------------------------------------------------


def formdaten(s: Mapping[str, Any], wert: Any, zeiger: str = "") -> dict[str, list[str]]:
    """Die Felder, die `lesen` wieder zu `wert` macht."""
    art = _art(s)
    if art == "objekt":
        if wert is None:
            return {}
        daten = {f"?{zeiger}": ["1"]} if _typen(s)[1] else {}
        for k, ks in s.get("properties", {}).items():
            daten |= formdaten(ks, wert.get(k), f"{zeiger}/{k}")
        return daten
    if art == "liste":
        daten = {f"#{zeiger}": [str(len(wert or []))]}
        for i, w in enumerate(wert or []):
            daten |= formdaten(s["items"], w, f"{zeiger}/{i}")
        return daten
    if art == "mehrfach":
        return {zeiger: [str(w) for w in wert or []]}
    if art == "ja_nein":
        return {zeiger: ["1"]} if wert else {}
    return {zeiger: ["" if wert is None else str(wert)]}


# --- Listen ändern ohne Absenden ----------------------------------------------------------------


def _teile(name: str) -> tuple[str, list[str]]:
    marke = name[:1] if name[:1] in ("#", "?") else ""
    return marke, name[len(marke) :].split("/")[1:]


def liste_aendern(daten: Daten, befehl: str, felder: list[str]) -> dict[str, list[str]]:
    """`+<zeiger>` hängt einen leeren Eintrag an, `-<zeiger>/<i>` entfernt Eintrag `i` und rückt
    die folgenden nach. `felder` sind die Namen der abgesendeten Felder."""
    neu = {n: [str(w) for w in daten.getlist(n, [])] for n in felder}
    if befehl.startswith("+"):
        zeiger = befehl[1:]
        neu[f"#{zeiger}"] = [str(_zahl(neu.get(f"#{zeiger}")) + 1)]
        return neu
    if not befehl.startswith("-"):
        return neu
    _m, teile = _teile(befehl[1:])
    if not teile or not teile[-1].isdigit():
        return neu
    liste, weg = teile[:-1], int(teile[-1])
    tiefe = len(liste)
    ergebnis: dict[str, list[str]] = {}
    for name, werte in neu.items():
        marke, t = _teile(name)
        if len(t) > tiefe and t[:tiefe] == liste and t[tiefe].isdigit():
            i = int(t[tiefe])
            if i == weg:
                continue
            if i > weg:
                t = [*t[:tiefe], str(i - 1), *t[tiefe + 1 :]]
            name = marke + "".join(f"/{x}" for x in t)
        ergebnis[name] = werte
    laenge = "#" + "".join(f"/{x}" for x in liste)
    ergebnis[laenge] = [str(max(0, _zahl(ergebnis.get(laenge)) - 1))]
    return ergebnis


def _zahl(werte: list[str] | None) -> int:
    try:
        return int(werte[0]) if werte else 0
    except ValueError:
        return 0


# --- Verweis „Von Hand“ -------------------------------------------------------------------------


def hand_url(nutzer: Any, projekt: Any, aufgabe: Any, aktiver_lauf: bool) -> str:
    """Adresse des Handformulars des aktuellen Schritts, wenn der Nutzer es jetzt benutzen darf:
    Aufgabe aktiv, Schritt mit Handformular, kein Lauf wartend oder laufend, Recht
    `handergebnis` (09 §3). Sonst leer."""
    if aufgabe.zustand != "aktiv" or aufgabe.schritt not in HAND_SCHRITTE or aktiver_lauf:
        return ""
    if not rechte.darf(nutzer, projekt, Aktion.HANDERGEBNIS):
        return ""
    kennung = HAND_KENNUNG.get(aufgabe.schritt, aufgabe.schritt)
    if aufgabe.schritt in ("audit", "diff-review"):
        kennung = _offener_unterlauf(projekt, aufgabe)
        if not kennung:
            return ""
    return reverse("schritt_hand", args=[projekt.kurz, aufgabe.pk, kennung])
