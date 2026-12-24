"""Messprogramm mit der Schein-KI (docs/spec/11-messung-m0.md Abschnitt 2, 5 und 8)."""

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from schwabencode_kern.ausfuehrer import Modellprofil
from schwabencode_kern.messung import korpus as k
from schwabencode_kern.messung.bericht import auswerten, markdown
from schwabencode_kern.messung.messen import Messeinstellung, messen

WURZEL = Path(__file__).resolve().parents[2]
KORPUS = WURZEL / "korpus"
DATEIEN = {"eingabe.json", "roh.json", "ausgabe.json", "mess.json"}

# Je Prüfart der erste Fall des Teils `abstimmung` (11 §2, Tabelle in dieser Reihenfolge).
FAELLE = {
    "plan-review": "pr-php-02",
    "audit-logik": "al-php-02",
    "audit-security": "as-php-01",
    "diff-review": "dr-php-01",
    "f-ursache": "fu-php-01",
}


class _Uhr:
    def jetzt(self) -> datetime:
        return datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    def schlafen(self, sekunden: float) -> None:
        del sekunden


class _Melder:
    def __init__(self) -> None:
        self.texte: list[str] = []

    def melden(self, text: str) -> None:
        self.texte.append(text)


def _korpus(ziel: Path, *faelle: str) -> Path:
    """Ein Korpus mit den Beispielprojekten und nur den genannten Fällen."""
    shutil.copytree(KORPUS / "projekte", ziel / "projekte")
    for fall in faelle:
        quelle = next((KORPUS / "faelle").glob(f"*/{fall}"))
        shutil.copytree(quelle, ziel / "faelle" / quelle.parent.name / fall)
    return ziel


@pytest.fixture
def schein(tmp_path: Path) -> Path:
    """Die Schein-Antworten der Tests. 06 §2 nennt als Dateinamen die Ebene bzw. `antwort`; der
    Ausführer übergibt bei Schritten ohne Fragen die Kennung des Schritts. Damit die Messung mit
    beiden Fassungen läuft, liegen beide Namen bereit."""
    ziel = tmp_path / "schein"
    shutil.copytree(WURZEL / "tests" / "hilfen" / "schein", ziel)
    shutil.copyfile(ziel / "audit" / "logik.json", ziel / "audit" / "audit.json")
    shutil.copyfile(ziel / "f-ursache" / "antwort.json", ziel / "f-ursache" / "f-ursache.json")
    return ziel


def _einstellung(tmp_path: Path, korpus: Path, schein: Path, laeufe: int = 2) -> Messeinstellung:
    return Messeinstellung(
        ausgabe=tmp_path / "m0",
        profil=Modellprofil("pruefer", "schein"),
        korpora=(korpus,),
        schritte=WURZEL / "schritte",
        laeufe=laeufe,
        schein_ordner=schein,
    )


def _laufordner(ausgabe: Path) -> list[Path]:
    return sorted(ausgabe.glob("*/*/*/lauf-*"))


def test_drei_faelle_ordnerstruktur_und_fortsetzen(tmp_path: Path, schein: Path) -> None:
    korpus = _korpus(tmp_path / "korpus", "dr-php-01", "pr-php-02", "fu-php-01")
    e = _einstellung(tmp_path, korpus, schein)
    stand = messen(e, _Uhr(), _Melder())
    assert (stand.gelaufen, stand.uebersprungen, stand.gescheitert) == (6, 0, 0)
    erwartet = [
        e.ausgabe / "schein" / pruefart / fall / f"lauf-{n}"
        for pruefart, fall in (
            ("diff-review", "dr-php-01"),
            ("f-ursache", "fu-php-01"),
            ("plan-review", "pr-php-02"),
        )
        for n in (1, 2)
    ]
    assert _laufordner(e.ausgabe) == erwartet
    for ordner in erwartet:
        assert {p.name for p in ordner.iterdir()} == DATEIEN
        mess = json.loads((ordner / "mess.json").read_text(encoding="utf-8"))
        assert mess["gescheitert"] is False
        assert mess["fall"]["id"] == ordner.parent.name
    kopf = json.loads((e.ausgabe / "schein" / "messung-abstimmung.json").read_text("utf-8"))
    assert kopf["modell"] == "schein" and kopf["laeufe"] == 2 and kopf["faelle"] == 3
    assert set(kopf["hashes"]) == {"diff-review", "f-ursache", "plan-review"}

    vorher = {p: p.stat().st_mtime_ns for p in e.ausgabe.rglob("*.json")}
    zweiter = messen(e, _Uhr(), _Melder())
    assert (zweiter.gelaufen, zweiter.uebersprungen) == (0, 6)
    nachher = {p: p.stat().st_mtime_ns for p in e.ausgabe.rglob("*.json") if "lauf-" in str(p)}
    assert all(vorher[p] == t for p, t in nachher.items())

    (erwartet[3] / "mess.json").unlink()
    dritter = messen(e, _Uhr(), _Melder())
    assert (dritter.gelaufen, dritter.uebersprungen) == (1, 5)


@pytest.mark.parametrize(
    "pruefart",
    [pytest.param(p, id=f"z{i:02d}-{p}") for i, p in enumerate(FAELLE, 1)],
)
def test_pruefart(tmp_path: Path, schein: Path, pruefart: str) -> None:
    """Jede Prüfart der Tabelle läuft mit ihrer Schrittdefinition und ihren Rohdaten."""
    fall = FAELLE[pruefart]
    korpus = _korpus(tmp_path / "korpus", fall)
    e = _einstellung(tmp_path, korpus, schein, laeufe=1)
    assert messen(e, _Uhr(), _Melder()).gescheitert == 0
    ordner = e.ausgabe / "schein" / pruefart / fall / "lauf-1"
    pakete = json.loads((ordner / "eingabe.json").read_text(encoding="utf-8"))
    namen = {q["name"] for p in pakete for q in p["quellen"]}
    pflicht = {
        "plan-review": {"plan", "behauptungen_pruefung"},
        "audit-logik": {"diff", "werkzeug_treffer"},
        "audit-security": {"diff", "werkzeug_treffer"},
        "diff-review": {"diff"},
        "f-ursache": {"fehlerbericht", "sammlung"},
    }[pruefart]
    assert pflicht <= namen
    text = (ordner / "eingabe.json").read_text(encoding="utf-8")
    kopf = k.fall_laden(next((korpus / "faelle").glob(f"*/{fall}")), korpus).kopf
    assert kopf["beschreibung"] not in text, "Die Beschreibung verrät den Fall"
    beleg = next((korpus / "faelle").glob(f"*/{fall}")) / "eingabe" / "beleg"
    for datei in beleg.glob("*") if beleg.is_dir() else []:
        zeilen = [z for z in datei.read_text(encoding="utf-8").splitlines() if len(z) > 30]
        assert not any(z in text for z in zeilen if z.startswith("+")), f"Beleg {datei.name}"


def test_behauptungen_werden_vorher_geprueft(tmp_path: Path, schein: Path) -> None:
    korpus = _korpus(tmp_path / "korpus", "pr-php-02")
    e = _einstellung(tmp_path, korpus, schein, laeufe=1)
    messen(e, _Uhr(), _Melder())
    pakete = json.loads(
        (e.ausgabe / "schein/plan-review/pr-php-02/lauf-1/eingabe.json").read_text("utf-8")
    )
    texte = [
        q["text"] for p in pakete for q in p["quellen"] if q["name"] == "behauptungen_pruefung"
    ]
    assert texte and all("trifft_" in t or "nicht_ausfuehrbar" in t for t in texte)


def test_gescheiterter_lauf_wird_gespeichert_und_gezaehlt(tmp_path: Path, schein: Path) -> None:
    korpus = _korpus(tmp_path / "korpus", "dr-php-01")
    (schein / "diff-review" / "wirkung.dr-php-01.json").write_text("kein JSON", encoding="utf-8")
    e = _einstellung(tmp_path, korpus, schein, laeufe=1)
    assert messen(e, _Uhr(), _Melder()).gescheitert == 1
    ordner = e.ausgabe / "schein/diff-review/dr-php-01/lauf-1"
    assert {p.name for p in ordner.iterdir()} == DATEIEN - {"ausgabe.json"}
    mess = json.loads((ordner / "mess.json").read_text(encoding="utf-8"))
    assert mess["gescheitert"] is True and "ungültig" in mess["fehler"]
    assert len(json.loads((ordner / "roh.json").read_text(encoding="utf-8"))) == 3
    k_ = auswerten(e.ausgabe, _Uhr().jetzt())["modelle"]["schein"]["teile"]["abstimmung"]
    assert k_["diff-review"]["gescheitert_quote"] == 1.0


def test_treffer_der_schein_ki_ergibt_trefferquote_1(tmp_path: Path, schein: Path) -> None:
    """Ende zu Ende: messen, auswerten, Bericht nicht leer."""
    korpus = _korpus(tmp_path / "korpus", "dr-php-01")
    erwartet = json.loads(
        (korpus / "faelle/diff-review/dr-php-01/erwartet.json").read_text("utf-8")
    )["befunde"][0]
    befund = {
        "art": erwartet["art"],
        "schwere": erwartet["schwere"],
        "datei": erwartet["datei"],
        "zeile": erwartet["zeile_von"],
        "titel": "t",
        "stelle": "s",
        "folge": "f",
        "vorschlag": "v",
        "pruefung": None,
    }
    antwort = {"befunde": [befund], "nicht_geprueft": []}
    (schein / "diff-review" / "wirkung.dr-php-01.json").write_text(
        json.dumps(antwort), encoding="utf-8"
    )
    e = _einstellung(tmp_path, korpus, schein, laeufe=2)
    messen(e, _Uhr(), _Melder())
    daten = auswerten(e.ausgabe, _Uhr().jetzt())
    kz = daten["modelle"]["schein"]["teile"]["abstimmung"]["diff-review"]
    assert (kz["trefferquote"], kz["fehlalarme_je_fall"]) == (1.0, 0.0)
    assert kz["streuung"]["immer"] == 1.0
    text = markdown(daten)
    assert "`diff-review`" in text and "Empfehlung" in text


def test_zurueckgehalten_nur_auf_wunsch(tmp_path: Path, schein: Path) -> None:
    korpus = _korpus(tmp_path / "korpus", "dr-php-01", "pr-php-01")  # pr-php-01: zurückgehalten
    assert [f.id for f in k.laden([korpus])] == ["dr-php-01"]
    assert [f.id for f in k.laden([korpus], teil="zurueckgehalten")] == ["pr-php-01"]
    e = _einstellung(tmp_path, korpus, schein, laeufe=1)
    messen(e, _Uhr(), _Melder())
    assert [p.parent.name for p in _laufordner(e.ausgabe)] == ["dr-php-01"]


def test_ungepruefte_echte_faelle_bleiben_aussen_vor(tmp_path: Path) -> None:
    korpus = _korpus(tmp_path / "korpus", "dr-php-01")
    toml = korpus / "faelle/diff-review/dr-php-01/fall.toml"
    toml.write_text(toml.read_text("utf-8") + "geprueft = false\n", encoding="utf-8")
    assert k.laden([korpus]) == []


def _korpus_patches() -> list[Path]:
    return sorted(KORPUS.glob("faelle/*/*/eingabe/aenderung.patch"))


@pytest.mark.parametrize("patch", _korpus_patches(), ids=lambda p: p.parents[1].name)
def test_patch_anwender_gleich_git_apply(tmp_path: Path, patch: Path) -> None:
    """Der eigene Anwender ergibt für jeden Korpus-Patch denselben Stand wie `git apply`."""
    fall = k.fall_laden(patch.parents[1], KORPUS)
    eigen, git = tmp_path / "eigen", tmp_path / "git"
    k.stand_herstellen(fall, eigen)
    shutil.copytree(fall.projekt, git, ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=git, check=True)
    dateien = sorted(p.relative_to(git) for p in git.rglob("*") if p.is_file())
    assert sorted(p.relative_to(eigen) for p in eigen.rglob("*") if p.is_file()) == dateien
    for d in dateien:
        assert (eigen / d).read_bytes() == (git / d).read_bytes(), d


def test_patch_der_nicht_passt_scheitert(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("eins\nzwei\n", encoding="utf-8")
    patch = "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n eins\n-drei\n+vier\n"
    with pytest.raises(k.KorpusFehler):
        k.patch_anwenden(tmp_path, patch)
