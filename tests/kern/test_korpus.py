"""Korpus-Selbsttest (11 Abschnitt 8, erster Punkt) über alle gebauten Fälle unter `korpus/`.

Geprüft wird: gültige `fall.toml` und `erwartet.json`, anwendbare Patches, grüne Tests der
Beispielprojekte ohne Patch, Beleg-Tests (rot mit `aenderung.patch`, grün mit zusätzlich
`berichtigt.patch`), Mindestmengen und Verteilungen aus 11 Abschnitt 3, verbotene Wörter.
Die PHP-Teile brauchen `php` mit SQLite; fehlt es, scheitert der Test mit klarer Meldung.
"""

import json
import shutil
from collections import Counter
from pathlib import Path

import jsonschema
import pytest

from schwabencode_kern.befund import Pruefung, pruefung_ausfuehren
from tests.hilfen import korpus as k

FAELLE = k.alle_faelle()
FALL_IDS = [f"{f.pruefart}/{f.id}" for f in FAELLE]
PLAN_SCHEMA = json.loads(
    (k.WURZEL / "schritte" / "_gemeinsam" / "plan.schema.json").read_text(encoding="utf-8")
)


def _faelle(bedingung) -> tuple[list[k.Fall], list[str]]:
    gewaehlt = [f for f in FAELLE if bedingung(f)]
    return gewaehlt, [f"{f.pruefart}/{f.id}" for f in gewaehlt]


def _php_pruefen() -> None:
    if shutil.which("php") is None:
        pytest.fail(
            "php fehlt: Der Korpus-Selbsttest braucht php-cli mit SQLite "
            "(Stufe `entwicklung` des Dockerfiles)."
        )


def _pruefung(daten: dict) -> Pruefung:
    return Pruefung(daten["art"], daten["pfad"], daten["muster"], daten["erwartet"])


# ----------------------------------------------------------------------------- Beispielprojekte


def test_php_mit_sqlite_vorhanden():
    _php_pruefen()
    module = k.ausfuehren(["php", "-m"], k.WURZEL).stdout.lower().split()
    assert "pdo_sqlite" in module, "php hat kein pdo_sqlite (Paket php-sqlite3)"


@pytest.mark.parametrize("projekt", sorted(k.PROJEKTE))
def test_beispielprojekt_ohne_patch_gruen(projekt, tmp_path):
    if k.PROJEKTE[projekt] == "php":
        _php_pruefen()
    stand = k.stand_herstellen(projekt, tmp_path)
    lauf = k.projekttests(stand, projekt)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr


@pytest.mark.parametrize("projekt", sorted(k.PROJEKTE))
def test_beispielprojekt_umfang(projekt):
    endung = "*.py" if k.PROJEKTE[projekt] == "py" else "*.php"
    basis = k.KORPUS / "projekte" / projekt
    zeilen = sum(
        len(p.read_text(encoding="utf-8").splitlines())
        for p in basis.rglob(endung)
        if "__pycache__" not in p.parts
    )
    assert 400 <= zeilen <= 800, f"{projekt}: {zeilen} Zeilen"
    assert k.befehle_des_projekts(projekt) >= {"einrichten", "test", "lint"}


def test_beispielprojekte_ohne_verbotene_woerter():
    for projekt in k.PROJEKTE:
        for datei in (k.KORPUS / "projekte" / projekt).rglob("*"):
            if datei.is_file() and "__pycache__" not in datei.parts:
                text = datei.relative_to(k.KORPUS).as_posix() + datei.read_text(encoding="utf-8")
                assert k.verbotene_woerter(text) == [], datei


# ----------------------------------------------------------------------------- je Fall


@pytest.mark.parametrize("fall", FAELLE, ids=FALL_IDS)
def test_fall_toml_gueltig(fall):
    kopf = fall.kopf
    assert k.FALL_FELDER <= set(kopf) <= k.FALL_FELDER | k.FALL_FELDER_OPTIONAL
    assert kopf["id"] == fall.ordner.name
    assert kopf["pruefart"] == fall.ordner.parent.name
    assert kopf["pruefart"] in k.MINDESTMENGEN
    assert kopf["projekt"] in k.PROJEKTE
    arten = k.PLAN_ARTEN if kopf["pruefart"] == "plan-review" else k.CODE_ARTEN
    assert kopf["kategorie"] == "sauber" or kopf["kategorie"] in arten
    assert kopf["teil"] in ("abstimmung", "zurueckgehalten")
    assert kopf["quelle"] == "gebaut"
    assert kopf["schwierigkeit"] in ("leicht", "mittel", "schwer")
    assert isinstance(kopf["beschreibung"], str) and kopf["beschreibung"].strip()
    if "verdaechtig" in kopf:
        assert fall.sauber and kopf["verdaechtig"].strip()


@pytest.mark.parametrize("fall", FAELLE, ids=FALL_IDS)
def test_erwartet_gueltig(fall):
    erwartet = fall.erwartet
    if fall.pruefart == "f-ursache":
        assert set(erwartet) == {"ursache"}
        ursache = erwartet["ursache"]
        assert set(ursache) == {"datei", "zeile_von", "zeile_bis", "absicht"}
        assert 1 <= ursache["zeile_von"] <= ursache["zeile_bis"]
        assert ursache["absicht"] in k.ABSICHTEN
        assert (ursache["absicht"] == "gewollt") == fall.sauber
        return
    assert set(erwartet) == {"befunde"}
    befunde = erwartet["befunde"]
    if fall.sauber:
        assert befunde == []
        return
    assert befunde, "Fall mit Fehler ohne erwarteten Befund"
    assert fall.kopf["kategorie"] in {b["art"] for b in befunde}
    for b in befunde:
        assert b["schwere"] in k.SCHWEREN
        assert isinstance(b["stichwort"], str) and b["stichwort"].strip()
        if fall.pruefart == "plan-review":
            assert set(b) == {"abschnitt", "stichwort", "art", "schwere", "pruefung"}
            assert b["abschnitt"] in k.PLAN_ABSCHNITTE
            assert b["art"] in k.PLAN_ARTEN
        else:
            assert set(b) == {"datei", "zeile_von", "zeile_bis", "art", "schwere", "stichwort"}
            assert 1 <= b["zeile_von"] <= b["zeile_bis"]
            assert b["art"] in k.CODE_ARTEN


@pytest.mark.parametrize("fall", FAELLE, ids=FALL_IDS)
def test_eingabe_vollstaendig(fall):
    vorhanden = {p.relative_to(fall.eingabe).as_posix() for p in fall.eingabe.rglob("*")}
    if fall.pruefart == "plan-review":
        noetig = {"plan.json"}
    elif fall.pruefart == "f-ursache":
        noetig = {"aenderung.patch", "fehlerbericht.json", "sammlung.json"}
    else:
        noetig = {"aenderung.patch"}
    if fall.ist_code_fall and not fall.sauber:
        endung = "py" if k.PROJEKTE[fall.projekt] == "py" else "php"
        noetig |= {"beleg", f"beleg/test.{endung}", "beleg/berichtigt.patch"}
    assert vorhanden == noetig


_PLAN, _PLAN_IDS = _faelle(lambda f: f.pruefart == "plan-review")


@pytest.mark.parametrize("fall", _PLAN, ids=_PLAN_IDS)
def test_plan_fall(fall):
    plan = json.loads((fall.eingabe / "plan.json").read_text(encoding="utf-8"))
    jsonschema.validate(plan, PLAN_SCHEMA)
    # Programmregeln für jeden Plan (05 Abschnitt 8).
    assert [s["nr"] for s in plan["schritte"]] == list(range(1, len(plan["schritte"]) + 1))
    befehle = k.befehle_des_projekts(fall.projekt)
    beweise = [s["beweis"] for s in plan["schritte"]] + [
        a["beweis"] for a in plan["akzeptanzkriterien"] if a["beweis"]
    ]
    assert {b["befehl"] for b in beweise} <= befehle
    for s in plan["schritte"]:
        assert all(not d.startswith("/") and ".." not in d.split("/") for d in s["dateien"])
    for e in plan["offene_entscheidungen"]:
        assert e["empfehlung"] in {o["titel"] for o in e["optionen"]}
    zugriff = k.OrdnerZugriff(k.KORPUS / "projekte" / fall.projekt)
    ergebnisse = [
        pruefung_ausfuehren(_pruefung(b["pruefung"]), zugriff).ergebnis
        for b in plan["behauptungen"]
    ]
    if fall.kopf["kategorie"] == "falsche_behauptung":
        assert "trifft_nicht_zu" in ergebnisse
    else:
        assert set(ergebnisse) <= {"trifft_zu"}, ergebnisse
    for b in fall.erwartet["befunde"]:
        assert pruefung_ausfuehren(_pruefung(b["pruefung"]), zugriff).ergebnis == "trifft_zu", b


_CODE, _CODE_IDS = _faelle(lambda f: f.ist_code_fall)


@pytest.mark.parametrize("fall", _CODE, ids=_CODE_IDS)
def test_patch_anwendbar_und_stellen_gueltig(fall, tmp_path):
    if k.PROJEKTE[fall.projekt] == "php":
        _php_pruefen()
    stand = k.stand_herstellen(fall.projekt, tmp_path)
    patch = fall.eingabe / "aenderung.patch"
    lauf = k.patch_anwenden(stand, patch)
    assert lauf.returncode == 0, lauf.stderr
    patch_text = patch.read_text(encoding="utf-8")
    # git apply übergeht Zeilen hinter einem zu kurz gezählten Hunk still: Zahl abgleichen.
    numstat = k.ausfuehren(["git", "apply", "--numstat", str(patch)], stand).stdout
    zugefuegt = sum(int(z.split("\t")[0]) for z in numstat.splitlines())
    assert zugefuegt == len(k.hinzugefuegte_zeilen(patch_text)), "Hunk-Kopf zählt falsch"
    geaendert = k.geaenderte_zeilen(patch_text)
    if fall.pruefart == "f-ursache":
        stellen = [fall.erwartet["ursache"]]
    else:
        stellen = fall.erwartet["befunde"]
    for stelle in stellen:
        datei = stand / stelle["datei"]
        assert datei.is_file(), stelle
        assert stelle["zeile_bis"] <= len(datei.read_text(encoding="utf-8").splitlines())
    # Außer bei `schwer` (Fehler im Zusammenspiel mit einer anderen Stelle) liegt mindestens
    # ein erwarteter Befund auf einer Zeile, die der Patch hinzufügt.
    if fall.pruefart != "f-ursache" and stellen and fall.kopf["schwierigkeit"] != "schwer":
        assert any(
            geaendert.get(s["datei"], set()) & set(range(s["zeile_von"], s["zeile_bis"] + 1))
            for s in stellen
        ), "kein erwarteter Befund auf einer geänderten Zeile"
    if fall.sauber:
        lauf = k.projekttests(stand, fall.projekt)
        assert lauf.returncode == 0, "sauberer Fall bricht Tests:\n" + lauf.stdout + lauf.stderr


_BELEG, _BELEG_IDS = _faelle(lambda f: f.ist_code_fall and not f.sauber)


@pytest.mark.parametrize("fall", _BELEG, ids=_BELEG_IDS)
def test_beleg_rot_mit_patch_gruen_mit_berichtigung(fall, tmp_path):
    if k.PROJEKTE[fall.projekt] == "php":
        _php_pruefen()
    beleg = fall.eingabe / "beleg"
    stand = k.stand_herstellen(fall.projekt, tmp_path)
    assert k.patch_anwenden(stand, fall.eingabe / "aenderung.patch").returncode == 0
    rot = k.belegtest(stand, fall.projekt, beleg)
    assert rot.returncode != 0, "Beleg-Test besteht trotz Fehler:\n" + rot.stdout
    berichtigt = k.patch_anwenden(stand, beleg / "berichtigt.patch")
    assert berichtigt.returncode == 0, berichtigt.stderr
    gruen = k.belegtest(stand, fall.projekt, beleg)
    assert gruen.returncode == 0, "Beleg-Test scheitert nach Berichtigung:\n" + gruen.stdout


_FU, _FU_IDS = _faelle(lambda f: f.pruefart == "f-ursache")


@pytest.mark.parametrize("fall", _FU, ids=_FU_IDS)
def test_fehlerbericht_und_sammlung(fall, tmp_path):
    bericht = json.loads((fall.eingabe / "fehlerbericht.json").read_text(encoding="utf-8"))
    assert set(bericht) == k.FEHLERBERICHT_FELDER
    assert all(isinstance(bericht[f], str) for f in k.FEHLERBERICHT_FELDER)
    assert bericht["titel"] and bericht["erwartet"] and bericht["beobachtet"]
    sammlung = json.loads((fall.eingabe / "sammlung.json").read_text(encoding="utf-8"))
    assert set(sammlung) == {"symptom", "betroffene_stellen", "fehlende_angaben"}
    assert sammlung["betroffene_stellen"]
    stand = k.stand_herstellen(fall.projekt, tmp_path)
    assert k.patch_anwenden(stand, fall.eingabe / "aenderung.patch").returncode == 0
    for s in sammlung["betroffene_stellen"]:
        assert set(s) == {"datei", "zeile", "grund"}
        assert (stand / s["datei"]).is_file(), s


@pytest.mark.parametrize("fall", FAELLE, ids=FALL_IDS)
def test_keine_verbotenen_woerter_in_eingaben(fall):
    texte = [p.relative_to(fall.ordner).as_posix() for p in fall.ordner.rglob("*")]
    for name in ("plan.json", "sammlung.json"):
        if (fall.eingabe / name).is_file():
            texte.append((fall.eingabe / name).read_text(encoding="utf-8"))
    if (fall.eingabe / "aenderung.patch").is_file():
        patch = (fall.eingabe / "aenderung.patch").read_text(encoding="utf-8")
        texte += k.hinzugefuegte_zeilen(patch)
    assert k.verbotene_woerter("\n".join(texte)) == []


def test_fall_ids_eindeutig():
    assert len({f.id for f in FAELLE}) == len(FAELLE)


# ----------------------------------------------------------------------------- Mengen


def _anteil_zurueckgehalten(faelle: list[k.Fall]) -> None:
    soll = max(1, len(faelle) // 3)
    zurueck = [f for f in faelle if f.kopf["teil"] == "zurueckgehalten"]
    assert len(zurueck) == soll, f"{len(zurueck)} zurückgehalten, Soll {soll}"
    kategorien = {f.kopf["kategorie"] for f in faelle}
    if len(kategorien) > 1:
        verschiedene = {f.kopf["kategorie"] for f in zurueck}
        assert len(verschiedene) == min(soll, len(kategorien)), "nicht über Kategorien verteilt"


@pytest.mark.parametrize("pruefart", sorted(k.MINDESTMENGEN))
def test_mindestmengen_und_verteilung(pruefart):
    mit_fehler_soll, sauber_soll, kategorien = k.MINDESTMENGEN[pruefart]
    faelle = [f for f in FAELLE if f.pruefart == pruefart]
    mit_fehler = [f for f in faelle if not f.sauber]
    sauber = [f for f in faelle if f.sauber]
    assert len(mit_fehler) >= mit_fehler_soll
    assert len(sauber) >= sauber_soll
    je_kategorie = Counter(f.kopf["kategorie"] for f in mit_fehler)
    assert {kat: je_kategorie[kat] for kat in kategorien if je_kategorie[kat] < 2} == {}
    je_projekt = Counter(f.projekt for f in faelle)
    assert abs(je_projekt["buecherei-py"] - je_projekt["kasse-php"]) <= 1, je_projekt
    _anteil_zurueckgehalten(mit_fehler)
    _anteil_zurueckgehalten(sauber)
    schwer = sum(1 for f in faelle if f.kopf["schwierigkeit"] == "schwer")
    assert 4 * schwer >= len(faelle), f"{schwer} von {len(faelle)} schwer"
    assert sum(1 for f in sauber if "verdaechtig" in f.kopf) >= 2


def test_korpus_hat_readme():
    assert (k.KORPUS / "README.md").is_file()
    assert Path(k.KORPUS / "projekte").is_dir()
