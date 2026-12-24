"""Vertragstests 07 Abschnitt 8 gegen `LokalArbeitsplatz`; Tabelle 07 Abschnitt 6 (git-Aufrufe)."""

import hashlib
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from schwabencode_kern import arbeitsplatz as arbeitsplatz_modul
from schwabencode_kern.arbeitsplatz import (
    _SKRIPT_LESEN,
    GIT_WARTUNG_IM_VORDERGRUND,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    LokalArbeitsplatz,
    PfadAusserhalb,
    git_aufruf_pruefen,
    pfad_pruefen,
)
from schwabencode_kern.messung import messen
from tests.hilfen.spec_tabelle import zuordnen

BEFEHLE = {
    "klammern": "printf '<%s>'",
    "wo": "pwd",
    "umgebung": "env",
    "schlafen": "echo $$ > zeuge.pid; exec sleep 60",
    "marke": "touch marke.txt",
    "fehler": "echo kaputt >&2; exit 4",
    "viel": "head -c 1100000 /dev/zero",
}
ERLAUBT = {"klammern", "wo", "umgebung", "schlafen", "fehler", "viel", "ohne_befehl"}


def git_roh(ordner: Path, *argumente: str) -> str:
    umgebung = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(ordner.parent),
        **GIT_WARTUNG_IM_VORDERGRUND,  # keine verwaisten Wartungsprozesse (A297)
    }
    lauf = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *argumente],
        cwd=ordner,
        env=umgebung,
        capture_output=True,
        text=True,
        check=True,
    )
    return lauf.stdout.strip()


@dataclass
class Quelle:
    ordner: Path
    buendel: bytes
    erster: str
    zweiter: str


@pytest.fixture
def quelle(tmp_path: Path) -> Quelle:
    ordner = tmp_path / "quelle"
    ordner.mkdir()
    git_roh(ordner, "init", "-q", "-b", "main")
    (ordner / "a.txt").write_text("eins\n", encoding="utf-8")
    git_roh(ordner, "add", "-A")
    git_roh(ordner, "commit", "-q", "-m", "erster")
    erster = git_roh(ordner, "rev-parse", "HEAD")
    (ordner / "a.txt").write_text("zwei\n", encoding="utf-8")
    git_roh(ordner, "commit", "-q", "-am", "zweiter")
    zweiter = git_roh(ordner, "rev-parse", "HEAD")
    datei = tmp_path / "quelle.bundle"
    git_roh(ordner, "bundle", "create", str(datei), "main")
    return Quelle(ordner, datei.read_bytes(), erster, zweiter)


@pytest.fixture
def platz(quelle: Quelle) -> Iterator[LokalArbeitsplatz]:
    arbeitsplatz = LokalArbeitsplatz(BEFEHLE, ERLAUBT)
    arbeitsplatz.aufbauen(quelle.buendel, "main", quelle.zweiter)
    yield arbeitsplatz
    arbeitsplatz.abbauen()


# --- Pfadregel (07 Abschnitt 1) -------------------------------------------------------------

# (Pfad, erlaubt)
PFADFAELLE: list[tuple[str, bool]] = [
    ("a.txt", True),
    ("\u00e4/\u00f6.txt", True),
    ("a\udce4.txt", True),
    ("dir/a.txt", True),
    (".", True),
    ("a/./b", True),
    ("..a", True),
    ("a..b", True),
    ("..", False),
    ("../x", False),
    ("a/../b", False),
    ("a/..", False),
    ("/etc/passwd", False),
    ("/", False),
    ("a\x00b", False),
    ("a\nb", False),  # A1556: jedes Steuerzeichen (unter 0x20, dazu 0x7f) ist verboten
    ("a\rb", False),
    ("a\tb", False),
    ("a\x1fb", False),
    ("a\x7fb", False),
    ("a b", True),  # das Leerzeichen (0x20) bleibt erlaubt
    ("\ud800", False),
    ("a\ud800b", False),
    ("", False),
]


@pytest.mark.parametrize(("pfad", "erlaubt"), PFADFAELLE)
def test_pfadregel(pfad: str, erlaubt: bool) -> None:
    if erlaubt:
        pfad_pruefen(pfad)
    else:
        with pytest.raises(PfadAusserhalb):
            pfad_pruefen(pfad)


@pytest.mark.parametrize("pfad", [p for p, erlaubt in PFADFAELLE if not erlaubt])
def test_alle_pfadoperationen_lehnen_verbotene_pfade_ab(
    platz: LokalArbeitsplatz, pfad: str
) -> None:
    with pytest.raises(PfadAusserhalb):
        platz.lesen(pfad)
    with pytest.raises(PfadAusserhalb):
        platz.schreiben(pfad, b"x")
    with pytest.raises(PfadAusserhalb):
        platz.loeschen(pfad)
    with pytest.raises(PfadAusserhalb):
        platz.suchen("x", pfad)


def test_messzugriff_liest_byte_namen(platz: LokalArbeitsplatz) -> None:
    zugriff = messen._Zugriff(platz)
    assert zugriff.lies("../x") is None
    assert zugriff.lies("\ud800") is None

    name = os.fsdecode(b"a\xe4.txt")
    try:
        (platz.arbeitsverzeichnis / name).write_bytes(b"x")
    except OSError as fehler:
        pytest.skip(f"Datei mit Byte-Namen konnte nicht angelegt werden: {fehler}")
    assert name in zugriff.finde("*.txt")
    assert zugriff.lies(name) == "x"


@pytest.mark.parametrize(
    "muster",
    [
        "a\x00b",
        "\ud800",
        "\ud800/*",
        "../*",
        "",
        "/etc/passwd",
        "/".join(["*"] * 1000),
        "/".join(["*"] * 64),
    ],
)
def test_messzugriff_unsuchbares_muster_liefert_nichts(
    platz: LokalArbeitsplatz, muster: str
) -> None:
    if muster.count("/") == 63:
        ziel = platz.arbeitsverzeichnis / ("d/" * 63 + "x")
        ziel.parent.mkdir(parents=True)
        ziel.touch()
    assert messen._Zugriff(platz).finde(muster) == []


def test_messzugriff_findet_datei_mit_drei_jokern(platz: LokalArbeitsplatz) -> None:
    ziel = platz.arbeitsverzeichnis / "a/b/c"
    ziel.parent.mkdir(parents=True)
    ziel.touch()
    assert messen._Zugriff(platz).finde("a/*/*") == ["a/b/c"]


@pytest.mark.parametrize("pfad", [".git/config", "a/.git/x", ".git", "./.git/config"])
def test_pfadregel_lehnt_die_komponente_git_ab(platz: LokalArbeitsplatz, pfad: str) -> None:
    with pytest.raises(PfadAusserhalb):
        pfad_pruefen(pfad)
    with pytest.raises(PfadAusserhalb):
        platz.lesen(pfad)
    for erlaubt in (".github/x", ".gitignore", "a.git/x", ".git2/x"):
        pfad_pruefen(erlaubt)


def test_belegpruefung_liest_nichts_unter_git(platz: LokalArbeitsplatz) -> None:
    """Eine KI-Antwort mit Prüfung auf `.git/config` (auch als Muster `.g*/config`) liest
    nichts: `finde` trifft nichts, `lies` gibt `None`. Positivkontrolle: Die Datei ist da."""
    assert "Schwabencode" in (platz.arbeitsverzeichnis / ".git" / "config").read_text("utf-8")
    zugriff = messen._Zugriff(platz)
    faelle = (
        ("a.txt", "zwei", "trifft_zu"),
        (".git/config", "Schwabencode", "nicht_ausfuehrbar"),
        (".g*/config", "Schwabencode", "nicht_ausfuehrbar"),
    )
    for pfad, muster, erwartet in faelle:
        pruefung = {"art": "muster_vorhanden", "pfad": pfad, "muster": muster}
        assert messen._belegpruefung({"befunde": [{"pruefung": pruefung}]}, zugriff) == [erwartet]
    assert zugriff.lies(".git/config") is None
    assert zugriff.finde(".g*/config") == []


def test_messzugriff_finde_byte_name_bleibt_suchbar(platz: LokalArbeitsplatz) -> None:
    name = os.fsdecode(b"a\xe4.txt")
    try:
        (platz.arbeitsverzeichnis / name).write_bytes(b"x")
    except OSError as fehler:
        pytest.skip(f"Datei mit Byte-Namen konnte nicht angelegt werden: {fehler}")
    assert messen._Zugriff(platz).finde(name) == [name]


def test_symbolischer_verweis_nach_aussen_wird_abgelehnt(
    platz: LokalArbeitsplatz, tmp_path: Path
) -> None:
    aussen = tmp_path / "aussen"
    aussen.mkdir()
    (aussen / "geheim.txt").write_text("nicht lesen", encoding="utf-8")
    (platz.arbeitsverzeichnis / "verweis").symlink_to(aussen)
    (platz.arbeitsverzeichnis / "datei_verweis").symlink_to(aussen / "geheim.txt")
    for pfad in ("verweis/geheim.txt", "datei_verweis"):
        with pytest.raises(PfadAusserhalb):
            platz.lesen(pfad)
    with pytest.raises(PfadAusserhalb):
        platz.schreiben("verweis/neu.txt", b"x")
    with pytest.raises(PfadAusserhalb):
        platz.loeschen("verweis/geheim.txt")
    with pytest.raises(PfadAusserhalb):
        platz.suchen("nicht", "verweis")
    assert (aussen / "geheim.txt").exists()
    assert not (aussen / "neu.txt").exists()


def test_symbolischer_verweis_nach_innen_ist_erlaubt(platz: LokalArbeitsplatz) -> None:
    (platz.arbeitsverzeichnis / "innen").symlink_to(platz.arbeitsverzeichnis / "a.txt")
    assert platz.lesen("innen") == b"zwei\n"


# Ein Verweis auf `.git` darf die Sperre der Pfadkomponente nicht umgehen (A1546): geprüft wird
# der aufgelöste Pfad (realpath), nicht nur der Text.


def _git_verweis(platz: LokalArbeitsplatz, name: str, ziel: str) -> None:
    (platz.arbeitsverzeichnis / name).symlink_to(platz.arbeitsverzeichnis / ziel)


def test_verweis_auf_git_verzeichnis_wird_abgelehnt(platz: LokalArbeitsplatz) -> None:
    assert (platz.arbeitsverzeichnis / ".git" / "config").is_file()
    _git_verweis(platz, "x", ".git")
    with pytest.raises(PfadAusserhalb):
        platz.lesen("x/config")
    with pytest.raises(PfadAusserhalb):
        platz.schreiben("x/neu", b"x")
    with pytest.raises(PfadAusserhalb):
        platz.loeschen("x/config")
    with pytest.raises(PfadAusserhalb):
        platz.suchen("name", "x")
    assert (platz.arbeitsverzeichnis / ".git" / "config").is_file()
    assert not (platz.arbeitsverzeichnis / ".git" / "neu").exists()


def test_verweis_auf_datei_in_git_wird_abgelehnt(platz: LokalArbeitsplatz) -> None:
    _git_verweis(platz, "y", ".git/config")
    with pytest.raises(PfadAusserhalb):
        platz.lesen("y")


def test_vorhandene_datei_wird_ueber_dateiverweis_nicht_ueberschrieben(
    platz: LokalArbeitsplatz, tmp_path: Path
) -> None:
    config = platz.arbeitsverzeichnis / ".git" / "config"
    vorher = config.read_bytes()
    aussen = tmp_path / "aussen.txt"
    aussen.write_text("alt", encoding="utf-8")
    _git_verweis(platz, "y", ".git/config")
    (platz.arbeitsverzeichnis / "z").symlink_to(aussen)
    for name in ("y", "z"):
        with pytest.raises(PfadAusserhalb):
            platz.schreiben(name, b"neu")
    assert config.read_bytes() == vorher
    assert aussen.read_text(encoding="utf-8") == "alt"


def test_suchen_ab_der_wurzel_folgt_keinem_verweis(
    platz: LokalArbeitsplatz, tmp_path: Path
) -> None:
    (platz.arbeitsverzeichnis / ".git" / "config").write_text("SUCHWORT\n", encoding="utf-8")
    (tmp_path / "aussen.txt").write_text("SUCHWORT\n", encoding="utf-8")
    (platz.arbeitsverzeichnis / "innen.txt").write_text("SUCHWORT\n", encoding="utf-8")
    _git_verweis(platz, "x", ".git")
    (platz.arbeitsverzeichnis / "o").symlink_to(tmp_path)
    (platz.arbeitsverzeichnis / "of").symlink_to(tmp_path / "aussen.txt")
    assert [t.datei for t in platz.suchen("SUCHWORT", ".")] == ["innen.txt"]


def test_suchen_ueberspringt_auch_eine_gewoehnliche_datei_namens_git(
    platz: LokalArbeitsplatz,
) -> None:
    """A1557: `--exclude-dir=.git` allein ließ eine Datei `.git` (Untermodul) durch, die `lesen`
    ablehnt. `.gitignore` und Ähnliches bleiben durchsuchbar."""
    baum = platz.arbeitsverzeichnis
    (baum / "sub").mkdir()
    (baum / "sub" / ".git").write_text("gitdir: ../x SUCHWORT\n", encoding="utf-8")
    (baum / "innen.txt").write_text("SUCHWORT\n", encoding="utf-8")
    (baum / ".gitignore").write_text("SUCHWORT\n", encoding="utf-8")
    assert sorted(t.datei for t in platz.suchen("SUCHWORT", ".")) == [".gitignore", "innen.txt"]
    assert platz.suchen("SUCHWORT", "sub") == []


def test_verweis_auf_baum_mit_steuerzeichen_im_namen_wird_lokal_abgelehnt(
    platz: LokalArbeitsplatz,
) -> None:
    baum = platz.arbeitsverzeichnis
    for endung, name in (("\n", "vn"), ("\r", "vr"), ("\nx", "vm")):
        fremd = baum.parent / (baum.name + endung)
        fremd.mkdir()
        (fremd / "h.txt").write_text("h", encoding="utf-8")
        (baum / name).symlink_to(f"../{baum.name}{endung}")
        with pytest.raises(PfadAusserhalb):
            platz.lesen(f"{name}/h.txt")
        with pytest.raises(PfadAusserhalb):
            platz.schreiben(f"{name}/h.txt", b"x")
        assert (fremd / "h.txt").read_text(encoding="utf-8") == "h"


def test_verweiskette_relatives_ziel_und_verweis_mitten_im_pfad_werden_abgelehnt(
    platz: LokalArbeitsplatz,
) -> None:
    baum = platz.arbeitsverzeichnis
    (baum.parent / "heim").mkdir(exist_ok=True)
    (baum.parent / "heim" / "h.txt").write_text("h", encoding="utf-8")
    (baum / "k2").symlink_to(".git")  # Kette k1 -> k2 -> .git
    (baum / "k1").symlink_to("k2")
    (baum / "r").symlink_to("../heim")  # relatives Ziel aus dem Baum hinaus
    (baum / "d").symlink_to(".")
    (baum / "x").symlink_to(".git")  # d/x/config: zwei Verweise mitten im Pfad
    vorher = (baum / ".git" / "config").read_bytes()
    for pfad in ("k1/config", "r/h.txt", "d/x/config"):
        with pytest.raises(PfadAusserhalb):
            platz.lesen(pfad)
        with pytest.raises(PfadAusserhalb):
            platz.schreiben(pfad, b"x")
    assert (baum / ".git" / "config").read_bytes() == vorher
    assert (baum.parent / "heim" / "h.txt").read_text(encoding="utf-8") == "h"


def _unterbaum_mit_git(platz: LokalArbeitsplatz) -> None:
    (platz.arbeitsverzeichnis / "sub" / ".git").mkdir(parents=True)
    (platz.arbeitsverzeichnis / "sub" / ".git" / "config").write_text("[x]\n", encoding="utf-8")


def test_unterbaum_mit_git_ueber_verweis_wird_an_der_komponente_abgelehnt(
    platz: LokalArbeitsplatz,
) -> None:
    _unterbaum_mit_git(platz)
    _git_verweis(platz, "d", "sub")
    with pytest.raises(PfadAusserhalb):
        platz.lesen("d/.git/config")


def test_verweis_auf_git_im_unterbaum_wird_am_aufgeloesten_pfad_abgelehnt(
    platz: LokalArbeitsplatz,
) -> None:
    _unterbaum_mit_git(platz)
    _git_verweis(platz, "e", "sub/.git")
    with pytest.raises(PfadAusserhalb):
        platz.lesen("e/config")


def test_finde_folgt_keinem_verweis_nach_git(platz: LokalArbeitsplatz) -> None:
    _git_verweis(platz, "x", ".git")
    _git_verweis(platz, "aussen", "../heim")  # liegt neben dem Arbeitsbaum, nicht darin
    (platz.arbeitsverzeichnis.parent / "heim" / "h.txt").write_text("h", encoding="utf-8")
    zugriff = messen._Zugriff(platz)
    assert zugriff.finde("x/*") == []
    assert zugriff.finde("x/config") == []
    assert zugriff.finde("aussen/*") == []
    assert zugriff.finde("a.txt") == ["a.txt"]


def _lesen_rc(baum: Path, pfad: str, suchpfad: str | None = None) -> int:
    """V1: Sandbox und SSH laufen mit demselben Skript (`$1` = Baum, `$2` = Pfad); `lesen` ist
    dessen schlichtester Zugriff. 9 heißt abgelehnt. Mit `suchpfad`: genau dieser PATH."""
    env = None if suchpfad is None else {"PATH": suchpfad}
    argv = ["/bin/sh", "-c", _SKRIPT_LESEN, "sh", str(baum), pfad]
    return subprocess.run(argv, env=env, check=False, stderr=subprocess.DEVNULL).returncode


def test_pfadskripte_von_sandbox_und_ssh_lehnen_verweis_nach_git_ab(tmp_path: Path) -> None:
    """Das Skript läuft im Ziel; hier mit `sh` gegen einen Baum."""
    baum = tmp_path / "arbeit"
    (baum / ".git").mkdir(parents=True)
    (baum / "a.git").mkdir()
    (baum / "a.git" / "y").write_text("y\n", encoding="utf-8")
    (baum / ".git" / "config").write_text("[x]\n", encoding="utf-8")
    (baum / ".github").mkdir()
    (baum / ".github" / "w.yml").write_text("a\n", encoding="utf-8")
    (baum / "x").symlink_to(baum / ".git")
    (baum / "k2").symlink_to(".git")  # Kette k1 -> k2 -> .git
    (baum / "k1").symlink_to("k2")
    (tmp_path / "aussen").mkdir()
    (baum / "r").symlink_to("../aussen")  # relatives Ziel aus dem Baum hinaus
    (baum / "d").symlink_to(".")  # d/x/config: Verweis mitten im Pfad
    faelle = [("x/config", 9), (".git", 9), (".github/w.yml", 0), ("a.git/y", 0)]
    faelle += [("k1/config", 9), ("r/h.txt", 9), ("d/x/config", 9)]
    for pfad, erwartet in faelle:
        assert _lesen_rc(baum, pfad) == erwartet, pfad


def _attrappe(ordner: Path, text: str) -> str:
    ordner.mkdir()
    (ordner / "realpath").write_text("#!/bin/sh\n" + text, encoding="utf-8")
    (ordner / "realpath").chmod(0o755)
    return str(ordner)


def test_pfadskripte_scheitern_geschlossen_wenn_realpath_versagt(tmp_path: Path) -> None:
    """A1548: fehlt `realpath`, endet es mit 1 (trotz Ausgabe) oder bleibt es stumm, so gilt 9."""
    baum = tmp_path / "arbeit"
    baum.mkdir()
    kaputt = _attrappe(tmp_path / "kaputt", "printf '%s\\n' \"$3\"; exit 1\n")
    stumm = _attrappe(tmp_path / "stumm", "exit 0\n")
    for suchpfad in ("/nonexistent", kaputt, stumm):
        assert _lesen_rc(baum, "a.txt", suchpfad) == 9, suchpfad


def test_pfadskripte_lehnen_steuerzeichen_ab_und_nehmen_ziele_im_baum_an(tmp_path: Path) -> None:
    """A1556: `$(...)` streicht abschließende Zeilenumbrüche; ein Verweis auf `<Baum>\\n` galt
    deshalb als `<Baum>`. Jetzt: Wächterzeichen, dazu 9 bei jedem Steuerzeichen im Ergebnis."""
    baum = tmp_path / "arbeit"
    (baum / "d" / ".github").mkdir(parents=True)
    (baum / "a.txt").write_text("a\n", encoding="utf-8")
    (baum / "d" / "a.txt").write_text("a\n", encoding="utf-8")
    (baum / "d" / ".github" / "w.yml").write_text("w\n", encoding="utf-8")
    for fremd in ("arbeit\n", "arbeit\r", "arbeit\nx"):  # Geschwister außerhalb des Baums
        (tmp_path / fremd).mkdir()
        (tmp_path / fremd / "h.txt").write_text("h\n", encoding="utf-8")
    for name in ("in\nne.txt", "in\rne.txt", "in\x7fne.txt"):  # Steuerzeichen im Baum
        (baum / name).write_text("i\n", encoding="utf-8")
    (baum / "vn").symlink_to("../arbeit\n")  # Verweis auf <Baum>\n
    (baum / "vr").symlink_to("../arbeit\r")  # Verweis auf <Baum>\r
    (baum / "vm").symlink_to("../arbeit\nx")  # Zeilenumbruch mitten im Zielnamen
    (baum / "vi").symlink_to("in\nne.txt")  # ... und im Baum
    (baum / "vc").symlink_to("in\rne.txt")
    (baum / "innen").symlink_to("a.txt")
    (baum / "a b").write_text("a\n", encoding="utf-8")
    faelle = [("vn", 9), ("vr", 9), ("vm", 9), ("vn/h.txt", 9), ("vi", 9), ("vc", 9)]
    faelle += [("in\nne.txt", 9), ("in\rne.txt", 9), ("in\x7fne.txt", 9), ("a\tb", 9)]
    faelle += [("innen", 0), ("d/a.txt", 0), ("d/.github/w.yml", 0), ("a.txt", 0), ("a b", 0)]
    for pfad, erwartet in faelle:
        assert _lesen_rc(baum, pfad) == erwartet, pfad


def _realpath_attrappe(ordner: Path, echt: str, scheitert_bei_a_txt: bool) -> str:
    """Ein `realpath`, das die richtige Antwort druckt, aber mit 1 endet: für den Aufruf mit
    Ziel `*/a.txt` (der zweite im SSH-Skript, der einzige im Sandbox-Skript) oder für alle
    anderen. Nur die `|| exit 9` des jeweiligen Aufrufs hält das Skript dann noch zu."""
    versagen = f'{echt} "$@"; exit 1\n'
    gut = f'exec {echt} "$@"\n'
    muster = f"*/a.txt) {versagen if scheitert_bei_a_txt else gut};; *) "
    muster += f"{gut if scheitert_bei_a_txt else versagen};; esac\n"
    return _attrappe(ordner, 'case "$3" in ' + muster)


def test_jedes_exit_9_nach_realpath_wird_einzeln_gebraucht(tmp_path: Path) -> None:
    """Review-Befund fb: Beide `|| exit 9` des SSH-Skripts (v und p) und das des Sandbox-Skripts
    sind einzeln getestet: Scheitert nur ein Aufruf, obwohl er die richtige Antwort druckt,
    muss das Skript mit 9 enden."""
    echt = shutil.which("realpath")
    assert echt is not None
    baum = tmp_path / "arbeit"
    baum.mkdir()
    (baum / "a.txt").write_text("a\n", encoding="utf-8")
    system = ":/usr/bin:/bin"  # V1 braucht auch wc und cat; die Attrappe steht davor
    gesund = _attrappe(tmp_path / "gesund", f'exec {echt} "$@"\n')  # Kontrolle: alles gut
    nur_p = _realpath_attrappe(tmp_path / "nur_p", echt, scheitert_bei_a_txt=True)
    nur_v = _realpath_attrappe(tmp_path / "nur_v", echt, scheitert_bei_a_txt=False)
    assert _lesen_rc(baum, "a.txt", gesund + system) == 0, "gesund"
    assert _lesen_rc(baum, "a.txt", nur_v + system) == 9, "nur der Aufruf für v scheitert"
    assert _lesen_rc(baum, "a.txt", nur_p + system) == 9, "nur der Aufruf für p scheitert"


def test_verweis_auf_gewoehnliche_datei_im_baum_bleibt_lesbar(platz: LokalArbeitsplatz) -> None:
    (platz.arbeitsverzeichnis / "d").mkdir()
    (platz.arbeitsverzeichnis / "d" / "kopie").symlink_to(platz.arbeitsverzeichnis / "a.txt")
    assert platz.lesen("d/kopie") == b"zwei\n"
    assert messen._Zugriff(platz).finde("d/*") == ["d/kopie"]


# --- Aufbau, Lesen, Schreiben, Löschen ---------------------------------------------------------


def test_aufbau_stellt_zweig_und_commit_her(platz: LokalArbeitsplatz, quelle: Quelle) -> None:
    assert platz.lesen("a.txt") == b"zwei\n"
    assert git_roh(platz.arbeitsverzeichnis, "rev-parse", "HEAD") == quelle.zweiter
    assert git_roh(platz.arbeitsverzeichnis, "branch", "--show-current") == "main"
    konfiguration = (platz.arbeitsverzeichnis / ".git" / "config").read_text(encoding="utf-8")
    assert "name = Schwabencode" in konfiguration


def test_erneuter_aufbau_setzt_auf_den_geforderten_commit_zurueck(
    platz: LokalArbeitsplatz, quelle: Quelle
) -> None:
    platz.schreiben("a.txt", b"geaendert\n")
    platz.aufbauen(quelle.buendel, "main", quelle.erster)
    assert platz.lesen("a.txt") == b"eins\n"


@pytest.mark.parametrize(
    ("zweig", "commit"),
    [("-x", "abcd1234"), ("main", "HEAD"), ("main", "--hard"), ("ma in", "abcd1234"), ("", "abcd")],
)
def test_aufbau_lehnt_ungueltige_namen_ab(zweig: str, commit: str, quelle: Quelle) -> None:
    arbeitsplatz = LokalArbeitsplatz(BEFEHLE, ERLAUBT)
    try:
        with pytest.raises(ArbeitsplatzFehler):
            arbeitsplatz.aufbauen(quelle.buendel, zweig, commit)
    finally:
        arbeitsplatz.abbauen()


def test_aufbau_aus_defektem_buendel_scheitert_mit_meldung() -> None:
    arbeitsplatz = LokalArbeitsplatz(BEFEHLE, ERLAUBT)
    try:
        with pytest.raises(ArbeitsplatzFehler, match="git fetch"):
            arbeitsplatz.aufbauen(b"kein buendel", "main", "abcd1234")
    finally:
        arbeitsplatz.abbauen()


def test_schreiben_lesen_loeschen(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("neu/tief/datei.bin", b"\x00\xff")
    assert platz.lesen("neu/tief/datei.bin") == b"\x00\xff"
    platz.loeschen("neu/tief/datei.bin")
    with pytest.raises(FileNotFoundError):
        platz.lesen("neu/tief/datei.bin")
    platz.loeschen("neu/tief/datei.bin")  # fehlende Datei ist kein Fehler


# --- Suchen ---------------------------------------------------------------------------------


def test_suchen_findet_zeilen_mit_nummer_und_pfad(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("sub/b.txt", b"x\nFund hier\ny\n")
    (treffer,) = platz.suchen("Fund", ".")
    assert (treffer.datei, treffer.zeile, treffer.text) == ("sub/b.txt", 2, "Fund hier")
    (treffer,) = platz.suchen("Fund", "sub")
    assert treffer.datei == "sub/b.txt"
    (treffer,) = platz.suchen("Fund", "sub/b.txt")
    assert treffer.datei == "sub/b.txt"


def test_suchen_ist_woertlich_und_beachtet_gross_und_klein(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("c.txt", b"aXb\na.b\nA.B\n")
    assert [t.text for t in platz.suchen("a.b", ".")] == ["a.b"]
    assert [t.text for t in platz.suchen("-e", ".")] == []


def test_suchen_ueberspringt_git_und_binaerdateien(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("bin.dat", b"\x00\x01zwei")
    assert [t.datei for t in platz.suchen("zwei", ".")] == ["a.txt"]


def test_suchen_liefert_hoechstens_50_treffer(platz: LokalArbeitsplatz) -> None:
    platz.schreiben("viel.txt", b"treffer\n" * 60)
    assert len(platz.suchen("treffer", ".")) == 50


def test_suchen_ohne_treffer_und_bei_fehler(platz: LokalArbeitsplatz) -> None:
    assert platz.suchen("gibtesnicht", ".") == []
    with pytest.raises(ArbeitsplatzFehler):
        platz.suchen("x", "fehlt")


# --- Befehle ---------------------------------------------------------------------------------


def test_befehl_laeuft_im_arbeitsverzeichnis(platz: LokalArbeitsplatz) -> None:
    ergebnis = platz.ausfuehren("wo", [], 30)
    assert ergebnis.exit_code == 0
    assert ergebnis.ausgabe.strip() == str(platz.arbeitsverzeichnis)


@pytest.mark.parametrize("name", ["unbekannt", "marke", "ohne_befehl", "touch marke.txt", ""])
def test_nicht_erlaubter_befehl_wird_nicht_ausgefuehrt(platz: LokalArbeitsplatz, name: str) -> None:
    with pytest.raises(BefehlNichtErlaubt):
        platz.ausfuehren(name, [], 30)
    assert not (platz.arbeitsverzeichnis / "marke.txt").exists()


@pytest.mark.parametrize(
    "arg",
    ["a b", "a'b", 'a"b', "a;b", "$(touch marke.txt)", "`touch marke.txt`", "a\nb", "a&&touch m"],
)
def test_argument_kommt_als_ein_argument_an(platz: LokalArbeitsplatz, arg: str) -> None:
    ergebnis = platz.ausfuehren("klammern", [arg, "zweites"], 30)
    assert ergebnis.ausgabe == f"<{arg}><zweites>"
    assert not (platz.arbeitsverzeichnis / "marke.txt").exists()
    assert not (platz.arbeitsverzeichnis / "m").exists()


def test_exit_code_und_fehlerausgabe(platz: LokalArbeitsplatz) -> None:
    ergebnis = platz.ausfuehren("fehler", [], 30)
    assert (ergebnis.exit_code, ergebnis.ausgabe, ergebnis.zeitlimit_erreicht) == (
        4,
        "kaputt\n",
        False,
    )


def test_ausgabe_ist_begrenzt(platz: LokalArbeitsplatz) -> None:
    ausgabe = platz.ausfuehren("viel", [], 30).ausgabe
    assert ausgabe.endswith("[Ausgabe nach 1 MB abgeschnitten]")
    assert len(ausgabe) < 1_048_576 + 100


def test_zeitlimit_beendet_den_prozess(platz: LokalArbeitsplatz) -> None:
    ergebnis = platz.ausfuehren("schlafen", [], 1)
    assert ergebnis.zeitlimit_erreicht is True
    assert ergebnis.dauer_ms < 10_000
    pid = int(platz.lesen("zeuge.pid").decode("utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_zeitlimit_muss_positiv_sein(platz: LokalArbeitsplatz) -> None:
    with pytest.raises(ValueError):
        platz.ausfuehren("wo", [], 0)


def test_umgebung_enthaelt_keine_fremden_schluessel(
    platz: LokalArbeitsplatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SC_GIT_SCHLUESSEL", "GEHEIMER-TESTWERT")
    monkeypatch.setenv("FREMDE_VARIABLE", "GEHEIMER-TESTWERT")
    ausgabe = platz.ausfuehren("umgebung", [], 30).ausgabe
    assert "GEHEIMER-TESTWERT" not in ausgabe
    assert f"HOME={platz.arbeitsverzeichnis.parent}/heim" in ausgabe
    assert "GIT_TERMINAL_PROMPT=0" in ausgabe


# --- git (07 Abschnitt 6) ----------------------------------------------------------------------

HEX = "0123abcd"
# (Aufruf, erlaubt): alle sieben festen Formen und was knapp daneben liegt
GIT_FAELLE: list[tuple[tuple[str, ...], bool]] = [
    (("status", "--porcelain"), True),
    (("add", "-A"), True),
    (("commit", "-m", "Nachricht mit Leerzeichen"), True),
    (("commit", "-m", "-x"), True),
    (("rev-parse", "HEAD"), True),
    (("reset", "--hard", HEX), True),
    (("clean", "-fd"), True),
    (("diff", "--stat", HEX), True),
    ((), False),
    (("status",), False),
    (("status", "--porcelain", "extra"), False),
    (("status", "--short"), False),
    (("add", "."), False),
    (("add", "-A", "x"), False),
    (("commit", "-m"), False),
    (("commit", "-a", "-m", "x"), False),
    (("commit", "-m", "a\x00b"), False),
    (("commit", "--amend"), False),
    (("rev-parse", "main"), False),
    (("reset", "--hard"), False),
    (("reset", "--hard", "HEAD"), False),
    (("reset", "--hard", "--output=x"), False),
    (("reset", "--soft", HEX), False),
    (("clean", "-fdx"), False),
    (("clean", "-fd", "x"), False),
    (("diff", "--stat", "--output=x"), False),
    (("diff", HEX), False),
    (("push", "origin", "main"), False),
    (("config", "alias.x", "!touch marke.txt"), False),
    (("-c", "core.pager=x", "status", "--porcelain"), False),
    (("checkout", "main"), False),
]


ZEILE_JE_BEFEHL = {
    "status": 1,
    "add": 2,
    "commit": 3,
    "rev-parse": 4,
    "reset": 5,
    "clean": 5,
    "diff": 6,
}


def _git_zeile(_name: str, argumente: Sequence[object]) -> int:
    aufruf = argumente[0]
    assert isinstance(aufruf, tuple)
    return ZEILE_JE_BEFEHL[aufruf[0]]


_TABELLENFAELLE = [f for f in GIT_FAELLE if f[0] and f[0][0] in ZEILE_JE_BEFEHL]
_ANDERE_FAELLE = [f for f in GIT_FAELLE if f not in _TABELLENFAELLE]


@pytest.mark.parametrize(
    ("aufruf", "erlaubt"),
    zuordnen(
        "07-arbeitsplatz.md",
        "## 6. Feste git-Aufrufe",
        [(" ".join(a) + f" {e}", (a, e)) for a, e in _TABELLENFAELLE],
        _git_zeile,
    ),
)
def test_feste_git_aufrufe(aufruf: tuple[str, ...], erlaubt: bool) -> None:
    if erlaubt:
        git_aufruf_pruefen(aufruf)
    else:
        with pytest.raises(BefehlNichtErlaubt):
            git_aufruf_pruefen(aufruf)


@pytest.mark.parametrize(
    "aufruf", [a for a, erlaubt in _ANDERE_FAELLE if not erlaubt], ids=lambda a: " ".join(a)
)
def test_andere_git_aufrufe_sind_nicht_erlaubt(aufruf: tuple[str, ...]) -> None:
    with pytest.raises(BefehlNichtErlaubt):
        git_aufruf_pruefen(aufruf)


def test_nicht_erlaubter_git_aufruf_wird_nicht_ausgefuehrt(platz: LokalArbeitsplatz) -> None:
    with pytest.raises(BefehlNichtErlaubt):
        platz.git("config", "alias.x", "!touch marke.txt")
    with pytest.raises(BefehlNichtErlaubt):
        platz.git("commit", "-a", "-m", "x")
    assert not (platz.arbeitsverzeichnis / "marke.txt").exists()


def test_git_ablauf_aus_abschnitt_6(platz: LokalArbeitsplatz, quelle: Quelle) -> None:
    assert platz.git("status", "--porcelain").ausgabe == ""
    platz.schreiben("neu.txt", b"inhalt\n")
    assert platz.git("status", "--porcelain").ausgabe == "?? neu.txt\n"
    assert platz.git("add", "-A").exit_code == 0
    assert platz.git("commit", "-m", "Programm: neu").exit_code == 0
    kopf = platz.git("rev-parse", "HEAD").ausgabe.strip()
    assert re.fullmatch(r"[0-9a-f]{40}", kopf) and kopf != quelle.zweiter
    assert "neu.txt" in platz.git("diff", "--stat", quelle.zweiter).ausgabe
    # Zurücksetzen nach gescheitertem Lauf: Stand und unversionierte Dateien verschwinden.
    platz.schreiben("muell.txt", b"x")
    assert platz.git("reset", "--hard", quelle.zweiter).exit_code == 0
    assert platz.git("clean", "-fd").exit_code == 0
    assert platz.git("status", "--porcelain").ausgabe == ""
    assert platz.git("rev-parse", "HEAD").ausgabe.strip() == quelle.zweiter


# --- Bündel ----------------------------------------------------------------------------------


def test_buendel_rundweg_aufbauen_aendern_zurueckholen(
    platz: LokalArbeitsplatz, quelle: Quelle
) -> None:
    platz.schreiben("neu.txt", b"vom Arbeitsplatz\n")
    platz.git("add", "-A")
    platz.git("commit", "-m", "Programm: neu")
    daten = platz.buendel_holen("main", quelle.zweiter)
    datei = quelle.ordner.parent / "zurueck.bundle"
    datei.write_bytes(daten)
    git_roh(quelle.ordner, "fetch", "-q", str(datei), "main:ergebnis")
    assert git_roh(quelle.ordner, "show", "ergebnis:neu.txt") == "vom Arbeitsplatz"


def test_buendel_ohne_neue_commits_scheitert(platz: LokalArbeitsplatz, quelle: Quelle) -> None:
    with pytest.raises(ArbeitsplatzFehler, match="Bündel"):
        platz.buendel_holen("main", quelle.zweiter)


@pytest.mark.parametrize(("zweig", "basis"), [("-x", "main"), ("main", "--all"), ("main", "")])
def test_buendel_lehnt_ungueltige_namen_ab(
    platz: LokalArbeitsplatz, zweig: str, basis: str
) -> None:
    with pytest.raises(ArbeitsplatzFehler):
        platz.buendel_holen(zweig, basis)


def test_abbauen_entfernt_alles_und_ist_wiederholbar(quelle: Quelle) -> None:
    platz = LokalArbeitsplatz(BEFEHLE, ERLAUBT)
    platz.aufbauen(quelle.buendel, "main", quelle.zweiter)
    wurzel = platz.arbeitsverzeichnis.parent
    platz.abbauen()
    assert not wurzel.exists()
    platz.abbauen()


# --- F3-B2: V1 lokal, Prüfung und Zugriff am selben aufgelösten Pfad (A1639, A1662, A1663) ---


def _abbild(wurzel: Path) -> list[tuple[str, str]]:
    """Alles unter `wurzel` mit sha256, bei Verweisen das Ziel; kein Verweis wird verfolgt."""
    liste = []
    for ordner, namen, dateien in os.walk(wurzel):
        for name in namen + dateien:
            pfad = Path(ordner, name)
            if pfad.is_symlink():
                inhalt = os.readlink(pfad).encode()
            else:
                inhalt = b"Ordner" if pfad.is_dir() else pfad.read_bytes()
            liste.append((str(pfad), hashlib.sha256(inhalt).hexdigest()))
    return sorted(liste)


@pytest.fixture
def v1platz(platz: LokalArbeitsplatz) -> LokalArbeitsplatz:
    baum = platz.arbeitsverzeichnis
    (baum.parent / "aussen").mkdir()
    (baum.parent / "aussen" / "ziel.txt").write_text("geheim\n", encoding="utf-8")
    (baum / "innen.txt").write_text("geheim\n", encoding="utf-8")
    (baum / "d\x1fx").mkdir()  # Ordner mit Steuerzeichen im Namen, nur über `sz` erreichbar
    (baum / "d\x1fx" / "f.txt").write_text("geheim\n", encoding="utf-8")
    verweise = {
        "x": "../aussen",
        "g": ".git",
        "k2": ".git",
        "k1": "k2",
        "s1": "s2",
        "s2": "s1",
        "v": "innen.txt",
        "schleife": "schleife",
        "l": "schleife/..",
        "sz": "d\x1fx",
    }
    for name, ziel in verweise.items():
        (baum / name).symlink_to(ziel)
    return platz


V1_BEFEHLE: dict[str, Callable[[LokalArbeitsplatz, str], object]] = {
    "lesen": lambda p, pfad: p.lesen(pfad),
    "schreiben": lambda p, pfad: p.schreiben(pfad, b"neu\n"),
    "loeschen": lambda p, pfad: p.loeschen(pfad),
    "suchen": lambda p, pfad: p.suchen("geheim", pfad),
}
V1_AUSBRUECHE = [
    "x",
    "x/ziel.txt",
    "../aussen/ziel.txt",
    ".git/config",
    ".GIT/config",
    "g/config",
    "k1/config",
    "a/../../aussen/ziel.txt",
    "l" * 4096,  # ein Name über 255 Byte
    "/".join(["k" * 200] * 21),  # 4220 Byte: ab 4096 Byte scheitert die Auflösung (ENAMETOOLONG)
    "s1",  # Schleife als letzter Bestandteil (S2)
    "s1/datei",  # Schleife in einem Elternbestandteil (E13)
    "schleife/x",
    "l/a.txt",  # `l -> schleife/..`: vor B2 las `lesen` hier a.txt
    "a\nb",
    "a\x1fb/c.txt",
    "d/\x7f/f.txt",
    "sz/f.txt",  # Verweis auf einen Ordner mit Steuerzeichen im aufgelösten Pfad
]


@pytest.mark.parametrize("befehl", V1_BEFEHLE)
@pytest.mark.parametrize("pfad", V1_AUSBRUECHE)
def test_ausbruch_und_schleife_lokal_sind_pfad_ausserhalb_ohne_zugriff(
    v1platz: LokalArbeitsplatz, monkeypatch: pytest.MonkeyPatch, befehl: str, pfad: str
) -> None:
    wurzel = v1platz.arbeitsverzeichnis.parent
    vorher = _abbild(wurzel)
    assert any(p.endswith("aussen/ziel.txt") for p, _ in vorher)  # Positivkontrolle

    def verboten(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Zugriff trotz abgelehntem Pfad")

    with monkeypatch.context() as m:
        for ziel, name in (
            (Path, "read_bytes"),
            (Path, "write_bytes"),
            (Path, "mkdir"),
            (os, "unlink"),
            (arbeitsplatz_modul, "prozess_ausfuehren"),
        ):
            m.setattr(ziel, name, verboten)
        with pytest.raises(PfadAusserhalb):
            V1_BEFEHLE[befehl](v1platz, pfad)
    assert _abbild(wurzel) == vorher


@pytest.mark.parametrize("zeichen", ["\n", "\r", "\t", "\x1f", "\x7f"])
def test_steuerzeichen_lokal_abgelehnt_dasselbe_ohne_zeichen_geht(
    v1platz: LokalArbeitsplatz, zeichen: str
) -> None:
    for befehl in V1_BEFEHLE.values():
        with pytest.raises(PfadAusserhalb):
            befehl(v1platz, f"a{zeichen}b/c.txt")
    v1platz.schreiben("ab/c.txt", b"x")
    assert v1platz.lesen("ab/c.txt") == b"x"


def test_loeschen_entfernt_den_verweis_nicht_das_ziel(v1platz: LokalArbeitsplatz) -> None:
    baum = v1platz.arbeitsverzeichnis
    (baum / ".GIT").symlink_to("innen.txt")
    v1platz.loeschen("v")
    assert not (baum / "v").is_symlink()
    assert (baum / "innen.txt").read_bytes() == b"geheim\n"
    v1platz.loeschen("gibt-es-nicht")  # wie zuvor: kein Fehler
    with pytest.raises(PfadAusserhalb):  # Blatt `.GIT` (O01-Gegenstück zu G01/G02)
        v1platz.loeschen(".GIT")
    assert (baum / ".GIT").is_symlink()


def test_zugriffe_im_baum_bleiben_nutzbar(v1platz: LokalArbeitsplatz) -> None:
    assert v1platz.lesen("v") == b"geheim\n"
    v1platz.schreiben("neu/tief/f.txt", b"1")  # nicht vorhandenes Ziel wird angelegt (O04)
    assert v1platz.lesen("neu/tief/f.txt") == b"1"
    assert {t.datei for t in v1platz.suchen("geheim", ".")} == {"innen.txt", "d\x1fx/f.txt"}
    assert [t.datei for t in v1platz.suchen("geheim", "v")] == ["innen.txt"]  # p, nicht der Rohpfad


@pytest.mark.parametrize("pfad", ["v/", "v/."])
def test_loeschen_mit_schraegstrich_am_ende_trifft_nicht_das_ziel(
    v1platz: LokalArbeitsplatz, pfad: str
) -> None:
    baum = v1platz.arbeitsverzeichnis
    with pytest.raises(PfadAusserhalb):
        v1platz.loeschen(pfad)
    assert (baum / "v").is_symlink()
    assert (baum / "innen.txt").read_bytes() == b"geheim\n"


def test_suchen_ueberspringt_git_in_jeder_schreibweise_und_liest_nicht_stdin(
    v1platz: LokalArbeitsplatz,
) -> None:
    baum = v1platz.arbeitsverzeichnis
    (baum / "gross" / ".GIT").mkdir(parents=True)
    (baum / "gross" / ".GIT" / "h.txt").write_bytes(b"geheim\n")
    (baum / "gross" / "ok.txt").write_bytes(b"geheim\n")
    (baum / "sub").mkdir()
    (baum / "sub" / ".Git").write_bytes(b"geheim\n")
    assert [t.datei for t in v1platz.suchen("geheim", "gross")] == ["gross/ok.txt"]
    assert v1platz.suchen("geheim", "sub") == []
    (baum / "-").write_bytes(b"geheim\n")
    (baum / "zs").symlink_to("-")
    assert [t.datei for t in v1platz.suchen("geheim", "zs")] == ["-"]  # Datei `-`, nicht stdin


def test_start_ohne_allow_missing_wird_verweigert(monkeypatch: pytest.MonkeyPatch) -> None:
    LokalArbeitsplatz(BEFEHLE, ERLAUBT).abbauen()  # Positivkontrolle: mit dem Attribut startet er
    monkeypatch.delattr(os.path, "ALLOW_MISSING")
    with pytest.raises(ArbeitsplatzFehler, match="ALLOW_MISSING"):
        LokalArbeitsplatz(BEFEHLE, ERLAUBT)
