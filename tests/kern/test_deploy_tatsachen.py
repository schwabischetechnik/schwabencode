"""Deploy-Tatsachen für V1, V3, V4 und V10 (10 §3, A442, A291) gegen einen echten Spiegel.

Der Ursprung ist ein nacktes Repository unter `<tmp>/forgejo/besitzer/repo.git` (wie
`test_git.py`), der SSH-Test ist ein Ersatz. Kein sshziel, kein e2e.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from schwabencode_kern.deploy import (
    SSH_TEST_GUELTIG,
    DeployAufgabe,
    DeployLauf,
    DeployUmgebung,
    Projektdaten,
    tatsachen_ermitteln,
    vorpruefungen,
)
from schwabencode_kern.git import spiegel_aktualisieren
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.ssh import SshFehler
from schwabencode_kern.zustand import Rolle
from tests.kern.test_git import Welt, nackter_ursprung, roh, zugang_fuer

JETZT = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
FREMD = "f" * 40


class SshErsatz:
    """Zählt die Aufrufe und antwortet mit dem vorgegebenen Exit-Code oder wirft."""

    def __init__(self, exit_code: int = 0, fehler: Exception | None = None) -> None:
        self.exit_code = exit_code
        self.fehler = fehler
        self.aufrufe = 0

    def __call__(self) -> Befehlsergebnis:
        self.aufrufe += 1
        if self.fehler is not None:
            raise self.fehler
        return Befehlsergebnis(self.exit_code, "", 5, False)


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    fern = tmp_path / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(tmp_path, "clone", "-q", str(fern), "arbeit")
    roh(tmp_path / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(tmp_path, zugang_fuer(tmp_path))


@pytest.fixture
def staende(welt: Welt) -> dict[str, str]:
    """main: alt → mit_skript (deploy.sh) → neu; daneben ein Zweig `seite`, nie gemergt."""
    alt = welt.commit("a.txt", "eins\n")
    mit_skript = welt.commit(".schwabencode/deploy.sh", "#!/bin/sh\n")
    neu = welt.commit("a.txt", "zwei\n")
    welt.neuer_zweig("seite", alt)
    seite = welt.commit("b.txt", "seite\n", zweig="seite")
    spiegel_aktualisieren(welt.zugang)
    return {"alt": alt, "mit_skript": mit_skript, "neu": neu, "seite": seite}


def _ermitteln(
    welt: Welt,
    merge: str,
    stand: str = "",
    daten: Projektdaten | None = None,
    ssh: Callable[[], Befehlsergebnis] | None = None,
) -> Projektdaten:
    return tatsachen_ermitteln(
        DeployAufgabe(kopf_commit="k" * 40, merge_commit=merge),
        DeployUmgebung("int", stand_commit=stand),
        daten or Projektdaten(jetzt=JETZT),
        zugang=welt.zugang,
        ssh_testen=ssh or SshErsatz(),
    )


# --- V1 merge_im_hauptzweig ---------------------------------------------------------------------


def test_v1_merge_im_hauptzweig(welt: Welt, staende: dict[str, str]) -> None:
    assert _ermitteln(welt, staende["mit_skript"]).merge_im_hauptzweig is True
    assert _ermitteln(welt, staende["neu"]).merge_im_hauptzweig is True  # gleich dem Kopf


def test_v1_nicht_im_hauptzweig(welt: Welt, staende: dict[str, str]) -> None:
    assert _ermitteln(welt, staende["seite"]).merge_im_hauptzweig is False


@pytest.mark.parametrize("merge", ["", FREMD, "-x", "main"])
def test_v1_leer_unbekannt_oder_ungueltig_ist_falsch(
    welt: Welt, staende: dict[str, str], merge: str
) -> None:
    assert _ermitteln(welt, merge).merge_im_hauptzweig is False


# --- V3 deploy_sh_vorhanden ---------------------------------------------------------------------


def test_v3_deploy_sh_im_stand_von_merge_commit(welt: Welt, staende: dict[str, str]) -> None:
    assert _ermitteln(welt, staende["mit_skript"]).deploy_sh_vorhanden is True
    assert _ermitteln(welt, staende["alt"]).deploy_sh_vorhanden is False
    assert _ermitteln(welt, "").deploy_sh_vorhanden is False


def test_v3_ausfuehrbares_skript_gilt(welt: Welt, staende: dict[str, str]) -> None:
    roh(welt.arbeit, "checkout", "-q", "main")  # `staende` endet auf dem Zweig `seite`
    (welt.arbeit / ".schwabencode" / "deploy.sh").chmod(0o755)
    roh(welt.arbeit, "commit", "-q", "-am", "x")
    roh(welt.arbeit, "push", "-q", "origin", "main")
    spiegel_aktualisieren(welt.zugang)
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    assert _ermitteln(welt, kopf).deploy_sh_vorhanden is True


@pytest.mark.parametrize("art", ["verzeichnis", "verweis"])
def test_v3_verzeichnis_oder_verweis_ist_kein_skript(welt: Welt, art: str) -> None:
    """`git show` gelingt auch für einen Baum; ein Verweis zeigt auf ein Skript, das nicht im
    Stand liegt. Beides ist kein `deploy.sh` (Kalt-Review K6 B3)."""
    welt.commit("a.txt", "eins\n")
    if art == "verzeichnis":
        kopf = welt.commit(".schwabencode/deploy.sh/innen.sh", "#!/bin/sh\n")
    else:
        (welt.arbeit / ".schwabencode").mkdir()
        (welt.arbeit / ".schwabencode" / "deploy.sh").symlink_to("/opt/deploy.sh")
        roh(welt.arbeit, "add", "-A")
        roh(welt.arbeit, "commit", "-q", "-m", "verweis")
        roh(welt.arbeit, "push", "-q", "origin", "main")
        kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert _ermitteln(welt, kopf).deploy_sh_vorhanden is False


# --- V10 stand_ist_vorfahre ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stand", "erwartet"),
    [("", True), ("alt", True), ("mit_skript", True), ("neu", False), ("seite", False)],
)
def test_v10_stand_leer_gleich_oder_vorfahre(
    welt: Welt, staende: dict[str, str], stand: str, erwartet: bool
) -> None:
    commit = staende.get(stand, "")
    assert _ermitteln(welt, staende["mit_skript"], stand=commit).stand_ist_vorfahre is erwartet


def test_v10_unbekannter_stand_ist_falsch(welt: Welt, staende: dict[str, str]) -> None:
    assert _ermitteln(welt, staende["mit_skript"], stand=FREMD).stand_ist_vorfahre is False


# --- V4 ssh_test_ok -----------------------------------------------------------------------------


def test_v4_frischer_erfolgreicher_test_wird_nicht_wiederholt(
    welt: Welt, staende: dict[str, str]
) -> None:
    ssh = SshErsatz(exit_code=1)
    zeit = JETZT - SSH_TEST_GUELTIG + timedelta(minutes=1)
    daten = Projektdaten(jetzt=JETZT, ssh_test_ok=True, ssh_test_zeit=zeit)
    p = _ermitteln(welt, staende["neu"], daten=daten, ssh=ssh)
    assert (p.ssh_test_ok, p.ssh_test_zeit, ssh.aufrufe) == (True, zeit, 0)


@pytest.mark.parametrize(
    ("ok", "alter"),
    [(True, SSH_TEST_GUELTIG), (False, timedelta(minutes=1)), (False, None)],
    ids=["zu_alt", "gescheitert", "nie_getestet"],
)
def test_v4_sonst_wird_jetzt_getestet(
    welt: Welt, staende: dict[str, str], ok: bool, alter: timedelta | None
) -> None:
    zeit = None if alter is None else JETZT - alter
    daten = Projektdaten(jetzt=JETZT, ssh_test_ok=ok, ssh_test_zeit=zeit)
    gelingt = SshErsatz(exit_code=0)
    p = _ermitteln(welt, staende["neu"], daten=daten, ssh=gelingt)
    assert (p.ssh_test_ok, p.ssh_test_zeit, gelingt.aufrufe) == (True, JETZT, 1)
    scheitert = SshErsatz(exit_code=255)
    p = _ermitteln(welt, staende["neu"], daten=daten, ssh=scheitert)
    assert (p.ssh_test_ok, p.ssh_test_zeit, scheitert.aufrufe) == (False, JETZT, 1)


@pytest.mark.parametrize("fehler", [SshFehler("kein Schlüssel"), OSError("ssh fehlt")])
def test_v4_fehler_beim_test_ist_falsch(
    welt: Welt, staende: dict[str, str], fehler: Exception
) -> None:
    p = _ermitteln(welt, staende["neu"], ssh=SshErsatz(fehler=fehler))
    assert (p.ssh_test_ok, p.ssh_test_zeit) == (False, JETZT)


# --- Andere Felder bleiben, und der Durchstich durch die Vorprüfungen ---------------------------


def test_uebrige_tatsachen_bleiben_unveraendert(welt: Welt, staende: dict[str, str]) -> None:
    daten = Projektdaten(jetzt=JETZT, rolle=Rolle.LEITUNG, gescheiterte_outbox=2)
    p = _ermitteln(welt, staende["neu"], daten=daten)
    assert (p.rolle, p.gescheiterte_outbox, p.jetzt) == (Rolle.LEITUNG, 2, JETZT)


def test_durchstich_v1_v3_v4_v10_bestehen(welt: Welt, staende: dict[str, str]) -> None:
    merge = staende["mit_skript"]
    aufgabe = DeployAufgabe(kopf_commit="k" * 40, merge_commit=merge)
    umgebung = DeployUmgebung("int", stand_commit=staende["alt"])
    daten = tatsachen_ermitteln(
        aufgabe,
        umgebung,
        Projektdaten(jetzt=JETZT, rolle=Rolle.ENTWICKLER),
        zugang=welt.zugang,
        ssh_testen=SshErsatz(),
    )
    laeufe = [DeployLauf("pruefungen", "angenommen", commit="k" * 40)]
    ergebnis = {v.name: v.bestanden for v in vorpruefungen(aufgabe, umgebung, laeufe, daten)}
    for name in (
        "v1_merge_im_hauptzweig",
        "v3_deploy_skript",
        "v4_ssh_getestet",
        "v10_kein_neuerer_stand",
    ):
        assert ergebnis[name] is True, name
