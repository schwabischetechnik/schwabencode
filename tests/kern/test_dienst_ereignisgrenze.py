# SPDX-License-Identifier: EUPL-1.2
"""V4b-1 „Ereignisgrenze im Dienst“ (Entscheidung V-10, 03 §9, 02 Z.344, 03 Z.107).

Jedes öffentliche Ereignis des Dienstes läuft in der Transaktion des Speichers
(`Speicher.ereignis`); eine Ablehnung nimmt alles zurück. Die Fälle rufen die Methoden nackt, ohne
Umschluss im Fall. Die Einspeisung der Ablehnung sitzt im Speicher (`Bricht`), damit der Dienst
vor der Ablehnung schon geschrieben hat."""

import ast
import copy
import inspect
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

import pytest

from schwabencode_kern import dienst as dienst_modul
from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst, _in_transaktion, _meldend
from schwabencode_kern.kette import (
    OFFEN_LAUF,
    Aufgabe,
    Chatnachricht,
    ChatRolle,
    Lauf,
    Projekt,
)
from schwabencode_kern.zustand import Kette, Klasse, LaufArt, LaufZustand, Rolle, grundkennung
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.chat import chat_nachricht_beantwortet, wartende_chat_nachricht
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "chat:entwurf",
        "chat:nachricht",
        "diff-review:1",
        "erkundung",
        "f-sammeln",
        "f-ursache",
        "f-wege",
        "plankorrektur",
        "triage",
        "umsetzung:n1",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
KOPF = "k" * 40
MERGE = "m" * 40


class Bricht(MemSpeicher):
    """Lehnt an der benannten Schreibstelle ab, solange `bricht` sie nennt."""

    def __init__(self) -> None:
        super().__init__()
        self.bricht: str | None = None

    def _probe(self, wo: str) -> None:
        if self.bricht == wo:
            raise Abgelehnt(f"Probe {wo}")

    def lauf_anlegen(self, lauf: Lauf) -> Lauf:
        self._probe("lauf_anlegen")
        return super().lauf_anlegen(lauf)

    def outbox_anlegen(self, aufgabe_id: int, eintrag: Any) -> None:
        self._probe("outbox_anlegen")
        super().outbox_anlegen(aufgabe_id, eintrag)

    def aufgabe_speichern(self, aufgabe: Aufgabe) -> None:
        self._probe("aufgabe_speichern")
        super().aufgabe_speichern(aufgabe)


class Zaehlt(MemSpeicher):
    """Zählt die Eintritte in `ereignis` (mit der Tiefe beim Eintritt); die Liste liegt an der
    Klasse, weil eine Rücknahme `__dict__` ersetzt."""

    eintritte: ClassVar[list[int]] = []

    @contextmanager
    def ereignis(self) -> Iterator[None]:
        Zaehlt.eintritte.append(self._tiefe)
        with super().ereignis():
            yield


def _neu() -> tuple[Dienst, Bricht]:
    sp = Bricht()
    return Dienst(sp, ki_wege=KI_WEGE), sp


def _bild(sp: MemSpeicher) -> dict[str, Any]:
    """Der ganze Zustand des Speichers ohne die Einspeisung."""
    return copy.deepcopy({k: v for k, v in vars(sp).items() if k != "bricht"})


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _fehlgeschlagener_deploy(sp: MemSpeicher) -> Aufgabe:
    a = _bei(sp, "deploy-integration", kopf_commit=KOPF)
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="deploy-integration",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.FEHLGESCHLAGEN,
            runde=a.durchgang,
            **lauf_felder("deploy-integration", {}),
        )
    )
    return a


# --- Wächter (Pflichtfall 2) -------------------------------------------------------------------


OHNE_GRENZE = {"definition", "herkunft"}


def _oeffentliche_defs(klasse: type) -> set[str]:
    baum = ast.parse(inspect.getsource(klasse))
    kopf = baum.body[0]
    assert isinstance(kopf, ast.ClassDef)
    return {
        n.name for n in kopf.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
    }


# Die beiden Hüllen erkennt der Wächter am Codeobjekt ihrer inneren Funktion: Alle Hüllen einer Art
# teilen es. `hasattr(f, "__wrapped__")` genügt nicht, denn `_meldend` (A1357) legt über JEDE
# öffentliche Methode ein `__wrapped__`, auch über eine ohne Transaktion.
GRENZE = _in_transaktion(lambda self: None).__code__
MELDUNG = _meldend(lambda self: None).__code__


def _kette(f: Callable[..., Any]) -> Iterator[Callable[..., Any]]:
    """Die Funktion und alles, was sie über `__wrapped__` umhüllt."""
    while f is not None:
        yield f
        f = getattr(f, "__wrapped__", None)  # type: ignore[assignment]


def _umschlossen(klasse: type) -> set[str]:
    """Die öffentlichen Methoden, deren Hüllenkette die Transaktionshülle enthält."""
    return {
        n
        for n, f in vars(klasse).items()
        if not n.startswith("_") and any(getattr(g, "__code__", None) is GRENZE for g in _kette(f))
    }


def _meldend_umschlossen(klasse: type) -> set[str]:
    """Die öffentlichen Methoden, deren äußerste Hülle `_meldend` ist (A1357)."""
    return {
        n
        for n, f in vars(klasse).items()
        if not n.startswith("_") and getattr(f, "__code__", None) is MELDUNG
    }


def test_waechter_jede_oeffentliche_methode_liegt_in_der_grenze() -> None:
    defs = _oeffentliche_defs(Dienst)
    assert defs  # Positivkontrolle: die Liste ist nicht leer
    assert dienst_modul._OHNE_TRANSAKTION == OHNE_GRENZE
    assert OHNE_GRENZE <= defs
    assert _umschlossen(Dienst) == defs - OHNE_GRENZE  # genau die mit Transaktion
    assert _meldend_umschlossen(Dienst) == defs  # und jede öffentliche Methode meldet (A1357)
    for name in defs - OHNE_GRENZE:
        f = getattr(Dienst, name)
        assert f.__name__ == name
        assert f.__qualname__ == f"Dienst.{name}"
        assert inspect.signature(f) == inspect.signature(f.__wrapped__)
    assert list(inspect.signature(Dienst.annehmen).parameters) == [
        "self",
        "ak",
        "aufgabe_id",
        "lauf_id",
        "nutzer",
        "erwartete_version",
        "geaenderte_felder",  # K3 (A4o-0b, A194): die Felder, die der Mensch geändert hat
    ]
    assert not hasattr(vars(Dienst)["_recht"], "__wrapped__")  # private Methoden: ohne Grenze


def test_waechter_erkennt_eine_methode_ohne_grenze() -> None:
    class Probe:
        def a(self) -> None: ...

        def b(self) -> None: ...

        def c(self) -> None: ...

        def d(self) -> None: ...

    Probe.a = _in_transaktion(Probe.a)  # type: ignore[method-assign]
    Probe.c = _meldend(Probe.c)  # type: ignore[method-assign]
    Probe.d = _meldend(_in_transaktion(Probe.d))  # type: ignore[method-assign]
    # b liegt ohne Grenze und fällt auf, c trägt nur die Meldehülle und zählt NICHT als umschlossen
    assert _umschlossen(Probe) == {"a", "d"}
    assert _meldend_umschlossen(Probe) == {"c", "d"}


# --- Die drei Methoden, die der Treiber nie ruft (Pflichtfall 3) -------------------------------


def test_aufgabe_aus_issue_nimmt_bei_ablehnung_alles_zurueck() -> None:
    d, sp = _neu()
    vorher = _bild(sp)
    sp.bricht = "lauf_anlegen"
    with pytest.raises(Abgelehnt, match="Probe lauf_anlegen"):
        d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    assert _bild(sp) == vorher
    assert sp.aufgaben == {}
    sp.bricht = None
    a = d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    assert a.issue_nr == 7
    assert [x.schritt for x in sp.laeufe(a.id)] == ["chat", "triage"]


def test_chat_rohdaten_laeuft_in_der_grenze() -> None:
    sp = Zaehlt()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(LEITUNG, "anna")
    sp.chatnachricht_anlegen(
        Chatnachricht(aufgabe_id=a.id, rolle=ChatRolle.NUTZER, text="Hallo Welt", nutzer=NUTZER)
    )
    Zaehlt.eintritte.clear()
    roh = d.chat_rohdaten(a.id)
    assert Zaehlt.eintritte == [0]
    assert len(roh) == 1
    assert "Hallo Welt" in roh[0]
    assert sp._tiefe == 0


def test_folgeaufgabe_anlegen_nimmt_bei_ablehnung_alles_zurueck() -> None:
    d, sp = _neu()
    a = _fehlgeschlagener_deploy(sp)
    vorher = _bild(sp)
    sp.bricht = "outbox_anlegen"
    with pytest.raises(Abgelehnt, match="Probe outbox_anlegen"):
        d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    assert _bild(sp) == vorher
    assert len(sp.aufgaben) == 1
    sp.bricht = None
    assert d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna").kette is Kette.FEHLER
    assert len(sp.aufgaben) == 2


# --- Verschachtelung (Pflichtfall 4) -----------------------------------------------------------


def test_handergebnis_ruft_zurueckweisen_ablehnung_nimmt_alles_zurueck() -> None:
    d, sp = _neu()
    a = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1]}, plan_runde=1)
    vorher = _bild(sp)
    ausgabe = {"entscheidung": "zurueckweisen", "grund": "zu grob", "plan": None}
    sp.bricht = "aufgabe_speichern"  # nach dem Lauf der Zurückweisung, im inneren Ereignis
    with pytest.raises(Abgelehnt, match="Probe aufgabe_speichern"):
        d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    assert _bild(sp) == vorher
    assert sp.laeufe(a.id) == ()
    assert sp._tiefe == 0
    sp.bricht = None  # Kontrolle: ohne Ablehnung schreibt dasselbe Ereignis
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    assert LaufZustand.ZURUECKGEWIESEN in [x.zustand for x in sp.laeufe(a.id)]
    assert sp._tiefe == 0


def test_innere_ereignisse_gehoeren_zur_aeusseren_transaktion() -> None:
    d, sp = _neu()
    a = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1]}, plan_runde=1)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="außen"):
        with sp.ereignis():
            d.zurueckweisen(LEITUNG, a.id, "zu grob", nutzer="anna")  # innen erfolgreich
            assert sp.laeufe(a.id)  # der innere Schreibvorgang ist da
            assert sp._tiefe == 1  # der innere Aufruf hat die Tiefe nicht verlassen
            raise Abgelehnt("außen")
    assert _bild(sp) == vorher
    assert sp._tiefe == 0


# --- MemSpeicher nach der Rücknahme (Pflichtfall 5) --------------------------------------------


def test_speicher_nach_ruecknahme_ist_wie_ohne_ablehnung() -> None:
    d, sp = _neu()
    leer = _bild(sp)
    sp.bricht = "lauf_anlegen"
    for _ in range(2):  # die zweite Ablehnung in Folge wird ebenfalls zurückgenommen
        with pytest.raises(Abgelehnt, match="Probe"):
            d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
        assert _bild(sp) == leer
        assert sp._tiefe == 0
    sp.bricht = None
    a = d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    d2, sp2 = _neu()
    b = d2.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    assert a == b  # gleiche Kennungen: der Lauf-Zähler ist mit zurückgesetzt
    assert _bild(sp) == _bild(sp2)
    assert sp._tiefe == 0


# --- Die neun Stellen „abgelehnt, Stand unverändert“ (V4b-2) -----------------------------------
# Jede Methode wird nackt gerufen; die Grenze kommt aus dem Dienst. Setup: je Fall ein Aufbau, der
# eine Ablehnung nach schon geschriebenem Stand auslöst (zweiter Lauf, wartende Nachricht/Ebene).
# K8e (A726): Annahme und Merge brechen die übrigen offenen Läufe des Schritts ab, statt an ihnen
# zu scheitern. P01, P02, P03, P06 und P09b lehnen darum am Altbestand im Folgeschritt ab
# (`_altbestand`), nachdem der Abbruch schon geschrieben ist; die Rücknahme umfasst ihn.

_GLEICH = "Es läuft schon ein Lauf"
Aufbau = Callable[[], tuple[MemSpeicher, Callable[[], object]]]


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    art = LaufArt.PROGRAMM if schritt in ("pruefungen", "pull-request", "befunde") else LaufArt.KI
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def _altbestand(sp: MemSpeicher, a: Aufgabe, kennung: str) -> None:
    """Ein wartender Lauf des Folgeschritts als Altbestand am Speicher (wie A4t-1): Der Eintritt
    dort legt denselben Lauf an, `anlage_ablehnung` lehnt ab (`_GLEICH`)."""
    _lauf(sp, a, kennung, LaufZustand.WARTEND)


def _zweiter_lauf(schritt: str, **kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    """Ein Ergebnis liegt vor und ein zweiter Lauf desselben Schritts ist gestartet."""
    d, sp = _neu()
    a = _bei(sp, schritt, **kw)
    erg = _lauf(sp, a, schritt, LaufZustand.ERGEBNIS, ausgabe=voll(schritt))
    d.lauf_starten(ENTW, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    return d, sp, a, erg


def _pr_mit_zweitem_lauf(sp: MemSpeicher) -> tuple[Dienst, Aufgabe]:
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=4)
    pruefungen = voll("pruefungen", commit=KOPF)
    _lauf(sp, a, "pruefungen", LaufZustand.ANGENOMMEN, commit=KOPF, ausgabe=pruefungen)
    pr = voll("pull-request", pr_nr=4, kopf_commit=KOPF)
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, ausgabe=pr)
    d.lauf_starten(LEITUNG, a.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="schreiber")
    return d, a


def _audit_mit_wartender_db(d: Dienst, sp: MemSpeicher, slop_laeuft: bool) -> Aufgabe:
    """Alle Ebenen außer `audit:slop` angenommen; `audit:slop` läuft oder wartet; danach startet
    `lauf_starten` die schon angenommene Ebene `audit:db` erneut (wartend)."""
    ebenen = ("db", "logik", "effizienz", "redundanz", "security", "slop")
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    for e in ebenen:
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, kennung=f"audit:{e}", nutzer="anna", modellprofil="schreiber"
        )
    for x in list(sp.laeufe(a.id)):
        if x.schritt == "audit:slop":
            if slop_laeuft:
                assert d.lauf_begonnen(a.id, x.id, BEGINN)
            continue
        assert d.lauf_begonnen(a.id, x.id, BEGINN)
        d.lauf_ergebnis(a.id, x.id, voll(x.schritt))
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, kennung="audit:db", nutzer="anna", modellprofil="schreiber"
    )
    return a


def _p01(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Bitte Login bauen")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    entwurf = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, entwurf.id, BEGINN)
    d.lauf_ergebnis(a.id, entwurf.id, voll("chat"))
    d.chat_nachricht(ENTW, a.id, "noch etwas", nutzer=NUTZER)
    if altbestand:
        _altbestand(sp, a, "triage")
    return sp, lambda: d.annehmen(ENTW, a.id, entwurf.id, nutzer="anna")


def _p02(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp, a, erg = _zweiter_lauf("triage")
    if altbestand:
        _altbestand(sp, a, "erkundung")
    return sp, lambda: d.annehmen(ENTW, a.id, erg.id, nutzer="anna")


def _p03(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp, a, erg = _zweiter_lauf("f-ursache", kette=Kette.FEHLER)
    if altbestand:
        _altbestand(sp, a, "f-wege")
    return sp, lambda: d.annehmen(ENTW, a.id, erg.id, nutzer="anna")


def _p04() -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp, a, erg = _zweiter_lauf("f-ursache", kette=Kette.FEHLER)
    return sp, lambda: d.zurueckweisen(ENTW, a.id, "falsch", lauf_id=erg.id, nutzer="anna")


def _p06(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    wartende_chat_nachricht(d, sp, a)
    if altbestand:
        _altbestand(sp, a, "triage")
    return sp, lambda: d.handergebnis(ENTW, a.id, voll("chat"), nutzer="anna")


def _p09b(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    sp = MemSpeicher(Projekt(integration_automatisch=True))
    d, a = _pr_mit_zweitem_lauf(sp)
    if altbestand:
        _altbestand(sp, a, "deploy-integration")
    return sp, lambda: d.pr_gemergt(a.id, MERGE, 4, kopf=sp.aufgaben[a.id].kopf_commit)


def _q1(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp = _neu()
    a = _bei(sp, "befunde")
    liste = befunde_liste(0, 1)
    (f1,) = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=1, befunde=liste)
    _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.lauf_starten(ENTW, a.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="schreiber")
    if altbestand:
        _altbestand(sp, a, "umsetzung:n1")
    return sp, lambda: d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")


def _q2(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp = _neu()
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=True)
    if altbestand:
        _altbestand(sp, a, "diff-review:1")
    slop = next(x for x in sp.laeufe(a.id) if x.schritt == "audit:slop")
    return sp, lambda: d.lauf_ergebnis(a.id, slop.id, voll("audit:slop"))


def _q3(altbestand: bool = True) -> tuple[MemSpeicher, Callable[[], object]]:
    d, sp = _neu()
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=False)
    if altbestand:
        _altbestand(sp, a, "diff-review:1")
    return sp, lambda: d.ueberspringen(LEITUNG, a.id, "bekannt", nutzer="anna")


NEUN_STELLEN = [
    pytest.param(_p01, _GLEICH, id="P01-annehmen-chat-wartende-nachricht"),
    pytest.param(_p02, _GLEICH, id="P02-annehmen-triage-zweiter-lauf"),
    pytest.param(_p03, _GLEICH, id="P03-annehmen-f-ursache-zweiter-lauf"),
    pytest.param(_p04, "Es läuft schon ein Lauf", id="P04-zurueckweisen-f-ursache-zweiter-lauf"),
    pytest.param(_p06, _GLEICH, id="P06-handergebnis-chat-wartende-nachr"),
    pytest.param(_p09b, _GLEICH, id="P09b-pr_gemergt-integration_automatisch"),
    # K8f (A730, A732): Q1–Q3 verlassen den Schritt und brechen den wartenden Lauf ab; die
    # Ablehnung kommt jetzt vom Altbestand im Folgeschritt, wie bei P01–P09b (K8e).
    pytest.param(_q1, _GLEICH, id="Q1-befund_entscheiden-wartende-befunde"),
    pytest.param(_q2, _GLEICH, id="Q2-lauf_ergebnis-audit-wartende-db"),
    pytest.param(_q3, _GLEICH, id="Q3-ueberspringen-audit-wartende-db"),
]


@pytest.mark.parametrize(("aufbau", "text"), NEUN_STELLEN)
def test_abgelehntes_ereignis_aendert_den_stand_nicht(aufbau: Aufbau, text: str) -> None:
    sp, aufruf = aufbau()
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match=re.escape(text)):
        aufruf()
    assert _bild(sp) == vorher
    assert sp._tiefe == 0


# K8e (Kalt-Review): Der Altbestand allein erzwingt die Ablehnung auch ohne den Abbruch. Die
# Gegenprobe ohne ihn zeigt je Fall, dass das Ereignis gelingt und die übrigen offenen Läufe des
# Schritts `abgebrochen` endet (A726, A727, A730); ohne den Abbruch beim Verlassen würde sie
# abgelehnt.
AufbauK8e = Callable[[bool], tuple[MemSpeicher, Callable[[], object]]]
K8E_STELLEN = [
    pytest.param(_p01, "chat", id="P01"),
    pytest.param(_p02, "triage", id="P02"),
    pytest.param(_p03, "f-ursache", id="P03"),
    pytest.param(_p06, "chat", id="P06"),
    pytest.param(_p09b, "pull-request", id="P09b"),
    pytest.param(_q1, "befunde", id="Q1"),
    pytest.param(_q2, "audit", id="Q2"),
    pytest.param(_q3, "audit", id="Q3"),
]


@pytest.mark.parametrize(("aufbau", "schritt"), K8E_STELLEN)
def test_ohne_altbestand_gelingt_das_ereignis_und_bricht_ab(
    aufbau: AufbauK8e, schritt: str
) -> None:
    sp, aufruf = aufbau(False)
    aufruf()
    (aid,) = sp.aufgaben
    im_schritt = [x for x in sp.laeufe(aid) if grundkennung(x.schritt) == schritt]
    assert [x.schritt for x in im_schritt if x.zustand in OFFEN_LAUF] == []
    assert any(x.zustand is LaufZustand.ABGEBROCHEN for x in im_schritt)
