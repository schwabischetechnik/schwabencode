"""07 §7: `LokalArbeitsplatz` dient nur Tests und Messung.

Er wird nie über die Oberfläche wählbar, steht nicht in der Auswahl `Projekt.arbeitsort`, und
das Django-Projekt importiert ihn nicht. Geprüft wird alles unter `src/` außerhalb des Kerns,
ohne Ausnahmeliste. Dass die Prüfungen anschlagen, beweisen die Tests am Ende an absichtlich
verletzten Mustern.
"""

import ast
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
NAME = "LokalArbeitsplatz"
MODELLE = Path("schwabencode_web/projekte/models.py")
ARBEITSORTE = {"sandbox", "dev_ssh"}  # 02, Tabelle Projekt, Feld `arbeitsort`


def _dateien_ausser_kern(src: Path) -> list[Path]:
    kern = src / "schwabencode_kern"
    return sorted(
        p
        for p in src.rglob("*")
        if p.is_file() and kern not in p.parents and "__pycache__" not in p.parts
    )


def lokal_verwendet(src: Path) -> list[str]:
    """Jede Datei außerhalb des Kerns, die den Namen nennt oder `*` aus `arbeitsplatz` holt."""
    verstoesse: list[str] = []
    for datei in _dateien_ausser_kern(src):
        text = datei.read_bytes().decode("utf-8", errors="replace")
        if NAME in text:
            verstoesse.append(f"{datei.relative_to(src)}: nennt {NAME}")
        if datei.suffix != ".py":
            continue
        for knoten in ast.walk(ast.parse(text, filename=str(datei))):
            if (
                isinstance(knoten, ast.ImportFrom)
                and (knoten.module or "").endswith("arbeitsplatz")
                and any(a.name == "*" for a in knoten.names)
            ):
                verstoesse.append(f"{datei.relative_to(src)}: Stern-Import aus arbeitsplatz")
    return verstoesse


def arbeitsorte(modelle: Path) -> set[str]:
    """Die Werte der Auswahl `Arbeitsort` aus `projekte/models.py`, gelesen mit `ast`."""
    baum = ast.parse(modelle.read_text(encoding="utf-8"))
    klasse = next(
        k for k in ast.walk(baum) if isinstance(k, ast.ClassDef) and k.name == "Arbeitsort"
    )
    werte: set[str] = set()
    for zeile in klasse.body:
        if isinstance(zeile, ast.Expr) and isinstance(zeile.value, ast.Constant):
            continue  # Docstring
        assert isinstance(zeile, ast.Assign), ast.dump(zeile)
        wert = zeile.value.elts[0] if isinstance(zeile.value, ast.Tuple) else zeile.value
        assert isinstance(wert, ast.Constant) and isinstance(wert.value, str), ast.dump(zeile)
        werte.add(wert.value)
    return werte


def test_django_projekt_importiert_lokal_arbeitsplatz_nicht() -> None:
    assert lokal_verwendet(WURZEL / "src") == []


def test_lokal_steht_nicht_in_der_auswahl_arbeitsort() -> None:
    assert arbeitsorte(WURZEL / "src" / MODELLE) == ARBEITSORTE


# --- Die Prüfungen schlagen an -----------------------------------------------------------------


def test_erkennt_import_nennung_und_stern_import(tmp_path: Path) -> None:
    web = tmp_path / "schwabencode_web" / "a"
    web.mkdir(parents=True)
    (web / "eins.py").write_text(
        "from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz\n", encoding="utf-8"
    )
    (web / "zwei.py").write_text(
        "from schwabencode_kern import arbeitsplatz\n"
        "k = getattr(arbeitsplatz, 'LokalArbeitsplatz')\n",
        encoding="utf-8",
    )
    (web / "drei.py").write_text("from schwabencode_kern.arbeitsplatz import *\n", encoding="utf-8")
    (web / "vorlage.html").write_text("{{ LokalArbeitsplatz }}\n", encoding="utf-8")
    kern = tmp_path / "schwabencode_kern"
    kern.mkdir()
    (kern / "arbeitsplatz.py").write_text("class LokalArbeitsplatz: ...\n", encoding="utf-8")
    assert lokal_verwendet(tmp_path) == [
        "schwabencode_web/a/drei.py: Stern-Import aus arbeitsplatz",
        "schwabencode_web/a/eins.py: nennt LokalArbeitsplatz",
        "schwabencode_web/a/vorlage.html: nennt LokalArbeitsplatz",
        "schwabencode_web/a/zwei.py: nennt LokalArbeitsplatz",
    ]


def test_erkennt_einen_zusaetzlichen_arbeitsort(tmp_path: Path) -> None:
    modelle = tmp_path / "models.py"
    modelle.write_text(
        "class Arbeitsort(models.TextChoices):\n"
        '    SANDBOX = "sandbox"\n'
        '    DEV_SSH = "dev_ssh", "Dev-SSH"\n'
        '    LOKAL = "lokal"\n',
        encoding="utf-8",
    )
    assert arbeitsorte(modelle) == {"sandbox", "dev_ssh", "lokal"}
