"""Beweis, dass jede Architekturregel anschlägt: absichtlich verletzte Muster in `tmp_path`.

Ohne diese Tests wäre ein Architekturtest auch dann grün, wenn seine Regel nichts findet.
Adressen und Hostnamen werden zusammengesetzt, damit `test_keine_infrastruktur` diese Datei
nicht selbst beanstandet.
"""

from pathlib import Path

import pytest

from . import regeln

KOPF = regeln.LIZENZZEILE + "\n"
KERN = "src/schwabencode_kern"


def _schreibe(wurzel: Path, pfad: str, inhalt: str) -> None:
    datei = wurzel / pfad
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_text(inhalt, encoding="utf-8")


def test_kern_ohne_django_erkennt_verstoss(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/a.py", KOPF + "import django\n")
    _schreibe(tmp_path, f"{KERN}/b.py", KOPF + "from procrastinate import App\n")
    _schreibe(tmp_path, f"{KERN}/c.py", KOPF + "import schwabencode_web.x\n")
    _schreibe(tmp_path, f"{KERN}/ok.py", KOPF + "import json\n")
    assert len(regeln.kern_ohne_django(tmp_path)) == 3


def test_keine_versteckte_ki_erkennt_verstoesse(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/llm.py", KOPF + "PFAD = '/chat/completions'\n")
    _schreibe(tmp_path, f"{KERN}/ausfuehrer.py", KOPF + "from . import llm\nllm.Gateway()\n")
    assert regeln.keine_versteckte_ki(tmp_path) == []
    _schreibe(tmp_path, f"{KERN}/a.py", KOPF + "from schwabencode_kern import llm\n")
    _schreibe(tmp_path, f"{KERN}/b.py", KOPF + "from .llm import Gateway\n")
    _schreibe(tmp_path, f"{KERN}/c.py", KOPF + "g = Gateway()\n")
    _schreibe(tmp_path, "src/schwabencode_web/d.py", KOPF + "U = base + '/chat/completions'\n")
    _schreibe(tmp_path, "werkzeuge/e.py", "import schwabencode_kern.llm\n")
    gefunden = {v.split(":")[0] for v in regeln.keine_versteckte_ki(tmp_path)}
    assert gefunden == {
        f"{KERN}/a.py",
        f"{KERN}/b.py",
        f"{KERN}/c.py",
        "src/schwabencode_web/d.py",
        "werkzeuge/e.py",
    }


def test_ein_ausfuehrungsweg_erkennt_verstoss(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/ssh.py", KOPF + "import subprocess\n")
    _schreibe(tmp_path, f"{KERN}/a.py", KOPF + "import subprocess\n")
    _schreibe(tmp_path, f"{KERN}/b.py", KOPF + "from subprocess import run\n")
    _schreibe(tmp_path, f"{KERN}/c.py", KOPF + "import os\nos.system('x')\n")
    gefunden = {v.split(":")[0] for v in regeln.ein_ausfuehrungsweg(tmp_path)}
    assert gefunden == {f"{KERN}/a.py", f"{KERN}/b.py", f"{KERN}/c.py"}


def test_keine_infrastruktur_erkennt_adressen_und_hosts(tmp_path: Path) -> None:
    ip = ".".join(["10", "1", "2", "3"])
    host = "git." + "beispiel.net"
    _schreibe(tmp_path, "compose.yml", "services:\n  db:\n    image: reg.beispiel.net/x:1\n")
    _schreibe(tmp_path, "src/ip.py", f"A = '{ip}'\n")
    _schreibe(tmp_path, "src/host.py", f"A = 'https://{host}/api'\n")
    _schreibe(tmp_path, "src/konto.py", f"A = 'dev@{host}'\n")
    schema = "postgres" + "://"
    _schreibe(tmp_path, "src/dienst.py", f"A = '{schema}x@db/x'\n")
    erlaubt = "http" + "://"
    _schreibe(tmp_path, "src/erlaubt.py", f"A = '{erlaubt}localhost/ {erlaubt}example.org/'\n")
    _schreibe(tmp_path, "src/telegram.py", f"A = 'https://{regeln.TELEGRAM_HOST}/bot'\n")
    gefunden = {v.split(":")[0] for v in regeln.keine_infrastruktur(tmp_path)}
    assert gefunden == {"src/ip.py", "src/host.py", "src/konto.py", "src/telegram.py"}


def test_keine_infrastruktur_telegram_nur_in_kanaele(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/kanaele.py", f"A = 'https://{regeln.TELEGRAM_HOST}/bot'\n")
    assert regeln.keine_infrastruktur(tmp_path) == []


TRENNER = "://"
EXT = "ext" + TRENNER
HOST = "host." + "example.com"
OTHER = "other." + "example.com"
EINSTELLUNGEN = "src/schwabencode_web/einstellungen.py"
# Gleiches Pfadende wie EINSTELLUNGEN, aber ein anderer Pfad (Codex 1 auf 522f9ec).
# Die letzten beiden enden auf den vollen Pfad EINSTELLUNGEN (Trennfall, Codex 1 auf efba4e7).
AUSSEN_EINSTELLUNGEN = (
    "tests/schwabencode_web/einstellungen.py",
    "src/alt_schwabencode_web/einstellungen.py",
    "tests/src/schwabencode_web/einstellungen.py",
    "src/a/src/schwabencode_web/einstellungen.py",
)
# Ein einziges String-Token mit dem Pseudo-Host in inneren Anführungszeichen (Codex 1 auf 6602faf).
VERSCHACHTELT = "A = \"vor '" + EXT + "sys.stdout' nach\""


def _literal(wert: str) -> str:
    """Die Zeile `A = '<wert>'`, der Wert als Stringliteral in einfachen Anführungszeichen."""
    return "A = '" + wert + "'"


@pytest.mark.parametrize(
    ("zeile", "erwartet"),
    [
        # Außerhalb von EINSTELLUNGEN meldet jede Form den Host wie vor A1150, auch die Form,
        # die einstellungen.py selbst verwendet.
        pytest.param(_literal(EXT + "sys.stdout"), ["sys.stdout"], id="ext-stdout"),
        pytest.param(_literal(EXT + "sys.stderr"), ["sys.stderr"], id="ext-stderr"),
        pytest.param('A = "' + EXT + 'sys.stdout"', ["sys.stdout"], id="ext-stdout-doppelt"),
        pytest.param(VERSCHACHTELT, ["sys.stdout"], id="verschachtelt"),
        pytest.param("A = " + EXT + "sys.stdout", ["sys.stdout"], id="stdout-ohne-literal"),
        pytest.param('A = "' + EXT + "sys.stdout'", ["sys.stdout"], id="stdout-gemischt"),
        pytest.param(_literal(EXT + "sys.stdout:443"), ["sys.stdout"], id="stdout-port"),
        pytest.param(_literal(EXT + "sys.stdout/p"), ["sys.stdout"], id="stdout-pfad"),
        pytest.param(_literal(EXT + "sys.stderr?q=1"), ["sys.stderr"], id="stderr-query"),
        pytest.param(_literal(EXT + "sys.stdout#f"), ["sys.stdout"], id="stdout-fragment"),
        pytest.param(_literal("_" + EXT + "sys.stdout"), ["sys.stdout"], id="unterstrich-stdout"),
        pytest.param(
            _literal("https" + TRENNER + "localhost/?next=" + EXT + "sys.stdout"),
            ["sys.stdout"],
            id="next-stdout",
        ),
        pytest.param(
            'A = "' + EXT + 'sys.stdout:443" https' + TRENNER + OTHER,
            ["sys.stdout", OTHER],
            id="port-und-host",
        ),
        pytest.param(
            _literal(EXT + "sys.stdout https" + TRENNER + OTHER),
            ["sys.stdout", OTHER],
            id="stdout-und-host",
        ),
        # Alles andere meldet den Host wie vor A1150.
        pytest.param(_literal("cfg" + TRENNER + "handlers.x"), ["handlers.x"], id="cfg"),
        pytest.param(_literal('"cfg' + TRENNER + HOST + '"'), [HOST], id="cfg-host"),
        pytest.param(_literal(" " + EXT + HOST), [HOST], id="leerzeichen-ext-host"),
        pytest.param(
            _literal("https" + TRENNER + "localhost/?next=" + EXT + HOST),
            [HOST],
            id="next-ext-host",
        ),
        pytest.param(_literal("_" + EXT + HOST), [HOST], id="unterstrich-ext-host"),
        pytest.param(_literal("/" + EXT + HOST), [HOST], id="schraegstrich-ext-host"),
        pytest.param(_literal("7" + EXT + HOST), [HOST], id="ziffer-ext-host"),
        pytest.param(_literal("EXT" + TRENNER + HOST), [HOST], id="EXT-host"),
        pytest.param(
            _literal(EXT + "sys.stdout." + "example.com"),
            ["sys.stdout.example.com"],
            id="stdout-mehr",
        ),
        # Meldet zweimal: als URL-Host und als Konto-Host (`_KONTO_HOST`).
        pytest.param(
            _literal(EXT + "user" + "@" + "sys.stdout"),
            ["sys.stdout", "sys.stdout"],
            id="stdout-mit-konto",
        ),
        pytest.param(_literal("-" + EXT + "sys.stdout"), ["sys.stdout"], id="strich-stdout"),
        pytest.param(_literal("/" + EXT + "sys.stdout"), ["sys.stdout"], id="schraegstrich-stdout"),
        pytest.param(_literal("ext :" + "//" + HOST), [], id="leer-im-schema"),
        pytest.param(_literal(EXT + " " + HOST), [], id="leer-vor-host"),
        pytest.param(_literal("https" + TRENNER + "sys.stdout"), ["sys.stdout"], id="https-stdout"),
        pytest.param(_literal("text" + TRENNER + HOST), [HOST], id="text"),
        pytest.param(_literal("myext" + TRENNER + HOST), [HOST], id="myext"),
        pytest.param(
            _literal("https" + TRENNER + "a." + "example.com/" + EXT + "b"),
            ["a.example.com", "b"],
            id="ext-im-pfad",
        ),
    ],
)
def test_keine_infrastruktur_logging_schemata(
    tmp_path: Path, zeile: str, erwartet: list[str]
) -> None:
    """In jeder Datei außer der mit genau dem Pfad `EINSTELLUNGEN` meldet jede Zeile dieselben Hosts
    wie vor A1150, auch `regeln.LOGGING_PSEUDOHOSTS`."""
    _schreibe(tmp_path, "src/protokoll.py", zeile + "\n")
    gefunden = [v.rsplit("Hostname ", 1)[1] for v in regeln.keine_infrastruktur(tmp_path)]
    assert gefunden == erwartet


@pytest.mark.parametrize(
    ("zeile", "erwartet"),
    [
        pytest.param(VERSCHACHTELT, [], id="verschachtelt"),
        pytest.param(_literal(EXT + "sys.stdout"), [], id="ext-stdout"),
        pytest.param(_literal(EXT + "sys.stderr"), [], id="ext-stderr"),
        # Jeder andere Host meldet auch in einstellungen.py.
        pytest.param(
            _literal(EXT + "sys.stdout." + "example.com"),
            ["sys.stdout.example.com"],
            id="stdout-mehr",
        ),
        pytest.param(_literal(EXT + HOST), [HOST], id="ext-host"),
        pytest.param(
            _literal(EXT + "sys.stdout https" + TRENNER + OTHER), [OTHER], id="stdout-und-host"
        ),
    ],
)
def test_keine_infrastruktur_logging_nur_in_einstellungen(
    tmp_path: Path, zeile: str, erwartet: list[str]
) -> None:
    """`regeln.LOGGING_PSEUDOHOSTS` gelten nur in der Datei mit genau dem Pfad `EINSTELLUNGEN` nicht
    als Host (A1150). Die Form der URL zählt nicht."""
    _schreibe(tmp_path, EINSTELLUNGEN, zeile + "\n")
    gefunden = [v.rsplit("Hostname ", 1)[1] for v in regeln.keine_infrastruktur(tmp_path)]
    assert gefunden == erwartet


@pytest.mark.parametrize(
    ("pfad", "zeile", "erwartet"),
    [
        pytest.param(
            AUSSEN_EINSTELLUNGEN[0],
            _literal(EXT + "sys.stdout"),
            ["sys.stdout"],
            id="tests-ext-stdout",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[0],
            VERSCHACHTELT,
            ["sys.stdout"],
            id="tests-verschachtelt",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[1],
            _literal(EXT + "sys.stdout"),
            ["sys.stdout"],
            id="alt-ext-stdout",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[1],
            VERSCHACHTELT,
            ["sys.stdout"],
            id="alt-verschachtelt",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[2],
            _literal(EXT + "sys.stdout"),
            ["sys.stdout"],
            id="tests-src-ext-stdout",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[2],
            VERSCHACHTELT,
            ["sys.stdout"],
            id="tests-src-verschachtelt",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[3],
            _literal(EXT + "sys.stdout"),
            ["sys.stdout"],
            id="src-a-ext-stdout",
        ),
        pytest.param(
            AUSSEN_EINSTELLUNGEN[3],
            VERSCHACHTELT,
            ["sys.stdout"],
            id="src-a-verschachtelt",
        ),
    ],
)
def test_keine_infrastruktur_logging_nur_exakter_pfad(
    tmp_path: Path, pfad: str, zeile: str, erwartet: list[str]
) -> None:
    """Eine Datei mit demselben Pfadende wie `EINSTELLUNGEN`, aber einem anderen Pfad, meldet
    `regeln.LOGGING_PSEUDOHOSTS` wie vor A1150: exakter Pfad, keine Endung (Codex 1 auf 522f9ec)."""
    _schreibe(tmp_path, pfad, zeile + "\n")
    gefunden = [v.rsplit("Hostname ", 1)[1] for v in regeln.keine_infrastruktur(tmp_path)]
    assert gefunden == erwartet


def test_keine_infrastruktur_echte_einstellungen() -> None:
    """Die echte `einstellungen.py` nennt den Pseudo-Host und ergibt trotzdem keinen Verstoß."""
    wurzel = Path(__file__).resolve().parents[2]
    text = (wurzel / EINSTELLUNGEN).read_text(encoding="utf-8")
    assert "sys.stdout" in [h for z in text.splitlines() for h in regeln._URL_HOST.findall(z)]
    verstoesse = regeln.keine_infrastruktur(wurzel)
    assert [v for v in verstoesse if v.startswith(EINSTELLUNGEN + ":")] == []


def test_keine_infrastruktur_prueft_auch_tests(tmp_path: Path) -> None:
    _schreibe(tmp_path, "tests/kern/x.py", "A = '" + ".".join(["192", "0", "2", "1"]) + "'\n")
    assert len(regeln.keine_infrastruktur(tmp_path)) == 1


def test_webhook_ausnahme_ist_die_freigegebene() -> None:
    """Die Gegenproben unten lesen die Hosts aus der Konstante. Dieser Test nagelt sie fest, damit
    eine versehentliche Erweiterung rot wird (Leitstand 14.12.2026, Kalt-Review B–D)."""
    assert regeln.WEBHOOK_HOSTS == frozenset({"hooks.slack.com", "discord.com", "discordapp.com"})
    assert regeln.WEBHOOK_TESTDATEI == "tests/kern/pruefungen/test_geheimnisse.py"


def _webhook_zeilen(hosts: list[str]) -> str:
    return "".join(f"A{i} = 'https://{h}/x'\n" for i, h in enumerate(hosts))


def test_keine_infrastruktur_webhook_ausnahme_nur_fuer_genau_diese_hosts(tmp_path: Path) -> None:
    """Gegenprobe (a), Leitstand 14.12.2026: In der Testdatei der Webhook-Regel bleibt jeder andere
    Host ein Verstoß, auch eine Unter- oder Oberdomäne eines erlaubten Hosts."""
    hosts = sorted(regeln.WEBHOOK_HOSTS)
    andere = [f"x.{h}" for h in hosts] + [f"{h}.x" for h in hosts] + ["slack.com"]
    _schreibe(tmp_path, regeln.WEBHOOK_TESTDATEI, _webhook_zeilen(hosts + andere))
    gefunden = [v.rsplit(" ", 1)[1] for v in regeln.keine_infrastruktur(tmp_path)]
    assert sorted(gefunden) == sorted(andere)


@pytest.mark.parametrize(
    "pfad",
    [
        "tests/kern/pruefungen/test_ergebnis.py",  # andere Testdatei im selben Ordner
        "tests/web/test_geheimnisse.py",  # gleicher Name, anderer Ordner
        "src/tests/kern/pruefungen/test_geheimnisse.py",  # endet nur auf den Pfad
    ],
)
def test_keine_infrastruktur_webhook_hosts_nur_in_der_einen_testdatei(
    tmp_path: Path, pfad: str
) -> None:
    """Gegenprobe (b), Leitstand 14.12.2026: Dieselben Hosts in jeder anderen Datei sind Verstöße,
    in der Testdatei der Webhook-Regel nicht."""
    hosts = sorted(regeln.WEBHOOK_HOSTS)
    _schreibe(tmp_path, regeln.WEBHOOK_TESTDATEI, _webhook_zeilen(hosts))
    _schreibe(tmp_path, pfad, _webhook_zeilen(hosts))
    verstoesse = regeln.keine_infrastruktur(tmp_path)
    assert [v.split(":")[0] for v in verstoesse] == [pfad] * len(hosts)


def test_abhaengigkeiten_erkennt_zu_viel_und_fehlt(tmp_path: Path) -> None:
    liste = "\n".join(sorted(regeln.ERLAUBTE_PAKETE)) + "\n"
    _schreibe(tmp_path, "requirements/basis.in", liste)
    assert regeln.abhaengigkeiten_abschliessend(tmp_path) == []
    _schreibe(tmp_path, "requirements/basis.in", liste + "pydantic>=2\n")
    assert regeln.abhaengigkeiten_abschliessend(tmp_path) == ["zu viel: pydantic"]
    _schreibe(tmp_path, "requirements/basis.in", liste.replace("httpx\n", ""))
    assert regeln.abhaengigkeiten_abschliessend(tmp_path) == ["fehlt: httpx"]


def test_abhaengigkeiten_begruendetes_paket_zaehlt(tmp_path: Path) -> None:
    liste = "\n".join(sorted(regeln.ERLAUBTE_PAKETE)) + "\nnoch-ein-paket[extra]>=1\n"
    _schreibe(tmp_path, "requirements/basis.in", liste)
    zeile = "A1 | 2026-12-07 | 01 §5 | Laufzeit-Abhängigkeit noch_ein_paket | x | y\n"
    _schreibe(tmp_path, "docs/annahmen.md", zeile)
    assert regeln.abhaengigkeiten_abschliessend(tmp_path) == []


def test_forgejo_nur_ueber_client_erkennt_verstoesse(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/forgejo.py", KOPF + "import httpx\nA = 'SC_OAUTH_FORGEJO_URL'\n")
    _schreibe(tmp_path, f"{KERN}/llm.py", KOPF + "import httpx\n")
    _schreibe(
        tmp_path, "src/schwabencode_web/einstellungen.py", KOPF + "A = 'SC_OAUTH_FORGEJO_URL'\n"
    )
    assert regeln.forgejo_nur_ueber_client(tmp_path) == []
    _schreibe(tmp_path, "src/schwabencode_web/ansicht.py", KOPF + "import httpx\n")
    _schreibe(tmp_path, f"{KERN}/a.py", KOPF + "from urllib.request import urlopen\n")
    _schreibe(tmp_path, f"{KERN}/b.py", KOPF + "A = 'SC_OAUTH_FORGEJO_URL'\n")
    gefunden = {v.split(":")[0] for v in regeln.forgejo_nur_ueber_client(tmp_path)}
    assert gefunden == {"src/schwabencode_web/ansicht.py", f"{KERN}/a.py", f"{KERN}/b.py"}


@pytest.mark.parametrize(
    ("datei", "zeile", "erlaubt"),
    [
        (f"{KERN}/pruefungen/geheimnisse.py", "from urllib.parse import unquote, urlsplit", True),
        (f"{KERN}/pruefungen/geheimnisse.py", "from urllib.request import urlopen", False),
        (f"{KERN}/pruefungen/geheimnisse.py", "import urllib.parse", False),
        (f"{KERN}/pruefungen/geheimnisse.py", "from urllib import parse", False),
        (f"{KERN}/pruefungen/geheimnisse.py", "import urllib", False),
        (f"{KERN}/pruefungen/andere.py", "from urllib.parse import unquote", False),
        (f"{KERN}/geheimnisse.py", "from urllib.parse import unquote", False),
    ],
)
def test_urllib_parse_nur_in_geheimnisse(
    tmp_path: Path, datei: str, zeile: str, erlaubt: bool
) -> None:
    """Codex 17 (A884): Nur `from urllib.parse import …`, nur in pruefungen/geheimnisse.py."""
    _schreibe(tmp_path, datei, KOPF + zeile + "\n")
    assert (regeln.forgejo_nur_ueber_client(tmp_path) == []) is erlaubt


def test_forgejo_nur_ueber_client_laesst_basis_url_lesen(tmp_path: Path) -> None:
    _schreibe(tmp_path, "src/schwabencode_web/ansicht.py", KOPF + "x = verbindung['basis_url']\n")
    assert regeln.forgejo_nur_ueber_client(tmp_path) == []


def test_lizenzkopf_erkennt_fehlenden_kopf(tmp_path: Path) -> None:
    _schreibe(tmp_path, f"{KERN}/ok.py", KOPF + "x = 1\n")
    _schreibe(tmp_path, f"{KERN}/leer.py", "")
    _schreibe(tmp_path, f"{KERN}/zweite.py", "\n" + KOPF)
    _schreibe(tmp_path, f"{KERN}/falsch.py", "# SPDX-License-Identifier: MIT\n")
    gefunden = set(regeln.lizenzkopf(tmp_path))
    assert gefunden == {f"{KERN}/leer.py", f"{KERN}/zweite.py", f"{KERN}/falsch.py"}


WEB = "src/schwabencode_web"
ANSICHT = KOPF + "def view(v):\n    return geheimnisse_lesen(v)\n"
EINTRAG = ("ansicht", "view", "vorbestehend", "T-023")


def _stellen_lauf(wurzel: Path, ansicht: str, *liste: tuple[str, str, str, str]) -> list[str]:
    _schreibe(wurzel, f"{WEB}/ansicht.py", ansicht)
    _schreibe(wurzel, f"{WEB}/tasks.py", KOPF + "x = 1\n")  # zwei Zeilen
    return regeln.entschluesselungsstellen(wurzel, liste)


def test_entschluesselungsstellen_neue_stelle_und_eintrag_ohne_stelle(tmp_path: Path) -> None:
    assert _stellen_lauf(tmp_path, ANSICHT) == ["ansicht.view: neue Stelle"]  # (i)
    ohne = KOPF + "def view(v):\n    return v\n"
    assert _stellen_lauf(tmp_path, ohne, EINTRAG) == ["ansicht.view: Eintrag ohne Stelle"]  # (ii)


def test_entschluesselungsstellen_gegenprobe_gruen(tmp_path: Path) -> None:  # (v)
    assert _stellen_lauf(tmp_path, ANSICHT, EINTRAG) == []
    zwei = ("ansicht", "view", "vorbestehend", "T-023, T-029")
    assert _stellen_lauf(tmp_path, ANSICHT, zwei) == []
    assert _stellen_lauf(tmp_path, ANSICHT, ("ansicht", "view", "Worker", "tasks.py:2")) == []
    ausnahme = ("ansicht", "view", "Ausnahme 01:180", "Nutzer.oauth_token")
    assert _stellen_lauf(tmp_path, ANSICHT, ausnahme) == []


def test_entschluesselungsstellen_zaehlt_nur_benutzte_namen_und_as(tmp_path: Path) -> None:
    code = KOPF + (
        "from m import zugang_fuer\n"  # reiner Import ohne `as` zählt nicht
        "from m import git_zugang as g\n"
        "def forgejo_fuer():\n    pass\n"  # Definitionsname zählt nicht
        "class K:\n    def f(self, entschluesseln):\n"
        "        return self.oauth_token_lesen(geheimnisse_lesen=1)\n"
    )
    _schreibe(tmp_path, f"{WEB}/app/migrations/0001.py", ANSICHT)  # Migrationen sind ausgenommen
    assert _stellen_lauf(tmp_path, code) == [
        "ansicht.<modul>: neue Stelle",
        "ansicht.K.f: neue Stelle",
    ]


@pytest.mark.parametrize("beleg", ["tasks.py", "tasks.py:3", "fehlt.py:1"])  # (iii)
def test_entschluesselungsstellen_worker_braucht_datei_zeile(tmp_path: Path, beleg: str) -> None:
    gefunden = _stellen_lauf(tmp_path, ANSICHT, ("ansicht", "view", "Worker", beleg))
    assert gefunden == [f"ansicht.view: Worker ohne gültiges Datei:Zeile ({beleg!r})"]


@pytest.mark.parametrize("kennung", ["T-999", "T-W6", "OFFEN-W6"])  # (iv), (iv-b), (iv-c)
def test_entschluesselungsstellen_nur_bekannte_kennungen(tmp_path: Path, kennung: str) -> None:
    gefunden = _stellen_lauf(tmp_path, ANSICHT, ("ansicht", "view", "vorbestehend", kennung))
    assert gefunden == [f"ansicht.view: Kennung {kennung!r} nicht erlaubt"]


def test_entschluesselungsstellen_unbekannte_art(tmp_path: Path) -> None:
    gefunden = _stellen_lauf(tmp_path, ANSICHT, ("ansicht", "view", "Sonstige", "T-023"))
    assert gefunden == ["ansicht.view: Art 'Sonstige' nicht erlaubt"]
