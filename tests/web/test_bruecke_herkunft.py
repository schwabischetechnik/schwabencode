# SPDX-License-Identifier: EUPL-1.2
from unittest.mock import patch

import pytest
from django.db.models import QuerySet

from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben.models import Schrittlauf
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.laeufe import bruecke
from tests.hilfen.spiegel import Ursprung
from tests.web.handlung_hilfen import aufgabe, bereit, instanzprofil, lauf, lauf_zeile

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]
MELDUNG = "Definition seit der Anlage ge\u00e4ndert"
VOR = {"schritt.toml": "[modell]\ntemperatur = 0.3"}
NACH = {"schritt.toml": "[modell]\ntemperatur = 0.4"}


def _commits(spiegel: Ursprung, dateien: dict[str, str]) -> None:
    for name, inhalt in dateien.items():
        spiegel.commit(f".schwabencode/schritte/triage/{name}", inhalt)


def _start(
    monkeypatch: pytest.MonkeyPatch,
    spiegel: Ursprung,
    *,
    vorher: dict[str, str] | None = None,
    nachher: dict[str, str] | None = None,
) -> tuple[Schrittlauf, str, list[dict[str, object]]]:
    """Legt den Lauf nach den Dateien `vorher` an und ändert den Hauptzweig vor dem Start um
    `nachher` (Dateiname im Schrittordner, Inhalt)."""
    _commits(spiegel, vorher or {})
    b = bereit(monkeypatch, hauptzweig="main")
    instanzprofil("klein")
    alt, quelle = dienst_fuer(b.projekt).herkunft("triage")
    x = lauf(
        b,
        aufgabe(b, "triage"),
        "triage",
        LaufZustand.WARTEND,
        modellprofil="klein",
        definition_hash=alt,
        definition_quelle=quelle,
    )
    _commits(spiegel, nachher or {})
    with patch.object(QuerySet, "update", autospec=True, side_effect=QuerySet.update) as probe:
        bruecke.lauf_starten_und_ausfuehren(x.id)
    zeile = lauf_zeile(x)
    assert zeile.zustand == LaufZustand.ERGEBNIS, zeile.fehler
    if not nachher:
        assert (zeile.definition_hash, zeile.definition_quelle) == (alt, quelle)
    return (
        zeile,
        alt,
        [
            r.kwargs
            for r in probe.call_args_list
            if r.args[0].model is Schrittlauf
            and {"definition_hash", "definition_quelle"}.intersection(r.kwargs)
        ],
    )


def test_hash_abweichung_wird_nachgezogen(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    x, alt, updates = _start(monkeypatch, planspiegel, nachher=NACH)
    assert x.definition_hash != alt
    neu, quelle = dienst_fuer(x.aufgabe.projekt).herkunft(x.schritt)
    assert (x.definition_hash, x.definition_quelle) == (neu, quelle)
    assert updates == [{"definition_hash": neu, "definition_quelle": "projekt"}]


def test_projekt_zu_projekt_mit_neuem_hash(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    x, alt, updates = _start(monkeypatch, planspiegel, vorher=VOR, nachher=NACH)
    assert x.definition_hash != alt and x.definition_quelle == "projekt"
    assert updates == [{"definition_hash": x.definition_hash, "definition_quelle": "projekt"}]


def test_reiner_quellwechsel_bei_gleichem_hash(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    gleich = (bruecke.SCHRITTE / "triage" / "prompt.md").read_text(encoding="utf-8")
    x, alt, updates = _start(monkeypatch, planspiegel, nachher={"prompt.md": gleich})
    assert (x.definition_hash, x.definition_quelle) == (alt, "projekt")
    assert updates == [{"definition_hash": alt, "definition_quelle": "projekt"}]


def test_abweichung_im_protokoll(monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung) -> None:
    x, _, _ = _start(monkeypatch, planspiegel, nachher=NACH)
    assert [e["text"] for e in x.protokoll].count(MELDUNG) == 1


def test_gleicher_hash_schreibt_nichts(
    monkeypatch: pytest.MonkeyPatch, planspiegel: Ursprung
) -> None:
    x, _, updates = _start(monkeypatch, planspiegel)
    assert updates == []
    assert all(e["text"] != MELDUNG for e in x.protokoll)
