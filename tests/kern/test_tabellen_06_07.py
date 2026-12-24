"""Tabellen aus 06 §1 (LLM-Gateway) und 07 §2 (git im Worker) als Zeilenfälle.

Jede Zeile der Spec-Tabelle hat mindestens einen Fall mit der Kennung `zNN-…`. Die Erwartung wird
aus den Zellen der Zeile gelesen (Feld der Anfrage, Zahlen, Fehlertext, git-Aufruf), nicht ein
zweites Mal abgeschrieben. Eine neue Zeile ohne Prüfzweig macht ihren Fall rot.
"""

import json
import re
import shlex
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from schwabencode_kern import git as git_modul
from schwabencode_kern.git import (
    Commit,
    GitFehler,
    buendel_einspielen,
    buendel_erzeugen,
    datei_lesen,
    diff,
    fern_pruefen,
    geaenderte_dateien,
    hauptzweig_buendel,
    hochladen,
    ist_vorfahre,
    letzte_commits,
    spiegel_aktualisieren,
    suchen,
    zweig_abholen,
    zweig_anlegen,
)
from schwabencode_kern.llm import AnbieterFehler
from tests.hilfen.spec_tabelle import Zeile, faelle, zeile_id, zeilen
from tests.hilfen.uhr import FestUhr
from tests.kern.test_ausfuehrer import (
    GUT,
    SCHEMA,
    Skript,
    _anfragen,
    _d,
    _gateway,
    _lauf,
    _ok,
)
from tests.kern.test_git import Welt, roh, stand, welt  # noqa: F401 (Fixtures)

SPEC_06 = "06-llm-und-arbeitsschleife.md"
SPEC_07 = "07-arbeitsplatz.md"

# ----------------------------------------------------------------------------------------------
# 06 §1, Tabelle 1: schema_modus (3 Zeilen)

T1 = "### Aufruf"
SCHEMA_PLATZHALTER = "@@SCHEMA@@"


def _fuellen(wert: Any, schema: dict[str, Any]) -> Any:
    if wert == SCHEMA_PLATZHALTER:
        return schema
    if isinstance(wert, dict):
        return {k: _fuellen(v, schema) for k, v in wert.items()}
    return wert


@pytest.mark.parametrize("zeile", faelle(SPEC_06, T1))
def test_schema_modus(zeile: Zeile) -> None:
    modus = zeile.name
    feld = zeile.zellen[1]
    gesehen: list[dict[str, Any]] = []

    def handler(anfrage: httpx.Request) -> httpx.Response:
        gesehen.append(json.loads(anfrage.content))
        return _ok()

    _anfragen(_gateway(handler, schema_modus=modus))  # type: ignore[arg-type]
    koerper = gesehen[0]
    nachrichten = koerper["messages"]

    treffer = re.search(r"response_format = (\{.*\})`", feld)
    if treffer is None:
        # „kein response_format“
        assert feld.startswith("kein")
        assert "response_format" not in koerper
    else:
        vorlage = json.loads(treffer.group(1).replace("<Schema>", f'"{SCHEMA_PLATZHALTER}"'))
        assert koerper["response_format"] == _fuellen(vorlage, SCHEMA)

    schema_text = json.dumps(SCHEMA, ensure_ascii=False, sort_keys=True)
    if "am Ende der Systemnachricht" in feld:
        assert nachrichten[0]["role"] == "system"
        assert nachrichten[0]["content"].startswith("System\n\n")
        assert nachrichten[0]["content"].endswith(schema_text)
    else:
        # Im Modus json_schema bleibt die Systemnachricht unverändert.
        assert nachrichten[0]["content"] == "System"
    assert nachrichten[-1] == {"role": "user", "content": "Nutzer"}


# ----------------------------------------------------------------------------------------------
# 06 §1, Tabelle 2: Fehlerfälle (3 Zeilen)

T2 = "### Fehlerbehandlung"
ZEILEN_T2 = {z.nr: z for z in zeilen(SPEC_06, T2)}

# (Zeile, Art des Fehlers): Fälle je Zeile, die Kennung beginnt mit zNN
_NETZ = ["verbindung", "zeitlimit", "status-500", "status-503", "status-429"]
_VIER = [400, 401, 403, 404, 422]


def _fehlerfaelle() -> list[object]:
    ergebnis: list[object] = []
    for art in _NETZ:
        ergebnis.append(pytest.param(ZEILEN_T2[1], art, id=zeile_id(ZEILEN_T2[1], art)))
    for status in _VIER:
        ergebnis.append(
            pytest.param(ZEILEN_T2[2], f"status-{status}", id=zeile_id(ZEILEN_T2[2], str(status)))
        )
    ergebnis.append(pytest.param(ZEILEN_T2[3], "length", id=zeile_id(ZEILEN_T2[3], "length")))
    belegt = {p.values[0].nr for p in ergebnis if hasattr(p, "values")}  # type: ignore[attr-defined]
    fehlend = sorted(set(ZEILEN_T2) - belegt)
    assert not fehlend, f"Zeilen der Fehlertabelle ohne Fall: {fehlend}"
    return ergebnis


def _fehler_netz(zeile: Zeile, art: str) -> None:
    zelle = zeile.zellen[1]
    versuche = int(re.search(r"(\d+) Versuche", zelle).group(1))  # type: ignore[union-attr]
    abstaende = [float(x) for x in re.findall(r"(\d+) s", zelle)]
    assert len(abstaende) == versuche
    uhr = FestUhr()
    aufrufe: list[int] = []

    def handler(anfrage: httpx.Request) -> httpx.Response:
        aufrufe.append(1)
        if art == "verbindung":
            raise httpx.ConnectError("weg")
        if art == "zeitlimit":
            raise httpx.ReadTimeout("langsam")
        return httpx.Response(int(art.removeprefix("status-")), text="nein")

    with pytest.raises(AnbieterFehler):
        _anfragen(_gateway(handler, uhr))
    assert uhr.geschlafen == abstaende
    assert len(aufrufe) == versuche + 1  # der erste Versuch und die Wiederholungen
    # Hilft eine Wiederholung, gibt es keine Ausnahme.
    uhr2 = FestUhr()
    zaehler = iter(range(versuche))

    def handler2(anfrage: httpx.Request) -> httpx.Response:
        if next(zaehler, None) is not None:
            return handler(anfrage)
        return _ok("da")

    assert _anfragen(_gateway(handler2, uhr2)).text == "da"
    assert uhr2.geschlafen == abstaende


def _fehler_4xx(zeile: Zeile, art: str) -> None:
    status = int(art.removeprefix("status-"))
    grenze = int(re.search(r"(\d+) Zeichen", zeile.zellen[1]).group(1))  # type: ignore[union-attr]
    uhr = FestUhr()
    aufrufe: list[int] = []

    def handler(anfrage: httpx.Request) -> httpx.Response:
        aufrufe.append(1)
        return httpx.Response(status, text="e" * (grenze + 500))

    with pytest.raises(AnbieterFehler) as fehler:
        _anfragen(_gateway(handler, uhr))
    assert len(aufrufe) == 1 and uhr.geschlafen == []  # sofort, ohne Wiederholung
    assert str(fehler.value) == f"Status {status}: " + "e" * grenze


def _fehler_laenge(zeile: Zeile, art: str) -> None:
    zelle = zeile.zellen[1]
    grund = re.search(r'abbruchgrund = "([^"]+)"', zelle).group(1)  # type: ignore[union-attr]
    hinweis = re.search(r"„([^“]+)“", zelle).group(1)  # type: ignore[union-attr]
    assert art == "length"
    antwort = _anfragen(_gateway(lambda r: _ok("{", grund="length")))
    assert antwort.abbruchgrund == grund
    # Der Ausführer wertet das wie eine ungültige Ausgabe, auch wenn der Text zufällig gültig ist.
    from schwabencode_kern.llm import Antwort

    gw = Skript(FestUhr(), Antwort(json.dumps(GUT), 10, 5, 0, grund), json.dumps(GUT))
    assert _lauf(_d(), gw).ausgabe == GUT
    assert len(gw.aufrufe) == 2
    assert hinweis in gw.aufrufe[1]["nachrichten"][-1].inhalt


@pytest.mark.parametrize(("zeile", "art"), _fehlerfaelle())
def test_fehlerfaelle(zeile: Zeile, art: str) -> None:
    pruefer: dict[int, Callable[[Zeile, str], None]] = {
        1: _fehler_netz,
        2: _fehler_4xx,
        3: _fehler_laenge,
    }
    pruefer[zeile.nr](zeile, art)


# ----------------------------------------------------------------------------------------------
# 07 §2: git im Worker (14 Zeilen)

T_GIT = "## 2. git im Worker"
# Die Spec nennt `sinngemäß`: wo der Code bewusst anders ruft, steht das hier mit Grund.
SINNGEMAESS = {
    # Die Adresse kommt über `git config`, damit eine geänderte Adresse nachgezogen wird.
    "git remote add origin <url>": ["config", "remote.origin.url", "<url>"],
    # Beim Einrichten gibt es noch keinen Spiegel und damit kein `origin`: die Adresse steht da.
    "git ls-remote --heads origin": ["ls-remote", "--heads", "<url>"],
}


class Aufzeichnung:
    def __init__(self) -> None:
        self.aufrufe: list[list[str]] = []


@pytest.fixture
def aufzeichnung(monkeypatch: pytest.MonkeyPatch) -> Aufzeichnung:
    """Zeichnet die Argumente jedes git-Aufrufs auf und lässt ihn echt laufen."""
    protokoll = Aufzeichnung()
    echt = git_modul._lauf

    def lauf(zugang: Any, argumente: list[str], **kw: Any) -> Any:
        protokoll.aufrufe.append(list(argumente))
        return echt(zugang, argumente, **kw)

    monkeypatch.setattr(git_modul, "_lauf", lauf)
    return protokoll


def _spec_aufrufe(zeile: Zeile) -> list[list[str]]:
    """Die `git …`-Aufrufe aus der Aufrufzelle der Zeile, ohne das Wort git."""
    spannen = [s for s in re.findall(r"`([^`]+)`", zeile.zellen[1]) if s.startswith("git ")]
    ergebnis = []
    for spanne in spannen:
        ersatz = SINNGEMAESS.get(spanne)
        ergebnis.append(ersatz if ersatz is not None else shlex.split(spanne)[1:])
    return ergebnis


def _passt(muster: list[str], aufruf: list[str], platzhalter: set[str]) -> bool:
    """Alle Wörter des Musters kommen in dieser Reihenfolge im Aufruf vor."""
    rest = iter(aufruf)
    for wort in muster:
        regex = re.escape(wort)
        regex = re.sub(r"<[^>]+>", ".+", regex.replace("\\<", "<").replace("\\>", ">"))
        if wort in platzhalter:
            regex = ".+"
        if not any(re.fullmatch(regex, a, re.DOTALL) for a in rest):
            return False
    return True


def _aufrufe_pruefen(zeile: Zeile, aufzeichnung: Aufzeichnung) -> None:
    klammer = re.search(r"\(([^)]*)\)", zeile.zellen[0])
    namen = {n.strip() for n in klammer.group(1).split(",")} if klammer else set()
    muster = _spec_aufrufe(zeile)
    assert muster, f"Zeile {zeile.nr} nennt keinen git-Aufruf"
    for m in muster:
        assert any(_passt(m, a, namen) for a in aufzeichnung.aufrufe), (
            f"kein Aufruf passt zu {m}: {aufzeichnung.aufrufe}"
        )


def _funktion(zeile: Zeile) -> str:
    return zeile.name.split("(")[0]


# --- je Zeile das Verhalten --------------------------------------------------------------------


def _z_spiegel_aktualisieren(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    spiegel_aktualisieren(w.zugang)
    # nacktes Repository, Zweige unter refs/remotes/origin/
    assert (w.zugang.spiegel / "HEAD").is_file() and not (w.zugang.spiegel / ".git").exists()
    assert w.spiegel_ref("refs/remotes/origin/main") == c1
    # Arbeitszweige bleiben vom Abruf unberührt, auch wenn sie in Forgejo fehlen.
    zweig_anlegen(w.zugang, "aufgabe-1", c1)
    c2 = w.commit("b.txt", "2")
    spiegel_aktualisieren(w.zugang)
    assert w.spiegel_ref("refs/heads/aufgabe-1") == c1
    assert w.spiegel_ref("refs/remotes/origin/main") == c2
    # Fehlt der Arbeitszweig einer laufenden Aufgabe, entsteht er aus origin.
    w.neuer_zweig("aufgabe-2", c1)
    c3 = w.commit("c.txt", "3", zweig="aufgabe-2")
    spiegel_aktualisieren(w.zugang, ["aufgabe-2"])
    assert w.spiegel_ref("refs/heads/aufgabe-2") == c3


def _z_letzte_commits(w: Welt) -> None:
    a1 = w.commit("a.txt", "1", nachricht="erste a")
    w.commit("b.txt", "1", nachricht="erste b")
    a2 = w.commit("a.txt", "2", nachricht="zweite a")
    w.neuer_zweig("andere", a2)
    w.commit("a.txt", "3", zweig="andere", nachricht="nur im anderen Zweig")
    spiegel_aktualisieren(w.zugang)
    assert letzte_commits(w.zugang, "a.txt", 20) == [
        Commit(a2, "zweite a"),
        Commit(a1, "erste a"),
    ]
    assert letzte_commits(w.zugang, "a.txt", 1) == [Commit(a2, "zweite a")]


def _z_fern_pruefen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    assert fern_pruefen(w.zugang) == {"main": c1}
    assert not w.zugang.spiegel.exists()  # läuft vor dem Spiegel


def _z_zweig_abholen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    w.neuer_zweig("aufgabe", c1)
    c2 = w.commit("b.txt", "2", zweig="aufgabe")
    spiegel_aktualisieren(w.zugang)
    zweig_anlegen(w.zugang, "aufgabe", c1)
    zweig_abholen(w.zugang, "aufgabe", c1)
    assert w.spiegel_ref("refs/heads/aufgabe") == c2
    # Ein Stand, der weder vom bisherigen Kopf noch von basis_commit abstammt, wird abgelehnt.
    roh(w.arbeit, "checkout", "-q", "--orphan", "fremd")
    roh(w.arbeit, "rm", "-rfq", ".")
    w.commit("x.txt", "fremd", zweig="fremd")
    roh(w.arbeit, "branch", "-f", "aufgabe", "fremd")
    roh(w.arbeit, "push", "-q", "--force", "origin", "aufgabe")
    spiegel_aktualisieren(w.zugang)
    with pytest.raises(GitFehler):
        zweig_abholen(w.zugang, "aufgabe", c1)
    assert w.spiegel_ref("refs/heads/aufgabe") == c2


def _z_datei_lesen(w: Welt) -> None:
    c1 = w.commit("sub/a.txt", "alt\n")
    c2 = w.commit("sub/a.txt", "neu\n")
    spiegel_aktualisieren(w.zugang)
    assert datei_lesen(w.zugang, c1, "sub/a.txt") == b"alt\n"
    assert datei_lesen(w.zugang, c2, "sub/a.txt") == b"neu\n"


def _z_suchen(w: Welt) -> None:
    c = w.commit("a.py", "x = 1\nFund.Hier\naXb\n")
    spiegel_aktualisieren(w.zugang)
    assert [(t.datei, t.zeile, t.text) for t in suchen(w.zugang, c, "FUND.hier", ".")] == [
        ("a.py", 2, "Fund.Hier")
    ]
    assert suchen(w.zugang, c, "a.x", ".") == []  # -F: der Punkt ist kein Platzhalter


def _z_diff(w: Welt) -> None:
    basis = w.commit("a.txt", "eins\n")
    kopf = w.commit("a.txt", "zwei\n")
    spiegel_aktualisieren(w.zugang)
    text = diff(w.zugang, basis, kopf)
    assert "-eins" in text and "+zwei" in text and "\x1b" not in text
    assert "@@ -1 +1 @@" in text


def _z_geaenderte_dateien(w: Welt) -> None:
    w.commit("mod.txt", "1\n")
    w.commit("del.txt", "1\n")
    basis = w.commit("keep.txt", "1\n")
    w.commit("mod.txt", "2\n")
    roh(w.arbeit, "rm", "-q", "del.txt")
    kopf = w.commit("neu.txt", "1\n")
    spiegel_aktualisieren(w.zugang)
    assert sorted(geaenderte_dateien(w.zugang, basis, kopf)) == [
        ("A", "neu.txt"),
        ("D", "del.txt"),
        ("M", "mod.txt"),
    ]


def _z_zweig_anlegen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    c2 = w.commit("b.txt", "2")
    spiegel_aktualisieren(w.zugang)
    assert zweig_anlegen(w.zugang, "aufgabe", c1) is True
    assert zweig_anlegen(w.zugang, "aufgabe", c2) is False  # existiert schon: unverändert
    assert w.spiegel_ref("refs/heads/aufgabe") == c1


def _z_hochladen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    spiegel_aktualisieren(w.zugang)
    zweig_anlegen(w.zugang, "aufgabe", c1)
    hochladen(w.zugang, "aufgabe")
    assert roh(w.fern, "rev-parse", "refs/heads/aufgabe") == c1
    # Nie mit Zwang: steht der Ursprung weiter, scheitert der Push und ändert nichts.
    w.neuer_zweig("weiter", c1)
    voraus = w.commit("b.txt", "2", zweig="weiter")
    zweig_anlegen(w.zugang, "weiter", c1)
    with pytest.raises(GitFehler):
        hochladen(w.zugang, "weiter")
    assert roh(w.fern, "rev-parse", "refs/heads/weiter") == voraus


def _z_ist_vorfahre(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    c2 = w.commit("b.txt", "2")
    spiegel_aktualisieren(w.zugang)
    assert ist_vorfahre(w.zugang, c1, c2) is True
    assert ist_vorfahre(w.zugang, c2, c1) is False


def _koepfe(w: Welt, buendel: bytes) -> str:
    datei = w.ordner / "pruef.bundle"
    datei.write_bytes(buendel)
    return roh(w.ordner, "bundle", "list-heads", str(datei))


def _z_hauptzweig_buendel(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    spiegel_aktualisieren(w.zugang)
    assert _koepfe(w, hauptzweig_buendel(w.zugang)) == f"{c1} refs/remotes/origin/main"


def _z_buendel_erzeugen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    spiegel_aktualisieren(w.zugang)
    zweig_anlegen(w.zugang, "aufgabe", c1)
    assert _koepfe(w, buendel_erzeugen(w.zugang, "aufgabe")) == f"{c1} refs/heads/aufgabe"


def _z_buendel_einspielen(w: Welt) -> None:
    c1 = w.commit("a.txt", "1")
    w.neuer_zweig("aufgabe", c1)
    c2 = w.commit("b.txt", "2", zweig="aufgabe")
    spiegel_aktualisieren(w.zugang)
    zweig_anlegen(w.zugang, "aufgabe", c1)
    datei = w.ordner / "rueck.bundle"
    roh(w.arbeit, "bundle", "create", str(datei), f"{c1}..aufgabe")
    buendel_einspielen(w.zugang, datei.read_bytes(), "aufgabe")
    assert w.spiegel_ref("refs/heads/aufgabe") == c2


PRUEFER: dict[str, Callable[[Welt], None]] = {
    "hauptzweig_buendel": _z_hauptzweig_buendel,
    "buendel_erzeugen": _z_buendel_erzeugen,
    "buendel_einspielen": _z_buendel_einspielen,
    "spiegel_aktualisieren": _z_spiegel_aktualisieren,
    "letzte_commits": _z_letzte_commits,
    "fern_pruefen": _z_fern_pruefen,
    "zweig_abholen": _z_zweig_abholen,
    "datei_lesen": _z_datei_lesen,
    "suchen": _z_suchen,
    "diff": _z_diff,
    "geaenderte_dateien": _z_geaenderte_dateien,
    "zweig_anlegen": _z_zweig_anlegen,
    "hochladen": _z_hochladen,
    "ist_vorfahre": _z_ist_vorfahre,
}


@pytest.mark.parametrize("zeile", faelle(SPEC_07, T_GIT))
def test_git_im_worker(zeile: Zeile, welt: Welt, aufzeichnung: Aufzeichnung) -> None:  # noqa: F811
    name = _funktion(zeile)
    assert hasattr(git_modul, name), f"{name} fehlt in git.py"
    PRUEFER[name](welt)
    _aufrufe_pruefen(zeile, aufzeichnung)
