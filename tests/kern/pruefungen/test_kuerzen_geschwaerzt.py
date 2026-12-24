"""Ausgehender Text: erst schwärzen, dann kürzen (K9, A760).

Ein Geheimnis, das über die Grenze reicht, darf nicht halb abgeschnitten sichtbar bleiben: Nach
dem Kürzen erkennt `schwaerzen` den Rest nicht mehr, sobald er kürzer als `BRUCHSTUECK_MIN` ist
(A885; dem Muster fehlt das Ende). Die Mutante „erst kürzen, dann schwärzen“ zeigt genau das und
wird rot gemessen.

Die Geheimnisse stehen offen im Test, nie aus Teilen zusammengesetzt (Eigentümer 08.12., Freigabe
14.12.2026), entgegen 08 Abschnitt 3 letzter Absatz. Zeilen in Geheimnisform tragen eine
Freigabemarke.
"""

from collections.abc import Callable, Iterable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern.pruefungen.geheimnisse import (
    BRUCHSTUECK_MIN,
    LUECKE,
    kuerzen_geschwaerzt,
    schwaerzen,
)

BEKANNT = "kommentar-wert-zum-test-4711"
PASSWORT = "geheim99xyz"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026
ADRESSE = "postgres://konto:geheim99xyz@db/werk"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026  # noqa: E501
VORLAUF = "x" * 20

Kuerzer = Callable[..., str]


def _mutante(text: str, grenze: int, *, bekannt: Iterable[str] = (), ende: bool = False) -> str:
    """Die falsche Reihenfolge: erst kürzen, dann schwärzen."""
    stueck = text[-grenze:] if ende and grenze else ("" if ende else text[:grenze])
    return schwaerzen(stueck, bekannt=bekannt)


def _sichtbar(geheim: str, aus: str) -> bool:
    """Ist ein Stück des Geheimnisses von mindestens drei Zeichen zu sehen (Anfang oder Ende)?"""
    return any(geheim[:n] in aus or geheim[-n:] in aus for n in range(3, len(geheim) + 1))


def _grenze_quer_durch_den_wert(kuerzen: Kuerzer) -> None:
    """Die Grenze läuft Zeichen für Zeichen über den bekannten Wert und über das Muster."""
    for geheim, mitte, bekannt in ((BEKANNT, BEKANNT, (BEKANNT,)), (PASSWORT, ADRESSE, ())):
        # Seit 14.12. steht der Wert in ADRESSE doppelt, nicht mehr aus PASSWORT gebaut: Weicht
        # eine Stelle ab, prüfte die Schleife einen Wert, der gar nicht im Text steht.
        assert geheim in mitte, (geheim, mitte)
        for ende, text in (
            (False, VORLAUF + mitte + " danach"),
            (True, "davor " + mitte + VORLAUF),
        ):
            for grenze in range(len(VORLAUF), len(text) + 1):
                aus = kuerzen(text, grenze, bekannt=bekannt, ende=ende)
                assert len(aus) <= grenze
                assert not _sichtbar(geheim, aus), (ende, grenze, aus)


def test_wert_an_der_grenze_wird_geschwaerzt_nicht_halbiert() -> None:
    _grenze_quer_durch_den_wert(kuerzen_geschwaerzt)


def test_gegenprobe_mutante_erst_kuerzen_wird_rot() -> None:
    with pytest.raises(AssertionError):
        _grenze_quer_durch_den_wert(_mutante)


def test_genau_an_der_grenze_bleibt_vom_wert_nichts() -> None:
    text = VORLAUF + BEKANNT
    aus = kuerzen_geschwaerzt(text, len(text), bekannt=(BEKANNT,))
    assert aus == VORLAUF + "[geschwärzt]"
    rest = len(VORLAUF) + BRUCHSTUECK_MIN - 1  # A885: ein Rest ab 12 Zeichen wird geschwärzt
    assert _mutante(text, rest, bekannt=(BEKANNT,)) == VORLAUF + BEKANNT[: BRUCHSTUECK_MIN - 1]


@given(text=st.text(alphabet="abcdef ghij.,\n", max_size=300), grenze=st.integers(0, 400))
def test_ohne_geheimnis_ist_es_ein_gewoehnlicher_schnitt(text: str, grenze: int) -> None:
    assert kuerzen_geschwaerzt(text, grenze) == text[:grenze]
    assert kuerzen_geschwaerzt(text, grenze, ende=True) == (text[-grenze:] if grenze else "")


@given(text=st.text(alphabet="abcdef ghij.,\n", max_size=300), grenze=st.integers(0, 400))
def test_mitte_behaelt_anfang_und_ende_je_zur_haelfte(text: str, grenze: int) -> None:
    """02 Z.261 (Deployprotokoll): Anfang und Ende je zur Hälfte, nie über der Grenze."""
    aus = kuerzen_geschwaerzt(text, grenze, mitte=True)
    assert len(aus) <= grenze
    if len(text) <= grenze:
        assert aus == text
    elif grenze > len(LUECKE):
        vorn, luecke, hinten = aus.partition(LUECKE)
        assert luecke and len(aus) == grenze
        assert text.startswith(vorn) and text.endswith(hinten)
        assert len(vorn) - len(hinten) in (0, 1)


def test_mitte_schwaerzt_vor_dem_schnitt() -> None:
    text = "a" * 30 + BEKANNT + "b" * 30
    for grenze in range(len(LUECKE) + 2, len(text)):
        assert not _sichtbar(
            BEKANNT, kuerzen_geschwaerzt(text, grenze, bekannt=(BEKANNT,), mitte=True)
        )


def test_negative_grenze_und_nackter_wert_werden_abgewiesen() -> None:
    with pytest.raises(ValueError):
        kuerzen_geschwaerzt("text", -1)
    with pytest.raises(TypeError):
        kuerzen_geschwaerzt("text", 3, bekannt=BEKANNT)  # type: ignore[arg-type]  # Absicht: falscher Typ
    with pytest.raises(ValueError):
        kuerzen_geschwaerzt("text", 3, ende=True, mitte=True)
