# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-0b): `annehmen` mit geänderten Feldern (09 Z.92, 05 §10.F2, A194, A195).

Bei `triage`, `chat:entwurf` und `f-ursache` (dort nur `gewaehlt` und `absicht`) ändert der Mensch
Felder vor der Annahme. Die Felder ersetzen die der obersten Ebene, alle Prüfungen sehen das
zusammengesetzte Ergebnis, `rohausgaben` behält die KI-Ausgabe. Jedes andere Feld und jeder andere
Schritt wird abgelehnt, der Lauf bleibt im Zustand `ergebnis`."""

import json
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.definition import schemaordner
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, voll
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "erkundung", "f-wege", "triage"})

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)


def _laufend(
    schritt: str, kette: Kette = Kette.HAUPT, **kw: Any
) -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    """Eine Aufgabe im Schritt `schritt` mit einem laufenden KI-Lauf dieses Schritts."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=kette, schritt=schritt, **kw))
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=aktuelle_runde(a, schritt),
        )
    )
    return Dienst(sp, ki_wege=KI_WEGE), sp, a, lauf


def _jetzt(sp: MemSpeicher, a: Aufgabe, lauf: Lauf) -> Lauf:
    return next(x for x in sp.laeufe(a.id) if x.id == lauf.id)


def _ki_ursache() -> dict[str, Any]:
    """Die KI-Ausgabe von `f-ursache`: `gewaehlt` ist `null` (05 Z.508), schemagültig."""
    ki = voll("f-ursache", gewaehlt=None)
    assert schema.validieren(_aufgeloest("f-ursache"), ki) == []
    return ki


def _ursache_mit_ergebnis() -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf, dict[str, Any]]:
    d, sp, a, lauf = _laufend("f-ursache", Kette.FEHLER, issue_nr=5)
    ki = _ki_ursache()
    d.lauf_ergebnis(a.id, lauf.id, ki, rohausgaben=(json.dumps(ki),))
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS
    return d, sp, a, lauf, ki


# --- Tabelle --------------------------------------------------------------------------------


def test_tabelle_annahme_felder_nach_09_z92() -> None:
    """Schlüssel ist die Laufkennung; jedes Feld steht im Schema des Schritts (Tabellenfall)."""
    assert set(schema.ANNAHME_FELDER) == {"triage", "chat:entwurf", "f-ursache"}
    for kennung, felder in schema.ANNAHME_FELDER.items():
        eigenschaften = set(_aufgeloest(schemaordner(kennung))["properties"])
        assert felder <= eigenschaften, kennung
    # `triage` und `chat:entwurf`: alle Felder des Schemas; `f-ursache`: nur die zwei aus 09 Z.92.
    assert schema.ANNAHME_FELDER["triage"] == set(_aufgeloest("triage")["properties"])
    assert schema.ANNAHME_FELDER["chat:entwurf"] == set(_aufgeloest("chat-entwurf")["properties"])
    assert schema.ANNAHME_FELDER["f-ursache"] == {"gewaehlt", "absicht"}


# --- Fall E: erlaubtes Feld -----------------------------------------------------------------


def test_e_gewaehlt_wird_bei_der_annahme_gesetzt_rohausgaben_bleiben() -> None:
    d, sp, a, lauf, ki = _ursache_mit_ergebnis()
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna", geaenderte_felder={"gewaehlt": 2})
    danach = _jetzt(sp, a, lauf)
    assert danach.zustand is LaufZustand.ANGENOMMEN
    assert danach.ausgabe["gewaehlt"] == 2
    assert {k: v for k, v in danach.ausgabe.items() if k != "gewaehlt"} == {
        k: v for k, v in ki.items() if k != "gewaehlt"
    }
    assert danach.rohausgaben == (json.dumps(ki),)
    assert danach.ausgabe != json.loads(danach.rohausgaben[0])
    assert sp.aufgaben[a.id].schritt == "f-wege"


def test_e_ohne_geaenderte_felder_fehlt_der_kandidat() -> None:
    """Ohne den Wert des Menschen bleibt `gewaehlt` `null`: die Annahme wird abgelehnt."""
    d, sp, a, lauf, ki = _ursache_mit_ergebnis()
    for leer in (None, {}):
        with pytest.raises(Abgelehnt, match="Kandidat gewählt"):
            d.annehmen(ENTW, a.id, lauf.id, nutzer="anna", geaenderte_felder=leer)
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS
    assert _jetzt(sp, a, lauf).ausgabe == ki


def test_e_zusammengesetztes_ergebnis_wird_gegen_das_schema_geprueft() -> None:
    d, sp, a, lauf, ki = _ursache_mit_ergebnis()
    with pytest.raises(Abgelehnt, match="Ausgabe ungültig: /absicht"):
        d.annehmen(
            ENTW,
            a.id,
            lauf.id,
            nutzer="anna",
            geaenderte_felder={"gewaehlt": 2, "absicht": "kaputt"},
        )
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS
    assert _jetzt(sp, a, lauf).ausgabe == ki


# --- Fall F: falsches Feld ------------------------------------------------------------------


def test_f_fremdes_feld_wird_abgelehnt() -> None:
    d, sp, a, lauf, ki = _ursache_mit_ergebnis()
    umgedreht = list(reversed(ki["kandidaten"]))
    # Das zusammengesetzte Ergebnis wäre schemagültig und hätte einen gewählten Kandidaten.
    zusammen = {**ki, "gewaehlt": 2, "kandidaten": umgedreht}
    assert schema.validieren(_aufgeloest("f-ursache"), zusammen) == []
    with pytest.raises(Abgelehnt) as fehler:
        d.annehmen(
            ENTW,
            a.id,
            lauf.id,
            nutzer="anna",
            geaenderte_felder={"gewaehlt": 2, "kandidaten": umgedreht},
        )
    text = str(fehler.value)
    assert "kandidaten" in text and "f-ursache" in text, text
    assert "Kandidat gewählt" not in text
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS
    assert _jetzt(sp, a, lauf).ausgabe == ki
    assert sp.aufgaben[a.id].schritt == "f-ursache"


def test_f_unbefugter_erfaehrt_nichts_ueber_die_felder() -> None:
    """A195: die Feldprüfung steht nach dem Rechtetor."""
    d, sp, a, lauf, _ki = _ursache_mit_ergebnis()
    with pytest.raises(Abgelehnt, match="Rolle reicht nicht"):
        d.annehmen(
            Akteur(Rolle.LESER),
            a.id,
            lauf.id,
            nutzer="anna",
            geaenderte_felder={"kandidaten": []},
        )


# --- Fall C: Chat-Entwurf -------------------------------------------------------------------


def test_c_titel_des_chat_entwurfs_wird_geaendert() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=None))
    d = Dienst(sp, ki_wege=KI_WEGE)
    chat_nachricht_beantwortet(d, sp, a, "Die Begrüßung soll den Namen nennen.")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    entwurf = sp.laeufe(a.id)[-1]
    assert entwurf.schritt == "chat:entwurf"
    assert d.lauf_begonnen(a.id, entwurf.id, BEGINN)
    d.lauf_ergebnis(a.id, entwurf.id, voll("chat"))
    d.annehmen(ENTW, a.id, entwurf.id, nutzer="anna", geaenderte_felder={"titel": "x"})
    danach = _jetzt(sp, a, entwurf)
    assert danach.zustand is LaufZustand.ANGENOMMEN
    assert danach.ausgabe["titel"] == "x"


# --- Fall S: falscher Schritt ---------------------------------------------------------------


def test_s_schritt_ohne_aenderbare_felder_lehnt_ab() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="plan-freigabe", issue_nr=5))
    ausgabe = voll("plan-freigabe")
    assert "grund" in _aufgeloest("plan-freigabe")["properties"]
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="plan-freigabe",
            art=LaufArt.MENSCH,
            zustand=LaufZustand.ERGEBNIS,
            runde=aktuelle_runde(a, "plan-freigabe"),
            ausgabe=ausgabe,
        )
    )
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).annehmen(
            LEITUNG, a.id, lauf.id, nutzer="anna", geaenderte_felder={"grund": "x"}
        )
    text = str(fehler.value)
    assert "plan-freigabe" in text and "grund" in text and "nicht änderbar" in text, text
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS
    assert _jetzt(sp, a, lauf).ausgabe == ausgabe


# --- Gegenfall: triage ----------------------------------------------------------------------


def test_gegenfall_triage_mit_geaenderter_klasse_wird_angenommen() -> None:
    d, sp, a, lauf = _laufend("triage")
    d.lauf_ergebnis(a.id, lauf.id, voll("triage", klasse="normal"))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna", geaenderte_felder={"klasse": "gross"})
    danach = _jetzt(sp, a, lauf)
    assert danach.zustand is LaufZustand.ANGENOMMEN
    assert danach.ausgabe["klasse"] == "gross"
    assert sp.aufgaben[a.id].klasse == "gross"
