# Sitzung JJJJ-MM-TT: <Kurztitel>

<!-- Vorlage für einen Tagebucheintrag (ARBEITSREGELN §3, Art 2).
     Ort und Name: docs/tagebuch/JJJJ.MM.TT.HH.MM.SS-kurz-beschreibender-name.md (§8).
     Auslöser: jede Sitzung und jeder Auftrag (R2). Anlegen, sobald absehbar ist, dass
     geändert oder erkannt wird, laufend pflegen, spätestens am Ende abschließen. -->

- **Beginn:** JJJJ-MM-TT HH:MM
- **Ende:** JJJJ-MM-TT HH:MM
- **Verfasst:** <Name oder Rolle> · <Werkzeug/Modell, falls KI>
- **Ziel der Sitzung:** <ein Satz>

## Ausgangslage

<Stand zu Beginn: Zweig und Kopf, Verweis auf den letzten Tagebucheintrag, auf
`docs/uebergabe.md` und auf offene Punkte. Zwei bis vier Zeilen.>

## Verlauf

<!-- Uhrzeiten werden ABGELESEN, nicht geschätzt (R2). Vor jedem Eintrag die Uhr fragen,
     zum Beispiel mit `date '+%H:%M'`. Eine geschätzte Uhrzeit sieht aus wie eine abgelesene
     und ist dadurch schlimmer als gar keine. Wer keine Uhr hat, schreibt „—“. -->

- HH:MM: <was getan, mit welchem Mittel, mit welchem Ergebnis>
- HH:MM: <…>

<!-- Laufend führen, nicht am Ende rekonstruieren. Was schiefging, verblasst am schnellsten
     und ist zugleich das Wertvollste an diesem Eintrag. -->

## Sackgassen / Verworfenes

<Was wurde versucht und wieder verworfen, und warum. **Dieser Abschnitt ist der eigentliche
Mehrwert gegenüber dem Änderungsprotokoll.** Wer ihn weglässt, sorgt dafür, dass derselbe
Irrweg in drei Monaten noch einmal gegangen wird.

Pflicht (R2). Nur leer lassen, wenn wirklich nichts verworfen wurde, und dann „—“
hinschreiben, damit erkennbar ist, dass die Frage gestellt wurde.>

## Beobachtungen / offene Fragen

<Auffälligkeiten, Messwerte, Dinge zum Nachverfolgen. Auch Halbgares gehört hierher, mit
ausdrücklicher Kennzeichnung als Vermutung (ARBEITSREGELN R8).>

## Ergebnis der Sitzung

- **Geändert:** <ja/nein, was genau>
- **Entscheidungen:** <[[E<nr>-<kurzname>]], `A<nr>` oder „—“>
- **Protokolle:** <`docs/protokolle/…` oder „—“>
- **Neue Lehren:** <`docs/methodik/lehre_…` oder „—“>
- **Handbuchkapitel:** <`docs/handbuch/…` oder „—“>
- **Commit(s):** <Kurz-Hashes oder „—“>

## Abschlussliste (ARBEITSREGELN §7)

<!-- Abhaken, nicht überfliegen. -->

- [ ] **Tagebucheintrag** vollständig, mit „Sackgassen / Verworfenes“
- [ ] **Entscheidung** dokumentiert, falls eine Grundsatzentscheidung getroffen wurde (Dokument + Kurzfassung in `docs/konzept.md`); **Bauentscheidung** als Zeile `A<nr>` in `docs/annahmen.md`
- [ ] **Protokoll** angelegt, falls ein wichtiges Gespräch stattfand
- [ ] **Ablauf** angelegt oder aktualisiert, falls eine Prozedur wiederholbar sein soll
- [ ] **Faktenblatt** angelegt, falls Zahlen eine Entscheidung tragen
- [ ] **Methodik-Lehre** angelegt, falls sich jemand geirrt hat, den Eintrag im Index `docs/methodik/MEMORY.md` macht, wer zusammenführt
- [ ] **Handbuchkapitel** angelegt oder nachgezogen, falls eine Anwenderfunktion fertig oder geändert ist
- [ ] **Baustufen-Zusammenfassung** geschrieben, falls eine Baustufe abgenommen ist
- [ ] **Bestandslisten und Inventare** nachgezogen, die häufigste vergessene Fläche
- [ ] **`make doku` ausgeführt**, exit 0, Ausgabe unten zitiert
- [ ] **Sache und Doku im selben Commit**, Arbeitsverzeichnis sauber, kein Dokument behauptet noch den alten Zustand
- [ ] **Sammeldateien** nicht selbst geändert, außer beim Zusammenführen auf den Bauzweig (dann Übergabe und `CHANGELOG.md` nachgezogen, R4)

### Ausgabe von `make doku`

```
<hier einfügen>
```

## Nachträge

> **Nachtrag JJJJ-MM-TT (<Urheber>):** <Korrekturen kommen hierher, der Verlauf oben bleibt
> unverändert (ARBEITSREGELN R4).>
