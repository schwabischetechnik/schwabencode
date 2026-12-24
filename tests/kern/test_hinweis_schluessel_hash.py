# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 (A4b3): der Hinweis-Schlüssel trägt einen kurzen Hash des Grunds, nie den Text.
Der Grund bleibt im Klartext in der Nutzlast (04 §5, 04 §6)."""

import hashlib

from schwabencode_kern.kette import Aufgabe, hinweis

LANG = "ä" * 10_000


def _a() -> Aufgabe:
    return Aufgabe(id=7, schritt="audit", issue_nr=5)


def test_schluessel_bleibt_auch_bei_langem_grund_kurz() -> None:
    kurz = hinweis(_a(), "abgebrochen", "leitung", "x")
    lang = hinweis(_a(), "abgebrochen", "leitung", LANG)
    assert len(lang.schluessel) == len(kurz.schluessel)
    assert len(lang.schluessel) < 100


def test_grundtext_steht_nicht_im_schluessel_aber_in_der_nutzlast() -> None:
    grund = "Nicht mehr nötig, weil doppelt"
    e = hinweis(_a(), "abgebrochen", "leitung", grund)
    assert grund not in e.schluessel
    assert e.daten["grund"] == grund
    assert hinweis(_a(), "abgebrochen", "leitung", LANG).daten["grund"] == LANG


def test_schluessel_traegt_die_ersten_16_hexzeichen_von_sha256() -> None:
    grund = "Grund ü"
    erwartet = hashlib.sha256(grund.encode("utf-8")).hexdigest()[:16]
    e = hinweis(_a(), "abgebrochen", "leitung", grund)
    assert e.schluessel.endswith(f":{erwartet}")


def test_gleicher_grund_gleicher_schluessel_anderer_grund_anderer() -> None:
    e1 = hinweis(_a(), "abgebrochen", "leitung", "a")
    e2 = hinweis(_a(), "abgebrochen", "leitung", "a")
    e3 = hinweis(_a(), "abgebrochen", "leitung", "b")
    assert e1.schluessel == e2.schluessel
    assert e1.schluessel != e3.schluessel
