#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Prüft vor dem Push, ob ein Commit (und jeder Commit davor, der noch nicht draußen ist) sauber ist.
HILFE='Aufruf: bash werkzeuge/veroeffentlichen.sh <ref> --muster <datei> [--seit <commit> | --neu-gegen <remote>]'
#
# <ref>        Commit, Zweig oder Marke. Geprüft wird der ganze Baum dieses Commits; ist <ref> eine
#              annotierte Marke, auch deren Tagger und Nachricht.
# --muster     Erweiterte reguläre Ausdrücke, je Zeile einer (# und Leerzeilen zählen nicht), die nicht
#              hinausgehen dürfen: Hosts, Konten, Pfade der eigenen Installation. Sie gelten ohne
#              Groß-/Kleinschreibung. Die Datei muss außerhalb des Repos liegen, denn sie nennt genau
#              diese Namen.
# --seit       prüft zusätzlich jeden Commit in <commit>..<ref>: Autor, Committer, Nachricht, jeden
#              neuen Blob (also auch Zwischenstände und Binärdateien) und jeden neuen Pfad.
# --neu-gegen  dasselbe für alle Commits, die kein Zweig von <remote> schon enthält (neue Ref).
#
# Geprüft wird: (1) kein Muster trifft, (2) kein interner Pfad ist versioniert, (3) keine
# Einstiegsdatei verweist auf einen internen Pfad (in anderen Dateien nur ein Hinweis).
# Interne Pfade sind die Einträge mit export-ignore in der .gitattributes von <ref>; ein Eintrag
# deckt auch alles darunter.
# Exit: 0 sauber, 1 Fund, 2 Aufruf falsch oder Prüfung nicht durchführbar.
set -euo pipefail
export LC_ALL=C

EINSTIEG="README.md EINSTIEG.md CONTRIBUTING.md SECURITY.md docs/betrieb.md"

abbruch() { echo "$1" >&2; exit 2; }
wert() { [ "$#" -ge 2 ] && [ -n "$2" ] || abbruch "$1 braucht einen Wert"; }

ref="" muster="" seit="" neu_gegen=""
while [ $# -gt 0 ]; do
    case "$1" in
        --muster) wert "$@"; muster="$2"; shift 2 ;;
        --seit) wert "$@"; seit="$2"; shift 2 ;;
        --neu-gegen) wert "$@"; neu_gegen="$2"; shift 2 ;;
        -*) abbruch "Unbekannte Option: $1" ;;
        *) [ -z "$ref" ] || abbruch "Nur ein <ref> erlaubt"; ref="$1"; shift ;;
    esac
done
if [ -z "$ref" ] || [ -z "$muster" ]; then abbruch "$HILFE"; fi
if [ -n "$seit" ] && [ -n "$neu_gegen" ]; then abbruch "--seit und --neu-gegen schließen sich aus"; fi
[ -f "$muster" ] && [ -r "$muster" ] || abbruch "Musterdatei nicht lesbar: $muster"

wurzel="$(git rev-parse --show-toplevel 2>/dev/null)" || abbruch "Kein Git-Repo: $(pwd)"
cd "$wurzel"
muster_echt="$(readlink -f -- "$muster")"
case "$muster_echt" in "$(pwd -P)"/*)
    abbruch "Die Musterdatei liegt im Repo und ginge selbst mit hinaus: $muster_echt" ;;
esac
commit="$(git rev-parse --verify --quiet "$ref^{commit}")" || abbruch "Kein Commit: $ref"
bereich=()
if [ -n "$seit" ]; then
    basis="$(git rev-parse --verify --quiet "$seit^{commit}")" || abbruch "Kein Commit: $seit"
    bereich=("$commit" "^$basis")
elif [ -n "$neu_gegen" ]; then
    git remote get-url "$neu_gegen" >/dev/null 2>&1 || abbruch "Kein Remote: $neu_gegen"
    bereich=("$commit" --not "--remotes=$neu_gegen")
fi

arbeit="$(mktemp -d)"
trap 'rm -rf "$arbeit"' EXIT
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

# Interne Pfade aus der .gitattributes von <ref>. Ohne sie wüsste die Prüfung nicht, was intern ist.
git show "$commit:.gitattributes" > "$arbeit/attribute" 2>/dev/null \
    || abbruch "Keine .gitattributes in $commit: die Liste der internen Pfade fehlt"
sed -e 's/\r$//' "$arbeit/attribute" | grep -v -E '^[[:space:]]*(#|$)' \
    | awk '{ for (i = 2; i <= NF; i++) if ($i == "export-ignore") { print $1; next } }' \
    | sed -e 's|^/||' -e 's|/$||' > "$arbeit/intern" || true
[ -s "$arbeit/intern" ] || abbruch "Keine export-ignore-Einträge in .gitattributes von $commit"
if grep -q '[][*?\\]' "$arbeit/intern"; then
    abbruch "Muster mit Platzhaltern in .gitattributes werden nicht unterstützt: $(tr '\n' ' ' < "$arbeit/intern")"
fi
echo "Interne Pfade: $(tr '\n' ' ' < "$arbeit/intern")"

# interne_pfade <beschreibung> <datei mit Pfaden, je Zeile einer>: FUND für jeden internen Pfad.
interne_pfade() {
    awk 'NR == FNR { intern[$0] = 1; next }
         { for (e in intern) if ($0 == e || index($0, e "/") == 1) { print; break } }' \
        "$arbeit/intern" "$2" > "$arbeit/intern_treffer"
    if [ -s "$arbeit/intern_treffer" ]; then
        echo "FUND: interner Pfad versioniert in $1:"; cut -c1-200 "$arbeit/intern_treffer"; fund=1
    fi
}

# (1)+(2) Der ganze Baum von <ref>, ohne git archive: export-ignore soll hier nichts verstecken.
mkdir "$arbeit/baum"
GIT_INDEX_FILE="$arbeit/index" git read-tree "$commit"
GIT_INDEX_FILE="$arbeit/index" git checkout-index -a --prefix="$arbeit/baum/"
# grep -r folgt keinem Symlink; leere Dateien liefern keine Zeile (Exit 1 = nichts gefunden).
(cd "$arbeit/baum" && grep -r -a -H -n '' .) > "$arbeit/inhalte" || [ $? -eq 1 ] \
    || abbruch "Dateiinhalte nicht lesbar"
git -c core.quotePath=false ls-tree -r --name-only "$commit" > "$arbeit/namensliste"
(cd "$arbeit/baum" && find . -type l -printf '%P -> %l\n') > "$arbeit/ziele"
suche "Dateiinhalten" "$arbeit/inhalte"
suche "Dateinamen" "$arbeit/namensliste"
suche "Symlink-Zielen" "$arbeit/ziele"
interne_pfade "$commit" "$arbeit/namensliste"

if [ "$(git cat-file -t "$ref")" = "tag" ]; then
    git cat-file tag "$ref" > "$arbeit/marke"
    suche "der Marke $ref (Tagger oder Nachricht)" "$arbeit/marke"
fi

# (1)+(2) für jeden Commit im Bereich: Metadaten, neue Blobs, neue Pfade.
if [ "${#bereich[@]}" -gt 0 ]; then
    git rev-list "${bereich[@]}" > "$arbeit/commits"
    echo "Commits im Bereich: $(wc -l < "$arbeit/commits")"
    if [ -s "$arbeit/commits" ]; then
        git log --no-walk=unsorted --stdin --format='commit %H%nAutor: %an <%ae>%nCommitter: %cn <%ce>%n%B' \
            < "$arbeit/commits" > "$arbeit/metadaten"
        suche "Autor, Committer oder Nachricht" "$arbeit/metadaten"
        git -c core.quotePath=false rev-list --objects "${bereich[@]}" > "$arbeit/objekte"
        git cat-file --batch-check='%(objectname) %(objecttype) %(rest)' < "$arbeit/objekte" \
            > "$arbeit/arten"
        awk '$2 == "blob" || $2 == "tree" { sub(/^[^ ]+ [^ ]+ ?/, ""); if ($0 != "") print }' \
            "$arbeit/arten" | sort -u > "$arbeit/neue_pfade"
        suche "neuen Pfaden" "$arbeit/neue_pfade"
        interne_pfade "den Commits im Bereich" "$arbeit/neue_pfade"
        : > "$arbeit/blobtreffer"
        while IFS=' ' read -r sha art pfad; do
            [ "$art" = "blob" ] || continue
            rc=0
            git cat-file blob "$sha" | grep -a -iE -n -f "$arbeit/muster" > "$arbeit/ein_treffer" || rc=$?
            case "$rc" in
                0) VOR="$pfad ($sha):" awk '{ print ENVIRON["VOR"] $0 }' "$arbeit/ein_treffer" \
                       >> "$arbeit/blobtreffer" ;;
                1) ;;
                *) abbruch "Prüfung von Blob $sha gescheitert (grep $rc)" ;;
            esac
        done < "$arbeit/arten"
        if [ -s "$arbeit/blobtreffer" ]; then
            echo "FUND: Muster in Dateiständen der Commits im Bereich:"; cut -c1-200 "$arbeit/blobtreffer"
            fund=1
        fi
    fi
fi

# (3) Verweise auf interne Pfade. Gesucht wird der Name eines internen Ordners oder sonst der
# Dateiname (so trifft `uebergabe.md`, aber nicht das Modul uebergabe.py).
while IFS= read -r eintrag; do basename -- "$eintrag"; done < "$arbeit/intern" | sort -u > "$arbeit/namen"
rc=0
(cd "$arbeit/baum" && grep -rIn -F -f "$arbeit/namen" --exclude=.gitattributes .) > "$arbeit/verweise" || rc=$?
[ "$rc" -le 1 ] || abbruch "Verweisprüfung gescheitert (grep $rc)"
while IFS= read -r zeile; do
    zeile="${zeile#./}"
    datei="${zeile%%:*}"
    if [[ " $EINSTIEG " == *" $datei "* ]]; then
        echo "FUND: Einstiegsdatei verweist auf einen internen Pfad: ${zeile:0:200}"
        fund=1
    else
        echo "Hinweis: ${zeile:0:200}"
    fi
done < "$arbeit/verweise"

if [ "$fund" -ne 0 ]; then
    echo "Nicht sauber: nicht pushen."
    exit 1
fi
echo "Sauber: $(wc -l < "$arbeit/namensliste") Dateien in $commit."
