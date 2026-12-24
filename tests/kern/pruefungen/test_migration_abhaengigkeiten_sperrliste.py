"""Tabellen 08 Abschnitte 6, 7 und 9: Migration, Abhängigkeiten, Sperrliste."""

import re

import pytest

from schwabencode_kern.pruefungen import abhaengigkeiten, migration, sperrliste
from schwabencode_kern.pruefungen.diff import lesen_diff
from tests.hilfen.spec_tabelle import Zeile, faelle

# ---- Abschnitt 6: Migration -------------------------------------------------------------

# (Fall, Pfad, neuer Inhalt, Treffer-Regeln, zerstörend)
MIGRATION = [
    ("sql_datei", "db/001.sql", "SELECT 1;\n", {"migration:pfad"}, False),
    ("migrations_ordner", "app/migrations/0002_x.py", "x = 1\n", {"migration:pfad"}, False),
    ("alembic", "alembic/versions/ab12.py", "x = 1\n", {"migration:pfad"}, False),
    (
        "alter_table",
        "src/a.py",
        'db.execute("ALTER TABLE a ADD b INT")\n',
        {"migration:sql"},
        False,
    ),
    ("create_index", "src/a.py", 'q = "create index i on a(b)"\n', {"migration:sql"}, False),
    ("drop_table", "src/a.py", 'db.execute("DROP TABLE a")\n', {"migration:sql"}, True),
    ("truncate", "src/a.py", 'db.execute("TRUNCATE a")\n', {"migration:sql"}, True),
    ("drop_column", "src/a.py", "ALTER TABLE a DROP COLUMN b;\n", {"migration:sql"}, True),
    ("harmlos", "src/a.py", "x = 1\n", set(), False),
    ("wort_im_namen", "src/a.py", "drop_tables_zaehler = 1\n", set(), False),
    ("migrations_im_dateinamen", "src/migrations_hilfe.py", "x = 1\n", set(), False),
]


@pytest.mark.parametrize(
    ("pfad", "inhalt", "regeln", "zerstoerend"),
    [f[1:] for f in MIGRATION],
    ids=[f[0] for f in MIGRATION],
)
def test_migration_tabelle(bauen, pfad, inhalt, regeln, zerstoerend):
    ergebnis = migration.pruefen(bauen({pfad: (None, inhalt)}))
    assert {t.regel for t in ergebnis.treffer} == regeln
    assert ergebnis.bestanden and not ergebnis.sperrend
    ebenen = {e for e, _ in ergebnis.werkzeug}
    assert (ebenen == {"db", "security"}) is zerstoerend
    if not zerstoerend:
        assert not ergebnis.werkzeug


def test_migration_entfernte_zeile_zaehlt_nicht(bauen):
    ergebnis = migration.pruefen(bauen({"src/a.py": ('db.execute("DROP TABLE a")\n', "x = 1\n")}))
    assert not ergebnis.treffer


# ---- Abschnitt 7: Abhängigkeiten -------------------------------------------------------

DATEIEN = [
    ("pyproject.toml", True),
    ("sub/pyproject.toml", True),
    ("uv.lock", True),
    ("package.json", True),
    ("package-lock.json", True),
    ("pnpm-lock.yaml", True),
    ("yarn.lock", True),
    ("composer.json", True),
    ("composer.lock", True),
    ("go.mod", True),
    ("go.sum", True),
    ("Cargo.toml", True),
    ("Cargo.lock", True),
    ("Gemfile", True),
    ("Gemfile.lock", True),
    ("poetry.lock", True),
    ("requirements.txt", True),
    ("requirements-dev.txt", True),
    ("notes.txt", False),
    ("package.json.bak", False),
    ("src/requirements.py", False),
]


@pytest.mark.parametrize(("pfad", "erwartet"), DATEIEN, ids=[d[0] for d in DATEIEN])
def test_abhaengigkeitsdatei_tabelle(pfad, erwartet):
    assert abhaengigkeiten.ist_abhaengigkeitsdatei(pfad) is erwartet


def test_abhaengigkeiten_meldet_hinzugefuegte_und_entfernte_zeilen(bauen):
    ergebnis = abhaengigkeiten.pruefen(bauen({"requirements.txt": ("a==1\n", "a==2\nb==1\n")}))
    assert [t.regel for t in ergebnis.treffer] == [
        "abhaengigkeiten:entfernt",
        "abhaengigkeiten:hinzugefuegt",
        "abhaengigkeiten:hinzugefuegt",
    ]
    assert ergebnis.bestanden and not ergebnis.sperrend


def test_abhaengigkeiten_datei_ohne_zeilen_wird_trotzdem_genannt(bauen):
    ergebnis = abhaengigkeiten.pruefen(bauen({"go.sum": ("x\n", "x\n")}, diff=""))
    assert [t.regel for t in ergebnis.treffer] == ["abhaengigkeiten:datei"]


def test_abhaengigkeiten_ohne_aenderung(bauen):
    ergebnis = abhaengigkeiten.pruefen(bauen({"src/a.py": (None, "x = 1\n")}))
    assert not ergebnis.treffer


# ---- Abschnitt 9: Sperrliste ----------------------------------------------------------

# (Fall, Aufgabentext, erwartete Kategorien)
TEXT = [
    ("datenbank", "Neue Spalte in der Tabelle anlegen", ("datenbank",)),
    ("berechtigung", "Login mit Passwort erneuern", ("berechtigung",)),
    ("zahlung", "Rechnung und Preis anzeigen", ("zahlung",)),
    ("deploy", "Release auf den Server bringen", ("deploy",)),
    ("abhaengigkeiten", "Paket upgrade durchführen", ("abhaengigkeiten",)),
    ("geheimnisse", "Token und Zugangsdaten rotieren", ("geheimnisse",)),
    ("produktionsdaten", "Kundendaten sichern", ("produktionsdaten",)),
    (
        "mehrere_in_fester_reihenfolge",
        "Token im Login und Rechnung",
        ("berechtigung", "zahlung", "geheimnisse"),
    ),
    ("grossschreibung", "DATENBANK umbauen", ("datenbank",)),
    ("nichts", "Schaltfläche blau färben", ()),
]


@pytest.mark.parametrize(("text", "erwartet"), [t[1:] for t in TEXT], ids=[t[0] for t in TEXT])
def test_sperrliste_aus_text_tabelle(text, erwartet):
    assert sperrliste.aus_text(text) == erwartet


# (Fall, Pfad, Projektmuster, erwartete Kategorien)
PFADE = [
    ("migration", "app/migrations/0001.py", (), ("datenbank",)),
    ("sql_datei", "db/schema.sql", (), ("datenbank",)),
    ("auth_ordner", "src/auth/token.py", (), ("berechtigung",)),
    ("camel_case", "src/LoginController.php", (), ("berechtigung",)),
    ("mehrzahl", "src/policies/a.py", (), ("berechtigung",)),
    ("zahlung", "src/payment/a.py", (), ("zahlung",)),
    ("rechnung", "src/rechnung.py", (), ("zahlung",)),
    ("deploy_skript", ".schwabencode/deploy.sh", (), ("deploy", "schwabencode")),
    ("dockerfile", "Dockerfile.web", (), ("deploy",)),
    ("compose", "docker-compose.prod.yml", (), ("deploy",)),
    ("workflow", ".github/workflows/ci.yml", (), ("deploy",)),
    ("forgejo", ".forgejo/workflows/ci.yml", (), ("deploy",)),
    ("abhaengigkeit", "pyproject.toml", (), ("abhaengigkeiten",)),
    ("env", ".env.beispiel", (), ("geheimnisse",)),
    ("pem", "certs/a.pem", (), ("geheimnisse",)),
    ("secrets_ordner", "config/secrets/a.yml", (), ("geheimnisse",)),
    ("schwabencode_ordner", ".schwabencode/projekt.toml", (), ("schwabencode",)),
    ("projektmuster", "src/kern/a.py", ("src/kern/*",), ("projekt",)),
    ("projektmuster_trifft_nicht", "src/web/a.py", ("src/kern/*",), ()),
    ("harmlos", "src/format.py", (), ()),
    ("auth_als_teilwort_zaehlt_nicht", "src/author.py", (), ()),
    ("session_als_teilwort_zaehlt_nicht", "src/obsession.py", (), ()),
]


@pytest.mark.parametrize(
    ("pfad", "muster", "erwartet"), [p[1:] for p in PFADE], ids=[p[0] for p in PFADE]
)
def test_sperrliste_aus_diff_pfade_tabelle(bauen, pfad, muster, erwartet):
    eingabe = bauen({pfad: (None, "x = 1\n")})
    assert sperrliste.aus_diff([pfad], eingabe.diff, muster) == erwartet


# Je Kategorie der Tabelle 08 §9: ein Pfad, der den Diff in die Kategorie bringt (None: „—“).
BEISPIEL_PFAD = {
    "datenbank": "db/migrate/0001.py",
    "berechtigung": "src/auth/a.py",
    "zahlung": "src/payment/a.py",
    "deploy": "Dockerfile",
    "abhaengigkeiten": "pyproject.toml",
    "geheimnisse": ".env",
    "produktionsdaten": None,
    "schwabencode": ".schwabencode/projekt.toml",
    "projekt": "src/kern/a.py",
    "ausnahme": None,
}


@pytest.mark.parametrize("zeile", faelle("08-mechanische-pruefungen.md", "## 9. `sperrliste`"))
def test_sperrliste_kategorie(bauen, zeile: Zeile) -> None:
    """Jede Zeile der Tabelle 08 §9: Pfadmuster und jedes Stichwort führen in die Kategorie."""
    kategorie = zeile.name
    _, pfadmuster, stichwoerter = zeile.zellen
    pfad = BEISPIEL_PFAD[kategorie]
    assert (pfad is None) == (pfadmuster == "—" or kategorie == "ausnahme"), zeile
    if kategorie == "ausnahme":
        zeile_mit_ausweg = "x = 1  # schwabencode: gewollt symbolverlust — langer Grund\n"
        eingabe = bauen({"src/a.py": (None, zeile_mit_ausweg)})
        assert kategorie in sperrliste.aus_diff(["src/a.py"], eingabe.diff)
    elif pfad is not None:
        eingabe = bauen({pfad: (None, "x = 1\n")})
        muster = ("src/kern/*",) if kategorie == "projekt" else ()
        assert kategorie in sperrliste.aus_diff([pfad], eingabe.diff, muster)
    if stichwoerter != "—":
        woerter = re.findall(r"`([^`]+)`", stichwoerter)
        assert woerter, zeile
        for wort in woerter:
            assert kategorie in sperrliste.aus_text(f"Bitte {wort} ändern"), wort


# (Fall, hinzugefügte Zeile, Kategorie)
ZEILEN = [
    ("sql_in_code", 'db.execute("ALTER TABLE a ADD b INT")', "datenbank"),
    ("ausweg", "x = 1  # schwabencode: gewollt symbolverlust — langer Grund hier", "ausnahme"),
]


@pytest.mark.parametrize(
    ("zeile", "kategorie"), [z[1:] for z in ZEILEN], ids=[z[0] for z in ZEILEN]
)
def test_sperrliste_aus_diff_zeilen_tabelle(bauen, zeile, kategorie):
    eingabe = bauen({"src/a.py": (None, zeile + "\n")})
    assert kategorie in sperrliste.aus_diff(["src/a.py"], eingabe.diff)


def test_sperrliste_entfernte_zeile_zaehlt_nicht(bauen):
    eingabe = bauen({"src/a.py": ('db.execute("DROP TABLE a")\n', "x = 1\n")})
    assert sperrliste.aus_diff(["src/a.py"], eingabe.diff) == ()


def test_sperrliste_pruefung_traegt_kategorie_als_regel(bauen):
    ergebnis = sperrliste.pruefen(bauen({"pyproject.toml": ("a\n", "b\n")}))
    assert {t.regel for t in ergebnis.treffer} == {"abhaengigkeiten"}
    assert ergebnis.bestanden and not ergebnis.sperrend
    assert "abhaengigkeiten" in ergebnis.ausgabe


def test_sperrliste_pruefung_ohne_kategorie(bauen):
    ergebnis = sperrliste.pruefen(bauen({"src/format.py": (None, "x = 1\n")}))
    assert not ergebnis.treffer
    assert "keine Kategorie" in ergebnis.ausgabe


# (Fall, Pfad, Zeile, Datenbankbezug)
DATENBANKBEZUG = [
    ("migration_pfad", "db/001.sql", "x", True),
    ("sql_ddl", "src/a.py", 'q = "ALTER TABLE a ADD b INT"', True),
    ("select_from", "src/a.py", 'q = "SELECT a FROM t"', True),
    ("insert_into", "src/a.py", 'q = "insert into t values (1)"', True),
    ("laravel_where", "src/a.php", "$u = User::query()->where('a', 1)->get();", True),
    ("django_objects", "src/a.py", "u = User.objects.filter(a=1)", True),
    ("query_aufruf", "src/a.js", "db.query(sql)", True),
    ("join", "src/a.py", "x = a JOIN b", True),
    ("harmlos", "src/a.py", "x = a + b", False),
    ("wort_select_im_satz", "src/a.py", "# select the best option", False),
]


@pytest.mark.parametrize(
    ("pfad", "zeile", "erwartet"),
    [d[1:] for d in DATENBANKBEZUG],
    ids=[d[0] for d in DATENBANKBEZUG],
)
def test_datenbankbezug_tabelle(bauen, pfad, zeile, erwartet):
    eingabe = bauen({pfad: (None, zeile + "\n")})
    assert sperrliste.datenbankbezug([pfad], eingabe.diff) is erwartet


def test_diff_ohne_zeilen_ist_leer():
    assert lesen_diff("").zeilen == ()
