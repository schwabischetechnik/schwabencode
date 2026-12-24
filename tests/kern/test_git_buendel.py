"""Tabelle 07 Abschnitt 2, Zeilen der Bündel: `hauptzweig_buendel`, `buendel_erzeugen`,
`buendel_einspielen`, dazu `abbild_dateien` für den Schlüssel des vorbereiteten Abbilds (07 §4).

Gegen echtes git und einen lokalen Ursprung (`tests/hilfen/spiegel.py`).
"""

from dataclasses import replace
from pathlib import Path

import pytest

from schwabencode_kern.git import (
    GitFehler,
    abbild_dateien,
    buendel_einspielen,
    buendel_erzeugen,
    hauptzweig_buendel,
    zweig_anlegen,
)
from tests.hilfen.spiegel import Ursprung, git_roh, git_text, ursprung_anlegen


@pytest.fixture
def ursprung(tmp_path: Path) -> Ursprung:
    return ursprung_anlegen(tmp_path)


def koepfe(buendel: bytes, ordner: Path) -> dict[str, str]:
    """Die Köpfe eines Bündels: Ref-Name → Commit."""
    datei = ordner / "pruef.bundle"
    datei.write_bytes(buendel)
    text = git_text(ordner, "bundle", "list-heads", str(datei))
    return {name: sha for sha, name in (z.split(" ", 1) for z in text.splitlines())}


def klon_mit_commit(ursprung: Ursprung, buendel: bytes, zweig: str, nr: int) -> Path:
    """Klont ein Bündel wie ein Arbeitsplatz, macht einen Commit und gibt den Ordner zurück."""
    ordner = ursprung.ordner / f"klon{nr}"
    datei = ursprung.ordner / f"klon{nr}.bundle"
    datei.write_bytes(buendel)
    git_roh(ursprung.ordner, "clone", "-q", "-b", zweig, str(datei), ordner.name)
    (ordner / f"neu{nr}.txt").write_text("neu\n", encoding="utf-8")
    git_roh(ordner, "add", "-A")
    git_roh(ordner, "commit", "-q", "-m", f"neu {nr}")
    return ordner


def test_hauptzweig_buendel_enthaelt_den_hauptzweig_des_ursprungs(ursprung: Ursprung) -> None:
    kopf = ursprung.commit("pyproject.toml", "[project]\n")
    buendel = hauptzweig_buendel(ursprung.zugang)
    assert koepfe(buendel, ursprung.ordner) == {"refs/remotes/origin/main": kopf}


def test_buendel_erzeugen_enthaelt_den_arbeitszweig(ursprung: Ursprung) -> None:
    basis = ursprung.spiegel_ref("refs/remotes/origin/main")
    assert zweig_anlegen(ursprung.zugang, "sc/aufgabe-1", basis)
    buendel = buendel_erzeugen(ursprung.zugang, "sc/aufgabe-1")
    assert koepfe(buendel, ursprung.ordner) == {"refs/heads/sc/aufgabe-1": basis}


def test_buendel_erzeugen_ohne_zweig_scheitert(ursprung: Ursprung) -> None:
    with pytest.raises(GitFehler):
        buendel_erzeugen(ursprung.zugang, "gibt-es-nicht")


def test_buendel_einspielen_setzt_den_zweig_im_spiegel(ursprung: Ursprung) -> None:
    basis = ursprung.spiegel_ref("refs/remotes/origin/main")
    zweig_anlegen(ursprung.zugang, "sc/aufgabe-2", basis)
    klon = klon_mit_commit(
        ursprung, buendel_erzeugen(ursprung.zugang, "sc/aufgabe-2"), "sc/aufgabe-2", 1
    )
    neu = git_text(klon, "rev-parse", "HEAD")
    rueck = git_roh(klon, "bundle", "create", "-", f"{basis}..sc/aufgabe-2")
    buendel_einspielen(ursprung.zugang, rueck, "sc/aufgabe-2")
    assert ursprung.spiegel_ref("refs/heads/sc/aufgabe-2") == neu
    # Die Bündeldatei lebt nur für den Aufruf.
    assert list((ursprung.zugang.datenverzeichnis / "tmp").iterdir()) == []


def test_buendel_einspielen_verweigert_einen_fremden_verlauf(ursprung: Ursprung) -> None:
    """Ohne `+` lehnt git ab, was den Zweig nicht vorwärts bewegt."""
    basis = ursprung.spiegel_ref("refs/remotes/origin/main")
    zweig_anlegen(ursprung.zugang, "sc/a", basis)
    buendel = buendel_erzeugen(ursprung.zugang, "sc/a")
    erster = klon_mit_commit(ursprung, buendel, "sc/a", 1)
    zweiter = klon_mit_commit(ursprung, buendel, "sc/a", 2)
    buendel_einspielen(
        ursprung.zugang, git_roh(erster, "bundle", "create", "-", f"{basis}..sc/a"), "sc/a"
    )
    stand = ursprung.spiegel_ref("refs/heads/sc/a")
    with pytest.raises(GitFehler):
        buendel_einspielen(
            ursprung.zugang, git_roh(zweiter, "bundle", "create", "-", f"{basis}..sc/a"), "sc/a"
        )
    assert ursprung.spiegel_ref("refs/heads/sc/a") == stand
    assert list((ursprung.zugang.datenverzeichnis / "tmp").iterdir()) == []


def test_buendel_einspielen_nie_in_den_hauptzweig(ursprung: Ursprung) -> None:
    with pytest.raises(GitFehler):
        buendel_einspielen(ursprung.zugang, b"egal", "main")


@pytest.mark.parametrize("zweig", ["-x", "", "a b", "../x"])
def test_buendel_funktionen_lehnen_ungueltige_namen_ab(ursprung: Ursprung, zweig: str) -> None:
    with pytest.raises(ValueError):
        buendel_erzeugen(ursprung.zugang, zweig)
    with pytest.raises(ValueError):
        buendel_einspielen(ursprung.zugang, b"egal", zweig)


def test_buendel_ohne_spiegel_scheitert(tmp_path: Path) -> None:
    ursprung = ursprung_anlegen(tmp_path)
    leer = replace(ursprung.zugang, projekt_id="ohne", test_erlaubt_file=True)
    with pytest.raises(GitFehler):
        hauptzweig_buendel(leer)


def test_abbild_dateien_aus_der_festen_liste_in_der_wurzel_des_hauptzweigs(
    ursprung: Ursprung,
) -> None:
    """07 §4 Schritt 1: nur Dateien der festen Liste, nur am Hauptzweig, nur in der Wurzel."""
    ursprung.commit("requirements-dev.txt", "pytest\n")
    ursprung.commit("uv.lock", "sperre\n")
    ursprung.commit("paket/pyproject.toml", "[project]\n")
    ursprung.commit("requirements.in", "nicht in der Liste\n")
    ursprung.commit("go.mod", "nur im Arbeitszweig\n", zweig="sc/nebenbei")
    assert abbild_dateien(ursprung.zugang) == {
        "requirements-dev.txt": b"pytest\n",
        "uv.lock": b"sperre\n",
    }
