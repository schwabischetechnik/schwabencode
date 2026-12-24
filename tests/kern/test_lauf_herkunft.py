"""T-002 B1, A4n-2: `rohausgaben`, `definition_hash` und `definition_quelle` am Lauf (A97).

Fundstellen: 02 Z.174–182.

Die Rohausgaben der KI gehören zum Lauf, auch wenn er scheitert (02 Z.182 „auch ungültige“).
Hash und Quelle der benutzten Schrittdefinition setzt der Dienst beim Anlegen (02 Z.174–175,
05 Z.322). Ein Lauf ohne Definition trägt beide leer."""

import json
from pathlib import Path

import pytest

from schwabencode_kern.ausfuehrer import AusgabeUngueltig
from schwabencode_kern.definition import Frage, PaketQuelle, laden, schemaordner
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.git import GitFehler
from schwabencode_kern.kette import Aufgabe, Lauf, NeuerLauf
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN, FestUhr
from tests.kern.test_ausfuehrer import GUT, Skript, _d, _lauf

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"audit:logik", "chat:entwurf", "plan-review", "planentwurf", "triage"})

SCHRITTE = Path(__file__).resolve().parents[2] / "schritte"


def _laeuft(schritt: str) -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5))
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    dienst._lauf_zu(a.id, NeuerLauf(schritt, LaufArt.KI))
    (lauf,) = sp.laeufe(a.id)
    dienst.lauf_begonnen(a.id, lauf.id, BEGINN)
    return dienst, sp, a, lauf


# ------------------------------------------------------------------------------- rohausgaben


def test_erfolgreicher_lauf_traegt_die_rohausgaben() -> None:
    dienst, sp, a, lauf = _laeuft("triage")
    roh = ("erste Antwort", json.dumps(voll("triage")))
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"), rohausgaben=roh)
    gespeichert = [x for x in sp.laeufe(a.id) if x.schritt == "triage"][0]
    assert gespeichert.rohausgaben == roh


def test_lauf_ohne_angabe_traegt_keine_rohausgaben() -> None:
    dienst, sp, a, lauf = _laeuft("triage")
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    assert [x for x in sp.laeufe(a.id) if x.schritt == "triage"][0].rohausgaben == ()


def test_ungueltige_ausgabe_behaelt_die_rohausgaben_am_lauf() -> None:
    dienst, sp, a, lauf = _laeuft("triage")
    gw = Skript(FestUhr(), "x", "y", "z", json.dumps(GUT))
    with pytest.raises(AusgabeUngueltig) as fehler:
        _lauf(_d(), gw)
    assert fehler.value.rohausgaben == ("x", "y", "z")
    roh = fehler.value.rohausgaben
    dienst.lauf_fehlgeschlagen(a.id, lauf.id, str(fehler.value), rohausgaben=roh)
    (nachher,) = sp.laeufe(a.id)
    assert nachher.zustand is LaufZustand.FEHLGESCHLAGEN
    assert nachher.rohausgaben == ("x", "y", "z")


def test_ungueltige_gesamtausgabe_traegt_die_rohausgaben() -> None:
    fragen = (Frage("a", "A?", (PaketQuelle("plan"),), ("urteil",)),)
    gw = Skript(FestUhr(), '{"urteil": "u"}')
    with pytest.raises(AusgabeUngueltig) as fehler:
        _lauf(_d(zerlegung="je_frage", fragen=fragen), gw)
    assert fehler.value.rohausgaben == ('{"urteil": "u"}',)


def test_fehlschlag_ohne_angabe_laesst_die_rohausgaben_leer() -> None:
    dienst, sp, a, lauf = _laeuft("triage")
    dienst.lauf_fehlgeschlagen(a.id, lauf.id, "Zeitlimit")
    (nachher,) = sp.laeufe(a.id)
    assert nachher.rohausgaben == ()


# ------------------------------------------------------------- definition_hash und -quelle


@pytest.mark.parametrize(
    "schritt", ["triage", "planentwurf", "chat:entwurf", "pruefungen", "deploy-live"]
)
def test_angelegter_lauf_traegt_hash_und_quelle_der_definition(schritt: str) -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5))
    art = LaufArt.PROGRAMM if schritt in ("pruefungen", "deploy-live") else LaufArt.KI
    Dienst(sp, ki_wege=KI_WEGE)._lauf_zu(a.id, NeuerLauf(schritt, art))
    (lauf,) = sp.laeufe(a.id)
    d = laden(SCHRITTE, schemaordner(schritt))
    assert lauf.definition_hash == d.hash and lauf.definition_hash.startswith("sha256:")
    assert lauf.definition_quelle == "anwendung"


def test_audit_lauf_traegt_den_hash_seiner_ebene() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="audit", issue_nr=5))
    Dienst(sp, ki_wege=KI_WEGE)._lauf_zu(a.id, NeuerLauf("audit:logik", LaufArt.KI))
    (lauf,) = sp.laeufe(a.id)
    d = laden(SCHRITTE, "audit")
    assert lauf.definition_hash == d.hash_fuer("logik") != d.hash


def test_ueberschriebene_definition_traegt_quelle_projekt(tmp_path: Path) -> None:
    ordner = tmp_path / "plan-review"
    ordner.mkdir()
    (ordner / "prompt.md").write_text("Eigener Prompt", encoding="utf-8")
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="plan-review", issue_nr=5))
    Dienst(sp, projekt=tmp_path, ki_wege=KI_WEGE)._lauf_zu(
        a.id, NeuerLauf("plan-review", LaufArt.KI)
    )
    (lauf,) = sp.laeufe(a.id)
    erwartet = laden(SCHRITTE, "plan-review", projekt=tmp_path)
    assert lauf.definition_quelle == "projekt"
    assert lauf.definition_hash == erwartet.hash != laden(SCHRITTE, "plan-review").hash


def test_uebersprungener_lauf_traegt_keine_definition() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=5))
    Dienst(sp, ki_wege=KI_WEGE)._lauf_zu(
        a.id, NeuerLauf("chat", LaufArt.UEBERSPRUNGEN, "Aufgabe aus Issue")
    )
    lauf = sp.laeufe(a.id)[0]
    assert lauf.definition_hash == "" and lauf.definition_quelle == ""


def test_lauf_ohne_schrittordner_traegt_keine_definition() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="triage", issue_nr=5))
    Dienst(sp, ki_wege=KI_WEGE)._lauf_zu(a.id, NeuerLauf("ohne-ordner", LaufArt.PROGRAMM))
    (lauf,) = sp.laeufe(a.id)
    assert lauf.definition_hash == "" and lauf.definition_quelle == ""


class TestProjektLadefehler:
    from schwabencode_kern.definition import LadeFehler
    from schwabencode_kern.dienst import (
        Abgelehnt,
        Akteur,
        ProjektLadefehler,
        Rolle,
        SpiegelNichtBereit,
    )

    def test_nur_projektdefinition_wird_abgelehnt(self, tmp_path: Path) -> None:
        from unittest.mock import patch

        assert issubclass(self.ProjektLadefehler, self.Abgelehnt)
        ordner = tmp_path / "plan-review"
        ordner.mkdir()
        (ordner / "schritt.toml").write_text("blind = []", encoding="utf-8")
        d = Dienst(MemSpeicher(), projekt=lambda: tmp_path)
        with pytest.raises(self.ProjektLadefehler, match=r"^\.schwabencode/schritte/plan-review/"):
            d.definition("plan-review")
        e = self.LadeFehler(SCHRITTE / "plan-review/schritt.toml", "titel", "fehlt")
        with patch("schwabencode_kern.dienst.laden", side_effect=e), pytest.raises(self.LadeFehler):
            d.definition("plan-review")
        # A1352: Ein ähnliches Pfadpräfix (`<ordner>x/...`) liegt nicht unter dem Projektordner.
        # `ProjektLadefehler` erbt nicht von `LadeFehler`, `raises(LadeFehler)` trennt beide.
        nachbar = tmp_path.parent / (tmp_path.name + "x") / "plan-review/schritt.toml"
        f = self.LadeFehler(nachbar, "titel", "fehlt")
        with patch("schwabencode_kern.dienst.laden", side_effect=f), pytest.raises(self.LadeFehler):
            d.definition("plan-review")

    def test_prompt_ohne_utf8_wird_projektladefehler(self, tmp_path: Path) -> None:
        ordner = tmp_path / "plan-review"
        ordner.mkdir()
        (ordner / "prompt.md").write_bytes(b"\xe4")  # Latin-1, kein UTF-8
        d = Dienst(MemSpeicher(), projekt=lambda: tmp_path)
        with pytest.raises(
            self.ProjektLadefehler,
            match=r"^\.schwabencode/schritte/plan-review/prompt\.md: .*kein UTF-8",
        ):
            d.definition("plan-review")

    @pytest.mark.parametrize(
        ("fehler", "text"),
        [
            (GitFehler("Hauptzweig main fehlt im Spiegel\nzweite Zeile"), "Hauptzweig main fehlt"),
            (PermissionError(13, "Permission denied", "/srv/geheim/x"), "Permission denied"),
        ],
    )
    def test_spiegelfehler_ist_eine_ablehnung_ohne_stoerung(
        self, fehler: Exception, text: str
    ) -> None:
        """A1576: `GitFehler` und `OSError` werden `SpiegelNichtBereit`, kein Ladefehler."""
        meldungen: list[str] = []
        aufrufe: list[int] = []

        def quelle() -> Path:
            aufrufe.append(1)
            raise fehler

        d = Dienst(MemSpeicher(), projekt=quelle, ladefehler=meldungen.append)
        for _ in range(2):  # A1485: die Quelle läuft nur einmal, der Fehler bleibt gemerkt
            with pytest.raises(
                self.SpiegelNichtBereit, match=f"^Spiegel nicht bereit: {text}"
            ) as info:
                d.definition("plan-review")
            assert not isinstance(info.value, (self.ProjektLadefehler, self.Abgelehnt))
            assert "/srv" not in str(info.value) and "zweite" not in str(info.value)
        assert aufrufe == [1] and meldungen == []

    def _ordnerfehler(self) -> Path:
        raise self.LadeFehler(".schwabencode/schritte/../x", "", "Pfad unzulaessig")

    def test_ladefehler_beim_aufloesen(self) -> None:
        with pytest.raises(self.ProjektLadefehler, match="Pfad unzulaessig"):
            Dienst(MemSpeicher(), projekt=self._ordnerfehler).definition("plan-review")

    def test_einmal_nach_ruecknahme(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sp = MemSpeicher()
        tiefen: list[int] = []
        d = Dienst(sp, projekt=self._ordnerfehler, ladefehler=lambda text: tiefen.append(sp._tiefe))
        monkeypatch.setattr(sp, "aufgabe_sperren", lambda nr: d.herkunft("plan-review"))
        with pytest.raises(self.ProjektLadefehler):
            d.lauf_begonnen(1, 1, BEGINN)
        assert tiefen == [0]
        with pytest.raises(self.ProjektLadefehler):
            d.herkunft("plan-review")
        assert tiefen == [0, 0]

    def test_gewoehnliche_ablehnung_bleibt_stumm(self) -> None:
        meldungen: list[str] = []
        d = Dienst(MemSpeicher(), ladefehler=meldungen.append)
        with pytest.raises(self.Abgelehnt, match="Nutzer fehlt"):
            d.aufgabe_anlegen(self.Akteur(self.Rolle.LEITUNG), "")
        assert meldungen == []

    def test_melderfehler_erhaelt_ausnahme(self, caplog: pytest.LogCaptureFixture) -> None:
        from unittest.mock import Mock

        e = self.ProjektLadefehler("Fehler")
        melder = Mock(side_effect=OSError)
        d = Dienst(MemSpeicher(), projekt=Mock(side_effect=e), ladefehler=melder)
        with pytest.raises(self.ProjektLadefehler) as info:
            d.definition("triage")
        assert info.value is e and "OSError" in caplog.text
