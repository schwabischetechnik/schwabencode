"""Bauauftrag Regel 13: Schemagültige Ausgaben führen durch den Kern.

Die Schein-Antworten unter `tests/hilfen/schein` sind gegen `schritte/<name>/schema.json`
geprüft. Jede Ausgabe hier wird zuerst gegen das Schema validiert und dann durch den Dienst
geführt. So kann der Kern kein Feld lesen, das das Schema nicht kennt (T-002).
"""

import json
from pathlib import Path
from typing import Any

from schwabencode_kern import schema
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "plan-review",
        "umsetzung:n1",
    }
)

WURZEL = Path(__file__).resolve().parents[2]
KOPF = "k" * 40


def _gueltig(schritt: str, ausgabe: dict[str, Any]) -> dict[str, Any]:
    s = json.loads((WURZEL / "schritte" / schritt / "schema.json").read_text(encoding="utf-8"))
    assert schema.validieren(s, ausgabe) == [], schritt
    return ausgabe


def _schein(schritt: str, name: str = "antwort.json") -> dict[str, Any]:
    pfad = WURZEL / "tests" / "hilfen" / "schein" / schritt / name
    return _gueltig(schritt, json.loads(pfad.read_text(encoding="utf-8")))


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    art = LaufArt.PROGRAMM if schritt == "pruefungen" else LaufArt.KI
    kw.setdefault("runde", aktuelle_runde(a, schritt))
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            **kw,
        )
    )


def _pruefungen(sperrliste: list[str], gescheitert: int) -> dict[str, Any]:
    basis = _schein("pruefungen")
    eintrag = basis["pruefungen"][0]
    nicht_bestanden = {**eintrag, "bestanden": False, "exit_code": 1, "sperrend": True}
    ausgabe = {
        **basis,
        "pruefungen": [eintrag, *([nicht_bestanden] * gescheitert)],
        "sperrliste": sperrliste,
        "bestanden": gescheitert == 0,
        "commit": KOPF,  # A9: der gemeldete Commit ist der geprüfte kopf_commit der Aufgabe
    }
    return _gueltig("pruefungen", ausgabe)


def test_pruefungen_sperrliste_wird_uebernommen_und_hebt_die_klasse() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "pruefungen", kopf_commit=KOPF, klasse=Klasse.NORMAL)
    lauf = _lauf(sp, a, "pruefungen", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, lauf.id, _pruefungen(["datenbank", "zahlung"], 0))
    neu = sp.aufgaben[a.id]
    assert neu.sperrliste == ("datenbank", "zahlung")
    assert neu.klasse is Klasse.GROSS
    assert neu.schritt == "audit"


def test_pruefungen_gescheiterte_zaehlen_als_nacharbeit() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "pruefungen", kopf_commit=KOPF)
    lauf = _lauf(sp, a, "pruefungen", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, lauf.id, _pruefungen([], 2))
    neu = sp.aufgaben[a.id]
    assert neu.schritt == "umsetzung"
    assert len(neu.nacharbeit) == 2


def test_entscheidungen_antworten_werden_gezaehlt() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "entscheidungen", klasse=Klasse.NORMAL, plan_entwurf={"schritte": [1]})
    _lauf(sp, a, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=_schein("planentwurf"))
    _lauf(sp, a, "entscheidungen", LaufZustand.ANGENOMMEN, ausgabe=_schein("entscheidungen"))
    assert d._stand(sp.aufgaben[a.id]).beantwortete_entscheidungen == 1


def test_offene_entscheidungen_des_plans_zaehlen_als_liste() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    ohne = _bei(sp, "entscheidungen", klasse=Klasse.NORMAL)
    _lauf(sp, ohne, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=_schein("planentwurf"))
    mit = _bei(sp, "entscheidungen", klasse=Klasse.NORMAL)
    _lauf(
        sp,
        mit,
        "planentwurf",
        LaufZustand.ANGENOMMEN,
        ausgabe=_schein("planentwurf", "antwort.offene-entscheidung.json"),
    )
    assert d._stand(sp.aufgaben[ohne.id]).offene_entscheidungen == 0
    assert d._stand(sp.aufgaben[mit.id]).offene_entscheidungen == 1
    assert d._stand(sp.aufgaben[mit.id]).beantwortete_entscheidungen == 0


def test_plankorrektur_und_f_freigabe_ueber_den_dienst() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "plankorrektur", klasse=Klasse.NORMAL, plan_runde=1, plan_grenze=3)
    lauf = _lauf(sp, a, "plankorrektur", LaufZustand.LAEUFT)
    ausgabe = _schein("plankorrektur")
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert sp.aufgaben[a.id].plan_entwurf == ausgabe["plan"]
