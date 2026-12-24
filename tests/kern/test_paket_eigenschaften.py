"""Eingabepaket: Budget, Pflichtquellen, Blind-Regel, Teilen (docs/spec/05 §4, R11)."""

import hashlib
import json
from collections.abc import Sequence

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from schwabencode_kern import paket
from schwabencode_kern.definition import (
    Budget,
    Definition,
    Frage,
    LaufGrenzen,
    PaketQuelle,
)
from schwabencode_kern.paket import PaketFehler, Profil

PROFIL = Profil(eingabe_budget=1000, zeichen_je_token=4.0)


def _d(
    quellen: Sequence[PaketQuelle],
    *,
    ueberlauf: str = "kuerzen",
    blind: tuple[str, ...] = (),
    prompt: str = "Prompt",
    eingabe_token: int = 0,
) -> Definition:
    return Definition(
        kennung="x",
        version=1,
        titel="X",
        ausfuehrer=frozenset({"ki"}),
        vorgabe_ausfuehrer="ki",
        lauf=LaufGrenzen(60, 1, 2),
        prompt=prompt,
        schema={},
        hash="sha256:0",
        quelle="anwendung",
        ueberlauf=ueberlauf,
        blind=blind,
        budget=Budget(eingabe_token, 0),
        paket=tuple(quellen),
    )


def _einzel(ergebnis: list[paket.Paket]) -> paket.Paket:
    assert len(ergebnis) == 1 and ergebnis[0].teil is None
    return ergebnis[0]


# ----------------------------------------------------------------------------- Grundverhalten


def test_schaetzung_rundet_auf() -> None:
    assert paket.schaetzen("", 4.0) == 0
    assert paket.schaetzen("abcd", 4.0) == 1
    assert paket.schaetzen("abcde", 4.0) == 2


def test_reihenfolge_und_markdown() -> None:
    d = _d([PaketQuelle("plan", pflicht=True), PaketQuelle("diff")])
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"diff": "D", "plan": "P"}))
    assert [q.name for q in p.quellen] == ["plan", "diff"]
    assert p.als_markdown() == "## plan\n\nP\n\n## diff\n\nD"
    assert not p.gekuerzt


def test_leere_nicht_pflichtquelle_entfaellt_leere_pflichtquelle_bleibt() -> None:
    d = _d([PaketQuelle("plan", pflicht=True), PaketQuelle("diff")])
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "", "diff": ""}))
    assert [q.name for q in p.quellen] == ["plan"]


def test_fehlende_pflichtquelle_ist_fehler_fehlende_andere_nicht() -> None:
    d = _d([PaketQuelle("plan", pflicht=True), PaketQuelle("diff")])
    with pytest.raises(PaketFehler, match="plan"):
        paket.zusammenstellen(d, PROFIL, {"diff": "x"})
    assert paket.zusammenstellen(_d([PaketQuelle("diff")]), PROFIL, {})[0].quellen == ()


def test_max_token_deckelt_eine_quelle_mit_vermerk() -> None:
    d = _d([PaketQuelle("diff", max_token=10)])
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"diff": "z" * 500}))
    text = p.quellen[0].text
    assert len(text) <= 40 and p.quellen[0].gekuerzt
    assert text.endswith("Zeichen gezeigt]") and "von 500 Zeichen" in text


def test_budget_der_definition_geht_vor_dem_des_profils() -> None:
    d = _d([PaketQuelle("a", pflicht=True)], eingabe_token=50, prompt="")
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"a": "x" * 5000}))
    assert len(p.als_markdown()) <= 200


def test_systemnachricht_und_frage_werden_vom_budget_abgezogen() -> None:
    """05 §4.1: abgezogen wird die ganze Systemnachricht (Rahmen, Prompt, Frage, Prüfpunkte),
    die der Ausführer fertig hereinreicht (Kernplan A4p-1, A259)."""
    d = _d([PaketQuelle("a", pflicht=True)], eingabe_token=100, prompt="p" * 200)
    roh = {"a": "x" * 5000}
    p = _einzel(paket.zusammenstellen(d, PROFIL, roh, system="r" * 100 + "p" * 100))
    assert (100 - 50 - 4) * 4 < len(p.als_markdown()) <= (100 - 50) * 4
    frage = Frage("f", "q" * 80, (), ())
    p2 = _einzel(paket.zusammenstellen(d, PROFIL, roh, frage, "s" * 200 + "q" * 80))
    assert len(p2.als_markdown()) <= (100 - 50 - 20) * 4 and p2.frage == "f"
    # Der Prompt der Definition zählt nicht ein zweites Mal: ohne Systemtext bleibt das Budget.
    p3 = _einzel(paket.zusammenstellen(d, PROFIL, roh))
    assert (100 - 50) * 4 < len(p3.als_markdown()) <= 100 * 4


def test_gegenprobe_pflicht_zu_gross_nicht_pflicht_faellt_ganz_weg() -> None:
    """Gegenprobe iv-a:30 (a), Lesart Leitstand 17:25: passen die Pflichtquellen allein nicht,
    fällt jede Nicht-Pflichtquelle weg, und die letzte Pflichtquelle wird am Ende gekürzt."""
    d = _d([PaketQuelle("a", pflicht=True), PaketQuelle("b")], eingabe_token=50, prompt="")
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"a": "A" * 400, "b": "B" * 10}))
    assert [q.name for q in p.quellen] == ["a"]
    assert p.quellen[0].gekuerzt and p.quellen[0].text.endswith("Zeichen gezeigt]")
    assert len(p.als_markdown()) <= 200


def test_nicht_pflichtquellen_gehen_von_hinten_zuerst() -> None:
    d = _d(
        [
            PaketQuelle("a", pflicht=True),
            PaketQuelle("b"),
            PaketQuelle("c"),
        ],
        eingabe_token=30,  # 120 Zeichen: alle drei brauchen 122, ohne `c` reicht es
        prompt="",
    )
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"a": "A" * 20, "b": "B" * 60, "c": "C" * 20}))
    assert [q.name for q in p.quellen] == ["a", "b"]
    assert not p.gekuerzt


def test_nicht_pflichtquelle_bekommt_den_rest_des_budgets_statt_ganz_zu_fehlen() -> None:
    d = _d(
        [PaketQuelle("a", pflicht=True), PaketQuelle("b")],
        eingabe_token=50,  # 200 Zeichen: a braucht 25, von b bleibt Platz für einen Ausschnitt
        prompt="",
    )
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"a": "A" * 20, "b": "B" * 400}))
    assert [q.name for q in p.quellen] == ["a", "b"]
    a, b = p.quellen
    assert not a.gekuerzt and b.gekuerzt and b.text.startswith("B")
    assert b.text.endswith("Zeichen gezeigt]") and "von 400 Zeichen" in b.text
    assert len(p.als_markdown()) <= 200


def test_danach_wird_die_letzte_pflichtquelle_am_ende_gekuerzt() -> None:
    d = _d(
        [PaketQuelle("a", pflicht=True), PaketQuelle("b", pflicht=True)],
        eingabe_token=50,
        prompt="",
    )
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"a": "A" * 40, "b": "B" * 400}))
    a, b = p.quellen
    assert a.text == "A" * 40 and not a.gekuerzt
    assert b.gekuerzt and b.text.startswith("B")
    assert len(p.als_markdown()) <= 200


def test_budget_kleiner_als_die_ueberschriften_ist_fehler() -> None:
    d = _d([PaketQuelle("a", pflicht=True)], eingabe_token=1, prompt="")
    with pytest.raises(PaketFehler, match="Budget"):
        paket.zusammenstellen(d, PROFIL, {"a": "x"})


def test_blinde_quelle_wird_abgewiesen() -> None:
    d = _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("autor_urteil")], blind=("autor_urteil",)
    )
    with pytest.raises(PaketFehler, match="autor_urteil"):
        paket.zusammenstellen(d, PROFIL, {"plan": "p", "autor_urteil": "ist gut"})


def test_frage_mit_eigenen_quellen() -> None:
    d = _d([PaketQuelle("plan", pflicht=True)])
    frage = Frage("f", "?", (PaketQuelle("diff"),), ())
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "p", "diff": "d"}, frage))
    assert [q.name for q in p.quellen] == ["diff"]


def test_pflicht_und_deckel_der_frage_gelten() -> None:
    d = _d([PaketQuelle("plan")])
    frage = Frage("f", "?", (PaketQuelle("diff", pflicht=True, max_token=2),), ())
    with pytest.raises(PaketFehler, match="diff"):
        paket.zusammenstellen(d, PROFIL, {"plan": "p"}, frage)
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"diff": "d" * 400}, frage))
    assert p.quellen[0].gekuerzt and len(p.quellen[0].text) < 400


def test_json_und_hash() -> None:
    d = _d([PaketQuelle("plan", pflicht=True)])
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "ä"}))
    assert json.loads(p.als_json()) == {
        "quellen": [{"name": "plan", "text": "ä", "gekuerzt": False}],
        "frage": None,
        "teil": None,
    }
    assert (
        p.als_json()
        == '{"frage":null,"quellen":[{"gekuerzt":false,"name":"plan","text":"ä"}],"teil":null}'
    )
    assert p.eingabe_hash == "sha256:" + hashlib.sha256(p.als_json().encode()).hexdigest()
    p2 = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "b"}))
    assert p2.eingabe_hash != p.eingabe_hash


# ----------------------------------------------------------------------------- Teilen


def _teilen_d(**kw: int) -> Definition:
    return _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("dateien")],
        ueberlauf="teilen",
        prompt="",
        eingabe_token=kw.get("token", 60),
    )


def test_teilen_verteilt_stuecke_und_wiederholt_feste_quellen() -> None:
    d = _teilen_d()
    stuecke = [f"datei{i}:" + "x" * 50 for i in range(6)]
    teile = paket.zusammenstellen(d, PROFIL, {"plan": "P", "dateien": stuecke})
    assert len(teile) > 1
    assert [t.teil for t in teile] == list(range(1, len(teile) + 1))
    gesehen: list[str] = []
    for t in teile:
        assert len(t.als_markdown()) <= 240
        assert t.quellen[0].name == "plan" and t.quellen[0].text == "P"
        gesehen += t.quellen[1].text.split("\n\n")
    assert gesehen == stuecke  # nichts verloren, Reihenfolge gewahrt, nichts gekürzt


def test_teilen_ein_zu_grosses_stueck_ohne_zeilenbezug_wird_am_ende_gekuerzt() -> None:
    """Ohne relevante Zeilen bleibt die Zeichenmarke (A261)."""
    d = _teilen_d()
    teile = paket.zusammenstellen(d, PROFIL, {"plan": "P", "dateien": ["y" * 2000, "kurz"]})
    assert teile[0].quellen[1].gekuerzt
    assert teile[0].quellen[1].text.endswith("Zeichen gezeigt]")
    assert all(len(t.als_markdown()) <= 240 for t in teile)
    assert any("kurz" in t.quellen[-1].text for t in teile)


def _diff(beginn: int, zeile: str) -> str:
    return f"--- a/m.py\n+++ b/m.py\n@@ -{beginn},1 +{beginn},1 @@\n-alt\n+{zeile}"


def test_teilen_haelt_diff_und_dateiinhalt_einer_gruppe_zusammen() -> None:
    """05 §4.5: Gruppe i sind die i-ten Stücke aller Folgen-Quellen (A260); keine Gruppe wird
    auf zwei Teile verteilt."""
    d = _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("diff"), PaketQuelle("dateien_aus_diff")],
        ueberlauf="teilen",
        prompt="",
        eingabe_token=80,
    )
    diffs = [_diff(1, f"neu{i}") for i in range(4)]
    dateien = [f"inhalt{i}:" + "x" * 60 for i in range(4)]
    teile = paket.zusammenstellen(
        d, PROFIL, {"plan": "P", "diff": diffs, "dateien_aus_diff": dateien}
    )
    assert len(teile) > 1
    gesehen_diff: list[str] = []
    gesehen_datei: list[str] = []
    for t in teile:
        assert len(t.als_markdown()) <= 320
        q = {x.name: x.text.split("\n\n") for x in t.quellen}
        nummern_diff = [s.rsplit("neu", 1)[1] for s in q["diff"]]
        nummern_datei = [s.split(":")[0].removeprefix("inhalt") for s in q["dateien_aus_diff"]]
        assert nummern_diff == nummern_datei  # dieselben Gruppen im selben Teil
        gesehen_diff += q["diff"]
        gesehen_datei += q["dateien_aus_diff"]
    assert gesehen_diff == diffs and gesehen_datei == dateien


def test_teilen_eine_zu_grosse_datei_wird_ausschnittweise_gezeigt() -> None:
    """05 §4.5 und §3: ±40 Zeilen um die Zeilen, die der Diff der Gruppe berührt, dazwischen
    die Marke `[… Zeilen a–b ausgelassen …]`; `gekuerzt` ist gesetzt."""
    d = _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("diff"), PaketQuelle("dateien_aus_diff")],
        ueberlauf="teilen",
        prompt="",
        eingabe_token=800,
    )

    def zeile(i: int) -> str:
        return f"zeile {i:04d} " + "x" * 20

    datei = "\n".join(zeile(i) for i in range(1, 301))
    teile = paket.zusammenstellen(
        d, PROFIL, {"plan": "P", "diff": [_diff(150, zeile(150))], "dateien_aus_diff": [datei]}
    )
    t = _einzel(teile)
    inhalt = t.quellen[2]
    assert inhalt.gekuerzt and t.gekuerzt and not t.quellen[1].gekuerzt
    zeilen = inhalt.text.split("\n")
    assert zeilen[0] == "[… Zeilen 1–109 ausgelassen …]"
    assert zeilen[1:-1] == [zeile(i) for i in range(110, 191)]
    assert zeilen[-1] == "[… Zeilen 191–300 ausgelassen …]"
    assert len(t.als_markdown()) <= 3200


def test_ausschnitt_zeigt_40_zeilen_umgebung_und_fasst_luecken_zusammen() -> None:
    text = "\n".join(f"z{i}" for i in range(1, 201))
    aus = paket.ausschnitt(text, [10, 150]).split("\n")
    assert aus[:50] == [f"z{i}" for i in range(1, 51)]
    assert aus[50] == "[… Zeilen 51–109 ausgelassen …]"
    assert aus[51:] == [f"z{i}" for i in range(110, 191)] + ["[… Zeilen 191–200 ausgelassen …]"]
    assert paket.ausschnitt(text, []) == text  # ohne Zeilenbezug unverändert
    assert paket.ausschnitt(text, [500]) == text
    assert paket.ausschnitt("a\nb", [1]) == "a\nb"  # nichts ausgelassen


def test_relevante_zeilen_aus_dem_diff_der_gruppe() -> None:
    diff = "--- a/x\n+++ b/x\n@@ -3,2 +3,3 @@\n a\n-b\n+c\n+d\n\n@@ -20 +21 @@\n-e\n+f"
    rel = paket._relevante_zeilen({"diff": diff, "datei": "x"})
    assert rel["datei"] == [3, 4, 5, 21]
    assert rel["diff"] == [5, 6, 7, 10, 11]  # nur +/-, nicht +++/---, nicht die Leerzeile
    assert paket._relevante_zeilen({"datei": "ohne diff"}) == {"datei": []}


def test_teilen_passt_alles_ins_budget_gibt_es_ein_paket_ohne_teilnummer() -> None:
    d = _teilen_d(token=500)
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "P", "dateien": ["a", "b"]}))
    assert p.quellen[1].text == "a\n\nb"


def test_teilen_ohne_folgenquelle_ist_ein_paket() -> None:
    d = _teilen_d(token=500)
    p = _einzel(paket.zusammenstellen(d, PROFIL, {"plan": "P"}))
    assert [q.name for q in p.quellen] == ["plan"]


def test_teilen_blind_wird_auch_hier_geprueft() -> None:
    d = _d(
        [PaketQuelle("plan", pflicht=True), PaketQuelle("autor_urteil")],
        ueberlauf="teilen",
        blind=("autor_urteil",),
    )
    with pytest.raises(PaketFehler):
        paket.zusammenstellen(d, PROFIL, {"plan": "p", "autor_urteil": ["x"]})


def test_teilen_budget_zu_klein() -> None:
    d = _teilen_d(token=2)
    with pytest.raises(PaketFehler):
        paket.zusammenstellen(d, PROFIL, {"plan": "P", "dateien": ["abc"]})


# ----------------------------------------------------------------------------- Eigenschaften

namen_st = st.sampled_from(["plan", "diff", "chat", "konsumenten", "erkundung"])
texte_st = st.text(alphabet="abc \nä", max_size=600)


@st.composite
def faelle(draw: st.DrawFn) -> tuple[Definition, dict[str, str | list[str]]]:
    namen = draw(st.lists(namen_st, min_size=1, max_size=5, unique=True))
    quellen = [
        PaketQuelle(
            n,
            pflicht=draw(st.booleans()),
            max_token=draw(st.one_of(st.none(), st.integers(1, 100))),
        )
        for n in namen
    ]
    ueberlauf = draw(st.sampled_from(["kuerzen", "teilen"]))
    token = draw(st.integers(10, 400))
    blind = tuple(draw(st.lists(st.sampled_from(["autor_urteil", "laufstatistik"]), max_size=2)))
    roh: dict[str, str | list[str]] = {}
    for n in namen:
        roh[n] = draw(texte_st) if draw(st.booleans()) else draw(st.lists(texte_st, max_size=4))
    for n in namen:
        if n in [q.quelle for q in quellen if q.pflicht] and n not in roh:
            roh[n] = ""
    d = _d(
        quellen,
        ueberlauf=ueberlauf,
        blind=blind,
        eingabe_token=token,
        prompt="p" * draw(st.integers(0, 80)),
    )
    return d, roh


@given(faelle())
def test_nie_ueber_dem_budget_nie_ohne_pflichtquelle_nie_blind(
    fall: tuple[Definition, dict[str, str | list[str]]],
) -> None:
    d, roh = fall
    try:
        pakete = paket.zusammenstellen(d, PROFIL, roh, system=d.prompt)
    except PaketFehler:
        assume(False)
        return
    grenze = (d.budget.eingabe_token if d.budget else 0) - paket.schaetzen(d.prompt, 4.0)
    pflicht = {q.quelle for q in d.paket if q.pflicht}
    for p in pakete:
        assert paket.schaetzen(p.als_markdown(), 4.0) <= grenze or not p.quellen
        assert pflicht <= {q.name for q in p.quellen}
        assert not set(d.blind) & {q.name for q in p.quellen}


@given(faelle())
def test_zusammenstellen_ist_deterministisch(
    fall: tuple[Definition, dict[str, str | list[str]]],
) -> None:
    d, roh = fall
    try:
        a = paket.zusammenstellen(d, PROFIL, roh)
        b = paket.zusammenstellen(d, PROFIL, roh)
    except PaketFehler:
        return
    assert [p.eingabe_hash for p in a] == [p.eingabe_hash for p in b]


@given(st.text(max_size=300), st.integers(0, 120))
def test_kuerzen_haelt_die_grenze_und_meldet_ehrlich(text: str, grenze: int) -> None:
    ergebnis, gekuerzt = paket._kuerzen(text, grenze)
    assert len(ergebnis) <= grenze or not gekuerzt
    if not gekuerzt:
        assert ergebnis == text
    elif ergebnis:
        assert ergebnis.endswith("Zeichen gezeigt]")
