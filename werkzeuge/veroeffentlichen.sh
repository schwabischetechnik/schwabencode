#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Prüft vor dem Push, ob ein Commit (und jeder Commit davor, der noch nicht draußen ist) sauber ist.
HILFE='Aufruf: bash werkzeuge/veroeffentlichen.sh <ref> --muster <datei> [--seit <commit> | --ganz]'
#
# <ref>     Commit, Zweig oder Marke. Geprüft wird der ganze Baum dieses Commits, roh aus den Blobs;
#           ist <ref> eine annotierte Marke, auch Tagger und Nachricht jeder Marke der Kette.
# --muster  Erweiterte reguläre Ausdrücke, je Zeile einer (# und Leerzeilen zählen nicht), die nicht
#           hinausgehen dürfen: Hosts, Konten, Pfade der eigenen Installation. Sie gelten ohne
#           Groß-/Kleinschreibung (auch für Umlaute), in UTF-8 als NFC und NFD; Blobs mit NUL-Bytes
#           werden zusätzlich als UTF-16 gelesen. Grenze: Nicht-ASCII-Muster treffen keinen Text in
#           Latin-1. Die Datei muss außerhalb des Repos liegen, denn sie nennt genau diese Namen.
# --seit    prüft zusätzlich jeden Commit in <commit>..<ref>: das ganze Commit-Objekt (Autor,
#           Committer, Nachricht, alle Kopfzeilen), jeden Dateistand, den ein Commit einführt (also
#           auch Zwischenstände und Binärdateien), und jeden Pfad, den ein Commit berührt.
# --ganz    dasselbe für die ganze Geschichte von <ref> (für eine Ref, die draußen noch fehlt).
#
# Geprüft wird: (1) kein Muster trifft, (2) kein interner Pfad ist versioniert, (3) keine
# Einstiegsdatei verweist auf einen internen Pfad (in anderen Dateien nur ein Hinweis).
# Intern ist, was git selbst als export-ignore wertet (git check-attr, in jeder Tiefe, auch über
# .gitattributes in Unterordnern), samt allem darunter. Die Attribute gelten vereint aus <ref>,
# aus <commit> bei --seit und aus jedem Commit im Bereich, der eine .gitattributes ändert: wer
# eine Zeile entfernt, macht den Pfad damit nicht öffentlich. Die .gitattributes an der Wurzel von
# <ref> muss mindestens einen export-ignore-Eintrag haben.
# Exit: 0 sauber, 1 Fund, 2 Aufruf falsch oder Prüfung nicht durchführbar.
set -Eeuo pipefail
# Ersatzobjekte (git replace) wirken auf das Lesen, nicht auf den Push; Ausgaben ohne Signaturzeilen.
export GIT_NO_REPLACE_OBJECTS=1
unset GIT_ATTR_SOURCE
trap 'echo "Prüfung gescheitert (Zeile $LINENO)" >&2; exit 2' ERR
export LC_ALL=C.UTF-8

EINSTIEG="README.md EINSTIEG.md CONTRIBUTING.md SECURITY.md docs/betrieb.md"

abbruch() { echo "$1" >&2; exit 2; }
wert() { [ "$#" -ge 2 ] && [ -n "$2" ] || abbruch "$1 braucht einen Wert"; }

ref="" muster="" seit="" ganz=0
while [ $# -gt 0 ]; do
    case "$1" in
        --muster) wert "$@"; muster="$2"; shift 2 ;;
        --seit) wert "$@"; seit="$2"; shift 2 ;;
        --ganz) ganz=1; shift ;;
        -*) abbruch "Unbekannte Option: $1" ;;
        *) [ -z "$ref" ] || abbruch "Nur ein <ref> erlaubt"; ref="$1"; shift ;;
    esac
done
if [ -z "$ref" ] || [ -z "$muster" ]; then abbruch "$HILFE"; fi
if [ -n "$seit" ] && [ "$ganz" -eq 1 ]; then abbruch "--seit und --ganz schließen sich aus"; fi
[ -f "$muster" ] && [ -r "$muster" ] || abbruch "Musterdatei nicht lesbar: $muster"
muster="$(readlink -f -- "$muster")"
LC_ALL=C locale -a > "${TMPDIR:-/tmp}/.locale.$$" 2>/dev/null || true
grep -qix 'c\.utf-\?8' "${TMPDIR:-/tmp}/.locale.$$" || { rm -f "${TMPDIR:-/tmp}/.locale.$$"; abbruch "Locale C.UTF-8 fehlt"; }
rm -f "${TMPDIR:-/tmp}/.locale.$$"

wurzel="$(git rev-parse --show-toplevel 2>/dev/null)" || abbruch "Kein Git-Repo: $(pwd)"
cd "$wurzel"
muster_echt="$(readlink -f -- "$muster")"
case "$muster_echt" in "$(pwd -P)"/*)
    abbruch "Die Musterdatei liegt im Repo und ginge selbst mit hinaus: $muster_echt" ;;
esac
commit="$(git rev-parse --verify --quiet "$ref^{commit}")" || abbruch "Kein Commit: $ref"
null="$(git hash-object -t blob --stdin < /dev/null | tr '0-9a-f' '0')"
bereich=() basis=""
if [ -n "$seit" ]; then
    basis="$(git rev-parse --verify --quiet "$seit^{commit}")" || abbruch "Kein Commit: $seit"
    bereich=("$commit" "^$basis")
elif [ "$ganz" -eq 1 ]; then
    bereich=("$commit")
fi

arbeit="$(mktemp -d)"
trap 'rm -rf "$arbeit"' EXIT
sed -e 's/\r$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$muster" > "$arbeit/muster_roh" \
    || abbruch "Musterdatei nicht lesbar: $muster"
grep -v -E '^(#|$)' "$arbeit/muster_roh" > "$arbeit/muster_nfc" || true
# Nicht-ASCII-Muster zusätzlich in NFD (so schreibt z. B. macOS Dateinamen).
if LC_ALL=C grep -q '[^ -~]' "$arbeit/muster_nfc"; then
    command -v python3 >/dev/null || abbruch "python3 fehlt für die NFD-Form der Nicht-ASCII-Muster"
    python3 -I -c 'import sys, unicodedata
for z in open(sys.argv[1], encoding="utf-8"):
    z = z.rstrip("\n"); print(z)
    n = unicodedata.normalize("NFD", z)
    if n != z: print(n)' "$arbeit/muster_nfc" > "$arbeit/muster" || abbruch "Musterdatei nicht als UTF-8 lesbar"
else
    cp "$arbeit/muster_nfc" "$arbeit/muster"
fi
[ -s "$arbeit/muster" ] || abbruch "Musterdatei ohne Muster: $muster"
# Ein ungültiger Ausdruck soll nicht als „kein Treffer“ durchgehen: grep endet dann mit 2.
rc=0; echo | grep -E -f "$arbeit/muster" >/dev/null 2>"$arbeit/fehler" || rc=$?
[ "$rc" -le 1 ] || abbruch "Musterdatei ungültig: $(cat "$arbeit/fehler")"
fund=0

# suche <beschreibung> <datei> [-z]: Muster über eine Liste. Treffer = FUND, grep-Fehler = Abbruch.
suche() {
    local rc=0
    grep -a -iE ${3:-} -f "$arbeit/muster" "$2" > "$arbeit/treffer" || rc=$?
    case "$rc" in
        0) echo "FUND: Muster in $1:"; tr '\0' '\n' < "$arbeit/treffer" | cut -c1-200; fund=1 ;;
        1) ;;
        *) abbruch "Prüfung von $1 gescheitert (grep $rc)" ;;
    esac
}

# Die Wurzel-.gitattributes muss interne Pfade nennen; daraus kommen auch die Suchwörter für (3).
git show "$commit:.gitattributes" > "$arbeit/attribute" 2>/dev/null \
    || abbruch "Keine .gitattributes in $commit: die Liste der internen Pfade fehlt"
sed -e 's/\r$//' "$arbeit/attribute" | grep -v -E '^[[:space:]]*(#|$)' \
    | awk '{ for (i = 2; i <= NF; i++) if ($i == "export-ignore") { print $1; next } }' \
    > "$arbeit/intern_eintraege" || true
[ -s "$arbeit/intern_eintraege" ] || abbruch "Keine export-ignore-Einträge in .gitattributes von $commit"
echo "Interne Einträge: $(tr '\n' ' ' < "$arbeit/intern_eintraege")"
while IFS= read -r e; do e="${e%/}"; basename -- "${e#/}"; done < "$arbeit/intern_eintraege" \
    | grep -v '[][*?]' | sort -u > "$arbeit/namen" || true

# Blobs, die geprüft werden ("<sha> <wo>" je Zeile, wo = spitze oder bereich, Pfad in pfad.<n>),
# und alle berührten Pfade (NUL-getrennt).
: > "$arbeit/blobs"; : > "$arbeit/pfade"
n=0
merke_blob() {  # merke_blob <sha> <wo> <pfad>
    n=$((n + 1)); printf '%s %s %s\n' "$1" "$2" "$n" >> "$arbeit/blobs"
    printf '%s' "$3" > "$arbeit/pfad.$n"
}

# Spitze: ganzer Baum, NUL-getrennt.
git ls-tree -r -z --full-tree "$commit" > "$arbeit/lstree"
while IFS= read -r -d '' satz; do
    kopf="${satz%%$'\t'*}" pfad="${satz#*$'\t'}"
    read -r modus art sha <<< "$kopf"
    printf '%s\0' "$pfad" >> "$arbeit/pfade"
    if [ "$art" = "blob" ]; then merke_blob "$sha" spitze "$pfad"; fi
done < "$arbeit/lstree"
dateien_spitze="$(grep -c ' spitze ' "$arbeit/blobs" || true)"

if [ "$(git cat-file -t "$ref")" = "tag" ]; then
    objekt="$(git rev-parse "$ref")"
    : > "$arbeit/marken"
    while [ "$(git cat-file -t "$objekt")" = "tag" ]; do
        git cat-file tag "$objekt" > "$arbeit/marke"
        cat "$arbeit/marke" >> "$arbeit/marken"
        objekt="$(sed -n '1s/^object //p' "$arbeit/marke")"
    done
    suche "Marken der Kette $ref (Tagger oder Nachricht)" "$arbeit/marken"
fi

quellen=("$commit")
if [ "${#bereich[@]}" -gt 0 ]; then
    git rev-list "${bereich[@]}" > "$arbeit/commits"
    echo "Commits im Bereich: $(wc -l < "$arbeit/commits")"
    if [ -s "$arbeit/commits" ]; then
        # Das rohe Objekt: Autor, Committer, Nachricht und jede weitere Kopfzeile (z. B. mergetag).
        git cat-file --batch < "$arbeit/commits" > "$arbeit/metadaten"
        suche "Commit-Objekten (Autor, Committer, Nachricht, Kopfzeilen)" "$arbeit/metadaten"
        # Jeder eingeführte Dateistand und jeder berührte Pfad, auch in Merges, ohne Umbenennungen.
        git -c log.showSignature=false log --diff-merges=separate --root --no-renames --raw -z \
            --no-abbrev --format= "${bereich[@]}" > "$arbeit/raw"
        erwartet=kopf
        while IFS= read -r -d '' feld; do
            if [ "$erwartet" = kopf ]; then
                [ -z "$feld" ] && continue
                [ "${feld:0:1}" = ":" ] || abbruch "Unerwartete Ausgabe von git log --raw: ${feld:0:80}"
                read -r _ neumodus _ neusha _ <<< "${feld#:}"
                erwartet=pfad
            else
                printf '%s\0' "$feld" >> "$arbeit/pfade"
                if [ "$neusha" != "$null" ] && [ "$neumodus" != "160000" ]; then
                    merke_blob "$neusha" bereich "$feld"
                fi
                erwartet=kopf
            fi
        done < "$arbeit/raw"
        git rev-list --full-history "${bereich[@]}" -- '.gitattributes' ':(glob)**/.gitattributes' \
            >> "$arbeit/quellen"
        # Jeder Blob, den der Push überträgt, auch ohne Pfad im Log (unabhängig von dessen Form).
        git rev-list --objects --no-object-names "${bereich[@]}" \
            | git cat-file --batch-check='%(objectname) %(objecttype)' > "$arbeit/alle_objekte"
        while read -r sha art; do
            if [ "$art" = blob ]; then merke_blob "$sha" bereich "(Blob ohne Pfadangabe)"; fi
        done < "$arbeit/alle_objekte"
    fi
    if [ -n "$basis" ]; then echo "$basis" >> "$arbeit/quellen"; fi
    if [ -s "$arbeit/quellen" ]; then mapfile -t mehr < <(sort -u "$arbeit/quellen"); quellen+=("${mehr[@]}"); fi
fi

# (1) Muster in Pfadnamen.
sort -zu "$arbeit/pfade" > "$arbeit/pfade_u"
suche "Pfadnamen" "$arbeit/pfade_u" -z

# (2) Interne Pfade: jeden Pfad samt allen Elternordnern git check-attr vorlegen.
: > "$arbeit/kandidaten"
while IFS= read -r -d '' p; do
    rest="$p" teil=""
    while [[ "$rest" == */* ]]; do
        teil="${teil:+$teil/}${rest%%/*}"; rest="${rest#*/}"
        printf '%s\0%s/\0' "$teil" "$teil" >> "$arbeit/kandidaten"
    done
    printf '%s\0' "$p" >> "$arbeit/kandidaten"
done < "$arbeit/pfade_u"
sort -zu "$arbeit/kandidaten" > "$arbeit/kandidaten_u"
# Eine lokale info/attributes ginge jeder versionierten .gitattributes vor, auch mit --source.
info_attr="$(git rev-parse --git-path info/attributes)"
if [ -s "$info_attr" ] && grep -q 'export-ignore' "$info_attr"; then
    abbruch "Lokale $info_attr berührt export-ignore: die Prüfung hinge von diesem Rechner ab"
fi
: > "$arbeit/intern_treffer"
for q in "${quellen[@]}"; do
    GIT_ATTR_NOSYSTEM=1 git -c core.attributesFile=/dev/null check-attr --source="$q" -z --stdin \
        export-ignore < "$arbeit/kandidaten_u" > "$arbeit/attr"
    i=0
    while IFS= read -r -d '' feld; do
        case $((i % 3)) in
            0) pfad="$feld" ;;
            2) if [ "$feld" = "set" ]; then
                   printf '%s (Attribute aus %s)\n' "$pfad" "${q:0:12}" >> "$arbeit/intern_treffer"
               fi ;;
        esac
        i=$((i + 1))
    done < "$arbeit/attr"
done
if [ -s "$arbeit/intern_treffer" ]; then
    echo "FUND: interner Pfad versioniert:"; sort -u "$arbeit/intern_treffer" | cut -c1-200; fund=1
fi

# (1) Muster in jedem Dateistand, roh aus dem Blob; (3) Verweise in den Dateien der Spitze.
: > "$arbeit/blobtreffer"; : > "$arbeit/verweise"
declare -A gesehen=()
while read -r sha wo nr; do
    pfad="$(cat "$arbeit/pfad.$nr")"
    neu=0 verweis=0
    if [ -z "${gesehen[$sha]:-}" ]; then neu=1; gesehen[$sha]=1; fi
    if [ "$wo" = spitze ] && [ -s "$arbeit/namen" ] && [ "$(basename -- "$pfad")" != .gitattributes ]; then
        verweis=1
    fi
    if [ "$neu" -eq 0 ] && [ "$verweis" -eq 0 ]; then continue; fi
    git cat-file blob "$sha" > "$arbeit/blob" || abbruch "Blob $sha ($pfad) nicht lesbar"
    if [ "$neu" -eq 1 ]; then
        rc=0; grep -a -iE -n -f "$arbeit/muster" "$arbeit/blob" > "$arbeit/ein_treffer" || rc=$?
        case "$rc" in
            0) VOR="$pfad ($wo, ${sha:0:12}):" awk '{ print ENVIRON["VOR"] $0 }' "$arbeit/ein_treffer" \
                   >> "$arbeit/blobtreffer" ;;
            1) ;;
            *) abbruch "Prüfung von Blob $sha gescheitert (grep $rc)" ;;
        esac
        if LC_ALL=C grep -qaP '\x00' "$arbeit/blob"; then
            for kodierung in UTF-16LE UTF-16BE; do
                iconv -c -f "$kodierung" -t UTF-8 "$arbeit/blob" > "$arbeit/blob16" 2>/dev/null || true
                rc=0; grep -a -iE -n -f "$arbeit/muster" "$arbeit/blob16" > "$arbeit/ein_treffer" || rc=$?
                case "$rc" in
                    0) VOR="$pfad ($wo, ${sha:0:12}, als $kodierung):" awk '{ print ENVIRON["VOR"] $0 }' \
                           "$arbeit/ein_treffer" >> "$arbeit/blobtreffer" ;;
                    1) ;;
                    *) abbruch "Prüfung von Blob $sha als $kodierung gescheitert (grep $rc)" ;;
                esac
            done
        fi
    fi
    if [ "$verweis" -eq 1 ]; then
        rc=0; grep -I -n -F -f "$arbeit/namen" "$arbeit/blob" > "$arbeit/ein_verweis" || rc=$?
        case "$rc" in
            0) VOR="$pfad:" awk '{ print ENVIRON["VOR"] $0 }' "$arbeit/ein_verweis" >> "$arbeit/verweise" ;;
            1) ;;
            *) abbruch "Verweisprüfung von $pfad gescheitert (grep $rc)" ;;
        esac
    fi
done < "$arbeit/blobs"
if [ -s "$arbeit/blobtreffer" ]; then
    echo "FUND: Muster in Dateiinhalten:"; cut -c1-200 "$arbeit/blobtreffer"; fund=1
fi
while IFS= read -r zeile; do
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
echo "Sauber: $dateien_spitze Dateien in $commit."
