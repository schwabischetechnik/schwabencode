#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Abschlussprüfung der Installation (12 Abschnitt 6): spielt 13 Abschnitt 1 in einem frischen
# Compose-Projekt nach. Der Stand ist HEAD (git archive) in .installation-pruefung/, mit eigener
# .env aus .env.beispiel und frischen Schlüsseln, eigenem Projektnamen und eigenen Volumen.
# Geprüft: Start, Migrationen vollständig, /gesund gleich 200 (Datenbank und Herzschlag des
# Workers). Danach fährt das Compose-Projekt mit seinen Volumen herunter. Der Ordner bleibt (in
# .gitignore) und wird beim nächsten Lauf überschrieben; nur seine .env entsteht jedes Mal neu.
# Port 127.0.0.1:8000 muss frei sein.
#
# Noch nicht nachgespielt (Folgearbeit, A1688): Anmeldung des ersten Nutzers über das
# Test-Forgejo und „Verbindung anlegen und testen“; beides decken die Ende-zu-Ende-Abläufe ab.
set -euo pipefail

cd "$(dirname "$0")/.."
ORT=.installation-pruefung
PROJEKT=sc-installation
DC=(docker compose -p "$PROJEKT" -f "$ORT/compose.yml" --project-directory "$ORT")

herunterfahren() {
    "${DC[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
}
trap herunterfahren EXIT

mkdir -p "$ORT"
herunterfahren
git archive HEAD | tar -x -C "$ORT"
rm -f -- "$ORT/.env"
bash "$ORT/werkzeuge/env_erzeugen.sh" "$(pwd)/$ORT/.env"

"${DC[@]}" up -d --build
echo "Warte auf /gesund (höchstens 240 s) …"
for _ in $(seq 1 48); do
    if "${DC[@]}" exec -T web python -c \
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/gesund', timeout=4)" \
        >/dev/null 2>&1; then
        # Über den Einstieg der Anwendung (er setzt die Einstellungen). Eine leere oder kaputte
        # Ausgabe ist kein Erfolg: Es muss angewandte Migrationen geben und keine offene.
        plan="$("${DC[@]}" exec -T web python -m schwabencode_web showmigrations --plan)"
        angewandt="$(grep -c '^\[X\]' <<<"$plan" || true)"
        offen="$(grep -c '^\[ \]' <<<"$plan" || true)"
        if [ "$angewandt" = "0" ] || [ "$offen" != "0" ]; then
            echo "FEHLER: Migrationen angewandt $angewandt, offen $offen" >&2
            exit 1
        fi
        echo "Migrationen: $angewandt angewandt, keine offen."
        echo "Installation geprüft: Start, Migrationen und /gesund (200) in Ordnung."
        exit 0
    fi
    sleep 5
done
echo "FEHLER: /gesund antwortet nicht mit 200" >&2
"${DC[@]}" ps >&2
"${DC[@]}" logs --tail 40 web worker >&2
exit 1
