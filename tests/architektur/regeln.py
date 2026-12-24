"""Die Prüfregeln der Architekturtests (docs/spec/01-architektur.md Abschnitt 6).

Jede Regel ist eine Funktion `wurzel -> Liste der Verstöße`. Die Tests in
`test_architektur.py` wenden sie auf das Repo an, `test_regeln_erkennen.py` beweist an
absichtlich verletzten Mustern, dass sie anschlagen. Gelesen wird nur mit `ast` und Textmustern.
"""

import ast
import re
from collections.abc import Sequence
from pathlib import Path

from .entschluesselungsstellen import STELLEN, Stelle

LIZENZZEILE = "# SPDX-License-Identifier: EUPL-1.2"

# Laufzeitpakete der abschließenden Liste aus 01 Abschnitt 5, normalisiert geschrieben.
ERLAUBTE_PAKETE = frozenset(
    {
        "django",
        "psycopg",
        "procrastinate",
        "httpx",
        "jsonschema",
        "cryptography",
        "gunicorn",
        "uvicorn",
        "whitenoise",
    }
)

# Module, in denen Ein- und Ausgabe nach außen stecken darf (01 Abschnitt 3).
SUBPROCESS_ERLAUBT = {"ssh.py", "git.py", "arbeitsplatz.py"}
NETZ_ERLAUBT = {"forgejo.py", "llm.py", "kanaele.py"}
NETZ_MODULE = {"httpx", "requests", "urllib", "http", "socket", "smtplib", "ssl"}
# A884 (Codex 17): Nur `from urllib.parse import …`, nur in dieser Datei, für `url_sichten`. Der
# Parser sendet nichts; `urllib.request` und jedes andere Netzmodul bleiben verboten.
URLLIB_PARSE_ERLAUBT = "src/schwabencode_kern/pruefungen/geheimnisse.py"
FORGEJO_URL_VARIABLE = "SC_OAUTH_FORGEJO_URL"

# Ausnahmen der Regel „keine Infrastruktur“ (01 Abschnitt 6).
HOST_AUSNAHMEN = {"localhost", "127.0.0.1", "example.org"}
TELEGRAM_HOST = "api.telegram.org"
# Pseudo-Host von `logging.config` (A1150, 01 Z.148): erlaubt nur in der Datei mit dem exakten Pfad
# `src/schwabencode_web/einstellungen.py` relativ zur Wurzel, kein Vergleich des Pfadendes.
# In jeder Datei gelten HOST_AUSNAHMEN, *.example.org und die Dienstnamen der Compose-Dateien.
# TELEGRAM_HOST gilt nur in Pfaden, die auf `schwabencode_kern/kanaele.py` enden (Bestand,
# Vergleich des Pfadendes).
LOGGING_PSEUDOHOSTS = frozenset({"sys.stdout", "sys.stderr"})
# Öffentliche Dienst-Hosts der Webhook-Regel (08 Abschnitt 3), keine Infrastruktur im Sinn von
# CLAUDE.md. Gegenstück zur Ausnahme für src/schwabencode_kern/pruefungen/geheimnisse.py, wo die
# Muster stehen. Der Test schreibt die Webhook-Adressen offen aus, denn Testwerte werden nie aus
# Teilen zusammengesetzt (Eigentümer 08.12.2026, Leitstand 14.12.2026). Die Ausnahme gilt genau
# für diese eine Datei und genau für diese Hosts, ohne Unter- oder Oberdomänen.
WEBHOOK_TESTDATEI = "tests/kern/pruefungen/test_geheimnisse.py"
WEBHOOK_HOSTS = frozenset({"hooks.slack.com", "discord.com", "discordapp.com"})

TEXT_ENDUNGEN = {".py", ".toml", ".yml", ".yaml", ".json", ".html", ".sh", ".txt", ".md"}

_IP = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])")
_URL_HOST = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://(?:[^/@\s'\"]*@)?([A-Za-z0-9.-]+)")
_KONTO_HOST = re.compile(r"[\w.+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")


def _python_dateien(ordner: Path) -> list[Path]:
    if not ordner.is_dir():
        return []
    return sorted(p for p in ordner.rglob("*.py") if "__pycache__" not in p.parts)


def _importierte_module(baum: ast.AST) -> list[str]:
    """Alle importierten Modulnamen vollständig (`a.b.c`), relative mit Punkt je Ebene."""
    namen: list[str] = []
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Import):
            namen.extend(a.name for a in knoten.names)
        elif isinstance(knoten, ast.ImportFrom):
            basis = "." * knoten.level + (knoten.module or "")
            namen.append(basis)
            # `from paket import modul` importiert auch das Untermodul.
            namen.extend(f"{basis}.{a.name}".lstrip(".") if basis else a.name for a in knoten.names)
    return namen


def _lesen(datei: Path) -> ast.AST:
    return ast.parse(datei.read_text(encoding="utf-8"), filename=str(datei))


def _relativ(datei: Path, wurzel: Path) -> str:
    return datei.relative_to(wurzel).as_posix()


def kern_ohne_django(wurzel: Path) -> list[str]:
    verstoesse: set[str] = set()
    verboten = {"django", "procrastinate", "schwabencode_web"}
    for datei in _python_dateien(wurzel / "src" / "schwabencode_kern"):
        for name in _importierte_module(_lesen(datei)):
            if (oben := name.split(".")[0]) in verboten:
                verstoesse.add(f"{_relativ(datei, wurzel)}: importiert {oben}")
    return sorted(verstoesse)


def _ist_llm_import(name: str) -> bool:
    teile = name.lstrip(".").split(".")
    return (
        name.lstrip(".") in {"llm", "schwabencode_kern.llm"}
        or teile[:2] == ["schwabencode_kern", "llm"]
        or (name.startswith(".") and teile[0] == "llm")
    )


def keine_versteckte_ki(wurzel: Path) -> list[str]:
    """`llm` nur aus `ausfuehrer.py` (und Tests), sonst weder Gateway noch `/chat/completions`."""
    verstoesse = []
    ordner = [wurzel / n for n in ("src", "schritte", "korpus", "werkzeuge")]
    for datei in (p for o in ordner for p in _python_dateien(o)):
        rel = _relativ(datei, wurzel)
        if rel == "src/schwabencode_kern/llm.py":
            continue
        baum = _lesen(datei)
        if rel != "src/schwabencode_kern/ausfuehrer.py":
            for name in _importierte_module(baum):
                if _ist_llm_import(name):
                    verstoesse.append(f"{rel}: importiert {name}")
            for knoten in ast.walk(baum):
                if isinstance(knoten, ast.Call):
                    ziel = knoten.func
                    aufruf = ziel.id if isinstance(ziel, ast.Name) else getattr(ziel, "attr", "")
                    if aufruf == "Gateway":
                        verstoesse.append(f"{rel}: erzeugt ein Gateway")
        for knoten in ast.walk(baum):
            if (
                isinstance(knoten, ast.Constant)
                and isinstance(knoten.value, str)
                and knoten.value.rstrip("/").endswith("/chat/completions")
            ):
                verstoesse.append(f"{rel}: Pfad {knoten.value!r}")
    return verstoesse


def ein_ausfuehrungsweg(wurzel: Path) -> list[str]:
    verstoesse = []
    for datei in _python_dateien(wurzel / "src" / "schwabencode_kern"):
        if datei.name in SUBPROCESS_ERLAUBT:
            continue
        rel = _relativ(datei, wurzel)
        baum = _lesen(datei)
        for name in _importierte_module(baum):
            if name.split(".")[0] == "subprocess":
                verstoesse.append(f"{rel}: importiert {name}")
        for knoten in ast.walk(baum):
            if (
                isinstance(knoten, ast.Attribute)
                and isinstance(knoten.value, ast.Name)
                and knoten.value.id == "os"
                and knoten.attr in {"system", "popen"}
            ):
                verstoesse.append(f"{rel}: os.{knoten.attr}")
    return verstoesse


def _dienstnamen(wurzel: Path) -> set[str]:
    """Namen der Dienste aus den Compose-Dateien (Schlüssel eine Ebene unter `services:`)."""
    namen: set[str] = set()
    for datei in wurzel.glob("compose*.yml"):
        im_block = False
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            if re.match(r"^services:\s*$", zeile):
                im_block = True
            elif im_block and re.match(r"^\S", zeile):
                im_block = False
            elif im_block and (treffer := re.match(r"^  ([A-Za-z0-9_-]+):\s*$", zeile)):
                namen.add(treffer.group(1))
    return namen


def _text_dateien(wurzel: Path) -> list[Path]:
    dateien: list[Path] = []
    for ordner in ("src", "schritte", "korpus", "tests"):
        basis = wurzel / ordner
        if basis.is_dir():
            dateien.extend(
                p
                for p in sorted(basis.rglob("*"))
                if p.is_file()
                and p.suffix in TEXT_ENDUNGEN
                and "__pycache__" not in p.parts
                and not p.name.endswith(".min.js")
            )
    dateien.extend(sorted(wurzel.glob("compose*.yml")))
    return dateien


def _host_erlaubt(host: str, rel: str, erlaubt: set[str]) -> bool:
    host = host.lower().rstrip(".")
    if host in erlaubt or host.endswith(".example.org"):
        return True
    if host == TELEGRAM_HOST:
        return rel.endswith("schwabencode_kern/kanaele.py")
    if host in LOGGING_PSEUDOHOSTS:
        return rel == "src/schwabencode_web/einstellungen.py"
    if host in WEBHOOK_HOSTS:
        return rel == WEBHOOK_TESTDATEI
    return False


def keine_infrastruktur(wurzel: Path) -> list[str]:
    verstoesse = []
    erlaubt = HOST_AUSNAHMEN | _dienstnamen(wurzel)
    for datei in _text_dateien(wurzel):
        rel = _relativ(datei, wurzel)
        # Die Hostnamen der Secret-Muster stehen in dieser Datei (01 Abschnitt 6); die aus
        # WEBHOOK_HOSTS lässt `_host_erlaubt` zusätzlich in WEBHOOK_TESTDATEI zu.
        if rel.endswith("pruefungen/geheimnisse.py"):
            continue
        for nummer, zeile in enumerate(datei.read_text(encoding="utf-8").splitlines(), 1):
            if re.match(r"\s*(image:|FROM\s)", zeile) or '"abbild"' in zeile or "abbild =" in zeile:
                continue  # Register-Hostnamen in Abbildangaben sind erlaubt.
            for ip in _IP.findall(zeile):
                if ip != "127.0.0.1":
                    verstoesse.append(f"{rel}:{nummer}: IP-Adresse {ip}")
            hosts = _URL_HOST.findall(zeile) + _KONTO_HOST.findall(zeile)
            for host in hosts:
                if _IP.fullmatch(host) is None and not _host_erlaubt(host, rel, erlaubt):
                    verstoesse.append(f"{rel}:{nummer}: Hostname {host}")
    return verstoesse


def _paketname(zeile: str) -> str | None:
    zeile = zeile.split("#")[0].strip()
    if not zeile or zeile.startswith("-"):
        return None
    name = re.split(r"[\s\[<>=!~;@]", zeile, maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def begruendete_pakete(annahmen: Path) -> set[str]:
    """Pakete, die `docs/annahmen.md` als zusätzliche Laufzeit-Abhängigkeit begründet.

    Format der Zeile: `A<nr> | <Datum> | 01 §5 | Laufzeit-Abhängigkeit <paket> | … | …`.
    """
    if not annahmen.is_file():
        return set()
    pakete = set()
    for zeile in annahmen.read_text(encoding="utf-8").splitlines():
        felder = [f.strip() for f in zeile.split("|")]
        if len(felder) >= 6 and re.fullmatch(r"A\d+", felder[0]):
            if treffer := re.fullmatch(r"Laufzeit-Abhängigkeit (\S+)", felder[3]):
                pakete.add(re.sub(r"[-_.]+", "-", treffer.group(1)).lower())
    return pakete


def abhaengigkeiten_abschliessend(wurzel: Path) -> list[str]:
    datei = wurzel / "requirements" / "basis.in"
    vorhanden = {n for z in datei.read_text(encoding="utf-8").splitlines() if (n := _paketname(z))}
    soll = set(ERLAUBTE_PAKETE) | begruendete_pakete(wurzel / "docs" / "annahmen.md")
    return [f"zu viel: {n}" for n in sorted(vorhanden - soll)] + [
        f"fehlt: {n}" for n in sorted(soll - vorhanden)
    ]


def _liest_forgejo_url_variable(baum: ast.AST) -> bool:
    return any(
        isinstance(k, ast.Constant) and k.value == FORGEJO_URL_VARIABLE for k in ast.walk(baum)
    )


def forgejo_nur_ueber_client(wurzel: Path) -> list[str]:
    """Keine Anfrage an Forgejo ohne den Client aus `forgejo.py`.

    Fassung gegenüber 01 Abschnitt 6 (docs/annahmen.md): Nicht der Wert `basis_url` wird gehütet,
    denn Seiten brauchen ihn für Verweise und der Kern für den Adressvergleich. Gehütet wird der
    Weg nach außen: Netzwerk-Module sind nur in `forgejo.py`, `llm.py` und `kanaele.py` erlaubt,
    und `SC_OAUTH_FORGEJO_URL` wird nur in `forgejo.py` und in den Einstellungen gelesen.
    """
    verstoesse = []
    for datei in _python_dateien(wurzel / "src"):
        rel = _relativ(datei, wurzel)
        baum = _lesen(datei)
        if datei.name not in NETZ_ERLAUBT:
            for knoten in ast.walk(baum):
                if not isinstance(knoten, (ast.Import, ast.ImportFrom)):
                    continue
                if (
                    rel == URLLIB_PARSE_ERLAUBT
                    and isinstance(knoten, ast.ImportFrom)
                    and knoten.level == 0
                    and knoten.module == "urllib.parse"
                ):
                    continue
                for name in _importierte_module(knoten):
                    if name.split(".")[0] in NETZ_MODULE:
                        verstoesse.append(f"{rel}: importiert {name}")
        if datei.name not in {"forgejo.py", "einstellungen.py", "settings.py"} and (
            _liest_forgejo_url_variable(baum)
        ):
            verstoesse.append(f"{rel}: liest {FORGEJO_URL_VARIABLE}")
    return sorted(set(verstoesse))


def lizenzkopf(wurzel: Path) -> list[str]:
    verstoesse = []
    for datei in _python_dateien(wurzel / "src"):
        erste = (datei.read_text(encoding="utf-8").splitlines() or [""])[0]
        if erste != LIZENZZEILE:
            verstoesse.append(_relativ(datei, wurzel))
    return verstoesse


ENTSCHLUESSELUNGSNAMEN = frozenset(
    {"geheimnisse_lesen", "git_zugang", "zugang_fuer", "entschluesseln", "forgejo_fuer"}
    | {"oauth_token_lesen"}  # A1562: sonst gäbe es keinen Eintrag „Ausnahme 01:180“
)
STELLEN_ARTEN = ("Ausnahme 01:180", "Worker", "vorbestehend")
STELLEN_KENNUNGEN = frozenset({"T-023", "T-024", "T-029"})  # T-029: W6, A1587


def _gesuchte_namen(knoten: ast.AST) -> tuple[str | None, ...]:
    if isinstance(knoten, ast.Name):
        return (knoten.id,)
    if isinstance(knoten, ast.Attribute):
        return (knoten.attr,)
    if isinstance(knoten, ast.arg | ast.keyword):
        return (knoten.arg,)
    if isinstance(knoten, ast.alias) and knoten.asname:  # nur Importe mit `as` zählen
        return (knoten.name, knoten.asname)
    return ()


def _stellen_im_baum(baum: ast.AST, kette: tuple[str, ...]) -> set[str]:
    gefunden: set[str] = set()
    for kind in ast.iter_child_nodes(baum):
        innen = kette
        if isinstance(kind, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            innen = (*kette, kind.name)
        if ENTSCHLUESSELUNGSNAMEN.intersection(_gesuchte_namen(kind)):
            gefunden.add(".".join(innen) or "<modul>")
        gefunden |= _stellen_im_baum(kind, innen)
    return gefunden


def _worker_beleg_gueltig(web: Path, beleg: str) -> bool:
    datei, _, zeile = beleg.rpartition(":")
    pfad = web / datei
    if not (zeile.isdigit() and pfad.is_file()):
        return False
    return 1 <= int(zeile) <= len(pfad.read_text(encoding="utf-8").splitlines())


def entschluesselungsstellen(wurzel: Path, stellen: Sequence[Stelle] = STELLEN) -> list[str]:
    """Jede Entschlüsselungsstelle im Web-Code steht mit Art und Beleg in der Liste.

    Gesehen werden direkte Namen (A1563); Laufzeitwege deckt der Spion der Webtests ab. Eine Stelle
    ist (Modul, umschließende `def`/`class`-Kette oder `<modul>`), Migrationen sind ausgenommen.
    """
    web = wurzel / "src" / "schwabencode_web"
    im_code: set[tuple[str, str]] = set()
    for datei in _python_dateien(web):
        rel = datei.relative_to(web)
        if "migrations" not in rel.parts:
            modul = rel.with_suffix("").as_posix().replace("/", ".")
            im_code |= {(modul, s) for s in _stellen_im_baum(_lesen(datei), ())}
    eingetragen = {(modul, stelle) for modul, stelle, _, _ in stellen}
    verstoesse = [f"{m}.{s}: neue Stelle" for m, s in sorted(im_code - eingetragen)]
    verstoesse += [f"{m}.{s}: Eintrag ohne Stelle" for m, s in sorted(eingetragen - im_code)]
    for modul, stelle, art, beleg in stellen:
        name = f"{modul}.{stelle}"
        if art not in STELLEN_ARTEN:
            verstoesse.append(f"{name}: Art {art!r} nicht erlaubt")
        elif art == "Worker" and not _worker_beleg_gueltig(web, beleg):
            verstoesse.append(f"{name}: Worker ohne gültiges Datei:Zeile ({beleg!r})")
        elif (
            art == "vorbestehend" and not {k.strip() for k in beleg.split(",")} <= STELLEN_KENNUNGEN
        ):
            verstoesse.append(f"{name}: Kennung {beleg!r} nicht erlaubt")
    return verstoesse
