# SPDX-License-Identifier: EUPL-1.2
"""B4c P2 (plan-b4c-p23 §1, §7, §7.1, E8): der Leser des Hauptzweigs im Betrieb
(`laeufe.spiegel.spiegel_hauptzweig`), sein Vertrag gegen einen echten Spiegel und der Wächter an
`dienst_fuer` (A576, A577, A585)."""

import os
import subprocess
import sys
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from schwabencode_kern import git
from schwabencode_kern.dienst import (
    KEIN_HAUPTZWEIG,
    Abgelehnt,
    Akteur,
    Hauptzweigleser,
    ProjektLadefehler,
    SpiegelNichtBereit,
)
from schwabencode_kern.zustand import Rolle
from schwabencode_web.aufgaben import handumsetzung, speicher
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe.spiegel import spiegel_hauptzweig
from schwabencode_web.projekte.models import Projekt
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.spiegel import Ursprung, ursprung_anlegen
from tests.kern.vertrag_hauptzweig import HauptzweigVertrag, LeserFuer

pytestmark = pytest.mark.db

WURZEL = Path(__file__).resolve().parents[2]
_GRUND = (
    '[projekt]\nbeschreibung = "Probe"\n[sandbox]\nabbild = "probe"\n[pruefungen]\nsperrend = []\n'
)
_BEFEHLE = '[befehle]\neinrichten = "echo ok"\ntest = "echo ok"\nlint = "echo ok"\n'
_PFAD = ".schwabencode/projekt.toml"


def _stellvertreter(hauptzweig: str = "main") -> Projekt:
    """`spiegel_hauptzweig` liest am Projekt nur `hauptzweig`; den Zugang gibt der Test."""
    return cast(Projekt, SimpleNamespace(hauptzweig=hauptzweig))


class TestHauptzweigSpiegel(HauptzweigVertrag):
    @pytest.fixture
    def leser_fuer(self, tmp_path: Path) -> LeserFuer:
        def fuer(dateien: Mapping[str, str]) -> Hauptzweigleser:
            ursprung = ursprung_anlegen(tmp_path / f"u{len(list(tmp_path.iterdir()))}")
            for pfad, inhalt in dateien.items():
                ursprung.commit(pfad, inhalt)
            return partial(
                spiegel_hauptzweig, _stellvertreter(), lesezugang_fuer=lambda _p: ursprung.zugang
            )

        return fuer


def test_fehlender_hauptzweig_im_spiegel_ist_gitfehler(tmp_path: Path) -> None:
    """A577: nie `None`, sondern eine Ausnahme."""
    ursprung = ursprung_anlegen(tmp_path)
    with pytest.raises(git.GitFehler, match="Hauptzweig gibtsnicht fehlt im Spiegel"):
        spiegel_hauptzweig(
            _stellvertreter("gibtsnicht"), lesezugang_fuer=lambda _p: ursprung.zugang
        )


# --- Wächter an dienst_fuer -------------------------------------------------------------------


@pytest.mark.django_db
def test_dienst_fuer_haengt_den_hauptzweigleser_an() -> None:
    p = fabrik.projekt()
    leser: Any = speicher.dienst_fuer(p)._hauptzweig
    assert leser is not None
    assert (leser.func, leser.args) == (spiegel_hauptzweig, (p,))


def _plan_review(p: Projekt) -> m.Aufgabe:
    return fabrik.aufgabe(
        projekt=p, schritt="plan-review", plan_runde=1, plan_entwurf=voll("planentwurf")
    )


def _handergebnis(p: Projekt, a: m.Aufgabe) -> None:
    speicher.dienst_fuer(p).handergebnis(
        Akteur(Rolle.ENTWICKLER),
        a.pk,
        voll("plan-review"),
        kennung="plan-review",
        nutzer=fabrik.nutzer().username,
    )


@pytest.mark.django_db(transaction=True)
def test_dienst_fuer_ohne_fabrik_scheitert_hart(monkeypatch: pytest.MonkeyPatch) -> None:
    """§7.1 Test 2: Ohne Leser ist die Annahme eines plan-review ein Programmfehler, und nichts
    wird gespeichert."""
    monkeypatch.setattr(speicher, "hauptzweigleser", lambda _projekt: None)
    p = fabrik.projekt()
    a = _plan_review(p)
    assert speicher.dienst_fuer(p)._hauptzweig is None
    with pytest.raises(Abgelehnt, match=KEIN_HAUPTZWEIG):
        _handergebnis(p, a)
    a.refresh_from_db()
    assert a.schritt == "plan-review"
    assert not m.Schrittlauf.objects.filter(aufgabe=a).exists()
    assert not m.Befund.objects.filter(aufgabe=a).exists()


@pytest.mark.django_db(transaction=True)
def test_ohne_spiegel_wird_plan_review_abgelehnt_statt_fehler() -> None:
    """E15, A577: Ist der Spiegel nicht lesbar, lehnt der Dienst ab (die Seite zeigt die
    Meldung), ohne 500 und ohne gespeicherten Satz. Der Lesezugang braucht keine Geheimnisse
    (A1624); hier scheitert das Lesen, denn das Projekt der Fabrik hat keinen Spiegel
    (`GitFehler`). Den `GitFehler` eines fehlenden Hauptzweigs prüft
    `test_fehlender_hauptzweig_im_spiegel_ist_gitfehler`."""
    p = fabrik.projekt()
    a = _plan_review(p)
    with pytest.raises(Abgelehnt, match="^Spiegel nicht lesbar: GitFehler: Der Spiegel fehlt"):
        _handergebnis(p, a)
    assert not m.Befund.objects.filter(aufgabe=a).exists()


@pytest.mark.parametrize(
    "reihenfolge",
    [
        ("schwabencode_web.forgejo.dienste", "schwabencode_web.aufgaben.speicher"),
        ("schwabencode_web.aufgaben.speicher", "schwabencode_web.forgejo.dienste"),
        ("schwabencode_web.laeufe.spiegel", "schwabencode_web.aufgaben.speicher"),
    ],
)
def test_import_in_jeder_reihenfolge(reihenfolge: tuple[str, str]) -> None:
    """E8: `dienst_fuer` importiert den Leser lokal; kein Zyklus beim Laden, frischer Prozess."""
    befehl = "import django; django.setup(); " + "; ".join(f"import {x}" for x in reihenfolge)
    befehl += "; from schwabencode_web.aufgaben.speicher import hauptzweigleser"
    umgebung = {
        **os.environ,
        "PYTHONPATH": f"{WURZEL / 'src'}:{WURZEL}",
        "DJANGO_SETTINGS_MODULE": "tests.hilfen.web_einstellungen",
    }
    lauf = subprocess.run(
        [sys.executable, "-B", "-c", befehl],
        cwd=WURZEL,
        env=umgebung,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert lauf.returncode == 0, lauf.stderr[-2000:]


@pytest.mark.echter_spiegel
@pytest.mark.django_db
def test_planbefehle_aus_projekt_toml(planspiegel: Ursprung) -> None:
    planspiegel.commit(_PFAD, _GRUND + _BEFEHLE + 'format = "echo ok"\n')
    p = fabrik.projekt()
    a = fabrik.aufgabe(projekt=p, schritt="planentwurf")
    dienst = speicher.dienst_fuer(p, planbefehle=partial(handumsetzung.planbefehle, p))
    umfeld = dienst.programmregel_umfeld(a.pk, "planentwurf")
    assert umfeld is not None
    assert umfeld["befehle"] == frozenset({"einrichten", "test", "lint", "format"})


@pytest.mark.echter_spiegel
@pytest.mark.django_db
@pytest.mark.parametrize(
    ("freigabe", "erwartet"),
    [(["lint", "format"], {"lint"}), ([], {"einrichten", "test", "lint"}), (["format"], set())],
)
def test_planbefehle_dev_ssh_schneidet_freigabe(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch, freigabe: list[str], erwartet: set[str]
) -> None:
    planspiegel.commit(_PFAD, _GRUND + _BEFEHLE)
    monkeypatch.setattr(handumsetzung.einrichtung, "erlaubte_befehle", lambda p: freigabe)
    assert handumsetzung.planbefehle(fabrik.projekt(arbeitsort="dev_ssh")) == frozenset(erwartet)


@pytest.mark.echter_spiegel
@pytest.mark.django_db
@pytest.mark.parametrize(
    ("inhalt", "grund"),
    [
        (None, "fehlt"),
        ("[befehle", "1 Fehler"),
        (_GRUND, "1 Fehler"),
        (_GRUND + _BEFEHLE.replace('einrichten = "echo ok"\n', ""), "1 Fehler"),
    ],
)
def test_planbefehle_lehnt_unlesbare_projektdatei_ab(
    planspiegel: Ursprung, inhalt: str | None, grund: str
) -> None:
    if inhalt is not None:
        planspiegel.commit(_PFAD, inhalt)
    muster = r"^Die Projektdatei \.schwabencode/projekt\.toml"
    muster += rf" ist auf dem Hauptzweig nicht lesbar: {grund}$"
    with pytest.raises(Abgelehnt, match=muster):
        handumsetzung.planbefehle(fabrik.projekt())


@pytest.mark.django_db
@pytest.mark.echter_spiegel
@pytest.mark.parametrize("fall", ["spiegel-fehlt", "projektdatei-kaputt"])
def test_dienst_trennt_spiegel_nicht_bereit_von_projektladefehler(
    planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch, fall: str
) -> None:
    """A1576, Lücke R3: Fehlt der Hauptzweig (`GitFehler` bei `commit_aufloesen`), liefert
    `Dienst.definition` genau `SpiegelNichtBereit`, keine `Abgelehnt` und keinen Ladefehler. Eine
    kaputte Definition bleibt genau `ProjektLadefehler`. `raises(SpiegelNichtBereit)` allein bliebe
    auch bei einer Unterklasse von `Abgelehnt` grün, darum prüft der erste Fall den Typ."""
    if fall == "spiegel-fehlt":
        monkeypatch.setattr(git, "commit_aufloesen", lambda zugang, ref: None)
        erwartet: type[Exception] = SpiegelNichtBereit
    else:
        planspiegel.commit(".schwabencode/schritte/triage/schritt.toml", "blind = []")
        erwartet = ProjektLadefehler
    dienst = speicher.dienst_fuer(fabrik.projekt(hauptzweig="main"))
    with pytest.raises(Exception) as info:  # noqa: PT011 (der Typ wird genau geprüft)
        dienst.definition("triage")
    assert info.type is erwartet
    if fall == "spiegel-fehlt":
        assert not isinstance(info.value, Abgelehnt)
        assert str(info.value) == "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel"


@pytest.mark.django_db
@pytest.mark.echter_spiegel
def test_projektdatei_ohne_hauptzweig_nennt_den_richtigen_grund(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P4 (A1576): Fehlt der Hauptzweig im Spiegel, wirft `projektdatei` `SpiegelNichtBereit` mit
    dem Wortlaut des Spiegels, nicht die Ablehnung „nicht lesbar: fehlt“; `planbefehle` lässt es
    durch. Ein Repo-Fehler bekommt festen Text ohne den rohen Repo-Text."""
    projekt = fabrik.projekt(hauptzweig="main")
    zugang = cast(git.GitZugang, object())
    monkeypatch.setattr(handumsetzung, "lesezugang_fuer", lambda p: zugang)
    monkeypatch.setattr(git, "commit_aufloesen", lambda zugang, ref: None)
    for aufruf in (
        lambda: handumsetzung.projektdatei(projekt, zugang),
        lambda: handumsetzung.planbefehle(projekt),
    ):
        with pytest.raises(SpiegelNichtBereit) as info:
            aufruf()
        assert str(info.value) == "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel"

    def kaputt(zugang: git.GitZugang, ref: str) -> str:
        raise git.GitFehler("roher-repo-text")

    monkeypatch.setattr(git, "commit_aufloesen", kaputt)
    with pytest.raises(SpiegelNichtBereit) as info:
        handumsetzung.projektdatei(projekt, zugang)
    assert "roher-repo-text" not in str(info.value)


@pytest.mark.django_db
def test_dienst_fuer_bindet_die_aktuelle_befehlsquelle() -> None:
    p = fabrik.projekt()
    a = fabrik.aufgabe(projekt=p, schritt="planentwurf")
    dienst = speicher.dienst_fuer(p)
    quelle: Any = dienst._planbefehle
    assert (quelle.func, quelle.args) == (handumsetzung.planbefehle, (p,))
    umfeld = dienst.programmregel_umfeld(a.pk, "planentwurf")
    assert umfeld is not None
    assert "befehle" not in umfeld
