#!/bin/sh
# Rauchtest des Testprojekts (12 Abschnitt 3): `eingespielt` muss existieren; der Exit-Code kommt
# aus `smoke_exit`, wenn es die Datei gibt.
test -f eingespielt || exit 1
if [ -f smoke_exit ]; then
    exit "$(cat smoke_exit)"
fi
exit 0
