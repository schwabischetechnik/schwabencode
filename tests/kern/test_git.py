"""Tabelle 07 Abschnitt 2 (git im Worker) gegen echtes git und einen lokalen Ursprung.

Der Ursprung ist ein nacktes Repository unter `<tmp>/forgejo/besitzer/repo.git`; `basis_url`
zeigt als `file://` darauf. So läuft jede Funktion ohne Netz durch denselben Code wie in der
Praxis. Die Netzdetails (mTLS, Proxy, Askpass, Ablehnung, Zeitlimit) prüft ein Prozess-Ersatz
namens `git`, der seine Aufrufe aufzeichnet.
"""

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import git as git_modul
from schwabencode_kern.arbeitsplatz import GIT_WARTUNG_IM_VORDERGRUND, REF_MUSTER
from schwabencode_kern.arbeitsschleife import commit_nachricht
from schwabencode_kern.git import (
    LAUF_MARKE,
    Commit,
    DatierterCommit,
    GitAblehnung,
    GitFehler,
    GitTlsFehler,
    GitZugang,
    Spiegelzugang,
    commit_aufloesen,
    commit_betreffe,
    datei_lesen,
    dateien_je_commit,
    dateien_unter,
    dateiliste,
    diff,
    fern_pruefen,
    geaenderte_dateien,
    hochladen,
    ist_vorfahre,
    letzte_commits,
    letzte_commits_datiert,
    spiegel_aktualisieren,
    stand_buendel,
    suchen,
    suchen_begriff,
    zweig_abholen,
    zweig_anlegen,
    zweig_setzen,
)
from tests.kern.pruefungen.test_kuerzen_geschwaerzt import ADRESSE, PASSWORT

SCHLUESSEL = "PRIVATER-TESTSCHLUESSEL-0002"


def roh(ordner: Path, *argumente: str) -> str:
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
class Welt:
    ordner: Path
    zugang: GitZugang

    @property
    def fern(self) -> Path:
        return self.ordner / "forgejo" / "besitzer" / "repo.git"

    @property
    def arbeit(self) -> Path:
        return self.ordner / "arbeit"

    def commit(self, pfad: str, inhalt: str, zweig: str = "main", nachricht: str = "c") -> str:
        if roh(self.arbeit, "branch", "--show-current") != zweig:
            roh(self.arbeit, "checkout", "-q", zweig)
        datei = self.arbeit / pfad
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text(inhalt, encoding="utf-8")
        roh(self.arbeit, "add", "-A")
        roh(self.arbeit, "commit", "-q", "-m", nachricht)
        roh(self.arbeit, "push", "-q", "--force", "origin", zweig)
        return roh(self.arbeit, "rev-parse", "HEAD")

    def neuer_zweig(self, name: str, von: str) -> None:
        roh(self.arbeit, "checkout", "-q", "-b", name, von)

    def spiegel_ref(self, ref: str) -> str:
        return roh(self.zugang.spiegel, "rev-parse", ref)


def zugang_fuer(ordner: Path, **aenderung: object) -> GitZugang:
    werte: dict[str, object] = {
        "datenverzeichnis": ordner / "daten",
        "projekt_id": "p1",
        "basis_url": f"file://{ordner}/forgejo",
        "besitzer": "besitzer",
        "repo": "repo",
        "bot_name": "bot",
        "schluessel": SCHLUESSEL,
        "hauptzweig": "main",
    }
    werte.update(aenderung)
    werte.setdefault("test_erlaubt_file", True)
    return GitZugang(**werte)  # type: ignore[arg-type]


def nackter_ursprung(fern: Path) -> None:
    """Nacktes Repository als Ersatz für Forgejo. Die Wartung nach einem push läuft hier im
    Vordergrund (A297). Sie steht in der Repo-Konfiguration, weil git den `receive-pack` eines
    `file://`-Ursprungs ohne `GIT_CONFIG_*` startet (`local_repo_env`)."""
    roh(fern, "init", "-q", "--bare", "-b", "main")
    roh(fern, "config", "maintenance.autoDetach", "false")
    roh(fern, "config", "gc.autoDetach", "false")


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    ordner = tmp_path
    fern = ordner / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(ordner, "clone", "-q", str(fern), "arbeit")
    roh(ordner / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(ordner, zugang_fuer(ordner))


@pytest.fixture
def stand(welt: Welt) -> Welt:
    """Ein Ursprung mit einem Commit auf `main` und aktuellem Spiegel."""
    welt.commit("a.txt", "eins\n")
    spiegel_aktualisieren(welt.zugang)
    return welt


# --- GitZugang ------------------------------------------------------------------------------

BASIS = "https://forgejo.example.org"
# (Feld, Wert, gültig)
ZUGANGSFAELLE: list[tuple[str, object, bool]] = [
    ("basis_url", BASIS, True),
    ("basis_url", BASIS + "/", True),
    ("basis_url", "file:///tmp/x", True),  # nur mit test_erlaubt_file, siehe zugang_fuer
    ("basis_url", "http://forgejo.example.org", False),
    ("basis_url", "https://konto:geheim@forgejo.example.org", False),
    ("basis_url", "ssh://forgejo.example.org", False),
    ("basis_url", "forgejo.example.org", False),
    ("projekt_id", "p-1.a_b", True),
    ("projekt_id", "../x", False),
    ("projekt_id", "a/b", False),
    ("projekt_id", "", False),
    ("besitzer", "beispiel-org", True),
    ("besitzer", "-x", False),
    ("repo", "mein.repo", True),
    ("repo", "a b", False),
    ("hauptzweig", "release/1.0", True),
    ("hauptzweig", "-x", False),
    ("bot_name", "", False),
    ("schluessel", "", False),
    ("mtls_zertifikat", "PEM", False),  # Zertifikat ohne Schlüssel
    ("mtls_schluessel", "PEM", False),  # Schlüssel ohne Zertifikat
    ("proxy_url", "http://proxy.example.org:3128", True),
    ("proxy_url", "http://konto:pw@proxy.example.org:3128", False),  # stünde im argv
]


@pytest.mark.parametrize(("feld", "wert", "gueltig"), ZUGANGSFAELLE)
def test_zugang_pruefung(tmp_path: Path, feld: str, wert: object, gueltig: bool) -> None:
    if gueltig:
        zugang_fuer(tmp_path, **{feld: wert})
    else:
        with pytest.raises(ValueError):
            zugang_fuer(tmp_path, **{feld: wert})


def test_zugang_adressen_und_darstellung(tmp_path: Path) -> None:
    zugang = zugang_fuer(
        tmp_path, basis_url=BASIS + "/", mtls_zertifikat="ZERT", mtls_schluessel="MTLSKEY"
    )
    assert zugang.fern_url == f"{BASIS}/besitzer/repo.git"
    assert zugang.spiegel == tmp_path / "daten" / "spiegel" / "p1.git"
    darstellung = repr(zugang)
    assert SCHLUESSEL not in darstellung and "MTLSKEY" not in darstellung


# --- spiegel_aktualisieren -------------------------------------------------------------------


def test_spiegel_wird_angelegt_und_spaeter_aktualisiert(welt: Welt) -> None:
    erster = welt.commit("a.txt", "eins\n")
    spiegel_aktualisieren(welt.zugang)
    assert welt.spiegel_ref("refs/remotes/origin/main") == erster
    zweiter = welt.commit("a.txt", "zwei\n")
    spiegel_aktualisieren(welt.zugang)
    assert welt.spiegel_ref("refs/remotes/origin/main") == zweiter


def test_spiegel_traegt_keinen_schluessel(stand: Welt) -> None:
    konfiguration = (stand.zugang.spiegel / "config").read_text(encoding="utf-8")
    assert f"url = file://{stand.ordner}/forgejo/besitzer/repo.git" in konfiguration
    gefunden = [
        p
        for p in stand.zugang.datenverzeichnis.rglob("*")
        if p.is_file() and SCHLUESSEL.encode() in p.read_bytes()
    ]
    assert gefunden == []
    # Netzaufrufe hinterlassen nichts im Verzeichnis für Laufdateien.
    assert list((stand.zugang.datenverzeichnis / "tmp").iterdir()) == []


def test_adresse_wird_bei_jedem_abruf_nachgezogen(stand: Welt, tmp_path: Path) -> None:
    anders = zugang_fuer(tmp_path, basis_url=f"file://{tmp_path}/forgejo/")
    spiegel_aktualisieren(anders)
    konfiguration = (anders.spiegel / "config").read_text(encoding="utf-8")
    assert konfiguration.count("url = ") == 1


def test_arbeitszweige_bleiben_unberuehrt_und_geloeschte_ursprungszweige_verschwinden(
    stand: Welt,
) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    stand.neuer_zweig("fremd", c1)
    stand.commit("f.txt", "x", zweig="fremd")
    spiegel_aktualisieren(stand.zugang)
    assert stand.spiegel_ref("refs/remotes/origin/fremd")
    zweig_anlegen(stand.zugang, "aufgabe-1", c1)  # in Forgejo nicht vorhanden
    roh(stand.arbeit, "push", "-q", "origin", "--delete", "fremd")
    spiegel_aktualisieren(stand.zugang)
    assert stand.spiegel_ref("refs/heads/aufgabe-1") == c1
    with pytest.raises(subprocess.CalledProcessError):
        stand.spiegel_ref("refs/remotes/origin/fremd")


def test_fehlender_arbeitszweig_wird_aus_dem_ursprung_angelegt(welt: Welt) -> None:
    c1 = welt.commit("a.txt", "1")
    welt.neuer_zweig("aufgabe-2", c1)
    c2 = welt.commit("b.txt", "2", zweig="aufgabe-2")
    # Neuer Spiegel nach Datenverlust: refs/heads/aufgabe-2 fehlt, der Ursprung hat ihn.
    spiegel_aktualisieren(welt.zugang, ["aufgabe-2", "nur-lokal-nie-gehabt"])
    assert welt.spiegel_ref("refs/heads/aufgabe-2") == c2
    with pytest.raises(subprocess.CalledProcessError):
        welt.spiegel_ref("refs/heads/nur-lokal-nie-gehabt")


def test_vorhandener_arbeitszweig_wird_nicht_ueberschrieben(welt: Welt) -> None:
    c1 = welt.commit("a.txt", "1")
    welt.neuer_zweig("aufgabe-3", c1)
    welt.commit("b.txt", "2", zweig="aufgabe-3")
    spiegel_aktualisieren(welt.zugang)
    zweig_anlegen(welt.zugang, "aufgabe-3", c1)
    spiegel_aktualisieren(welt.zugang, ["aufgabe-3"])
    assert welt.spiegel_ref("refs/heads/aufgabe-3") == c1


@pytest.mark.parametrize("name", ["-x", "a b", ""])
def test_spiegel_aktualisieren_lehnt_ungueltige_zweignamen_ab(welt: Welt, name: str) -> None:
    with pytest.raises(ValueError):
        spiegel_aktualisieren(welt.zugang, [name])


def test_abruf_von_fehlendem_ursprung_scheitert_ohne_schluessel_im_text(tmp_path: Path) -> None:
    # Der Schlüssel steht hier absichtlich im Besitzernamen und damit in der Adresse, die git in
    # seine Fehlermeldung schreibt: die Meldung muss ihn geschwärzt zeigen.
    zugang = zugang_fuer(tmp_path, besitzer=SCHLUESSEL)
    with pytest.raises(GitFehler) as fehler:
        spiegel_aktualisieren(zugang)
    assert SCHLUESSEL not in str(fehler.value)
    assert "[geschwärzt]" in str(fehler.value)


def test_bereinigen_schwaerzt_den_kodierten_schluessel(tmp_path: Path) -> None:
    """A703 (Kalt-Review K8c (a), Befund 5a): Auch URL-kodiert oder mit `\\/` steht der
    Schlüssel nicht in einer git-Meldung."""
    schluessel = "Zq7/Rt2+Lm9Xw4Kp8Vn3"  # Testwert ohne Herstellervorsilbe (A302)
    zugang = zugang_fuer(tmp_path, schluessel=schluessel)
    text = "a Zq7%2FRt2%2BLm9Xw4Kp8Vn3 b Zq7\\/Rt2+Lm9Xw4Kp8Vn3 c"
    assert git_modul._bereinigen(zugang, text) == "a [geschwärzt] b [geschwärzt] c"


# --- fern_pruefen ------------------------------------------------------------------------------


def test_fern_pruefen_nennt_die_zweige_auch_ohne_spiegel(welt: Welt) -> None:
    c1 = welt.commit("a.txt", "1")
    welt.neuer_zweig("zweiter", c1)
    c2 = welt.commit("b.txt", "2", zweig="zweiter")
    assert fern_pruefen(welt.zugang) == {"main": c1, "zweiter": c2}
    assert not welt.zugang.spiegel.exists()


def test_fern_pruefen_scheitert_bei_fehlendem_repo(tmp_path: Path) -> None:
    with pytest.raises(GitFehler):
        fern_pruefen(zugang_fuer(tmp_path, repo="gibtesnicht"))


# --- letzte_commits ------------------------------------------------------------------------------


def test_letzte_commits_nach_pfad_und_anzahl(welt: Welt) -> None:
    a1 = welt.commit("a.txt", "1", nachricht="erste a")
    b1 = welt.commit("b.txt", "1", nachricht="erste b")
    a2 = welt.commit("a.txt", "2", nachricht="zweite a")
    spiegel_aktualisieren(welt.zugang)
    assert letzte_commits(welt.zugang, "a.txt", 20) == [
        Commit(a2, "zweite a"),
        Commit(a1, "erste a"),
    ]
    assert letzte_commits(welt.zugang, "a.txt", 1) == [Commit(a2, "zweite a")]
    assert [c.sha for c in letzte_commits(welt.zugang, ".", 20)] == [a2, b1, a1]
    assert letzte_commits(welt.zugang, "nichts.txt", 20) == []


@pytest.mark.parametrize("anzahl", [0, -1, 1001])
def test_letzte_commits_lehnt_ungueltige_anzahl_ab(stand: Welt, anzahl: int) -> None:
    with pytest.raises(ValueError):
        letzte_commits(stand.zugang, ".", anzahl)


def test_funktionen_ohne_spiegel_scheitern_verstaendlich(welt: Welt) -> None:
    with pytest.raises(GitFehler, match="Spiegel fehlt"):
        letzte_commits(welt.zugang, ".", 1)


def test_letzte_commits_datiert_mehrere_pfade_mit_datum(welt: Welt) -> None:
    """05 Z.160: Hash, Datum, Betreff; alle Pfade in einem Aufruf (A589)."""
    a1 = welt.commit("a.txt", "1", nachricht="erste a")
    b1 = welt.commit("b.txt", "1", nachricht="erste b")
    a2 = welt.commit("a.txt", "2", nachricht="zweite a")
    welt.commit("c.txt", "1", nachricht="anderes")
    spiegel_aktualisieren(welt.zugang)
    heute = roh(welt.arbeit, "log", "-1", "--format=%cs")
    assert letzte_commits_datiert(welt.zugang, ["a.txt", "b.txt"], 20) == [
        DatierterCommit(a2, heute, "zweite a"),
        DatierterCommit(b1, heute, "erste b"),
        DatierterCommit(a1, heute, "erste a"),
    ]
    assert [c.sha for c in letzte_commits_datiert(welt.zugang, ["a.txt"], 1)] == [a2]
    assert letzte_commits_datiert(welt.zugang, ["nichts.txt"], 20) == []
    assert letzte_commits_datiert(welt.zugang, [], 20) == []


def test_letzte_commits_datiert_weist_einen_text_als_pfade_ab(stand: Welt) -> None:
    """E7: Ein `str` ist auch eine Folge von Zeichen; er gälte sonst je Buchstabe als Pfad."""
    with pytest.raises(TypeError):
        letzte_commits_datiert(stand.zugang, "a.txt", 20)
    with pytest.raises(ValueError):
        letzte_commits_datiert(stand.zugang, ["a.txt"], 0)


# --- dateiliste, suchen_begriff (B4c, 05 Z.355, A589) -------------------------------------------


def test_dateiliste_nur_gewoehnliche_dateien(welt: Welt) -> None:
    welt.commit("a.txt", "1")
    welt.commit("sub/b.py", "2")
    (welt.arbeit / "lauf.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (welt.arbeit / "lauf.sh").chmod(0o755)
    (welt.arbeit / "verweis").symlink_to("a.txt")
    roh(welt.arbeit, "add", "-A")
    roh(welt.arbeit, "commit", "-q", "-m", "mehr")
    roh(welt.arbeit, "push", "-q", "origin", "main")
    c = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert sorted(dateiliste(welt.zugang, c)) == ["a.txt", "lauf.sh", "sub/b.py"]


def test_dateiliste_mit_unbekanntem_commit_scheitert(stand: Welt) -> None:
    with pytest.raises(GitFehler):
        dateiliste(stand.zugang, "0" * 40)


def test_dateien_unter_liefert_pfad_blob_und_modus(welt: Welt) -> None:
    welt.commit("innen/text", "eins")
    lauf = welt.arbeit / "innen/unter/lauf"
    lauf.parent.mkdir()
    lauf.write_text("zwei", encoding="utf-8")
    lauf.chmod(0o755)
    (welt.arbeit / "innen/verweis").symlink_to("text")
    c = welt.commit("aussen", "drei")
    spiegel_aktualisieren(welt.zugang)
    assert sorted(dateien_unter(welt.zugang, c, "innen")) == [
        (pfad, roh(welt.arbeit, "rev-parse", f"{c}:{pfad}"), modus)
        for pfad, modus in [("innen/text", "100644"), ("innen/unter/lauf", "100755")]
    ]


def test_dateien_unter_fehlender_ordner_ist_leer(stand: Welt) -> None:
    assert dateien_unter(stand.zugang, stand.spiegel_ref("refs/remotes/origin/main"), "fehlt") == []


def test_dateien_unter_unbekannter_commit_wirft(stand: Welt) -> None:
    with pytest.raises(GitFehler):
        dateien_unter(stand.zugang, "fehlt", "fehlt")


def test_dateien_unter_gleichnamige_datei_nicht(welt: Welt) -> None:
    datei = welt.commit("schritte", "eins")
    (welt.arbeit / "schritte").unlink()
    ordner = welt.commit("schritte/text", "zwei")
    spiegel_aktualisieren(welt.zugang)
    blob = roh(welt.arbeit, "rev-parse", f"{ordner}:schritte/text")
    for pfad in ("schritte", "schritte/"):
        assert dateien_unter(welt.zugang, ordner, pfad) == [("schritte/text", blob, "100644")]
        assert dateien_unter(welt.zugang, datei, pfad) == []


def test_suchen_begriff_woertlich_ohne_ausgenommene_ordner(welt: Welt) -> None:
    welt.commit("src/a.py", "def Begruessung():\n    pass\n")
    for ordner in ("node_modules", "vendor", "dist", "build", "x/node_modules"):
        welt.commit(f"{ordner}/b.py", "begruessung\n")
    c = welt.commit("README.md", "Die begruessung (x.\n")
    spiegel_aktualisieren(welt.zugang)
    treffer = suchen_begriff(welt.zugang, c, "BEGRUESSUNG")
    assert [(t.datei, t.zeile) for t in treffer] == [("README.md", 1), ("src/a.py", 1)]
    assert [t.datei for t in suchen_begriff(welt.zugang, c, "begruessung (x.")] == ["README.md"]


def test_suchen_begriff_grosses_node_modules_bleibt_unter_der_zeitgrenze(welt: Welt) -> None:
    """Die Ordner werden nach `git grep` ausgefiltert (A589), git durchsucht sie also mit. Grobe
    Messung: 2000 Dateien mit je 200 Trefferzeilen in `node_modules` gegen die Zeitgrenze."""
    for i in range(2000):
        datei = welt.arbeit / "node_modules" / f"p{i % 40}" / f"d{i}.js"
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text("begruessung\n" * 200, encoding="utf-8")
    c = welt.commit("src/a.py", "begruessung\n")
    spiegel_aktualisieren(welt.zugang)
    beginn = time.monotonic()
    treffer = suchen_begriff(welt.zugang, c, "begruessung")
    dauer = time.monotonic() - beginn
    assert [t.datei for t in treffer] == ["src/a.py"]
    assert dauer < git_modul.ZEITLIMIT_S / 10, dauer


def test_suchen_begriff_hoechstens_15(welt: Welt) -> None:
    c = welt.commit("viel.txt", "treffer\n" * 40)
    spiegel_aktualisieren(welt.zugang)
    assert len(suchen_begriff(welt.zugang, c, "treffer")) == 15
    assert len(suchen_begriff(welt.zugang, c, "treffer", hoechstens=3)) == 3
    assert suchen_begriff(welt.zugang, c, "fehlt") == []


# --- datei_lesen, suchen, diff, geaenderte_dateien ----------------------------------------------


def test_datei_lesen_im_stand_eines_commits(welt: Welt) -> None:
    c1 = welt.commit("sub/a.txt", "alt\n")
    c2 = welt.commit("sub/a.txt", "neu\n")
    spiegel_aktualisieren(welt.zugang)
    assert datei_lesen(welt.zugang, c1, "sub/a.txt") == b"alt\n"
    assert datei_lesen(welt.zugang, c2, "sub/a.txt") == b"neu\n"
    with pytest.raises(GitFehler):
        datei_lesen(welt.zugang, c1, "fehlt.txt")


@pytest.mark.parametrize("commit", ["-x", "", "a b"])
def test_datei_lesen_lehnt_ungueltige_namen_ab(stand: Welt, commit: str) -> None:
    with pytest.raises(ValueError):
        datei_lesen(stand.zugang, commit, "a.txt")


def test_suchen_ist_woertlich_und_ohne_gross_klein(welt: Welt) -> None:
    welt.commit("a.py", "x = 1\nFund.Hier\naXb\n")
    welt.commit("sub/b.txt", "noch ein fund.hier\n")
    c = welt.commit("bin.dat", "")
    (welt.arbeit / "bin.dat").write_bytes(b"\x00fund.hier")
    roh(welt.arbeit, "add", "-A")
    roh(welt.arbeit, "commit", "-q", "-m", "bin")
    c = roh(welt.arbeit, "rev-parse", "HEAD")
    roh(welt.arbeit, "push", "-q", "origin", "main")
    spiegel_aktualisieren(welt.zugang)
    treffer = suchen(welt.zugang, c, "FUND.hier", ".")
    assert [(t.datei, t.zeile, t.text) for t in treffer] == [
        ("a.py", 2, "Fund.Hier"),
        ("sub/b.txt", 1, "noch ein fund.hier"),
    ]
    assert [t.datei for t in suchen(welt.zugang, c, "fund.hier", "sub")] == ["sub/b.txt"]
    assert suchen(welt.zugang, c, "a.b", ".") == []  # der Punkt ist kein Platzhalter
    assert suchen(welt.zugang, c, "-e", ".") == []
    assert suchen(welt.zugang, c, "gibtesnicht", ".") == []


@pytest.mark.parametrize("funktion", ["suchen", "suchen_begriff"])
@pytest.mark.parametrize("muster", ["a\x00b", "\ud800", "alpha\nbeta", "links\rrechts"])
def test_git_suche_unsuchbares_muster(welt: Welt, funktion: str, muster: str) -> None:
    c = welt.commit("zeilen.txt", "alpha\nbeta\nlinks\rrechts\n")
    spiegel_aktualisieren(welt.zugang)
    if funktion == "suchen":
        assert suchen(welt.zugang, c, muster, ".") == []
    else:
        assert suchen_begriff(welt.zugang, c, muster) == []


@pytest.mark.parametrize("funktion", ["suchen", "suchen_begriff"])
def test_git_suche_ungueltiger_commit_bei_unsuchbarem_muster(welt: Welt, funktion: str) -> None:
    with pytest.raises(ValueError, match="Zweig- oder Commit-Name"):
        if funktion == "suchen":
            suchen(welt.zugang, "-x", "a\x00b", ".")
        else:
            suchen_begriff(welt.zugang, "-x", "a\x00b")


def test_suchen_in_fehlendem_pfad_scheitert(stand: Welt) -> None:
    c = stand.spiegel_ref("refs/remotes/origin/main")
    with pytest.raises(GitFehler):
        suchen(stand.zugang, "gibtesnicht", "x", ".")
    assert suchen(stand.zugang, c, "eins", "fehlt/") == []


def test_diff_und_geaenderte_dateien(welt: Welt) -> None:
    for pfad in ("keep.txt", "mod.txt", "del.txt", "ren.txt"):
        welt.commit(pfad, f"inhalt von {pfad}\n")
    basis = roh(welt.arbeit, "rev-parse", "HEAD")
    welt.commit("mod.txt", "geaendert\n")
    roh(welt.arbeit, "rm", "-q", "del.txt")
    roh(welt.arbeit, "mv", "ren.txt", "ren2.txt")
    welt.commit("neu.txt", "neu\n")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    text = diff(welt.zugang, basis, kopf)
    assert "+geaendert" in text and "-inhalt von mod.txt" in text and "\x1b" not in text
    # mod, del, ren (gelöscht), ren2 (angelegt), neu: Diff und Dateiliste sehen dieselben Dateien
    assert text.count("diff --git") == 5
    assert "rename from" not in text
    assert len(geaenderte_dateien(welt.zugang, basis, kopf)) == 5


def test_dateien_je_commit_sieht_eine_zurueckgenommene_aenderung(welt: Welt) -> None:
    """06 Z.126: ein Zwischencommit, den ein späterer zurücknimmt, fehlt im Gesamtdiff."""
    welt.commit(".schwabencode/projekt.toml", "alt\n")
    basis = roh(welt.arbeit, "rev-parse", "HEAD")
    welt.commit(".schwabencode/projekt.toml", "neu\n")
    welt.commit(".schwabencode/projekt.toml", "alt\n")
    welt.commit("a.txt", "eins\n")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert geaenderte_dateien(welt.zugang, basis, kopf) == [("A", "a.txt")]
    assert dateien_je_commit(welt.zugang, basis, kopf) == [".schwabencode/projekt.toml", "a.txt"]
    assert dateien_je_commit(welt.zugang, kopf, kopf) == []


def test_commit_betreffe_nur_betreff_und_nur_zur_datei(welt: Welt) -> None:
    """05 Z.158: `absichtsbelege` trägt Commit-Betreffzeilen zur Stelle, nicht den Text darunter;
    dort könnte das Urteil des Umsetzenden stehen (Blind-Regel, `autor_urteil`)."""
    basis = welt.commit("a.py", "x = 1\n")
    welt.commit("a.py", "x = 2\n", nachricht="Schritt 1: a ändern\n\nMARKE das ist gewollt")
    welt.commit("b.py", "y = 1\n", nachricht="Schritt 2: b anlegen")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert commit_betreffe(welt.zugang, basis, kopf, "a.py") == ["Schritt 1: a ändern"]
    assert commit_betreffe(welt.zugang, basis, kopf, "b.py") == ["Schritt 2: b anlegen"]
    assert commit_betreffe(welt.zugang, basis, kopf, "") == []


def test_commit_betreffe_ohne_eigene_commits_der_schleife(welt: Welt) -> None:
    """A1699 (Frage 05, Eigentümer 27.12.2026): Der Betreff eines Commits der Arbeitsschleife ist
    Plantext, `plan` ist für die Linse blind. Ein Commit eines Menschen bleibt Beleg."""
    basis = welt.commit("a.py", "x = 1\n")
    eigen = commit_nachricht(1, "a so ändern, wie der Plan es will", 7, 3)
    welt.commit("a.py", "x = 2\n", nachricht=eigen)
    welt.commit("a.py", "x = 3\n", nachricht="Grenze laut Ticket #12 bewusst bei 3")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert LAUF_MARKE in eigen
    assert commit_betreffe(welt.zugang, basis, kopf, "a.py") == [
        "Grenze laut Ticket #12 bewusst bei 3"
    ]


def test_diff_nennt_pfade_mit_umlaut_unquotiert(welt: Welt) -> None:
    welt.commit("a.txt", "eins\n")
    basis = roh(welt.arbeit, "rev-parse", "HEAD")
    welt.commit("prüfung.py", "x = 1\n")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    text = diff(welt.zugang, basis, kopf)
    assert "b/prüfung.py" in text
    assert "\\303" not in text


# Zeilen: (Status, Pfad) aus dem Test davor, jede Zeile ein Fall der Tabelle `--name-status`
@pytest.mark.parametrize(
    ("status", "pfad"),
    [("M", "mod.txt"), ("D", "del.txt"), ("D", "ren.txt"), ("A", "ren2.txt"), ("A", "neu.txt")],
)
def test_geaenderte_dateien_status(welt: Welt, status: str, pfad: str) -> None:
    for name in ("keep.txt", "mod.txt", "del.txt", "ren.txt"):
        welt.commit(name, f"inhalt von {name}\n")
    basis = roh(welt.arbeit, "rev-parse", "HEAD")
    welt.commit("mod.txt", "geaendert\n")
    roh(welt.arbeit, "rm", "-q", "del.txt")
    roh(welt.arbeit, "mv", "ren.txt", "ren2.txt")
    welt.commit("neu.txt", "neu\n")
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    spiegel_aktualisieren(welt.zugang)
    assert (status, pfad) in geaenderte_dateien(welt.zugang, basis, kopf)


def test_geaenderte_dateien_ohne_aenderung(stand: Welt) -> None:
    c = stand.spiegel_ref("refs/remotes/origin/main")
    assert geaenderte_dateien(stand.zugang, c, c) == []
    assert diff(stand.zugang, c, c) == ""


# --- zweig_anlegen, zweig_abholen, ist_vorfahre ---------------------------------------------------


def test_zweig_anlegen_nur_wenn_er_fehlt(stand: Welt) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    c2 = stand.commit("b.txt", "2")
    spiegel_aktualisieren(stand.zugang)
    assert zweig_anlegen(stand.zugang, "aufgabe", c1) is True
    assert zweig_anlegen(stand.zugang, "aufgabe", c2) is False
    assert stand.spiegel_ref("refs/heads/aufgabe") == c1


def test_zweig_anlegen_mit_unbekanntem_commit_scheitert(stand: Welt) -> None:
    with pytest.raises(GitFehler):
        zweig_anlegen(stand.zugang, "aufgabe", "0123456789abcdef0123456789abcdef01234567")


def test_ist_vorfahre(stand: Welt) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    c2 = stand.commit("b.txt", "2")
    spiegel_aktualisieren(stand.zugang)
    assert ist_vorfahre(stand.zugang, c1, c2) is True
    assert ist_vorfahre(stand.zugang, c1, c1) is True
    assert ist_vorfahre(stand.zugang, c2, c1) is False
    with pytest.raises(GitFehler):
        ist_vorfahre(stand.zugang, c1, "0123456789abcdef0123456789abcdef01234567")


def aufgabe_mit_handarbeit(welt: Welt) -> tuple[str, str]:
    """`main` mit c1; `aufgabe` im Spiegel auf c1, im Ursprung mit einem Commit darüber."""
    c1 = welt.commit("a.txt", "1")
    welt.neuer_zweig("aufgabe", c1)
    c2 = welt.commit("b.txt", "2", zweig="aufgabe")
    spiegel_aktualisieren(welt.zugang)
    zweig_anlegen(welt.zugang, "aufgabe", c1)
    return c1, c2


def test_zweig_setzen_mit_cas(welt: Welt) -> None:
    """K8 1a (A702): Der Arbeitszweig bewegt sich nur, wenn er noch auf `alt` steht."""
    c1, c2 = aufgabe_mit_handarbeit(welt)
    assert zweig_setzen(welt.zugang, "aufgabe", c2, c2) is False  # steht auf c1, nicht c2
    assert welt.spiegel_ref("refs/heads/aufgabe") == c1
    assert zweig_setzen(welt.zugang, "aufgabe", c2, c1) is True
    assert welt.spiegel_ref("refs/heads/aufgabe") == c2


def test_zweig_setzen_fehlender_zweig(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    assert zweig_setzen(welt.zugang, "neu", c2, None) is True
    assert welt.spiegel_ref("refs/heads/neu") == c2
    assert zweig_setzen(welt.zugang, "neu", c1, None) is False  # es gibt ihn jetzt
    assert welt.spiegel_ref("refs/heads/neu") == c2


def test_zweig_setzen_nie_auf_dem_hauptzweig(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    with pytest.raises(GitFehler, match="Hauptzweig"):
        zweig_setzen(welt.zugang, "main", c2, None)


def _refs(welt: Welt) -> str:
    return roh(welt.zugang.spiegel, "for-each-ref", "--format=%(refname)", "refs/heads/")


def test_stand_buendel_enthaelt_den_commit_und_laesst_keinen_ref_zurueck(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    vorher = _refs(welt)
    name, buendel = stand_buendel(welt.zugang, "aufgabe", c2)
    assert name == "aufgabe.pruefung" and REF_MUSTER.fullmatch(name)
    assert _refs(welt) == vorher
    datei = welt.ordner / "stand.bundle"
    datei.write_bytes(buendel)
    kopf = roh(welt.ordner, "bundle", "list-heads", str(datei))
    assert kopf == f"{c2} refs/heads/aufgabe.pruefung"
    assert welt.spiegel_ref("refs/heads/aufgabe") == c1  # der Arbeitszweig bleibt


def test_stand_buendel_ueberschreibt_einen_liegen_gebliebenen_hilfszweig(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    roh(welt.zugang.spiegel, "update-ref", "refs/heads/aufgabe.pruefung", c1)
    _, buendel = stand_buendel(welt.zugang, "aufgabe", c2)
    datei = welt.ordner / "stand.bundle"
    datei.write_bytes(buendel)
    assert roh(welt.ordner, "bundle", "list-heads", str(datei)).split()[0] == c2
    assert "refs/heads/aufgabe.pruefung" not in _refs(welt).split()


def test_stand_buendel_protokolliert_gescheitertes_loeschen(
    welt: Welt, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """plan-k8c „1.“ (Wächter, A702): Hat jemand den Hilfszweig vor dem Löschen bewegt, löscht
    der CAS ihn nicht. Das Bündel kommt trotzdem, der Hilfszweig bleibt auf dem anderen Commit
    stehen, und das Protokoll nennt ihn."""
    c1, c2 = aufgabe_mit_handarbeit(welt)
    echt = git_modul._lauf
    ref = "refs/heads/aufgabe.pruefung"

    def huelle(zugang: GitZugang, argumente: list[str], **kw: bool) -> tuple[int, bytes, str]:
        if argumente[:2] == ["update-ref", "-d"]:
            roh(welt.zugang.spiegel, "update-ref", ref, c1)  # dazwischen bewegt
        return echt(zugang, argumente, **kw)

    monkeypatch.setattr(git_modul, "_lauf", huelle)
    with caplog.at_level("WARNING", logger="schwabencode_kern.git"):
        name, buendel = stand_buendel(welt.zugang, "aufgabe", c2)
    datei = welt.ordner / "stand.bundle"
    datei.write_bytes(buendel)
    assert roh(welt.ordner, "bundle", "list-heads", str(datei)).split()[0] == c2
    assert welt.spiegel_ref(ref) == c1
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert f"Hilfszweig {name} nicht gelöscht" in caplog.text


def test_commit_aufloesen_ohne_spiegel_wirft(welt: Welt) -> None:
    """3.3 (A708): Ein fehlender Spiegel ist ein Infrastrukturfehler, nicht „gibt es nicht“."""
    with pytest.raises(GitFehler, match="Spiegel fehlt"):
        commit_aufloesen(welt.zugang, "refs/heads/main")


def test_commit_aufloesen_ohne_repository_wirft(welt: Welt) -> None:
    """3.3 (A708, Plan-Review K8d R2): Ein Spiegelordner ohne Repository endet in git mit
    Exit 128. Das ist `GitFehler`, nicht `None`."""
    welt.zugang.spiegel.mkdir(parents=True)
    with pytest.raises(GitFehler, match="git rev-parse gescheitert"):
        commit_aufloesen(welt.zugang, "refs/heads/main")


def test_commit_aufloesen_kaputter_ref_wirft(stand: Welt) -> None:
    """Review K8d C2/C3: Ein kaputter Ref endet mit Exit 1, aber mit einer Warnung auf stderr.
    Das ist ein beschädigter Spiegel, nicht „gibt es nicht“ (A708)."""
    kaputt = stand.zugang.spiegel / "refs" / "heads" / "kaputt"
    kaputt.parent.mkdir(parents=True, exist_ok=True)
    kaputt.write_text("kein Commit\n", encoding="utf-8")
    with pytest.raises(GitFehler, match="broken ref"):
        commit_aufloesen(stand.zugang, "refs/heads/kaputt")


def test_commit_aufloesen_unbekannt_ist_none(stand: Welt) -> None:
    """3.3 (Wächter): Exit 1 von `rev-parse --verify --quiet` heißt „gibt es nicht“."""
    assert commit_aufloesen(stand.zugang, "abcdef1234567") is None
    assert commit_aufloesen(stand.zugang, "refs/heads/fehlt") is None
    assert commit_aufloesen(stand.zugang, "refs/remotes/origin/main") == stand.spiegel_ref(
        "refs/remotes/origin/main"
    )


def test_zweig_setzen_scheitert_laut_wenn_der_zweig_gesperrt_ist(welt: Welt) -> None:
    """Scheitert `update-ref`, ohne dass der Zweig sich bewegt hat, ist das ein GitFehler."""
    c1, c2 = aufgabe_mit_handarbeit(welt)
    sperre = welt.zugang.spiegel / "refs" / "heads" / "aufgabe.lock"
    sperre.write_text("")
    try:
        with pytest.raises(GitFehler, match="update-ref"):
            zweig_setzen(welt.zugang, "aufgabe", c2, c1)
    finally:
        sperre.unlink()
    assert welt.spiegel_ref("refs/heads/aufgabe") == c1


def test_zweig_abholen_uebernimmt_handarbeit(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    zweig_abholen(welt.zugang, "aufgabe", c1)
    assert welt.spiegel_ref("refs/heads/aufgabe") == c2


def test_zweig_abholen_akzeptiert_nachfolger_des_bisherigen_kopfes(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    zweig_abholen(welt.zugang, "aufgabe", c1)
    c3 = welt.commit("c.txt", "3", zweig="aufgabe")
    andere_basis = welt.commit("m.txt", "m")  # kein Vorfahre von c3
    spiegel_aktualisieren(welt.zugang)
    zweig_abholen(welt.zugang, "aufgabe", andere_basis)
    assert welt.spiegel_ref("refs/heads/aufgabe") == c3


def test_zweig_abholen_akzeptiert_neu_aufgesetzte_arbeit_ueber_der_basis(welt: Welt) -> None:
    c1, c2 = aufgabe_mit_handarbeit(welt)
    zweig_abholen(welt.zugang, "aufgabe", c1)
    roh(welt.arbeit, "checkout", "-q", "aufgabe")
    roh(welt.arbeit, "commit", "-q", "--amend", "-m", "neu geschrieben")
    neu = roh(welt.arbeit, "rev-parse", "HEAD")
    roh(welt.arbeit, "push", "-q", "--force", "origin", "aufgabe")
    spiegel_aktualisieren(welt.zugang)
    zweig_abholen(welt.zugang, "aufgabe", c1)
    assert neu != c2 and welt.spiegel_ref("refs/heads/aufgabe") == neu


def test_zweig_abholen_lehnt_fremden_verlauf_ab(welt: Welt) -> None:
    c1, _ = aufgabe_mit_handarbeit(welt)
    zweig_abholen(welt.zugang, "aufgabe", c1)
    gut = welt.spiegel_ref("refs/heads/aufgabe")
    roh(welt.arbeit, "checkout", "-q", "--orphan", "fremd")
    roh(welt.arbeit, "rm", "-rfq", ".")
    welt.commit("x.txt", "fremd", zweig="fremd")
    roh(welt.arbeit, "branch", "-f", "aufgabe", "fremd")
    roh(welt.arbeit, "push", "-q", "--force", "origin", "aufgabe")
    spiegel_aktualisieren(welt.zugang)
    with pytest.raises(GitFehler, match="weder vom bisherigen Kopf noch von basis_commit"):
        zweig_abholen(welt.zugang, "aufgabe", c1)
    assert welt.spiegel_ref("refs/heads/aufgabe") == gut


def test_zweig_abholen_ohne_bisherigen_zweig_und_ohne_ursprungszweig(welt: Welt) -> None:
    c1 = welt.commit("a.txt", "1")
    welt.neuer_zweig("aufgabe", c1)
    c2 = welt.commit("b.txt", "2", zweig="aufgabe")
    spiegel_aktualisieren(welt.zugang)
    zweig_abholen(welt.zugang, "aufgabe", c1)  # noch kein refs/heads/aufgabe: wird angelegt
    assert welt.spiegel_ref("refs/heads/aufgabe") == c2
    with pytest.raises(GitFehler, match="fehlt in Forgejo"):
        zweig_abholen(welt.zugang, "gibtesnicht", c1)


# --- hochladen ---


def test_hochladen_schiebt_den_arbeitszweig(stand: Welt) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    zweig_anlegen(stand.zugang, "aufgabe", c1)
    roh(stand.zugang.spiegel, "update-ref", "refs/heads/aufgabe", c1)
    hochladen(stand.zugang, "aufgabe")
    assert roh(stand.fern, "rev-parse", "refs/heads/aufgabe") == c1


def test_hochladen_erzwingt_nie(stand: Welt) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    stand.neuer_zweig("aufgabe", c1)
    ursprung = stand.commit("b.txt", "im Ursprung", zweig="aufgabe")
    zweig_anlegen(stand.zugang, "aufgabe", c1)
    roh(stand.zugang.spiegel, "update-ref", "refs/heads/aufgabe", c1)
    # Der Spiegel steht hinter dem Ursprung: ein Push ohne Zwang muss scheitern.
    with pytest.raises(GitFehler):
        hochladen(stand.zugang, "aufgabe")
    assert roh(stand.fern, "rev-parse", "refs/heads/aufgabe") == ursprung


def test_hochladen_nie_den_hauptzweig(stand: Welt) -> None:
    c1 = stand.spiegel_ref("refs/remotes/origin/main")
    roh(stand.zugang.spiegel, "update-ref", "refs/heads/main", c1)
    with pytest.raises(GitFehler, match="Hauptzweig"):
        hochladen(stand.zugang, "main")


@pytest.mark.parametrize("name", ["-x", "+main", "a b"])
def test_hochladen_lehnt_ungueltige_namen_ab(stand: Welt, name: str) -> None:
    with pytest.raises(ValueError):
        hochladen(stand.zugang, name)


# --- Netzdetails mit Prozess-Ersatz ---------------------------------------------------------------

FALSCH_GIT = """#!/bin/sh
# Der Ersatz läuft in schmaler Umgebung; Einstellungen liegen als Dateien neben ihm.
HIER=$(dirname "$0")
FALSCH_FEHLER=$(cat "$HIER/fehler" 2>/dev/null)
FALSCH_SCHLAF=$(cat "$HIER/schlaf" 2>/dev/null)
{
  echo "AUFRUF"
  for a in "$@"; do echo "ARG=$a"; done
  echo "GIT_TERMINAL_PROMPT=$GIT_TERMINAL_PROMPT"
  echo "GIT_CONFIG_NOSYSTEM=$GIT_CONFIG_NOSYSTEM"
  echo "HOME=$HOME"
  echo "CWD=$(pwd)"
  if [ -n "$GIT_ASKPASS" ]; then
    echo "ASK_NAME=$("$GIT_ASKPASS" 'Username for x')"
    echo "ASK_KEY=$("$GIT_ASKPASS" 'Password for x')"
    echo "ASK_DIR=$(dirname "$GIT_ASKPASS")"
    echo "ASK_DIR_MODE=$(stat -c %a "$(dirname "$GIT_ASKPASS")")"
  fi
  for a in "$@"; do
    case "$a" in
      http.sslCert=*|http.sslKey=*|http.sslCAInfo=*)
        datei="${a#*=}"
        echo "DATEI_MODE=$(stat -c %a "$datei")"
        echo "DATEI_TEXT=$(cat "$datei")"
        ;;
    esac
  done
} >> "$HIER/aufzeichnung.txt"
SHA=0123456789abcdef0123456789abcdef01234567
if [ "$1" = init ]; then mkdir -p "$4"; fi
for a in "$@"; do
  if [ "$a" = ls-remote ]; then printf "%s\\trefs/heads/main\\n" "$SHA"; fi
done
if [ -n "$FALSCH_FEHLER" ]; then echo "$FALSCH_FEHLER" >&2; exit 128; fi
if [ -n "$FALSCH_SCHLAF" ]; then sleep "$FALSCH_SCHLAF"; fi
exit 0
"""


@dataclass
class Aufruf:
    argumente: list[str]
    werte: dict[str, str]


class Ersatz:
    def __init__(self, tmp_path: Path) -> None:
        self.ordner = tmp_path / "bin"
        self.aufzeichnung = self.ordner / "aufzeichnung.txt"

    def einstellen(self, name: str, wert: str) -> None:
        (self.ordner / name).write_text(wert, encoding="utf-8")

    def aufrufe(self) -> list[Aufruf]:
        aufrufe: list[Aufruf] = []
        text = self.aufzeichnung.read_text(encoding="utf-8")
        for block in text.split("AUFRUF\n")[1:]:
            argumente: list[str] = []
            werte: dict[str, str] = {}
            for zeile in block.splitlines():
                schluessel, _, wert = zeile.partition("=")
                if schluessel == "ARG":
                    argumente.append(wert)
                else:
                    werte[schluessel] = wert
            aufrufe.append(Aufruf(argumente, werte))
        return aufrufe

    def aufruf_mit(self, unterbefehl: str) -> Aufruf:
        (treffer,) = [a for a in self.aufrufe() if unterbefehl in a.argumente]
        return treffer


@pytest.fixture
def ersatz(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ersatz:
    ordner = tmp_path / "bin"
    ordner.mkdir()
    datei = ordner / "git"
    datei.write_text(FALSCH_GIT, encoding="utf-8")
    datei.chmod(0o755)
    monkeypatch.setenv("PATH", f"{ordner}:{os.environ['PATH']}")
    return Ersatz(tmp_path)


def voller_zugang(tmp_path: Path) -> GitZugang:
    return zugang_fuer(
        tmp_path,
        basis_url=BASIS,
        mtls_zertifikat="ZERTIFIKAT-PEM",
        mtls_schluessel="CLIENTSCHLUESSEL-PEM",
        mtls_ca="CA-PEM",
        proxy_url="http://proxy.example.org:3128",
    )


def test_netzaufruf_setzt_umgebung_askpass_und_mtls(tmp_path: Path, ersatz: Ersatz) -> None:
    zugang = voller_zugang(tmp_path)
    spiegel_aktualisieren(zugang)
    abruf = ersatz.aufruf_mit("fetch")
    optionen = [a for a in abruf.argumente if a.startswith("http.")]
    assert [o.split("=")[0] for o in optionen] == [
        "http.sslCert",
        "http.sslKey",
        "http.sslCAInfo",
        "http.proxy",
    ]
    assert optionen[3] == "http.proxy=http://proxy.example.org:3128"
    assert (
        abruf.argumente[-4:]
        == ["--prune", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*"][-4:]
    )
    assert abruf.werte["GIT_TERMINAL_PROMPT"] == "0"
    assert abruf.werte["GIT_CONFIG_NOSYSTEM"] == "1"
    assert abruf.werte["HOME"] == str(tmp_path / "daten" / "githeim")
    assert abruf.werte["CWD"] == str(zugang.spiegel)
    assert (abruf.werte["ASK_NAME"], abruf.werte["ASK_KEY"]) == ("bot", SCHLUESSEL)
    assert abruf.werte["ASK_DIR_MODE"] == "700"
    # Die Dateien lebten nur während des Aufrufs.
    assert not Path(abruf.werte["ASK_DIR"]).exists()
    assert list((tmp_path / "daten" / "tmp").iterdir()) == []


def test_mtls_dateien_haben_den_inhalt_und_rechte_0600(tmp_path: Path, ersatz: Ersatz) -> None:
    spiegel_aktualisieren(voller_zugang(tmp_path))
    text = ersatz.aufzeichnung.read_text(encoding="utf-8")
    for inhalt in ("ZERTIFIKAT-PEM", "CLIENTSCHLUESSEL-PEM", "CA-PEM"):
        assert f"DATEI_TEXT={inhalt}\n" in text
    assert text.count("DATEI_MODE=600\n") == 3


def test_der_schluessel_steht_nur_im_askpass_des_netzaufrufs(
    tmp_path: Path, ersatz: Ersatz
) -> None:
    spiegel_aktualisieren(voller_zugang(tmp_path))
    for aufruf in ersatz.aufrufe():
        zeilen = list(aufruf.argumente) + [v for k, v in aufruf.werte.items() if k != "ASK_KEY"]
        assert not any(SCHLUESSEL in z for z in zeilen)
    mit_schluessel = [a for a in ersatz.aufrufe() if "ASK_KEY" in a.werte]
    assert len(mit_schluessel) == 1 and "fetch" in mit_schluessel[0].argumente


def test_ohne_mtls_und_proxy_gibt_es_keine_optionen(tmp_path: Path, ersatz: Ersatz) -> None:
    spiegel_aktualisieren(zugang_fuer(tmp_path, basis_url=BASIS))
    abruf = ersatz.aufruf_mit("fetch")
    assert "-c" not in abruf.argumente


def test_fern_pruefen_liest_ausgabe_von_ls_remote(tmp_path: Path, ersatz: Ersatz) -> None:
    zugang = zugang_fuer(tmp_path, basis_url=BASIS)
    assert fern_pruefen(zugang) == {"main": "0123456789abcdef0123456789abcdef01234567"}
    aufruf = ersatz.aufruf_mit("ls-remote")
    assert aufruf.argumente[-3:] == ["ls-remote", "--heads", f"{BASIS}/besitzer/repo.git"]


def test_hochladen_ruft_push_ohne_zwang_auf(tmp_path: Path, ersatz: Ersatz) -> None:
    zugang = zugang_fuer(tmp_path, basis_url=BASIS)
    spiegel_aktualisieren(zugang)
    hochladen(zugang, "aufgabe-1")
    push = ersatz.aufruf_mit("push")
    assert push.argumente[-3:] == ["push", "origin", "refs/heads/aufgabe-1:refs/heads/aufgabe-1"]
    assert not any(a in {"-f", "--force", "--force-with-lease"} for a in push.argumente)
    assert "ASK_KEY" in push.werte


# (Fehlerausgabe, Ausnahme) Ablehnung zählen nur 400, 401, 403 als eigene Zahl
ABLEHNUNGEN: list[tuple[str, type[GitFehler], bool]] = [
    ("fatal: unable to access: The requested URL returned error: 400", GitAblehnung, True),
    ("fatal: unable to access: The requested URL returned error: 401", GitAblehnung, True),
    ("fatal: unable to access: The requested URL returned error: 403", GitAblehnung, True),
    ("remote: HTTP 403 Forbidden", GitAblehnung, True),
    # So meldet git 2.47 mit askpass eine 401 auf den Bot-Schlüssel (gemessen, Kalt-Review AC-105).
    ("fatal: Authentication failed for 'https://forgejo.example.org/o/r.git/'", GitAblehnung, True),
    # Gescheiterter TLS-Aufbau, gemessen am Testcontainer (libcurl-gnutls, A1694)
    (
        "fatal: unable to access 'https://forgejo.example.org/o/r.git/': server verification "
        "failed: certificate signer not trusted. (CAfile: /tmp/ca.pem CRLfile: none)",
        GitTlsFehler,
        True,
    ),
    (
        "fatal: unable to access 'https://forgejo.example.org/o/r.git/': GnuTLS, handshake "
        "failed: Handshake failed",
        GitTlsFehler,
        True,
    ),
    (
        "fatal: unable to access 'https://forgejo.example.org/o/r.git/': Send failure: Broken pipe",
        GitTlsFehler,
        True,
    ),
    ("SSL certificate problem: unable to get local issuer certificate", GitTlsFehler, True),
    ("server verification failed, aber lokal", GitFehler, False),
    # Abgebrochenes TLS bleibt ein Netzfehler (S8), nicht gezählt
    ("gnutls_handshake() failed: The TLS connection was non-properly terminated.", GitFehler, True),
    ("fatal: unable to access: Could not resolve host", GitFehler, True),
    ("fatal: unable to access: The requested URL returned error: 404", GitFehler, True),
    ("fatal: unable to access: The requested URL returned error: 500", GitFehler, True),
    ("error: Port 14030 und 4000 sind keine Statuscodes", GitFehler, True),
    ("fatal: 403 steht hier, aber der Aufruf ist lokal", GitFehler, False),
]


@pytest.mark.parametrize(("fehlerausgabe", "ausnahme", "netz"), ABLEHNUNGEN)
def test_ablehnung_nur_bei_netzaufrufen_mit_400_401_403(
    tmp_path: Path,
    ersatz: Ersatz,
    monkeypatch: pytest.MonkeyPatch,
    fehlerausgabe: str,
    ausnahme: type[GitFehler],
    netz: bool,
) -> None:
    zugang = zugang_fuer(tmp_path, basis_url=BASIS)
    ersatz.einstellen("fehler", fehlerausgabe)
    with pytest.raises(GitFehler) as fehler:
        if netz:
            fern_pruefen(zugang)
        else:
            ist_vorfahre(zugang, "abcd", "ef01")  # Spiegel fehlt noch: legt ihn nicht an
    if ausnahme is GitFehler:
        assert not isinstance(fehler.value, GitAblehnung)
    else:
        assert type(fehler.value) is ausnahme


def test_lokaler_aufruf_mit_403_im_text_ist_keine_ablehnung(
    tmp_path: Path, ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    zugang = zugang_fuer(tmp_path, basis_url=BASIS)
    spiegel_aktualisieren(zugang)
    ersatz.einstellen("fehler", "fatal: 403 steht hier, aber der Aufruf ist lokal")
    with pytest.raises(GitFehler) as fehler:
        zweig_anlegen(zugang, "aufgabe", "abcd1234")
    assert not isinstance(fehler.value, GitAblehnung)


def test_fehlertext_traegt_keinen_schluessel(
    tmp_path: Path, ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    zugang = zugang_fuer(tmp_path, basis_url=BASIS)
    ersatz.einstellen("fehler", f"fatal: Authentication failed mit {SCHLUESSEL} 403")
    with pytest.raises(GitAblehnung) as fehler:
        fern_pruefen(zugang)
    assert SCHLUESSEL not in str(fehler.value)
    assert list((tmp_path / "daten" / "tmp").iterdir()) == []


def test_zeitlimit_beendet_den_aufruf_und_raeumt_auf(
    tmp_path: Path, ersatz: Ersatz, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_modul, "ZEITLIMIT_S", 1)
    ersatz.einstellen("schlaf", "10")
    with pytest.raises(GitFehler, match="Zeitlimit von 1 s"):
        fern_pruefen(zugang_fuer(tmp_path, basis_url=BASIS))
    assert list((tmp_path / "daten" / "tmp").iterdir()) == []


def test_file_ohne_testparameter_wird_abgelehnt(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        zugang_fuer(tmp_path, basis_url="file:///tmp/x", test_erlaubt_file=False)


def test_file_ist_im_betrieb_nicht_erreichbar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Der Testparameter steht in `src` nur in git.py, keine Umgebungsvariable öffnet `file`."""
    import schwabencode_kern

    wurzel = Path(schwabencode_kern.__file__).parent
    treffer = [
        p.name for p in wurzel.rglob("*.py") if "test_erlaubt_file" in p.read_text(encoding="utf-8")
    ]
    assert treffer == ["git.py"]
    for name in ("SC_TEST_ERLAUBT_FILE", "SC_ERLAUBE_FILE", "TEST_ERLAUBT_FILE"):
        monkeypatch.setenv(name, "1")
    with pytest.raises(ValueError):
        zugang_fuer(tmp_path, basis_url="file:///tmp/x", test_erlaubt_file=False)


# --- Spiegelzugang und Lesezugang (fix2c-1) ----------------------------------------------------


def spiegelzugang_fuer(ordner: Path, **aenderung: object) -> Spiegelzugang:
    werte: dict[str, object] = {
        "datenverzeichnis": ordner / "daten",
        "projekt_id": "p1",
        "hauptzweig": "main",
    }
    werte.update(aenderung)
    return Spiegelzugang(**werte)  # type: ignore[arg-type]


class Prozessspion:
    def __init__(self) -> None:
        self.versuche = 0


@pytest.fixture
def prozessspion(monkeypatch: pytest.MonkeyPatch) -> Prozessspion:
    spion = Prozessspion()
    echt = subprocess.run

    def zaehlend(*args: Any, **kwargs: Any) -> Any:
        spion.versuche += 1
        return echt(*args, **kwargs)

    monkeypatch.setattr(git_modul.subprocess, "run", zaehlend)
    return spion


@pytest.mark.parametrize(
    ("feld", "wert", "gueltig"), [f for f in ZUGANGSFAELLE if f[0] in ("projekt_id", "hauptzweig")]
)
def test_spiegelzugang_prueft_wie_gitzugang(
    tmp_path: Path, feld: str, wert: object, gueltig: bool
) -> None:
    for bauen in (zugang_fuer, spiegelzugang_fuer):
        if gueltig:
            bauen(tmp_path, **{feld: wert})
        else:
            with pytest.raises(ValueError):
                bauen(tmp_path, **{feld: wert})


def test_lesefunktionen_laufen_mit_spiegelzugang(welt: Welt, prozessspion: Prozessspion) -> None:
    a1 = welt.commit("sub/a.txt", "alt\n", nachricht="erste")
    c = welt.commit("sub/a.txt", "neu\n", nachricht="zweite")
    spiegel_aktualisieren(welt.zugang)
    lesen = spiegelzugang_fuer(welt.ordner)
    vorher = prozessspion.versuche
    assert commit_aufloesen(lesen, c) == c
    assert [x.betreff for x in letzte_commits(lesen, "sub/a.txt", 5)] == ["zweite", "erste"]
    assert [x.sha for x in letzte_commits_datiert(lesen, ["sub/a.txt"], 5)] == [c, a1]
    assert datei_lesen(lesen, c, "sub/a.txt") == b"neu\n"
    assert [t.datei for t in suchen(lesen, c, "neu", ".")] == ["sub/a.txt"]
    assert [t.datei for t in suchen_begriff(lesen, c, "neu")] == ["sub/a.txt"]
    assert dateiliste(lesen, c) == ["sub/a.txt"]
    assert [p for p, _, _ in dateien_unter(lesen, c, "sub")] == ["sub/a.txt"]
    assert prozessspion.versuche > vorher  # Positivkontrolle: der Spion sieht lokale Aufrufe


def test_netzaufruf_mit_spiegelzugang_wirft_und_startet_kein_git(
    tmp_path: Path, prozessspion: Prozessspion
) -> None:
    with pytest.raises(TypeError):
        git_modul._lauf(spiegelzugang_fuer(tmp_path), ["ls-remote"], netz=True, im_spiegel=False)
    assert prozessspion.versuche == 0


def test_bereinigen_mit_spiegelzugang_schwaerzt_muster_aber_keinen_namen(tmp_path: Path) -> None:
    lesen = spiegelzugang_fuer(tmp_path)
    muster = git_modul._bereinigen(lesen, f"fatal: {ADRESSE}")
    assert PASSWORT not in muster and "[geschwärzt]" in muster
    namentlich = f"fatal: {SCHLUESSEL}"
    assert git_modul._bereinigen(lesen, namentlich) == namentlich
    assert SCHLUESSEL not in git_modul._bereinigen(zugang_fuer(tmp_path), namentlich)
