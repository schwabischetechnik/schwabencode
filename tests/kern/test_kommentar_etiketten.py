# SPDX-License-Identifier: EUPL-1.2
"""`kommentar.soll_etiketten` (docs/spec/04 §3): Etiketten aus dem Stand der Aufgabe."""

from dataclasses import replace

from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.kommentar import soll_etiketten
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
)

BASIS = Aufgabe(id=1, schritt="umsetzung", klasse=Klasse.GROSS)


def _lauf(schritt: str, zustand: LaufZustand, runde: int = 0) -> Lauf:
    return Lauf(1, 1, schritt, LaufArt.KI, zustand, runde=runde)


def test_grundetiketten_schritt_kette_und_klasse() -> None:
    assert soll_etiketten(BASIS) == {
        "schwabencode",
        "kette/haupt",
        "schritt/umsetzung",
        "klasse/gross",
    }


def test_unterlauf_traegt_das_etikett_seines_schritts() -> None:
    assert "schritt/audit" in soll_etiketten(replace(BASIS, schritt="audit:db"))


def test_vor_der_triage_gibt_es_keine_klasse() -> None:
    for schritt in ("chat", "triage"):
        etiketten = soll_etiketten(replace(BASIS, schritt=schritt))
        assert not any(e.startswith("klasse/") for e in etiketten)


def test_fehlerkette_hat_kein_klassenetikett() -> None:
    etiketten = soll_etiketten(replace(BASIS, kette=Kette.FEHLER, schritt="f-sammeln"))
    assert "kette/fehler" in etiketten
    assert not any(e.startswith("klasse/") for e in etiketten)


def test_pausiert() -> None:
    etiketten = soll_etiketten(replace(BASIS, zustand=AufgabeZustand.PAUSIERT))
    assert "pausiert" in etiketten
    assert "wartet-auf-mensch" not in etiketten


def test_menschschritte_warten_auf_den_menschen() -> None:
    for schritt in ("entscheidungen", "plan-freigabe"):
        assert "wartet-auf-mensch" in soll_etiketten(replace(BASIS, schritt=schritt))


def test_ergebnis_mit_menschlicher_annahme_wartet_nur_im_aktuellen_durchgang() -> None:
    aufgabe = replace(BASIS, schritt="pull-request", durchgang=2)
    assert "wartet-auf-mensch" in soll_etiketten(
        aufgabe, (_lauf("pull-request", LaufZustand.ERGEBNIS, 2),)
    )
    assert "wartet-auf-mensch" not in soll_etiketten(
        aufgabe, (_lauf("pull-request", LaufZustand.ERGEBNIS, 1),)
    )
    assert "wartet-auf-mensch" not in soll_etiketten(
        aufgabe, (_lauf("pull-request", LaufZustand.ANGENOMMEN, 2),)
    )
    assert "wartet-auf-mensch" not in soll_etiketten(aufgabe)


def test_wartet_nur_in_aktiven_aufgaben() -> None:
    for zustand in (
        AufgabeZustand.PAUSIERT,
        AufgabeZustand.ABGESCHLOSSEN,
        AufgabeZustand.ABGEBROCHEN,
    ):
        etiketten = soll_etiketten(replace(BASIS, schritt="plan-freigabe", zustand=zustand))
        assert "wartet-auf-mensch" not in etiketten


def test_fremder_lauf_im_ergebnis_laesst_nicht_warten() -> None:
    aufgabe = replace(BASIS, schritt="triage")
    assert "wartet-auf-mensch" not in soll_etiketten(
        aufgabe, (_lauf("erkundung", LaufZustand.ERGEBNIS),)
    )


def test_pull_request_im_ergebnis_wartet_auf_den_merge() -> None:
    aufgabe = replace(BASIS, schritt="pull-request")
    assert "wartet-auf-mensch" in soll_etiketten(
        aufgabe, (_lauf("pull-request", LaufZustand.ERGEBNIS),)
    )


def test_offene_entscheidung_nach_erledigten_laeufen_wartet() -> None:
    for schritt in ("befunde", "pruefungen"):
        aufgabe = replace(BASIS, schritt=schritt)
        erledigt = (_lauf(schritt, LaufZustand.ANGENOMMEN),)
        assert "wartet-auf-mensch" in soll_etiketten(aufgabe, erledigt)
        # Ohne Läufe oder mit einem offenen Lauf steht die Kette nicht wegen einer Entscheidung.
        assert "wartet-auf-mensch" not in soll_etiketten(aufgabe)
        offen = erledigt + (_lauf(schritt, LaufZustand.LAEUFT),)
        assert "wartet-auf-mensch" not in soll_etiketten(aufgabe, offen)


def test_automatische_annahme_wartet_nie() -> None:
    aufgabe = replace(BASIS, schritt="erkundung")
    assert "wartet-auf-mensch" not in soll_etiketten(
        aufgabe, (_lauf("erkundung", LaufZustand.ERGEBNIS),)
    )


def test_unbekannter_schritt_wartet_nicht_und_traegt_sein_etikett() -> None:
    etiketten = soll_etiketten(replace(BASIS, schritt="gibt-es-nicht"))
    assert "wartet-auf-mensch" not in etiketten
    assert "schritt/gibt-es-nicht" in etiketten
