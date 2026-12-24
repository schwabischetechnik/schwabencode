#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Abnahme je Baustufe nach docs/spec/12-tests-und-abnahme.md Abschnitt 5.
#
#   bash werkzeuge/abnahme.sh STUFE [BELEGORDNER]      (oder: make abnahme STUFE=B0)
#
# Ablauf: `make pruefen`, dann die Funktionen aller Stufen bis zur gewählten, dann die Belege.
# Je Stufe gibt es genau eine Funktion mit den Kommandos ihrer Zeile in der Tabelle, in der Reihenfolge
# der Tabelle und ohne Zutat. Der Vergleich dieser Funktion mit der Tabelle ist selbst ein Beleg
# (werkzeuge/belege.py vergleich). `ent` ist nur das Präfix für Kommandos im Entwicklungscontainer;
# der Vergleich lässt es weg.
#
# Der Ordner für die Belege kommt aus dem zweiten Parameter oder aus der Umgebungsvariablen BELEGORDNER
# und steht nirgends fest im Repo. Fehlt beides, legt das Skript einen temporären Ordner an und nennt ihn.
# Belege je Stufe unter <Belegordner>/<Zielvertrag>/<Stufe>/ (Zielvertrag aus ZIELVERTRAG, Vorgabe G-001):
#   abnahme.log, vergleich.log, uebersprungen.log, tabellen.log, jeweils mit `exit=<code>` als letzter Zeile.
#
# Der Exit-Code ist 0 nur, wenn Abnahme und alle Belege in Ordnung sind.
set -uo pipefail

cd "$(dirname "$0")/.."

STUFEN=(B0 B1 B2 B3 B4 B5 B6 B7) # in der Reihenfolge der Tabelle; jede weitere Stufe kommt mit ihrer Baustufe hinzu

ent() {
    docker compose -f compose.test.yml run --rm -T -u "$(id -u):$(id -g)" entwicklung "$@"
}

b0() {
    make abbild
    ent pytest tests/architektur
    test -f LICENSE
    docker compose -f compose.yml config -q
    docker compose -f compose.test.yml config -q
}

b1() {
    ent pytest tests/kern/pruefungen tests/kern/test_git.py tests/kern/test_dienst.py tests/kern/test_definitionen_laden.py tests/kern/test_kette.py tests/kern/test_kette_eigenschaften.py tests/kern/test_rollen.py tests/kern/test_paket_eigenschaften.py tests/kern/test_befund.py tests/kern/test_kommentar_eigenschaften.py tests/kern/test_ausfuehrer.py tests/kern/test_deploy_vorpruefungen.py
}

b2() {
    ent pytest tests/kern/test_korpus.py tests/kern/test_auswertung.py tests/kern/test_auslesen.py
    # Eine Hülle `sh -c`, damit die ganze Kette in einem Container läuft (/tmp/m0 lebt nur dort).
    ent sh -c 'schwabencode messen --schein --pruefart diff-review --laeufe 2 --ausgabe /tmp/m0 && schwabencode auswerten --ausgabe /tmp/m0 --bericht /tmp/m0/bericht.md && test -s /tmp/m0/bericht.md'
}

b3() {
    ent pytest tests/web -m db
    ent pytest tests/e2e -k "S01 or S02a or S06a or S07 or S08 or S09 or S18"
}

b4() {
    ent pytest tests/e2e -k "S05 or S15"
}

b5() {
    # Wörtlich 12 Z.115; S14 (dev_ssh) ist zurückgestellt (A1679), `-k` wählt dafür noch nichts.
    ent pytest tests/e2e -k "arbeitsplatz_vertrag or S10 or S14 or S20"
}

b6() {
    ent pytest tests/e2e -k "S04 or S19"
}

b7() {
    ent pytest tests/e2e -k "S02_ganz or S03 or S06_live or S11 or S12"
}

stufe="${1:-}"
belegordner="${2:-${BELEGORDNER:-}}"
vertrag="${ZIELVERTRAG:-G-001}"

bekannt=0
for s in "${STUFEN[@]}"; do
    [ "$s" = "$stufe" ] && bekannt=1
done
if [ "$bekannt" -ne 1 ]; then
    echo "Aufruf: bash werkzeuge/abnahme.sh STUFE [BELEGORDNER]   (bekannte Stufen: ${STUFEN[*]})" >&2
    exit 2
fi

if [ -z "$belegordner" ]; then
    belegordner="$(mktemp -d)"
    echo "Kein Belegordner angegeben (Parameter oder BELEGORDNER). Belege liegen unter $belegordner" >&2
fi
ziel="$belegordner/$vertrag/$stufe"
mkdir -p "$ziel"

# Stufen bis einschließlich der gewählten
bis=()
for s in "${STUFEN[@]}"; do
    bis+=("$s")
    [ "$s" = "$stufe" ] && break
done

lauf() {
    set -e
    echo "=== Stand ==="
    echo "git rev-parse HEAD: $(git rev-parse HEAD)"
    echo "git status --porcelain:"
    git status --porcelain
    echo "(Ende git status --porcelain)"
    make pruefen
    for s in "${bis[@]}"; do
        if declare -f "${s,,}" | grep -q 'tests/e2e'; then
            bash werkzeuge/testumgebung.sh hoch
        fi
        echo "=== Abnahme ${s} ==="
        "${s,,}"
    done
}

# Kopf und Baum vor dem Lauf: ein unsauberer Start oder ein anderer Kopf danach macht die Abnahme rot.
kopf_vorher="$(git rev-parse HEAD)"
start_sauber_code=0
[ -z "$(git status --porcelain)" ] || start_sauber_code=1

# 1. Die Abnahme selbst, ganze Ausgabe ins Protokoll.
lauf 2>&1 | tee "$ziel/abnahme.log"
abnahme_code=${PIPESTATUS[0]}

# 2. Belege. Die Sammlung der Testfälle braucht noch die Dienste, darum erst danach herunterfahren.
{
    echo "=== Belege ${stufe} ==="
    ent pytest --collect-only -q
} >"$ziel/faelle.txt" 2>&1
sammel_code=$?

(
    for s in "${bis[@]}"; do python3 -I werkzeuge/belege.py vergleich "$s" || exit 1; done
) >"$ziel/vergleich.log" 2>&1
vergleich_code=$?
echo "exit=$vergleich_code" >>"$ziel/vergleich.log"

erwartet=1 # make pruefen
for s in "${bis[@]}"; do
    erwartet=$((erwartet + $(declare -f "${s,,}" | grep -c 'pytest ')))
done
python3 -I werkzeuge/belege.py uebersprungen "$erwartet" "$ziel/abnahme.log" >"$ziel/uebersprungen.log" 2>&1
uebersprungen_code=$?
echo "exit=$uebersprungen_code" >>"$ziel/uebersprungen.log"

(
    for s in "${bis[@]}"; do python3 -I werkzeuge/belege.py tabellen "$s" "$ziel/faelle.txt" || exit 1; done
) >"$ziel/tabellen.log" 2>&1
tabellen_code=$?
[ "$sammel_code" -eq 0 ] || tabellen_code=1
echo "exit=$tabellen_code" >>"$ziel/tabellen.log"

# 3. Dienste herunterfahren (12 Abschnitt 5, letzter Satz der Einleitung).
docker compose -f compose.test.yml down -v --remove-orphans >>"$ziel/abnahme.log" 2>&1
runter_code=$?

sauber_code=$start_sauber_code
[ -z "$(git status --porcelain)" ] || sauber_code=1
[ "$(git rev-parse HEAD)" = "$kopf_vorher" ] || sauber_code=1

gesamt=0
for c in "$abnahme_code" "$vergleich_code" "$uebersprungen_code" "$tabellen_code" "$runter_code" "$sauber_code"; do
    [ "$c" -eq 0 ] || gesamt=1
done
{
    echo "Vor dem Lauf: git rev-parse HEAD: $kopf_vorher (Baum sauber: $((1 - start_sauber_code)))"
    echo "Nach dem Lauf: git rev-parse HEAD: $(git rev-parse HEAD)"
    echo "Nach dem Lauf: git status --porcelain: [$(git status --porcelain)]"
    echo "Belege: abnahme=$abnahme_code vergleich=$vergleich_code uebersprungen=$uebersprungen_code tabellen=$tabellen_code runter=$runter_code baum_sauber=$((1 - sauber_code))"
    echo "Belegordner: $ziel"
    echo "exit=$gesamt"
} | tee -a "$ziel/abnahme.log"
exit "$gesamt"
