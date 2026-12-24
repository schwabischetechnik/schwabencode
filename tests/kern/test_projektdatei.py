"""Kern-Leser für `.schwabencode/projekt.toml` nach 05 §9.

Ein Fall je Regel des Abschnitts: Pflichtfelder, Vorgaben, unbekannte Felder,
Typen, Befehlsnamen und die Namen in `[pruefungen]`. Fehler kommen je Feld zurück.
"""

import json

import pytest

from schwabencode_kern.definition import (
    Feldfehler,
    Projektdatei,
    SandboxWerte,
    projektdatei_lesen,
)

MINIMAL = """
[projekt]
beschreibung = "Ein kleines Projekt."

[befehle]
einrichten = ""
test = "pytest -q"
lint = ""
"""

VOLL = """
[projekt]
beschreibung = "Kurzbeschreibung."

[befehle]
einrichten = "pip install -e .[dev]"
test = "pytest -q"
lint = "ruff check ."
typen = "mypy src"

[sandbox]
abbild = "docker.io/library/python:3.13"
netz_beim_einrichten = false
speicher_mb = 2048
cpus = 4
zeitlimit_befehl_s = 600

[pruefungen]
sperrend = ["test", "lint"]
zusatz = ["typen"]

[sperrliste]
pfade = ["migrations/**", "**/auth/**"]

[deploy]
zeitlimit_s = 900
"""


def _felder(text: str, arbeitsort: str = "dev_ssh", erlaubte: tuple[str, ...] = ()) -> set[str]:
    ergebnis = projektdatei_lesen(text, arbeitsort, erlaubte)
    assert ergebnis.projekt is None
    return {f.feld for f in ergebnis.fehler}


def test_volle_datei_wird_gelesen():
    ergebnis = projektdatei_lesen(VOLL, "sandbox")
    assert ergebnis.fehler == ()
    assert ergebnis.projekt == Projektdatei(
        beschreibung="Kurzbeschreibung.",
        befehle={
            "einrichten": "pip install -e .[dev]",
            "test": "pytest -q",
            "lint": "ruff check .",
            "typen": "mypy src",
        },
        sandbox=SandboxWerte(
            abbild="docker.io/library/python:3.13",
            netz_beim_einrichten=False,
            speicher_mb=2048,
            cpus=4,
            zeitlimit_befehl_s=600,
        ),
        sperrend=("test", "lint"),
        zusatz=("typen",),
        sperrpfade=("migrations/**", "**/auth/**"),
        deploy_zeitlimit_s=900,
    )


def test_vorgaben_nach_05_9():
    ergebnis = projektdatei_lesen(MINIMAL, "dev_ssh")
    assert ergebnis.fehler == ()
    p = ergebnis.projekt
    assert p is not None
    assert p.sandbox == SandboxWerte(
        abbild="", netz_beim_einrichten=True, speicher_mb=4096, cpus=2, zeitlimit_befehl_s=900
    )
    assert p.sperrend == ("test", "lint")
    assert p.zusatz == ()
    assert p.sperrpfade == ()
    assert p.deploy_zeitlimit_s == 1800


def test_kein_gueltiges_toml_ist_ein_fehler_ohne_feld():
    ergebnis = projektdatei_lesen("[projekt\n", "sandbox")
    assert ergebnis.projekt is None
    assert len(ergebnis.fehler) == 1
    assert ergebnis.fehler[0].feld == ""
    assert "TOML" in ergebnis.fehler[0].meldung


def test_pflichtfelder_fehlen_je_feld():
    assert _felder("[projekt]\n[befehle]\n") == {
        "projekt.beschreibung",
        "befehle.einrichten",
        "befehle.test",
        "befehle.lint",
    }


def test_pflichttabellen_fehlen():
    assert _felder("") == {"projekt", "befehle"}


def test_beschreibung_darf_nicht_leer_sein():
    assert _felder(MINIMAL.replace('"Ein kleines Projekt."', '"  "')) == {"projekt.beschreibung"}


def test_test_darf_nicht_leer_sein_einrichten_und_lint_schon():
    assert _felder(MINIMAL.replace('"pytest -q"', '""')) == {"befehle.test"}


def test_unbekannte_tabelle_und_unbekannte_felder():
    text = MINIMAL + '\n[extra]\nx = 1\n[sandbox]\nfarbe = "rot"\n[deploy]\nzeit = 3\n'
    text = text.replace("[projekt]\n", '[projekt]\nname = "x"\n')
    assert _felder(text) == {"extra", "sandbox.farbe", "deploy.zeit", "projekt.name"}


def test_tabelle_mit_falschem_typ():
    text = "projekt = 1\n" + MINIMAL.replace("[projekt]\n", "[alt]\n").replace(
        'beschreibung = "Ein kleines Projekt."\n', ""
    )
    assert "projekt" in _felder(text)


def test_typen_der_felder():
    text = MINIMAL.replace('test = "pytest -q"', "test = 3") + (
        '\n[sandbox]\nabbild = 5\nnetz_beim_einrichten = "ja"\nspeicher_mb = 0\n'
        "cpus = true\nzeitlimit_befehl_s = -1\n"
        '[pruefungen]\nsperrend = "test"\nzusatz = [1]\n'
        '[sperrliste]\npfade = "a/**"\n'
        "[deploy]\nzeitlimit_s = 1.5\n"
    )
    assert _felder(text) == {
        "befehle.test",
        "sandbox.abbild",
        "sandbox.netz_beim_einrichten",
        "sandbox.speicher_mb",
        "sandbox.cpus",
        "sandbox.zeitlimit_befehl_s",
        "pruefungen.sperrend",
        "pruefungen.zusatz",
        "sperrliste.pfade",
        "deploy.zeitlimit_s",
    }


def test_befehlsname_muss_dem_muster_folgen():
    text = MINIMAL + 'Typen = "mypy"\n"a-b" = "x"\n"b\\n" = "x"\n' + f'{"a" * 32} = "x"\n'
    assert _felder(text) == {
        "befehle.Typen",
        "befehle.a-b",
        "befehle.b\n",
        f"befehle.{'a' * 32}",
    }


def test_befehlsname_mit_31_zeichen_ist_erlaubt():
    text = MINIMAL + f'{"a" * 31} = "x"\n'
    assert projektdatei_lesen(text, "dev_ssh").fehler == ()


def test_abbild_ist_pflicht_nur_bei_arbeitsort_sandbox():
    assert _felder(MINIMAL, "sandbox") == {"sandbox.abbild"}
    assert projektdatei_lesen(MINIMAL, "dev_ssh").fehler == ()


@pytest.mark.parametrize(
    "abbild", ["--privileged", "-v", "python:3.13 --rm", " python:3.13", "python\t3", "a\x00b"]
)
def test_abbild_mit_option_leerraum_oder_steuerzeichen_ist_ein_fehler(abbild: str):
    """A280: der Wert geht als Argument an `<laufzeit> run`; ein führendes `-` wäre eine Option."""
    text = MINIMAL + f"\n[sandbox]\nabbild = {json.dumps(abbild)}\n"
    assert _felder(text, "sandbox") == {"sandbox.abbild"}
    assert _felder(text, "dev_ssh") == {"sandbox.abbild"}  # auch dort kein gültiger Wert


def test_abbild_mit_register_und_digest_ist_erlaubt():
    text = MINIMAL + '\n[sandbox]\nabbild = "docker.io/library/python@sha256:abc"\n'
    assert projektdatei_lesen(text, "sandbox").fehler == ()


def test_unbekannter_arbeitsort_ist_ein_fehler():
    assert _felder(MINIMAL, "irgendwo") == {"arbeitsort"}


def test_namen_in_pruefungen_muessen_in_befehle_stehen():
    text = MINIMAL + '\n[pruefungen]\nsperrend = ["test", "bauen"]\nzusatz = ["typen"]\n'
    ergebnis = projektdatei_lesen(text, "dev_ssh")
    assert ergebnis.projekt is None
    assert set(ergebnis.fehler) == {
        Feldfehler("pruefungen.sperrend", "'bauen' steht nicht in [befehle]"),
        Feldfehler("pruefungen.zusatz", "'typen' steht nicht in [befehle]"),
    }


def test_namen_in_pruefungen_muessen_am_arbeitsort_erlaubt_sein():
    text = MINIMAL + 'typen = "mypy"\n\n[pruefungen]\nzusatz = ["typen"]\n'
    erlaubt = ("test", "lint")
    assert _felder(text, "dev_ssh", erlaubt) == {"pruefungen.zusatz"}
    # leere Liste heißt bei dev: alle Befehle; in der Sandbox gilt die Liste nie (02)
    assert projektdatei_lesen(text, "dev_ssh", ()).fehler == ()
    sandbox = text + '\n[sandbox]\nabbild = "python:3.13"\n'
    assert projektdatei_lesen(sandbox, "sandbox", erlaubt).fehler == ()


def test_mehrere_fehler_kommen_alle_zurueck():
    text = "[projekt]\n[befehle]\ntest = 1\n[extra]\n"
    assert _felder(text) == {
        "projekt.beschreibung",
        "befehle.einrichten",
        "befehle.test",
        "befehle.lint",
        "extra",
    }
