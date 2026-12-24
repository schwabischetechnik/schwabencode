#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Bereitet die Testumgebung vor und fährt sie wieder herunter. Diese Vorbereitung gilt für
# `make e2e` ebenso wie für werkzeuge/abnahme.sh vor den Ende-zu-Ende-Kommandos (12 Abschnitt 5).
#
#   bash werkzeuge/testumgebung.sh hoch       Abbilder bauen, Testschlüssel erzeugen, Dienste
#                                             starten, Forgejo einrichten (zweimal, A691)
#   bash werkzeuge/testumgebung.sh einrichten Forgejo einrichten (wiederholbar)
#   bash werkzeuge/testumgebung.sh runter     Dienste anhalten, flüchtige Volumen entfernen
set -euo pipefail

cd "$(dirname "$0")/.."
TEST=(docker compose -f compose.test.yml)

# Erster Admin des Test-Forgejo über die Forgejo-Kommandozeile im Container (kein git). Sein Token
# entsteht je Lauf frisch und geht nur als Umgebungsvariable an forgejo_einrichten.py; in der
# Testwerte-Datei steht es nicht (A649).
einrichten() {
    if ! "${TEST[@]}" exec -T forgejo forgejo admin user list --admin |
        awk '$2 == "sc-admin" { f = 1 } END { exit !f }'; then
        "${TEST[@]}" exec -T forgejo forgejo admin user create --admin --username sc-admin \
            --random-password --email sc-admin@example.org --must-change-password=false >/dev/null
    fi
    local token
    token="$("${TEST[@]}" exec -T forgejo forgejo admin user generate-access-token \
        --username sc-admin --token-name "einrichten-$(date +%s%N)" --scopes all --raw)"
    SC_TEST_FORGEJO_ADMIN_TOKEN="$token" "${TEST[@]}" run --rm -T \
        -e SC_TEST_FORGEJO_ADMIN_TOKEN entwicklung python -B werkzeuge/forgejo_einrichten.py
}

hoch() {
    # Testabbild für die Sandbox (ohne Register, im Docker des Rechners).
    if [ -f werkzeuge/testabbild/Dockerfile ]; then
        docker build -t sc-test-python:lokal werkzeuge/testabbild
    fi
    "${TEST[@]}" build entwicklung sshziel
    bash werkzeuge/testschluessel.sh
    "${TEST[@]}" up -d --wait db forgejo sshziel
    # Das Volumen der Testwerte beschreibt jeder Nutzer, mit dem `entwicklung` läuft (-u uid:gid).
    "${TEST[@]}" run --rm --no-deps -T -u root entwicklung chmod 0777 /testwerte
    # Der zweite Lauf legt nichts an; der Rauchtest prüft das an der Testwerte-Datei (A691).
    einrichten
    einrichten
}

runter() {
    "${TEST[@]}" down -v --remove-orphans
}

case "${1:-}" in
    hoch) hoch ;;
    einrichten) einrichten ;;
    runter) runter ;;
    *)
        echo "Aufruf: bash werkzeuge/testumgebung.sh hoch|einrichten|runter" >&2
        exit 2
        ;;
esac
