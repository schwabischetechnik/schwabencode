"""Tabelle 07 Abschnitt 5: `SshArbeitsplatz` (Arbeitsort `dev_ssh`) und das Entfernen des
Verzeichnisses je Aufgabe.

Die Befehlsformen prüft ein Ersatz des fernen Rechners (`tests/hilfen/fernrechner.py`). Das
Verhalten prüft die Vertragsreihe (lokal über einen ssh-Ersatz, in `tests/e2e/` gegen `sshziel`).
"""

from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import (
    _SKRIPT_LESEN,
    _SKRIPT_LOESCHEN,
    _SKRIPT_SCHREIBEN,
    _SKRIPT_SUCHEN_SSH,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    PfadAusserhalb,
    SshArbeitsplatz,
    arbeitsverzeichnis_entfernen,
    erlaubte_befehle,
)
from schwabencode_kern.pruefungen.typen import Treffer
from tests.hilfen.fernrechner import Aufruf, Fernrechner, fernrechner, sitzung_ohne_verbindung

V = "/srv/dev/sc-7"
BEFEHLE = {"test": "pytest -q", "lint": "ruff check", "einrichten": "pip install -e ."}

# Jede Schreibweise von `.git` (A1594), als Glob in einfachen Anführungszeichen.
GIT_AUS = "--exclude-dir='[.][gG][iI][tT]'"
GIT_AUS_DATEI = "--exclude='[.][gG][iI][tT]'"


@pytest.fixture
def fern(monkeypatch: pytest.MonkeyPatch) -> Fernrechner:
    return fernrechner(monkeypatch)


@pytest.fixture
def platz(fern: Fernrechner, tmp_path: Path) -> SshArbeitsplatz:
    return SshArbeitsplatz(
        sitzung_ohne_verbindung(tmp_path), "/srv/dev/", 7, BEFEHLE, {"test", "lint"}
    )


def test_verzeichnis_je_aufgabe(platz: SshArbeitsplatz) -> None:
    assert platz.verzeichnis == V


@pytest.mark.parametrize(
    "basis", ["relativ", "", "/", "/a/../b", "/a/./b", "/a b", "/a\x00", "/a//b"]
)
def test_basis_muss_ein_sauberer_absoluter_pfad_sein(tmp_path: Path, basis: str) -> None:
    with pytest.raises(ValueError):
        SshArbeitsplatz(sitzung_ohne_verbindung(tmp_path), basis, 7, BEFEHLE, set())


@pytest.mark.parametrize("aufgabe_id", [0, -1])
def test_aufgabe_id_ist_positiv(tmp_path: Path, aufgabe_id: int) -> None:
    with pytest.raises(ValueError):
        SshArbeitsplatz(sitzung_ohne_verbindung(tmp_path), "/srv", aufgabe_id, BEFEHLE, set())


# --- Erlaubte Befehle (02 Umgebung.erlaubte_befehle) -------------------------------------------


def test_leere_liste_heisst_alle_befehle() -> None:
    assert erlaubte_befehle(BEFEHLE, []) == frozenset(BEFEHLE)


def test_gefuellte_liste_schraenkt_ein() -> None:
    assert erlaubte_befehle(BEFEHLE, ["test", "lint", "fehlt"]) == frozenset({"test", "lint"})


# --- aufbauen ----------------------------------------------------------------------------------


EIGEN = ["git", "-C", V, "rev-parse", "--git-dir"]


def _verzeichnis(antwort_eigen: tuple[int, bytes]) -> object:
    def antwort(aufruf: Aufruf) -> tuple[int, bytes]:
        if aufruf.argv == EIGEN:
            return antwort_eigen
        return 0, b""

    return antwort


@pytest.mark.parametrize(
    "eigen",
    [
        (128, b"fatal: cannot change to '/srv/dev/sc-7'"),  # fehlt
        (128, b"fatal: not a git repository"),  # Rest ohne Repository
        (0, b"/srv/.git\n"),  # Rest in einem umgebenden Repository
    ],
)
def test_aufbauen_neu(fern: Fernrechner, platz: SshArbeitsplatz, eigen: tuple[int, bytes]) -> None:
    fern.antwort = _verzeichnis(eigen)  # type: ignore[assignment]
    platz.aufbauen(b"BUENDEL", "sc/aufgabe-7", "abc1234")
    b = f"{V}.bundle"
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [
        (EIGEN, None),
        (["rm", "-rf", "--", V], None),
        (["mkdir", "-p", "--", "/srv/dev"], None),
        (["sh", "-c", 'cat > "$1"', "sh", b], None),
        (["git", "clone", "-q", "-b", "sc/aufgabe-7", b, V], None),
        (["rm", "-f", "--", b], None),
        (["git", "reset", "-q", "--hard", "abc1234"], V),
        (["git", "config", "user.name", "Schwabencode"], V),
        (["git", "config", "user.email", "schwabencode@localhost"], V),
    ]
    assert fern.aufrufe[3].eingabe == b"BUENDEL"


def test_aufbauen_bestehend(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    fern.antwort = _verzeichnis((0, b".git\n"))  # type: ignore[assignment]
    platz.aufbauen(b"BUENDEL", "sc/aufgabe-7", "abc1234")
    b = f"{V}.bundle"
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [
        (EIGEN, None),
        (["sh", "-c", 'cat > "$1"', "sh", b], None),
        (["git", "fetch", "-q", b, "sc/aufgabe-7"], V),
        (["git", "checkout", "-q", "-f", "-B", "sc/aufgabe-7", "FETCH_HEAD"], V),
        (["git", "reset", "-q", "--hard", "abc1234"], V),
        (["git", "clean", "-q", "-fd"], V),
        (["rm", "-f", "--", b], None),
        (["git", "config", "user.name", "Schwabencode"], V),
        (["git", "config", "user.email", "schwabencode@localhost"], V),
    ]


def test_aufbauen_loescht_das_buendel_auch_beim_scheitern(
    fern: Fernrechner, platz: SshArbeitsplatz
) -> None:
    def antwort(aufruf: Aufruf) -> tuple[int, bytes]:
        if aufruf.argv == EIGEN:
            return 128, b"fatal: not a git repository"
        if aufruf.argv[:2] == ["git", "clone"]:
            return 128, b"fatal: Zweig fehlt"
        return 0, b""

    fern.antwort = antwort
    with pytest.raises(ArbeitsplatzFehler, match="Zweig fehlt"):
        platz.aufbauen(b"B", "sc/a", "abc1234")
    assert fern.argvs()[-1] == ["rm", "-f", "--", f"{V}.bundle"]


@pytest.mark.parametrize(("zweig", "commit"), [("-x", "abc1234"), ("sc/a", "HEAD")])
def test_aufbauen_lehnt_ungueltiges_ab(
    fern: Fernrechner, platz: SshArbeitsplatz, zweig: str, commit: str
) -> None:
    with pytest.raises(ArbeitsplatzFehler):
        platz.aufbauen(b"B", zweig, commit)
    assert fern.aufrufe == []


# --- lesen, schreiben, loeschen, suchen --------------------------------------------------------


def skriptaufruf(skript: str, pfad: str, *rest: str) -> tuple[list[str], str | None]:
    """V1: Prüfung und Zugriff in EINEM `sh -c` (`$1` = Baum, `$2` = Pfad, `$3` = Muster)."""
    return ["sh", "-c", skript, "sh", V, pfad, *rest], None


def test_lesen(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"\x00roh")
    assert platz.lesen("a.txt") == b"\x00roh"
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [skriptaufruf(_SKRIPT_LESEN, "a.txt")]


def test_schreiben(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    platz.schreiben("x/y.txt", b"Inhalt")
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [
        skriptaufruf(_SKRIPT_SCHREIBEN, "x/y.txt")
    ]
    assert fern.aufrufe[0].eingabe == b"Inhalt"


def test_loeschen(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    platz.loeschen("x.txt")
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [
        skriptaufruf(_SKRIPT_LOESCHEN, "x.txt")
    ]


def test_suchen(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"src/a.py:3:wert = 1\n")
    assert platz.suchen("wert", "src") == [Treffer("src/a.py", 3, "wert = 1", "")]
    assert [(a.argv, a.verzeichnis) for a in fern.aufrufe] == [
        skriptaufruf(_SKRIPT_SUCHEN_SSH, "src", "wert")
    ]
    # Die früheren grep-Optionen im argv stehen jetzt im Skript; das Muster kommt als `$3`.
    for teil in ("LC_ALL=C", "grep -rnIFH", GIT_AUS, GIT_AUS_DATEI, '-e "$3"'):
        assert teil in _SKRIPT_SUCHEN_SSH, teil


@pytest.mark.parametrize("methode", ["lesen", "schreiben", "loeschen", "suchen"])
def test_exit_9_ist_pfad_ausserhalb(
    fern: Fernrechner, platz: SshArbeitsplatz, methode: str
) -> None:
    fern.antwort = lambda a: (9, b"")
    aufrufe = {
        "lesen": lambda: platz.lesen("v/x"),
        "schreiben": lambda: platz.schreiben("v/x", b""),
        "loeschen": lambda: platz.loeschen("v/x"),
        "suchen": lambda: platz.suchen("x", "v"),
    }
    with pytest.raises(PfadAusserhalb):
        aufrufe[methode]()
    assert len(fern.aufrufe) == 1


@pytest.mark.parametrize("pfad", ["a\nb", "a\rb", "a\tb", "a\x1fb", "a\x7fb", "a\x00b"])
@pytest.mark.parametrize("methode", ["lesen", "schreiben", "loeschen", "suchen"])
def test_steuerzeichen_im_pfad_wird_vor_jedem_aufruf_abgelehnt(
    fern: Fernrechner, platz: SshArbeitsplatz, methode: str, pfad: str
) -> None:
    """A1556: Der Pfad mit Steuerzeichen erreicht den Fernrechner gar nicht erst."""
    aufrufe = {
        "lesen": lambda: platz.lesen(pfad),
        "schreiben": lambda: platz.schreiben(pfad, b""),
        "loeschen": lambda: platz.loeschen(pfad),
        "suchen": lambda: platz.suchen("x", pfad),
    }
    with pytest.raises(PfadAusserhalb):
        aufrufe[methode]()
    assert fern.aufrufe == []


# --- ausfuehren, git, buendel_holen, abbauen ---------------------------------------------------


def test_ausfuehren(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    platz.ausfuehren("test", ["a b", "; rm -rf /"], 60)
    aufruf = fern.aufrufe[0]
    assert aufruf.argv == ["sh", "-c", "pytest -q 'a b' '; rm -rf /'"]
    assert aufruf.verzeichnis == V
    assert aufruf.zeitlimit_s == 60


@pytest.mark.parametrize("befehl", ["einrichten", "deploy", "pytest -q"])
def test_ausfuehren_nur_erlaubte_befehle(
    fern: Fernrechner, platz: SshArbeitsplatz, befehl: str
) -> None:
    """`einrichten` steht in der Befehlsliste, aber nicht in der Liste der Umgebung."""
    with pytest.raises(BefehlNichtErlaubt):
        platz.ausfuehren(befehl, [], 10)
    assert fern.aufrufe == []


def test_git(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    platz.git("status", "--porcelain")
    assert fern.aufrufe[0].argv == ["git", "status", "--porcelain"]
    assert fern.aufrufe[0].verzeichnis == V
    with pytest.raises(BefehlNichtErlaubt):
        platz.git("push", "origin")
    assert len(fern.aufrufe) == 1


def test_buendel_holen(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    fern.antwort = lambda a: (0, b"BUENDEL")
    assert platz.buendel_holen("sc/a", "abc1234") == b"BUENDEL"
    assert fern.aufrufe[0].argv == ["git", "bundle", "create", "-", "abc1234..sc/a"]
    assert fern.aufrufe[0].verzeichnis == V


def test_abbauen_tut_nichts(fern: Fernrechner, platz: SshArbeitsplatz) -> None:
    platz.abbauen()
    assert fern.aufrufe == []


# --- arbeitsverzeichnis_entfernen --------------------------------------------------------------


def test_entfernen_genau_dieser_form(fern: Fernrechner, tmp_path: Path) -> None:
    arbeitsverzeichnis_entfernen(sitzung_ohne_verbindung(tmp_path), "/srv/dev/", 7)
    assert fern.argvs() == [["rm", "-rf", "--", "/srv/dev/sc-7"]]


@pytest.mark.parametrize(
    ("basis", "aufgabe_id"),
    [("/", 7), ("relativ", 7), ("/srv/../etc", 7), ("/srv", 0), ("/s rv", 7)],
)
def test_entfernen_verweigert_jede_andere_form(
    fern: Fernrechner, tmp_path: Path, basis: str, aufgabe_id: int
) -> None:
    with pytest.raises(ValueError):
        arbeitsverzeichnis_entfernen(sitzung_ohne_verbindung(tmp_path), basis, aufgabe_id)
    assert fern.aufrufe == []


def test_entfernen_scheitert_laut(fern: Fernrechner, tmp_path: Path) -> None:
    fern.antwort = lambda a: (1, b"Permission denied")
    with pytest.raises(ArbeitsplatzFehler, match="Permission denied"):
        arbeitsverzeichnis_entfernen(sitzung_ohne_verbindung(tmp_path), "/srv", 7)
