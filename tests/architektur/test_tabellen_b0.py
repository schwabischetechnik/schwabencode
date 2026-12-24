"""Tabellen der Spezifikation, die Baustufe B0 (Gerüst) betreffen: jede Zeile ein Fall.

Bauauftrag §4 Punkt 3. Die Zeilen kommen zur Laufzeit aus `docs/spec/`
(`tests/hilfen/spec_tabelle.py`),
die Erwartung steht in der Zeile selbst (Pfade, Namen, Vorgaben in Rückstrichen). Wo ein Modul, eine
App oder eine Datei erst in einer späteren Baustufe entsteht, steht sie in `ERST_SPAETER` mit ihrer
Stufe. Der Fall prüft dann, dass sie wirklich noch fehlt: Entsteht sie, wird der Fall rot und die
Liste muss mit der Stufe nachgezogen werden, statt dass die Lücke unbemerkt bleibt.

Nicht hier: 01 §6 (Architekturtests), siehe `test_architektur.py`.
"""

import ast
import re
from pathlib import Path

import pytest

from tests.hilfen import spec_tabelle
from tests.hilfen.spec_tabelle import WURZEL, Zeile, faelle, zeilen

SPEC_01 = "01-architektur.md"
SPEC_12 = "12-tests-und-abnahme.md"
KERN = WURZEL / "src" / "schwabencode_kern"
WEB = WURZEL / "src" / "schwabencode_web"

# Was erst später entsteht (Stufe nach 00-bauauftrag.md §3). Pfad relativ zur Wurzel.
ERST_SPAETER: dict[str, str] = {
    "src/schwabencode_kern/kanaele.py": "B8",  # Kanäle E-Mail, Telegram, Webhook
}


def _lesen(pfad: str) -> str:
    return (WURZEL / pfad).read_text(encoding="utf-8")


def _stufe_nr(stufe: str) -> int:
    return int(stufe.removeprefix("B"))


def _vorhanden_oder_spaeter(pfad: str) -> None:
    """Der Pfad existiert, oder er steht in `ERST_SPAETER` und existiert dann noch nicht."""
    existiert = (WURZEL / pfad).exists()
    if pfad in ERST_SPAETER:
        stufe = ERST_SPAETER[pfad]
        assert _stufe_nr(stufe) >= 2, f"{pfad}: Stufe {stufe} ist nicht später als B1"
        assert not existiert, f"{pfad} existiert schon: ERST_SPAETER ({stufe}) nachziehen"
    else:
        assert existiert, f"{pfad} fehlt und steht nicht in ERST_SPAETER"


def _rueckstriche(zelle: str) -> list[str]:
    return re.findall(r"`([^`]+)`", zelle)


def _compose_dienste(text: str) -> dict[str, str]:
    """Dienstname -> Text seines Blocks, nur unter `services:`."""
    unter = text.split("\nservices:\n", 1)[1].split("\nvolumes:\n", 1)[0]
    teile = re.split(r"^  ([a-z]+):[ \t]*\n", unter, flags=re.M)
    return {teile[i]: teile[i + 1] for i in range(1, len(teile), 2)}


def _anker(text: str) -> str:
    return text.split("x-anwendung:", 1)[1].split("\nservices:\n", 1)[0]


def _ziel(makefile: str, ziel: str) -> str:
    """Rezept eines Makefile-Ziels (alle Zeilen darunter mit Tabulator)."""
    treffer = re.search(rf"^{re.escape(ziel)}:.*\n((?:\t.*\n|[ \t]*\n)*)", makefile, re.M)
    assert treffer, f"Makefile hat kein Ziel {ziel}"
    return treffer.group(1)


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


# --- 01 §1 Bausteine ---------------------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_01, "## 1. Bausteine"))
def test_baustein(zeile: Zeile) -> None:
    """Jeder Dienst der Tabelle steht in `compose.yml` und tut, was die Zeile behauptet."""
    text = _lesen("compose.yml")
    dienste = _compose_dienste(text)
    block = dienste[zeile.name]
    abbild = zeile.zellen[2]
    if zeile.name == "db":
        assert "offizielles" in abbild
        assert re.search(r"image: postgres:\d+", block), "db benutzt das offizielle postgres-Abbild"
        assert "build:" not in block
        return
    assert "<<: *anwendung" in block, (
        "web und worker teilen die Anwendungsvorlage (dasselbe Abbild)"
    )
    anker = _anker(text)
    assert "target: betrieb" in anker
    assert "image: schwabencode:" in anker, "eigenes Abbild `schwabencode`"
    befehl = re.search(r"command: \[(.*)\]", block)
    assert befehl, f"{zeile.name} hat einen eigenen Startbefehl"
    assert zeile.name in befehl.group(1)
    if zeile.name == "worker":
        assert "dasselbe Abbild, anderer Startbefehl" in abbild
        web = re.search(r"command: \[(.*)\]", dienste["web"])
        assert web and web.group(1) != befehl.group(1)
    else:
        assert "eigenes Abbild" in abbild


def test_genau_drei_dienste_ohne_broker() -> None:
    """01 §1 Text unter der Zeichnung: genau drei Dienste, kein Redis, Broker, npm, Webhooks."""
    namen = {z.name for z in zeilen(SPEC_01, "## 1. Bausteine")}
    text = _lesen("compose.yml")
    assert set(_compose_dienste(text)) == namen == {"web", "worker", "db"}
    for verboten in ("redis", "rabbitmq", "celery", "npm", "node"):
        assert verboten not in text.lower()


# --- 01 §3 Kernpaket ---------------------------------------------------------------------------

# Was ein vorhandenes Modul laut Spalte "Inhalt" mindestens definiert oder einbindet.
# So ist der Inhalt mehr als eine leere Datei.
MODUL_NAMEN: dict[str, tuple[str, ...]] = {
    "kette.py": ("eintritt", "wirkung", "schritt", "SCHRITT_NACH_KENNUNG"),
    "zustand.py": ("AufgabeZustand", "LaufZustand", "aufgabe_uebergang_erlaubt", "SCHRITTE"),
    "dienst.py": ("Dienst", "Abgelehnt", "Speicher"),
    "rollen.py": ("darf", "Aktion", "Kontext"),
    "definition.py": ("laden", "Definition"),
    "paket.py": ("zusammenstellen", "Paket"),
    "schema.py": ("validieren", "ausgabe_lesen"),
    "befund.py": ("Befund", "fingerabdruck", "zusammenfuehren", "pruefung_ausfuehren"),
    "kommentar.py": ("erzeugen", "lesen"),
    "llm.py": ("Gateway", "HttpGateway", "ScheinGateway"),
    "ausfuehrer.py": ("ausfuehren", "gateway_fuer"),
    "arbeitsschleife.py": ("Lesezugriff", "Schleifenmelder", "rundenschema"),
    "arbeitsplatz.py": (
        "Arbeitsplatz",
        "LokalArbeitsplatz",
        "SandboxArbeitsplatz",
        "SshArbeitsplatz",
    ),
    "ssh.py": ("ausfuehren", "sitzung"),
    "pruefungen/": ("geheimnisse", "symbolverlust", "sperrliste"),
    "git.py": ("GitZugang", "GitFehler"),
    "deploy.py": ("vorpruefungen", "gesperrt"),
    "forgejo.py": ("client_bauen", "Forgejo", "marke_nehmen", "abgleich_reaktionen"),
    "schnittstellen.py": ("Uhr", "Speicher", "Melder", "Ratenspeicher"),
    "messung/": ("korpus", "messen", "auswerten", "auslesen", "empfehlung"),
    "cli.py": ("main",),
}


def _namen(pfad: Path) -> set[str]:
    """Namen, die eine Datei auf oberster Ebene definiert oder einbindet."""
    baum = ast.parse(pfad.read_text(encoding="utf-8"))
    namen: set[str] = set()
    for k in baum.body:
        if isinstance(k, ast.FunctionDef | ast.ClassDef):
            namen.add(k.name)
        elif isinstance(k, ast.ImportFrom | ast.Import):
            namen.update((a.asname or a.name).split(".")[0] for a in k.names)
        elif isinstance(k, ast.Assign):
            namen.update(t.id for t in k.targets if isinstance(t, ast.Name))
        elif isinstance(k, ast.AnnAssign) and isinstance(k.target, ast.Name):
            namen.add(k.target.id)
    return namen


@pytest.mark.parametrize("zeile", faelle(SPEC_01, "## 3. Kernpaket"))
def test_kernmodul(zeile: Zeile) -> None:
    modul, _inhalt, spez = zeile.zellen
    name = modul.replace("`", "")
    pfad = f"src/schwabencode_kern/{name.rstrip('/')}"
    for nr in re.findall(r"\b\d\d\b", spez):
        assert list((WURZEL / "docs" / "spec").glob(f"{nr}-*.md")), f"Spezifikation {nr} fehlt"
    if pfad in ERST_SPAETER:
        _vorhanden_oder_spaeter(pfad)
        return
    assert name in MODUL_NAMEN, f"Modul {name} ist nicht in ERST_SPAETER und hat keine Namensliste"
    ziel = WURZEL / pfad
    assert ziel.exists()
    if name.endswith("/"):
        assert (ziel / "__init__.py").is_file()
        module = {p.stem for p in ziel.glob("*.py")}
        assert set(MODUL_NAMEN[name]) <= module, f"{name} ohne {set(MODUL_NAMEN[name]) - module}"
    else:
        fehlt = set(MODUL_NAMEN[name]) - _namen(ziel)
        assert not fehlt, f"{name} definiert {sorted(fehlt)} nicht"


def test_kern_hat_nur_module_der_tabelle() -> None:
    """Umgekehrt: kein Modul im Kern, das in 01 §3 nicht vorkommt."""
    erlaubt = {z.name.rstrip("/").removesuffix(".py") for z in zeilen(SPEC_01, "## 3. Kernpaket")}
    vorhanden = {p.stem for p in KERN.glob("*.py")} | {
        p.name for p in KERN.iterdir() if p.is_dir() and p.name != "__pycache__"
    }
    assert vorhanden - {"__init__"} <= erlaubt, sorted(vorhanden - erlaubt)


# --- 01 §4 Django-Projekt ----------------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_01, "## 4. Django-Projekt"))
def test_django_app(zeile: Zeile) -> None:
    """Jede App existiert oder steht mit ihrer Stufe in ERST_SPAETER (seit B3 die meisten)."""
    pfad = f"src/schwabencode_web/{zeile.name}"
    _vorhanden_oder_spaeter(pfad)
    assert (WEB / "__init__.py").is_file()


# --- 01 §5 Abhängigkeiten ----------------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_01, "## 5. Abhängigkeiten"))
def test_laufzeitpaket(zeile: Zeile) -> None:
    """Jedes Paket der Tabelle steht in `basis.in` und mit Hashes in `basis.txt`."""
    ein = _lesen("requirements/basis.in")
    gesperrt = _lesen("requirements/basis.txt")
    ein_namen = {
        _normal(re.match(r"[A-Za-z0-9_.-]+", z).group(0))  # type: ignore[union-attr]
        for z in ein.splitlines()
        if z.strip() and not z.startswith("#")
    }
    for roh in zeile.zellen[0].replace("`", "").split(","):
        name = _normal(re.match(r"[A-Za-z0-9_.-]+", roh.strip()).group(0))  # type: ignore[union-attr]
        assert name in ein_namen, f"{name} fehlt in basis.in"
        treffer = re.search(
            rf"^{re.escape(name)}==\S+ .*\n(?:\s+--hash=.*\n)+", gesperrt, re.M | re.I
        )
        assert treffer or re.search(rf"^{name}==\S+ \\\n\s+--hash=", gesperrt, re.M | re.I), (
            f"{name} steht nicht mit Hash in basis.txt"
        )
    if "binary" in zeile.zellen[0]:
        assert "psycopg[binary]" in ein
        assert re.search(r"^psycopg-binary==", gesperrt, re.M)
    if "LTS" in zeile.zellen[1]:
        linie = re.search(r"\((?:Stand [\d/]+: )?(\d+\.\d+)\)", zeile.zellen[1])
        assert linie and f"Django>={linie.group(1)}" in ein


def test_dev_in_hat_die_entwicklungspakete() -> None:
    """Zusatz zu 01 §5: die Pakete des Satzes unter der Tabelle stehen in `dev.in`."""
    dev = _lesen("requirements/dev.in")
    satz = next(z for z in _lesen(f"docs/spec/{SPEC_01}").splitlines() if "**Entwicklung" in z)
    for name in re.findall(r"\b([a-z][a-z-]+)\b", satz.split("):", 1)[1]):
        if name in {"sonst", "nichts"}:
            continue
        assert name in dev.lower(), f"{name} fehlt in dev.in"
    assert "-c basis.txt" in dev, "dev.in bindet die Laufzeitpakete über basis.txt"


# --- 01 §7 Einstellungen -----------------------------------------------------------------------


def _env_beispiel() -> tuple[dict[str, str], dict[str, str]]:
    """Variable -> Wert, Variable -> Abschnittsüberschrift der Vorlage (`# --- Pflicht ---`)."""
    werte: dict[str, str] = {}
    abschnitt: dict[str, str] = {}
    aktuell = ""
    for z in _lesen(".env.beispiel").splitlines():
        kopf = re.match(r"# --- (.*?) ---", z)
        if kopf:
            aktuell = kopf.group(1)
        elif z and not z.startswith("#"):
            name, _, wert = z.partition("=")
            werte[name] = wert
            abschnitt[name] = aktuell
    return werte, abschnitt


def _bekannte_im_code() -> set[str]:
    """`SC_…`-Namen in Zeichenketten des Codes unter `src/`, ohne Docstrings und Kommentare."""
    bekannt: set[str] = set()
    for datei in (WURZEL / "src").rglob("*.py"):
        baum = ast.parse(datei.read_text(encoding="utf-8"))
        docstrings = {
            id(k.body[0].value)  # type: ignore[attr-defined]
            for k in ast.walk(baum)
            if isinstance(k, ast.Module | ast.ClassDef | ast.FunctionDef)
            and k.body
            and isinstance(k.body[0], ast.Expr)
            and isinstance(k.body[0].value, ast.Constant)
        }
        for k in ast.walk(baum):
            if isinstance(k, ast.Constant) and isinstance(k.value, str) and id(k) not in docstrings:
                bekannt.update(re.findall(r"SC_[A-Z0-9_]+", k.value))
    return bekannt


# Einstellungen liest das Django-Projekt (seit B3, `schwabencode_web/einstellungen`). Der Kern liest
# keine Umgebungsvariablen (01 §3: Argumente statt Umgebung). Jede Variable der Tabelle muss als
# Zeichenkette im Code unter `src/` stehen; fehlt eine, liest die Anwendung sie nicht, der Fall
# ist rot.


@pytest.mark.parametrize("zeile", faelle(SPEC_01, "## 7. Einstellungen"))
def test_einstellung(zeile: Zeile) -> None:
    werte, abschnitt = _env_beispiel()
    namen = re.findall(r"SC_[A-Z0-9_]+", zeile.zellen[0])
    assert namen, "die Zeile nennt keine Variable"
    vorgabe = zeile.zellen[2]
    bekannt = _bekannte_im_code()
    for name in namen:
        assert name in werte, f"{name} fehlt in .env.beispiel"
        wert = werte[name]
        pflicht = vorgabe.startswith("keine")
        assert (abschnitt[name] == "Pflicht") == pflicht, f"{name}: Abschnitt der Vorlage"
        if pflicht:
            if any(w in name for w in ("GEHEIM", "SCHLUESSEL", "SECRET", "CLIENT_ID")):
                assert wert == "", f"{name}: Pflichtwert ohne Vorgabe, Geheimnisse bleiben leer"
        elif vorgabe == "leer" or vorgabe.startswith("aus "):
            assert wert == "", f"{name}: Vorgabe `{vorgabe}` heißt leer in der Vorlage"
        else:
            assert re.fullmatch(r"`[^`]+`", vorgabe), f"Vorgabe {vorgabe!r} nicht lesbar"
            assert wert == vorgabe.strip("`"), f"{name}: Vorlage {wert!r}, Spec {vorgabe}"
        assert name in bekannt, f"{name}: die Einstellungen lesen sie nicht"


def test_env_beispiel_hat_keine_variable_ausserhalb_der_tabelle() -> None:
    werte, _ = _env_beispiel()
    tabelle: set[str] = set()
    for z in zeilen(SPEC_01, "## 7. Einstellungen"):
        tabelle.update(re.findall(r"SC_[A-Z0-9_]+", z.zellen[0]))
    assert set(werte) == tabelle


# --- 12 §1 Testarten ---------------------------------------------------------------------------


def _testdateien(ordner: Path) -> list[Path]:
    return [p for p in ordner.rglob("*.py") if p.name != "__init__.py"]


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 1. Testarten"))
def test_testart(zeile: Zeile) -> None:
    _art, ort, braucht, marke = zeile.zellen
    pfade = [p for p in _rueckstriche(ort) if "*" not in p]
    muster = [p for p in _rueckstriche(ort) if "*" in p]
    for pfad in pfade:
        _vorhanden_oder_spaeter(pfad.rstrip("/"))
    for m in muster:
        assert list((WURZEL / "tests" / "kern").glob(m)), f"keine Datei {m} in tests/kern"
    pyproject = _lesen("pyproject.toml")
    if marke == "—":
        # Ohne Marke heißt: braucht nichts, also trägt kein Test eine Marke `db` oder `e2e`.
        for pfad in pfade:
            if (WURZEL / pfad).is_dir():
                for datei in _testdateien(WURZEL / pfad):
                    text = datei.read_text(encoding="utf-8")
                    assert not re.search(r"mark\.(db|e2e)\b", text), datei.name
        assert "nichts" in braucht
        return
    name = marke.replace("`", "")
    assert re.search(rf'"{name}: ', pyproject), f"Marke {name} nicht in pyproject.toml angemeldet"
    assert "--strict-markers" in pyproject
    for pfad in pfade:
        if pfad.endswith("/") and (WURZEL / pfad).is_dir():
            for datei in _testdateien(WURZEL / pfad):
                text = datei.read_text(encoding="utf-8")
                assert re.search(rf"mark\.{name}\b", text), f"{datei.name} ohne Marke {name}"
    if "PostgreSQL" in braucht:
        assert "db" in _compose_dienste(_lesen("compose.test.yml"))


# --- 12 §2 Befehle -----------------------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 2. Befehle"))
def test_befehl(zeile: Zeile) -> None:
    makefile = _lesen("Makefile")
    ziel = zeile.name.removeprefix("make ").split()[0]
    assert re.search(rf"^\.PHONY:.*\b{ziel}\b", makefile, re.M), f"{ziel} nicht in .PHONY"
    rezept = _ziel(makefile, ziel)
    assert rezept.strip(), f"Ziel {ziel} hat kein Rezept"
    dockerfile = _lesen("Dockerfile")
    umgebung = _lesen("werkzeuge/testumgebung.sh")
    wirkung = zeile.zellen[1]
    for token in _rueckstriche(wirkung):
        if token.startswith("make ") or "<" in token or "*" in token:
            continue
        gefunden = token in rezept or token in dockerfile or token in umgebung
        if ziel == "sperren":  # `pip-compile -q --generate-hashes`: Schalter dazwischen
            gefunden = all(w in rezept for w in token.split())
        assert gefunden, f"{ziel}: `{token}` steht weder im Rezept noch in Dockerfile oder Skript"
    if ziel == "abbild":
        for stufe in ("betrieb", "entwicklung"):
            assert f"--target {stufe}" in rezept
            assert re.search(rf"^FROM .* AS {stufe}$", dockerfile, re.M)
        assert "php-sqlite3" in dockerfile, "php-cli mit SQLite für das Korpus"
    elif ziel == "pruefen":
        assert "$(TEST) up -d --wait db" in rezept
        assert re.search(r"^TEST = docker compose -f compose.test.yml", makefile, re.M)
        assert "--cov" in rezept and "werkzeuge/abdeckung.py" in rezept
        assert (WURZEL / "werkzeuge" / "abdeckung.py").is_file()
    elif ziel == "e2e":
        assert "testumgebung.sh hoch" in rezept and "testumgebung.sh runter" in rezept
        assert "exit $$code" in rezept, "Exit-Code von pytest bleibt erhalten"
        assert "up -d --wait db forgejo sshziel" in umgebung
        assert "forgejo_einrichten" in umgebung, "richtet Forgejo ein (Skript erst B3)"
        assert re.search(r"down -v", umgebung), "fährt herunter und räumt flüchtige Volumen"
    elif ziel == "abnahme":
        assert "werkzeuge/abnahme.sh" in rezept and "$(STUFE)" in rezept
        assert (WURZEL / "werkzeuge" / "abnahme.sh").is_file()
    elif ziel == "sperren":
        for datei in ("basis", "dev"):
            assert f"requirements/{datei}.txt" in rezept and f"requirements/{datei}.in" in rezept
        assert "--generate-hashes" in rezept
    elif ziel == "vorfuehrung":
        assert "testumgebung.sh hoch" in rezept, "zusammen mit den Testdiensten"
        assert "compose.yml" in rezept and "SC_SCHEIN_KI=1" in rezept
        assert "echo" in rezept, "Adresse und Testnutzer: der Text nennt B10"
    else:
        pytest.fail(f"Ziel {ziel} hat keine Prüfung")


# --- 12 §3 Testumgebung ------------------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 3. Testumgebung"))
def test_testdienst(zeile: Zeile) -> None:
    text = _lesen("compose.test.yml")
    block = _compose_dienste(text)[zeile.name]
    abbild = zeile.zellen[1]
    if zeile.name == "db":
        haupt = re.search(r"image: postgres:(\d+)", block)
        betrieb = re.search(r"image: postgres:(\d+)", _lesen("compose.yml"))
        assert haupt and betrieb and haupt.group(1) == betrieb.group(1), "gleiche Hauptversion"
    elif zeile.name == "forgejo":
        assert "fest gepinnt" in abbild
        assert re.search(r"image: \S*forgejo/forgejo:\d+\.\d+\.\d+", block), (
            "volle Version, kein latest"
        )
        assert "sqlite3" in block, "Test-Forgejo mit SQLite"
        assert (
            "forgejo_daten:/var/lib/gitea" in block
            and "forgejo_daten:" in text.split("\nvolumes:\n")[1]
        )
    elif zeile.name == "entwicklung":
        assert "target: entwicklung" in block, "Stufe entwicklung des eigenen Abbilds"
        assert ".:/app" in block, "Repo eingehängt"
        assert "docker.sock" not in block, "kein Docker-Steuerkanal"
    elif zeile.name == "sshziel":
        pfad = re.search(r"`(werkzeuge/sshziel/Dockerfile)`", abbild)
        assert pfad and "context: werkzeuge/sshziel" in block
        docker = _lesen(pfad.group(1))
        pakete = ["openssh-server", *_rueckstriche(abbild)[1:], "docker-cli"]
        for paket in pakete:
            assert paket in docker, f"{paket} fehlt im sshziel-Abbild"
        assert re.search(r"^FROM python:", docker, re.M), "Python"
    else:
        pytest.fail(f"Dienst {zeile.name} hat keine Prüfung")


def test_steuerkanal_nur_in_sshziel_und_nur_in_der_testumgebung() -> None:
    """12 §3 erster Punkt: Steuerkanal nur für `sshziel`, mit Kommentar; nie im Betrieb."""
    text = _lesen("compose.test.yml")
    dienste = _compose_dienste(text)
    assert [n for n, b in dienste.items() if "docker.sock" in b] == ["sshziel"]
    assert "NUR TESTUMGEBUNG" in dienste["sshziel"]
    assert "docker.sock" not in _lesen("compose.yml")


def test_kein_dienst_der_testumgebung_veroeffentlicht_einen_port() -> None:
    assert not re.search(r"^\s*ports:", _lesen("compose.test.yml"), re.M)


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 3. Testumgebung", 2))
def test_forgejo_einrichtung(zeile: Zeile) -> None:
    """T2: Das Einrichtungsskript und das Testprojekt entstehen erst mit B3, nichts davon ist da."""
    _vorhanden_oder_spaeter("werkzeuge/forgejo_einrichten.py")
    if "tests/hilfen/testprojekt" in zeile.zellen[1]:
        _vorhanden_oder_spaeter("tests/hilfen/testprojekt")
    assert "forgejo_einrichten" in _lesen("werkzeuge/testumgebung.sh"), (
        "ruft es auf, sobald es da ist"
    )


# --- 12 §4 Ende-zu-Ende-Abläufe ----------------------------------------------------------------


def _stufe_des_ablaufs(nr: str) -> str:
    """Erste Stufe in 12 §5, deren Abnahmekommandos den Ablauf (`S04`, `S02a` …) nennen."""
    zahl = int(nr.removeprefix("S"))
    for z in zeilen(SPEC_12, "## 5. Abnahme je Baustufe"):
        if re.search(rf"\bS0*{zahl}(?!\d)", z.zellen[2]):
            return z.name
    raise AssertionError(f"{nr} steht in keiner Abnahmezeile von 12 §5")


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 4. Ende-zu-Ende"))
def test_ablauf(zeile: Zeile) -> None:
    """Ein Ablauf gehört zu einer Stufe ab B3; vorher darf es seinen Test nicht geben."""
    stufe = _stufe_des_ablaufs(zeile.name)
    zahl = int(zeile.name.removeprefix("S"))
    e2e = WURZEL / "tests" / "e2e"
    vorhanden = e2e.is_dir() and any(
        re.search(rf"def test_S0*{zahl}(?!\d)", p.read_text(encoding="utf-8"))
        for p in e2e.rglob("*.py")
    )
    assert vorhanden or _stufe_nr(stufe) >= 3, (
        f"{zeile.name}: Stufe {stufe} ist nicht später als B1"
    )
    if not vorhanden:
        # tests/e2e gibt es seit B5a (Einbindung der Vertragsreihe 07 §8, vorgezogen); der
        # Ablauf selbst kommt mit seiner Stufe.
        assert e2e.is_dir() and "tests/e2e" not in ERST_SPAETER


# --- 12 §5 Abnahme je Baustufe -----------------------------------------------------------------


@pytest.mark.parametrize("zeile", faelle(SPEC_12, "## 5. Abnahme je Baustufe"))
def test_abnahme_stufe(zeile: Zeile) -> None:
    """Jede Stufe in `STUFEN`: Funktion in `abnahme.sh` gleich der Zeile (wie `belege.py
    vergleich`).

    Eine Stufe außerhalb von `STUFEN` hat keine Funktion: `make abnahme` bricht für sie mit
    Aufruffehler ab, statt etwas vorzutäuschen.
    """
    belege = spec_tabelle._belege
    stufe = zeile.name
    skript = _lesen("werkzeuge/abnahme.sh")
    stufen = re.search(r"^STUFEN=\((.*?)\)", skript, re.M)
    assert stufen
    in_skript = stufe in stufen.group(1).split()
    hat_funktion = re.search(rf"^{stufe.lower()}\(\) \{{", skript, re.M) is not None
    assert in_skript == hat_funktion
    if not in_skript:
        assert _stufe_nr(stufe) >= 2
        return
    soll = belege.tabellenzeile(_lesen("docs/spec/12-tests-und-abnahme.md"), stufe)
    assert belege.funktionskommandos(skript, stufe) == soll
    if stufe == "B0":
        assert (WURZEL / "LICENSE").is_file()
        assert "make abbild" in soll
        assert "abbild" in _lesen("Makefile")
    for kommando in soll:
        for pfad in re.findall(r"\btests/\S+\.py|\btests/[a-z_/]+\b", kommando):
            assert (WURZEL / pfad).exists(), f"{stufe}: {pfad} aus der Abnahme fehlt"
