# SPDX-License-Identifier: EUPL-1.2
"""Ausgehender Text wird nur über `geheimnisse.kuerzen_geschwaerzt` gekürzt (K9, K9b, A761, A821).

Gesucht werden in `src/` per AST Kürzungen außerhalb dieser Funktion:
- Slices `x[:G]`, `x[-G:]` und `x[len(x) - G:]`, auch `x[max(0, len(x) - G):]`, deren Grenze G
  eine Ganzzahl ab 50, ein GROSS-Name, der Name bzw. das Attribut `grenze` oder ein Ausdruck
  damit ist; dazu `del x[G:]`;
- Präzision in f-Strings (`f"{x:.300s}"`, `f"{x:1.300}"`, `f"{x:.{GRENZE}}"`) und im %-Format
  (`"%.300s" % x`, `"%(t).300s" % d`) ab 50. Das %-Format hat keinen AST: Die Konstante wird per
  AST gefunden, ihr Inhalt per Regex gelesen (A822);
- Aufrufe der Kürzhelfer `_kuerzen`, `kuerzen`, `kurz` und `shorten` (auch `textwrap.shorten`).
  Ein Helfer dieses Namens, der in `src` definiert ist und `kuerzen_geschwaerzt` aufruft, ist
  erlaubt; definiert eine Datei den Namen selbst, gilt ihre eigene Definition.

Keine Kürzung ist eine Teilung: `x[:G]` und `x[G:]` in derselben Funktion zeigen alles. Eine
Mustersuche mit `endpos` (`muster.search(text, 0, G)`) schneidet keinen Text (A823).

„Ausgehender Text“ lässt sich syntaktisch nicht entscheiden. Was bleibt, steht mit tragendem
Grund in `AUSNAHMEN` (Leitstand-Entscheidung 13.12. zu A821): Listen, deren jedes Element vorher
geschwärzt ist, und der Byte-Puffer von ssh. Jede Ausnahme nennt ihre Funktion und die Zahl ihrer
Fundstellen. Eine neue Kürzung in derselben Funktion ist darum ebenso rot wie eine Ausnahme, die
nichts mehr findet.

Grenze der Zusicherung (A761): Slices mit einer anderen kleingeschriebenen Grenze
(`text[:gezeigt]`, `block[:maximum]`), Slices mit beiden Grenzen und umbenannte Helfer
(`from textwrap import shorten as s`) sieht der Test nicht.
"""

import ast
import re
import string
from collections import Counter
from pathlib import Path
from typing import NamedTuple

WURZEL = Path(__file__).resolve().parents[2]
ERLAUBT = ("src/schwabencode_kern/pruefungen/geheimnisse.py", "kuerzen_geschwaerzt")
DIE_EINE = ERLAUBT[1]
HELFER = {"_kuerzen", "kuerzen", "kurz", "shorten"}
KLEINSTE_GRENZE = 50  # darunter: Kurz-SHA, Präfixe, Hash-Stücke, keine Textkürzung
_PROZENT = re.compile(r"%(?:\([^)]*\))?[-#0 +]*\d*\.(\d+)s")
# Format-Spec eines f-Strings, Präzision für Text: [[fill]align][sign][z][#][0][width][,_].prec[s]
_FORMAT = re.compile(r"^(?:.?[<>=^])?[-+ ]?z?#?0?(?:\d*|\{\})[,_]?\.(\d+|\{\})s?$")

LISTE = "Liste von Einträgen: kein Element wird geschnitten, jedes ausgegebene bleibt ganz; "
SSH = (
    "Byte→Zeichen-Grenze, Schnitt im Original, angeschnittene Spannen fallen weg "
    "(ssh._ohne_angeschnittenes; A821, A831, Tests test_ssh_geheimnis_an_der_puffergrenze, "
    "test_ssh_kontextwort_hinter_dem_schnitt)"
)

KURZTITEL = (
    "Slug eines vorher ganz geschwärzten Titels (kette.kurztitel, schwaerzen mit bekannt); den "
    "Slug noch einmal zu schwärzen erzeugt Muster, die im Titel nicht stehen (OFFEN an BV, A821)"
)

K = "src/schwabencode_kern/"
W = "src/schwabencode_web/"


class Fund(NamedTuple):
    datei: str
    funktion: str
    ausdruck: str
    zeile: int

    @property
    def schluessel(self) -> tuple[str, str, str]:
        return (self.datei, self.funktion, self.ausdruck)


# (Datei, umgebende Funktion, Ausdruck) -> (Zahl der Fundstellen, Grund).
AUSNAHMEN: dict[tuple[str, str, str], tuple[int, str]] = {
    (K + "befund.py", "pruefung_ausfuehren", "gefunden[:MAX_TREFFER]"): (
        1,
        LISTE + "jeder Pfad geschwärzt im selben Ausdruck (befund.pruefung_ausfuehren)",
    ),
    (K + "befund.py", "pruefung_ausfuehren", "zeilen[:MAX_TREFFER]"): (
        1,
        LISTE + "jede Trefferzeile geschwärzt beim Bilden (befund.pruefung_ausfuehren)",
    ),
    (
        K + "paket.py",  # B6: aus messung/messen.py verschoben, auch für die Prüfkette
        "namen_aus_diff",
        "[schwaerzen(n) for n in dict.fromkeys((n for n in namen if len(n) >= 3))][:MAX_NAMEN]",
    ): (1, LISTE + "jeder Name geschwärzt im selben Ausdruck"),
    (K + "messung/bericht.py", "_meiste_fehlalarme", "geordnet[:MEISTE_FEHLALARME]"): (
        1,
        LISTE + "Prüfart aus fester Menge, Zahl, Fallkennung geschwärzt im selben Ausdruck",
    ),
    (K + "kette.py", "kurztitel", "rein[:KURZTITEL_MAX]"): (
        1,
        KURZTITEL,
    ),
    (K + "ssh.py", "_ausgabe_text", "roh[:AUSGABE_GRENZE]"): (1, SSH),
    (K + "ssh.py", "lesen", "block[:AUSGABE_GRENZE + 1 - len(behalten)]"): (1, SSH),
    (K + "ssh.py", "prozess_roh", "del ausgabe[grenze:]"): (
        1,
        SSH + "; stdout ist ein Byte-Bündel mit dem Vermerk `abgeschnitten`, kein Text",
    ),
}


def _ist_grenze(knoten: ast.expr | None) -> bool:
    if knoten is None:
        return False
    for teil in ast.walk(knoten):
        if isinstance(teil, ast.Constant) and type(teil.value) is int:
            if teil.value >= KLEINSTE_GRENZE:
                return True
        name = teil.id if isinstance(teil, ast.Name) else getattr(teil, "attr", None)
        if isinstance(name, str) and (name.lstrip("_").isupper() or name == "grenze"):
            return True
    return False


def _von_hinten(untere: ast.expr) -> bool:
    """`-G`, `len(x) - G` und dasselbe in einem Aufruf, etwa `max(0, len(x) - G)`."""
    if isinstance(untere, ast.UnaryOp) and isinstance(untere.op, ast.USub):
        return _ist_grenze(untere)
    return any(
        isinstance(t, ast.BinOp)
        and isinstance(t.op, ast.Sub)
        and isinstance(t.left, ast.Call)
        and getattr(t.left.func, "id", None) == "len"
        and _ist_grenze(t.right)
        for t in ast.walk(untere)
    )


def _praezision_fstring(spec: ast.JoinedStr) -> bool:
    teile: list[str] = []
    verschachtelt: list[ast.expr] = []
    for t in spec.values:
        if isinstance(t, ast.Constant):
            teile.append(str(t.value))
        elif isinstance(t, ast.FormattedValue):
            teile.append("{}")
            verschachtelt.append(t.value)
    m = _FORMAT.match("".join(teile))
    if m is None:
        return False
    if m.group(1) == "{}":
        return _ist_grenze(verschachtelt[-1])
    return int(m.group(1)) >= KLEINSTE_GRENZE


def _praezision_prozent(text: str) -> bool:
    return any(int(m.group(1)) >= KLEINSTE_GRENZE for m in _PROZENT.finditer(text))


def _name(f: ast.expr) -> str | None:
    return f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)


def _ist_null(knoten: ast.expr | None) -> bool:
    return knoten is None or (isinstance(knoten, ast.Constant) and knoten.value == 0)


def _konstanter_text(knoten: ast.expr) -> str | None:
    """Eine Stringkonstante, auch als erstes Argument eines Aufrufs (`_("…%(f).300s")`)."""
    if isinstance(knoten, ast.Call) and knoten.args:
        knoten = knoten.args[0]
    if isinstance(knoten, ast.Constant) and isinstance(knoten.value, str):
        return knoten.value
    return None


def _praezision_format(vorlage: str) -> bool:
    """`"{:.300}".format(t)`: die Format-Specs der Ersetzungsfelder."""
    try:
        felder = list(string.Formatter().parse(vorlage))
    except ValueError:
        return False
    return any(
        spec
        and (m := _FORMAT.match(spec)) is not None
        and m.group(1) != "{}"
        and int(m.group(1)) >= KLEINSTE_GRENZE
        for _, _, spec, _ in felder
    )


def _ist_kuerzung(knoten: ast.AST, sicher: set[str]) -> bool:
    if isinstance(knoten, ast.Subscript) and isinstance(knoten.slice, ast.Slice):
        s = knoten.slice
        if s.step is not None:
            return False
        if _ist_null(s.lower):
            return _ist_grenze(s.upper)
        return s.upper is None and s.lower is not None and _von_hinten(s.lower)
    if isinstance(knoten, ast.Delete):
        return any(
            isinstance(z, ast.Subscript)
            and isinstance(z.slice, ast.Slice)
            and z.slice.upper is None
            and z.slice.step is None
            and _ist_grenze(z.slice.lower)
            for z in knoten.targets
        )
    if isinstance(knoten, ast.Call):
        f = knoten.func
        name = _name(f)
        if isinstance(f, ast.Attribute) and name == "format":
            vorlage = _konstanter_text(f.value)
            return vorlage is not None and _praezision_format(vorlage)
        if isinstance(f, ast.Name) and name == "format" and len(knoten.args) == 2:
            spec = _konstanter_text(knoten.args[1])
            return spec is not None and _praezision_format("{:" + spec + "}")
        aus_textwrap = isinstance(f, ast.Attribute) and getattr(f.value, "id", None) == "textwrap"
        return name in HELFER and (name not in sicher or aus_textwrap)
    if isinstance(knoten, ast.FormattedValue) and isinstance(knoten.format_spec, ast.JoinedStr):
        return _praezision_fstring(knoten.format_spec)
    if isinstance(knoten, ast.BinOp) and isinstance(knoten.op, ast.Mod):
        vorlage = _konstanter_text(knoten.left)
        return vorlage is not None and _praezision_prozent(vorlage)
    return False


def _ausdruck(knoten: ast.AST) -> str:
    if isinstance(knoten, ast.Call):
        return ast.unparse(knoten.func)
    if isinstance(knoten, ast.FormattedValue):
        return ast.unparse(ast.JoinedStr(values=[knoten]))
    return ast.unparse(knoten)


def sichere_helfer(baum: ast.AST) -> dict[str, bool]:
    """Die Kürzhelfer, die ein Modul definiert: Name -> ruft `kuerzen_geschwaerzt` auf."""
    return {
        f.name: any(isinstance(c, ast.Call) and _name(c.func) == DIE_EINE for c in ast.walk(f))
        for f in ast.walk(baum)
        if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) and f.name in HELFER
    }


def kuerzungen(
    quelltext: str, datei: str, sicher_in_src: frozenset[str] = frozenset()
) -> list[Fund]:
    """Jede Kürzung außerhalb von `kuerzen_geschwaerzt` mit der umgebenden Funktion."""
    baum = ast.parse(quelltext)
    eigene = sichere_helfer(baum)
    sicher = {n for n in sicher_in_src if n not in eigene} | {n for n, ok in eigene.items() if ok}
    teilungen = _teilungen(baum)
    funde: list[Fund] = []

    def besuchen(knoten: ast.AST, funktion: str) -> None:
        if isinstance(knoten, ast.FunctionDef | ast.AsyncFunctionDef):
            funktion = knoten.name
        if (datei, funktion) == ERLAUBT:
            return
        if _ist_kuerzung(knoten, sicher) and id(knoten) not in teilungen:
            zeile = getattr(knoten, "lineno", 0)
            funde.append(Fund(datei, funktion, _ausdruck(knoten), zeile))
        for kind in ast.iter_child_nodes(knoten):
            besuchen(kind, funktion)

    besuchen(baum, "<modul>")
    return funde


def _teilungen(baum: ast.AST) -> set[int]:
    """Kopf-Slices `x[:G]`, deren Rest `x[G:]` Wert in DEMSELBEN Dict-Literal ist: Beide Teile
    werden ausgegeben, nichts fällt weg (Kalt-Review Commit 2: enger als „dieselbe Funktion“)."""
    kopf: set[int] = set()
    for d in ast.walk(baum):
        if not isinstance(d, ast.Dict):
            continue
        slices = [
            (v, v.slice, ast.unparse(v.value))
            for v in d.values
            if isinstance(v, ast.Subscript)
            and isinstance(v.slice, ast.Slice)
            and v.slice.step is None
        ]
        reste = {(w, ast.unparse(s.lower)) for _, s, w in slices if s.lower and s.upper is None}
        kopf |= {
            id(v)
            for v, s, w in slices
            if s.lower is None and s.upper is not None and (w, ast.unparse(s.upper)) in reste
        }
    return kopf


def _quellen() -> list[tuple[str, str]]:
    quellen: list[tuple[str, str]] = []
    for pfad in sorted((WURZEL / "src").rglob("*.py")):
        rel = pfad.relative_to(WURZEL).as_posix()
        if "/migrations/" not in rel:
            quellen.append((rel, pfad.read_text(encoding="utf-8")))
    return quellen


def _alle_funde() -> list[Fund]:
    quellen = _quellen()
    sicher = frozenset(
        n for _, text in quellen for n, ok in sichere_helfer(ast.parse(text)).items() if ok
    )
    return [f for rel, text in quellen for f in kuerzungen(text, rel, sicher)]


def test_ausgehender_text_nur_ueber_kuerzen_geschwaerzt() -> None:
    befunde = [
        f"{f.datei}:{f.zeile} {f.funktion}: {f.ausdruck}"
        for f in _alle_funde()
        if f.schluessel not in AUSNAHMEN
    ]
    assert befunde == []


def test_jede_ausnahme_trifft_genau_so_oft_wie_angegeben() -> None:
    """Eine neue Kürzung in einer Funktion mit Ausnahme ist rot, eine veraltete Ausnahme auch."""
    gezaehlt = Counter(f.schluessel for f in _alle_funde() if f.schluessel in AUSNAHMEN)
    erwartet = {s: anzahl for s, (anzahl, _) in AUSNAHMEN.items()}
    assert dict(gezaehlt) == erwartet
    assert all(grund.strip() for _, grund in AUSNAHMEN.values())


def test_ausnahmeliste_nur_listen_und_ssh_puffer() -> None:
    """Leitstand 13.12. zu A821: Es bleiben nur Listen mit geschwärzten Elementen und der
    ssh-Puffer; jeder Grund nennt die Stelle."""
    for (datei, _, _), (_, grund) in AUSNAHMEN.items():
        assert grund.startswith((LISTE, SSH, KURZTITEL)), datei
        assert "geschwärzt" in grund or "angeschnittene" in grund, datei
    assert len(AUSNAHMEN) == 8


def test_positivkontrolle_kuerzung_ohne_schwaerzen_wird_gemeldet() -> None:
    """Je Form eine Probe, die rot gemessen werden muss (S3)."""
    quelltext = (
        "GRENZE = 300\n"
        "def kommentar(t):\n    return t[:GRENZE]\n"
        "def fehler(t):\n    return t[-2000:]\n"
        "def lauf(t):\n    return textwrap.shorten(t, 80)\n"
        "def nackt(t):\n    return shorten(t, 80)\n"
        "def hinten(t):\n    return t[len(t) - GRENZE:]\n"
        "def hinten_max(t):\n    return t[max(0, len(t) - GRENZE):]\n"
        "def attribut(self, t):\n    return t[:self.grenze]\n"
        "def loeschen(b, grenze):\n    del b[grenze:]\n"
        "def fstring(t):\n    return f'{t:.300}'\n"
        "def fstring_s(t):\n    return f'{t:.300s}'\n"
        "def fstring_breite(t):\n    return f'{t:1.300}'\n"
        "def fstring_name(t):\n    return f'{t:.{GRENZE}}'\n"
        "def prozent(t):\n    return '%.300s' % t\n"
        "def prozent_name(d):\n    return '%(t).300s' % d\n"
        "def richtig(t):\n    return kuerzen_geschwaerzt(t, 300)\n"
        "def kurz_sha(c):\n    return c[:12]\n"
        "def klein(t):\n    return f'{t:.3}' + '%.2s' % t\n"
        "def zahl(x):\n    return f'{x:.300f}' + f'{x:.{n}}'\n"
        "def suche(m, t):\n    return m.search(t, 0, GRENZE)\n"
        "def teilung(k):\n    return {'a': k[:GRENZE], 'b': k[GRENZE:]}\n"
        # Kalt-Review Commit 2: Formen, die der erste Stand übersah
        "def gettext_prozent(f):\n    return _('x %(f).300s') % {'f': f}\n"
        "def str_format(t):\n    return '{:.300}'.format(t)\n"
        "def format_eingebaut(t):\n    return format(t, '.300')\n"
        "def null_untergrenze(t):\n    return t[0:GRENZE]\n"
        "def rest_nur_geprueft(t):\n    k, r = t[:GRENZE], t[GRENZE:]\n"
        "    return k + ('…' if r else '')\n"
    )
    funde = [(f.funktion, f.ausdruck) for f in kuerzungen(quelltext, "src/beispiel.py")]
    assert funde == [
        ("kommentar", "t[:GRENZE]"),
        ("fehler", "t[-2000:]"),
        ("lauf", "textwrap.shorten"),
        ("nackt", "shorten"),
        ("hinten", "t[len(t) - GRENZE:]"),
        ("hinten_max", "t[max(0, len(t) - GRENZE):]"),
        ("attribut", "t[:self.grenze]"),
        ("loeschen", "del b[grenze:]"),
        ("fstring", "f'{t:.300}'"),
        ("fstring_s", "f'{t:.300s}'"),
        ("fstring_breite", "f'{t:1.300}'"),
        ("fstring_name", "f'{t:.{GRENZE}}'"),
        ("prozent", "'%.300s' % t"),
        ("prozent_name", "'%(t).300s' % d"),
        ("gettext_prozent", "_('x %(f).300s') % {'f': f}"),
        ("str_format", "'{:.300}'.format"),
        ("format_eingebaut", "format"),
        ("null_untergrenze", "t[0:GRENZE]"),
        ("rest_nur_geprueft", "t[:GRENZE]"),
    ]


def test_textwrap_shorten_ist_nie_ein_sicherer_helfer() -> None:
    quelltext = "def a(t):\n    return textwrap.shorten(t, 80)\n"
    assert kuerzungen(quelltext, "src/a.py", frozenset({"shorten"})) != []


def test_helfer_ist_erlaubt_wenn_er_kuerzen_geschwaerzt_ruft() -> None:
    sicher = (
        "def _kuerzen(t):\n    return kuerzen_geschwaerzt(t, 300)\n"
        "def a(t):\n    return _kuerzen(t)\n"
    )
    unsicher = "def _kuerzen(t):\n    return t\ndef a(t):\n    return _kuerzen(t)\n"
    assert kuerzungen(sicher, "src/a.py") == []
    assert [f.funktion for f in kuerzungen(unsicher, "src/a.py")] == ["a"]
    # Aus einer anderen Datei: erlaubt nur, wenn src ihn sicher definiert und die Datei nicht selbst
    aufruf = "def b(t):\n    return modul._kuerzen(t)\n"
    assert kuerzungen(aufruf, "src/b.py", frozenset({"_kuerzen"})) == []
    assert kuerzungen(aufruf, "src/b.py") != []
    assert kuerzungen(unsicher, "src/a.py", frozenset({"_kuerzen"})) != []


def test_teilung_nur_mit_dem_rest_in_derselben_funktion() -> None:
    nur_kopf = "def a(k):\n    return k[:GRENZE]\ndef b(k):\n    return k[GRENZE:]\n"
    assert [f.funktion for f in kuerzungen(nur_kopf, "src/a.py")] == ["a"]


def test_die_eine_funktion_selbst_ist_erlaubt() -> None:
    quelltext = "def kuerzen_geschwaerzt(t, grenze):\n    return t[:grenze]\n"
    assert kuerzungen(quelltext, ERLAUBT[0]) == []
    assert kuerzungen(quelltext, "src/anderswo.py") != []
