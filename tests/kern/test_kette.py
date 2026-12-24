"""Kette als reine Funktionen: je Zeile der Tabellen 03 §5 (Wirkung der Annahme), §6
(Entscheidungen), §7 (Klasse, Pflichtschritte, Überspringen) und Zurückweisung."""

from typing import Any

import pytest

from schwabencode_kern import kette
from schwabencode_kern.kette import (
    Aufgabe,
    Lauf,
    Stand,
    Wirkung,
    arme,
    ebenen,
    eintritt,
    erwartet,
    klassen_max,
    pflicht_gross,
    wirkung,
    zurueckweisung,
)
from schwabencode_kern.zustand import AufgabeZustand, Klasse, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import nacharbeit, voll
from tests.hilfen.commit import lauf_felder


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


def _arten(w: Wirkung) -> list[tuple[str, LaufArt]]:
    return [(n.schritt, n.art) for n in w.neue_laeufe]


# --- Eintritt (03 §8 Vorgabe-Läufe, §7 Überspringen) ------------------------------------


@pytest.mark.parametrize(
    ("schritt", "klasse", "stand", "erwartung"),
    [
        ("erkundung", Klasse.TRIVIAL, {}, [("erkundung", LaufArt.UEBERSPRUNGEN)]),
        ("erkundung", Klasse.NORMAL, {}, [("erkundung", LaufArt.KI)]),
        ("plan-review", Klasse.TRIVIAL, {}, [("plan-review", LaufArt.UEBERSPRUNGEN)]),
        (
            "diff-review",
            Klasse.TRIVIAL,
            {"diff_zeilen": 300},
            [("diff-review:1", LaufArt.UEBERSPRUNGEN)],
        ),
        ("diff-review", Klasse.TRIVIAL, {"diff_zeilen": 301}, [("diff-review:1", LaufArt.KI)]),
        ("diff-review", Klasse.NORMAL, {}, [("diff-review:1", LaufArt.KI)]),
        (
            "entscheidungen",
            Klasse.NORMAL,
            {"offene_entscheidungen": 0},
            [("entscheidungen", LaufArt.UEBERSPRUNGEN)],
        ),
        ("umsetzung", Klasse.NORMAL, {}, [("umsetzung:1", LaufArt.KI)]),
        ("pruefungen", Klasse.NORMAL, {}, [("pruefungen", LaufArt.PROGRAMM)]),
        ("pull-request", Klasse.NORMAL, {}, [("pull-request", LaufArt.PROGRAMM)]),
        ("planentwurf", Klasse.NORMAL, {}, [("planentwurf", LaufArt.KI)]),
        (
            "deploy-integration",
            Klasse.NORMAL,
            {"hat_int": False},
            [("deploy-integration", LaufArt.UEBERSPRUNGEN)],
        ),
        (
            "deploy-integration",
            Klasse.NORMAL,
            {"integration_automatisch": True},
            [("deploy-integration", LaufArt.PROGRAMM)],
        ),
        (
            "deploy-live",
            Klasse.NORMAL,
            {"hat_live": False},
            [("deploy-live", LaufArt.UEBERSPRUNGEN)],
        ),
    ],
)
def test_eintritt_laeufe(
    schritt: str, klasse: Klasse, stand: dict[str, Any], erwartung: list[Any]
) -> None:
    assert _arten(eintritt(_a(schritt, klasse=klasse), _s(**stand))) == erwartung


def test_eintritt_trivial_mit_sperrliste_ueberspringt_nicht() -> None:
    a = _a("erkundung", klasse=Klasse.TRIVIAL, sperrliste=("auth",))
    assert _arten(eintritt(a, _s())) == [("erkundung", LaufArt.KI)]


def test_eintritt_audit_je_ebene() -> None:
    w = eintritt(_a("audit"), _s(db_bezug=True))
    assert [n for n, _ in _arten(w)] == [f"audit:{e}" for e in kette.EBENEN_ALLE]
    ohne_db = eintritt(_a("audit"), _s(db_bezug=False))
    assert "audit:db" not in [n for n, _ in _arten(ohne_db)]
    trivial = eintritt(_a("audit", klasse=Klasse.TRIVIAL), _s())
    assert [n for n, _ in _arten(trivial)] == ["audit:logik", "audit:slop"]


def test_eintritt_diff_review_zwei_arme_bei_gross_oder_sperrliste() -> None:
    assert [n for n, _ in _arten(eintritt(_a("diff-review"), _s()))] == ["diff-review:1"]
    for a in (_a("diff-review", klasse=Klasse.GROSS), _a("diff-review", sperrliste=("auth",))):
        assert [n for n, _ in _arten(eintritt(a, _s()))] == ["diff-review:1", "diff-review:2"]


def test_eintritt_ohne_lauf() -> None:
    assert eintritt(_a("chat"), _s()) == Wirkung()
    assert eintritt(_a("deploy-live"), _s()) == Wirkung()
    bereit = eintritt(_a("deploy-integration"), _s())
    assert bereit.neue_laeufe == () and bereit.benachrichtigungen[0].art == "deploy_bereit"


@pytest.mark.parametrize(
    ("schritt", "art", "rolle"),
    [
        ("plan-freigabe", "freigabe_offen", Rolle.LEITUNG),
        ("f-freigabe", "freigabe_offen", Rolle.LEITUNG),
        ("entscheidungen", "entscheidung_offen", Rolle.LEITUNG),
    ],
)
def test_eintritt_menschschritte_melden(schritt: str, art: str, rolle: Rolle) -> None:
    w = eintritt(_a(schritt), _s())
    assert w.neue_laeufe == ()
    assert (w.benachrichtigungen[0].art, w.benachrichtigungen[0].rolle) == (art, rolle)


def test_eintritt_nacharbeit_beginnt_mit_n1() -> None:
    assert _arten(eintritt(_a("umsetzung"), _s(), nacharbeit=True)) == [
        ("umsetzung:n1", LaufArt.KI)
    ]


# --- Wirkung der Annahme (03 §5) --------------------------------------------------------


def _felder(w: Wirkung) -> dict[str, Any]:
    return dict(w.felder)


def test_chat_entwurf_fuehrt_zur_triage_mit_issue_und_chatverlauf() -> None:
    w = wirkung(_a("chat"), _l("chat:entwurf", ausgabe=voll("chat")), _s())
    assert _felder(w)["schritt"] == "triage"
    schluessel = {o.schluessel for o in w.outbox}
    assert {"issue:1", "chatverlauf:1", "kommentar:9:angenommen"} <= schluessel


def test_chat_uebersprungen_legt_nichts_an() -> None:
    w = wirkung(_a("chat"), _l("chat", LaufArt.UEBERSPRUNGEN), _s())
    assert _felder(w)["schritt"] == "triage"
    assert {o.aktion for o in w.outbox} == {"kommentar_anlegen"}


def test_chat_nachricht_hat_keine_wirkung_und_keinen_kommentar() -> None:
    assert wirkung(_a("chat"), _l("chat:nachricht", LaufArt.MENSCH), _s()) == Wirkung()


def test_triage_hebt_klasse_nur_an_und_uebernimmt_sperrliste() -> None:
    a = _a("triage", klasse=Klasse.NORMAL)
    w = wirkung(a, _l("triage", ausgabe={"klasse": "trivial", "sperrliste": ["auth"]}), _s())
    assert _felder(w)["klasse"] is Klasse.NORMAL
    assert _felder(w)["sperrliste"] == ("auth",)
    assert _felder(w)["schritt"] == "erkundung"
    w = wirkung(a, _l("triage", ausgabe=voll("triage", klasse="gross")), _s())
    assert _felder(w)["klasse"] is Klasse.GROSS
    assert _felder(w)["sperrliste"] == ()
    w = wirkung(a, _l("triage", ausgabe={**voll("triage"), "klasse": 3}), _s())
    assert _felder(w)["klasse"] is Klasse.NORMAL


def test_hauptkette_bis_zur_freigabe() -> None:
    assert _felder(wirkung(_a("erkundung"), _l("erkundung"), _s()))["schritt"] == "planentwurf"
    w = wirkung(_a("planentwurf"), _l("planentwurf", ausgabe={"x": 1}), _s())
    assert _felder(w) == {"plan_entwurf": {"x": 1}, "plan_runde": 1, "schritt": "plan-review"}
    w = wirkung(_a("planentwurf", plan_runde=2), _l("planentwurf"), _s())
    assert "plan_runde" not in _felder(w)
    assert (
        _felder(wirkung(_a("plan-review"), _l("plan-review"), _s()))["schritt"] == "entscheidungen"
    )


@pytest.mark.parametrize(
    ("stand", "ziel"),
    [
        ({"belegt": 1}, "plankorrektur"),
        ({"beantwortete_entscheidungen": 1}, "plankorrektur"),
        ({}, "plan-freigabe"),
    ],
)
def test_entscheidungen_fuehren_zur_korrektur_oder_freigabe(
    stand: dict[str, Any], ziel: str
) -> None:
    assert (
        _felder(wirkung(_a("entscheidungen"), _l("entscheidungen"), _s(**stand)))["schritt"] == ziel
    )


def test_plankorrektur_laeuft_bis_zur_grenze() -> None:
    korrektur = voll("plankorrektur")
    w = wirkung(_a("plankorrektur", plan_runde=1), _l("plankorrektur", ausgabe=korrektur), _s())
    assert _felder(w)["schritt"] == "plan-review" and _felder(w)["plan_runde"] == 2
    w = wirkung(_a("plankorrektur", plan_runde=3), _l("plankorrektur", ausgabe=korrektur), _s())
    assert _felder(w)["schritt"] == "plan-freigabe"
    assert "plan_runde" not in _felder(w)


def test_freigabe_startet_umsetzung_in_neuem_durchgang() -> None:
    a = _a("plan-freigabe", plan_entwurf={"schritte": [1]}, durchgang=2)
    w = wirkung(a, _l("plan-freigabe", LaufArt.MENSCH), _s())
    f = _felder(w)
    assert (f["schritt"], f["durchgang"], f["pruef_runde"], f["nacharbeit"]) == (
        "umsetzung",
        3,
        0,
        (),
    )
    assert f["plan"] == {"schritte": [1]}
    assert _arten(w) == [("umsetzung:1", LaufArt.KI)]
    assert any(o.aktion == "issue_aendern" for o in w.outbox)


def test_freigabe_ohne_issue_ist_ein_programmfehler() -> None:
    a = Aufgabe(id=1, schritt="plan-freigabe")
    with pytest.raises(ValueError):
        wirkung(a, _l("plan-freigabe", LaufArt.MENSCH), _s())


def test_fehlerkette_bis_zur_freigabe() -> None:
    f = Aufgabe(id=1, kette=kette.Kette.FEHLER, schritt="f-sammeln")
    assert _felder(wirkung(f, _l("f-sammeln"), _s()))["schritt"] == "f-ursache"
    ursache = Aufgabe(id=1, kette=kette.Kette.FEHLER, schritt="f-ursache")
    assert _felder(wirkung(ursache, _l("f-ursache"), _s(absicht="defekt")))["schritt"] == "f-wege"
    w = wirkung(ursache, _l("f-ursache"), _s(absicht="gewollt"))
    assert _felder(w)["zustand"] is AufgabeZustand.ABGESCHLOSSEN
    assert any(o.aktion == "issue_schliessen" for o in w.outbox)
    for k, ziel in (("f-wege", "f-validieren"), ("f-validieren", "f-freigabe")):
        assert _felder(wirkung(_a(k), _l(k), _s()))["schritt"] == ziel


def test_f_freigabe_nimmt_plan_und_hebt_trivial_auf_normal() -> None:
    # A81: `plan` ist der Fixplan des gewählten Wegs, ein `plan` der Ausgabe zählt nicht.
    freigabe = {"entscheidung": "freigeben", "weg": "minimal", "grund": None, "plan": None}
    stand = _s(fixplaene={"minimal": {"neu": 1}})
    a = _a("f-freigabe", klasse=Klasse.TRIVIAL, plan_entwurf={"alt": 1})
    fremd = {**freigabe, "plan": {"fremd": 1}}
    w = wirkung(a, _l("f-freigabe", LaufArt.MENSCH, ausgabe=fremd), stand)
    assert _felder(w)["plan"] == {"neu": 1} and _felder(w)["klasse"] is Klasse.NORMAL
    gross = _a("f-freigabe", klasse=Klasse.GROSS)
    w = wirkung(gross, _l("f-freigabe", LaufArt.MENSCH, ausgabe=freigabe), stand)
    assert _felder(w)["klasse"] is Klasse.GROSS


def test_umsetzung_unterlaeufe_der_reihe_nach() -> None:
    a = _a("umsetzung")
    w = wirkung(a, _l("umsetzung:1"), _s(planschritte=2))
    assert _arten(w) == [("umsetzung:2", LaufArt.KI)] and not w.felder
    w = wirkung(a, _l("umsetzung:2", commit="c" * 40), _s(planschritte=2))
    assert _felder(w)["schritt"] == "pruefungen" and _felder(w)["kopf_commit"] == "c" * 40
    n = _a("umsetzung", nacharbeit=nacharbeit(2))
    assert _arten(wirkung(n, _l("umsetzung:n1"), _s())) == [("umsetzung:n2", LaufArt.KI)]
    assert _felder(wirkung(n, _l("umsetzung:n2", commit="c" * 40), _s()))["schritt"] == "pruefungen"
    hand = wirkung(
        _a("umsetzung", kopf_commit="k"), _l("umsetzung:hand", LaufArt.MENSCH, commit="k"), _s()
    )
    assert _felder(hand)["kopf_commit"] == "k"


def test_pruefungen_hebt_klasse_bei_sperrlisten_fund() -> None:
    w = wirkung(
        _a("pruefungen", klasse=Klasse.NORMAL),
        _l("pruefungen", LaufArt.PROGRAMM),
        _s(funde=("auth", "deploy")),
    )
    f = _felder(w)
    assert (f["schritt"], f["klasse"], f["sperrliste"]) == (
        "audit",
        Klasse.GROSS,
        ("auth", "deploy"),
    )
    w = wirkung(_a("pruefungen", klasse=Klasse.NORMAL), _l("pruefungen", LaufArt.PROGRAMM), _s())
    assert _felder(w)["klasse"] is Klasse.NORMAL
    assert len(_arten(w)) == 6


def test_audit_und_diff_review_warten_auf_alle_unterlaeufe() -> None:
    a = _a("audit", klasse=Klasse.TRIVIAL)
    w = wirkung(a, _l("audit:slop"), _s(laeufe=(_l("audit:logik"),)))
    assert _felder(w)["schritt"] == "diff-review"
    assert _arten(w) == [("diff-review:1", LaufArt.UEBERSPRUNGEN)]
    w = wirkung(a, _l("audit:slop"), _s())
    assert not w.felder  # audit:logik fehlt noch
    d = _a("diff-review", sperrliste=("auth",))
    assert not wirkung(d, _l("diff-review:1"), _s()).felder
    assert (
        _felder(wirkung(d, _l("diff-review:2"), _s(laeufe=(_l("diff-review:1"),))))["schritt"]
        == "befunde"
    )


def test_uebersprungener_unterlauf_zaehlt_bei_sperrliste_nicht() -> None:
    d = _a("diff-review", sperrliste=("auth",))
    skip = _l("diff-review:1", LaufArt.UEBERSPRUNGEN)
    assert not wirkung(d, _l("diff-review:2"), _s(laeufe=(skip,))).felder
    d_ohne = _a("diff-review", klasse=Klasse.NORMAL)
    assert (
        _felder(wirkung(d_ohne, _l("diff-review:1", LaufArt.UEBERSPRUNGEN), _s()))["schritt"]
        == "befunde"
    )


def test_fremder_durchgang_zaehlt_nicht() -> None:
    d = _a("diff-review", sperrliste=("auth",), durchgang=1)
    alt = _l("diff-review:1", runde=0)
    assert not wirkung(d, _l("diff-review:2", runde=1), _s(laeufe=(alt,))).felder


@pytest.mark.parametrize(
    ("aufgabe", "stand", "ziel", "felder"),
    [
        ({}, {}, "pull-request", {}),
        (
            {},
            {"belegt": 2, "nacharbeit_befunde": nacharbeit(2)},
            "umsetzung",
            {"pruef_runde": 1, "durchgang": 1, "nacharbeit": nacharbeit(2)},
        ),
        (
            {"pruef_runde": 2},
            {"belegt": 1, "nacharbeit_befunde": nacharbeit(1)},
            "umsetzung",
            {"pruef_runde": 3},
        ),
    ],
)
def test_befunde(
    aufgabe: dict[str, Any], stand: dict[str, Any], ziel: str, felder: dict[str, Any]
) -> None:
    w = wirkung(_a("befunde", **aufgabe), _l("befunde"), _s(**stand))
    assert _felder(w)["schritt"] == ziel
    for k, v in felder.items():
        assert _felder(w)[k] == v


def test_befunde_an_der_rundengrenze_und_mit_offenen_faellen_warten_auf_menschen() -> None:
    w = wirkung(_a("befunde", pruef_runde=3), _l("befunde"), _s(belegt=1))
    assert not w.felder and w.benachrichtigungen[0].art == "entscheidung_offen"
    w = wirkung(_a("befunde"), _l("befunde"), _s(offene_faelle=1))
    assert not w.felder and w.benachrichtigungen[0].rolle is Rolle.ENTWICKLER


def test_nacharbeit_beginnt_mit_n1() -> None:
    w = wirkung(_a("befunde"), _l("befunde"), _s(belegt=2, nacharbeit_befunde=nacharbeit(2)))
    assert _arten(w) == [("umsetzung:n1", LaufArt.KI)]


def test_ende_der_kette() -> None:
    w = wirkung(
        _a("pull-request", merge_commit="m" * 40), _l("pull-request", LaufArt.PROGRAMM), _s()
    )
    assert _felder(w)["schritt"] == "deploy-integration" and _felder(w)["merge_commit"] == "m" * 40
    w = wirkung(_a("deploy-integration"), _l("deploy-integration", LaufArt.PROGRAMM), _s())
    assert _felder(w)["schritt"] == "deploy-live"
    assert (
        w.benachrichtigungen[-1].art == "live_bereit"
        and w.benachrichtigungen[-1].rolle is Rolle.LEITUNG
    )
    w = wirkung(_a("deploy-live"), _l("deploy-live", LaufArt.PROGRAMM), _s())
    assert _felder(w)["schritt"] == "rueckblick"
    w = wirkung(_a("rueckblick"), _l("rueckblick"), _s())
    assert _felder(w)["zustand"] is AufgabeZustand.ABGESCHLOSSEN
    assert any(o.aktion == "issue_schliessen" for o in w.outbox)


def test_lauf_eines_anderen_schritts_wird_nur_kommentiert() -> None:
    w = wirkung(_a("befunde"), _l("audit:logik"), _s())
    assert not w.felder and not w.neue_laeufe
    assert [o.schluessel for o in w.outbox] == ["kommentar:9:angenommen"]


def test_unbekannter_schritt_ohne_wirkung() -> None:
    assert kette._wirkung_schritt(_a("x"), _l("unbekannt"), _s()) == Wirkung()


# --- Zurückweisung (03 §5) --------------------------------------------------------------


def test_zurueckweisung_je_schritt() -> None:
    w = zurueckweisung(_a("plan-freigabe", plan_runde=2), _l("plan-freigabe", LaufArt.MENSCH), _s())
    assert _felder(w)["schritt"] == "plankorrektur" and _felder(w)["plan_grenze"] == 4
    w = zurueckweisung(_a("f-ursache"), _l("f-ursache"), _s())
    assert _arten(w) == [("f-ursache", LaufArt.KI)] and not w.felder
    w = zurueckweisung(_a("f-freigabe"), _l("f-freigabe", LaufArt.MENSCH), _s())
    assert _felder(w)["schritt"] == "f-wege"
    w = zurueckweisung(_a("chat"), _l("chat:entwurf"), _s())
    assert not w.felder and not w.neue_laeufe
    w = zurueckweisung(_a("triage"), _l("triage"), _s())
    assert [o.schluessel for o in w.outbox] == ["kommentar:9:zurueckgewiesen"]


def test_zurueckweisung_pruefungen_geht_in_die_nacharbeit_bis_zur_grenze() -> None:
    w = zurueckweisung(
        _a("pruefungen"),
        _l("pruefungen", LaufArt.PROGRAMM),
        _s(gescheiterte_pruefungen=2, nacharbeit_pruefungen=nacharbeit(2)),
    )
    f = _felder(w)
    assert (f["schritt"], f["pruef_runde"], f["durchgang"], len(f["nacharbeit"])) == (
        "umsetzung",
        1,
        1,
        2,
    )
    assert _arten(w) == [("umsetzung:n1", LaufArt.KI)]
    ohne = zurueckweisung(
        _a("pruefungen"), _l("pruefungen"), _s(nacharbeit_pruefungen=nacharbeit(1))
    )
    assert len(_felder(ohne)["nacharbeit"]) == 1
    grenze = zurueckweisung(_a("pruefungen", pruef_runde=3), _l("pruefungen"), _s())
    assert not grenze.felder and grenze.benachrichtigungen[0].art == "entscheidung_offen"


def test_zurueckweisung_pull_request_pausiert() -> None:
    w = zurueckweisung(_a("pull-request"), _l("pull-request", LaufArt.PROGRAMM), _s())
    assert _felder(w) == {"zustand": AufgabeZustand.PAUSIERT, "pause_grund": "pr_geschlossen"}
    assert w.benachrichtigungen[0].rolle is Rolle.LEITUNG


# --- Klasse, Pflichtschritte (03 §7) ----------------------------------------------------


def test_klassen_max_senkt_nie() -> None:
    for a in Klasse:
        for b in Klasse:
            assert klassen_max(a, b).rang == max(a.rang, b.rang)


def test_pflicht_und_ebenen_und_arme() -> None:
    assert pflicht_gross(_a("audit", klasse=Klasse.GROSS))
    assert pflicht_gross(_a("audit", sperrliste=("auth",)))
    assert not pflicht_gross(_a("audit"))
    assert ebenen(_a("audit", klasse=Klasse.TRIVIAL), _s()) == ("logik", "slop")
    assert "db" not in ebenen(_a("audit"), _s(db_bezug=False))
    assert "db" in ebenen(_a("audit", sperrliste=("datenbank",)), _s(db_bezug=False))
    assert arme(_a("diff-review")) == ("diff-review:1",)
    assert arme(_a("diff-review", klasse=Klasse.GROSS)) == ("diff-review:1", "diff-review:2")
    assert erwartet(_a("audit"), _s(), "diff-review") == ("diff-review:1",)


def test_nie_uebersprungen_sind_die_niemand_schritte() -> None:
    erwartung = {
        "triage", "planentwurf", "plankorrektur", "plan-freigabe", "umsetzung", "pruefungen",
        "befunde", "pull-request", "f-sammeln", "f-ursache", "f-wege", "f-validieren", "f-freigabe",
    }  # fmt: skip
    assert erwartung <= kette.NIE_UEBERSPRINGEN
    for erlaubt in ("chat", "erkundung", "plan-review", "audit", "diff-review", "deploy-live"):
        assert erlaubt not in kette.NIE_UEBERSPRINGEN


def test_plankorrektur_speichert_nur_den_plan_aus_der_schemaausgabe() -> None:
    """05 §10.6: Ausgabe `{plan, aenderungen}`; `aenderungen` gehört nicht in `plan_entwurf`."""
    ausgabe = {"plan": {"schritte": [1, 2, 3]}, "aenderungen": [{"anlass": "x", "was": "y"}]}
    w = wirkung(_a("plankorrektur", plan_runde=1), _l("plankorrektur", ausgabe=ausgabe), _s())
    assert _felder(w)["plan_entwurf"] == {"schritte": [1, 2, 3]}
    w = wirkung(_a("plankorrektur", plan_runde=3), _l("plankorrektur", ausgabe=ausgabe), _s())
    assert _felder(w)["plan_entwurf"] == {"schritte": [1, 2, 3]}
