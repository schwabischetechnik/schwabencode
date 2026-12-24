#!/bin/sh
# Auslieferung des Testprojekts (12 Abschnitt 3): schreibt "<umgebung> <commit>" in die Datei
# `eingespielt` und endet mit dem Exit-Code aus `deploy_exit`, wenn es die Datei gibt, sonst 0.
echo "$1 $2" > eingespielt
if [ -f deploy_exit ]; then
    exit "$(cat deploy_exit)"
fi
exit 0
