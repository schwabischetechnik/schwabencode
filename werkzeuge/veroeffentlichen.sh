#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Erzeugt die öffentliche Fassung aus einem Commit und prüft sie, bevor etwas hinausgeht.
#
#   bash werkzeuge/veroeffentlichen.sh <ref> --muster <datei> [--zweig <name>]
#        [--autor "Name <adresse>"] [--nachricht <text>]
#
# <ref>       Commit oder Zweig. Die Fassung ist `git archive <ref>`, also ohne die Einträge mit
#             export-ignore in der .gitattributes dieses Commits. Steht export-ignore auch in der
#             lokalen Datei info/attributes, bricht das Skript ab (die Fassung hinge vom Rechner ab).
# --muster    Erweiterte reguläre Ausdrücke, je Zeile einer (# und Leerzeilen zählen nicht), die in
#             der Fassung nicht vorkommen dürfen: Hosts, Konten, Pfade der eigenen Installation.
#             Sie gelten ohne Groß-/Kleinschreibung für Dateiinhalte (auch binäre), Dateinamen,
#             Ziele von Symlinks sowie Autor und Nachricht des Commits.
#             Die Datei muss außerhalb des Repos liegen, denn sie nennt genau diese Namen.
# --zweig     setzt den lokalen Zweig <name> auf einen einzelnen Commit ohne Eltern mit der Fassung,
#             nur wenn die Prüfung sauber ist. Ein bestehender Zweig mit Geschichte oder der
#             ausgecheckte Zweig wird nicht überschrieben. Kein Push.
#
# Geprüft wird: (1) kein Muster trifft, (2) keine Einstiegsdatei verweist auf eine ausgeschlossene
# Datei. Verweise in anderen Dateien werden nur gemeldet.
# Exit: 0 sauber, 1 Fund, 2 Aufruf falsch oder Prüfung nicht durchführbar.
set -euo pipefail
export LC_ALL=C

EINSTIEG="README.md EINSTIEG.md CONTRIBUTING.md SECURITY.md docs/betrieb.md"

abbruch() { echo "$1" >&2; exit 2; }
wert() { [ "$#" -ge 2 ] && [ -n "$2" ] || abbruch "$1 braucht einen Wert"; }

ref="" muster="" zweig="" autor="Schwabencode <schwabencode@example.invalid>"
nachricht="Öffentliche Fassung von Schwabencode"
while [ $# -gt 0 ]; do
    case "$1" in
        --muster) wert "$@"; muster="$2"; shift 2 ;;
        --zweig) wert "$@"; zweig="$2"; shift 2 ;;
        --autor) wert "$@"; autor="$2"; shift 2 ;;
        --nachricht) wert "$@"; nachricht="$2"; shift 2 ;;
        -*) abbruch "Unbekannte Option: $1" ;;
        *) [ -z "$ref" ] || abbruch "Nur ein <ref> erlaubt"; ref="$1"; shift ;;
    esac
done
if [ -z "$ref" ] || [ -z "$muster" ]; then sed -n '5,6p' "$0" >&2; exit 2; fi
[ -f "$muster" ] && [ -r "$muster" ] || abbruch "Musterdatei nicht lesbar: $muster"
[[ "$autor" =~ ^([^<]+)\ \<([^>]+)\>$ ]] || abbruch "--autor als \"Name <adresse>\""
autor_name="${BASH_REMATCH[1]}" autor_mail="${BASH_REMATCH[2]}"

wurzel="$(git rev-parse --show-toplevel 2>/dev/null)" || abbruch "Kein Git-Repo: $(pwd)"
cd "$wurzel"
muster_echt="$(readlink -f -- "$muster")"
case "$muster_echt" in "$(pwd -P)"/*)
    abbruch "Die Musterdatei liegt im Repo und ginge selbst mit hinaus: $muster_echt" ;;
esac
commit="$(git rev-parse --verify --quiet "$ref^{commit}")" || abbruch "Kein Commit: $ref"
lokal="$(git rev-parse --git-path info/attributes)"
if [ -f "$lokal" ] && grep -q 'export-ignore' "$lokal"; then
    abbruch "export-ignore in $lokal: die Fassung hinge von diesem Rechner ab"
fi
if [ -n "$zweig" ]; then
    git check-ref-format --branch "$zweig" >/dev/null 2>&1 || abbruch "Ungültiger Zweigname: $zweig"
    if git worktree list --porcelain | grep -qxF "branch refs/heads/$zweig"; then
        abbruch "Zweig $zweig ist in einem Arbeitsbaum ausgecheckt"
    fi
    if git rev-parse --verify --quiet "refs/heads/$zweig^" >/dev/null; then
        abbruch "Zweig $zweig hat Geschichte und wird nicht überschrieben"
    fi
fi

arbeit="$(mktemp -d)"
trap 'rm -rf "$arbeit"' EXIT
mkdir "$arbeit/baum"
git archive "$commit" | tar -x -C "$arbeit/baum"
sed -e 's/\r$//' -e 's/[[:space:]]*$//' "$muster" | grep -v -E '^[[:space:]]*(#|$)' > "$arbeit/muster" || true
[ -s "$arbeit/muster" ] || abbruch "Musterdatei ohne Muster: $muster"
# Ein ungültiger Ausdruck soll nicht als „kein Treffer“ durchgehen: grep endet dann mit 2.
echo | grep -E -f "$arbeit/muster" >/dev/null 2>"$arbeit/fehler" || [ $? -eq 1 ] \
    || abbruch "Musterdatei ungültig: $(cat "$arbeit/fehler")"
fund=0

# suche <beschreibung> <datei>: Muster über eine Liste. Bei Treffern FUND, bei einem grep-Fehler Abbruch.
suche() {
    local rc=0
    grep -a -iE -f "$arbeit/muster" "$2" > "$arbeit/treffer" || rc=$?
    case "$rc" in
        0) echo "FUND: Muster in $1:"; cut -c1-200 "$arbeit/treffer"; fund=1 ;;
        1) ;;
        *) abbruch "Prüfung von $1 gescheitert (grep $rc)" ;;
    esac
}

# (1) Muster. grep -r folgt keinem Symlink; leere Dateien liefern keine Zeile (Exit 1 = nichts gefunden).
(cd "$arbeit/baum" && grep -r -a -H -n '' .) > "$arbeit/inhalte" || [ $? -eq 1 ] \
    || abbruch "Dateiinhalte nicht lesbar"
(cd "$arbeit/baum" && find . -mindepth 1 -printf '%P\n') > "$arbeit/namensliste"
(cd "$arbeit/baum" && find . -type l -printf '%P -> %l\n') > "$arbeit/ziele"
printf 'Autor: %s\nNachricht: %s\n' "$autor" "$nachricht" > "$arbeit/metadaten"
suche "Dateiinhalten" "$arbeit/inhalte"
suche "Dateinamen" "$arbeit/namensliste"
suche "Symlink-Zielen" "$arbeit/ziele"
suche "Autor oder Nachricht" "$arbeit/metadaten"

# (2) Verweise auf ausgeschlossene Dateien. Gesucht wird der Name des ganz ausgeschlossenen
# Ordners oder sonst der Dateiname (so trifft `uebergabe.md`, aber nicht das Modul uebergabe.py).
git -c core.quotePath=false ls-tree -r -z --name-only "$commit" | sort -z > "$arbeit/alle"
(cd "$arbeit/baum" && find . ! -type d -printf '%P\0' | sort -z) > "$arbeit/offen"
comm -z -23 "$arbeit/alle" "$arbeit/offen" | while IFS= read -r -d '' pfad; do
    oben="${pfad%%/*}"
    if [ "$oben" != "$pfad" ] && [ ! -e "$arbeit/baum/$oben" ]; then echo "$oben"; else basename -- "$pfad"; fi
done | sort -u > "$arbeit/namen"
if [ -s "$arbeit/namen" ]; then
    echo "Ausgeschlossen (export-ignore): $(tr '\n' ' ' < "$arbeit/namen")"
    rc=0
    (cd "$arbeit/baum" && grep -rIn -F -f "$arbeit/namen" --exclude=.gitattributes .) \
        > "$arbeit/verweise" || rc=$?
    [ "$rc" -le 1 ] || abbruch "Verweisprüfung gescheitert (grep $rc)"
    while IFS= read -r zeile; do
        zeile="${zeile#./}"
        datei="${zeile%%:*}"
        if [[ " $EINSTIEG " == *" $datei "* ]]; then
            echo "FUND: Einstiegsdatei verweist auf Ausgeschlossenes: ${zeile:0:200}"
            fund=1
        else
            echo "Hinweis: ${zeile:0:200}"
        fi
    done < "$arbeit/verweise"
fi

if [ "$fund" -ne 0 ]; then
    echo "Nicht sauber. Kein Zweig gesetzt."
    exit 1
fi
echo "Sauber: $(tr -cd '\0' < "$arbeit/offen" | wc -c) Dateien aus $commit."

if [ -n "$zweig" ]; then
    git_dir="$(git rev-parse --absolute-git-dir)"
    export GIT_INDEX_FILE="$arbeit/index"
    (cd "$arbeit/baum" && GIT_DIR="$git_dir" GIT_WORK_TREE=. git add -A -f .)
    baum="$(git write-tree)"
    unset GIT_INDEX_FILE
    neu="$(GIT_AUTHOR_NAME="$autor_name" GIT_AUTHOR_EMAIL="$autor_mail" \
        GIT_COMMITTER_NAME="$autor_name" GIT_COMMITTER_EMAIL="$autor_mail" \
        git commit-tree "$baum" -m "$nachricht")"
    git branch -f "$zweig" "$neu"
    echo "Zweig $zweig = $neu (ohne Eltern, Autor $autor_name). Nicht gepusht."
fi
