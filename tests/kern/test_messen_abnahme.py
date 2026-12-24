"""Kommandozeile `schwabencode`, Fehlerwege des Messprogramms und die Abnahmefunktion B2."""

import importlib.util
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from schwabencode_kern import cli
from schwabencode_kern.messung import messen as messen_modul

WURZEL = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("belege", WURZEL / "werkzeuge" / "belege.py")
assert _spec is not None and _spec.loader is not None
belege = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(belege)
KORPUS = WURZEL / "korpus"


def _korpus(ziel: Path, *faelle: str) -> Path:
    shutil.copytree(KORPUS / "projekte", ziel / "projekte")
    for fall in faelle:
        quelle = next((KORPUS / "faelle").glob(f"*/{fall}"))
        shutil.copytree(quelle, ziel / "faelle" / quelle.parent.name / fall)
    return ziel


def test_kommandozeile_messen_auswerten_vergleichen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(WURZEL)
    korpus = _korpus(tmp_path / "korpus", "dr-php-01", "dr-php-s1")
    ausgabe = tmp_path / "m0"
    grund = ["messen", "--schein", "--korpus", str(korpus), "--ausgabe", str(ausgabe)]
    assert cli.main([*grund, "--pruefart", "diff-review", "--laeufe", "2"]) == 0
    assert "4 Läufe gemessen" in capsys.readouterr().out
    bericht = tmp_path / "b" / "bericht.md"
    assert cli.main(["auswerten", "--ausgabe", str(ausgabe), "--bericht", str(bericht)]) == 0
    assert bericht.stat().st_size > 0
    daten = json.loads((tmp_path / "b" / "bericht.json").read_text(encoding="utf-8"))
    assert daten["modelle"]["schein"]["kopf"]["abstimmung"]["adresse"] == ""
    assert cli.main(["vergleichen", "--ausgabe", str(ausgabe)]) == 0
    assert "| `schein` |" in capsys.readouterr().out


def test_kommandozeile_auslesen_und_weigerung(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    quelle = WURZEL / "tests" / "hilfen" / "protokolle"
    assert cli.main(["korpus-auslesen", "--quelle", str(quelle), "--ziel", str(tmp_path)]) == 0
    assert "Ersatzregel" in capsys.readouterr().out
    im_repo = str(WURZEL / "korpus" / "privat")
    assert cli.main(["korpus-auslesen", "--quelle", str(quelle), "--ziel", im_repo]) == 1
    assert "Abgebrochen" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argumente",
    [
        ["messen", "--ausgabe", "x"],  # ohne --basis-url und --modell
        ["messen", "--schein", "--laeufe", "0", "--ausgabe", "x"],
        ["messen", "--basis-url", "http://localhost:1", "--modell", "m", "--ausgabe", "x",
         "--api-schluessel-aus-umgebung", "SC_TEST_LEERER_SCHLUESSEL"],
        ["auswerten", "--ausgabe", "/gibt/es/nicht"],
    ],
)  # fmt: skip
def test_kommandozeile_falsche_aufrufe(
    argumente: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SC_TEST_LEERER_SCHLUESSEL", raising=False)
    assert cli.main(argumente) == 2


def test_adresse_ohne_zugang() -> None:
    assert messen_modul.ohne_zugang("https://nutzer:Wq8rTz3mK1vb@llm.example.org/v1") == (
        "https://llm.example.org/v1"
    )
    assert messen_modul.ohne_zugang("http://localhost:8080/v1") == "http://localhost:8080/v1"


def _einstellung(tmp_path: Path, korpus: Path) -> messen_modul.Messeinstellung:
    return messen_modul.Messeinstellung(
        ausgabe=tmp_path / "m0",
        profil=messen_modul.Modellprofil("pruefer", "schein"),
        korpora=(korpus,),
        schritte=WURZEL / "schritte",
        laeufe=1,
        schein_ordner=WURZEL / "tests" / "hilfen" / "schein",
    )


class _Uhr:
    def jetzt(self) -> datetime:
        return datetime(2026, 12, 12, tzinfo=UTC)

    def schlafen(self, sekunden: float) -> None:
        del sekunden


class _Melder:
    def melden(self, text: str) -> None:
        del text


def test_anbieterfehler_ist_gescheiterter_lauf_programmfehler_bricht_ab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    korpus = _korpus(tmp_path / "korpus", "dr-php-01")

    class AnbieterFehler(RuntimeError):
        pass

    def anbieter(*_a: object, **_k: object) -> None:
        raise AnbieterFehler("Status 503")

    monkeypatch.setattr(messen_modul, "ausfuehren", anbieter)
    stand = messen_modul.messen(_einstellung(tmp_path, korpus), _Uhr(), _Melder())
    assert stand.gescheitert == 1
    mess = next((tmp_path / "m0").rglob("mess.json")).read_text(encoding="utf-8")
    assert "AnbieterFehler: Status 503" in mess

    def programmfehler(*_a: object, **_k: object) -> None:
        raise NotImplementedError("noch nicht gebaut")

    monkeypatch.setattr(messen_modul, "ausfuehren", programmfehler)
    with pytest.raises(NotImplementedError):
        messen_modul.messen(_einstellung(tmp_path / "zwei", korpus), _Uhr(), _Melder())


def test_werkzeug_treffer_aus_allen_pruefungen(tmp_path: Path) -> None:
    """Wie im Betrieb (08 §11): auch Kandidaten der Migrationsprüfung, nicht nur `kandidaten`."""
    korpus = _korpus(tmp_path / "korpus", "as-php-s2")
    fall = messen_modul.korpus_modul.laden([korpus])[0]
    platz = messen_modul.LokalArbeitsplatz({}, ())
    try:
        messen_modul.korpus_modul.stand_herstellen(fall, platz.arbeitsverzeichnis)
        daten = messen_modul.rohdaten(fall, platz, "security")
    finally:
        platz.abbauen()
    assert list(daten["werkzeug_treffer"]) != ["keine Kandidaten"]


def test_abnahmefunktion_b2_gleich_tabelle() -> None:
    """b2() in abnahme.sh trägt genau die Kommandos der Zeile B2 (12 §5), die Kette in `sh -c`."""
    tabelle = belege.tabellenzeile((WURZEL / belege.TABELLE_12).read_text("utf-8"), "B2")
    skript = (WURZEL / "werkzeuge" / "abnahme.sh").read_text(encoding="utf-8")
    assert belege.funktionskommandos(skript, "B2") == tabelle
    assert "STUFEN=(B0 B1 B2 B3 B4 B5 B6 B7)" in skript  # wächst mit jeder Baustufe


def test_huelle_sh_c_nur_als_ganze_zeile() -> None:
    skript = "b9() {\n    ent sh -c 'a && b'\n    ent sh -c 'a' && c\n    ent pytest x\n}\n"
    assert belege.funktionskommandos(skript, "B9") == ["a && b", "sh -c 'a' && c", "pytest x"]
