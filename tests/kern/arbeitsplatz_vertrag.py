"""Vertragsreihe für alle Umsetzungen von `Arbeitsplatz` (docs/spec/07 Abschnitt 8).

Die Reihe steht in der Klasse `Vertrag`; eine Bindung erbt sie und liefert die Fixture
`umgebung`. Bindungen:
- `tests/kern/test_arbeitsplatz_vertrag_lokal.py`: lokaler Arbeitsplatz und Dev-SSH über einen
  ssh-Ersatz, der lokal ausführt (ohne Marke).
- `tests/e2e/test_arbeitsplatz_vertrag.py`: Sandbox und Dev-SSH gegen den Container `sshziel`
  (Marke e2e). Nur die Sandbox erbt zusätzlich `SandboxVertrag` (kein Netz, Speichergrenze,
  keine git-Zombies).

Der Code kommt wie im Betrieb aus einem Spiegel, der mit dem Code-Schlüssel abgerufen wurde.
Zeugen: eine Markerdatei, die Prozessliste, ein Verbindungsversuch, die Speichergrenze der
cgroup und die Suche nach dem Schlüssel in Dateien, Prozessumgebungen (Elternkette der Suche,
in der Sandbox alle Prozesse) und aufgezeichneten Aufrufen.
"""

import base64
import os
import re
import subprocess
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import arbeitsplatz, ssh
from schwabencode_kern.arbeitsplatz import (
    Arbeitsplatz,
    ArbeitsplatzFehler,
    BefehlNichtErlaubt,
    PfadAusserhalb,
)
from schwabencode_kern.git import buendel_einspielen, buendel_erzeugen, zweig_anlegen
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Treffer
from tests.hilfen.spiegel import CODE_SCHLUESSEL, Ursprung, git_roh, ursprung_anlegen

ZWEIG = "sc/aufgabe-1"
SCHLAF = "sleep 3747"  # die Zahl macht den Prozess in der Prozessliste eindeutig

# Die Schlüsselsuche gibt jeden Fundort aus, sonst nichts. Der Schlüssel kommt base64 als $1,
# damit er selbst in keinem Aufruf steht, danach die Orte.
_SUCHE_ORTE = 'k=$(printf %s "$1" | base64 -d); shift; grep -rIlF -e "$k" -- "$@" 2>/dev/null; '
# `2>/dev/null` vor `<`: sonst landet die Meldung zu einer unlesbaren Datei in der Ausgabe.
_UMGEBUNG_PRUEFEN = 'tr "\\000" "\\n" 2>/dev/null < "$f" | grep -qF -e "$k" && echo "$f"; '
# Sandbox: eigener PID-Namensraum nur für den Arbeitsplatz, also alle lesbaren Prozesse (A1173).
_SUCHSKRIPT_ALLE = (
    _SUCHE_ORTE + "for f in /proc/[0-9]*/environ; do " + _UMGEBUNG_PRUEFEN + "done; true"
)
# Geteilter PID-Namensraum (lokal, Dev-SSH): nur die Elternkette der Suche, vom eigenen Prozess
# bis PPid 0 (A1170). Fremde Prozesse, etwa ein Spiegelabruf in einem anderen xdist-Worker, der
# den Schlüssel trägt, liegen nicht darauf. `q=0` vorab: Ohne lesbares `status` endet die Kette.
_SUCHSKRIPT = (
    _SUCHE_ORTE
    + 'p=$$; while [ "$p" -gt 0 ]; do f="/proc/$p/environ"; '
    + _UMGEBUNG_PRUEFEN
    + 'q=0; while read -r n v; do [ "$n" = PPid: ] && q=$v; '
    + 'done 2>/dev/null < "/proc/$p/status"; p=$q; done; true'
)
# Gegenprobe zur Kette (A1172): ein Vorfahr der Suche trägt den Schlüssel, die Suche nicht.
# $1 = Suchskript, $2 = verpackter Schlüssel, Rest = Orte. `; true` ist Vorsorge gegen eine
# Shell, die den letzten Befehl per exec ersetzt (dash 0.5.12 tut es nicht).
_VORFAHRSKRIPT = (
    's=$1; shift; k=$(printf %s "$1" | base64 -d); '
    'K=$k sh -c "env -u K sh -c \\"\\$0\\" sh \\"\\$@\\"; true" "$s" "$@"'
)
# Sandbox (A1179): startet einen Träger des Schlüssels im Hintergrund, wartet, bis seine
# Umgebung ihn trägt, gibt seine PID aus und endet. Der Träger hängt danach an PID 1.
_HINTERGRUNDSKRIPT = (
    'k=$(printf %s "$1" | base64 -d); K=$k sleep 3749 </dev/null >/dev/null 2>&1 & '
    'until tr "\\000" "\\n" 2>/dev/null < "/proc/$!/environ" | grep -qF -e "$k"; '
    "do sleep 0.1; done; echo $!"
)
_NETZSKRIPT = (
    "import errno, socket, sys\n"
    "try:\n"
    "    socket.create_connection((sys.argv[1], 22), 3)\n"
    "except OSError as fehler:\n"
    "    print(errno.errorcode.get(fehler.errno, fehler))\n"
    "else:\n"
    '    print("verbunden")\n'
)

BEFEHLE = {
    "ausgabe": "printf '<%s>'",
    "liste": "ls -A",
    "marker": "touch marker",
    "schlafen": SCHLAF,
    "prozesse": "cat /proc/[0-9]*/cmdline | tr '\\000' ' '",
    "verweis": "ln -s",
    "schluessel_suche": f"sh -c '{_SUCHSKRIPT}' sh",
    "schluessel_suche_alle": f"sh -c '{_SUCHSKRIPT_ALLE}' sh",
    "schluessel_im_vorfahren": f"sh -c '{_VORFAHRSKRIPT}' sh",
    "schluessel_im_hintergrund": f"sh -c '{_HINTERGRUNDSKRIPT}' sh",
    "prozessstatus": "sh -c 'cat \"/proc/$1/status\"' sh",
    "beenden": "kill",
    "netz": f"python3 -c '{_NETZSKRIPT}'",
    "netzgeraete": "ls /sys/class/net",
    "speicher": "cat /sys/fs/cgroup/memory.max",
    "gitwartung": "git config --get maintenance.autoDetach",
    "prozesszahl": "ls -d /proc/[0-9]*",
    "init": "cat /proc/1/comm",
}
# Wo es eine Liste der erlaubten Befehle gibt, fehlt `marker` darin.
ERLAUBT = frozenset(BEFEHLE) - {"marker"}

# Argumente, die eine Shell anders lesen würde: jedes muss als ein Argument ankommen.
HEIKLE_ARGUMENTE = [
    "mit Leerzeichen",
    "einfach'es",
    'doppel"tes',
    "a;touch boese1",
    "$(touch boese2)",
    "`touch boese3`",
    "zeile1\nzeile2",
    "*",
    "",
]


@dataclass
class Vertragsumgebung:
    """Was eine Bindung der Reihe liefert."""

    erzeugen: Callable[[Mapping[str, str], Collection[str]], Arbeitsplatz]
    orte: list[str]  # wo der Schlüssel nicht stehen darf
    aufrufe: list[str] = field(default_factory=list)  # aufgezeichnete Aufrufe als Text
    speicher_mb: int = 0  # nur Sandbox
    netzziel: str = ""  # nur Sandbox: Adresse eines Dienstes, der mit Netz erreichbar wäre
    # Nur Sandbox: die Schlüsselsuche prüft alle Prozesse statt der Elternkette (A1173, A1178).
    prozesse_alle: bool = False


def aufzeichnen_ssh(monkeypatch: pytest.MonkeyPatch, aufrufe: list[str]) -> None:
    """Zeichnet jeden Aufruf von `ssh.py` auf: argv und Eingabe."""
    ausfuehren, roh = ssh.prozess_ausfuehren, ssh.prozess_roh

    def ausfuehren_neu(argv: Sequence[str], **kw: Any) -> Befehlsergebnis:
        aufrufe.append(repr(list(argv)) + repr(kw.get("eingabe")))
        return ausfuehren(argv, **kw)

    def roh_neu(argv: Sequence[str], **kw: Any) -> ssh.Rohergebnis:
        aufrufe.append(repr(list(argv)) + repr(kw.get("eingabe")))
        return roh(argv, **kw)

    monkeypatch.setattr(ssh, "prozess_ausfuehren", ausfuehren_neu)
    monkeypatch.setattr(ssh, "prozess_roh", roh_neu)


def aufzeichnen_lokal(monkeypatch: pytest.MonkeyPatch, aufrufe: list[str]) -> None:
    """Zeichnet die Prozesse des lokalen Arbeitsplatzes auf: argv, Umgebung und Eingabe."""
    original = arbeitsplatz.prozess_ausfuehren

    def ausfuehren_neu(argv: Sequence[str], **kw: Any) -> Befehlsergebnis:
        aufrufe.append(repr(list(argv)) + repr(kw.get("env")) + repr(kw.get("eingabe")))
        return original(argv, **kw)

    monkeypatch.setattr(arbeitsplatz, "prozess_ausfuehren", ausfuehren_neu)


@dataclass
class Aufgebaut:
    platz: Arbeitsplatz
    ursprung: Ursprung
    kopf: str
    umgebung: Vertragsumgebung

    def ausgabe(self, befehl: str, *argumente: str, zeitlimit_s: int = 60) -> str:
        ergebnis = self.platz.ausfuehren(befehl, list(argumente), zeitlimit_s)
        assert ergebnis.exit_code == 0, ergebnis.ausgabe
        return ergebnis.ausgabe

    @property
    def suche(self) -> tuple[str, str]:
        """Suchbefehl und Suchskript der Bindung: Elternkette oder alle Prozesse (A1178)."""
        if self.umgebung.prozesse_alle:
            return "schluessel_suche_alle", _SUCHSKRIPT_ALLE
        return "schluessel_suche", _SUCHSKRIPT


class Vertrag:
    """Die gemeinsame Reihe. Kein `Test` im Namen: sie läuft nur über eine Bindung."""

    @pytest.fixture
    def umgebung(self) -> Vertragsumgebung:
        raise NotImplementedError("Die Bindung liefert die Fixture `umgebung`.")

    @pytest.fixture
    def aufgebaut(self, umgebung: Vertragsumgebung, tmp_path: Path) -> Iterator[Aufgebaut]:
        ursprung = ursprung_anlegen(tmp_path / "ursprung")
        kopf = ursprung.commit("rechner/__init__.py", "def plus(a, b):\n    return a + b\n")
        zweig_anlegen(ursprung.zugang, ZWEIG, kopf)
        platz = umgebung.erzeugen(BEFEHLE, ERLAUBT)
        platz.aufbauen(buendel_erzeugen(ursprung.zugang, ZWEIG), ZWEIG, kopf)
        try:
            yield Aufgebaut(platz, ursprung, kopf, umgebung)
        finally:
            platz.abbauen()

    # --- Aufbau aus einem Bündel, Lesen, Schreiben, Löschen, Suchen ----------------------------

    def test_lesen_schreiben_loeschen_suchen(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        assert platz.lesen("README.md") == b"Hallo\n"
        platz.schreiben("neu/tief/daten.bin", b"\x00\xff roh \n")
        assert platz.lesen("neu/tief/daten.bin") == b"\x00\xff roh \n"
        assert platz.suchen("return a", ".") == [
            Treffer("rechner/__init__.py", 2, "    return a + b", "")
        ]
        assert platz.suchen("hallo", "README.md") == []  # Groß-/Kleinschreibung zählt
        platz.schreiben("-strich/-x.py", b"x\n")  # führendes „-“ wird keine Option
        assert platz.lesen("-strich/-x.py") == b"x\n"
        platz.loeschen("neu/tief/daten.bin")
        platz.loeschen("gibt-es-nicht.txt")  # kein Fehler
        with pytest.raises((OSError, ArbeitsplatzFehler)):
            platz.lesen("neu/tief/daten.bin")

    @pytest.mark.parametrize("pfad", ["-x.py", "-d/x.py"])
    def test_pfad_mit_fuehrendem_bindestrich(self, aufgebaut: Aufgebaut, pfad: str) -> None:
        """Kein Pfad wird zur Option eines Programms (A511), in keiner der vier Pfadmethoden."""
        platz = aufgebaut.platz
        platz.schreiben(pfad, b"strich = 1\n")
        assert platz.lesen(pfad) == b"strich = 1\n"
        assert platz.suchen("strich", pfad) == [Treffer(pfad, 1, "strich = 1", "")]
        verzeichnis = pfad.rpartition("/")[0] or "."
        assert Treffer(pfad, 1, "strich = 1", "") in platz.suchen("strich", verzeichnis)
        platz.loeschen(pfad)
        with pytest.raises((OSError, ArbeitsplatzFehler)):
            platz.lesen(pfad)

    def test_aufbau_steht_auf_dem_commit(self, aufgebaut: Aufgebaut) -> None:
        kopf = aufgebaut.platz.git("rev-parse", "HEAD")
        assert kopf.exit_code == 0
        assert kopf.ausgabe.strip() == aufgebaut.kopf
        assert aufgebaut.platz.git("status", "--porcelain").ausgabe.strip() == ""

    def test_naechster_lauf_derselben_aufgabe(self, aufgebaut: Aufgebaut) -> None:
        """Der nächste Lauf baut einen neuen Arbeitsplatz derselben Aufgabe auf einen neueren
        Stand des Zweigs. Bei Dev-SSH ist das dasselbe Verzeichnis (Weg „existiert“)."""
        ursprung, platz = aufgebaut.ursprung, aufgebaut.platz
        platz.schreiben("liegen-geblieben.txt", b"vom ersten Lauf\n")
        neu = ursprung.commit("README.md", "Hallo zwei\n")
        git_roh(ursprung.zugang.spiegel, "update-ref", f"refs/heads/{ZWEIG}", neu)
        zweiter = aufgebaut.umgebung.erzeugen(BEFEHLE, ERLAUBT)
        try:
            zweiter.aufbauen(buendel_erzeugen(ursprung.zugang, ZWEIG), ZWEIG, neu)
            assert zweiter.lesen("README.md") == b"Hallo zwei\n"
            assert zweiter.git("rev-parse", "HEAD").ausgabe.strip() == neu
            assert "liegen-geblieben.txt" not in zweiter.ausfuehren("liste", [], 30).ausgabe
        finally:
            zweiter.abbauen()

    # --- Ausführen, Commit, Bündel zurückholen und im Spiegel einspielen -----------------------

    def test_commit_als_buendel_zurueck_in_den_spiegel(self, aufgebaut: Aufgebaut) -> None:
        platz, ursprung = aufgebaut.platz, aufgebaut.ursprung
        platz.schreiben("rechner/minus.py", b"def minus(a, b):\n    return a - b\n")
        assert "rechner/minus.py" in platz.git("status", "--porcelain").ausgabe
        assert platz.git("add", "-A").exit_code == 0
        assert platz.git("commit", "-m", "Minus; mit 'Zeichen' und $(x)").exit_code == 0
        neu = platz.git("rev-parse", "HEAD").ausgabe.strip()
        assert "minus.py" in platz.git("diff", "--stat", aufgebaut.kopf).ausgabe
        buendel_einspielen(ursprung.zugang, platz.buendel_holen(ZWEIG, aufgebaut.kopf), ZWEIG)
        assert ursprung.spiegel_ref(f"refs/heads/{ZWEIG}") == neu

    def test_zuruecksetzen_nach_gescheitertem_lauf(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        platz.schreiben("README.md", b"kaputt\n")
        platz.schreiben("uebrig.txt", b"weg\n")
        assert platz.git("reset", "--hard", aufgebaut.kopf).exit_code == 0
        assert platz.git("clean", "-fd").exit_code == 0
        assert platz.lesen("README.md") == b"Hallo\n"
        assert "uebrig.txt" not in aufgebaut.ausgabe("liste")

    def test_argumente_kommen_einzeln_an(self, aufgebaut: Aufgebaut) -> None:
        ausgabe = aufgebaut.ausgabe("ausgabe", *HEIKLE_ARGUMENTE)
        assert ausgabe == "".join(f"<{a}>" for a in HEIKLE_ARGUMENTE)
        assert "boese" not in aufgebaut.ausgabe("liste")

    def test_git_nimmt_nur_die_festen_aufrufe(self, aufgebaut: Aufgebaut) -> None:
        for argumente in (("push", "origin"), ("config", "core.hooksPath", "x"), ("log",)):
            with pytest.raises(BefehlNichtErlaubt):
                aufgebaut.platz.git(*argumente)

    # --- Pfade ---------------------------------------------------------------------------------

    @pytest.mark.parametrize("pfad", ["../x", "/etc/hostname", "a/../../x", "a\x00b", "a\ud800b"])
    def test_pfade_ausserhalb_werden_abgelehnt(self, aufgebaut: Aufgebaut, pfad: str) -> None:
        platz = aufgebaut.platz
        with pytest.raises(PfadAusserhalb):
            platz.lesen(pfad)
        with pytest.raises(PfadAusserhalb):
            platz.schreiben(pfad, b"x")
        with pytest.raises(PfadAusserhalb):
            platz.loeschen(pfad)
        with pytest.raises(PfadAusserhalb):
            platz.suchen("x", pfad)

    @pytest.mark.parametrize("muster", ["a\x00b", "\ud800"])
    def test_unsuchbares_muster_liefert_nichts(self, aufgebaut: Aufgebaut, muster: str) -> None:
        assert aufgebaut.platz.suchen(muster, ".") == []

    def test_muster_mit_bytezeichen_bleibt_suchbar(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        pfad = "bytezeichen.txt"
        platz.schreiben(pfad, b"x\xe4y\n")
        treffer = platz.suchen(os.fsdecode(b"x\xe4y"), ".")
        # ssh._ausgabe_text dekodiert mit errors="replace": Byte 0xE4 wird zu U+FFFD.
        assert treffer == [Treffer(pfad, 1, "x\ufffdy", "")]

    def test_utf8_muster_findet_utf8_zeile(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        platz.schreiben("umlaut.txt", b"gr\xc3\xbc\xc3\x9fe\n")
        assert platz.suchen("gr\u00fc\u00dfe", ".") == [
            Treffer("umlaut.txt", 1, "gr\u00fc\u00dfe", "")
        ]

    def test_leeres_muster_trifft_jede_zeile(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        platz.schreiben("leer.txt", b"eins\nzwei\n")
        treffer = [t for t in platz.suchen("", ".") if t.datei == "leer.txt"]
        assert treffer == [Treffer("leer.txt", 1, "eins", ""), Treffer("leer.txt", 2, "zwei", "")]

    @pytest.mark.parametrize("muster", ["alpha\nbeta", "alpha\rbeta"])
    def test_muster_mit_zeilenumbruch_liefert_nichts(
        self, aufgebaut: Aufgebaut, muster: str
    ) -> None:
        platz = aufgebaut.platz
        platz.schreiben("zeilen.txt", b"alpha\nbeta\nalpha\rbeta\n")
        assert platz.suchen(muster, ".") == []

    def test_verweis_nach_aussen_wird_abgelehnt(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        aufgebaut.ausgabe("verweis", "/etc", "aussen")
        aufgebaut.ausgabe("verweis", "/etc/hostname", "datei-aussen")
        with pytest.raises(PfadAusserhalb):
            platz.lesen("aussen/hostname")
        with pytest.raises(PfadAusserhalb):
            platz.lesen("datei-aussen")
        with pytest.raises(PfadAusserhalb):
            platz.schreiben("aussen/neu.txt", b"x")
        with pytest.raises(PfadAusserhalb):
            platz.loeschen("datei-aussen")
        with pytest.raises(PfadAusserhalb):
            platz.suchen("x", "aussen")

    def test_verweis_nach_git_wird_abgelehnt(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        aufgebaut.ausgabe("verweis", ".git", "gitverweis")
        with pytest.raises(PfadAusserhalb):
            platz.lesen("gitverweis/config")
        with pytest.raises(PfadAusserhalb):
            platz.schreiben("gitverweis/neu", b"x")
        with pytest.raises(PfadAusserhalb):
            platz.loeschen("gitverweis/config")
        with pytest.raises(PfadAusserhalb):
            platz.suchen("x", "gitverweis")
        assert platz.git("rev-parse", "HEAD").exit_code == 0

    # --- Befehle -------------------------------------------------------------------------------

    def test_nicht_erlaubte_befehle_laufen_nicht(self, aufgebaut: Aufgebaut) -> None:
        platz = aufgebaut.platz
        for befehl in ("touch marker", "gibt-es-nicht", ""):
            with pytest.raises(BefehlNichtErlaubt):
                platz.ausfuehren(befehl, [], 10)
        try:
            platz.ausfuehren("marker", [], 10)  # nur erlaubt, wo es keine Liste gibt (Sandbox)
            erlaubt = True
        except BefehlNichtErlaubt:
            erlaubt = False
        assert ("marker" in aufgebaut.ausgabe("liste").split()) == erlaubt

    def test_zeitlimit_beendet_den_prozess(self, aufgebaut: Aufgebaut) -> None:
        ergebnis = aufgebaut.platz.ausfuehren("schlafen", [], 2)
        assert ergebnis.zeitlimit_erreicht
        assert ergebnis.exit_code != 0
        assert SCHLAF not in aufgebaut.ausgabe("prozesse")

    # --- Der Code-Schlüssel kommt nicht vor ----------------------------------------------------

    def test_code_schluessel_kommt_nicht_vor(self, aufgebaut: Aufgebaut) -> None:
        verpackt = base64.b64encode(CODE_SCHLUESSEL.encode()).decode()
        funde = aufgebaut.ausgabe(aufgebaut.suche[0], verpackt, *aufgebaut.umgebung.orte)
        assert funde.strip() == "", funde
        aufgebaut.platz.git("status", "--porcelain")
        assert aufgebaut.umgebung.aufrufe, "die Aufzeichnung muss Aufrufe enthalten"
        assert not [a for a in aufgebaut.umgebung.aufrufe if CODE_SCHLUESSEL in a]

    def test_schluesselsuche_findet_einen_eingeschleusten_schluessel(
        self, aufgebaut: Aufgebaut
    ) -> None:
        """Gegenprobe zum Zeugen davor: die Suche schlägt an, wenn der Schlüssel da ist."""
        aufgebaut.platz.schreiben("versteck.txt", CODE_SCHLUESSEL.encode())
        verpackt = base64.b64encode(CODE_SCHLUESSEL.encode()).decode()
        assert "versteck.txt" in aufgebaut.ausgabe(
            aufgebaut.suche[0], verpackt, *aufgebaut.umgebung.orte
        )

    def test_schluesselsuche_sieht_keinen_fremden_prozess(self, aufgebaut: Aufgebaut) -> None:
        """Wackler 522f9ec/88c17b0 (A1170, A1171): Ein Prozess AUSSERHALB des Arbeitsplatzes
        trägt den Schlüssel während der Suche, wie ein Spiegelabruf in einem anderen Worker.
        Die Suche meldet ihn nicht. Scharf ist die Probe lokal (gleicher PID-Namensraum), in
        e2e ist der Träger für die Suche ohnehin unsichtbar."""
        fremd = subprocess.Popen(
            ["sh", "-c", "echo bereit; read x"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={"PATH": os.environ["PATH"], "SC_FREMDER_TRAEGER": CODE_SCHLUESSEL},
        )
        try:
            # Erst nach der Meldung ist das exec sicher vorbei (A1221).
            assert fremd.stdout is not None and fremd.stdout.readline() == b"bereit\n"
            assert CODE_SCHLUESSEL.encode() in Path(f"/proc/{fremd.pid}/environ").read_bytes()
            verpackt = base64.b64encode(CODE_SCHLUESSEL.encode()).decode()
            funde = aufgebaut.ausgabe(aufgebaut.suche[0], verpackt, *aufgebaut.umgebung.orte)
            assert funde.strip() == "", funde
        finally:
            fremd.kill()
            fremd.communicate()  # wartet und schließt beide Pipes

    def test_schluesselsuche_findet_den_schluessel_bei_einem_vorfahren(
        self, aufgebaut: Aufgebaut
    ) -> None:
        """Gegenprobe (A1172): Trägt ein Prozess auf dem Startweg der Suche den Schlüssel,
        meldet sie genau dessen Umgebung (sonst wäre die Prozesssuche blind)."""
        verpackt = base64.b64encode(CODE_SCHLUESSEL.encode()).decode()
        funde = aufgebaut.ausgabe(
            "schluessel_im_vorfahren", aufgebaut.suche[1], verpackt, *aufgebaut.umgebung.orte
        ).split()
        assert len(funde) == 1, funde
        assert re.fullmatch(r"/proc/[0-9]+/environ", funde[0]), funde


class SandboxVertrag:
    """Zusätzlich für die Sandbox: kein Netz im Arbeitscontainer, Speichergrenze gesetzt."""

    def test_kein_netz(self, aufgebaut: Aufgebaut) -> None:
        assert aufgebaut.umgebung.netzziel
        assert aufgebaut.ausgabe("netz", aufgebaut.umgebung.netzziel).strip() == "ENETUNREACH"
        assert aufgebaut.ausgabe("netzgeraete").split() == ["lo"]

    def test_speichergrenze(self, aufgebaut: Aufgebaut) -> None:
        grenze = int(aufgebaut.ausgabe("speicher").strip())
        assert grenze == aufgebaut.umgebung.speicher_mb * 1024 * 1024

    def test_schluesselsuche_sieht_prozesse_ausserhalb_der_kette(
        self, aufgebaut: Aufgebaut
    ) -> None:
        """A1173, A1179: Die Sandbox sucht über alle Prozesse ihres Namensraums. Ein Träger im
        Hintergrund hängt an PID 1. Positivkontrolle vor der Suche: PPid 1, und die Elternkette
        der Suche findet ihn nicht. Die Suche der Sandbox findet ihn. Mutant d3: rot. Der Träger
        wird im finally beendet, spätestens räumt ihn der Abbau des Containers ab."""
        orte = aufgebaut.umgebung.orte
        verpackt = base64.b64encode(CODE_SCHLUESSEL.encode()).decode()
        traeger = aufgebaut.ausgabe("schluessel_im_hintergrund", verpackt).strip()
        assert traeger.isdigit(), traeger
        try:
            status = aufgebaut.ausgabe("prozessstatus", traeger).splitlines()
            kette = aufgebaut.ausgabe("schluessel_suche", verpackt, *orte).strip()
            ppid = [z for z in status if z.startswith("PPid:")]
            print(f"Träger {traeger}: {ppid}, Elternkette der Suche findet {kette!r}")
            assert "PPid:\t1" in status, status
            assert kette == "", kette  # der Träger liegt nicht auf der Kette der Suche
            funde = aufgebaut.ausgabe(aufgebaut.suche[0], verpackt, *orte).split()
            assert funde == [f"/proc/{traeger}/environ"], funde
        finally:
            aufgebaut.platz.ausfuehren("beenden", [traeger], 10)

    def test_git_hinterlaesst_keine_zombies(self, aufgebaut: Aufgebaut) -> None:
        """Punkt 9 aus K8 (A701), wie `test_git_waisen`. Wurzel: Jeder exec trägt die Werte aus
        A297, git wartet also im Vordergrund. Netz: PID 1 ist ein init, nicht `sleep`. Die
        Prozesszahl belegt das init. `-e` belegt die Abfrage `gitwartung`: Sie läuft über
        denselben exec-Vorsatz wie `platz.git` (Befund 10 K8c, A721). Dass auch der git-Weg den
        Vorsatz trägt, belegt `test_jeder_exec_traegt_die_git_werte_und_run_init` am argv;
        `git config` gehört nicht zu den festen Aufrufen (07 §6). Die Abfrage `gitwartung` ist
        ein Wächter: Seit de919af wirkt `-e`, rot ist sie nicht mehr messbar."""
        assert aufgebaut.ausgabe("init").strip() != "sleep"
        assert aufgebaut.ausgabe("gitwartung").split() == ["false"]
        platz = aufgebaut.platz
        vorher = len(aufgebaut.ausgabe("prozesszahl").split())
        for i in range(5):
            platz.schreiben(f"zombie{i}.txt", f"{i}\n".encode())
            assert platz.git("add", "-A").exit_code == 0
            assert platz.git("commit", "-m", f"Zombie {i}").exit_code == 0
        time.sleep(0.5)  # Reserve wie `_NACHLAUF_S` in test_git_waisen
        assert len(aufgebaut.ausgabe("prozesszahl").split()) == vorher
