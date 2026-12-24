# SPDX-License-Identifier: EUPL-1.2
"""JSON-Schema-Hilfen für Schrittdefinitionen (docs/spec/05 Abschnitte 1 und 5).

Dazu die Programmregeln (05 §5 Schritt 3) und die Felder, die der Mensch vor der Annahme ändern
darf (09 Z.92). Beide stehen hier, weil 01 §3 kein eigenes Modul dafür kennt (A197)."""

import copy
import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from schwabencode_kern.zustand import LaufArt


class SchemaFehler(ValueError):
    """Ein Schema oder eine Ausgabe ist unbrauchbar."""


def aufloesen(wert: Any, gemeinsam: dict[str, Any]) -> Any:
    """Ersetzt jedes `{"$einbinden": name}` durch das gemeinsame Schema (Eingabe bleibt)."""
    if isinstance(wert, dict):
        if set(wert) == {"$einbinden"}:
            name = wert["$einbinden"]
            if name not in gemeinsam:
                raise SchemaFehler(f"gemeinsames Schema unbekannt: {name!r}")
            return copy.deepcopy(gemeinsam[name])
        return {k: aufloesen(v, gemeinsam) for k, v in wert.items()}
    if isinstance(wert, list):
        return [aufloesen(v, gemeinsam) for v in wert]
    return wert


def _unterschemata(s: dict[str, Any]) -> Iterable[tuple[str, Any]]:
    for name, kind in s.get("properties", {}).items():
        yield f"/properties/{name}", kind
    for schluessel in (
        "items",
        "additionalProperties",
        "contains",
        "not",
        "if",
        "then",
        "else",
        "propertyNames",
        "unevaluatedItems",
        "unevaluatedProperties",
    ):
        if isinstance(s.get(schluessel), dict):
            yield f"/{schluessel}", s[schluessel]
    for schluessel in ("anyOf", "oneOf", "allOf", "prefixItems"):
        for i, kind in enumerate(s.get(schluessel, [])):
            yield f"/{schluessel}/{i}", kind
    for schluessel in (
        "$defs",
        "definitions",
        "patternProperties",
        "dependentSchemas",
    ):
        for name, kind in s.get(schluessel, {}).items():
            yield f"/{schluessel}/{name}", kind


def _streng(s: Any, pfad: str, befunde: list[str]) -> None:
    if not isinstance(s, dict):
        return
    for verboten in ("$ref", "$einbinden"):
        if verboten in s:
            befunde.append(f"{pfad or '/'}: {verboten} ist im aufgelösten Schema nicht erlaubt")
    ist_objekt = s.get("type") == "object" or "properties" in s
    if ist_objekt:
        if s.get("additionalProperties") is not False:
            befunde.append(f"{pfad or '/'}: additionalProperties muss false sein")
        felder = set(s.get("properties", {}))
        if set(s.get("required", [])) != felder:
            befunde.append(f"{pfad or '/'}: alle Felder müssen in required stehen")
    for unterpfad, kind in _unterschemata(s):
        _streng(kind, pfad + unterpfad, befunde)


def streng_pruefen(s: dict[str, Any]) -> list[str]:
    """Prüft die Anforderungen aus 05 Abschnitt 1. Leere Liste heißt: keine Beanstandung."""
    try:
        Draft202012Validator.check_schema(s)
    except SchemaError as fehler:
        return [f"kein gültiges JSON-Schema (Entwurf 2020-12): {fehler.message}"]
    befunde: list[str] = []
    if s.get("type") != "object":
        befunde.append("Wurzel muss vom Typ object sein")
    _streng(s, "", befunde)
    return befunde


def validieren(s: dict[str, Any], wert: Any) -> list[str]:
    """Fehlerliste der Form `/pfad: text`, leer wenn der Wert zum Schema passt."""
    fehler = Draft202012Validator(s).iter_errors(wert)
    return sorted(f"/{'/'.join(str(p) for p in e.absolute_path)}: {e.message}" for e in fehler)


def ausgabe_lesen(text: str) -> Any:
    """Liest eine Modellantwort als JSON. Eine Umzäunung mit drei Backticks wird entfernt."""
    roh = text.strip()
    if roh.startswith("```"):
        zeilen = roh.split("\n")[1:]
        if zeilen and zeilen[-1].strip() == "```":
            zeilen = zeilen[:-1]
        roh = "\n".join(zeilen)
    try:
        return json.loads(roh)
    except json.JSONDecodeError as fehler:
        raise SchemaFehler(f"Antwort ist kein gültiges JSON: {fehler.msg}") from fehler


def teilschema(s: dict[str, Any], felder: list[str]) -> dict[str, Any]:
    """Teilschema aus nur diesen Wurzelfeldern, alle Pflicht (05 Abschnitt 1, Frage `felder`)."""
    eigenschaften = s.get("properties", {})
    for feld in felder:
        if feld not in eigenschaften:
            raise SchemaFehler(f"Feld {feld!r} steht nicht im Schema")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(felder),
        "properties": {f: copy.deepcopy(eigenschaften[f]) for f in felder},
    }


# --- Annahme mit geänderten Feldern (09 Z.92) ----------------------------------------------------

# Felder, die der Mensch auf der Annahme-Seite vor der Annahme ändern darf (09 Z.92, 05 §10.F2;
# A194, Ort A197). Der Schlüssel ist die Laufkennung `lauf.schritt`: `chat:entwurf`, nicht der
# Schemaordner `chat-entwurf`. Jeder andere Schritt lässt kein Feld ändern.
ANNAHME_FELDER: Final[Mapping[str, frozenset[str]]] = {
    "triage": frozenset({"klasse", "begruendung", "sperrliste", "unklarheiten"}),
    "chat:entwurf": frozenset({"art", "titel", "beschreibung", "unteraufgaben", "offene_punkte"}),
    "f-ursache": frozenset({"gewaehlt", "absicht"}),
}


# --- Programmregeln (05 §5 Schritt 3, 09 Z.91) ----------------------------------------------------

# Eine Programmregel bekommt die Ausgabe, die Art des Eingangs (`ki`, `mensch`, `programm`) und das
# Umfeld (was nicht in der Ausgabe steht) und liefert einen Fehlertext oder `None`.
Programmregel = Callable[[Mapping[str, Any], LaufArt, Mapping[str, Any] | None], str | None]


def _ki_gewaehlt_null(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 Z.508: „Die KI liefert immer `null`, der Mensch setzt den Wert bei der Annahme.“ Gilt
    nur für den Eingang `ki`; der Mensch wählt mit demselben Schema (Annahme, Handformular)."""
    if art is LaufArt.KI and ausgabe.get("gewaehlt") is not None:
        return "gewaehlt muss bei der KI null sein, der Mensch wählt bei der Annahme"
    return None


# --- Regeln für jeden Plan (05 §8 „Programmregeln für jeden Plan“, §10.3; A210–A214) ----------

# Eine Planregel liest einen Plan nach 05 §8 (schemagültig, `_gemeinsam/plan.schema.json`).
Planregel = Callable[[Mapping[str, Any]], str | None]


def _lueckenlos(plan: Mapping[str, Any]) -> str | None:
    """05 Z.266: „Schrittnummern laufen lückenlos ab 1.“ In der Reihenfolge der Liste (A210)."""
    nummern = [s["nr"] for s in plan.get("schritte", ())]
    if nummern != list(range(1, len(nummern) + 1)):
        return f"Schrittnummern laufen nicht lückenlos ab 1: {nummern}"
    return None


def _pfade_ohne_ausbruch(plan: Mapping[str, Any]) -> str | None:
    """05 Z.268: jede `datei` in `schritte` ist ein Pfad ohne `..` und ohne führenden `/`. `..`
    heißt das Pfadsegment, nicht die Zeichenfolge (`a..b.py` ist erlaubt, A211)."""
    falsch = [
        f"Schritt {s['nr']}: {d!r}"
        for s in plan.get("schritte", ())
        for d in s["dateien"]
        if d.startswith("/") or ".." in d.split("/")
    ]
    if falsch:
        return "Pfad mit führendem / oder Segment .. : " + ", ".join(falsch)
    return None


def _empfehlung_ist_optionstitel(plan: Mapping[str, Any]) -> str | None:
    """05 Z.269: „`empfehlung` ist Titel einer Option.“ Ohne offene Entscheidung leer erfüllt."""
    falsch = [
        f"Entscheidung {e['nr']}: {e['empfehlung']!r}"
        for e in plan.get("offene_entscheidungen", ())
        if e["empfehlung"] not in {o["titel"] for o in e["optionen"]}
    ]
    if falsch:
        return "empfehlung ist kein Titel einer Option: " + ", ".join(falsch)
    return None


def _sperrliste_braucht_beweis(plan: Mapping[str, Any]) -> str | None:
    """05 Z.365 (nur `planentwurf`): berührt die `sperrliste` des Plans eine Kategorie, hat
    mindestens ein Akzeptanzkriterium einen Beweis (nicht `null`)."""
    sperrliste = plan.get("sperrliste", ())
    kriterien = plan.get("akzeptanzkriterien", ())
    if sperrliste and all(k["beweis"] is None for k in kriterien):
        return f"sperrliste {list(sperrliste)} ohne Akzeptanzkriterium mit Beweis"
    return None


def _rot_nur_nachstelltest(plan: Mapping[str, Any]) -> str | None:
    """05 Z.263: `erwartet` = `rot` nur bei `art = nachstelltest` (Schritte des Plans)."""
    falsch = [
        f"Schritt {s['nr']} ({s['art']})"
        for s in plan.get("schritte", ())
        if s["beweis"]["erwartet"] == "rot" and s["art"] != "nachstelltest"
    ]
    if falsch:
        return "erwartet rot nur bei art nachstelltest: " + ", ".join(falsch)
    return None


def _befehl_bekannt(plan: Mapping[str, Any], umfeld: Mapping[str, Any] | None) -> str | None:
    """05 Z.267, Z.306: jeder `beweis.befehl` der Schritte und der Akzeptanzkriterien (mit Beweis)
    steht in `umfeld["befehle"]` (A775). Ohne `befehle` leer erfüllt (A776); eine leere Menge ist
    eine Menge und lehnt jeden Befehl ab (A1457)."""
    befehle = (umfeld or {}).get("befehle")
    if befehle is None:
        return None
    falsch = [
        f"{was} {x['nr']}: {x['beweis']['befehl']!r}"
        for was, feld in (("Schritt", "schritte"), ("Akzeptanzkriterium", "akzeptanzkriterien"))
        for x in plan.get(feld, ())
        if x["beweis"] is not None and x["beweis"]["befehl"] not in befehle
    ]
    if falsch:
        return "Befehl ohne Eintrag in [befehle]: " + ", ".join(falsch)
    return None


PlanOrt = Callable[[Mapping[str, Any]], list[tuple[str, Mapping[str, Any]]]]


def _plan_wurzel(ausgabe: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """`planentwurf`: die Ausgabe ist der Plan (05 §10.3)."""
    return [("", ausgabe)]


def _plan_feld(ausgabe: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """`plankorrektur`: der Plan steht unter `plan` (schritte/plankorrektur/schema.json)."""
    return [("plan: ", ausgabe["plan"])] if "plan" in ausgabe else []


def _fixplaene(ausgabe: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """`f-validieren`: je Weg ein Fixplan unter `validierungen[].fixplan` (05 §10.F4). Fehlt das
    Feld (Antwort je Frage des Ausführers), ist die Regel leer erfüllt (A212)."""
    return [
        (f"validierungen[{i}].fixplan: ", v["fixplan"])
        for i, v in enumerate(ausgabe.get("validierungen", ()))
        if "fixplan" in v
    ]


# --- Fixplan (05 §10.F4, Z.525: die zwei Formregeln, nur aus der Ausgabe prüfbar; A230, A231) --


def _fixplan_beginnt_mit_nachstelltest(plan: Mapping[str, Any]) -> str | None:
    """Regel 15: „Schritt 1 jedes Fixplans hat `art = nachstelltest` mit `erwartet = rot`.“"""
    schritte = plan.get("schritte", ())
    if not schritte:
        return "Fixplan ohne Schritt, Schritt 1 muss nachstelltest mit erwartet rot sein"
    erster = schritte[0]
    if erster["art"] != "nachstelltest" or erster["beweis"]["erwartet"] != "rot":
        return (
            f"Schritt 1 ist {erster['art']} mit erwartet {erster['beweis']['erwartet']}, "
            "verlangt ist nachstelltest mit erwartet rot"
        )
    return None


def _fixplan_endet_gleich_gruen(plan: Mapping[str, Any]) -> str | None:
    """Regel 16: „Der letzte Schritt führt denselben Befehl mit denselben Argumenten und
    `erwartet = gruen` aus“ wie Schritt 1; `befehl` und die ganze Liste `argumente` (A230)."""
    schritte = plan.get("schritte", ())
    if not schritte:
        return None  # meldet Regel 15
    erster, letzter = schritte[0]["beweis"], schritte[-1]["beweis"]
    gleich = (letzter["befehl"], list(letzter["argumente"])) == (
        erster["befehl"],
        list(erster["argumente"]),
    )
    if not gleich or letzter["erwartet"] != "gruen":
        return (
            f"der letzte Schritt {schritte[-1]['nr']} führt {_kommando(letzter)} mit erwartet "
            f"{letzter['erwartet']} aus, verlangt ist {_kommando(erster)} mit erwartet gruen"
        )
    return None


def _kommando(beweis: Mapping[str, Any]) -> str:
    return repr(" ".join([beweis["befehl"], *beweis["argumente"]]))


# --- Ränge und Wege der Fehlerkette (05 §10.F2–F4; Kernplan A4s-1, A4s-2b; A251–A255) ---------

# Die Frage, auf die eine Ausgabe antwortet, reicht der Haken des Ausführers als `umfeld["frage"]`
# herein (A253); fehlt sie, ist die Ausgabe die ganze Ausgabe des Laufs (Dienst, Gesamtprüfung).
WEGE: Final = ("minimal", "strukturell")
RAENGE: Final = (1, 2, 3)


def _frage(umfeld: Mapping[str, Any] | None) -> str | None:
    frage = (umfeld or {}).get("frage")
    return frage if isinstance(frage, str) else None


def _raenge_eindeutig(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 §10.F2 („drei Kandidaten in Rangfolge“): die Ränge der `kandidaten` sind genau 1, 2, 3,
    je einmal. Die Anzahl 3 trägt das Schema (`minItems`/`maxItems`), der Wertebereich steht nur
    hier (A251)."""
    if "kandidaten" not in ausgabe:
        return None
    raenge = [k["rang"] for k in ausgabe["kandidaten"]]
    if sorted(raenge) != list(RAENGE):
        return f"die Ränge in kandidaten müssen {list(RAENGE)} je einmal sein, gemeldet {raenge}"
    return None


def _wege_arten(liste: str) -> Programmregel:
    """05 §10.F3, §10.F4: die ganze Ausgabe hat in `liste` genau einen Eintrag mit `art` `minimal`
    und genau einen mit `strukturell` (A252). Eine Antwort je Frage ist nur ein Teil davon: mit
    `umfeld["frage"]` ist die Regel leer erfüllt, ebenso ohne das Feld (Sache des Schemas)."""

    def pruefen(
        ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
    ) -> str | None:
        if liste not in ausgabe or _frage(umfeld) is not None:
            return None
        arten = [x["art"] for x in ausgabe[liste]]
        if any(arten.count(weg) != 1 for weg in WEGE):
            return f"{liste} braucht genau je einen Eintrag {' und '.join(WEGE)}, gemeldet {arten}"
        return None

    return pruefen


def _eintrag_der_frage(liste: str) -> Programmregel:
    """05 Z.521, Z.524: je Weg eine Frage, die Antwort auf die Frage `minimal` (`strukturell`)
    hat in `liste` genau einen Eintrag, und dessen `art` ist die Kennung der Frage (A255). Ohne
    `umfeld["frage"]` (ganze Ausgabe) oder ohne das Feld leer erfüllt."""

    def pruefen(
        ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
    ) -> str | None:
        frage = _frage(umfeld)
        if frage is None or liste not in ausgabe:
            return None
        arten = [x["art"] for x in ausgabe[liste]]
        if arten != [frage]:
            return (
                f"die Antwort auf die Frage {frage} braucht in {liste} genau einen Eintrag mit "
                f"art {frage!r}, gemeldet {arten}"
            )
        return None

    return pruefen


def _am_plan(ort: PlanOrt, regel: Planregel) -> Programmregel:
    """Macht aus einer Planregel die Programmregel eines Schritts, der Pläne an `ort` trägt."""

    def pruefen(
        ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
    ) -> str | None:
        for wo, plan in ort(ausgabe):
            text = regel(plan)
            if text is not None:
                return wo + text
        return None

    return pruefen


def _plan_mit_umfeld(
    ort: PlanOrt, regel: Callable[[Mapping[str, Any], Mapping[str, Any] | None], str | None]
) -> Programmregel:
    """Wie `_am_plan`, aber die Regel liest dazu das Umfeld (A1315)."""

    def pruefen(
        ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
    ) -> str | None:
        for wo, plan in ort(ausgabe):
            text = regel(plan, umfeld)
            if text is not None:
                return wo + text
        return None

    return pruefen


def _planregeln(ort: PlanOrt, mit_sperrliste: bool) -> tuple[tuple[str, Programmregel], ...]:
    """Regeln für jeden Plan (1, 3, 4, 18), bei `planentwurf` dazu 6, am Ende `befehl-bekannt`."""
    regeln: list[tuple[str, Planregel]] = [
        ("lueckenlos", _lueckenlos),
        ("pfade-ohne-ausbruch", _pfade_ohne_ausbruch),
        ("empfehlung-ist-optionstitel", _empfehlung_ist_optionstitel),
    ]
    if mit_sperrliste:
        regeln.append(("sperrliste-braucht-beweis", _sperrliste_braucht_beweis))
    regeln.append(("rot-nur-nachstelltest", _rot_nur_nachstelltest))
    gebunden = [(name, _am_plan(ort, regel)) for name, regel in regeln]
    gebunden.append(("befehl-bekannt", _plan_mit_umfeld(ort, _befehl_bekannt)))
    return tuple(gebunden)


def _fixplanregeln() -> tuple[tuple[str, Programmregel], ...]:
    """`f-validieren`: die Regeln für jeden Plan, die Arten der Wege (je Frage und gesamt, 05
    Z.521, Z.524; A255) und die Regeln 15, 16 je Fixplan (05 Z.525)."""
    return (
        *_planregeln(_fixplaene, mit_sperrliste=False),
        ("eintrag-der-frage", _eintrag_der_frage("validierungen")),
        ("wege-arten", _wege_arten("validierungen")),
        (
            "fixplan-beginnt-mit-nachstelltest",
            _am_plan(_fixplaene, _fixplan_beginnt_mit_nachstelltest),
        ),
        ("fixplan-endet-gleich-gruen", _am_plan(_fixplaene, _fixplan_endet_gleich_gruen)),
    )


# --- Linsenprüfung (05 §7 Schritt 3, Tabelle Z.457–461; A232, A233) ----------------------------

# Die Urteile, die je Linse erlaubt sind. Das Schema von `befund-linse` lässt alle sieben für jede
# Linse zu; die Linse steht nicht in der Ausgabe, sondern ist die Frage der Definition. Der Haken
# des Ausführers reicht sie als `umfeld["frage"]` herein (A232, A253).
LINSEN_URTEILE: Final[Mapping[str, frozenset[str]]] = {
    "ausfuehrung": frozenset({"tritt_ein", "tritt_nicht_ein", "unklar"}),
    "absicht": frozenset({"gewollt", "kein_beleg"}),
    "umgebung": frozenset({"verhindert", "nicht_verhindert", "unklar"}),
}


def _urteil_passt_zur_linse(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """Regel 14: `urteil` stammt aus der Menge der Linse (05 Z.457–461); die Linse ist die Frage.
    Ohne bekannte Linse im Umfeld (Gesamtprüfung, Dienst) leer erfüllt (A233, A253)."""
    linse = _frage(umfeld)
    erlaubt = LINSEN_URTEILE.get(linse) if linse is not None else None
    urteil = ausgabe.get("urteil")
    if erlaubt is None or urteil is None or urteil in erlaubt:
        return None
    return f"urteil {urteil!r} passt nicht zur Linse {linse}, erlaubt sind {sorted(erlaubt)}"


# --- Entscheidungen und Plankorrektur (05 §10.5, §10.6; A215–A219) ----------------------------

# Das Umfeld dieser Regeln bildet der Dienst aus dem Stand der Aufgabe (A216):
# `offene` (Nummern der offenen Entscheidungen des aktuellen Plans), `antworten` (beantwortete
# Nummern), `belegt` (Fingerabdrücke der belegten Plan-Befunde der Runde), `zurueckgewiesen`
# (die Plankorrektur folgt auf eine Zurückweisung der Freigabe). Fehlt eine Menge, ist die Regel
# leer erfüllt (A217). Dazu kommt für die Planschritte `befehle` (die Namen der Befehle des
# Projekts), falls der Dienst eine Quelle dafür hat; fehlt der Schlüssel, ist keine da (A1457).
# `UMFELD_SCHRITTE` steuert nur, ob der Dienst dieses Umfeld bildet; `planentwurf` und
# `f-validieren` stehen nur wegen `befehle` darin (A1456, A1459).
UMFELD_SCHRITTE: Final = frozenset(
    {"entscheidungen", "plankorrektur", "planentwurf", "f-validieren"}
)
# Die Schritte, deren Umfeld `befehle` trägt (A1459).
BEFEHL_SCHRITTE: Final = frozenset({"planentwurf", "plankorrektur", "f-validieren"})


def _genau_eine_antwort(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 Z.386: „Jede offene Entscheidung hat genau eine Antwort.“ Dazu 05 Z.385: `gewaehlt` =
    `eigene` verlangt `anmerkung` (hängt vom Wert ab, darum hier und nicht im Schema, A215)."""
    antworten = ausgabe.get("antworten", ())
    nummern = [x["nr"] for x in antworten]
    doppelt = sorted({n for n in nummern if nummern.count(n) > 1})
    if doppelt:
        return f"mehr als eine Antwort auf Entscheidung {doppelt}"
    ohne = [
        x["nr"]
        for x in antworten
        if x["gewaehlt"] == "eigene" and not (x["anmerkung"] or "").strip()
    ]
    if ohne:
        return f"gewaehlt eigene verlangt eine anmerkung (Entscheidung {ohne})"
    fehlt = [n for n in (umfeld or {}).get("offene", ()) if n not in nummern]
    if fehlt:
        return f"keine Antwort auf die offene Entscheidung {fehlt}"
    optionen = (umfeld or {}).get("optionen")
    if optionen is not None:
        for antwort in antworten:
            nr, wahl = antwort["nr"], antwort["gewaehlt"]
            if wahl != "eigene" and wahl not in optionen.get(nr, ()):
                return f"gewaehlt '{wahl}' ist keine Option der Entscheidung {nr}"
    return None


def _anlass_deckt_befunde_und_antworten(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 Z.393: jeder belegte Befund (Fingerabdruck) und jede Antwort (`entscheidung:<nr>`)
    kommt als `anlass` vor, nach einer Zurückweisung zusätzlich `zurueckweisung`."""
    u = umfeld or {}
    noetig = [
        *u.get("belegt", ()),
        *(f"entscheidung:{n}" for n in u.get("antworten", ())),
        *(["zurueckweisung"] if u.get("zurueckgewiesen") else []),
    ]
    anlaesse = {x["anlass"] for x in ausgabe.get("aenderungen", ())}
    fehlt = [x for x in noetig if x not in anlaesse]
    if fehlt:
        return f"kein anlass in aenderungen für {fehlt}"
    return None


def _beantwortete_nummern_entfernt(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 Z.393, zweiter Satz: `plan.offene_entscheidungen` enthält keine beantwortete Nummer."""
    beantwortet = set((umfeld or {}).get("antworten", ()))
    plan = ausgabe.get("plan") or {}
    noch = [e["nr"] for e in plan.get("offene_entscheidungen", ()) if e["nr"] in beantwortet]
    if noch:
        return f"plan.offene_entscheidungen enthält beantwortete Nummern {noch}"
    return None


# --- Erkundung (05 Z.357; A772) ---------------------------------------------------------------


def _treffer_in_suche(
    ausgabe: Mapping[str, Any], art: LaufArt, umfeld: Mapping[str, Any] | None
) -> str | None:
    """05 Z.357: Jeder `treffer` der Erkundung nennt eine Datei, die in der Suche (`treffer_suche`
    im Umfeld) vorkam. Nur für den Eingang `ki` und nur mit `treffer_suche` im Umfeld (A772)."""
    suche = (umfeld or {}).get("treffer_suche")
    if art is not LaufArt.KI or suche is None:
        return None
    # Lokal, weil paket → definition → schema ein Zyklus wäre (A1379).
    from schwabencode_kern.paket import treffer_dateien

    bekannt = treffer_dateien(suche)
    dateien = (t["datei"] for t in ausgabe.get("treffer", ()))
    fremd = dict.fromkeys(d for d in dateien if d not in bekannt)
    return "; ".join(f"datei {d!r} steht nicht in treffer_suche" for d in fremd) or None


# Bindung Laufkennung → Regeln, je Regel ihr Name (A198). Gesucht wird erst die volle Kennung,
# dann die Grundkennung (`audit:logik` → `audit`). Regel 6 steht nur bei `planentwurf` (05 Z.365);
# `plan-freigabe` trägt den Plan nur und hat keine Planregel (A213).
PROGRAMMREGELN: Final[Mapping[str, tuple[tuple[str, Programmregel], ...]]] = {
    "f-ursache": (
        ("ki-gewaehlt-null", _ki_gewaehlt_null),
        ("raenge-eindeutig", _raenge_eindeutig),
    ),
    "f-wege": (("wege-arten", _wege_arten("wege")),),
    "planentwurf": _planregeln(_plan_wurzel, mit_sperrliste=True),
    "plankorrektur": (
        *_planregeln(_plan_feld, mit_sperrliste=False),
        ("anlass-deckt-befunde-und-antworten", _anlass_deckt_befunde_und_antworten),
        ("beantwortete-nummern-entfernt", _beantwortete_nummern_entfernt),
    ),
    "f-validieren": _fixplanregeln(),
    "entscheidungen": (("genau-eine-antwort", _genau_eine_antwort),),
    "befund-linse": (("urteil-passt-zur-linse", _urteil_passt_zur_linse),),
    "erkundung": (("treffer-in-suche", _treffer_in_suche),),
}


def programmregeln_pruefen(
    kennung: str,
    ausgabe: Mapping[str, Any],
    art: LaufArt,
    umfeld: Mapping[str, Any] | None = None,
) -> list[str]:
    """Die Programmregeln des Laufs `kennung` (05 §5 Schritt 3): Fehlertexte der Form
    „Programmregel <name>: <text>“, leer heißt in Ordnung. Die EINE Regelstelle für den Dienst
    (`_ausgabe_pruefen`) und den Haken `programmregeln` des Ausführers (09 Z.91, A201)."""
    regeln = PROGRAMMREGELN.get(kennung) or PROGRAMMREGELN.get(kennung.partition(":")[0], ())
    fehler: list[str] = []
    for name, regel in regeln:
        text = regel(ausgabe, art, umfeld)
        if text is not None:
            fehler.append(f"Programmregel {name}: {text}")
    return fehler
