# SPDX-License-Identifier: EUPL-1.2
"""„Fehler melden“ (09 §4 „Neue Aufgabe“, Maske 21-fehler-melden; W5d): Formular nach 09, Anlage
über `Dienst.fehler_melden`, jedes Freitextfeld geschwärzt (A636, A751). Rechte, CSRF; der
Versionstest entfällt wie bei den anderen Anlagen (A624, A637)."""

import json
from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_web.aufgaben import fehler_melden
from schwabencode_web.aufgaben import models as m
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import bereit, ohne_csrf, senden, text

pytestmark = pytest.mark.db

# Die Muster der Schwärzung (PEM, Token usw.) prüft tests/kern/pruefungen/test_geheimnisse.py.
# Hier wird nur der ANSCHLUSS belegt: ein harmloser Wert, den die echte Kernfunktion über
# `bekannt=` schwärzt, und zwar im vollen Auszug.
WERT = "harmlos-wert-7f3a"


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _adresse(b: Besetzung) -> str:
    return f"/p/{b.projekt.kurz}/fehler/"


def _daten(**kw: Any) -> dict[str, Any]:
    return {
        "titel": "Filter verliert Treffer",
        "erwartet": "Der Filter zeigt die Aufgaben des gewählten Projekts.",
        "beobachtet": "Nach dem Wechsel bleiben alle Treffer verborgen.",
        "schritte": "1. Projekt wählen\n2. Filter setzen",
        "auszug": "",
        "umgebung": "int",
    } | kw


def _fehleraufgaben(b: Besetzung) -> Any:
    return m.Aufgabe.objects.filter(projekt=b.projekt, kette="fehler")


def test_formular_felder_nach_09(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("entwickler")).get(_adresse(b))
    assert antwort.status_code == 200
    inhalt = text(antwort)
    for feld in ("titel", "erwartet", "beobachtet", "schritte", "auszug", "umgebung"):
        assert f'name="{feld}"' in inhalt, feld
    assert "csrfmiddlewaretoken" in inhalt
    assert "Alle Textfelder werden beim Speichern geschwärzt" in inhalt


def test_fehler_melden_legt_aufgabe_der_fehlerkette_an(b: Besetzung) -> None:
    antwort = senden(b, "entwickler", _adresse(b), _daten(auszug="Fehler beim Laden"))
    assert antwort.status_code == 302
    a = _fehleraufgaben(b).get()
    assert antwort["Location"] == f"/p/{b.projekt.kurz}/a/{a.pk}/"
    assert a.titel == "Filter verliert Treffer" and a.schritt == "f-sammeln"
    assert "Nach dem Wechsel bleiben alle Treffer verborgen." in a.beschreibung
    assert "Integration" in a.beschreibung and "Fehler beim Laden" in a.beschreibung


def test_schwaerzen_ist_die_kernfunktion() -> None:
    """Keine lokale Kopie: die Ansicht benutzt die eine Schwärzung des Kerns (A299, A636)."""
    assert fehler_melden.schwaerzen is geheimnisse.schwaerzen


def _langer_auszug() -> tuple[str, list[str]]:
    """Mehrere tausend Zeichen, der Wert mitten im Text und am Ende, Leerraum außen."""
    zeilen = [
        f"{i:04d} Worker meldet Zustand ohne Befund, Puffer bei {i * 7} Byte" for i in range(120)
    ]
    zeilen[60] = f"0060 Verbindung mit {WERT} abgelehnt"
    zeilen[-1] = f"0119 letzter Eintrag {WERT}"
    return "\n  " + "\n".join(zeilen) + "\n\n", zeilen


def _durchlauf(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, kern: Callable[[str], str]
) -> tuple[list[str], str, str, list[str]]:
    """Meldet einen Fehler mit langem Auszug; `kern` ersetzt den Aufruf der Schwärzung."""
    erhalten: list[str] = []

    def wrapper(auszug: str) -> str:
        erhalten.append(auszug)
        return kern(auszug)

    monkeypatch.setattr("schwabencode_web.aufgaben.fehler_melden.schwaerzen", wrapper)
    roh, zeilen = _langer_auszug()
    assert len(roh) > 5000 and roh.count(WERT) == 2 and roh.rstrip().endswith(WERT)
    assert senden(b, "entwickler", _adresse(b), _daten(auszug=roh)).status_code == 302
    return erhalten, roh, _fehleraufgaben(b).get().beschreibung, zeilen


def test_auszug_geht_ganz_durch_die_kernschwaerzung(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die echte Kernfunktion bekommt den VOLLEN Auszug, und es wird nicht gekürzt (A636)."""
    erhalten, roh, beschreibung, zeilen = _durchlauf(
        b, monkeypatch, lambda t: geheimnisse.schwaerzen(t, bekannt=(WERT,))
    )
    # Fünf Freitextfelder gehen durch die Schwärzung (A751), der Auszug darunter ganz und einmal.
    assert len(erhalten) == 5 and erhalten.count(roh.strip()) == 1
    assert WERT not in beschreibung
    assert beschreibung.count("[geschwärzt]") == 2
    assert "0060 Verbindung mit [geschwärzt] abgelehnt" in beschreibung
    assert "0119 letzter Eintrag [geschwärzt]\n```" in beschreibung
    for zeile in zeilen[:60] + zeilen[61:-1]:
        assert zeile in beschreibung, zeile


def test_gegenprobe_ohne_schwaerzung_bliebe_der_wert_stehen(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutante: ohne den Aufruf der Kernfunktion stünde der Wert in der Beschreibung, der Test
    oben wäre also rot."""
    erhalten, roh, beschreibung, _ = _durchlauf(b, monkeypatch, lambda t: t)
    assert len(erhalten) == 5 and erhalten.count(roh.strip()) == 1
    assert beschreibung.count(WERT) == 2 and "[geschwärzt]" not in beschreibung


FREITEXTE = ("titel", "erwartet", "beobachtet", "schritte", "auszug")


def _feld_mit_wert(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, feld: str, kern: Any
) -> tuple[str, str]:
    """Meldet einen Fehler, in dem nur `feld` den harmlosen Wert trägt. Gibt getrennt zurück,
    was gespeichert ist (Titel und Beschreibung der Aufgabe) und was nach Forgejo geht (die eine
    Outbox-Zeile, aus der das Issue entsteht)."""
    monkeypatch.setattr("schwabencode_web.aufgaben.fehler_melden.schwaerzen", kern)
    daten = _daten()
    daten[feld] = f"{daten[feld] or 'Auszug'} mit {WERT} am Rand"
    assert senden(b, "entwickler", _adresse(b), daten).status_code == 302
    a = _fehleraufgaben(b).get()
    nutzlast = list(Outbox.objects.filter(aufgabe=a).values_list("nutzlast", flat=True))
    assert len(nutzlast) == 1
    return a.titel + "\n" + a.beschreibung, json.dumps(nutzlast[0], ensure_ascii=False)


@pytest.mark.parametrize("feld", FREITEXTE)
def test_jedes_freitextfeld_geht_durch_die_kernschwaerzung(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, feld: str
) -> None:
    """Leitstand 13.12.2026 (A751): JEDES Freitextfeld geht vor dem Speichern und vor dem Issue
    durch die eine Kernschwärzung, nicht nur der Auszug."""
    gespeichert, issue = _feld_mit_wert(
        b, monkeypatch, feld, lambda t: geheimnisse.schwaerzen(t, bekannt=(WERT,))
    )
    for quelle in (gespeichert, issue):
        assert WERT not in quelle
        assert "mit [geschwärzt] am Rand" in quelle


@pytest.mark.parametrize("feld", FREITEXTE)
def test_gegenprobe_je_feld_ohne_schwaerzung_bliebe_der_wert_stehen(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, feld: str
) -> None:
    """Gegenprobe: Der Wert erreicht Aufgabe UND Outbox je für sich, der Test oben misst also an
    beiden Stellen etwas."""
    gespeichert, issue = _feld_mit_wert(b, monkeypatch, feld, lambda t: t)
    assert f"mit {WERT} am Rand" in gespeichert
    assert f"mit {WERT} am Rand" in issue


def test_codezaun_im_auszug_schliesst_den_block_nicht(b: Besetzung) -> None:
    """Ein ``` im Auszug wird entschärft: der Codeblock hat genau einen Anfang und ein Ende, der
    Rest des Protokolls wird im Issue nicht als Markdown gelesen."""
    auszug = "a\n```\n## raus\n@admin"
    assert senden(b, "entwickler", _adresse(b), _daten(auszug=auszug)).status_code == 302
    beschreibung = _fehleraufgaben(b).get().beschreibung
    zaeune = [z for z in beschreibung.splitlines() if z.startswith("```")]
    assert zaeune == ["```", "```"]
    assert "` ` `\n## raus\n@admin" in beschreibung


def test_ohne_auszug_kein_abschnitt(b: Besetzung) -> None:
    assert senden(b, "entwickler", _adresse(b), _daten(umgebung="live")).status_code == 302
    a = _fehleraufgaben(b).get()
    assert "Protokollauszug" not in a.beschreibung and "Live" in a.beschreibung


@pytest.mark.parametrize("feld", ["titel", "erwartet", "beobachtet", "schritte", "umgebung"])
def test_pflichtfelder(b: Besetzung, feld: str) -> None:
    antwort = senden(b, "entwickler", _adresse(b), _daten(**{feld: ""}))
    assert antwort.status_code == 400
    assert not _fehleraufgaben(b).exists()


@pytest.mark.parametrize(("wer", "status"), [("leser", 403), ("fremder", 404)])
def test_rechte(b: Besetzung, wer: str, status: int) -> None:
    assert angemeldet(b.nutzer(wer)).get(_adresse(b)).status_code == status
    assert senden(b, wer, _adresse(b), _daten()).status_code == status
    assert not _fehleraufgaben(b).exists()


def test_ohne_csrf_abgelehnt(b: Besetzung) -> None:
    antwort = ohne_csrf(b, "entwickler").post(_adresse(b), _daten())
    assert antwort.status_code == 403
    assert not _fehleraufgaben(b).exists()


def test_nicht_eingerichtet_meldung_ohne_aufgabe(db: None, monkeypatch: pytest.MonkeyPatch) -> None:
    b = bereit(monkeypatch, eingerichtet_am=None)
    antwort = senden(b, "entwickler", _adresse(b), _daten())
    assert antwort.status_code == 400
    assert "Das Projekt ist nicht eingerichtet" in text(antwort)
    assert not _fehleraufgaben(b).exists()
