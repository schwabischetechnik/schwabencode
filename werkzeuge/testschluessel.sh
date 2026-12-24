#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Erzeugt den SSH-Schlüssel für den Dienst sshziel und legt ihn in das flüchtige Volumen
# `sshschluessel` der Testumgebung (docs/spec/12 Abschnitt 3). Im Repo liegt kein Schlüssel.
# Frisch je Testumgebung (`testumgebung.sh runter` löscht das Volumen). Ein zweites `hoch` lässt
# ihn stehen: Ein laufendes sshziel hat ihn beim Start übernommen und kennt keinen neuen (die
# Abnahme ruft `hoch` je Stufe mit e2e auf).
# Aufruf aus der Wurzel des Repos: bash werkzeuge/testschluessel.sh
set -euo pipefail

docker compose -f compose.test.yml run --rm --no-deps --entrypoint bash -u root sshziel -c '
    set -euo pipefail
    if [ -f /schluessel/test ] && [ -f /schluessel/test.pub ]; then
        echo "SSH-Schlüssel der Testumgebung vorhanden, bleibt."
        exit 0
    fi
    rm -f /schluessel/test /schluessel/test.pub
    ssh-keygen -q -t ed25519 -N "" -C schwabencode-test -f /schluessel/test
    chmod 0644 /schluessel/test /schluessel/test.pub
'
