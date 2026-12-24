# SPDX-License-Identifier: EUPL-1.2
"""V1 (b4b): Prüfung und Zugriff am selben aufgelösten Pfad, für Sandbox und SSH."""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import (
    _SKRIPT_LESEN,
    _SKRIPT_LOESCHEN,
    _SKRIPT_SCHREIBEN,
    _SKRIPT_SUCHEN_SANDBOX,
    _SKRIPT_SUCHEN_SSH,
    ArbeitsplatzFehler,
    PfadAusserhalb,
    SshArbeitsplatz,
)
from tests.hilfen.fernrechner import Fernrechner, fernrechner, sitzung_ohne_verbindung

# Name -> (Skript, weiteres Argument `$3`, stdin). Sandbox und SSH nehmen dieselben Prüfzeilen.
BEFEHLE = {
    "lesen": (_SKRIPT_LESEN, [], b""),
    "schreiben": (_SKRIPT_SCHREIBEN, [], b"neu\n"),
    "loeschen": (_SKRIPT_LOESCHEN, [], b""),
    "suchen-sandbox": (_SKRIPT_SUCHEN_SANDBOX, [], b"geheim\n"),
    "suchen-ssh": (_SKRIPT_SUCHEN_SSH, ["geheim"], b""),
}


def lauf(baum: Path, name: str, pfad: str) -> subprocess.CompletedProcess[bytes]:
    skript, rest, eingabe = BEFEHLE[name]
    argv = ["sh", "-c", skript, "sh", str(baum), pfad, *rest]
    return subprocess.run(argv, input=eingabe, capture_output=True, check=False)


def aussen(wurzel: Path) -> list[tuple[str, str]]:
    """Alles unter `wurzel` außer dem Baum (mit `.git`): Pfad und sha256, bei Verweisen Ziel."""
    liste = []
    for ordner, namen, dateien in os.walk(wurzel):  # folgt keinem Verweis auf einen Ordner
        if Path(ordner) == wurzel / "baum":
            namen[:] = [n for n in namen if n == ".git"]
            dateien[:] = []
        liste += [(str(Path(ordner, n)), "Ordner") for n in namen]
        for n in dateien:
            pfad = Path(ordner, n)
            inhalt = os.readlink(pfad).encode() if pfad.is_symlink() else pfad.read_bytes()
            liste.append((str(pfad), hashlib.sha256(inhalt).hexdigest()))
    return sorted(liste)


def ordnernamen(bisher: int, gesamt: int) -> Iterator[str]:
    """Namen (je höchstens 200 Byte), die einen Pfad von `bisher` auf `gesamt` Byte bringen."""
    while (rest := gesamt - bisher) > 0:
        n = min(200, rest - 1)
        if rest - 1 - n == 1:  # ein Rest von 1 Byte ließe sich nicht mehr füllen
            n -= 1
        yield "k" * n
        bisher += 1 + n


@pytest.fixture
def fern(monkeypatch: pytest.MonkeyPatch) -> Fernrechner:
    return fernrechner(monkeypatch)


@pytest.fixture
def wurzel(tmp_path: Path) -> Path:
    (tmp_path / "aussen").mkdir()
    (tmp_path / "aussen" / "ziel.txt").write_text("geheim\n", encoding="utf-8")
    baum = tmp_path / "baum"
    (baum / ".git").mkdir(parents=True)
    (baum / ".git" / "config").write_text("[x]\n", encoding="utf-8")
    (baum / "innen.txt").write_text("geheim\n", encoding="utf-8")
    (baum / "x").symlink_to("../aussen")  # Verweis hinaus
    (baum / "g").symlink_to(".git")  # Verweis nach .git
    (baum / "k2").symlink_to(".git")
    (baum / "k1").symlink_to("k2")  # Kette k1 -> k2 -> .git
    (baum / "s1").symlink_to("s2")
    (baum / "s2").symlink_to("s1")  # Schleife
    (baum / "v").symlink_to("innen.txt")  # Verweis auf eine Datei im Baum
    return tmp_path


AUSBRUECHE = [
    "x/ziel.txt",
    "../aussen/ziel.txt",
    ".git/config",
    ".GIT/config",
    "g/config",
    "k1/config",
    "a/../../aussen/ziel.txt",
    "a\nb",
    "l" * 4096,  # Pfadlänge ab 4096 Byte (E15)
]


@pytest.mark.parametrize("name", BEFEHLE)
@pytest.mark.parametrize("pfad", AUSBRUECHE)
def test_ausbruch_endet_mit_9_und_aussen_bleibt_gleich(wurzel: Path, name: str, pfad: str) -> None:
    vorher = aussen(wurzel)
    assert vorher  # Positivkontrolle: die Außenliste ist nicht leer
    r = lauf(wurzel / "baum", name, pfad)
    assert (r.returncode, r.stdout) == (9, b"")  # nichts ausgegeben, bevor geprüft wurde
    assert aussen(wurzel) == vorher


@pytest.mark.parametrize("name", BEFEHLE)
def test_schleife_scheitert_mit_zugriffsfehler_nicht_mit_9(wurzel: Path, name: str) -> None:
    """E13: der Kernel meldet ELOOP; das ist ein Fehler (ArbeitsplatzFehler), kein Ausbruch."""
    vorher = aussen(wurzel)
    rc = lauf(wurzel / "baum", name, "s1/datei").returncode
    assert rc not in (0, 9) and (rc >= 2 if name.startswith("suchen") else rc >= 1)
    assert aussen(wurzel) == vorher
    assert (wurzel / "baum" / "s1").is_symlink() and (wurzel / "baum" / "s2").is_symlink()


def test_loeschen_entfernt_den_verweis_nicht_das_ziel(wurzel: Path) -> None:
    vorher = aussen(wurzel)
    assert lauf(wurzel / "baum", "loeschen", "v").returncode == 0
    assert not (wurzel / "baum" / "v").is_symlink()
    assert (wurzel / "baum" / "innen.txt").exists()
    assert aussen(wurzel) == vorher


def test_loeschen_einer_schleife_entfernt_nur_den_verweis(wurzel: Path) -> None:
    """S2: `ln -s s2 s1; ln -s s1 s2`; `loeschen s1` wirkt nur innen."""
    vorher = aussen(wurzel)
    assert lauf(wurzel / "baum", "loeschen", "s1").returncode == 0
    assert not (wurzel / "baum" / "s1").is_symlink()
    assert (wurzel / "baum" / "s2").is_symlink()
    assert aussen(wurzel) == vorher


@pytest.fixture
def probe_b(tmp_path: Path) -> Path:
    """Probe B: Baumpfad 370 Byte, Ordnerkette bis 4096 Byte, `L` löst im Kernel nach außen auf."""
    wurzel = tmp_path.joinpath(*ordnernamen(len(str(tmp_path)) + len("/baum"), 370))
    (wurzel / "aussen" / "hooks").mkdir(parents=True)
    (wurzel / "aussen" / "ziel.txt").write_text("geheim\n", encoding="utf-8")
    baum = wurzel / "baum"
    (baum / ".git").mkdir(parents=True)
    (baum / ".git" / "config").write_text("[x]\n", encoding="utf-8")
    (baum / "innen.txt").write_text("geheim\n", encoding="utf-8")
    (wurzel / "opfer.txt").write_text("geheim\n", encoding="utf-8")  # Kernelziel von `L/opfer.txt`
    (wurzel / "vv").symlink_to(baum / "innen.txt")  # Kernelziel von `L/vv`
    fd, kette = os.open(baum, os.O_RDONLY), []
    for name in ordnernamen(len(str(baum)), 4096):
        os.mkdir(name, dir_fd=fd)
        fd, alt = os.open(name, os.O_RDONLY, dir_fd=fd), fd
        os.close(alt)
        kette.append(name)
    os.symlink(wurzel / "aussen" / "hooks", "C", dir_fd=fd)  # C zeigt nach außen
    eltern = os.open("..", os.O_RDONLY, dir_fd=fd)
    os.symlink(baum / "innen.txt", "vv", dir_fd=eltern)  # Ziel von `L/vv` im Baum (lexikalisch)
    os.close(eltern)
    os.close(fd)
    (baum / "L").symlink_to("/".join(kette) + "/C/../..")  # der Kernel löst L auf `wurzel` auf
    return wurzel


# Probe B (A1657): p unter 4096 Byte, Kette 4096 Byte. Pfad und Exit je Befehl, Außenliste gleich.
PROBE_B = {
    "lesen": ("L/geheim.txt", 1),
    "schreiben": ("L/neu.txt", 0),
    "loeschen": ("L/opfer.txt", 9),  # das Kernelziel existiert, p nicht: `-ef` widerspricht
    "suchen-sandbox": ("L", 9),
    "suchen-ssh": ("L", 9),
}


@pytest.mark.parametrize("name", PROBE_B)
def test_probe_b_aussen_bleibt_gleich(probe_b: Path, name: str) -> None:
    pfad, erwartet = PROBE_B[name]
    vorher = aussen(probe_b)
    assert vorher  # Positivkontrolle: die Außenliste ist nicht leer
    r = lauf(probe_b / "baum", name, pfad)
    assert (r.returncode, r.stdout) == (erwartet, b"")
    assert aussen(probe_b) == vorher


def test_probe_b_loeschen_trifft_den_verweis_im_baum_nicht_den_am_kernelziel(probe_b: Path) -> None:
    """`L/vv`: p zeigt in den Baum, der Kernel nach außen. Weg ist nur der Verweis in p."""
    baum = probe_b / "baum"
    innen = baum.joinpath(*os.readlink(baum / "L").split("/")[:-4], "vv")  # der Ort von p
    vorher = aussen(probe_b)
    assert innen.is_symlink() and (probe_b / "vv").is_symlink()
    assert lauf(baum, "loeschen", "L/vv").returncode == 0
    assert not innen.is_symlink()
    assert aussen(probe_b) == vorher  # `wurzel/vv` bleibt


@pytest.mark.parametrize("name", ["lesen", "suchen-ssh"])
def test_ziele_im_baum_bleiben_nutzbar(wurzel: Path, name: str) -> None:
    pfad = "v" if name == "lesen" else "innen.txt"
    assert lauf(wurzel / "baum", name, pfad).returncode == 0


@pytest.mark.parametrize("name", BEFEHLE)
@pytest.mark.parametrize("pfad", [".", ""])
def test_baum_wurzel_des_dateisystems_wird_abgelehnt(name: str, pfad: str) -> None:
    assert lauf(Path("/"), name, pfad).returncode == 9


@pytest.fixture
def schleifenbaum(tmp_path: Path) -> Path:
    """`l` zeigt über eine Schleife auf den Baum: lexikalisch ist `l/a.txt` da, im Kernel nicht."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("geheim\n", encoding="utf-8")
    (tmp_path / "schleife").symlink_to("schleife")
    (tmp_path / "l").symlink_to("schleife/..")
    (tmp_path / "sub" / ".GIT").symlink_to("../a.txt")
    (tmp_path / "sub" / "x").symlink_to("../a.txt")
    return tmp_path


def abbild(baum: Path) -> list[tuple[str, str]]:
    """Alle Einträge unter `baum` mit Hash, bei Verweisen mit Ziel."""
    liste = []
    for ordner, namen, dateien in os.walk(baum):
        for n in namen + dateien:
            p = Path(ordner, n)
            inhalt = os.readlink(p) if p.is_symlink() else str(p.is_dir()) + p.name
            if p.is_file():
                inhalt = hashlib.sha256(p.read_bytes()).hexdigest()
            liste.append((str(p), inhalt))
    return sorted(liste)


@pytest.mark.parametrize("name", BEFEHLE)
def test_pfad_den_nur_der_kernel_nicht_aufloest_endet_mit_2(schleifenbaum: Path, name: str) -> None:
    vorher = abbild(schleifenbaum)
    r = lauf(schleifenbaum, name, "l/a.txt")
    assert (r.returncode, r.stdout) == (2, b"")
    assert abbild(schleifenbaum) == vorher


def test_loeschen_am_blatt_dot_git_endet_mit_9_ein_gewoehnlicher_verweis_mit_0(
    schleifenbaum: Path,
) -> None:
    vorher = abbild(schleifenbaum)
    assert lauf(schleifenbaum, "loeschen", "sub/.GIT").returncode == 9
    assert abbild(schleifenbaum) == vorher
    assert lauf(schleifenbaum, "loeschen", "sub/x").returncode == 0
    assert not (schleifenbaum / "sub" / "x").is_symlink()


@pytest.mark.parametrize("methode", ["lesen", "schreiben", "loeschen", "suchen"])
def test_schleife_wird_einmal_geworfen_und_nicht_wiederholt(
    fern: Fernrechner, tmp_path: Path, methode: str
) -> None:
    """Exit 1 (suchen: 2) von `sh` heißt ArbeitsplatzFehler, nie PfadAusserhalb, nie leer."""
    platz = SshArbeitsplatz(sitzung_ohne_verbindung(tmp_path), "/srv/dev/", 7, {}, set())
    fern.antwort = lambda a: (2 if methode == "suchen" else 1, b"ELOOP")
    aufrufe: dict[str, Callable[[], object]] = {
        "lesen": lambda: platz.lesen("s1/d"),
        "schreiben": lambda: platz.schreiben("s1/d", b""),
        "loeschen": lambda: platz.loeschen("s1/d"),
        "suchen": lambda: platz.suchen("x", "s1"),
    }
    with pytest.raises(ArbeitsplatzFehler) as fehler:
        aufrufe[methode]()
    assert not isinstance(fehler.value, PfadAusserhalb)
    assert len(fern.aufrufe) == 1


@pytest.mark.parametrize("name", ["suchen-sandbox", "suchen-ssh"])
@pytest.mark.parametrize("ordner", [".git", ".GIT", ".Git"])
def test_suche_ueberspringt_git_in_jeder_schreibweise(
    tmp_path: Path, name: str, ordner: str
) -> None:
    """Wie Lokal (A1594): die Suche liefert nichts aus `.git` in keiner Schreibweise."""
    (tmp_path / "sub" / ordner).mkdir(parents=True)
    (tmp_path / "sub" / ordner / "config").write_text("geheim\n")
    (tmp_path / "sub" / "a.txt").write_text("geheim\n")  # Positivkontrolle
    r = lauf(tmp_path, name, ".")
    assert (r.returncode, r.stdout) == (0, b"./sub/a.txt:1:geheim\n")
