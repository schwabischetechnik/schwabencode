# SPDX-License-Identifier: EUPL-1.2
"""Tabellen 03 §5 als Testfälle: Wirkungen der Annahme (Hauptkette, Fehlerkette) und der
Zurückweisung. Jede Zeile der Spezifikation hat einen Fall `zNN-…`; das Ziel („weiter zu“, „neuer
Lauf“, Hinweistext) wird zur Laufzeit aus der Zeile gelesen, die übrigen Feldwirkungen stehen im
Szenario der Zeile. Wächst eine Tabelle, ist die neue Zeile ohne Szenario rot."""

import re
from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.kette import (
    Aufgabe,
    Lauf,
    Stand,
    Wirkung,
    wirkung,
    zurueckweisung,
)
from schwabencode_kern.zustand import AufgabeZustand, Kette, Klasse, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import nacharbeit, voll
from tests.hilfen.commit import lauf_felder
from tests.hilfen.spec_tabelle import Zeile, faelle, zeilen

DATEI = "03-zustandsmaschine.md"
HAUPT = "## 5. Wirkungen"
Szenario = Callable[[Zeile], None]


def _korrektur(plan: dict[str, Any]) -> dict[str, Any]:
    """Ausgabe `{plan, aenderungen}` von `plankorrektur` (05 §10.6); der Plan ist undurchsichtig,
    die Kette übernimmt nur das Feld `plan` (A89)."""
    return {**voll("plankorrektur"), "plan": plan}


def _a(schritt: str, **kw: Any) -> Aufgabe:
    return Aufgabe(id=1, schritt=schritt, issue_nr=5, **kw)


def _l(schritt: str, art: LaufArt = LaufArt.KI, **kw: Any) -> Lauf:
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt=schritt,
        art=art,
        zustand=LaufZustand.ANGENOMMEN,
        runde=kw.pop("runde", 0),
        **lauf_felder(schritt, kw),
    )


def _s(**kw: Any) -> Stand:
    return Stand(laeufe=kw.pop("laeufe", ()), **kw)


def _f(w: Wirkung) -> dict[str, Any]:
    return dict(w.felder)


def _laeufe(w: Wirkung) -> list[tuple[str, LaufArt]]:
    return [(n.schritt, n.art) for n in w.neue_laeufe]


def _aktionen(w: Wirkung) -> list[str]:
    return [o.aktion for o in w.outbox]


def _meldungen(w: Wirkung) -> list[tuple[str, Rolle]]:
    return [(b.art, b.rolle) for b in w.benachrichtigungen]


def _wirkungszelle(z: Zeile) -> str:
    return z.zellen[-1]


def _ziel(z: Zeile) -> str | None:
    """Ziel der Zeile aus „weiter zu `x`“ (die erste Nennung), sonst None."""
    treffer = re.search(r"weiter zu `([^`]+)`", _wirkungszelle(z))
    return treffer.group(1) if treffer else None


def _schritt_ist_ziel(z: Zeile, w: Wirkung) -> None:
    ziel = _ziel(z)
    assert ziel is not None, f"{z}: die Zeile nennt kein Ziel"
    assert _f(w).get("schritt") == ziel


def _bleibt(w: Wirkung) -> None:
    """„Aufgabe bleibt in …“: kein Schrittwechsel, kein neuer Lauf, keine Feldänderung."""
    assert "schritt" not in _f(w) and not w.neue_laeufe


def _erwartet(z: Zeile, name: str, bedingung: str) -> None:
    """Das Szenario gehört zu dieser Zeile: gleicher Schritt, Stichwort in der Bedingung."""
    assert z.name == name, f"Szenario für {name!r} liegt an Zeile {z.nr} ({z.name!r})"
    assert bedingung in z.zellen[1], f"Bedingung {bedingung!r} nicht in {z.zellen[1]!r}"


# --- Hauptkette ---------------------------------------------------------------------------

HAUPTKETTE: dict[int, Szenario] = {}


def _haupt(nr: int) -> Callable[[Szenario], Szenario]:
    def merken(f: Szenario) -> Szenario:
        HAUPTKETTE[nr] = f
        return f

    return merken


@_haupt(1)
def _chat(z: Zeile) -> None:
    _erwartet(z, "chat", "—")
    w = wirkung(_a("chat"), _l("chat:entwurf", ausgabe=voll("chat")), _s())
    _schritt_ist_ziel(z, w)
    aktionen = _aktionen(w)
    # Issue zuerst, danach der Sammelkommentar mit dem Chatverlauf.
    assert "issue_anlegen" in aktionen and "kommentar_anlegen" in aktionen
    schluessel = [o.schluessel for o in w.outbox]
    assert schluessel.index("issue:1") < schluessel.index("chatverlauf:1")


@_haupt(2)
def _triage(z: Zeile) -> None:
    _erwartet(z, "triage", "—")
    w = wirkung(
        _a("triage"), _l("triage", ausgabe={"klasse": "gross", "sperrliste": ["auth"]}), _s()
    )
    _schritt_ist_ziel(z, w)
    assert _f(w)["klasse"] is Klasse.GROSS and _f(w)["sperrliste"] == ("auth",)


@_haupt(3)
def _erkundung(z: Zeile) -> None:
    _erwartet(z, "erkundung", "—")
    w = wirkung(_a("erkundung"), _l("erkundung"), _s())
    _schritt_ist_ziel(z, w)
    assert _f(w) == {"schritt": "planentwurf"}


@_haupt(4)
def _planentwurf(z: Zeile) -> None:
    _erwartet(z, "planentwurf", "—")
    w = wirkung(_a("planentwurf"), _l("planentwurf", ausgabe={"x": 1}), _s())
    _schritt_ist_ziel(z, w)
    assert _f(w)["plan_entwurf"] == {"x": 1} and _f(w)["plan_runde"] == 1
    # War `plan_runde` schon über 0, bleibt sie unverändert.
    w = wirkung(_a("planentwurf", plan_runde=2), _l("planentwurf", ausgabe={"x": 2}), _s())
    assert _f(w)["plan_entwurf"] == {"x": 2} and "plan_runde" not in _f(w)


@_haupt(5)
def _plan_review(z: Zeile) -> None:
    # Befunde speichern und Belegprüfung gehören der Dienstschicht, nicht der reinen Wirkung.
    _erwartet(z, "plan-review", "—")
    _schritt_ist_ziel(z, wirkung(_a("plan-review"), _l("plan-review"), _s()))


@_haupt(6)
def _entscheidungen_weiter(z: Zeile) -> None:
    _erwartet(z, "entscheidungen", "belegte Befunde")
    for stand in ({"belegt": 1}, {"beantwortete_entscheidungen": 1}):  # „oder“: beide Wege
        w = wirkung(_a("entscheidungen"), _l("entscheidungen"), _s(**stand))
        _schritt_ist_ziel(z, w)
    # Nur beantwortete Entscheidungen, keine belegten Befunde: derselbe Weg.
    w = wirkung(
        _a("entscheidungen"), _l("entscheidungen"), _s(belegt=0, beantwortete_entscheidungen=2)
    )
    assert _f(w)["schritt"] == "plankorrektur"


@_haupt(7)
def _entscheidungen_sonst(z: Zeile) -> None:
    _erwartet(z, "entscheidungen", "sonst")
    w = wirkung(_a("entscheidungen"), _l("entscheidungen"), _s())
    _schritt_ist_ziel(z, w)
    assert _f(w) == {"schritt": "plan-freigabe"}


@_haupt(8)
def _plankorrektur_unter_grenze(z: Zeile) -> None:
    _erwartet(z, "plankorrektur", "<")
    a = _a("plankorrektur", plan_runde=2, plan_grenze=3)
    w = wirkung(a, _l("plankorrektur", ausgabe=_korrektur({"p": 1})), _s())
    _schritt_ist_ziel(z, w)
    assert _f(w)["plan_entwurf"] == {"p": 1} and _f(w)["plan_runde"] == 3


@_haupt(9)
def _plankorrektur_an_grenze(z: Zeile) -> None:
    # „Rundengrenze erreicht“ zeigt die Freigabeseite (Oberfläche), nicht der Kern.
    _erwartet(z, "plankorrektur", "=")
    a = _a("plankorrektur", plan_runde=3, plan_grenze=3)
    w = wirkung(a, _l("plankorrektur", ausgabe=_korrektur({"p": 1})), _s())
    _schritt_ist_ziel(z, w)
    assert _f(w)["plan_entwurf"] == {"p": 1} and "plan_runde" not in _f(w)


@_haupt(10)
def _plan_freigabe(z: Zeile) -> None:
    _erwartet(z, "plan-freigabe", "issue_nr")
    a = _a("plan-freigabe", plan_entwurf={"schritte": [1]}, durchgang=2, pruef_runde=2)
    w = wirkung(a, _l("plan-freigabe", LaufArt.MENSCH), _s())
    _schritt_ist_ziel(z, w)
    f = _f(w)
    assert f["plan"] == {"schritte": [1]} and f["pruef_runde"] == 0 and f["durchgang"] == 3
    assert "issue_aendern" in _aktionen(w)
    assert _laeufe(w) == [("umsetzung:1", LaufArt.KI)]
    # Ohne `issue_nr` ist die Freigabe gesperrt.
    ohne = Aufgabe(id=1, schritt="plan-freigabe", plan_entwurf={"schritte": [1]})
    with pytest.raises(ValueError):
        wirkung(ohne, _l("plan-freigabe", LaufArt.MENSCH), _s())


@_haupt(11)
def _umsetzung_weitere(z: Zeile) -> None:
    _erwartet(z, "umsetzung:k", "weitere")
    w = wirkung(_a("umsetzung"), _l("umsetzung:1"), _s(planschritte=3))
    assert _laeufe(w) == [("umsetzung:2", LaufArt.KI)] and "schritt" not in _f(w)


@_haupt(12)
def _umsetzung_letzter(z: Zeile) -> None:
    _erwartet(z, "umsetzung:k", "letzter")
    w = wirkung(_a("umsetzung"), _l("umsetzung:2", commit="c" * 40), _s(planschritte=2))
    _schritt_ist_ziel(z, w)
    assert _f(w)["kopf_commit"] == "c" * 40


@_haupt(13)
def _pruefungen(z: Zeile) -> None:
    _erwartet(z, "pruefungen", "bestanden")
    a = _a("pruefungen", klasse=Klasse.TRIVIAL, sperrliste=("auth",))
    w = wirkung(a, _l("pruefungen", LaufArt.PROGRAMM), _s(funde=("deploy", "auth")))
    _schritt_ist_ziel(z, w)
    # Sperrliste um Funde ergänzt (ohne Doppelte), Klasse mindestens gross.
    assert _f(w)["sperrliste"] == ("auth", "deploy") and _f(w)["klasse"] is Klasse.GROSS
    # Ohne Fund bleibt die Klasse, wie sie ist („wenn nötig“).
    w = wirkung(_a("pruefungen", klasse=Klasse.NORMAL), _l("pruefungen", LaufArt.PROGRAMM), _s())
    assert _f(w)["klasse"] is Klasse.NORMAL and _f(w)["sperrliste"] == ()


@_haupt(14)
def _audit(z: Zeile) -> None:
    _erwartet(z, "audit (alle Ebenen)", "—")
    ebenen = ("db", "logik", "effizienz", "redundanz", "security", "slop")
    a = _a("audit")
    fertig = tuple(_l(f"audit:{e}") for e in ebenen[:-1])
    w = wirkung(a, _l("audit:slop"), _s(laeufe=fertig))
    _schritt_ist_ziel(z, w)
    # Solange eine Ebene fehlt, geschieht nichts.
    assert not wirkung(a, _l("audit:slop"), _s(laeufe=fertig[:-1])).felder


@_haupt(15)
def _diff_review(z: Zeile) -> None:
    _erwartet(z, "diff-review (alle Arme)", "—")
    a = _a("diff-review", sperrliste=("auth",))  # Sperrliste: zwei Arme
    w = wirkung(a, _l("diff-review:2"), _s(laeufe=(_l("diff-review:1"),)))
    _schritt_ist_ziel(z, w)
    assert not wirkung(a, _l("diff-review:2"), _s()).felder


@_haupt(16)
def _befunde_umsetzung(z: Zeile) -> None:
    _erwartet(z, "befunde", "`pruef_runde` < 3")
    a = _a("befunde", pruef_runde=2, durchgang=4)
    w = wirkung(a, _l("befunde", LaufArt.PROGRAMM), _s(belegt=2, nacharbeit_befunde=nacharbeit(2)))
    _schritt_ist_ziel(z, w)
    f = _f(w)
    # je Befund ein Schritt
    assert (f["pruef_runde"], f["durchgang"], len(f["nacharbeit"])) == (3, 5, 2)
    assert _laeufe(w) == [("umsetzung:n1", LaufArt.KI)]


@_haupt(17)
def _befunde_rundengrenze(z: Zeile) -> None:
    _erwartet(z, "befunde", "`pruef_runde` = 3")
    w = wirkung(_a("befunde", pruef_runde=3), _l("befunde", LaufArt.PROGRAMM), _s(belegt=1))
    _bleibt(w)
    assert _meldungen(w) == [("entscheidung_offen", Rolle.ENTWICKLER)]


@_haupt(18)
def _befunde_offene_faelle(z: Zeile) -> None:
    _erwartet(z, "befunde", "offene Fälle")
    w = wirkung(_a("befunde"), _l("befunde", LaufArt.PROGRAMM), _s(belegt=0, offene_faelle=1))
    _bleibt(w)
    assert _meldungen(w) == [("entscheidung_offen", Rolle.ENTWICKLER)]


@_haupt(19)
def _befunde_sauber(z: Zeile) -> None:
    _erwartet(z, "befunde", "keine belegten")
    w = wirkung(_a("befunde"), _l("befunde", LaufArt.PROGRAMM), _s())
    _schritt_ist_ziel(z, w)
    assert not w.benachrichtigungen


@_haupt(20)
def _pull_request(z: Zeile) -> None:
    _erwartet(z, "pull-request", "Merge")
    w = wirkung(
        _a("pull-request", merge_commit="m" * 40), _l("pull-request", LaufArt.PROGRAMM), _s()
    )
    _schritt_ist_ziel(z, w)
    assert _f(w)["merge_commit"] == "m" * 40


@_haupt(21)
def _deploy_integration(z: Zeile) -> None:
    # `Umgebung.stand_commit` setzt das Deploy-Modul, nicht die Wirkung der Aufgabe.
    _erwartet(z, "deploy-integration", "—")
    w = wirkung(_a("deploy-integration"), _l("deploy-integration", LaufArt.PROGRAMM), _s())
    _schritt_ist_ziel(z, w)
    assert ("live_bereit", Rolle.LEITUNG) in _meldungen(w)  # P+ = Leitung
    # Das Ziel `deploy-live` startet von selbst nichts (Vorgabe „nie von selbst“).
    assert not w.neue_laeufe


@_haupt(22)
def _deploy_live(z: Zeile) -> None:
    _erwartet(z, "deploy-live", "—")
    w = wirkung(_a("deploy-live"), _l("deploy-live", LaufArt.PROGRAMM), _s())
    _schritt_ist_ziel(z, w)
    assert _laeufe(w) == [("rueckblick", LaufArt.KI)]


@_haupt(23)
def _rueckblick(z: Zeile) -> None:
    _erwartet(z, "rueckblick", "—")
    w = wirkung(_a("rueckblick"), _l("rueckblick"), _s())
    assert _f(w)["zustand"] is AufgabeZustand.ABGESCHLOSSEN
    assert "issue_schliessen" in _aktionen(w)
    assert "schritt" not in _f(w)


@pytest.mark.parametrize("zeile", faelle(DATEI, HAUPT, 1))
def test_hauptkette(zeile: Zeile) -> None:
    assert zeile.nr in HAUPTKETTE, f"Zeile {zeile.nr} ({zeile.name}) hat kein Szenario"
    HAUPTKETTE[zeile.nr](zeile)


def test_hauptkette_szenarien_haben_keine_ueberzaehligen_zeilen() -> None:
    assert set(HAUPTKETTE) == {z.nr for z in zeilen(DATEI, HAUPT, 1)}


# --- Fehlerkette --------------------------------------------------------------------------

FEHLERKETTE: dict[int, Szenario] = {}


def _fehler(nr: int) -> Callable[[Szenario], Szenario]:
    def merken(f: Szenario) -> Szenario:
        FEHLERKETTE[nr] = f
        return f

    return merken


def _fa(schritt: str, **kw: Any) -> Aufgabe:
    return Aufgabe(id=1, kette=Kette.FEHLER, schritt=schritt, issue_nr=5, **kw)


@_fehler(1)
def _f_sammeln(z: Zeile) -> None:
    _erwartet(z, "f-sammeln", "—")
    _schritt_ist_ziel(z, wirkung(_fa("f-sammeln"), _l("f-sammeln"), _s()))


@_fehler(2)
def _f_ursache_defekt(z: Zeile) -> None:
    _erwartet(z, "f-ursache", "defekt")
    for absicht in ("defekt", "gewollt_aber_unsichtbar"):  # die Zeile nennt beide Werte
        assert f"`{absicht}`" in z.zellen[1]
        w = wirkung(_fa("f-ursache"), _l("f-ursache"), _s(absicht=absicht))
        _schritt_ist_ziel(z, w)
        assert _f(w).get("zustand") is None


@_fehler(3)
def _f_ursache_gewollt(z: Zeile) -> None:
    _erwartet(z, "f-ursache", "`absicht` ist `gewollt`")
    w = wirkung(_fa("f-ursache"), _l("f-ursache"), _s(absicht="gewollt"))
    assert _f(w)["zustand"] is AufgabeZustand.ABGESCHLOSSEN
    hinweis = re.search(r"„([^“]+)“", _wirkungszelle(z))
    assert hinweis is not None
    # A181: „mit Hinweis“ ist ein Hinweis-Kommentar (04 §5), `pause_grund` bleibt unberührt.
    gruende = [e.daten.get("grund") for e in w.outbox if e.daten.get("hinweis") == "abgeschlossen"]
    assert gruende == [hinweis.group(1)]
    assert "pause_grund" not in _f(w)
    assert "issue_schliessen" in _aktionen(w) and "schritt" not in _f(w)


@_fehler(4)
def _f_wege(z: Zeile) -> None:
    _erwartet(z, "f-wege", "—")
    _schritt_ist_ziel(z, wirkung(_fa("f-wege"), _l("f-wege"), _s()))


@_fehler(5)
def _f_validieren(z: Zeile) -> None:
    _erwartet(z, "f-validieren", "—")
    _schritt_ist_ziel(z, wirkung(_fa("f-validieren"), _l("f-validieren"), _s()))


@_fehler(6)
def _f_freigabe(z: Zeile) -> None:
    _erwartet(z, "f-freigabe", "issue_nr")
    a = _fa("f-freigabe", klasse=Klasse.TRIVIAL, plan_entwurf={"alt": 1}, durchgang=1)
    # A81: der Plan ist der Fixplan des gewählten Wegs, nicht der `plan` der Ausgabe
    ausgabe = {"entscheidung": "freigeben", "weg": "minimal", "grund": None, "plan": {"fremd": 1}}
    lauf = _l("f-freigabe", LaufArt.MENSCH, ausgabe=ausgabe)
    stand = _s(fixplaene={"minimal": {"neu": 1}})
    w = wirkung(a, lauf, stand)
    _schritt_ist_ziel(z, w)
    f = _f(w)
    assert f["plan"] == {"neu": 1} and f["klasse"] is Klasse.NORMAL  # `klasse` = `normal`
    assert f["pruef_runde"] == 0 and f["durchgang"] == 2
    assert "issue_aendern" in _aktionen(w)
    assert _laeufe(w) == [("umsetzung:1", LaufArt.KI)]
    with pytest.raises(ValueError):
        wirkung(Aufgabe(id=1, kette=Kette.FEHLER, schritt="f-freigabe"), lauf, stand)


@pytest.mark.parametrize("zeile", faelle(DATEI, HAUPT, 2))
def test_fehlerkette(zeile: Zeile) -> None:
    assert zeile.nr in FEHLERKETTE, f"Zeile {zeile.nr} ({zeile.name}) hat kein Szenario"
    FEHLERKETTE[zeile.nr](zeile)


def test_fehlerkette_szenarien_haben_keine_ueberzaehligen_zeilen() -> None:
    assert set(FEHLERKETTE) == {z.nr for z in zeilen(DATEI, HAUPT, 2)}


# --- Zurückweisung ------------------------------------------------------------------------

ZURUECK: dict[int, Szenario] = {}


def _zurueck(nr: int) -> Callable[[Szenario], Szenario]:
    def merken(f: Szenario) -> Szenario:
        ZURUECK[nr] = f
        return f

    return merken


def _kommentiert(w: Wirkung, lauf: Lauf) -> None:
    """Jede Zurückweisung wird als Kommentar festgehalten."""
    assert f"kommentar:{lauf.id}:zurueckgewiesen" in [o.schluessel for o in w.outbox]


@_zurueck(1)
def _z_chat(z: Zeile) -> None:
    _erwartet(z, "chat", "Mensch E+")
    lauf = _l("chat:entwurf")
    w = zurueckweisung(_a("chat"), lauf, _s())
    _bleibt(w)
    assert not w.felder and not w.benachrichtigungen
    _kommentiert(w, lauf)


@_zurueck(2)
def _z_triage(z: Zeile) -> None:
    # Das Handformular mit Vorbelegung öffnet die Oberfläche; der Kern ändert nichts.
    _erwartet(z, "triage", "Mensch E+")
    lauf = _l("triage")
    w = zurueckweisung(_a("triage"), lauf, _s())
    _bleibt(w)
    assert not w.felder
    _kommentiert(w, lauf)


@_zurueck(3)
def _z_plan_freigabe(z: Zeile) -> None:
    _erwartet(z, "plan-freigabe", "Grund Pflicht")
    lauf = _l("plan-freigabe", LaufArt.MENSCH, grund="zu vage")
    w = zurueckweisung(_a("plan-freigabe", plan_runde=2, plan_grenze=3), lauf, _s())
    _schritt_ist_ziel(z, w)
    # `plan_grenze` = `plan_runde` + 2; `plan_runde` bleibt.
    assert _f(w)["plan_grenze"] == 4 and "plan_runde" not in _f(w)
    _kommentiert(w, lauf)


@_zurueck(4)
def _z_pruefungen_unter_grenze(z: Zeile) -> None:
    _erwartet(z, "pruefungen", "< 3")
    lauf = _l("pruefungen", LaufArt.PROGRAMM)
    w = zurueckweisung(
        _a("pruefungen", pruef_runde=2, durchgang=1),
        lauf,
        _s(gescheiterte_pruefungen=2, nacharbeit_pruefungen=nacharbeit(2)),
    )
    _schritt_ist_ziel(z, w)
    f = _f(w)
    # Ein Nacharbeit-Planschritt je gescheiterter Prüfung.
    assert (f["pruef_runde"], f["durchgang"], len(f["nacharbeit"])) == (3, 2, 2)
    assert _laeufe(w) == [("umsetzung:n1", LaufArt.KI)]
    _kommentiert(w, lauf)


@_zurueck(5)
def _z_pruefungen_grenze(z: Zeile) -> None:
    _erwartet(z, "pruefungen", "= 3")
    lauf = _l("pruefungen", LaufArt.PROGRAMM)
    w = zurueckweisung(_a("pruefungen", pruef_runde=3), lauf, _s(gescheiterte_pruefungen=1))
    _bleibt(w)
    assert not w.felder
    assert _meldungen(w) == [("entscheidung_offen", Rolle.ENTWICKLER)]  # E+
    _kommentiert(w, lauf)


@_zurueck(6)
def _z_pull_request(z: Zeile) -> None:
    _erwartet(z, "pull-request", "ohne Merge")
    lauf = _l("pull-request", LaufArt.PROGRAMM)
    w = zurueckweisung(_a("pull-request"), lauf, _s())
    assert _f(w)["zustand"] is AufgabeZustand.PAUSIERT and "schritt" not in _f(w)
    assert _meldungen(w) == [("entscheidung_offen", Rolle.LEITUNG)]  # P+
    _kommentiert(w, lauf)


@_zurueck(7)
def _z_f_ursache(z: Zeile) -> None:
    _erwartet(z, "f-ursache", "Grund Pflicht")
    lauf = _l("f-ursache", grund="Ursache stimmt nicht")
    w = zurueckweisung(_fa("f-ursache"), lauf, _s())
    neuer = re.search(r"neuer Lauf `([^`]+)`", _wirkungszelle(z))
    assert neuer is not None
    assert _laeufe(w) == [(neuer.group(1), LaufArt.KI)] and "schritt" not in _f(w)
    _kommentiert(w, lauf)


@_zurueck(8)
def _z_f_freigabe(z: Zeile) -> None:
    _erwartet(z, "f-freigabe", "Grund Pflicht")
    lauf = _l("f-freigabe", LaufArt.MENSCH, grund="anderer Weg")
    w = zurueckweisung(_fa("f-freigabe"), lauf, _s())
    _schritt_ist_ziel(z, w)
    _kommentiert(w, lauf)


@pytest.mark.parametrize("zeile", faelle(DATEI, HAUPT, 3))
def test_zurueckweisung(zeile: Zeile) -> None:
    assert zeile.nr in ZURUECK, f"Zeile {zeile.nr} ({zeile.name}) hat kein Szenario"
    ZURUECK[zeile.nr](zeile)


def test_zurueckweisung_szenarien_haben_keine_ueberzaehligen_zeilen() -> None:
    assert set(ZURUECK) == {z.nr for z in zeilen(DATEI, HAUPT, 3)}
