# SPDX-License-Identifier: EUPL-1.2
"""R11 (03 §10) gehaltvoll: Kein KI-Lauf hat in `eingabe` eine blinde Quelle (T-002 B1, A4n-1, A96).

Die Kette (`test_kette_eigenschaften`) erreicht die blinden Schritte kaum. Darum läuft diese
Eigenschaft direkt über `ausfuehren` mit Schein-KI, für jede mitgelieferte Definition mit nicht
leerem `blind`. Die Liste errechnet der Test aus `schritte/`. Die Rohdaten enthalten ALLE blinden
Quellen der Definition und zufällige weitere, sonst nähme ein fehlender Filter nie eine blinde
Quelle auf."""

import json
import os
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from schwabencode_kern import paket
from schwabencode_kern.ausfuehrer import Modellprofil, ausfuehren, eingabe_json
from schwabencode_kern.definition import QUELLENKATALOG, Definition, Frage, PaketQuelle, laden
from schwabencode_kern.llm import Antwort, Nachricht
from schwabencode_kern.paket import PaketFehler, Profil
from tests.hilfen.ausgabe import voll
from tests.hilfen.uhr import FestUhr, SammelMelder

SCHRITTE = Path(__file__).resolve().parents[2] / "schritte"

# Zählung für die Belege: nur mit SC_BELEG_ZAEHLUNG, sonst tut sie nichts.
_GEZAEHLT: Counter[str] = Counter()


def _definitionen_mit_blind() -> dict[str, Definition]:
    """Alle Definitionen unter `schritte/` mit nicht leerem `blind`, errechnet."""
    gefunden: dict[str, Definition] = {}
    for toml in sorted(SCHRITTE.glob("*/schritt.toml")):
        d = laden(SCHRITTE, toml.parent.name)
        if d.blind:
            gefunden[d.kennung] = d
    return gefunden


DEFINITIONEN = _definitionen_mit_blind()


def _zaehlung_ausgeben() -> None:
    print("ZAEHLUNG Definitionen mit blind:", sorted(DEFINITIONEN), file=sys.stderr)
    print("ZAEHLUNG Faelle mit blinder Quelle:", dict(_GEZAEHLT), file=sys.stderr)


if os.environ.get("SC_BELEG_ZAEHLUNG"):
    import atexit

    atexit.register(_zaehlung_ausgeben)


class _Rohdaten:
    def __init__(self, roh: dict[str, str | Sequence[str]]) -> None:
        self.roh = roh

    def holen(self) -> dict[str, str | Sequence[str]]:
        return dict(self.roh)

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> dict[str, str | Sequence[str]]:
        return {}


class _ScheinKi:
    ist_schein = True

    def __init__(self, ausgabe: dict[str, Any]) -> None:
        self.ausgabe = ausgabe

    def anfragen(
        self,
        nachrichten: list[Nachricht],
        schema: dict[str, Any],
        *,
        modell: str,
        temperatur: float,
        max_ausgabe_token: int,
        zeitlimit_s: int,
        name: str = "antwort",
    ) -> Antwort:
        felder = schema.get("properties")
        teil = {k: v for k, v in self.ausgabe.items() if felder is None or k in felder}
        return Antwort(json.dumps(teil), 1, 1, 0)


def _ausgabe(kennung: str) -> dict[str, Any]:
    """Schemagültige Ausgabe; `befund-linse` hat Schein-Antworten je Linse, jede passt."""
    if kennung == "befund-linse":
        teil: dict[str, Any] = json.loads(
            (SCHRITTE.parent / "tests/hilfen/schein/befund-linse/ausfuehrung.json").read_text(
                encoding="utf-8"
            )
        )
        return teil
    return voll(kennung)


def _quellenlisten(d: Definition) -> list[tuple[str, bool]]:
    """Die (Quelle, Pflicht)-Paare, aus denen `ausfuehren` Pakete baut."""
    if d.zerlegung == "je_frage" and d.fragen:
        listen = [f.quellen or d.paket for f in d.fragen]
    else:
        listen = [d.paket]
    return [(q.quelle, q.pflicht) for liste in listen for q in liste]


def test_die_liste_der_blinden_definitionen_ist_nicht_leer() -> None:
    assert DEFINITIONEN, "keine mitgelieferte Definition mit `blind` gefunden"


@settings(max_examples=100, deadline=None)
@given(
    kennung=st.sampled_from(sorted(DEFINITIONEN)),
    weitere=st.dictionaries(
        st.sampled_from(sorted(QUELLENKATALOG)), st.text(max_size=40), max_size=6
    ),
    text=st.text(min_size=1, max_size=40),
)
def test_r11_keine_blinde_quelle_in_der_eingabe(
    kennung: str, weitere: dict[str, str], text: str
) -> None:
    d = DEFINITIONEN[kennung]
    pflicht = {q for q, p in _quellenlisten(d) if p}
    namen = {q for q, _ in _quellenlisten(d)}
    roh: dict[str, str | Sequence[str]] = {n: f"Text zu {n}" for n in sorted(namen | set(d.blind))}
    roh.update({k: v for k, v in weitere.items() if k not in pflicht})
    roh[sorted(d.blind)[0]] = text  # eine blinde Quelle mit zufälligem Inhalt
    ebene = sorted(d.ebenen)[0] if d.ebenen else None
    erg = ausfuehren(
        d,
        Modellprofil("schein", "schein"),
        _Rohdaten(roh),
        _ScheinKi(_ausgabe(kennung)),
        FestUhr(),
        SammelMelder(),
        ebene=ebene,
    )
    benutzt = {q["name"] for paket in eingabe_json(erg.eingabe) for q in paket["quellen"]}
    assert not benutzt & set(d.blind), f"blinde Quelle in eingabe: {sorted(benutzt & set(d.blind))}"
    assert pflicht <= benutzt, f"Pflichtquelle fehlt: {sorted(pflicht - benutzt)}"
    _GEZAEHLT["gesamt"] += 1
    _GEZAEHLT[kennung] += 1
    assert set(d.blind) <= set(roh), "Rohdaten enthalten nicht alle blinden Quellen"


@pytest.mark.parametrize("kennung", sorted(DEFINITIONEN))
def test_jede_blinde_definition_laeuft_einmal_durch(kennung: str) -> None:
    d = DEFINITIONEN[kennung]
    roh: dict[str, str | Sequence[str]] = {
        n: f"Text zu {n}" for n in sorted({q for q, _ in _quellenlisten(d)} | set(d.blind))
    }
    ebene = sorted(d.ebenen)[0] if d.ebenen else None
    erg = ausfuehren(
        d,
        Modellprofil("schein", "schein"),
        _Rohdaten(roh),
        _ScheinKi(_ausgabe(kennung)),
        FestUhr(),
        SammelMelder(),
        ebene=ebene,
    )
    assert erg.eingabe


@settings(max_examples=60, deadline=None)
@given(
    kennung=st.sampled_from(sorted(DEFINITIONEN)),
    wahl=st.integers(0, 50),
    pflicht=st.booleans(),
    mit_frage=st.booleans(),
)
def test_blinde_quelle_am_lader_vorbei_wird_abgewiesen(
    kennung: str, wahl: int, pflicht: bool, mit_frage: bool
) -> None:
    """05 Z.179: `zusammenstellen` prüft selbst, nicht nur der Lader (Z.98). Eine Definition, die
    eine blinde Quelle doch im Paket oder in einer Frage trägt, scheitert, statt sie zu zeigen.
    Ohne `_pruefen_blind` wäre dieser Test rot; die Eigenschaft oben sieht das nicht, weil der
    Lader solche Definitionen schon abweist."""
    d = DEFINITIONEN[kennung]
    blind = sorted(d.blind)[wahl % len(d.blind)]
    quelle = PaketQuelle(blind, pflicht=pflicht)
    roh = {n: f"Text zu {n}" for n in sorted({q for q, _ in _quellenlisten(d)} | set(d.blind))}
    profil = Profil(eingabe_budget=100000, zeichen_je_token=4.0)
    if mit_frage:
        frage = Frage("f", "?", (quelle,), ())
        with pytest.raises(PaketFehler, match=blind):
            paket.zusammenstellen(d, profil, roh, frage)
    else:
        falsch = replace(d, paket=(*d.paket, quelle))
        with pytest.raises(PaketFehler, match=blind):
            paket.zusammenstellen(falsch, profil, roh)
