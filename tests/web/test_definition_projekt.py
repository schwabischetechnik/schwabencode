# SPDX-License-Identifier: EUPL-1.2
import errno
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from django.db import connection

from schwabencode_kern import git
from schwabencode_kern.definition import LadeFehler
from schwabencode_kern.dienst import Dienst, SpiegelNichtBereit
from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.laeufe import bruecke, spiegel
from schwabencode_web.projekte.models import Modellprofil, Projekt
from schwabencode_web.uebersicht import neue_aufgabe
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spiegel import Ursprung, ursprung_anlegen
from tests.web.handlung_hilfen import (
    aufgabe,
    bereit,
    lauf,
    lauf_zeile,
    name,
    senden,
    text,
    version,
)

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True), pytest.mark.echter_spiegel]
Stand = tuple[Projekt, Ursprung]
PRAEFIX = ".schwabencode/schritte/"


@pytest.fixture
def stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    ursprung = ursprung_anlegen(tmp_path)
    monkeypatch.setattr(spiegel.einrichtung, "spiegel_zugang", lambda _: ursprung.zugang)
    return fabrik.projekt(hauptzweig="main"), ursprung


def test_definitionsordner_ohne_dateien(stand: Stand) -> None:
    projekt, ursprung = stand
    (ursprung.arbeit / "README.md").rename(ursprung.arbeit / "liesmich")
    ursprung.commit("liesmich", "eins")
    assert spiegel.definitionsordner(projekt) is None


def test_definitionsordner_gleicher_inhalt_bleibt_unberuehrt(stand: Stand) -> None:
    projekt, ursprung = stand
    pfad = PRAEFIX + "triage/text"
    ursprung.commit(pfad, "eins")
    ziel = spiegel.definitionsordner(projekt)
    assert ziel.parent == ursprung.zugang.datenverzeichnis / "definitionen"
    datei = ziel / "triage/text"
    assert datei.read_bytes() == b"eins"
    os.utime(datei, ns=(1000000000, 1000000000))
    zeit = datei.stat().st_mtime_ns
    ursprung.commit("liesmich", "anders")
    assert spiegel.definitionsordner(projekt) == ziel
    assert datei.stat().st_mtime_ns == zeit
    ursprung.commit(pfad, "zwei")
    neu = spiegel.definitionsordner(projekt)
    assert neu != ziel and (neu / "triage/text").read_bytes() == b"zwei"


@pytest.mark.parametrize("wechsel", ["modus", "pfad"])
def test_definitionsordner_adresse(
    stand: Stand,
    monkeypatch: pytest.MonkeyPatch,
    wechsel: str,
) -> None:
    projekt, ursprung = stand
    pfad = PRAEFIX + "a"
    ursprung.commit(pfad, "eins")
    ziel = spiegel.definitionsordner(projekt)
    lesen = Mock(wraps=git.datei_lesen)
    monkeypatch.setattr(git, "datei_lesen", lesen)
    assert spiegel.definitionsordner(projekt) == ziel
    lesen.assert_not_called()
    datei = ursprung.arbeit / pfad
    if wechsel == "modus":
        datei.chmod(0o755)
    else:
        datei.rename(datei.with_name("b"))
    ursprung.commit("liesmich", "anders")
    neu = spiegel.definitionsordner(projekt)
    assert neu != ziel
    assert (neu / ("a" if wechsel == "modus" else "b")).read_bytes() == b"eins"


@pytest.mark.parametrize("baum", [True, False])
def test_definitionsordner_kollision(
    stand: Stand,
    monkeypatch: pytest.MonkeyPatch,
    baum: bool,
) -> None:
    from tests.hilfen.spiegel import git_roh

    repo = stand[1].zugang.spiegel

    def mktree(text: str) -> str:
        return git_roh(repo, "mktree", eingabe=text.encode()).decode().strip()

    blob = git_roh(repo, "hash-object", "-w", "--stdin", eingabe=b"eins").decode().strip()
    a = f"100644 blob {blob}\ta\n"
    kind = mktree(f"100644 blob {blob}\tb\n")
    schritte = mktree(a + (f"040000 tree {kind}\ta\n" if baum else a))
    basis = mktree(f"040000 tree {schritte}\tschritte\n")
    wurzel = mktree(f"040000 tree {basis}\t.schwabencode\n")
    monkeypatch.setattr(git, "commit_aufloesen", lambda *_: wurzel)
    monkeypatch.setattr(git, "datei_lesen", lambda *_: pytest.fail("zu frueh gelesen"))
    with pytest.raises(LadeFehler) as fehler:
        spiegel.definitionsordner(stand[0])
    assert fehler.value.datei == PRAEFIX + ("a/b" if baum else "a")


@pytest.mark.parametrize(
    "pfad", [PRAEFIX + "../fremd", "/fremd", PRAEFIX + "/fremd", PRAEFIX + "./fremd", "fremd/x"]
)
def test_definitionsordner_lehnt_ungueltigen_pfad_ab(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, pfad: str
) -> None:
    liste = [(PRAEFIX + "gut", "blob", "100644"), (pfad, "blob", "100644")]
    monkeypatch.setattr(git, "dateien_unter", lambda *_: liste)
    monkeypatch.setattr(git, "datei_lesen", lambda *_: pytest.fail("vor Pfadpruefung gelesen"))
    with pytest.raises(LadeFehler):
        spiegel.definitionsordner(stand[0])


@pytest.mark.parametrize("quelle", ["dateien_unter", "datei_lesen", "commit_aufloesen"])
def test_definitionsordner_gitfehler_bleibt_sichtbar(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, quelle: str
) -> None:
    projekt, ursprung = stand
    ursprung.commit(PRAEFIX + "triage/text", "eins")
    fehler = git.GitFehler("Lesefehler")
    fehlt = quelle == "commit_aufloesen"
    monkeypatch.setattr(git, quelle, Mock(return_value=None, side_effect=None if fehlt else fehler))
    with pytest.raises(git.GitFehler) as sichtbar:
        spiegel.definitionsordner(projekt)
    if not fehlt:
        assert sichtbar.value is fehler


def test_definitionsordner_veroeffentlicht_nur_vollstaendig(
    stand: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    projekt, ursprung = stand
    for datei in ("eins", "zwei"):
        ursprung.commit(PRAEFIX + "triage/" + datei, datei)
    basis = ursprung.zugang.datenverzeichnis / "definitionen"
    original = git.datei_lesen
    fehler = git.GitFehler("zweite Blob-Lesung")

    def blob_lesen(zugang: git.GitZugang, commit: str, pfad: str) -> bytes:
        if probe.call_count == 2:
            assert [p.name[:5] for p in basis.iterdir()] == [".tmp-"]
            raise fehler
        return original(zugang, commit, pfad)

    probe = Mock(side_effect=blob_lesen)
    monkeypatch.setattr(git, "datei_lesen", probe)
    with pytest.raises(git.GitFehler) as sichtbar:
        spiegel.definitionsordner(projekt)
    assert sichtbar.value is fehler
    assert list(basis.iterdir()) == []


@pytest.mark.parametrize("zugriff_verweigert", [False, True], ids=["wettlauf", "permissionerror"])
def test_definitionsordner_uebernimmt_gewinner_beim_rename(
    stand: Stand, monkeypatch: pytest.MonkeyPatch, zugriff_verweigert: bool
) -> None:
    projekt, ursprung = stand
    ursprung.commit(PRAEFIX + "triage/text", "eins")
    rename = os.rename

    def wettlauf(tmp: str, ziel: Path) -> None:
        (ziel / "triage").mkdir(parents=True)
        (ziel / "triage/text").hardlink_to(ursprung.arbeit / (PRAEFIX + "triage/text"))
        if zugriff_verweigert:
            raise PermissionError(errno.EACCES, "Zugriff verweigert")
        rename(tmp, ziel)

    probe = Mock(side_effect=wettlauf)
    monkeypatch.setattr(os, "rename", probe)
    if zugriff_verweigert:
        with pytest.raises(PermissionError, match="Zugriff verweigert"):
            spiegel.definitionsordner(projekt)
    else:
        zielpfad = spiegel.definitionsordner(projekt)
        probe.assert_called_once()
        tmp, ziel = probe.call_args.args
        assert zielpfad == ziel
        assert (ziel / "triage/text").samefile(ursprung.arbeit / (PRAEFIX + "triage/text"))
        assert not Path(tmp).exists()
        assert Path(tmp).parent == ziel.parent


TRIAGE = PRAEFIX + "triage/schritt.toml"


def _triage(monkeypatch: pytest.MonkeyPatch) -> Schrittlauf:
    b = bereit(monkeypatch, hauptzweig="main")
    # Der Flush eines transaction-Tests löscht das Instanz-Profil der Migration, also hier anlegen.
    Modellprofil.objects.get_or_create(name="klein", projekt=None)
    # Eine kaputte Projektdefinition hat keine berechenbare Herkunft: der Test setzt sie leer.
    x = lauf(
        b,
        aufgabe(b, "triage"),
        "triage",
        LaufZustand.WARTEND,
        modellprofil="klein",
        definition_hash="",
        definition_quelle="",
    )
    bruecke.lauf_starten_und_ausfuehren(x.id)
    return lauf_zeile(x)


def test_bruecke_nutzt_projektdefinition(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    planspiegel.commit(TRIAGE, "[modell]\ntemperatur = 0.4")
    probe = Mock(wraps=bruecke.ausfuehren)
    monkeypatch.setattr(bruecke, "ausfuehren", probe)
    x = _triage(monkeypatch)
    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler
    definition = probe.call_args.args[0]
    assert definition.quelle == "projekt"
    assert definition.modell.temperatur == 0.4


def test_lauf_ausfuehren_loest_die_definition_ausserhalb_der_transaktion(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Die Callable `projekt` (Git-Zugriff, Dateien) darf im Worker nie in einer Transaktion
    laufen: sie prüft beim Auflösen `in_atomic_block` und hält den Wert fest (A1327)."""
    planspiegel.commit(TRIAGE, "[modell]\ntemperatur = 0.4")
    gesehen: list[bool] = []
    echt = spiegel.definitionsordner

    def prufe(projekt: Projekt) -> Path | None:
        gesehen.append(connection.in_atomic_block)
        return echt(projekt)

    monkeypatch.setattr(spiegel, "definitionsordner", prufe)
    x = _triage(monkeypatch)
    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler
    assert gesehen
    assert set(gesehen) == {False}


def test_ladefehler_nennt_nur_repopfad(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    planspiegel.commit(TRIAGE, "blind = []")
    x = _triage(monkeypatch)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert f"{TRIAGE}: blind: nicht \u00fcberschreibbar" in x.fehler
    assert str(planspiegel.zugang.datenverzeichnis) not in x.fehler


def test_aufgabe_aus_issue_ohne_hauptzweig_im_spiegel_ist_keine_500(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1576: Fehlt der Hauptzweig im Spiegel, wirft `definitionsordner` einen `GitFehler`. Der
    Dienst macht daraus `SpiegelNichtBereit`: Die Middleware antwortet 409 mit dem Grund, nicht
    500, und es entsteht keine Aufgabe."""
    monkeypatch.setattr(spiegel.git, "commit_aufloesen", lambda zugang, ref: None)
    issue = {"title": "Zähler", "body": "Text", "state": "open", "pull_request": None}
    monkeypatch.setattr(neue_aufgabe.anschluss, "lesen", lambda projekt, nr: issue)
    b = bereit(monkeypatch, hauptzweig="main")
    daten = {"nr": 12, "aktion": "uebernehmen"}
    antwort = senden(b, "entwickler", f"/p/{b.projekt.kurz}/aus-issue/", daten)
    assert antwort.status_code == 409
    assert "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel" in text(antwort)
    assert not Aufgabe.objects.filter(projekt=b.projekt).exists()


@pytest.mark.parametrize("weg", ["aus-issue", "chat"])
def test_view_antwortet_409_mit_text(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch, weg: str
) -> None:
    """A1580: Die zentrale Middleware antwortet für jede Ansicht gleich: Status 409 mit dem Grund
    auf der Seite, kein 500, keine Aufgabe, kein Rohtext der Ausnahme. Zwei Wege: `aus-issue`
    (`neue_aufgabe`) und das Überspringen des Chats (`ausfuehren` in `handlungsansichten`)."""
    monkeypatch.setattr(spiegel.git, "commit_aufloesen", lambda zugang, ref: None)
    issue = {"title": "Zähler", "body": "Text", "state": "open", "pull_request": None}
    monkeypatch.setattr(neue_aufgabe.anschluss, "lesen", lambda projekt, nr: issue)
    b = bereit(monkeypatch, hauptzweig="main")
    if weg == "aus-issue":
        adresse = f"/p/{b.projekt.kurz}/aus-issue/"
        daten = {"nr": 12, "aktion": "uebernehmen"}
    else:
        a = aufgabe(b, "chat", issue_nr=None, titel="")
        adresse = f"/p/{b.projekt.kurz}/a/{a.id}/chat/"
        daten = {"erwartete_version": version(a), "aktion": "ueberspringen", "grund": "klar"}
    vorher = Aufgabe.objects.filter(projekt=b.projekt).count()
    antwort = senden(b, "entwickler", adresse, daten)
    assert antwort.status_code == 409
    assert "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel" in text(antwort)
    assert "SpiegelNichtBereit" not in text(antwort)
    assert Aufgabe.objects.filter(projekt=b.projekt).count() == vorher


def test_fehlende_definition_beendet_lauf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Dienst, "definition", lambda self, kennung: None)
    x = _triage(monkeypatch)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == "ValueError: Keine Schrittdefinition f\u00fcr triage"


def test_lauf_ausfuehren_mit_nicht_bereitem_spiegel_endet_fehlgeschlagen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A1581: Ein nicht bereiter Spiegel beendet den Lauf `fehlgeschlagen`, ohne Wiederholung. Der
    Text heißt "Spiegel nicht bereit: ..." und nennt den Klassennamen nicht."""

    def nicht_bereit(self: Dienst, kennung: str) -> None:
        raise SpiegelNichtBereit("Hauptzweig main fehlt im Spiegel")

    monkeypatch.setattr(Dienst, "definition", nicht_bereit)
    x = _triage(monkeypatch)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel"
    assert Schrittlauf.objects.filter(aufgabe_id=x.aufgabe_id).count() == 1


@pytest.mark.parametrize("vorgabe", ["mensch", None])
def test_vorgabe_mensch_verhindert_ki_lauf(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch, vorgabe: str | None
) -> None:
    """Mit `vorgabe_ausfuehrer = "mensch"` im Projekt entfällt der KI-Lauf (A805). Der Gegenfall
    ohne Überschreibung legt ihn an, die Wirkung kommt also von der Vorgabe, nicht von `ki_wege`."""
    if vorgabe is not None:
        planspiegel.commit(TRIAGE, f'vorgabe_ausfuehrer = "{vorgabe}"')
    b = bereit(monkeypatch, hauptzweig="main")
    a = dienst_fuer(b.projekt).aufgabe_aus_issue(
        akteur(b.nutzer("leitung"), b.projekt), 7, name(b, "leitung"), "Titel", "Beschreibung"
    )
    laeufe = Schrittlauf.objects.filter(aufgabe_id=a.id, schritt="triage")
    handarbeit = Benachrichtigung.objects.filter(aufgabe_id=a.id, ereignis="handarbeit_offen")
    assert laeufe.filter(art=LaufArt.KI.value).exists() == (vorgabe is None)
    assert laeufe.exists() == (vorgabe is None)
    assert handarbeit.exists() == (vorgabe is not None)
