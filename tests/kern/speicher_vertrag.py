# SPDX-License-Identifier: EUPL-1.2
"""Vertragsreihe für alle Umsetzungen von `schnittstellen.Speicher` (01 §3, 02 §3, 03 §9).

Die Reihe steht in der Klasse `SpeicherVertrag`; eine Bindung erbt sie und liefert die Fixture
`umgebung`. Bindungen:
- `tests/kern/test_speicher_vertrag_mem.py`: der Speicher-Ersatz `MemSpeicher` der Kerntests.
- `tests/web/test_speicher_vertrag_django.py`: `DjangoSpeicher` gegen PostgreSQL (Marke db).

Die Reihe liest nur über die Methoden des Protokolls. Was nur eine Umsetzung kennt
(Benachrichtigung, Stand der Umgebung, Deploy-Tatsachen), prüft die Bindung selbst. Jeder
Datensatz geht mit allen Feldern hin und zurück: was der Speicher verliert, sieht der Dienst
später nicht mehr.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from schwabencode_kern.befund import Befund, BefundSatz, Pruefung, Schwere, Status
from schwabencode_kern.kette import (
    Aufgabe,
    Chatnachricht,
    ChatRolle,
    Lauf,
    Notiz,
    NotizDoppelt,
    NotizQuelle,
    OutboxEintrag,
)
from schwabencode_kern.kette import Projekt as KernProjekt
from schwabencode_kern.schnittstellen import Speicher
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    PauseGrund,
)

ZEIT = datetime(2026, 12, 13, 9, 30, tzinfo=UTC)


@dataclass
class Vertragsumgebung:
    """Was eine Bindung liefert. `nutzer` ist eine Nutzerkennung, die der Speicher kennt; `kurz`
    die Kennung seines Projekts. `einrichten(wert)` setzt, ob dieses Projekt eingerichtet ist."""

    speicher: Speicher
    nutzer: str
    kurz: str
    einrichten: Callable[[bool], None]


def _befund(i: int, **werte: Any) -> Befund:
    felder: dict[str, Any] = {
        "art": "logikfehler",
        "schwere": Schwere.KRITISCH,
        "datei": f"src/modul_{i}.py",
        "zeile": i + 3,
        "titel": f"Befund {i}",
        "stelle": f"x = {i}",
        "folge": "bricht bei leerer Liste",
        "vorschlag": "Liste vorher prüfen",
        "pruefung": Pruefung("grep", f"src/modul_{i}.py", "x =", 1),
    }
    felder.update(werte)
    return Befund(**felder)


class SpeicherVertrag:
    @pytest.fixture
    def umgebung(self) -> Vertragsumgebung:
        raise NotImplementedError("Die Bindung liefert die Fixture `umgebung`.")

    # --- Hilfen ---------------------------------------------------------------------------

    def _aufgabe(self, u: Vertragsumgebung, **werte: Any) -> Aufgabe:
        werte.setdefault("angelegt_von", u.nutzer)
        werte.setdefault("projekt", u.kurz)
        return u.speicher.aufgabe_neu(Aufgabe(id=0, **werte))

    def _lauf(self, u: Vertragsumgebung, a: Aufgabe, schritt: str = "triage", **werte: Any) -> Lauf:
        werte.setdefault("art", LaufArt.KI)
        werte.setdefault("zustand", LaufZustand.WARTEND)
        nummer = len(u.speicher.laeufe(a.id)) + 1
        werte.setdefault("nummer", nummer)
        return u.speicher.lauf_anlegen(Lauf(id=0, aufgabe_id=a.id, schritt=schritt, **werte))

    # --- Aufgabe --------------------------------------------------------------------------

    def test_aufgabe_neu_vergibt_eine_kennung_und_liest_sich_zurueck(
        self, umgebung: Vertragsumgebung
    ) -> None:
        a = self._aufgabe(umgebung, titel="Login bauen")
        b = self._aufgabe(umgebung, titel="Logout bauen")
        assert a.id > 0 and b.id > 0 and a.id != b.id
        assert umgebung.speicher.aufgabe_sperren(a.id) == a
        assert a.projekt == umgebung.kurz
        assert a.angelegt_von == umgebung.nutzer

    def test_aufgabe_speichern_haelt_jedes_feld(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        voll = replace(
            a,
            kette=Kette.FEHLER,
            zustand=AufgabeZustand.PAUSIERT,
            schritt="plan-review",
            klasse=Klasse.NORMAL,
            sperrliste=("datenbank", "auth"),
            plan_entwurf={"ziel": "Entwurf", "schritte": [{"nr": 1, "dateien": ["a.py"]}]},
            plan={"ziel": "Plan", "schritte": [{"nr": 1, "dateien": ["b.py"]}]},
            plan_runde=2,
            plan_grenze=4,
            pruef_runde=1,
            durchgang=3,
            nacharbeit=({"nr": 1, "dateien": ["c.py"], "ziel": "nachbessern"},),
            issue_nr=12,
            titel="Titel",
            beschreibung="Beschreibung",
            zweig="schwabencode/12-titel",
            basis_commit="b" * 40,
            kopf_commit="k" * 40,
            pr_nr=7,
            merge_commit="m" * 40,
            pause_grund=PauseGrund.NUTZER,
            version=5,
        )
        umgebung.speicher.aufgabe_speichern(voll)
        assert umgebung.speicher.aufgabe_sperren(a.id) == voll

    def test_aufgabe_zu_issue(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung, issue_nr=41)
        self._aufgabe(umgebung, issue_nr=42)
        assert umgebung.speicher.aufgabe_zu_issue(41) == a
        assert umgebung.speicher.aufgabe_zu_issue(99) is None

    def test_epic_kennung_der_ausloesenden_aufgabe(self, umgebung: Vertragsumgebung) -> None:
        """A274: Die auslösende Aufgabe trägt ihre eigene Kennung, die Unteraufgaben dieselbe."""
        a = self._aufgabe(umgebung)
        umgebung.speicher.aufgabe_speichern(replace(a, epic=a.id))
        b = self._aufgabe(umgebung, epic=a.id, schritt="triage")
        ohne = self._aufgabe(umgebung)
        assert umgebung.speicher.aufgabe_sperren(a.id).epic == a.id
        assert umgebung.speicher.aufgabe_sperren(b.id).epic == a.id
        assert umgebung.speicher.aufgabe_sperren(ohne.id).epic is None

    def test_projekt_der_aufgabe(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        assert isinstance(umgebung.speicher.projekt(a.id), KernProjekt)

    def test_projekt_eingerichtet(self, umgebung: Vertragsumgebung) -> None:
        umgebung.einrichten(True)
        assert umgebung.speicher.projekt_eingerichtet(umgebung.kurz) is True
        umgebung.einrichten(False)
        assert umgebung.speicher.projekt_eingerichtet(umgebung.kurz) is False

    # --- Lauf -----------------------------------------------------------------------------

    def test_laeufe_in_anlagereihenfolge_und_je_aufgabe(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        b = self._aufgabe(umgebung)
        x = self._lauf(umgebung, a, "chat", art=LaufArt.UEBERSPRUNGEN, grund="aus Formular")
        y = self._lauf(umgebung, a, "triage")
        z = self._lauf(umgebung, b, "chat")
        assert x.id != y.id != z.id
        assert umgebung.speicher.laeufe(a.id) == (x, y)
        assert umgebung.speicher.laeufe(b.id) == (z,)

    def test_lauf_aendern_haelt_jedes_feld(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        alt = "sha256:" + "a" * 64
        herkunft = {"definition_hash": alt, "definition_quelle": "projekt"}
        lauf = self._lauf(umgebung, a, "audit:logik", runde=2, prioritaet=5, **herkunft)
        voll = replace(
            lauf,
            zustand=LaufZustand.ZURUECKGEWIESEN,
            ausgeloest_von=umgebung.nutzer,
            ausgefuehrt_von=umgebung.nutzer,
            entschieden_von=umgebung.nutzer,
            grund="zu grob",
            ausgabe={"zusammenfassung": "Gut.", "befunde": []},
            eingabe=[{"quelle": "diff", "inhalt": "+x"}],
            rohausgaben=("{kaputt", '{"zusammenfassung": "Gut."}'),
            definition_hash="sha256:" + "d" * 64,
            definition_quelle="anwendung",
            modellprofil="pruefer",
            fehler="",
            begonnen_am=ZEIT,
            eingabe_hash="sha256:" + "e" * 64,
            gekuerzt=True,
            modell="beispiel-modell",
            beendet_am=ZEIT.replace(minute=33),
            dauer_ms=192000,
            token_eingabe=1200,
            token_ausgabe=300,
        )
        umgebung.speicher.lauf_aendern(voll)
        # Alle übrigen Felder kommen an, die Herkunft bleibt die der Anlage (A1570).
        erwartet = replace(voll, definition_hash=alt, definition_quelle="projekt")
        assert umgebung.speicher.laeufe(a.id) == (erwartet,)

    def test_lauf_ohne_paket_ausgabe_und_nutzer(self, umgebung: Vertragsumgebung) -> None:
        """Leere Werte bleiben leer: `eingabe` None (kein Paket, A412), `ausgabe` {}, Nutzer
        None."""
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "pruefungen", art=LaufArt.PROGRAMM, eingabe=None)
        (gelesen,) = umgebung.speicher.laeufe(a.id)
        assert gelesen == lauf
        assert gelesen.eingabe is None and gelesen.ausgabe == {}
        assert gelesen.ausgeloest_von is None and gelesen.fehler == ""
        mit_fehler = replace(lauf, zustand=LaufZustand.FEHLGESCHLAGEN, fehler="Zeitlimit")
        umgebung.speicher.lauf_aendern(mit_fehler)
        assert umgebung.speicher.laeufe(a.id) == (mit_fehler,)

    def test_deploy_lauf_mit_commit_als_eingabe(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(
            umgebung, a, "deploy-integration", art=LaufArt.PROGRAMM, eingabe={"commit": "m" * 40}
        )
        assert umgebung.speicher.laeufe(a.id) == (lauf,)

    # --- Befund ---------------------------------------------------------------------------

    def _satz(self, a: Aufgabe, lauf: Lauf, i: int, **werte: Any) -> BefundSatz:
        felder: dict[str, Any] = {
            "aufgabe": a.id,
            "lauf": lauf.id,
            "weitere_laeufe": (),
            "fingerabdruck": f"{i:016x}",
            "runde": 1,
            "quelle": "audit:logik",
            "befund": _befund(i),
        }
        felder.update(werte)
        return BefundSatz(**felder)

    def test_befunde_je_runde_in_anlegereihenfolge(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "audit:logik")
        erster = self._satz(a, lauf, 2)
        zweiter = self._satz(a, lauf, 1)
        andere_runde = self._satz(a, lauf, 3, runde=2)
        for s in (erster, zweiter, andere_runde):
            umgebung.speicher.befund_anlegen(s)
        assert umgebung.speicher.befunde(a.id, 1) == (erster, zweiter)
        assert umgebung.speicher.befunde(a.id, 2) == (andere_runde,)
        assert umgebung.speicher.befunde(a.id, 3) == ()

    def test_befund_haelt_jedes_feld(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        l1 = self._lauf(umgebung, a, "diff-review:a", zustand=LaufZustand.ANGENOMMEN)
        l2 = self._lauf(umgebung, a, "diff-review:b", zustand=LaufZustand.ANGENOMMEN)
        l3 = self._lauf(umgebung, a, "audit:logik", zustand=LaufZustand.ANGENOMMEN)
        satz = self._satz(
            a,
            l1,
            1,
            weitere_laeufe=(l3.id, l2.id),
            quelle="diff-review:a",
            beleg={"befehl": "grep", "treffer": 1},
            status=Status.GEWOLLT,
            status_grund="src/a.py:3 so gewollt",
            entschieden_von=umgebung.nutzer,
        )
        ohne_ort = self._satz(
            a,
            l1,
            2,
            befund=_befund(2, datei=None, zeile=None, pruefung=None, folge="", vorschlag=""),
        )
        umgebung.speicher.befund_anlegen(satz)
        umgebung.speicher.befund_anlegen(ohne_ort)
        assert umgebung.speicher.befunde(a.id, 1) == (satz, ohne_ort)

    def test_befund_aendern_ersetzt_den_satz_mit_gleichem_schluessel(
        self, umgebung: Vertragsumgebung
    ) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "audit:logik")
        weiterer = self._lauf(umgebung, a, "audit:db")
        satz = self._satz(a, lauf, 1)
        anderer = self._satz(a, lauf, 2)
        umgebung.speicher.befund_anlegen(satz)
        umgebung.speicher.befund_anlegen(anderer)
        neu = replace(
            satz,
            weitere_laeufe=(weiterer.id,),
            status=Status.ANGENOMMEN,
            status_grund="bewusst",
            entschieden_von=umgebung.nutzer,
        )
        umgebung.speicher.befund_aendern(neu)
        assert umgebung.speicher.befunde(a.id, 1) == (neu, anderer)
        zurueck = replace(neu, weitere_laeufe=(), status=Status.BELEGT, status_grund="")
        umgebung.speicher.befund_aendern(replace(zurueck, entschieden_von=""))
        assert umgebung.speicher.befunde(a.id, 1)[0] == replace(zurueck, entschieden_von="")

    def test_befund_aendern_ohne_satz_wirft(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "audit:logik")
        with pytest.raises(KeyError):
            umgebung.speicher.befund_aendern(self._satz(a, lauf, 9))

    # --- Chat und Notiz -------------------------------------------------------------------

    def test_chatnachrichten_aelteste_zuerst(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "chat")
        n1 = Chatnachricht(a.id, ChatRolle.NUTZER, "Bitte Login bauen", nutzer=umgebung.nutzer)
        n2 = Chatnachricht(a.id, ChatRolle.KI, "Wofür?", lauf=lauf.id)
        n3 = Chatnachricht(a.id, ChatRolle.WERKZEUG, "lesen: a.py")
        for n in (n1, n2, n3):
            assert umgebung.speicher.chatnachricht_anlegen(n) == n
        assert umgebung.speicher.chatnachrichten(a.id) == (n1, n2, n3)

    def test_notizen_und_doppelte_kommentar_id(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        b = self._aufgabe(umgebung)
        n1 = Notiz(a.id, NotizQuelle.FORGEJO, "berta", "Bitte auch Logout", 501)
        n2 = Notiz(a.id, NotizQuelle.ANWENDUNG, "Schwabencode", "Issue wieder geöffnet")
        n3 = Notiz(a.id, NotizQuelle.ANWENDUNG, "Schwabencode", "noch einmal")
        for n in (n1, n2, n3):
            assert umgebung.speicher.notiz_anlegen(n) == n
        assert umgebung.speicher.notizen(a.id) == (n1, n2, n3)
        with pytest.raises(NotizDoppelt):
            umgebung.speicher.notiz_anlegen(Notiz(b.id, NotizQuelle.FORGEJO, "carl", "x", 501))
        assert umgebung.speicher.notizen(b.id) == ()

    # --- Outbox ---------------------------------------------------------------------------

    def test_outbox_in_reihenfolge_und_idempotent(self, umgebung: Vertragsumgebung) -> None:
        a = self._aufgabe(umgebung)
        lauf = self._lauf(umgebung, a, "triage", zustand=LaufZustand.ANGENOMMEN)
        issue = OutboxEintrag("issue_anlegen", f"issue:{a.id}", {"titel": "T", "beschreibung": ""})
        kommentar = OutboxEintrag(
            "kommentar_anlegen", f"kommentar:{lauf.id}:angenommen", {"lauf": lauf.id}
        )
        aendern = OutboxEintrag(
            "kommentar_aendern", f"kommentar:{lauf.id}:zurueckgewiesen", {"lauf": lauf.id}
        )
        hinweis = OutboxEintrag(
            "kommentar_anlegen",
            f"hinweis:{a.id}:pausiert:2:abc",
            {"hinweis": "pausiert", "von": umgebung.nutzer, "grund": "", "stand": {"pr_nr": None}},
        )
        schliessen = OutboxEintrag("issue_schliessen", f"schliessen:{a.id}")
        for e in (issue, kommentar, aendern, hinweis, schliessen, issue, kommentar):
            umgebung.speicher.outbox_anlegen(a.id, e)
        assert umgebung.speicher.outbox_zeilen(a.id) == (
            issue,
            kommentar,
            aendern,
            hinweis,
            schliessen,
        )
        b = self._aufgabe(umgebung)
        assert umgebung.speicher.outbox_zeilen(b.id) == ()

    def test_outbox_des_epics_gehoert_zur_ausloesenden_aufgabe(
        self, umgebung: Vertragsumgebung
    ) -> None:
        a = self._aufgabe(umgebung)
        umgebung.speicher.aufgabe_speichern(replace(a, epic=a.id))
        kopf = OutboxEintrag("issue_anlegen", f"epic:{a.id}", {"titel": "E", "beschreibung": "x"})
        eigenes = OutboxEintrag(
            "issue_anlegen", f"issue:{a.id}", {"titel": "A", "beschreibung": ""}
        )
        umgebung.speicher.outbox_anlegen(a.id, kopf)
        umgebung.speicher.outbox_anlegen(a.id, eigenes)
        umgebung.speicher.outbox_anlegen(a.id, kopf)
        assert umgebung.speicher.outbox_zeilen(a.id) == (kopf, eigenes)

    # --- Transaktion des Ereignisses (03 §9, R9) -----------------------------------------

    def _alles(self, u: Vertragsumgebung, *ids: int) -> list[object]:
        s = u.speicher
        return [
            (
                s.aufgabe_sperren(i),
                s.laeufe(i),
                s.befunde(i, 1),
                s.chatnachrichten(i),
                s.notizen(i),
                s.outbox_zeilen(i),
            )
            for i in ids
        ]

    def test_ausnahme_im_ereignis_nimmt_alles_zurueck(self, umgebung: Vertragsumgebung) -> None:
        s = umgebung.speicher
        a = self._aufgabe(umgebung)
        vorher = self._alles(umgebung, a.id)
        with pytest.raises(RuntimeError, match="Abbruch"):
            with s.ereignis():
                s.aufgabe_speichern(replace(a, schritt="triage", version=2))
                lauf = self._lauf(umgebung, a, "triage")
                s.befund_anlegen(self._satz(a, lauf, 1))
                s.chatnachricht_anlegen(Chatnachricht(a.id, ChatRolle.KI, "x"))
                s.notiz_anlegen(Notiz(a.id, NotizQuelle.FORGEJO, "b", "y", 777))
                s.outbox_anlegen(a.id, OutboxEintrag("issue_schliessen", f"schliessen:{a.id}"))
                neu = self._aufgabe(umgebung)
                raise RuntimeError("Abbruch")
        assert self._alles(umgebung, a.id) == vorher
        with pytest.raises(KeyError):
            s.aufgabe_sperren(neu.id)
        # Danach schreibt der Speicher wie vorher; die vergebene Notiz-Nummer ist wieder frei.
        s.notiz_anlegen(Notiz(a.id, NotizQuelle.FORGEJO, "b", "y", 777))
        assert len(s.notizen(a.id)) == 1

    def test_ohne_ausnahme_bleibt_das_geschriebene(self, umgebung: Vertragsumgebung) -> None:
        s = umgebung.speicher
        a = self._aufgabe(umgebung)
        with s.ereignis():
            s.aufgabe_speichern(replace(a, schritt="triage"))
            lauf = self._lauf(umgebung, a, "triage")
        assert s.aufgabe_sperren(a.id).schritt == "triage"
        assert s.laeufe(a.id) == (lauf,)

    def test_verschachteltes_ereignis_gehoert_zum_aeusseren(
        self, umgebung: Vertragsumgebung
    ) -> None:
        s = umgebung.speicher
        a = self._aufgabe(umgebung)
        vorher = self._alles(umgebung, a.id)
        with pytest.raises(RuntimeError, match="außen"):
            with s.ereignis():
                try:
                    with s.ereignis():
                        self._lauf(umgebung, a, "triage")
                        raise ValueError("innen")
                except ValueError:
                    pass
                # Die innere Ausnahme nimmt nichts zurück: der Lauf gehört zum äußeren Ereignis.
                assert len(s.laeufe(a.id)) == 1
                raise RuntimeError("außen")
        assert self._alles(umgebung, a.id) == vorher
