"""Laden und Prüfen von Schrittdefinitionen (docs/spec/05 Abschnitt 1) und ihrer Schemata."""

import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import definition, paket, schema
from schwabencode_kern.definition import LadeFehler, PaketQuelle, laden
from schwabencode_kern.paket import PaketFehler, Profil
from schwabencode_kern.schema import SchemaFehler
from tests.hilfen.spec_tabelle import Zeile, faelle, zeilen

# ----------------------------------------------------------------------------- Schemata

STRENG = {
    "type": "object",
    "additionalProperties": False,
    "required": ["a", "liste"],
    "properties": {
        "a": {"type": ["string", "null"]},
        "liste": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["x"],
                "properties": {"x": {"type": "integer"}},
            },
        },
    },
}


def test_strenges_schema_hat_keine_beanstandung() -> None:
    assert schema.streng_pruefen(STRENG) == []


@pytest.mark.parametrize(
    ("aenderung", "stichwort"),
    [
        (lambda s: s.update(type="array"), "Wurzel"),
        (lambda s: s.pop("additionalProperties"), "additionalProperties"),
        (lambda s: s.update(required=["a"]), "required"),
        (lambda s: s.update(required=["a", "liste", "fremd"]), "required"),
        (lambda s: s["properties"]["liste"]["items"].pop("additionalProperties"), "items"),
        (lambda s: s["properties"].update(r={"$ref": "#/x"}), "$ref"),
        (lambda s: s["properties"].update(e={"$einbinden": "plan"}), "$einbinden"),
        (
            lambda s: s["properties"].update(
                o={"anyOf": [{"type": "object", "properties": {}, "required": []}]}
            ),
            "anyOf",
        ),
        (lambda s: s["properties"].update(t={"type": "kaputt"}), "gültiges JSON-Schema"),
    ],
)
def test_streng_pruefen_findet_verstoesse(
    aenderung: Callable[[dict[str, Any]], object], stichwort: str
) -> None:
    kopie = json.loads(json.dumps(STRENG))
    aenderung(kopie)
    befunde = schema.streng_pruefen(kopie)
    assert befunde, "Verstoß wurde nicht erkannt"
    assert any(stichwort in b for b in befunde), befunde


_LOSES_OBJEKT = {"type": "object", "properties": {}, "required": []}


@pytest.mark.parametrize(
    "stelle",
    [
        {"prefixItems": [_LOSES_OBJEKT]},
        {"contains": _LOSES_OBJEKT},
        {"not": _LOSES_OBJEKT},
        {"if": _LOSES_OBJEKT},
        {"then": _LOSES_OBJEKT},
        {"else": _LOSES_OBJEKT},
        {"patternProperties": {"^x": _LOSES_OBJEKT}},
        {"dependentSchemas": {"a": _LOSES_OBJEKT}},
    ],
    ids=lambda s: next(iter(s)),
)
def test_streng_pruefen_steigt_in_alle_unterschemata_ab(stelle: dict[str, Any]) -> None:
    kopie = json.loads(json.dumps(STRENG))
    kopie["properties"]["o"] = stelle
    kopie["required"].append("o")
    befunde = schema.streng_pruefen(kopie)
    assert any("additionalProperties" in b for b in befunde), befunde


def test_aufloesen_ersetzt_einbinden_ueberall() -> None:
    gemeinsam = {"befund": {"type": "string"}}
    roh = {"properties": {"a": {"$einbinden": "befund"}, "b": [{"$einbinden": "befund"}]}}
    assert schema.aufloesen(roh, gemeinsam) == {
        "properties": {"a": {"type": "string"}, "b": [{"type": "string"}]}
    }
    assert "$einbinden" in roh["properties"]["a"], "Eingabe darf nicht verändert werden"


def test_aufloesen_unbekanntes_schema_ist_fehler() -> None:
    with pytest.raises(SchemaFehler, match="unbekannt"):
        schema.aufloesen({"$einbinden": "gibtsnicht"}, {})


def test_validieren_nennt_pfad_und_text() -> None:
    fehler = schema.validieren(STRENG, {"a": 1, "liste": [{"x": "kein int"}]})
    assert any(f.startswith("/a:") for f in fehler)
    assert any(f.startswith("/liste/0/x:") for f in fehler)
    assert schema.validieren(STRENG, {"a": None, "liste": []}) == []


@pytest.mark.parametrize(
    "text",
    ['{"a": 1}', '```json\n{"a": 1}\n```', '```\n{"a": 1}\n```', '  {"a": 1}\n'],
)
def test_ausgabe_lesen_entfernt_umzaeunung(text: str) -> None:
    assert schema.ausgabe_lesen(text) == {"a": 1}


def test_ausgabe_lesen_ungueltiges_json_ist_fehler() -> None:
    with pytest.raises(SchemaFehler, match="JSON"):
        schema.ausgabe_lesen("Das ist kein JSON")


def test_teilschema_enthaelt_nur_genannte_felder_alle_pflicht() -> None:
    teil = schema.teilschema(STRENG, ["liste"])
    assert teil["required"] == ["liste"]
    assert list(teil["properties"]) == ["liste"]
    assert teil["additionalProperties"] is False


def test_teilschema_unbekanntes_feld_ist_fehler() -> None:
    with pytest.raises(SchemaFehler, match="fremd"):
        schema.teilschema(STRENG, ["fremd"])


# ----------------------------------------------------------------------------- Definitionen

TOML_KI = """
kennung = "plan-review"
version = 1
titel = "Kalter Plan-Review"
ausfuehrer = ["ki", "mensch"]
vorgabe_ausfuehrer = "ki"
zerlegung = "je_frage"
ueberlauf = "teilen"
blind = ["issue_text", "chat"]

[modell]
profil = "pruefer"
temperatur = 0.0

[budget]
eingabe_token = 0
ausgabe_token = 0

[lauf]
zeitlimit_s = 1800
wiederholungen = 1
reparaturversuche = 2

[[paket]]
quelle = "plan"
pflicht = true

[[paket]]
quelle = "konsumenten"
max_token = 3000

[[frage]]
kennung = "radius"
text = "Fehlen Aufrufer?"
quellen = []
felder = []
"""

TOML_PROGRAMM = """
kennung = "pruefungen"
version = 1
titel = "Mechanische Prüfungen"
ausfuehrer = ["programm"]
vorgabe_ausfuehrer = "programm"

[lauf]
zeitlimit_s = 600
wiederholungen = 0
reparaturversuche = 0
"""

PROMPT = "Prüfe den Plan für {{projektname}}.\r\nFrage: {{frage}}\n"


def _schreiben(
    wurzel: Path, ordner: str, toml: str, prompt: str | None, sch: dict[str, Any] | None
) -> Path:
    ziel = wurzel / ordner
    ziel.mkdir(parents=True, exist_ok=True)
    (ziel / "schritt.toml").write_text(toml, encoding="utf-8")
    if prompt is not None:
        (ziel / "prompt.md").write_text(prompt, encoding="utf-8", newline="")
    (ziel / "schema.json").write_text(json.dumps(sch or STRENG), encoding="utf-8")
    return wurzel


@pytest.fixture
def wurzel(tmp_path: Path) -> Path:
    gem = tmp_path / "_gemeinsam"
    gem.mkdir()
    (gem / "rahmen.md").write_text("Rahmen", encoding="utf-8")
    (gem / "befund.schema.json").write_text(json.dumps({"type": "string"}), encoding="utf-8")
    (gem / "plan.schema.json").write_text(json.dumps({"type": "string"}), encoding="utf-8")
    _schreiben(tmp_path, "plan-review", TOML_KI, PROMPT, None)
    _schreiben(tmp_path, "pruefungen", TOML_PROGRAMM, None, None)
    return tmp_path


def test_ki_definition_laedt_vollstaendig(wurzel: Path) -> None:
    d = laden(wurzel, "plan-review")
    assert d.kennung == "plan-review"
    assert d.ausfuehrer == frozenset({"ki", "mensch"})
    assert d.vorgabe_ausfuehrer == "ki"
    assert d.zerlegung == "je_frage"
    assert d.ueberlauf == "teilen"
    assert d.blind == ("issue_text", "chat")
    assert d.modell.profil == "pruefer"
    assert d.lauf.reparaturversuche == 2
    assert [p.quelle for p in d.paket] == ["plan", "konsumenten"]
    assert d.paket[0].pflicht is True
    assert d.paket[1].max_token == 3000
    assert d.fragen[0].kennung == "radius"
    assert d.schleife is None
    assert d.hash.startswith("sha256:")
    assert d.quelle == "anwendung"


def test_programm_definition_laedt_ohne_ki_felder(wurzel: Path) -> None:
    d = laden(wurzel, "pruefungen")
    assert d.paket == () and d.fragen == () and d.prompt == ""


def test_hash_vereinheitlicht_zeilenenden(wurzel: Path) -> None:
    mit_crlf = laden(wurzel, "plan-review").hash
    (wurzel / "plan-review" / "prompt.md").write_text(
        PROMPT.replace("\r\n", "\n"), encoding="utf-8", newline=""
    )
    assert laden(wurzel, "plan-review").hash == mit_crlf


def test_hash_aendert_sich_mit_jedem_teil(wurzel: Path) -> None:
    vorher = laden(wurzel, "plan-review").hash
    (wurzel / "plan-review" / "prompt.md").write_text(PROMPT + "mehr", encoding="utf-8")
    nach_prompt = laden(wurzel, "plan-review").hash
    assert nach_prompt != vorher
    (wurzel / "plan-review" / "schritt.toml").write_text(TOML_KI + "\n# x\n", encoding="utf-8")
    assert laden(wurzel, "plan-review").hash != nach_prompt


def _fehler(wurzel: Path, kennung: str = "plan-review") -> LadeFehler:
    with pytest.raises(LadeFehler) as info:
        laden(wurzel, kennung)
    return info.value


@pytest.mark.parametrize(
    ("ersetze", "datei", "feld"),
    [
        ('kennung = "plan-review"', "schritt.toml", "kennung"),  # wird unten angepasst
    ],
)
def test_fehler_tragen_datei_und_feld(wurzel: Path, ersetze: str, datei: str, feld: str) -> None:
    toml = TOML_KI.replace(ersetze, 'kennung = "falsch"')
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    f = _fehler(wurzel)
    assert f.datei.endswith(datei) and f.feld == feld


@pytest.mark.parametrize(
    ("alt", "neu", "feld"),
    [
        ("version = 1\n", "", "version"),
        ('titel = "Kalter Plan-Review"\n', "", "titel"),
        ('ausfuehrer = ["ki", "mensch"]', 'ausfuehrer = ["ki"]', "ausfuehrer"),
        ('ausfuehrer = ["ki", "mensch"]', 'ausfuehrer = ["ki", "mensch", "robot"]', "ausfuehrer"),
        ('vorgabe_ausfuehrer = "ki"', 'vorgabe_ausfuehrer = "mensch"', "vorgabe_ausfuehrer"),
        ('vorgabe_ausfuehrer = "ki"', 'vorgabe_ausfuehrer = "programm"', "vorgabe_ausfuehrer"),
        ('zerlegung = "je_frage"', 'zerlegung = "wild"', "zerlegung"),
        ('ueberlauf = "teilen"', 'ueberlauf = "wild"', "ueberlauf"),
        ('zerlegung = "je_frage"\n', "", "zerlegung"),
        ('blind = ["issue_text", "chat"]', 'blind = ["issue_text", "gibtsnicht"]', "blind"),
        ('profil = "pruefer"', 'profil = "riesig"', "modell.profil"),
        ("temperatur = 0.0", 'temperatur = "heiß"', "modell.temperatur"),
        ("zeitlimit_s = 1800", "zeitlimit_s = -1", "lauf.zeitlimit_s"),
        ("wiederholungen = 1", 'wiederholungen = "x"', "lauf.wiederholungen"),
        ('quelle = "plan"', 'quelle = "gibtsnicht"', "paket.quelle"),
        ('quelle = "plan"', 'quelle = "chat"', "paket.quelle"),  # chat ist blind
        ('quelle = "konsumenten"', 'quelle = "antwort:nirgends"', "paket.quelle"),
        ('text = "Fehlen Aufrufer?"', "", "frage.text"),
        ("quellen = []", 'quellen = ["chat"]', "frage.quellen"),  # blind in der Frage
        ("version = 1", "version = 1\nunbekannt = 3", "unbekannt"),
        ("[budget]", "[budget]\nquer = 1", "budget.quer"),
        ("max_token = 3000", 'max_token = "viel"', "paket.max_token"),
    ],
)
def test_ladefehler_je_regel(wurzel: Path, alt: str, neu: str, feld: str) -> None:
    assert alt in TOML_KI, alt
    _schreiben(wurzel, "plan-review", TOML_KI.replace(alt, neu), PROMPT, None)
    f = _fehler(wurzel)
    assert f.feld == feld, (f.feld, str(f))


def _ohne_frage(einfuegen: str) -> str:
    """TOML_KI ohne die `[[frage]]`-Tabelle, dafür mit `einfuegen` vor allen Tabellen."""
    return TOML_KI.split("[[frage]]")[0].replace(
        'ueberlauf = "teilen"\n', f'ueberlauf = "teilen"\n{einfuegen}\n'
    )


@pytest.mark.parametrize(
    ("toml", "feld"),
    [
        ('kennung = "plan-review', ""),  # kein gültiges TOML
        (TOML_KI.replace("[modell]", "[modell]\nquer = 1"), "modell.quer"),
        (TOML_KI.replace("quellen = []", 'quellen = "plan"'), "frage.quellen"),
        (TOML_KI.replace("quellen = []", "quellen = [1]"), "frage.quellen"),
        (_ohne_frage("frage = 3"), "frage"),
        (_ohne_frage("frage = [1]"), "frage"),
        (_ohne_frage("frage = 0"), "frage"),
        (_ohne_frage("frage = false"), "frage"),
        (_ohne_frage('frage = ""'), "frage"),
        (TOML_KI.replace("felder = []", "felder = []\nquer = 1"), "frage.quer"),
        (TOML_KI.replace('kennung = "radius"\n', ""), "frage.kennung"),
        (TOML_KI.replace("felder = []", 'felder = "x"'), "frage.felder"),
        (TOML_KI.replace("version = 1", 'version = "x"'), "version"),
        (TOML_KI.replace('titel = "Kalter Plan-Review"', "titel = 5"), "titel"),
        (TOML_KI.replace("eingabe_token = 0", 'eingabe_token = "x"'), "budget.eingabe_token"),
    ],
)
def test_ladefehler_weitere_regeln(wurzel: Path, toml: str, feld: str) -> None:
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert _fehler(wurzel).feld == feld


def test_kaputtes_gemeinsames_schema_ist_ladefehler(wurzel: Path) -> None:
    (wurzel / "_gemeinsam" / "kaputt.schema.json").write_text("{", encoding="utf-8")
    f = _fehler(wurzel)
    assert f.feld == "schema" and f.datei.endswith("kaputt.schema.json")


def test_schema_mit_unbekanntem_einbinden_ist_ladefehler(wurzel: Path) -> None:
    _schreiben(wurzel, "plan-review", TOML_KI, PROMPT, {"$einbinden": "gibtsnicht"})
    assert _fehler(wurzel).feld == "schema"


def test_schema_mit_listenwurzel_ist_ladefehler(wurzel: Path) -> None:
    _schreiben(wurzel, "plan-review", TOML_KI, PROMPT, None)
    (wurzel / "plan-review" / "schema.json").write_text("[1]", encoding="utf-8")
    assert _fehler(wurzel).feld == "schema"


@pytest.mark.parametrize("toml", ["modell = 3", "[schleife]\nmax_runden = 1"])
def test_projekt_tabellen_fehler(wurzel: Path, tmp_path: Path, toml: str) -> None:
    with pytest.raises(LadeFehler):
        laden(wurzel, "plan-review", projekt=_projekt(tmp_path, toml))


def test_projekt_darf_das_budget_setzen(wurzel: Path, tmp_path: Path) -> None:
    d = laden(wurzel, "plan-review", projekt=_projekt(tmp_path, "[budget]\nausgabe_token = 5"))
    assert d.budget is not None and d.budget.ausgabe_token == 5


def test_zerlegung_je_frage_ohne_frage_ist_fehler(wurzel: Path) -> None:
    ohne = TOML_KI.split("[[frage]]")[0]
    _schreiben(wurzel, "plan-review", ohne, PROMPT, None)
    assert _fehler(wurzel).feld == "frage"


def test_ki_schritt_ohne_pakete_ist_fehler(wurzel: Path) -> None:
    ohne = TOML_KI.replace('[[paket]]\nquelle = "plan"\npflicht = true\n', "").replace(
        '[[paket]]\nquelle = "konsumenten"\nmax_token = 3000\n', ""
    )
    _schreiben(wurzel, "plan-review", ohne, PROMPT, None)
    assert _fehler(wurzel).feld == "paket"


def test_programm_schritt_mit_ki_feldern_ist_fehler(wurzel: Path) -> None:
    for zusatz, feld in [
        ('zerlegung = "keine"\n', "zerlegung"),
        ('ueberlauf = "kuerzen"\n', "ueberlauf"),
        ("blind = []\n", "blind"),
        ('[modell]\nprofil = "klein"\ntemperatur = 0.0\n', "modell"),
        ("[budget]\neingabe_token = 0\nausgabe_token = 0\n", "budget"),
    ]:
        toml = TOML_PROGRAMM.replace("\n[lauf]", "\n" + zusatz + "\n[lauf]", 1)
        if zusatz.startswith("["):
            toml = TOML_PROGRAMM + "\n" + zusatz
        _schreiben(wurzel, "pruefungen", toml, None, None)
        assert _fehler(wurzel, "pruefungen").feld == feld


def test_programm_schritt_mit_paket_ist_fehler(wurzel: Path) -> None:
    _schreiben(wurzel, "pruefungen", TOML_PROGRAMM + '\n[[paket]]\nquelle = "plan"\n', None, None)
    assert _fehler(wurzel, "pruefungen").feld == "paket"


def test_prompt_fehlt_bei_ki_schritt(wurzel: Path) -> None:
    (wurzel / "plan-review" / "prompt.md").unlink()
    f = _fehler(wurzel)
    assert f.datei.endswith("prompt.md")


def test_unbekannter_platzhalter_im_prompt(wurzel: Path) -> None:
    (wurzel / "plan-review" / "prompt.md").write_text("Hallo {{unbekannt}}", encoding="utf-8")
    f = _fehler(wurzel)
    assert f.datei.endswith("prompt.md") and "unbekannt" in str(f)


@pytest.mark.parametrize("name", ["frage", "ebene", "pruefpunkte", "projektname", "runde"])
def test_bekannte_platzhalter_sind_erlaubt(wurzel: Path, name: str) -> None:
    text = "{{" + name + "}}"
    (wurzel / "plan-review" / "prompt.md").write_text(text, encoding="utf-8")
    assert laden(wurzel, "plan-review").prompt == text


def test_schema_fehlt_oder_ist_nicht_streng(wurzel: Path) -> None:
    (wurzel / "plan-review" / "schema.json").unlink()
    assert _fehler(wurzel).datei.endswith("schema.json")
    kaputt = json.loads(json.dumps(STRENG))
    kaputt.pop("additionalProperties")
    _schreiben(wurzel, "plan-review", TOML_KI, PROMPT, kaputt)
    assert _fehler(wurzel).datei.endswith("schema.json")


def test_schema_ist_kein_json(wurzel: Path) -> None:
    (wurzel / "plan-review" / "schema.json").write_text("{kaputt", encoding="utf-8")
    assert _fehler(wurzel).datei.endswith("schema.json")


def test_schema_einbinden_wird_aufgeloest(wurzel: Path) -> None:
    gem = wurzel / "_gemeinsam"
    (gem / "befund.schema.json").write_text(
        json.dumps(
            {
                "type": "object",
                "additionalProperties": False,
                "required": ["t"],
                "properties": {"t": {"type": "string"}},
            }
        ),
        encoding="utf-8",
    )
    sch = json.loads(json.dumps(STRENG))
    sch["properties"]["liste"]["items"] = {"$einbinden": "befund"}
    _schreiben(wurzel, "plan-review", TOML_KI, PROMPT, sch)
    d = laden(wurzel, "plan-review")
    assert d.schema["properties"]["liste"]["items"]["properties"] == {"t": {"type": "string"}}


def test_kennung_zum_ordner_und_arten_zu_03(wurzel: Path) -> None:
    # Ordner ohne Zeile in 03: ein unbekannter Schritt ist ein Ladefehler.
    _schreiben(
        wurzel,
        "unbekannter-schritt",
        TOML_KI.replace("plan-review", "unbekannter-schritt"),
        PROMPT,
        None,
    )
    assert _fehler(wurzel, "unbekannter-schritt").feld == "kennung"


def test_chat_ordner_gehoeren_zum_schritt_chat(wurzel: Path) -> None:
    toml = (
        TOML_KI.replace("plan-review", "chat-nachricht").replace(
            'vorgabe_ausfuehrer = "ki"', 'vorgabe_ausfuehrer = "ki"'
        )
        + "\n[schleife]\nmax_runden = 5\nmax_beweisversuche = 2\nmax_gleiche_aufrufe = 3\n"
    )
    _schreiben(wurzel, "chat-nachricht", toml, PROMPT, None)
    d = laden(wurzel, "chat-nachricht")
    assert d.schleife is not None and d.schleife.max_runden == 5


def test_befund_linse_ist_nur_ki_ohne_zeile_in_03(wurzel: Path) -> None:
    toml = TOML_KI.replace("plan-review", "befund-linse").replace(
        'ausfuehrer = ["ki", "mensch"]', 'ausfuehrer = ["ki"]'
    )
    _schreiben(wurzel, "befund-linse", toml, PROMPT, None)
    assert laden(wurzel, "befund-linse").ausfuehrer == frozenset({"ki"})
    mensch = toml.replace('ausfuehrer = ["ki"]', 'ausfuehrer = ["ki", "mensch"]')
    _schreiben(wurzel, "befund-linse", mensch, PROMPT, None)
    assert _fehler(wurzel, "befund-linse").feld == "ausfuehrer"


def test_schleife_nur_bei_umsetzung_und_chat_nachricht(wurzel: Path) -> None:
    toml = (
        TOML_KI + "\n[schleife]\nmax_runden = 5\nmax_beweisversuche = 2\nmax_gleiche_aufrufe = 3\n"
    )
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert _fehler(wurzel).feld == "schleife"


def test_deploy_vorgabe_ist_programm(wurzel: Path) -> None:
    # `deploy-integration` hat Vorgabe „je Projekt“, `deploy-live` „nie von selbst“; beide Programm.
    for kennung in ("deploy-integration", "deploy-live"):
        toml = TOML_PROGRAMM.replace("pruefungen", kennung)
        _schreiben(wurzel, kennung, toml, None, None)
        assert laden(wurzel, kennung).vorgabe_ausfuehrer == "programm"


# ----------------------------------------------------------------------------- Audit-Ebenen

EBENEN = ("db", "logik", "effizienz", "redundanz", "security", "slop")


def _audit(wurzel: Path) -> None:
    toml = TOML_KI.replace("plan-review", "audit")
    _schreiben(wurzel, "audit", toml, PROMPT, None)
    (wurzel / "audit" / "ebenen").mkdir()
    for e in EBENEN:
        (wurzel / "audit" / "ebenen" / f"{e}.md").write_text(f"Prüfpunkte {e}", encoding="utf-8")


def test_audit_hat_sechs_ebenen_und_je_ebene_einen_hash(wurzel: Path) -> None:
    _audit(wurzel)
    d = laden(wurzel, "audit")
    assert set(d.ebenen) == set(EBENEN)
    hashes = {d.hash_fuer(e) for e in EBENEN}
    assert len(hashes) == 6
    assert d.hash not in hashes


def test_audit_ebene_fehlt_ist_fehler(wurzel: Path) -> None:
    _audit(wurzel)
    (wurzel / "audit" / "ebenen" / "slop.md").unlink()
    assert _fehler(wurzel, "audit").feld == "ebenen"


def test_andere_schritte_haben_keine_ebenen(wurzel: Path) -> None:
    assert laden(wurzel, "plan-review").ebenen == {}
    assert laden(wurzel, "plan-review").hash_fuer(None) == laden(wurzel, "plan-review").hash
    with pytest.raises(KeyError):
        laden(wurzel, "plan-review").hash_fuer("db")


# ------------------------------------------------------------------- Projektüberschreibung


def _projekt(tmp_path: Path, toml: str | None = None, prompt: str | None = None) -> Path:
    p = tmp_path / "projekt"
    ziel = p / "plan-review"
    ziel.mkdir(parents=True)
    if toml is not None:
        (ziel / "schritt.toml").write_text(toml, encoding="utf-8")
    if prompt is not None:
        (ziel / "prompt.md").write_text(prompt, encoding="utf-8")
    return p


def test_projekt_ueberschreibt_erlaubte_felder_und_prompt(wurzel: Path, tmp_path: Path) -> None:
    basis = laden(wurzel, "plan-review")
    projekt = _projekt(
        tmp_path,
        '[modell]\nprofil = "schreiber"\ntemperatur = 0.3\n[lauf]\nzeitlimit_s = 60\n',
        "Eigener Prompt",
    )
    d = laden(wurzel, "plan-review", projekt=projekt)
    assert d.modell.profil == "schreiber" and d.modell.temperatur == 0.3
    assert d.lauf.zeitlimit_s == 60 and d.lauf.reparaturversuche == 2  # Rest bleibt
    assert d.prompt == "Eigener Prompt"
    assert d.quelle == "projekt"
    assert d.hash != basis.hash
    assert d.paket == basis.paket and d.blind == basis.blind  # nicht überschreibbar


def test_projekt_ohne_dateien_aendert_nichts(wurzel: Path, tmp_path: Path) -> None:
    basis = laden(wurzel, "plan-review")
    leer = tmp_path / "leer"
    leer.mkdir()
    d = laden(wurzel, "plan-review", projekt=leer)
    assert d == basis and d.quelle == "anwendung"


@pytest.mark.parametrize(
    "toml",
    [
        'zerlegung = "keine"',
        "blind = []",
        'ausfuehrer = ["ki"]',
        'titel = "x"',
        '[[paket]]\nquelle = "plan"',
        '[modell]\nprofil = "pruefer"\nfremd = 1',
        'vorgabe_ausfuehrer = "programm"',  # 03 erlaubt für plan-review nur ki und mensch
    ],
)
def test_projekt_darf_nur_erlaubte_felder_setzen(wurzel: Path, tmp_path: Path, toml: str) -> None:
    projekt = _projekt(tmp_path, toml)
    with pytest.raises(LadeFehler) as info:
        laden(wurzel, "plan-review", projekt=projekt)
    assert info.value.datei.endswith("schritt.toml")


def test_projekt_vorgabe_ausfuehrer_aus_erlaubten_arten(wurzel: Path, tmp_path: Path) -> None:
    d = laden(wurzel, "plan-review", projekt=_projekt(tmp_path, 'vorgabe_ausfuehrer = "mensch"'))
    assert d.vorgabe_ausfuehrer == "mensch"


def test_projekt_prompt_mit_unbekanntem_platzhalter(wurzel: Path, tmp_path: Path) -> None:
    with pytest.raises(LadeFehler):
        laden(wurzel, "plan-review", projekt=_projekt(tmp_path, None, "{{nix}}"))


def test_projekt_ebene_ueberschreiben(wurzel: Path, tmp_path: Path) -> None:
    _audit(wurzel)
    basis = laden(wurzel, "audit")
    p = tmp_path / "projekt"
    (p / "audit" / "ebenen").mkdir(parents=True)
    (p / "audit" / "ebenen" / "db.md").write_text("Eigene DB-Punkte", encoding="utf-8")
    d = laden(wurzel, "audit", projekt=p)
    assert d.ebenen["db"] == "Eigene DB-Punkte" and d.ebenen["slop"] == basis.ebenen["slop"]
    assert d.hash_fuer("db") != basis.hash_fuer("db")
    assert d.hash_fuer("slop") == basis.hash_fuer("slop")
    assert d.quelle == "projekt"


def test_projekt_unbekannte_ebene_ist_fehler(wurzel: Path, tmp_path: Path) -> None:
    _audit(wurzel)
    p = tmp_path / "projekt"
    (p / "audit" / "ebenen").mkdir(parents=True)
    (p / "audit" / "ebenen" / "wild.md").write_text("x", encoding="utf-8")
    with pytest.raises(LadeFehler) as info:
        laden(wurzel, "audit", projekt=p)
    assert info.value.feld == "ebenen"


def _toml_mit_quelle(quelle: str, blind: str) -> str:
    """`TOML_KI` mit genau einer Paketquelle und der gegebenen `blind`-Liste."""
    kopf, rest = TOML_KI.split("[[paket]]", 1)
    frage = rest[rest.index("[[frage]]") :]
    kopf = kopf.replace('blind = ["issue_text", "chat"]', f"blind = {blind}")
    return f'{kopf}[[paket]]\nquelle = "{quelle}"\n\n{frage}'


QUELLEN_ZEILEN = faelle("05-schrittdefinitionen.md", "## 3. Quellenkatalog")
QUELLEN_ZEILEN_ROH = zeilen("05-schrittdefinitionen.md", "## 3. Quellenkatalog")


@pytest.mark.parametrize("zeile", QUELLEN_ZEILEN)
def test_quelle_aus_dem_katalog(zeile: Zeile, wurzel: Path) -> None:
    """Jede Zeile der Tabelle 05 §3: Die Quelle steht im Katalog, eine Definition darf sie
    anfordern, `blind` schließt sie aus (Laden und Paketbau), und ihr Text kommt ins Paket."""
    name = zeile.name
    profil = Profil(eingabe_budget=2000, zeichen_je_token=4.0)
    if name == "antwort:<frage>":
        # Keine feste Quelle: gilt nur für eine frühere Frage desselben Schritts.
        assert name not in definition.QUELLENKATALOG
        zweite = (
            '\n[[frage]]\nkennung = "zweite"\ntext = "Noch eine"\n'
            'quellen = ["antwort:{}"]\nfelder = []\n'
        )
        _schreiben(wurzel, "plan-review", TOML_KI + zweite.format("radius"), PROMPT, None)
        assert laden(wurzel, "plan-review").fragen[1].quellen == (PaketQuelle("antwort:radius"),)
        _schreiben(wurzel, "plan-review", TOML_KI + zweite.format("spaeter"), PROMPT, None)
        with pytest.raises(LadeFehler):
            laden(wurzel, "plan-review")
        return
    assert name in definition.QUELLENKATALOG

    _schreiben(wurzel, "plan-review", _toml_mit_quelle(name, "[]"), PROMPT, None)
    d = laden(wurzel, "plan-review")
    assert d.paket == (PaketQuelle(name),)
    pakete = paket.zusammenstellen(d, profil, {name: f"Inhalt von {name}"})
    assert f"Inhalt von {name}" in "".join(p.als_markdown() for p in pakete)

    _schreiben(wurzel, "plan-review", _toml_mit_quelle(name, f'["{name}"]'), PROMPT, None)
    with pytest.raises(LadeFehler, match="blind"):
        laden(wurzel, "plan-review")
    with pytest.raises(PaketFehler, match="blinde Quelle"):
        paket.zusammenstellen(replace(d, blind=(name,)), profil, {name: "Inhalt"})


def test_quellenkatalog_hat_genau_die_festen_quellen_der_tabelle() -> None:
    namen = {z.name for z in QUELLEN_ZEILEN_ROH if z.name != "antwort:<frage>"}
    assert len(QUELLEN_ZEILEN_ROH) == 28
    assert namen == set(definition.QUELLENKATALOG)


def test_frage_darf_antwort_einer_frueheren_frage_nutzen(wurzel: Path) -> None:
    toml = (
        TOML_KI
        + '\n[[frage]]\nkennung = "zweite"\ntext = "Noch eine"\n'
        + 'quellen = ["antwort:radius"]\nfelder = []\n'
    )
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert laden(wurzel, "plan-review").fragen[1].quellen == (PaketQuelle("antwort:radius"),)


def test_frage_nimmt_tabellenform_mit_pflicht_und_max_token(wurzel: Path) -> None:
    toml = TOML_KI.replace(
        "quellen = []",
        'quellen = [{ quelle = "diff", pflicht = true, max_token = 500 }, "plan"]',
    )
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert laden(wurzel, "plan-review").fragen[0].quellen == (
        PaketQuelle("diff", True, 500),
        PaketQuelle("plan"),
    )


@pytest.mark.parametrize(
    ("eintrag", "feld"),
    [
        ('{ quelle = "diff", pflicht = "ja" }', "frage.quellen.pflicht"),
        ('{ quelle = "diff", max_token = 0 }', "frage.quellen.max_token"),
        ('{ quelle = "diff", extra = 1 }', "frage.quellen.extra"),
        ("{ pflicht = true }", "frage.quellen.quelle"),
        ('{ quelle = "gibtsnicht" }', "frage.quellen"),
        ('{ quelle = "antwort:spaeter" }', "frage.quellen"),
        ("5", "frage.quellen"),
    ],
)
def test_frage_lehnt_fehlerhafte_tabellenform_ab(wurzel: Path, eintrag: str, feld: str) -> None:
    toml = TOML_KI.replace("quellen = []", f"quellen = [{eintrag}]")
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert _fehler(wurzel).feld == feld


def test_frage_darf_keine_spaetere_antwort_nutzen(wurzel: Path) -> None:
    toml = TOML_KI.replace("quellen = []", 'quellen = ["antwort:zweite"]') + (
        '\n[[frage]]\nkennung = "zweite"\ntext = "Noch eine"\nquellen = []\nfelder = []\n'
    )
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert _fehler(wurzel).feld == "frage.quellen"


def test_felder_der_fragen_muessen_im_schema_stehen(wurzel: Path) -> None:
    toml = TOML_KI.replace("felder = []", 'felder = ["gibtsnicht"]')
    _schreiben(wurzel, "plan-review", toml, PROMPT, None)
    assert _fehler(wurzel).feld == "frage.felder"


def test_felder_teilen_sich_auf_fragen_auf(wurzel: Path) -> None:
    geteilt = TOML_KI.replace("felder = []", 'felder = ["a"]') + (
        '\n[[frage]]\nkennung = "zweite"\ntext = "Liste"\nquellen = []\nfelder = ["liste"]\n'
    )
    _schreiben(wurzel, "plan-review", geteilt, PROMPT, None)
    assert [f.felder for f in laden(wurzel, "plan-review").fragen] == [("a",), ("liste",)]


def test_feld_ohne_frage_ist_fehler(wurzel: Path) -> None:
    luecke = TOML_KI.replace("felder = []", 'felder = ["a"]') + (
        '\n[[frage]]\nkennung = "zweite"\ntext = "Nichts"\nquellen = []\nfelder = ["a"]\n'
    )
    _schreiben(wurzel, "plan-review", luecke, PROMPT, None)
    assert _fehler(wurzel).feld == "frage.felder"  # `liste` wird von keiner Frage gefüllt


def test_doppelte_frage_kennung_ist_fehler(wurzel: Path) -> None:
    doppelt = (
        TOML_KI + '\n[[frage]]\nkennung = "radius"\ntext = "Nochmal"\nquellen = []\nfelder = []\n'
    )
    _schreiben(wurzel, "plan-review", doppelt, PROMPT, None)
    assert _fehler(wurzel).feld == "frage.kennung"


def test_projekt_ebenen_nur_bei_audit(wurzel: Path, tmp_path: Path) -> None:
    p = tmp_path / "projekt"
    (p / "plan-review" / "ebenen").mkdir(parents=True)
    with pytest.raises(LadeFehler) as info:
        laden(wurzel, "plan-review", projekt=p)
    assert info.value.feld == "ebenen"


# ----------------------------------------------------------------- mitgelieferte Definitionen

WURZEL_REPO = Path(__file__).resolve().parents[2]
SCHRITTE = WURZEL_REPO / "schritte"
SCHEIN = WURZEL_REPO / "tests" / "hilfen" / "schein"

MITGELIEFERT = [
    "chat-nachricht",
    "chat-entwurf",
    "befund-linse",
    "triage",
    "erkundung",
    "planentwurf",
    "plan-review",
    "entscheidungen",
    "plankorrektur",
    "plan-freigabe",
    "umsetzung",
    "pruefungen",
    "audit",
    "diff-review",
    "befunde",
    "pull-request",
    "deploy-integration",
    "deploy-live",
    "rueckblick",
    "f-sammeln",
    "f-ursache",
    "f-wege",
    "f-validieren",
    "f-freigabe",
]
EBENEN_AUDIT = ["db", "logik", "effizienz", "redundanz", "security", "slop"]


def _rundenschema(werkzeuge: list[str]) -> dict[str, Any]:
    """Kopie des Rundenschemas aus 06 Abschnitt 4 (Modus lesen: nur drei Werkzeuge)."""
    nullbar = {"type": ["string", "null"]}
    zahl = {"type": ["integer", "null"]}
    felder = {
        "pfad": nullbar,
        "ab_zeile": zahl,
        "zeilen": zahl,
        "muster": nullbar,
        "alt": nullbar,
        "neu": nullbar,
        "befehl": nullbar,
        "befehlsargumente": {"type": ["array", "null"], "items": {"type": "string"}},
        "zusammenfassung": nullbar,
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["ueberlegung", "werkzeug", "argumente"],
        "properties": {
            "ueberlegung": {"type": "string", "maxLength": 600},
            "werkzeug": {"enum": werkzeuge},
            "argumente": {
                "type": "object",
                "additionalProperties": False,
                "required": list(felder),
                "properties": felder,
            },
        },
    }


RUNDEN = {
    "umsetzung": _rundenschema(["lesen", "suchen", "aendern", "ausfuehren", "fertig"]),
    "chat-nachricht": _rundenschema(["lesen", "suchen", "antworten"]),
}


def test_ordner_von_schritte_sind_genau_die_24_aus_05() -> None:
    ordner = sorted(p.name for p in SCHRITTE.iterdir() if p.is_dir() and p.name != "_gemeinsam")
    assert ordner == sorted(MITGELIEFERT)
    assert len(MITGELIEFERT) == 24
    for datei in ("rahmen.md", "befund.schema.json", "plan.schema.json"):
        assert (SCHRITTE / "_gemeinsam" / datei).is_file()


@pytest.mark.parametrize("kennung", MITGELIEFERT)
def test_mitgelieferte_definition_laedt(kennung: str) -> None:
    d = laden(SCHRITTE, kennung)
    assert d.kennung == kennung
    assert d.quelle == "anwendung"
    assert schema.streng_pruefen(d.schema) == []
    assert d.hash.startswith("sha256:")
    if "ki" in d.ausfuehrer:
        assert d.prompt.strip()
        assert d.paket
    else:
        assert d.paket == () and d.modell is None


def test_mitgelieferte_fragen_nennen_ihre_pflichtquellen() -> None:
    linse = laden(SCHRITTE, "befund-linse").fragen
    assert [f.quellen[0] for f in linse] == [PaketQuelle("befund", pflicht=True)] * 3
    assert [f.quellen[1].quelle for f in linse] == [
        "dateien_aus_diff",
        "absichtsbelege",
        "konsumenten",
    ]
    erkundung = laden(SCHRITTE, "erkundung").fragen
    assert [f.quellen[0] for f in erkundung] == [PaketQuelle("issue_text", pflicht=True)] * 2
    # Kernplan A4p-3 (3), iv-b:23: `bewertung` stützt sich nur auf die Suchtreffer (A265).
    assert erkundung[1].quellen[1] == PaketQuelle("treffer_suche", pflicht=True)
    assert (
        PaketQuelle("treffer_suche", pflicht=False, max_token=6000)
        in laden(SCHRITTE, "erkundung").paket
    )


def test_umsetzung_befunde_und_pruefergebnisse_sind_pflichtquellen() -> None:
    """Kernplan A4p-3 (4), iv-b:54 (A266): im Erstlauf liefert die Brücke beide als `""`."""
    pflicht = {q.quelle for q in laden(SCHRITTE, "umsetzung").paket if q.pflicht}
    assert {"befunde_belegt", "pruefergebnisse"} <= pflicht


def test_nur_umsetzung_und_chat_nachricht_haben_eine_schleife() -> None:
    mit = {k for k in MITGELIEFERT if laden(SCHRITTE, k).schleife is not None}
    assert mit == {"umsetzung", "chat-nachricht"}


def test_audit_liefert_alle_sechs_ebenen_mit_eigenem_hash() -> None:
    d = laden(SCHRITTE, "audit")
    assert sorted(d.ebenen) == sorted(EBENEN_AUDIT)
    assert len({d.hash_fuer(e) for e in EBENEN_AUDIT}) == 6


def test_blinde_schritte_sind_blind_wie_in_05() -> None:
    assert set(laden(SCHRITTE, "plan-review").blind) == {
        "issue_text",
        "chat",
        "erkundung",
        "autor_urteil",
    }
    for kennung in ("audit", "diff-review", "befund-linse"):
        assert set(laden(SCHRITTE, kennung).blind) == {
            "issue_text",
            "chat",
            "plan",
            "erkundung",
            "autor_urteil",
        }


@pytest.mark.parametrize("kennung", MITGELIEFERT)
def test_prompts_enthalten_keine_betreiberdaten(kennung: str) -> None:
    texte = [p.read_text(encoding="utf-8") for p in (SCHRITTE / kennung).rglob("*.md")]
    texte += [(SCHRITTE / kennung / "schritt.toml").read_text(encoding="utf-8")]
    for text in texte:
        assert "://" not in text
        assert "chat/completions" not in text
        assert not re.search(r"\b[\w.-]+@[\w-]+\.[a-z]{2,}\b", text)


# --------------------------------------------------------------------------- Schein-Antworten


def _schein_dateien() -> list[tuple[str, str]]:
    paare: list[tuple[str, str]] = []
    for kennung in MITGELIEFERT:
        for datei in sorted((SCHEIN / kennung).glob("*.json")):
            if not datei.name.startswith("folge"):
                paare.append((kennung, datei.name))
    return paare


def _schema_zu(kennung: str, dateiname: str) -> dict[str, Any]:
    d = laden(SCHRITTE, kennung)
    name = dateiname.split(".")[0]
    for frage in d.fragen:
        if frage.kennung == name:
            return schema.teilschema(d.schema, list(frage.felder)) if frage.felder else d.schema
    return d.schema


@pytest.mark.parametrize(("kennung", "dateiname"), _schein_dateien())
def test_schein_antwort_passt_zum_schema(kennung: str, dateiname: str) -> None:
    wert = json.loads((SCHEIN / kennung / dateiname).read_text(encoding="utf-8"))
    assert schema.validieren(_schema_zu(kennung, dateiname), wert) == []


@pytest.mark.parametrize("kennung", MITGELIEFERT)
def test_jede_definition_hat_die_noetigen_schein_dateien(kennung: str) -> None:
    d = laden(SCHRITTE, kennung)
    if kennung == "audit":
        namen = EBENEN_AUDIT
    elif d.fragen:
        namen = [f.kennung for f in d.fragen]
    else:
        namen = ["antwort"]
    for name in namen:
        assert (SCHEIN / kennung / f"{name}.json").is_file(), name


def test_fall_bekannter_fehler_hat_befund_mit_programmpruefung() -> None:
    wert = json.loads(
        (SCHEIN / "diff-review" / "wirkung.bekannter-fehler.json").read_text(encoding="utf-8")
    )
    assert wert["befunde"][0]["pruefung"] is not None


def test_fall_gewollt_der_ursache() -> None:
    wert = json.loads((SCHEIN / "f-ursache" / "antwort.gewollt.json").read_text(encoding="utf-8"))
    assert wert["absicht"] == "gewollt" and wert["gewaehlt"] is None


@pytest.mark.parametrize("kennung", ["umsetzung", "chat-nachricht"])
def test_folge_besteht_aus_gueltigen_runden(kennung: str) -> None:
    runden = json.loads((SCHEIN / kennung / "folge.json").read_text(encoding="utf-8"))
    assert isinstance(runden, list) and runden
    for runde in runden:
        assert schema.validieren(RUNDEN[kennung], runde) == []
