"""Tabellen aus docs/spec/05-schrittdefinitionen.md als Testfälle (Bauauftrag §4 Punkt 3).

Jede Tabelle hat einen Test, dessen Fälle ihre Zeilen sind (Kennung `zNN-…`). Die Erwartung wird
aus den Zellen der Zeile gelesen, nicht ein zweites Mal im Test abgeschrieben. Wächst eine Tabelle,
findet der Test dafür keine Prüfung und wird rot. Geprüft wird gegen die mitgelieferten
Definitionen in `schritte/`, damit Spec, Dateien und Lader zusammenpassen.
"""

import copy
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import ausfuehrer, befund, definition, paket, schema
from schwabencode_kern.ausfuehrer import Modellprofil
from schwabencode_kern.definition import Definition, LadeFehler, laden
from schwabencode_kern.llm import Antwort, Nachricht
from schwabencode_kern.paket import Profil
from schwabencode_kern.zustand import SCHRITT_NACH_KENNUNG
from tests.hilfen.spec_tabelle import WURZEL, Zeile, faelle, zeilen
from tests.hilfen.uhr import FestUhr, SammelMelder

SPEC = "05-schrittdefinitionen.md"
SCHRITTE = WURZEL / "schritte"
SPEC_TEXT = (WURZEL / "docs" / "spec" / SPEC).read_text(encoding="utf-8")


def _zellen_namen(zelle: str) -> list[str]:
    """Alle Namen in Rückstrichen einer Zelle."""
    return re.findall(r"`([^`]+)`", zelle)


def _json(pfad: Path) -> dict[str, Any]:
    daten: dict[str, Any] = json.loads(pfad.read_text(encoding="utf-8"))
    return daten


BEFUND_SCHEMA = _json(SCHRITTE / "_gemeinsam" / "befund.schema.json")
PLAN_SCHEMA = _json(SCHRITTE / "_gemeinsam" / "plan.schema.json")
LEER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [],
    "properties": {},
}


class _Gateway:
    """Antwortet immer gleich und zeichnet jede Anfrage auf."""

    ist_schein = False

    def __init__(self, *antworten: str) -> None:
        self.antworten = list(antworten) or ["{}"]
        self.aufrufe: list[dict[str, Any]] = []

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        self.aufrufe.append({"nachrichten": nachrichten, "name": name})
        nr = min(len(self.aufrufe), len(self.antworten)) - 1
        return Antwort(self.antworten[nr], 10, 5, 0)

    def system(self, i: int = 0) -> str:
        return str(self.aufrufe[i]["nachrichten"][0].inhalt)

    def nutzer(self, i: int = 0) -> str:
        return str(self.aufrufe[i]["nachrichten"][1].inhalt)


class _Roh:
    def __init__(self, roh: dict[str, Any]) -> None:
        self.roh = roh

    def holen(self) -> dict[str, Any]:
        return dict(self.roh)

    def ergaenzen(self, frage: Any, ausgabe: dict[str, Any]) -> dict[str, Any]:
        return {}


def _lauf(
    d: Definition,
    gw: _Gateway,
    roh: dict[str, Any],
    budget: int = 100_000,
    **kw: Any,
) -> ausfuehrer.Laufergebnis:
    uhr = FestUhr()
    return ausfuehrer.ausfuehren(
        d,
        Modellprofil("pruefer", "m", eingabe_budget=budget, zeichen_je_token=3.0),
        _Roh(roh),
        gw,
        uhr,
        SammelMelder(),
        **kw,
    )


# ============================================================================= §1 Laufkennung

Z01 = "## 1. Dateien einer Schrittdefinition"


def _arten_von(schritt: str) -> frozenset[str]:
    return frozenset(a.value for a in SCHRITT_NACH_KENNUNG[schritt].ausfuehrer)


def _alle_ordner() -> set[str]:
    return {p.name for p in SCHRITTE.iterdir() if p.is_dir() and not p.name.startswith("_")}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z01))
def test_laufkennung_zu_ordner(zeile: Zeile) -> None:
    laufkennungen = [n for n in _zellen_namen(zeile.zellen[0]) if ":" in n]
    text_arten = zeile.zellen[2]
    ordner = _zellen_namen(zeile.zellen[1])
    if not ordner:  # „gleichnamig“: alle Ordner, die keine andere Zeile nennt
        genannt = {o for z in zeilen(SPEC, Z01) for o in _zellen_namen(z.zellen[1])}
        ordner = sorted(_alle_ordner() - genannt)
        assert ordner, "Zeile „alle anderen“ ohne Ordner"
    for o in ordner:
        d = laden(SCHRITTE, o)
        assert d.kennung == o
        if "gleichnamig" in text_arten:
            assert o in SCHRITT_NACH_KENNUNG, f"{o}: keine Zeile in 03"
            erwartet = _arten_von(o)
        elif "ohne Zeile in 03" in text_arten:
            assert o not in SCHRITT_NACH_KENNUNG and o not in definition.ORDNER_ZU_SCHRITT
            erwartet = frozenset(_zellen_namen(text_arten))
            assert erwartet == {"ki"}
        else:
            schritt = _zellen_namen(text_arten)[0]
            erwartet = _arten_von(schritt)
            if schritt != o:
                assert definition.ORDNER_ZU_SCHRITT[o] == schritt
        assert d.ausfuehrer == erwartet, o
        assert (d.schleife is not None) == (o in definition.MIT_SCHLEIFE), o
    for lauf in laufkennungen:  # Teil vor dem Doppelpunkt, außer bei den festen Ausnahmen
        assert any(lauf.split(":")[0] == o or lauf.replace(":", "-") == o for o in ordner), lauf
    if "audit" in ordner:
        assert set(laden(SCHRITTE, "audit").ebenen) == set(definition.EBENEN)


# ============================================================================= §4 Zerlegung

Z04 = "## 4. Eingabepaket, Budget, Überlauf"


def _keine() -> None:
    d = laden(SCHRITTE, "audit")
    assert d.zerlegung == "keine" and d.ueberlauf == "teilen"
    klein = _Gateway('{"befunde": [], "nicht_geprueft": ["a"]}')
    ergebnis = _lauf(d, klein, {"diff": "D", "werkzeug_treffer": "W"}, ebene="db")
    assert len(klein.aufrufe) == 1 and ergebnis.ausgabe["nicht_geprueft"] == ["a"]
    gross = _Gateway('{"befunde": [], "nicht_geprueft": ["a"]}')
    stuecke = [f"datei{i}\n" + "x" * 800 for i in range(6)]
    roh = {"diff": "D", "werkzeug_treffer": "W", "dateien_aus_diff": stuecke}
    ergebnis = _lauf(d, gross, roh, budget=1000, ebene="db")
    assert len(gross.aufrufe) > 1  # bei Überlauf mit `teilen` mehrere Teile
    assert [p.teil for p in ergebnis.eingabe] == list(range(1, len(gross.aufrufe) + 1))
    assert ergebnis.ausgabe["nicht_geprueft"] == ["a"] * len(gross.aufrufe)
    assert len(ergebnis.rohausgaben) == len(gross.aufrufe)


def _je_frage() -> None:
    d = laden(SCHRITTE, "diff-review")
    assert d.zerlegung == "je_frage" and len(d.fragen) >= 2
    gw = _Gateway(*(json.dumps({"befunde": [], "nicht_geprueft": [f.kennung]}) for f in d.fragen))
    angepasst = replace(  # die zweite Frage liest die Antwort der ersten
        d,
        fragen=(
            d.fragen[0],
            replace(d.fragen[1], quellen=(definition.PaketQuelle("antwort:wirkung"),)),
        )
        + d.fragen[2:],
    )
    ergebnis = _lauf(angepasst, gw, {"diff": "D"})
    assert [a["name"] for a in gw.aufrufe] == [f.kennung for f in d.fragen]  # Reihenfolge der Datei
    assert [p.frage for p in ergebnis.eingabe] == [f.kennung for f in d.fragen]
    assert d.fragen[0].kennung == "wirkung"
    assert gw.nutzer(1).startswith("## antwort:wirkung")
    assert '"nicht_geprueft"' in gw.nutzer(1)
    assert ergebnis.ausgabe["nicht_geprueft"] == [f.kennung for f in d.fragen]  # zusammengeführt
    assert len(ergebnis.rohausgaben) == len(d.fragen)


ZERLEGUNG = {"keine": _keine, "je_frage": _je_frage}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z04))
def test_zerlegung(zeile: Zeile) -> None:
    ZERLEGUNG[zeile.name]()


# ============================================================================= §6 Befund

Z06 = "## 6. Befund: Schema, Arten, Fingerabdruck"
BEFUND_OK: dict[str, Any] = {
    "art": "logikfehler",
    "schwere": "kritisch",
    "datei": "a.py",
    "zeile": 3,
    "titel": "t",
    "stelle": "s",
    "folge": "f",
    "vorschlag": "v",
    "pruefung": None,
}
PRUEFUNG_OK: dict[str, Any] = {"art": "datei_fehlt", "pfad": "x", "muster": "", "erwartet": None}
PROBEN: dict[str, Any] = {
    "string": "x",
    "integer": 4,
    "null": None,
    "object": PRUEFUNG_OK,
    "array": [],
    "zahl": 1.5,
}


def _typen(zelle: str) -> set[str]:
    erlaubt = set()
    for wort, typ in (("Text", "string"), ("Ganzzahl", "integer"), ("Objekt", "object")):
        if wort in zelle:
            erlaubt.add(typ)
    if "`null`" in zelle:
        erlaubt.add("null")
    return erlaubt


def _arten_aus_spec(ueberschrift: str) -> list[str]:
    zeile = next(z for z in SPEC_TEXT.splitlines() if z.startswith(f"**Arten für {ueberschrift}"))
    return _zellen_namen(zeile)


def _mit(basis: dict[str, Any], **felder: Any) -> dict[str, Any]:
    return {**basis, **felder}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z06))
def test_befundfeld(zeile: Zeile) -> None:
    feld = zeile.name
    assert schema.streng_pruefen(BEFUND_SCHEMA) == []
    assert schema.validieren(BEFUND_SCHEMA, BEFUND_OK) == []
    assert feld in BEFUND_SCHEMA["properties"], f"Feld {feld} fehlt im Schema"
    assert feld in BEFUND_SCHEMA["required"]  # alle Felder Pflicht
    assert schema.validieren(BEFUND_SCHEMA, {k: v for k, v in BEFUND_OK.items() if k != feld})
    assert schema.validieren(BEFUND_SCHEMA, {**BEFUND_OK, "fremd": 1})
    inhalt = zeile.zellen[1]
    if feld == "art":
        plan, code = _arten_aus_spec("Plan-Befunde"), _arten_aus_spec("Code-Befunde")
        assert tuple(plan) == befund.PLAN_ARTEN and tuple(code) == befund.CODE_ARTEN
        assert set(BEFUND_SCHEMA["properties"]["art"]["enum"]) == set(plan) | set(code)
        for art in set(plan) | set(code):
            assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, art=art)) == [], art
        assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, art="erfunden"))
    elif feld == "schwere":
        werte = _zellen_namen(inhalt)
        assert set(werte) == {s.value for s in befund.Schwere}
        for w in werte:
            assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, schwere=w)) == []
        assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, schwere="hinweis"))
    else:
        erlaubt = _typen(inhalt)
        assert erlaubt, f"Typ der Zeile {feld} nicht erkannt: {inhalt!r}"
        for typ, probe in PROBEN.items():
            fehler = schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, **{feld: probe}))
            assert (fehler == []) == (typ in erlaubt), f"{feld}={typ}: {fehler}"
        grenze = re.search(r"höchstens (\d+) Zeichen", inhalt)
        if grenze:
            n = int(grenze.group(1))
            assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, **{feld: "x" * n})) == []
            assert schema.validieren(BEFUND_SCHEMA, _mit(BEFUND_OK, **{feld: "x" * (n + 1)}))
        if feld == "pruefung":  # die Felder der Prüfung stehen in Abschnitt 7
            namen = [z.name for z in zeilen(SPEC, "## 7. Belegprüfung", 1)]
            sub = BEFUND_SCHEMA["properties"]["pruefung"]
            assert sub["required"] == namen and set(sub["properties"]) == set(namen)


# ============================================================================= §7 Belegprüfung

Z07 = "## 7. Belegprüfung durch das Programm"


class _Dateien:
    def __init__(self, inhalt: dict[str, str | None]) -> None:
        self.inhalt = inhalt

    def finde(self, muster: str) -> list[str]:
        if muster.endswith("*"):
            return sorted(p for p in self.inhalt if p.startswith(muster[:-1]))
        return [muster] if muster in self.inhalt else []

    def lies(self, pfad: str) -> str | None:
        return self.inhalt.get(pfad)


DATEIEN = _Dateien({"src/a.py": "x = 1\nfoo()\nfoo()\na.c\n", "src/b.py": "abc\n"})


def _lauft(art: str, pfad: str, muster: str = "", erwartet: int | None = None) -> str:
    p = befund.Pruefung(art, pfad, muster, erwartet)
    return befund.pruefung_ausfuehren(p, DATEIEN).ergebnis


def _pruefung_art() -> None:
    zeile = zeilen(SPEC, Z07, 1)[0]
    arten = _zellen_namen(zeile.zellen[1])
    assert tuple(arten) == befund.PRUEFARTEN
    assert BEFUND_SCHEMA["properties"]["pruefung"]["properties"]["art"]["enum"] == arten
    wirkung = {  # Art -> (Aufruf, der zutrifft, Aufruf, der nicht zutrifft)
        "datei_vorhanden": (("src/a.py",), ("src/fehlt.py",)),
        "datei_fehlt": (("src/fehlt.py",), ("src/a.py",)),
        "muster_vorhanden": (("src/a.py", "foo()"), ("src/a.py", "nix")),
        "muster_fehlt": (("src/a.py", "nix"), ("src/a.py", "foo()")),
        "anzahl_treffer": (("src/a.py", "foo()", 2), ("src/a.py", "foo()", 1)),
    }
    assert set(wirkung) == set(arten)
    for art, (gut, schlecht) in wirkung.items():
        assert _lauft(art, *gut) == "trifft_zu", art
        assert _lauft(art, *schlecht) == "trifft_nicht_zu", art
    assert _lauft("irgendwas", "src/a.py") == "nicht_ausfuehrbar"


def _pruefung_pfad() -> None:
    for schlecht in ("/src/a.py", "../src/a.py", "src/../src/a.py", ""):
        assert _lauft("datei_vorhanden", schlecht) == "nicht_ausfuehrbar", schlecht
    assert _lauft("datei_vorhanden", "src/a.py") == "trifft_zu"
    assert _lauft("muster_vorhanden", "src/*", "abc") == "trifft_zu"  # Glob über mehrere Dateien


def _pruefung_muster() -> None:
    # fester Suchtext: als Regex träfe `a.c` auch `abc`, hier genau die eine Zeile
    assert _lauft("anzahl_treffer", "src/*", "a.c", 1) == "trifft_zu"
    assert _lauft("anzahl_treffer", "src/*", "a.c", 2) == "trifft_nicht_zu"
    for art in ("datei_vorhanden", "datei_fehlt"):  # bei den Datei-Arten leer
        assert _lauft(art, "src/a.py", "") != "nicht_ausfuehrbar"
    for art in ("muster_vorhanden", "muster_fehlt", "anzahl_treffer"):
        assert _lauft(art, "src/a.py", "", 0) == "nicht_ausfuehrbar", art


def _pruefung_erwartet() -> None:
    eigenschaft = BEFUND_SCHEMA["properties"]["pruefung"]["properties"]["erwartet"]
    assert set(eigenschaft["type"]) == {"integer", "null"}
    assert _lauft("anzahl_treffer", "src/a.py", "foo()", None) == "nicht_ausfuehrbar"
    assert _lauft("anzahl_treffer", "src/a.py", "foo()", 2) == "trifft_zu"  # gleich
    assert _lauft("anzahl_treffer", "src/a.py", "foo()", 1) == "trifft_nicht_zu"
    assert _lauft("anzahl_treffer", "src/a.py", "foo()", 3) == "trifft_nicht_zu"
    assert _lauft("anzahl_treffer", "src/a.py", "nix", 0) == "trifft_zu"


PRUEFUNG_FELD = {
    "art": _pruefung_art,
    "pfad": _pruefung_pfad,
    "muster": _pruefung_muster,
    "erwartet": _pruefung_erwartet,
}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z07, 1))
def test_pruefungsfeld(zeile: Zeile) -> None:
    PRUEFUNG_FELD[zeile.name]()


@pytest.mark.parametrize("zeile", faelle(SPEC, Z07, 2))
def test_ergebnis_zu_status(zeile: Zeile) -> None:
    ergebnisse = [n for n in re.findall(r"\w+", zeile.zellen[0]) if "_" in n]
    status = befund.Status(_zellen_namen(zeile.zellen[1])[0])
    assert ergebnisse
    for e in ergebnisse:
        assert befund.status_aus(e) is status, e
    if "keine Prüfung" in zeile.zellen[0]:
        assert befund.status_aus(None) is status
    assert status.sperrt == (status is befund.Status.BELEGT)  # nur `belegt` sperrt


# ============================================================================= §8 Plan

Z08 = "## 8. Plan: Schema und Darstellung"
SCHRITT_OK: dict[str, Any] = {
    "nr": 1,
    "art": "aenderung",
    "ziel": "z",
    "dateien": ["a.py"],
    "aenderung": "a",
    "beweis": {"befehl": "test", "argumente": ["tests/a.py"], "erwartet": "gruen"},
}
KRITERIUM_OK: dict[str, Any] = {"nr": 1, "text": "t", "beweis": None}
ENTSCHEIDUNG_OK: dict[str, Any] = {
    "nr": 1,
    "frage": "f",
    "warum": "w",
    "optionen": [{"titel": "a", "folge": "x"}, {"titel": "b", "folge": "y"}],
    "empfehlung": "a",
    "begruendung": "b",
}
PLAN_OK: dict[str, Any] = {
    "ziel": "z",
    "nicht_teil": [],
    "mechanismus_heute": None,
    "behauptungen": [],
    "schritte": [SCHRITT_OK],
    "akzeptanzkriterien": [KRITERIUM_OK, {**KRITERIUM_OK, "nr": 2}],
    "offene_entscheidungen": [],
    "risiken": [],
    "sperrliste": [],
}


def _gut(plan: dict[str, Any]) -> bool:
    return schema.validieren(PLAN_SCHEMA, plan) == []


def _plan(**felder: Any) -> dict[str, Any]:
    return {**copy.deepcopy(PLAN_OK), **felder}


def _schluessel(zelle: str) -> list[str]:
    """Die Namen der ersten `{a, b, c}` in einer Zelle."""
    gruppe = re.search(r"`\{([^}`]*)\}`", zelle)
    assert gruppe, zelle
    return [n.strip() for n in gruppe.group(1).split(",")]


def _objekt_streng(wert: dict[str, Any], keys: list[str], einbetten: Any) -> None:
    """Gültig mit allen Schlüsseln, ungültig ohne einen von ihnen und mit einem fremden."""
    assert set(wert) == set(keys), "Beispiel passt nicht zur Spec-Zeile"
    assert _gut(einbetten(wert))
    for k in keys:
        assert not _gut(einbetten({n: v for n, v in wert.items() if n != k})), k
    assert not _gut(einbetten({**wert, "fremd": 1}))


def _bis(zelle: str) -> tuple[int, int]:
    m = re.search(r"(\d+) bis (\d+)", zelle)
    assert m, zelle
    return int(m.group(1)), int(m.group(2))


def _text(z: Zeile) -> str:
    """Typ und Inhalt der Planzeile zusammen."""
    return " ".join(z.zellen[1:])


def _plan_ziel(z: Zeile) -> None:
    assert _gut(_plan(ziel="ein Absatz"))
    assert not _gut(_plan(ziel=5)) and not _gut(_plan(ziel=None))


def _plan_nicht_teil(z: Zeile) -> None:
    assert _gut(_plan(nicht_teil=["a", "b"]))
    assert not _gut(_plan(nicht_teil=[1])) and not _gut(_plan(nicht_teil="a"))


def _plan_mechanismus(z: Zeile) -> None:
    inhalt = _text(z)
    urteile = list(re.search(r"`urteil` \(`(\w+)` oder `(\w+)`\)", inhalt).groups())  # type: ignore[union-attr]
    fund = _schluessel(inhalt)
    keys = [
        n
        for n in re.findall(r"`(\w+)`", inhalt)
        if n not in urteile and n not in fund and n != "null"
    ]
    assert "null" in inhalt and _gut(_plan(mechanismus_heute=None))
    obj: dict[str, Any] = {
        "beschreibung": "b",
        "fundstellen": [dict.fromkeys(fund, 1) | {"datei": "a.py"}],
        "urteil": urteile[0],
        "grund": "g",
    }
    _objekt_streng(obj, keys, lambda o: _plan(mechanismus_heute=o))
    for u in urteile:
        assert _gut(_plan(mechanismus_heute={**obj, "urteil": u}))
    assert not _gut(_plan(mechanismus_heute={**obj, "urteil": "vielleicht"}))
    assert not _gut(_plan(mechanismus_heute={**obj, "fundstellen": [{"datei": "a.py"}]}))


def _plan_behauptungen(z: Zeile) -> None:
    keys = _schluessel(_text(z))
    b = {"text": "t", "pruefung": PRUEFUNG_OK}
    _objekt_streng(b, keys, lambda o: _plan(behauptungen=[o]))
    assert "Pflicht" in _text(z)  # `pruefung` darf hier nicht null sein
    assert not _gut(_plan(behauptungen=[{**b, "pruefung": None}]))
    assert _gut(_plan(behauptungen=[b, b]))


def _plan_schritte(z: Zeile) -> None:
    inhalt = _text(z)
    mindest = int(re.search(r"mindestens (\d+)", _text(z)).group(1))  # type: ignore[union-attr]
    arten = [a for a in _zellen_namen(inhalt.split("`art` ist")[1].split(".")[0])]
    beweis = _schluessel(inhalt.split("`beweis` ist")[1])
    keys = _schluessel(inhalt)
    assert mindest == 1 and not _gut(_plan(schritte=[]))
    _objekt_streng(SCHRITT_OK, keys, lambda o: _plan(schritte=[o]))
    _objekt_streng(
        SCHRITT_OK["beweis"], beweis, lambda o: _plan(schritte=[{**SCHRITT_OK, "beweis": o}])
    )
    for art in arten:
        assert _gut(_plan(schritte=[{**SCHRITT_OK, "art": art}])), art
    assert set(arten) == {"aenderung", "test", "nachstelltest"}
    assert not _gut(_plan(schritte=[{**SCHRITT_OK, "art": "sonst"}]))
    assert not _gut(_plan(schritte=[{**SCHRITT_OK, "nr": 0}]))
    assert not _gut(_plan(schritte=[{**SCHRITT_OK, "beweis": None}]))
    muster = re.search(r"passt auf `(\^\[.*\$)`", SPEC_TEXT)
    assert muster
    for gut in ("a", "a/b.py:1=2,@+-", "x" * 200):
        assert re.fullmatch(muster.group(1), gut)
        assert _gut(_plan(schritte=[_mit_beweis(argumente=[gut])])), gut
    for schlecht in ("", "a b", "a;b", "x" * 201, "$(x)"):
        assert not _gut(_plan(schritte=[_mit_beweis(argumente=[schlecht])])), schlecht
    for erwartet in _zellen_namen(SPEC_TEXT.split("`erwartet` ist ")[1].split(".")[0])[:2]:
        assert _gut(_plan(schritte=[_mit_beweis(erwartet=erwartet)])), erwartet
    assert not _gut(_plan(schritte=[_mit_beweis(erwartet="blau")]))


def _mit_beweis(**felder: Any) -> dict[str, Any]:
    return {**SCHRITT_OK, "beweis": {**SCHRITT_OK["beweis"], **felder}}


def _plan_kriterien(z: Zeile) -> None:
    unten, oben = _bis(_text(z))
    keys = _schluessel(_text(z))
    k = KRITERIUM_OK
    for n in (unten, oben):
        assert _gut(_plan(akzeptanzkriterien=[{**k, "nr": i} for i in range(1, n + 1)])), n
    for n in (unten - 1, oben + 1):
        assert not _gut(_plan(akzeptanzkriterien=[{**k, "nr": i} for i in range(1, n + 1)])), n
    _objekt_streng(k, keys, lambda o: _plan(akzeptanzkriterien=[o, {**k, "nr": 2}]))
    assert "oder `null`" in _text(z)  # null: dann prüft ein Mensch
    assert _gut(_plan(akzeptanzkriterien=[{**k, "beweis": SCHRITT_OK["beweis"]}, {**k, "nr": 2}]))
    assert not _gut(_plan(akzeptanzkriterien=[{**k, "beweis": {"befehl": "x"}}, {**k, "nr": 2}]))


def _plan_entscheidungen(z: Zeile) -> None:
    inhalt = _text(z)
    keys = _schluessel(inhalt)
    opt_keys = _schluessel(inhalt.split("`optionen` ist")[1])
    unten, oben = _bis(inhalt)
    e = ENTSCHEIDUNG_OK
    _objekt_streng(e, keys, lambda o: _plan(offene_entscheidungen=[o]))
    opt = e["optionen"][0]
    _objekt_streng(
        opt, opt_keys, lambda o: _plan(offene_entscheidungen=[{**e, "optionen": [o, o]}])
    )
    for n in (unten, oben):
        assert _gut(_plan(offene_entscheidungen=[{**e, "optionen": [opt] * n}])), n
    for n in (unten - 1, oben + 1):
        assert not _gut(_plan(offene_entscheidungen=[{**e, "optionen": [opt] * n}])), n


def _plan_risiken(z: Zeile) -> None:
    assert _gut(_plan(risiken=["a"])) and not _gut(_plan(risiken=[3]))


def _plan_sperrliste(z: Zeile) -> None:
    quelle = next(WURZEL.glob("docs/spec/08-*.md")).read_text(encoding="utf-8")
    kategorien = [n for n in _zellen_namen("".join(_kategorien(quelle)))]
    assert set(PLAN_SCHEMA["properties"]["sperrliste"]["items"]["enum"]) == set(kategorien)
    for kat in kategorien:
        assert _gut(_plan(sperrliste=[kat])), kat
    assert not _gut(_plan(sperrliste=["erfunden"]))
    assert not _gut(_plan(sperrliste="datenbank"))


def _kategorien(quelle: str) -> list[str]:
    abschnitt = quelle.split("\n## 9. `sperrliste`", 1)[1].split("\n## ", 1)[0]
    return [z.split("|")[1] for z in abschnitt.splitlines() if z.startswith("| `")]


PLANFELD = {
    "ziel": _plan_ziel,
    "nicht_teil": _plan_nicht_teil,
    "mechanismus_heute": _plan_mechanismus,
    "behauptungen": _plan_behauptungen,
    "schritte": _plan_schritte,
    "akzeptanzkriterien": _plan_kriterien,
    "offene_entscheidungen": _plan_entscheidungen,
    "risiken": _plan_risiken,
    "sperrliste": _plan_sperrliste,
}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z08))
def test_planfeld(zeile: Zeile) -> None:
    assert schema.streng_pruefen(PLAN_SCHEMA) == []
    assert _gut(PLAN_OK)
    assert zeile.name in PLAN_SCHEMA["properties"] and zeile.name in PLAN_SCHEMA["required"]
    assert not _gut({k: v for k, v in PLAN_OK.items() if k != zeile.name})
    PLANFELD[zeile.name](zeile)


# ============================================================================= §9 Überschreiben

Z09 = "## 9. Projektdatei"


def _projekt(tmp_path: Path, kennung: str, datei: str, inhalt: str) -> Path:
    ziel = tmp_path / "projekt" / kennung / datei
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(inhalt, encoding="utf-8")
    return tmp_path / "projekt"


# Jedes übernommene Feld der Spec-Zeile: Überschreibung und was danach gelten muss.
UEBERNOMMEN: dict[str, tuple[str, Any]] = {
    "vorgabe_ausfuehrer": (
        'vorgabe_ausfuehrer = "mensch"',
        lambda d: d.vorgabe_ausfuehrer == "mensch",
    ),
    "modell.profil": ('[modell]\nprofil = "klein"', lambda d: d.modell.profil == "klein"),
    "modell.temperatur": ("[modell]\ntemperatur = 0.7", lambda d: d.modell.temperatur == 0.7),
    "budget.*": (
        "[budget]\neingabe_token = 123\nausgabe_token = 45",
        lambda d: d.budget.eingabe_token == 123 and d.budget.ausgabe_token == 45,
    ),
    "lauf.*": (
        "[lauf]\nzeitlimit_s = 77\nwiederholungen = 0\nreparaturversuche = 5",
        lambda d: (
            (d.lauf.zeitlimit_s, d.lauf.wiederholungen, d.lauf.reparaturversuche) == (77, 0, 5)
        ),
    ),
    "schleife.*": (
        "[schleife]\nmax_runden = 9\nmax_beweisversuche = 8\nmax_gleiche_aufrufe = 7",
        lambda d: (
            (d.schleife.max_runden, d.schleife.max_beweisversuche, d.schleife.max_gleiche_aufrufe)
            == (9, 8, 7)
        ),
    ),
}
ANDERE_FELDER = [
    'kennung = "x"',
    "version = 2",
    'titel = "x"',
    'ausfuehrer = ["ki"]',
    'zerlegung = "je_frage"',
    'ueberlauf = "teilen"',
    'blind = ["chat"]',
    '[[paket]]\nquelle = "plan"',
    '[[frage]]\nkennung = "x"',
    '[modell]\nmodellname = "x"',
    "[lauf]\nfremd = 1",
    "[budget]\nfremd = 1",
    "[schleife]\nfremd = 1",
    'vorgabe_ausfuehrer = "programm"',  # 03 erlaubt für `umsetzung` nur ki und mensch
]


def _datei_schritt_toml(tmp_path: Path, zeile: Zeile) -> None:
    basis = laden(SCHRITTE, "umsetzung")
    genannt = _zellen_namen(zeile.zellen[1])
    assert set(genannt) == set(UEBERNOMMEN), f"Spec nennt andere Felder: {genannt}"
    for name, (toml, pruefe) in UEBERNOMMEN.items():
        p = tmp_path / name.replace("*", "alle")
        d = laden(SCHRITTE, "umsetzung", projekt=_projekt(p, "umsetzung", "schritt.toml", toml))
        assert pruefe(d), name
        assert d.quelle == "projekt" and d.hash != basis.hash, name
        assert d.paket == basis.paket and d.blind == basis.blind and d.schema == basis.schema
    for i, toml in enumerate(ANDERE_FELDER):
        p = _projekt(tmp_path / f"fremd{i}", "umsetzung", "schritt.toml", toml)
        with pytest.raises(LadeFehler) as fehler:
            laden(SCHRITTE, "umsetzung", projekt=p)
        assert fehler.value.datei.endswith("schritt.toml"), toml


def _datei_prompt(tmp_path: Path, zeile: Zeile) -> None:
    basis = laden(SCHRITTE, "umsetzung")
    p = _projekt(tmp_path, "umsetzung", "prompt.md", "Eigener Auftrag für {{projektname}}.")
    d = laden(SCHRITTE, "umsetzung", projekt=p)
    assert d.prompt == "Eigener Auftrag für {{projektname}}." and d.quelle == "projekt"
    assert d.hash != basis.hash
    gw = _Gateway("{}")
    roh = {q.quelle: "text" for q in d.paket}
    _lauf(replace(d, schema=LEER_SCHEMA), gw, roh, rahmen="RAHMENTEXT", projektname="Demo")
    system = gw.system()
    assert system.startswith("RAHMENTEXT") and system.endswith("Eigener Auftrag für Demo.")
    assert basis.prompt not in system  # ersetzt, nicht ergänzt
    with pytest.raises(LadeFehler):  # auch hier gilt die Platzhalterprüfung
        laden(
            SCHRITTE,
            "umsetzung",
            projekt=_projekt(tmp_path / "b", "umsetzung", "prompt.md", "{{x}}"),
        )


def _datei_ebene(tmp_path: Path, zeile: Zeile) -> None:
    basis = laden(SCHRITTE, "audit")
    p = _projekt(tmp_path, "audit", "ebenen/db.md", "Eigene DB-Punkte.")
    d = laden(SCHRITTE, "audit", projekt=p)
    assert d.ebenen["db"] == "Eigene DB-Punkte." and d.quelle == "projekt"
    for e in definition.EBENEN:
        if e != "db":
            assert d.ebenen[e] == basis.ebenen[e]
    assert d.hash_fuer("db") != basis.hash_fuer("db")
    gw = _Gateway('{"befunde": [], "nicht_geprueft": []}')
    _lauf(d, gw, {"diff": "D", "werkzeug_treffer": "W"}, ebene="db")
    assert "Eigene DB-Punkte." in gw.system() and basis.ebenen["db"] not in gw.system()
    fremd = _projekt(tmp_path / "x", "plan-review", "ebenen/db.md", "x")  # nur `audit`
    with pytest.raises(LadeFehler):
        laden(SCHRITTE, "plan-review", projekt=fremd)


UEBERSCHREIBEN = {
    "schritt.toml": _datei_schritt_toml,
    "prompt.md": _datei_prompt,
    "ebenen/<ebene>.md": _datei_ebene,
}


@pytest.mark.parametrize("zeile", faelle(SPEC, Z09))
def test_ueberschreiben(zeile: Zeile, tmp_path: Path) -> None:
    UEBERSCHREIBEN[zeile.name.split(" ")[0]](tmp_path, zeile)


# ============================================================================= §10 Audit-Ebenen

Z10 = "## 10. Die Schritte im Einzelnen"


@pytest.mark.parametrize("zeile", faelle(SPEC, Z10, 1))
def test_audit_ebene(zeile: Zeile) -> None:
    ebene = zeile.name
    pruefpunkte = zeile.zellen[1]
    datei = SCHRITTE / "audit" / "ebenen" / f"{ebene}.md"
    assert datei.is_file(), f"Ebenendatei {ebene}.md fehlt"
    assert datei.read_text(encoding="utf-8").strip() == pruefpunkte
    d = laden(SCHRITTE, "audit")
    assert ebene in definition.EBENEN and d.ebenen[ebene].strip() == pruefpunkte
    assert d.hash_fuer(ebene) != d.hash
    gw = _Gateway('{"befunde": [], "nicht_geprueft": []}')
    _lauf(d, gw, {"diff": "D", "werkzeug_treffer": "W"}, ebene=ebene)
    system = gw.system()
    assert f"auf genau einer Ebene: {ebene}." in system  # {{ebene}}
    assert pruefpunkte in system  # {{pruefpunkte}}
    for andere in definition.EBENEN:
        if andere != ebene:
            assert d.ebenen[andere].strip() not in system


# ============================================================================= §10 Linsen


@pytest.mark.parametrize("zeile", faelle(SPEC, Z10, 2))
def test_linse(zeile: Zeile) -> None:
    d = laden(SCHRITTE, "befund-linse")
    frage = next((f for f in d.fragen if f.kennung == zeile.name), None)
    assert frage is not None, f"Frage {zeile.name} fehlt in befund-linse"
    quellen = [(n, p == " P") for n, p in re.findall(r"`(\w+)`( P)?", zeile.zellen[1])]
    assert [(q.quelle, q.pflicht) for q in frage.quellen] == quellen
    assert frage.text == zeile.zellen[2].strip("„“")
    urteile = _zellen_namen(zeile.zellen[3])
    erlaubt = set(d.schema["properties"]["urteil"]["enum"])
    assert urteile and set(urteile) <= erlaubt
    beleg = {"datei": "a.py", "zeile": 1, "zitat": "z"}
    for u in urteile:
        for b in (None, beleg):
            assert schema.validieren(d.schema, {"urteil": u, "beleg": b, "begruendung": "g"}) == []
    assert schema.validieren(d.schema, {"urteil": "egal", "beleg": None, "begruendung": "g"})
    # alle sieben Werte stammen aus den drei Zeilen
    alle = {u for z in zeilen(SPEC, Z10, 2) for u in _zellen_namen(z.zellen[3])}
    assert alle == erlaubt and len(erlaubt) == 7
    roh = {q.quelle: "text" for q in frage.quellen}
    pakete = paket.zusammenstellen(d, Profil(100_000, 3.0), roh, frage)
    assert [q.name for q in pakete[0].quellen] == [q.quelle for q in frage.quellen]
    assert d.zerlegung == "je_frage" and not set(d.blind) & {q.quelle for q in frage.quellen}
