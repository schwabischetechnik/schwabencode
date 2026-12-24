#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Erzeugt eine .env aus .env.beispiel mit frischen Schlüsseln (13 Abschnitt 1, Schritte 1 und 2),
# für `make vorfuehrung` und werkzeuge/installation_pruefen.sh. Eine vorhandene Datei bleibt
# unberührt. Die Werte für die Anmeldung über Forgejo sind Platzhalter: Die Anwendung startet und
# antwortet auf /gesund, die Anmeldung braucht eine echte OAuth2-Anwendung (13 Abschnitt 2).
#
#   bash werkzeuge/env_erzeugen.sh ZIELDATEI [SC_SCHEIN_KI]
set -euo pipefail

cd "$(dirname "$0")/.."
ziel="${1:?Aufruf: bash werkzeuge/env_erzeugen.sh ZIELDATEI [SC_SCHEIN_KI]}"
schein="${2:-0}"
if [ -e "$ziel" ]; then
    echo "$ziel gibt es schon, sie bleibt unverändert." >&2
    exit 0
fi

# Die Schlüssel entstehen im Abbild (dort gibt es cryptography), nicht auf dem Rechner.
docker compose -f compose.yml build web >/dev/null
schluessel="$(docker run --rm schwabencode:lokal python -c \
    'import secrets; from cryptography.fernet import Fernet; print(secrets.token_urlsafe(50)); print(Fernet.generate_key().decode())')"
geheim="$(sed -n 1p <<<"$schluessel")"
daten="$(sed -n 2p <<<"$schluessel")"

umask 077
sed -e "s|^SC_GEHEIMSCHLUESSEL=.*|SC_GEHEIMSCHLUESSEL=$geheim|" \
    -e "s|^SC_DATENSCHLUESSEL=.*|SC_DATENSCHLUESSEL=$daten|" \
    -e "s|^SC_BASIS_URL=.*|SC_BASIS_URL=http://127.0.0.1:8000|" \
    -e "s|^SC_ERLAUBTE_HOSTS=.*|SC_ERLAUBTE_HOSTS=127.0.0.1,localhost|" \
    -e "s|^SC_OAUTH_CLIENT_ID=.*|SC_OAUTH_CLIENT_ID=platzhalter|" \
    -e "s|^SC_OAUTH_CLIENT_SECRET=.*|SC_OAUTH_CLIENT_SECRET=platzhalter|" \
    -e "s|^SC_SCHEIN_KI=.*|SC_SCHEIN_KI=$schein|" \
    .env.beispiel >"$ziel"
echo "$ziel erzeugt (Schlüssel frisch, Anmeldung über Forgejo noch nicht eingerichtet)."
