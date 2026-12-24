# SPDX-License-Identifier: EUPL-1.2
"""Belegwerkzeuge der Abnahme (Zielvertrag G-001, AC-02 bis AC-04). Nur Standardbibliothek.

    python3 werkzeuge/belege.py vergleich STUFE      Funktion der Stufe in abnahme.sh gegen 12 §5
    python3 werkzeuge/belege.py uebersprungen N LOG  pytest-Zusammenfassungen im Abnahmelog
    python3 werkzeuge/belege.py tabellen STUFE IDS   Tabellenzeilen gegen gesammelte Testfälle

Jeder Unterbefehl schreibt seine Feststellungen nach stdout und endet mit 0 (in Ordnung) oder 1.
Die Zeile `exit=<code>` hängt der Aufrufer (werkzeuge/abnahme.sh) an die Protokolldatei an.
"""

import re
import sys
from pathlib import Path
from typing import NamedTuple

WURZEL = Path(__file__).resolve().parents[1]
TABELLE_12 = "docs/spec/12-tests-und-abnahme.md"
ANNAHMEN = "docs/annahmen.md"
URSPRUNG = "6950985"  # Fassung der Tabelle beim Start des Baus (Zielvertrag G-001, AC-02)
# Diese Fassung liegt als Datei bei, damit die Abnahme auch in einem Klon ohne Geschichte läuft.
URSPRUNG_TABELLE_12 = f"werkzeuge/ursprung/12-tests-und-abnahme-{URSPRUNG}.md"

# Je Stufe die in ihr umgesetzten Tabellen: Datei, Überschriftsanfang des Abschnitts, Testdatei.
TABELLEN = {
    "B0": [("docs/spec/01-architektur.md", "## 6.", "tests/architektur/test_architektur.py")],
}


class Zeilentabelle(NamedTuple):
    """Eine Tabelle der Spezifikation mit Testfällen je Zeile (Bauauftrag §4 Punkt 3).

    `tests` nennt `datei::name` oder `datei::praefix*` (Präfix vor dem `*`). `faelle` ist die
    eingefrorene Fallzahl: Fällt ein Fall weg oder kommt einer dazu, schlägt die Prüfung an. Mit
    `tabelle` (Datei, Überschrift, Nummer der Tabelle im Abschnitt) wird die Spec-Tabelle gelesen.
    Dann gilt immer: Fallzahl >= Zeilenzahl, und zu jeder Zeile i gibt es einen Fall, dessen
    Kennung mit `z<i, zweistellig>` beginnt (`test_x[z03-name]`) oder den Zeilennamen als ganzes
    Wort enthält (`test_x[geheimnis-aws-key]`). Eine eingefrorene Zahl macht eine
    Tabelle mit weniger Fällen als Zeilen also nie grün. `tabelle = None` heißt: Die Spezifikation
    hat dazu keine Tabelle (Liste im Text oder Verzeichnis), nur die Fallzahl wird geprüft.
    """

    titel: str
    tabelle: tuple[str, str, int] | None
    tests: tuple[str, ...]
    faelle: int


_C = "docs/spec/08-mechanische-pruefungen.md"
_K = "tests/kern/pruefungen/test_migration_abhaengigkeiten_sperrliste.py"
_P = "tests/kern/pruefungen/test_plan_kandidaten_befehle.py"
_D = "tests/kern/test_definitionen_laden.py"
_S1 = "docs/spec/01-architektur.md"
_S3 = "docs/spec/03-zustandsmaschine.md"
_S5 = "docs/spec/05-schrittdefinitionen.md"
_S6 = "docs/spec/06-llm-und-arbeitsschleife.md"
_S12 = "docs/spec/12-tests-und-abnahme.md"
_T3K = "tests/kern/test_tabellen_03_kette.py"
_T3W = "tests/kern/test_tabellen_03_wirkungen.py"
_T5 = "tests/kern/test_tabellen_05.py"
_T67 = "tests/kern/test_tabellen_06_07.py"
_B0 = "tests/architektur/test_tabellen_b0.py"
_S11 = "docs/spec/11-messung-m0.md"
_TA = "tests/kern/test_auswertung.py"
_TM = "tests/kern/test_messen.py"

ZEILENTABELLEN: dict[str, list[Zeilentabelle]] = {
    "B1": [
        Zeilentabelle(
            "05 §1 die 24 Schrittordner", None, (f"{_D}::test_mitgelieferte_definition_laedt",), 24
        ),
        Zeilentabelle(
            "05 §10 Prompts ohne Betreiberdaten",
            None,
            (f"{_D}::test_prompts_enthalten_keine_betreiberdaten",),
            24,
        ),
        Zeilentabelle(
            "05 §10 Schein-Antworten gegen das Schema",
            None,
            (f"{_D}::test_schein_antwort_passt_zum_schema",),
            68,  # A281; 47 bis B1, dazu 21 Schein-Antworten aus B4 bis B8, keine entfernt
        ),
        Zeilentabelle(
            "05 §10 nötige Schein-Dateien je Definition",
            None,
            (f"{_D}::test_jede_definition_hat_die_noetigen_schein_dateien",),
            24,
        ),
        Zeilentabelle(
            "05 §3 Quellenkatalog",
            ("docs/spec/05-schrittdefinitionen.md", "## 3. Quellenkatalog", 1),
            (f"{_D}::test_quelle_aus_dem_katalog",),
            28,
        ),
        Zeilentabelle(
            "03 §10 unveränderliche Regeln R1 bis R12",
            ("docs/spec/03-zustandsmaschine.md", "## 10. Unveränderliche Regeln", 1),
            ("tests/kern/test_kette_eigenschaften.py::test_regel",),
            12,
        ),
        Zeilentabelle(
            "09 §3 Rechtematrix",
            ("docs/spec/09-oberflaeche-und-rechte.md", "## 3. Rollen und Rechtematrix", 1),
            ("tests/kern/test_rollen.py::test_matrix_zelle",),
            132,
        ),
        Zeilentabelle(
            "10 §3 Vorprüfungen V1 bis V10",
            ("docs/spec/10-deploy.md", "## 3. Vorprüfungen", 1),
            ("tests/kern/test_deploy_vorpruefungen.py::test_vorpruefung",),
            10,
        ),
        Zeilentabelle(
            "08 §3 geheimnisse",
            (_C, "## 3. `geheimnisse`", 1),
            ("tests/kern/pruefungen/test_geheimnisse.py::test_regel_treffer_und_nichttreffer",),
            60,  # 58 bis B1, dazu zwei Fälle privater_schluessel (B3, K9b PEM)
        ),
        Zeilentabelle(
            "08 §4 symbolverlust",
            (_C, "## 4. `symbolverlust`", 1),
            (
                "tests/kern/pruefungen/test_symbolverlust.py::test_symbolverlust_tabelle",
                "tests/kern/pruefungen/test_symbolverlust.py::test_pruefbar_tabelle",
            ),
            28,
        ),
        Zeilentabelle(
            "08 §5 tests_abgeschwaecht",
            (_C, "## 5. `tests_abgeschwaecht`", 1),
            (
                "tests/kern/pruefungen/test_tests_abgeschwaecht.py::test_tests_abgeschwaecht_tabelle",
                "tests/kern/pruefungen/test_tests_abgeschwaecht.py::test_ist_testdatei_tabelle",
            ),
            23,
        ),
        Zeilentabelle("08 §6 migration", None, (f"{_K}::test_migration_tabelle",), 11),
        Zeilentabelle("08 §6 Datenbankbezug", None, (f"{_K}::test_datenbankbezug_tabelle",), 10),
        Zeilentabelle(
            "08 §7 Abhängigkeitsdateien", None, (f"{_K}::test_abhaengigkeitsdatei_tabelle",), 21
        ),
        Zeilentabelle(
            "08 §9 sperrliste",
            (_C, "## 9. `sperrliste`", 1),
            (
                f"{_K}::test_sperrliste_kategorie",
                f"{_K}::test_sperrliste_aus_diff_pfade_tabelle",
                f"{_K}::test_sperrliste_aus_text_tabelle",
            ),
            42,
        ),
        Zeilentabelle("08 §8 Plan-Abdeckung", None, (f"{_P}::test_plan_abdeckung_tabelle",), 6),
        Zeilentabelle(
            "08 §10 kandidaten",
            (_C, "## 10. `kandidaten`", 1),
            (f"{_P}::test_kandidat_zeile", f"{_P}::test_kandidaten_tabelle"),
            30,
        ),
        Zeilentabelle("08 §11 Befehle", None, (f"{_P}::test_befehle_tabelle",), 8),
        Zeilentabelle(
            "07 §6 feste git-Aufrufe",
            ("docs/spec/07-arbeitsplatz.md", "## 6. Feste git-Aufrufe", 1),
            ("tests/kern/test_arbeitsplatz_lokal.py::test_feste_git_aufrufe",),
            26,
        ),
        Zeilentabelle(
            "03 §2 Aufgabenzustände",
            (_S3, "## 2. Zustände", 1),
            (f"{_T3K}::test_tab_aufgabenzustaende",),
            4,
        ),
        Zeilentabelle(
            "03 §2 Schrittlaufzustände",
            (_S3, "## 2. Zustände", 2),
            (f"{_T3K}::test_tab_laufzustaende",),
            7,
        ),
        Zeilentabelle(
            "03 §3 Hauptkette",
            (_S3, "## 3. Hauptkette", 1),
            tuple(
                f"{_T3K}::test_tab_hauptkette_{s}"
                for s in ("katalog", "vorgabe", "ausfuehrer", "annahme")
            ),
            68,
        ),
        Zeilentabelle(
            "03 §3 Unterläufe",
            (_S3, "## 3. Hauptkette", 2),
            (f"{_T3K}::test_tab_unterlaeufe",),
            4,
        ),
        Zeilentabelle(
            "03 §4 Fehlerkette",
            (_S3, "## 4. Fehlerkette", 1),
            tuple(
                f"{_T3K}::test_tab_fehlerkette_{s}"
                for s in ("katalog", "vorgabe", "ausfuehrer", "annahme")
            ),
            20,
        ),
        Zeilentabelle(
            "03 §5 Wirkungen Hauptkette",
            (_S3, "## 5. Wirkungen", 1),
            (f"{_T3W}::test_hauptkette",),
            23,
        ),
        Zeilentabelle(
            "03 §5 Wirkungen Fehlerkette",
            (_S3, "## 5. Wirkungen", 2),
            (f"{_T3W}::test_fehlerkette",),
            6,
        ),
        Zeilentabelle(
            "03 §5 Zurückweisungen",
            (_S3, "## 5. Wirkungen", 3),
            (f"{_T3W}::test_zurueckweisung",),
            8,
        ),
        Zeilentabelle(
            "03 §6 menschliche Entscheidungen",
            (_S3, "## 6. Menschliche Entscheidungen", 1),
            (f"{_T3K}::test_tab_menschliche_entscheidungen",),
            8,
        ),
        Zeilentabelle(
            "03 §7 Pflichtschritte",
            (_S3, "## 7. Klasse und Pflichtschritte", 1),
            (f"{_T3K}::test_tab_pflichtschritte",),
            24,
        ),
        Zeilentabelle(
            "03 §7 Überspringen von Hand",
            (_S3, "## 7. Klasse und Pflichtschritte", 2),
            (f"{_T3K}::test_tab_ueberspringen_von_hand",),
            22,
        ),
        Zeilentabelle(
            "03 §8 Ereignisse von außen",
            (_S3, "## 8. Ereignisse von außen", 1),
            (f"{_T3K}::test_tab_ereignisse",),
            18,
        ),
        Zeilentabelle(
            "04 §3 Etiketten",
            ("docs/spec/04-forgejo.md", "## 3. Etiketten", 1),
            ("tests/kern/test_tabellen_04.py::test_etiketten",),
            6,
        ),
        Zeilentabelle(
            "05 §1 Laufkennung zu Ordner",
            (_S5, "## 1. Dateien einer Schrittdefinition", 1),
            (f"{_T5}::test_laufkennung_zu_ordner",),
            6,
        ),
        Zeilentabelle(
            "05 §4 Zerlegung", (_S5, "## 4. Eingabepaket", 1), (f"{_T5}::test_zerlegung",), 2
        ),
        Zeilentabelle(
            "05 §6 Befundfelder", (_S5, "## 6. Befund", 1), (f"{_T5}::test_befundfeld",), 9
        ),
        Zeilentabelle(
            "05 §7 Prüffelder", (_S5, "## 7. Belegprüfung", 1), (f"{_T5}::test_pruefungsfeld",), 4
        ),
        Zeilentabelle(
            "05 §7 Ergebnis zu Status",
            (_S5, "## 7. Belegprüfung", 2),
            (f"{_T5}::test_ergebnis_zu_status",),
            3,
        ),
        Zeilentabelle("05 §8 Planfelder", (_S5, "## 8. Plan", 1), (f"{_T5}::test_planfeld",), 9),
        Zeilentabelle(
            "05 §9 Überschreiben",
            (_S5, "## 9. Projektdatei", 1),
            (f"{_T5}::test_ueberschreiben",),
            3,
        ),
        Zeilentabelle(
            "05 §10 Audit-Ebenen",
            (_S5, "## 10. Die Schritte im Einzelnen", 1),
            (f"{_T5}::test_audit_ebene",),
            6,
        ),
        Zeilentabelle(
            "05 §10 Linsen",
            (_S5, "## 10. Die Schritte im Einzelnen", 2),
            (f"{_T5}::test_linse",),
            3,
        ),
        Zeilentabelle(
            "06 §1 schema_modus",
            (_S6, "## 1. LLM-Gateway", 1),
            (f"{_T67}::test_schema_modus",),
            3,
        ),
        Zeilentabelle(
            "06 §1 Fehlerfälle",
            (_S6, "## 1. LLM-Gateway", 2),
            (f"{_T67}::test_fehlerfaelle",),
            11,
        ),
        Zeilentabelle(
            "07 §2 git im Worker",
            ("docs/spec/07-arbeitsplatz.md", "## 2. git im Worker", 1),
            (f"{_T67}::test_git_im_worker",),
            14,
        ),
        Zeilentabelle(
            "08 §1 Überblick",
            (_C, "## 1. Überblick", 1),
            ("tests/kern/pruefungen/test_tabellen_08_ueberblick.py::test_ueberblick",),
            10,
        ),
    ],
    "B0": [
        Zeilentabelle(
            "01 §1 Bausteine", (_S1, "## 1. Bausteine", 1), (f"{_B0}::test_baustein",), 3
        ),
        Zeilentabelle(
            "01 §3 Kernpaket", (_S1, "## 3. Kernpaket", 1), (f"{_B0}::test_kernmodul",), 22
        ),
        Zeilentabelle(
            "01 §4 Django-Apps", (_S1, "## 4. Django-Projekt", 1), (f"{_B0}::test_django_app",), 6
        ),
        Zeilentabelle(
            "01 §5 Laufzeitpakete",
            (_S1, "## 5. Abhängigkeiten", 1),
            (f"{_B0}::test_laufzeitpaket",),
            8,
        ),
        Zeilentabelle(
            "01 §7 Einstellungen",
            (_S1, "## 7. Einstellungen", 1),
            (f"{_B0}::test_einstellung",),
            15,
        ),
        Zeilentabelle(
            "12 §1 Testarten", (_S12, "## 1. Testarten", 1), (f"{_B0}::test_testart",), 6
        ),
        Zeilentabelle("12 §2 Befehle", (_S12, "## 2. Befehle", 1), (f"{_B0}::test_befehl",), 6),
        Zeilentabelle(
            "12 §3 Testdienste",
            (_S12, "## 3. Testumgebung", 1),
            (f"{_B0}::test_testdienst",),
            4,
        ),
        Zeilentabelle(
            "12 §3 Forgejo-Einrichtung",
            (_S12, "## 3. Testumgebung", 2),
            (f"{_B0}::test_forgejo_einrichtung",),
            5,
        ),
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe",
            (_S12, "## 4. Ende-zu-Ende", 1),
            (f"{_B0}::test_ablauf",),
            20,
        ),
        Zeilentabelle(
            "12 §5 Abnahme je Baustufe",
            (_S12, "## 5. Abnahme je Baustufe", 1),
            (f"{_B0}::test_abnahme_stufe",),
            11,
        ),
    ],
    "B2": [
        Zeilentabelle(
            "11 §2 Prüfarten",
            (_S11, "## 2. Prüfarten", 1),
            (f"{_TM}::test_pruefart",),
            5,
        ),
        Zeilentabelle(
            "11 §3 Umfang des gebauten Korpus",
            (_S11, "### Umfang des gebauten Korpus", 1),
            ("tests/kern/test_korpus.py::test_mindestmengen_und_verteilung",),
            5,
        ),
        Zeilentabelle(
            "11 §6 Kennzahlen je Modell und Prüfart",
            (_S11, "### Kennzahlen je Modell und Prüfart", 1),
            (f"{_TA}::test_kennzahl",),
            10,
        ),
        Zeilentabelle(
            "11 §7 Urteil je Prüfart",
            (_S11, "## 7. Vom Messergebnis zu den Einstellungen", 1),
            (f"{_TA}::test_urteil",),
            3,
        ),
        Zeilentabelle(
            "11 §7 Profile",
            (_S11, "## 7. Vom Messergebnis zu den Einstellungen", 2),
            (f"{_TA}::test_profil",),
            2,
        ),
    ],
    # A695: Bis die sieben Abläufe gebaut sind (W5c-2), ist `tabellen B3` ehrlich rot. Die Tabellen
    # aus 09 und 04, die tests/web zeilenweise belegt, kommen mit den eingefrorenen Fallzahlen dazu.
    "B3": [
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe der Zeile B3",
            None,
            (
                "tests/e2e/test_s01_einrichten.py::test_S01*",
                "tests/e2e/test_s02a_hand.py::test_S02a*",
                "tests/e2e/test_s06a_rechte.py::test_S06a*",
                "tests/e2e/test_s07_handeingriffe.py::test_S07*",
                "tests/e2e/test_s08_ausfall.py::test_S08*",
                "tests/e2e/test_s09_schutzschalter.py::test_S09*",
                "tests/e2e/test_s18_mtls.py::test_S18*",
            ),
            9,  # S08 mit Handweg und zwei Varianten des KI-Wegs (A813, A1691)
        ),
        Zeilentabelle(
            "04 §9 Abgleich",
            ("docs/spec/04-forgejo.md", "## 9. Abgleich", 1),
            ("tests/web/test_forgejo_abgleich.py::test_abgleich_zeile",),
            11,
        ),
    ],
    "B4": [
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe der Zeile B4",
            None,
            (
                "tests/e2e/test_s05_plan_review.py::test_S05*",
                "tests/e2e/test_s15_chat.py::test_S15*",
            ),
            2,
        ),
    ],
    "B5": [
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe der Zeile B5 (S14 zurückgestellt, A1679)",
            None,
            (
                "tests/e2e/test_arbeitsplatz_vertrag.py::*",
                "tests/e2e/test_s10_worker_abbruch.py::test_S10*",
                "tests/e2e/test_s20_umsetzung_sandbox.py::test_S20*",
            ),
            67,
        ),
    ],
    "B6": [
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe der Zeile B6",
            None,
            (
                "tests/e2e/test_s04_bekannter_fehler.py::test_S04*",
                "tests/e2e/test_s19_klasse_sperrliste.py::test_S19*",
            ),
            3,
        ),
    ],
    "B7": [
        Zeilentabelle(
            "12 §4 Ende-zu-Ende-Abläufe der Zeile B7",
            None,
            (
                "tests/e2e/test_s02_ganz.py::test_S02_ganz*",
                "tests/e2e/test_s03_auslieferung.py::test_S*",
            ),
            5,
        ),
    ],
}


# Stufen, die ausdrücklich keine eigene Tabelle umsetzen, mit der Annahme, die das begründet.
# Nur so wird `tabellen` für eine Stufe ohne Einträge grün (A282).
OHNE_TABELLE: dict[str, str] = {}


def tabellenzeile(text: str, stufe: str) -> list[str]:
    """Abnahmekommandos der Zeile `stufe` aus Abschnitt 5 der Tabelle, ohne Rückstriche."""
    abschnitt = text.split("## 5. Abnahme je Baustufe", 1)[1].split("\n## 6.", 1)[0]
    for zeile in abschnitt.splitlines():
        zellen = [z.strip() for z in zeile.strip().strip("|").split("|")]
        if len(zellen) >= 3 and zellen[0] == stufe:
            roh = zellen[2].replace("`", "")
            return [k.strip() for k in roh.split(" · ") if k.strip()]
    raise LookupError(f"Zeile {stufe} nicht in {TABELLE_12} Abschnitt 5")


def funktionskommandos(skript: str, stufe: str) -> list[str]:
    """Kommandozeilen der Funktion der Stufe, ohne Kommentare und ohne das Präfix `ent `.

    `ent sh -c '<Kette>'` gilt als Präfix um eine Kette, die ganz in einem Container laufen muss
    (B2: `… && …` über einen Ordner in /tmp). Verglichen wird die Kette in den Hochkommas."""
    treffer = re.search(rf"^{stufe.lower()}\(\) \{{\n(.*?)^\}}", skript, re.S | re.M)
    if treffer is None:
        raise LookupError(f"Funktion {stufe.lower()}() nicht in werkzeuge/abnahme.sh")
    kommandos = []
    for zeile in treffer.group(1).splitlines():
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#"):
            continue
        huelle = re.fullmatch(r"ent sh -c '([^']*)'", zeile)
        kommandos.append(huelle.group(1) if huelle else zeile.removeprefix("ent ").strip())
    return kommandos


def annahme_belegt(annahmen: str, stufe: str) -> bool:
    """Eine Annahmenzeile nennt „12 §5“, die Stufe als ganzes Wort und den Ursprungscommit."""
    wort = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(stufe)}(?![A-Za-z0-9_])")
    return any(
        "12 §5" in z and wort.search(z) is not None and URSPRUNG in z
        for z in annahmen.splitlines()
        if z.startswith("A")
    )


def vergleich(stufe: str) -> int:
    ausgang = 0
    aktuell = tabellenzeile((WURZEL / TABELLE_12).read_text(encoding="utf-8"), stufe)
    skript = (WURZEL / "werkzeuge" / "abnahme.sh").read_text(encoding="utf-8")
    funktion = funktionskommandos(skript, stufe)
    print(f"Tabelle 12 §5, Zeile {stufe} (aktuell): {aktuell}")
    print(f"Funktion {stufe.lower()}() in abnahme.sh:  {funktion}")
    if aktuell == funktion:
        print("Vergleich 1: gleich (keines fehlt, keines ist verändert oder hinzugefügt)")
    else:
        print("Vergleich 1: ABWEICHUNG")
        ausgang = 1

    alt_text = (WURZEL / URSPRUNG_TABELLE_12).read_text(encoding="utf-8")
    alt = tabellenzeile(alt_text, stufe)
    print(f"Tabelle 12 §5, Zeile {stufe} (Commit {URSPRUNG}): {alt}")
    if alt == aktuell:
        print(f"Vergleich 2: Zeile gleich der Fassung in {URSPRUNG}")
    else:
        annahmen = (WURZEL / ANNAHMEN).read_text(encoding="utf-8")
        belegt = annahme_belegt(annahmen, stufe)
        print(f"Vergleich 2: Zeile weicht von {URSPRUNG} ab; Eintrag in {ANNAHMEN}: {belegt}")
        if not belegt:
            ausgang = 1
    return ausgang


ZUSAMMENFASSUNG = re.compile(
    r"^(?:=+ )?"  # bei pytest ohne -q steht die Zeile zwischen Gleichheitszeichen
    r"(?P<teile>(?:\d+ [a-z]+(?: \(\d+ [a-z]+\))?(?:, )?)+)"  # `35 passed`, `1 failed, 4 passed`
    r" in [\d.]+s(?: \([\d:]+\))?(?: =+)?$"  # `in 4.02s`, optional `(0:00:04)`
)
ZAHL = re.compile(r"(\d+) ([a-z]+)")


def pytest_zusammenfassungen(log: str) -> list[dict[str, int]]:
    """Alle pytest-Schlusszeilen (`35 passed in 4.0s`) als Zähler je Ergebnisart."""
    gefunden = []
    for zeile in log.splitlines():
        treffer = ZUSAMMENFASSUNG.match(zeile.strip())
        if treffer:
            gefunden.append({art: int(n) for n, art in ZAHL.findall(treffer.group("teile"))})
    return gefunden


def uebersprungen(erwartet: int, logpfad: str) -> int:
    zusammenfassungen = pytest_zusammenfassungen(Path(logpfad).read_text(encoding="utf-8"))
    ausgang = 0
    for nr, z in enumerate(zusammenfassungen, 1):
        print(f"pytest-Lauf {nr}: {z}")
        schlecht = {a: z[a] for a in ("skipped", "xfailed", "xpassed", "failed", "error") if a in z}
        if schlecht:
            print(f"  NICHT in Ordnung: {schlecht}")
            ausgang = 1
    print(f"Zusammenfassungen gefunden: {len(zusammenfassungen)}, erwartet: {erwartet}")
    if len(zusammenfassungen) != erwartet:
        ausgang = 1
    return ausgang


def tabellenzellen(text: str, ueberschrift: str, nr: int = 1) -> list[list[str]]:
    """Alle Zellen aller Datenzeilen der `nr`-ten Tabelle im Abschnitt (ohne Kopf und Trenner)."""
    abschnitt = ("\n" + text).split(f"\n{ueberschrift}", 1)[1].split("\n## ", 1)[0]
    zeilen_aus: list[list[str]] = []
    gezaehlt = 0
    in_tabelle = False
    zeilen = abschnitt.splitlines()
    for i, zeile in enumerate(zeilen):
        if zeile.startswith("|"):
            if not in_tabelle:
                gezaehlt += 1
            in_tabelle = True
            if gezaehlt != nr:
                continue
            folgezeile = zeilen[i + 1] if i + 1 < len(zeilen) else ""
            ist_kopf = bool(re.fullmatch(r"\|[-:| ]+\|?", folgezeile.strip()))
            zellen = [z.strip() for z in zeile.strip().strip("|").split("|")]
            erste = zellen[0].replace("`", "").strip("*")
            if erste and not set(erste) <= set("-: ") and erste != "Test" and not ist_kopf:
                zeilen_aus.append(zellen)
        else:
            if in_tabelle and gezaehlt == nr:
                break
            in_tabelle = False
    if gezaehlt < nr:
        raise LookupError(f"Tabelle {nr} fehlt unter {ueberschrift!r}")
    return zeilen_aus


def tabellenzeilen(text: str, ueberschrift: str, nr: int = 1) -> list[str]:
    """Erste Spalte (ohne Rückstriche) aller Datenzeilen der `nr`-ten Tabelle im Abschnitt."""
    return [z[0].replace("`", "").strip("*") for z in tabellenzellen(text, ueberschrift, nr)]


def _meine_faelle(z: Zeilentabelle, faelle: list[str]) -> list[str]:
    """Die gesammelten Fallkennungen, die zu den Tests der Tabelle gehören."""
    meine = []
    for f in faelle:
        name = f.split("[", 1)[0]
        for test in z.tests:
            if name.startswith(test[:-1]) if test.endswith("*") else name == test:
                meine.append(f)
                break
    return meine


def _zeile_gedeckt(nr: int, name: str, fall: str) -> bool:
    """Fall gehört zu Zeile `nr`: Kennung beginnt mit `z<nr>` oder nennt den Namen als Wort."""
    kennung = fall.split("[", 1)[1] if "[" in fall else ""
    if re.match(rf"z{nr:02d}[-\]]", kennung):
        return True
    return (
        bool(name)
        and re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", kennung) is not None
    )


def zeilentabellen(stufe: str, faelle: list[str]) -> int:
    ausgang = 0
    for z in ZEILENTABELLEN.get(stufe, []):
        treffer = len(_meine_faelle(z, faelle))
        zeilen: list[str] | None = None
        if z.tabelle is not None:
            datei, ueberschrift, nr = z.tabelle
            zeilen = tabellenzeilen((WURZEL / datei).read_text(encoding="utf-8"), ueberschrift, nr)
        schlecht = []
        if treffer != z.faelle:
            schlecht.append(f"Fallzahl {treffer}, eingefroren {z.faelle}")
        if zeilen is not None and treffer < len(zeilen):
            schlecht.append(f"weniger Fälle ({treffer}) als Zeilen ({len(zeilen)})")
        if zeilen is not None:
            meine = _meine_faelle(z, faelle)
            # Jede Zeile braucht ihren eigenen Fall: ein Fall deckt höchstens eine Zeile.
            verbraucht: set[int] = set()
            fehlt = []
            for i, name in enumerate(zeilen, 1):
                frei = [
                    k
                    for k, f in enumerate(meine)
                    if k not in verbraucht and _zeile_gedeckt(i, name, f)
                ]
                if frei:
                    verbraucht.add(frei[0])
                else:
                    fehlt.append(f"z{i:02d} {name}")
            if fehlt:
                schlecht.append(f"Zeilen ohne eigenen Fall: {fehlt}")
        zeilentext = "ohne Spec-Tabelle" if zeilen is None else f"{len(zeilen)} Zeilen in der Spec"
        print(f"{z.titel}: {zeilentext}, {treffer} Fälle ({', '.join(z.tests)})")
        if schlecht:
            print(f"  NICHT in Ordnung: {'; '.join(schlecht)}")
            ausgang = 1
        else:
            print("  Fallzahl wie eingefroren, keine Zeile ohne Fall")
    return ausgang


def tabellen(stufe: str, idspfad: str) -> int:
    gesammelt = [z.strip() for z in Path(idspfad).read_text(encoding="utf-8").splitlines()]
    faelle = [z for z in gesammelt if "::" in z]
    if stufe in OHNE_TABELLE:
        print(f"{stufe} setzt keine eigene Tabelle der Spezifikation um: {OHNE_TABELLE[stufe]}")
        return 0
    if not TABELLEN.get(stufe) and not ZEILENTABELLEN.get(stufe):
        # Eine vergessene Stufe darf nicht grün sein: keine Prüfung ist kein Beleg (A282).
        print(f"NICHT in Ordnung: für {stufe} ist keine Tabelle eingetragen")
        return 1
    ausgang = 0
    for datei, ueberschrift, testdatei in TABELLEN.get(stufe, []):
        zeilen = tabellenzeilen((WURZEL / datei).read_text(encoding="utf-8"), ueberschrift)
        meine = [f for f in faelle if f.startswith(testdatei + "::")]
        namen = {f.split("::", 1)[1].split("[", 1)[0] for f in meine}
        fehlt = [z for z in zeilen if z not in namen]
        print(f"{datei} {ueberschrift}: {len(zeilen)} Zeilen, {testdatei}: {len(meine)} Fälle")
        if fehlt or len(zeilen) != len(meine):
            print(f"  NICHT in Ordnung, Zeilen ohne gleichnamigen Test: {fehlt}")
            ausgang = 1
        else:
            print("  jede Zeile hat einen gleichnamigen Test, Zeilenzahl = Fallzahl")
    return max(ausgang, zeilentabellen(stufe, faelle))


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 3 and argv[1] == "vergleich":
            return vergleich(argv[2])
        if len(argv) == 4 and argv[1] == "uebersprungen":
            return uebersprungen(int(argv[2]), argv[3])
        if len(argv) == 4 and argv[1] == "tabellen":
            return tabellen(argv[2], argv[3])
    except (LookupError, OSError) as fehler:
        print(f"FEHLER: {fehler}")
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
