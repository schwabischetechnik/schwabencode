"""Kommentar: Maschinenblock, lesbarer Teil, Plan als Markdown (docs/spec/04 §5, 05 §8)."""

import json
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern import kommentar
from schwabencode_kern.kommentar import KUERZUNG, MAX_BLOCK, MAX_LESBAR

json_wert = st.recursive(
    st.none() | st.booleans() | st.integers(-(10**9), 10**9) | st.text(max_size=40),
    lambda kinder: st.lists(kinder, max_size=4) | st.dictionaries(st.text(max_size=8), kinder),
    max_leaves=12,
)
daten_st = st.dictionaries(st.text(max_size=8), json_wert, max_size=6)


@given(daten_st, st.text(max_size=200))
def test_lesen_erzeugen_ist_die_identitaet(daten: dict[str, Any], lesbar: str) -> None:
    text = kommentar.erzeugen(kopf="### Schritt 4", lesbar=lesbar, daten=daten)
    block = kommentar.lesen(text)
    assert block is not None and block.daten == daten


@given(st.text(alphabet="-> <!a\n-", max_size=60))
def test_bindestriche_in_den_daten_beenden_den_kommentar_nicht(wert: str) -> None:
    text = kommentar.erzeugen(kopf="k", lesbar="", daten={"x": wert, "y": "-->"})
    inneres = text.split("<!-- schwabencode:v1\n", 1)[1].rsplit("\n-->", 1)[0]
    assert "--" not in inneres
    block = kommentar.lesen(text)
    assert block is not None and block.daten == {"x": wert, "y": "-->"}


def test_block_ist_sortiert_ohne_leerzeichen_und_eine_zeile() -> None:
    text = kommentar.erzeugen(kopf="k", lesbar="l", daten={"b": 1, "a": "ä"})
    assert text.endswith('<!-- schwabencode:v1\n{"a":"ä","b":1}\n-->')


def test_zwei_bindestriche_werden_maskiert() -> None:
    text = kommentar.erzeugen(kopf="k", lesbar="", daten={"a": "x--y---z-"})
    # Jeder Bindestrich in einer Folge ab zwei wird maskiert, ein einzelner bleibt.
    assert 'x\\u002d\\u002dy\\u002d\\u002d\\u002dz-"' in text


def test_aufbau_mit_erwaehnung_und_link() -> None:
    text = kommentar.erzeugen(
        kopf="### Schritt 4 · Kalter Plan-Review · Runde 1 · angenommen",
        ausgefuehrt="**Ausgeführt von:** KI",
        lesbar="Alles gut.",
        erwaehnung="@berta: Bitte Entscheidungen treffen.",
        link="https://sc.example.org/p/x/a/1/lauf/2",
        daten={"lauf": 2},
    )
    zeilen = text.split("\n\n")
    assert zeilen[0].startswith("### Schritt 4")
    assert "**Ausgeführt von:** KI" in zeilen[1]
    assert "@berta: Bitte Entscheidungen treffen." in text
    assert "[In Schwabencode ansehen](https://sc.example.org/p/x/a/1/lauf/2)" in text


def test_zu_grosse_ausgabe_wird_ausgelassen() -> None:
    gross = {"lauf": 3, "ausgabe": {"text": "x" * (MAX_BLOCK + 10)}}
    text = kommentar.erzeugen(kopf="k", lesbar="", daten=gross)
    block = kommentar.lesen(text)
    assert block is not None
    assert block.daten == {"lauf": 3, "ausgabe": {"ausgelassen": True}}


def test_kleine_ausgabe_bleibt() -> None:
    text = kommentar.erzeugen(kopf="k", lesbar="", daten={"ausgabe": {"a": 1}})
    block = kommentar.lesen(text)
    assert block is not None and block.daten["ausgabe"] == {"a": 1}


def test_lesen_ohne_block_oder_mit_kaputtem_block() -> None:
    assert kommentar.lesen("") is None
    assert kommentar.lesen("Hallo\n\nnur ein Mensch") is None
    assert kommentar.lesen("<!-- schwabencode:v1\n{kaputt\n-->") is None
    assert kommentar.lesen("<!-- schwabencode:v1\n[1,2]\n-->") is None
    assert kommentar.lesen("<!-- schwabencode:v2\n{}\n-->") is None
    assert kommentar.lesen("<!-- schwabencode:v1\n{}\n--> danach Text") is None


def test_lesen_verwirrt_sich_nicht_an_einer_marke_im_text() -> None:
    marke = '<!-- schwabencode:v1\n{"falsch":1}\n-->\n\nText\n\n'
    text = marke + kommentar.erzeugen(kopf="k", lesbar="", daten={"richtig": 1})
    block = kommentar.lesen(text)
    assert block is not None and block.daten == {"richtig": 1}


def test_lesen_toleriert_nachlaufenden_leerraum() -> None:
    text = kommentar.erzeugen(kopf="k", lesbar="", daten={"a": 1}) + "\n\n"
    block = kommentar.lesen(text)
    assert block is not None and block.daten == {"a": 1}


def test_hinweis_block_ohne_stand() -> None:
    daten = {"hinweis": "pausiert", "von": "anna", "grund": "Urlaub"}
    block = kommentar.lesen(kommentar.erzeugen(kopf="### Hinweis", lesbar="Pausiert.", daten=daten))
    assert block is not None and block.daten == daten


# ----------------------------------------------------------------------------- lesbarer Teil

BEFUND = {
    "art": "logikfehler",
    "schwere": "kritisch",
    "datei": "src/a.py",
    "zeile": 7,
    "titel": "Division durch null",
    "stelle": "x / y",
    "folge": "y = 0 → Absturz",
    "vorschlag": "y prüfen",
    "pruefung": None,
}


def test_lesbar_zusammenfassung_hoechstens_drei_saetze() -> None:
    ausgabe = {"zusammenfassung": "Eins. Zwei! Drei? Vier. Fünf.", "befunde": []}
    text = kommentar.lesbar("audit", ausgabe)
    assert text.startswith("Eins. Zwei! Drei?")
    assert "Vier" not in text


def test_lesbar_befund_zeile_mit_status_folge_und_vorschlag() -> None:
    ausgabe = {"zusammenfassung": "Ein Fund.", "befunde": [BEFUND]}
    text = kommentar.lesbar("audit", ausgabe, {0: "belegt"})
    assert "- **[kritisch · belegt]** src/a.py:7: Division durch null" in text
    assert "  - Folge: y = 0 → Absturz" in text
    assert "  - Vorschlag: y prüfen" in text


def test_lesbar_befund_ohne_datei_und_ohne_zeile() -> None:
    ohne = {**BEFUND, "datei": None, "zeile": None, "schwere": "warnung"}
    mit_datei = {**BEFUND, "zeile": None}
    text = kommentar.lesbar("audit", {"befunde": [ohne, mit_datei]})
    assert "- **[warnung · vermutet]** Division durch null" in text
    assert "- **[kritisch · vermutet]** src/a.py: Division durch null" in text


def test_lesbar_zeigt_je_wahl_entscheider_und_grund() -> None:
    # Drei Befunde, je Wahl einer (03 §6): beheben, gewollt, annehmen.
    ausgabe = {"befunde": [{**BEFUND, "titel": f"T{i}"} for i in range(3)]}
    text = kommentar.lesbar(
        "audit",
        ausgabe,
        {0: "belegt", 1: "gewollt", 2: "angenommen"},
        gruende={0: "", 1: "g1", 2: "g2"},
        entschieden_von={0: "anna", 1: "berta", 2: "carla"},
    )
    assert "[kritisch · belegt]** src/a.py:7: T0\n" in text
    assert "  - Entschieden von anna\n" in text
    assert "[kritisch · gewollt]** src/a.py:7: T1" in text
    assert "  - Entschieden von berta: g1" in text
    assert "[kritisch · angenommen]** src/a.py:7: T2" in text
    assert text.endswith("  - Entschieden von carla: g2")


def test_lesbar_ohne_entscheider_hat_keine_entscheidungszeile() -> None:
    assert "Entschieden" not in kommentar.lesbar("audit", {"befunde": [BEFUND]}, {0: "belegt"})


def test_lesen_liest_hinweis_block_mit_wahl_und_fingerabdruck() -> None:
    daten = {
        "hinweis": "befund_entschieden",
        "von": "anna",
        "grund": "g",
        "wahl": "gewollt",
        "fingerabdruck": "ab12",
        "stand": {"klasse": "normal"},
    }
    text = kommentar.erzeugen(kopf="### Hinweis", lesbar="", daten=daten)
    block = kommentar.lesen(text)
    assert block is not None
    assert block.daten["wahl"] == "gewollt" and block.daten["fingerabdruck"] == "ab12"
    assert block.daten == daten


def test_lesbar_ohne_befunde_sagt_es() -> None:
    assert "Keine Befunde." in kommentar.lesbar("audit", {"befunde": []})


def test_lesbar_ist_hoechstens_6000_zeichen_und_sagt_gekuerzt() -> None:
    viele = [{**BEFUND, "titel": f"Titel {i}", "folge": "f" * 300} for i in range(100)]
    text = kommentar.lesbar("audit", {"befunde": viele})
    assert len(text) <= MAX_LESBAR
    assert text.endswith(KUERZUNG)


def test_lesbar_kuerzt_nicht_ohne_not() -> None:
    assert KUERZUNG not in kommentar.lesbar("audit", {"befunde": [BEFUND]})


def test_lesbar_ohne_bekannte_felder_ist_leer_aber_kein_fehler() -> None:
    assert kommentar.lesbar("audit", {}) == ""


@given(st.lists(st.text(min_size=1, max_size=400), max_size=60))
def test_lesbar_ueberschreitet_nie_die_grenze(titel: list[str]) -> None:
    befunde = [{**BEFUND, "titel": t, "folge": t * 3} for t in titel]
    assert len(kommentar.lesbar("audit", {"zusammenfassung": "A. " * 500, "befunde": befunde})) <= (
        MAX_LESBAR
    )


# ----------------------------------------------------------------------------- Plan

PLAN: dict[str, Any] = {
    "ziel": "Das Ziel in einem Absatz.",
    "nicht_teil": ["Kein Umbau der Anmeldung"],
    "mechanismus_heute": {
        "beschreibung": "So läuft es heute.",
        "fundstellen": [{"datei": "src/a.py", "zeile": 3}],
        "urteil": "folgen",
        "grund": "passt",
    },
    "behauptungen": [
        {
            "text": "Die Datei existiert",
            "pruefung": {
                "art": "datei_vorhanden",
                "pfad": "src/a.py",
                "muster": "",
                "erwartet": None,
            },
        }
    ],
    "schritte": [
        {
            "nr": 1,
            "art": "test",
            "ziel": "Test zuerst",
            "dateien": ["tests/a.py"],
            "aenderung": "Test schreiben",
            "beweis": {"befehl": "pruefen", "argumente": ["tests/a.py"], "erwartet": "rot"},
        }
    ],
    "akzeptanzkriterien": [
        {"nr": 1, "text": "Es läuft", "beweis": None},
        {
            "nr": 2,
            "text": "Tests grün",
            "beweis": {"befehl": "pruefen", "argumente": [], "erwartet": "gruen"},
        },
    ],
    "offene_entscheidungen": [
        {
            "nr": 1,
            "frage": "Welche Form?",
            "warum": "Beides geht",
            "optionen": [{"titel": "A", "folge": "schnell"}, {"titel": "B", "folge": "sauber"}],
            "empfehlung": "B",
            "begruendung": "stabiler",
        }
    ],
    "risiken": ["Zeitnot"],
    "sperrliste": ["datenbank"],
}


def test_plan_als_markdown_enthaelt_alle_abschnitte() -> None:
    md = kommentar.plan_als_markdown(PLAN)
    for erwartet in (
        "**Ziel:** Das Ziel in einem Absatz.",
        "Kein Umbau der Anmeldung",
        "So läuft es heute.",
        "`src/a.py:3`",
        "Die Datei existiert",
        "1. **[test]** Test zuerst",
        "`pruefen tests/a.py`",
        "erwartet rot",
        "prüft ein Mensch",
        "Welche Form?",
        "Empfehlung: B",
        "Zeitnot",
        "datenbank",
    ):
        assert erwartet in md, erwartet


def test_plan_als_markdown_ohne_mechanismus_und_leere_listen() -> None:
    plan = {**PLAN, "mechanismus_heute": None, "nicht_teil": [], "risiken": [], "sperrliste": []}
    md = kommentar.plan_als_markdown(plan)
    assert "Mechanismus heute" not in md
    assert "Risiken" not in md and "Sperrliste" not in md


def test_plan_als_markdown_ist_deterministisch_und_laesst_sich_als_json_nicht_veraendern() -> None:
    vorher = json.dumps(PLAN, sort_keys=True)
    assert kommentar.plan_als_markdown(PLAN) == kommentar.plan_als_markdown(PLAN)
    assert json.dumps(PLAN, sort_keys=True) == vorher
