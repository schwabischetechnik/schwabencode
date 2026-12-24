#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# `make vorfuehrung`: startet Schwabencode aus COMPOSEDATEI (Vorgabe compose.yml). Fehlt .env,
# entsteht sie aus .env.beispiel mit frischen Schlüsseln und SC_SCHEIN_KI (Vorgabe 1) über
# werkzeuge/env_erzeugen.sh; eine vorhandene .env bleibt, wie sie ist (ohne LLM-Verbindung läuft
# ohnehin die Schein-KI). Wartet, bis /gesund 200 meldet, und nennt die Adresse.
#
#   SC_SCHEIN_KI=1 bash werkzeuge/vorfuehrung.sh [COMPOSEDATEI]
#   Anhalten: docker compose -f compose.yml down
set -euo pipefail

cd "$(dirname "$0")/.."
datei="${1:-compose.yml}"
bash werkzeuge/env_erzeugen.sh .env "${SC_SCHEIN_KI:-1}"
docker compose -f "$datei" up -d --build
for _ in $(seq 1 48); do
    if docker compose -f "$datei" exec -T web python -c \
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/gesund', timeout=4)" \
        >/dev/null 2>&1; then
        echo "Vorführung läuft: http://127.0.0.1:8000/ (/gesund antwortet 200)."
        echo "Anmelden geht erst mit einer OAuth2-Anwendung in Forgejo (docs/betrieb.md, Abschnitt 2)."
        exit 0
    fi
    sleep 5
done
echo "FEHLER: /gesund antwortet nicht mit 200" >&2
docker compose -f "$datei" logs --tail 40 web worker >&2
exit 1
