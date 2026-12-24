"""T-002 / G-001:AC-07 (A4d): `klasse` hat die Vorgabe `unbestimmt`, `triage` setzt sie.

Fundstellen: 02 §Aufgabe (`klasse`: `unbestimmt`, `trivial`, `normal`, `gross`, Vorgabe
`unbestimmt`), 03 §5 (`triage`: `klasse` und `sperrliste` aus der Ausgabe setzen),
03 §7 (Klasse wird nie gesenkt),
05 §10.1 (Werkzeug-Treffer hebt auf mindestens `gross`), docs/annahmen.md A85 (`unbestimmt` nach
der Triage).
"""

from typing import Any

import pytest

from schwabencode_kern.kette import (
    Aufgabe,
    Lauf,
    Stand,
    arme,
    ebenen,
    eintritt,
    klassen_max,
    pflicht_gross,
    wirkung,
)
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll


def _a(schritt: str, **kw: Any) -> Aufgabe:
    return Aufgabe(id=1, schritt=schritt, issue_nr=5, **kw)


def _l(schritt: str, **kw: Any) -> Lauf:
    return Lauf(
        id=9,
        aufgabe_id=1,
        schritt=schritt,
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        runde=0,
        **kw,
    )


def _klasse_nach_triage(a: Aufgabe, ausgabe: dict[str, Any]) -> Klasse:
    # A4h-1: die Ausgabe ist vollständig (`voll`), die Felder des Falls überschreiben sie.
    w = wirkung(a, _l("triage", ausgabe={**voll("triage"), **ausgabe}), Stand(laeufe=()))
    felder = dict(w.felder)
    klasse = felder["klasse"]
    assert isinstance(klasse, Klasse)
    return klasse


def test_unbestimmt_ist_der_niedrigste_wert() -> None:
    assert [k.value for k in Klasse] == ["unbestimmt", "trivial", "normal", "gross"]
    assert Klasse.UNBESTIMMT.rang < Klasse.TRIVIAL.rang < Klasse.NORMAL.rang < Klasse.GROSS.rang


def test_vorgabe_der_aufgabe_ist_unbestimmt() -> None:
    assert Aufgabe(id=1).klasse is Klasse.UNBESTIMMT


@pytest.mark.parametrize("gemeldet", ["trivial", "normal", "gross"])
def test_erste_triage_setzt_die_gemeldete_klasse(gemeldet: str) -> None:
    assert _klasse_nach_triage(_a("triage"), {"klasse": gemeldet}) is Klasse(gemeldet)


def test_erste_triage_darf_von_unbestimmt_auf_trivial_gehen() -> None:
    """Kein Senken: `unbestimmt` liegt unter `trivial` (03 §7)."""
    assert _klasse_nach_triage(_a("triage", klasse=Klasse.UNBESTIMMT), {"klasse": "trivial"}) is (
        Klasse.TRIVIAL
    )


@pytest.mark.parametrize(
    ("schon", "gemeldet", "erwartet"),
    [
        (Klasse.GROSS, "trivial", Klasse.GROSS),
        (Klasse.GROSS, "normal", Klasse.GROSS),
        (Klasse.NORMAL, "trivial", Klasse.NORMAL),
        (Klasse.TRIVIAL, "trivial", Klasse.TRIVIAL),
        (Klasse.TRIVIAL, "normal", Klasse.NORMAL),
    ],
)
def test_zweite_triage_senkt_eine_gesetzte_klasse_nicht(
    schon: Klasse, gemeldet: str, erwartet: Klasse
) -> None:
    assert _klasse_nach_triage(_a("triage", klasse=schon), {"klasse": gemeldet}) is erwartet


def test_pruefungen_senkt_eine_gesetzte_klasse_nicht() -> None:
    for schon in (Klasse.TRIVIAL, Klasse.NORMAL, Klasse.GROSS):
        w = wirkung(_a("pruefungen", klasse=schon), _l("pruefungen"), Stand(laeufe=()))
        assert dict(w.felder)["klasse"].rang >= schon.rang


def test_sperrliste_der_ausgabe_hebt_die_klasse_nicht() -> None:
    """03 Z.114: beide Felder aus der Ausgabe. Die Hebung hängt an `werkzeug_treffer` (A86)."""
    k = _klasse_nach_triage(_a("triage"), {"klasse": "trivial", "sperrliste": ["auth"]})
    assert k is Klasse.TRIVIAL


def test_triage_ohne_gueltige_klasse_bleibt_unbestimmt() -> None:
    """Ein Wert, der keine Klasse ist, wird nicht stillschweigend `normal`."""
    assert _klasse_nach_triage(_a("triage"), {"klasse": 3}) is Klasse.UNBESTIMMT


def test_klassen_max_mit_unbestimmt() -> None:
    assert klassen_max(Klasse.UNBESTIMMT, Klasse.TRIVIAL) is Klasse.TRIVIAL
    assert klassen_max(Klasse.TRIVIAL, Klasse.UNBESTIMMT) is Klasse.TRIVIAL


# --- Leser der Klasse: Verhalten bei `unbestimmt` (A85: wie `normal`, nie wie `trivial`) --------


@pytest.mark.parametrize("schritt", ["erkundung", "plan-review"])
def test_unbestimmt_ueberspringt_keinen_pflichtschritt(schritt: str) -> None:
    w = eintritt(_a(schritt, klasse=Klasse.UNBESTIMMT), Stand(laeufe=()))
    assert [n.art for n in w.neue_laeufe] == [LaufArt.KI]


def test_unbestimmt_ueberspringt_den_diff_review_nicht() -> None:
    w = eintritt(_a("diff-review", klasse=Klasse.UNBESTIMMT), Stand(laeufe=()))
    assert [n.art for n in w.neue_laeufe] == [LaufArt.KI]


def test_trivial_nach_der_triage_greift_die_abkuerzung() -> None:
    """Der Fund: Ein gemeldetes `trivial` darf nicht verloren gehen (03 §7)."""
    a = _a("triage")
    w = wirkung(a, _l("triage", ausgabe=voll("triage", klasse="trivial")), Stand(laeufe=()))
    nach = Aufgabe(id=1, schritt="erkundung", issue_nr=5, klasse=dict(w.felder)["klasse"])
    assert [n.art for n in eintritt(nach, Stand(laeufe=())).neue_laeufe] == [LaufArt.UEBERSPRUNGEN]


def test_unbestimmt_audit_ebenen_wie_nicht_trivial() -> None:
    assert ebenen(_a("audit", klasse=Klasse.UNBESTIMMT), Stand(laeufe=())) == ebenen(
        _a("audit", klasse=Klasse.NORMAL), Stand(laeufe=())
    )


def test_unbestimmt_ist_nicht_gross() -> None:
    a = _a("audit", klasse=Klasse.UNBESTIMMT)
    assert not pflicht_gross(a)
    assert arme(a) == ("diff-review:1",)


def test_unbestimmt_hat_kein_klassenetikett() -> None:
    """04 §3 kennt nur `klasse/trivial|normal|gross`."""
    from schwabencode_kern.kommentar import soll_etiketten

    etiketten = soll_etiketten(_a("erkundung", klasse=Klasse.UNBESTIMMT))
    assert not any(e.startswith("klasse/") for e in etiketten)


def test_fehlerkette_hebt_unbestimmt_und_trivial_auf_normal() -> None:
    """`f-freigabe` setzt mindestens `normal` (03 §5); die Rangzahlen haben sich verschoben."""
    for schon in (Klasse.UNBESTIMMT, Klasse.TRIVIAL, Klasse.NORMAL):
        a = _a("f-freigabe", klasse=schon, plan_entwurf={"x": 1})
        w = wirkung(
            a,
            _l("f-freigabe", ausgabe={"weg": "a"}),
            Stand(laeufe=(), fixplaene={"a": {"fix": 1}}),
        )
        assert dict(w.felder)["klasse"] is Klasse.NORMAL
    a = _a("f-freigabe", klasse=Klasse.GROSS, plan_entwurf={"x": 1})
    w = wirkung(
        a, _l("f-freigabe", ausgabe={"weg": "a"}), Stand(laeufe=(), fixplaene={"a": {"fix": 1}})
    )
    assert dict(w.felder)["klasse"] is Klasse.GROSS


def test_pruefungen_ohne_fund_laesst_unbestimmt_stehen() -> None:
    a = _a("pruefungen", klasse=Klasse.UNBESTIMMT)
    w = wirkung(a, _l("pruefungen"), Stand(laeufe=()))
    assert dict(w.felder)["klasse"] is Klasse.UNBESTIMMT


def test_pruefungen_mit_fund_hebt_unbestimmt_auf_gross() -> None:
    """03 §7: Der Diff berührt die Sperrliste, dann mindestens `gross`."""
    a = _a("pruefungen", klasse=Klasse.UNBESTIMMT)
    w = wirkung(a, _l("pruefungen"), Stand(laeufe=(), funde=("auth",)))
    assert dict(w.felder)["klasse"] is Klasse.GROSS
