# Arbeitsregeln für die Dokumentation von Schwabencode

> **Nachtrag 23.12.2026:** Die Ordner aus der Tabelle in Abschnitt 3 (`docs/tagebuch/`,
> `docs/protokolle/`, `docs/ablaeufe/`, `docs/fakten/`, `docs/methodik/`, `docs/handbuch/`) und
> `docs/system.md` entstehen erst mit ihrem ersten Eintrag; bis Version 1.1 ist keiner angelegt.
> Die Prüfung `make doku` ist zurückgestellt und noch nicht gebaut. `CLAUDE.md` und
> `docs/uebergabe.md` sind interne Arbeitsdateien und nicht Teil der öffentlichen Fassung; wer von
> außen mitarbeitet, beginnt mit `CONTRIBUTING.md`.

> **Diese Datei ist die maßgebliche Quelle der Regeln für die Dokumentation.** `CLAUDE.md` und
> andere werkzeugspezifische Dateien verweisen hierher. Wo sie eine Regel knapp wiederholen,
> gilt bei Abweichung diese Datei. Wer eine Regel ändert, ändert sie hier (§12).
>
> Grundlage ist die Entscheidung E32 (`docs/entscheidungen/E32-doku-standard.md`). Die Regeln
> sind aus einem werkzeugneutralen Doku-Regelwerk („Gerüst“) übernommen und an dieses Projekt
> angepasst. Nicht übernommen wurden: Gesprächsverläufe und ihr Sicherungsskript, das
> Startskript, die Umfangsstufen S/M/L, Zeigerdateien für andere Werkzeuge und persönliche
> Übergaben (Gründe in E32); dazu Vorhabensbeschreibung und Vorgeschichte als eigene Arten
> (den Inhalt tragen `docs/konzept.md` und `docs/spec/`), die Mitwirkendenliste (Befugnisse
> in §2), Entscheidungsvorlagen als eigene Ablage (ein Agent legt eine Entscheidung als
> Vorschlag an, §10) und die Grenze für das Einstiegspaket.

Die Regeln gelten für alle, die an Schwabencode arbeiten, Mensch wie KI, gleich mit welchem
Werkzeug oder Modell. Sie setzen keine Sonderfunktion voraus: kein Gedächtnis über Sitzungen
hinweg, keine Plugins, keine Automatik. Was man wissen muss, steht in Dateien im Repo.

Die Regeln für den Bau selbst (Baustufen, Abnahme, Prüfungen, Umgang mit Abweichungen von der
Spezifikation) stehen in `docs/spec/00-bauauftrag.md`. Diese Datei regelt, was dokumentiert
wird, wann und wie.

---

## 1. Das Vorhaben

Worum es geht, steht in `README.md` und `CLAUDE.md`, Konzept und Grundsatzentscheidungen in
`docs/konzept.md`, die Feinspezifikation in `docs/spec/`.

## 2. Beteiligte und Befugnisse

- **Grundsatzentscheidungen (E-Nummern) trifft der Eigentümer.** Ein Agent bereitet sie vor,
  mit Möglichkeiten, Kosten und Empfehlung, und entscheidet sie nicht selbst.
- **Bauentscheidungen trifft der Bau** als Zeile `A<nr>` in `docs/annahmen.md`
  (Bauauftrag Regeln 2 und 3).
- **Entscheidungen des Leitstands, die das Projekt betreffen,** werden als Protokoll
  (`docs/protokolle/`) festgehalten (E32, D5).
- **Jedes Dokument nennt seinen Urheber** in der Kopfzeile:
  `**Verfasst:** <Name oder Rolle> · <Werkzeug/Modell, falls KI>`.

## 3. Die Dokumentarten

Jede Art hat **einen** Zweck und **einen** Auslöser. Der Auslöser beantwortet die Frage
„Wann muss ich etwas schreiben?“. Die Vorlagen liegen unter `docs/vorlagen/`.

| # | Art | Ort | Zweck | **Auslöser: dann entsteht sie zwingend** |
|---|---|---|---|---|
| 1 | **Übergabe** | `docs/uebergabe.md` | Wiedereinstieg: Stand, offene Punkte, nächster Schritt. | Beim Fast-Forward auf den Bauzweig (R4). |
| 2 | **Tagebuch** | `docs/tagebuch/` | Innensicht einer Sitzung, **einschließlich Sackgassen**. | Jede Sitzung, jeder Auftrag (R2). |
| 3 | **Entscheidung** | `docs/entscheidungen/` | Eine Grundsatzentscheidung mit Kontext, erwogenen Möglichkeiten und Folgen. | Ab E32 jede neue E-Nummer, zusammen mit ihrer Kurzfassung in `docs/konzept.md` (R3). |
| 4 | **Protokoll** | `docs/protokolle/` | Eigens angefertigte, knappe Niederschrift eines Gesprächs: Anlass, Beteiligte, Fragen, Entscheidungen im Wortlaut, Ergebnis, Folgeaufträge. Kein Chatverlauf. | Nach jedem wichtigen Gespräch, immer wenn der Eigentümer oder der Leitstand dabei etwas für das Projekt entscheidet, und nach jeder Probe (§14). |
| 5 | **Ablauf** | `docs/ablaeufe/` | Wiederholbare Handlungsanweisung. | Sobald eine Handlung **ein zweites Mal** nötig werden könnte. |
| 6 | **Faktenblatt** | `docs/fakten/` | Gemessene Zahlen und Bestandsaufnahmen, mit Zeitpunkt und Messmethode. | Sobald eine Zahl **eine Entscheidung tragen** soll. |
| 7 | **Methodik-Lehre** | `docs/methodik/` | Ein konkreter Denkfehler, wie er entstand und woran man ihn wiedererkennt. | Sobald jemand einen Irrtum begangen hat, der **wieder passieren kann** (R6). |
| 8 | **Änderungsprotokoll** | `CHANGELOG.md` | Außensicht: Was ist am Ergebnis jetzt anders? | Beim Fast-Forward auf den Bauzweig (R4). |
| 9 | **Baustufen-Zusammenfassung** | `docs/baustufen/B<n>.md` | Was in einer Baustufe gebaut wurde und die wichtigen A-Entscheidungen in Prosa, mit Verweisen. | Wenn eine Baustufe abgenommen ist. |
| 10 | **Handbuchkapitel** | `docs/handbuch/` | Anleitung für Anwender einer Funktion, nach Rollen geordnet, mit Index. | Sobald eine Anwenderfunktion fertig ist. Jedes Kapitel wird in der Testphase T an der laufenden Anwendung nachvollzogen (E32, D6). |

Dazu kommen, ohne eigene Art: die **Bauentscheidungen** als Tabellenzeilen in
`docs/annahmen.md` (E32, D5) und die **Systembeschreibung** `docs/system.md`.

### 3.1 Zwei Abgrenzungen

**Tagebuch ≠ Änderungsprotokoll.** Das Tagebuch blickt nach innen und ist strikt
chronologisch, mit Sackgassen und Fehlgriffen. Das Änderungsprotokoll blickt nach außen, ist
kuratiert und nach Thema geordnet. Eine Sitzung mit Ergebnis erzeugt beides, das
Änderungsprotokoll aber erst beim Fast-Forward.

**Entscheidung ≠ Ablauf.** Die Entscheidung sagt, *warum* es so ist, der Ablauf sagt, *wie*
man es tut. Beides steht nicht im selben Dokument.

## 4. Die Grundregeln

### R1: Nichts ist fertig ohne Dokumentation

Eine Änderung umfasst die Sache und alle betroffene Dokumentation, im selben Commit. Nach jedem
Arbeitsschritt wird die ganze Doku-Fläche durchgegangen (Abschlussliste, §7). Am häufigsten
vergessen: Bestandslisten und Inventare, die eine geänderte Tatsache noch alt behaupten.

### R2: Eine Sitzung, ein Tagebucheintrag

Eine Sitzung ist ein zusammenhängender Arbeitsblock. Jede Sitzung und jeder Auftrag
hinterlässt einen Tagebucheintrag als eigene Datei in `docs/tagebuch/` (`CLAUDE.md`,
Bauauftrag Regel 18).

Der Eintrag wird angelegt, sobald absehbar ist, dass geändert oder erkannt wird, im Zweifel
gleich zu Beginn, laufend gepflegt und spätestens am Ende der Sitzung abgeschlossen, nicht am
Ende aus dem Gedächtnis rekonstruiert. **Uhrzeiten werden abgelesen, nicht geschätzt.** Wer
keine Uhr zur Hand hat, schreibt „—“. Der Abschnitt „Sackgassen / Verworfenes“ ist Pflicht und
bleibt nur leer, wenn wirklich nichts verworfen wurde.

Gespräche werden nie als Verlauf gesichert, sondern als eigens angefertigtes Protokoll
festgehalten (Art 4, E32 D4).

### R3: Jede Grundsatzentscheidung bekommt ein Dokument

Kontext, erwogene Möglichkeiten, **Entscheidung**, Folgen, Datum, Entscheider und der Abschnitt
**„Neu zu bewerten, falls …“**. Ohne ihn ist eine Entscheidung ein Dogma. Verworfene
Möglichkeiten werden mit ihrem Grund genannt. Möglichkeiten, die nicht überliefert sind, werden
nicht nachträglich erfunden.

Wann **kein** Entscheidungsdokument entsteht: Gegenprobe „Könnte in sechs Monaten jemand
fragen ‚warum eigentlich so?‘, und die Antwort wäre nicht mehr offensichtlich?“ Nur dann. Eine
Bauentscheidung ist eine Zeile `A<nr>`, eine Kleinigkeit ein Absatz im Tagebuch.

### R4: Nie umschreiben, sondern datiert nachtragen

Tagebücher, Entscheidungen, Protokolle und Faktenblätter werden nicht rückwirkend
umgeschrieben. Was sich als falsch herausstellt, bekommt einen Nachtrag mit Datum und Urheber
(`> **Nachtrag 2026-12-16 (<Urheber>):** …`). Ebenso bekommen E1–E31 in `docs/konzept.md`
je einen datierten Nachtrag „Neu zu bewerten, falls …“ statt einer Umschreibung.

**Sammeldateien** (`docs/uebergabe.md`, `CHANGELOG.md`) pflegt nur der Orchestrator oder ein
von ihm beauftragter Worker beim Fast-Forward auf den Bauzweig. Parallele Bahnen schreiben
nicht hinein, sonst entstehen Konflikte. Tagebucheinträge, Protokolle und Handbuchkapitel sind
je Eintrag eine eigene Datei und entstehen im Zweig der Bahn. Bei parallelen Bahnen legt jede
Bahn nur ihre Lehre-Datei an. Den Eintrag im Methodik-Index `docs/methodik/MEMORY.md` macht,
wer zusammenführt.

Ausnahmen:
- Die Übergabe und laufende Bestandslisten zeigen den aktuellen Stand und dürfen überschrieben
  werden. Ihre Geschichte steckt in der Versionsverwaltung.
- In einer Entscheidung darf die Zeile `**Status:**` geändert werden (Vorschlag → Entschieden →
  Überholt/Zurückgezogen), jeder Wechsel mit datiertem Nachtrag. Die Kästchen unter „Was jetzt
  zu tun ist“ dürfen abgehakt werden.

### R5: Ein Ablauf gilt erst, wenn er einmal real durchlaufen wurde

Jeder Ablauf trägt im Kopf `**Erprobt:** ja, <Datum>, <von wem>` oder
`**Erprobt:** NEIN — Entwurf`. Ein unerprobter Ablauf ist eine Vermutung in Befehlsform.

### R6: Lehren gehören ins Projekt, nicht ins Gedächtnis eines Werkzeugs

Hat jemand einen Denkfehler gemacht, entsteht eine Datei in `docs/methodik/` und eine Zeile im
Index `docs/methodik/MEMORY.md`. Nicht im internen Gedächtnis eines KI-Werkzeugs, nicht in
einem Chatverlauf, nicht im Kopf einer Person: Wissen, das im Werkzeug liegt, ist beim
Werkzeugwechsel weg.

Eine Lehre hat vier Teile: **der Fall** (konkret, mit Zahlen), **die Lehre** (ein Satz, fett),
**woran man es wiedererkennt** (Merkmale, keine Theorie) und **die Prüffrage**, die man sich
künftig vorher stellt.

### R7: Die Übergabe ist der Wiedereinstieg

`docs/uebergabe.md` beantwortet einem Fremden in fünf Minuten: Wo stehen wir, was ist als
Nächstes dran, was ist gerade kaputt, worauf warten wir und auf wen. Sie ist eine Tür, kein
Archiv: **höchstens 120 Zeilen** (§13). Wird sie länger, wandert Älteres ins Tagebuch oder in
die Baustufen-Zusammenfassung.

Sie trägt oben einen maschinenlesbaren Kopf mit fünf Feldern, die zusammen mit dem Text
fortgeschrieben werden: `stand`, `status`, `naechster_schritt`, `wer`, `wartet_auf`. `status`
ist einer von `aktiv`, `ruht`, `blockiert`, `idee`, `verworfen`, `abgeschlossen`.

### R8: Herkunft kennzeichnen: gemessen, gelesen, vermutet oder offen

Jede Tatsachenbehauptung trägt erkennbar ihren Ursprung:

- **gemessen:** selbst erhoben, mit Methode und Zeitpunkt (trägt die Zahl eine Entscheidung: Faktenblatt)
- **gelesen:** aus einer Quelle übernommen, mit Quellenangabe
- **vermutet:** Schluss, Analogie, Plausibilität
- **offen:** ungeklärt und ausdrücklich als Lücke stehen gelassen

Beim Verdichten fällt der Konjunktiv als Erstes weg. Eine Vermutung darf einen Arbeitsschritt
vorschlagen, aber keine Entscheidung begründen. Wer eine Vermutung in eine Entscheidung
einbaut, misst sie vorher.

## 5. Sitzungsbeginn

1. **Ist-Stand holen:** den eigenen Zweig und seinen Kopf prüfen, bevor etwas gelesen oder
   geändert wird.
2. **Lesen in der Reihenfolge aus `CLAUDE.md`:** Übergabe, diese Datei, bei Bedarf
   `docs/konzept.md`, für den Bau Bauauftrag und `docs/annahmen.md`. Neu im Projekt: zuerst
   `EINSTIEG.md`.
3. **`docs/methodik/MEMORY.md` lesen:** die bekannten Denkfehler.
4. **Den letzten Tagebucheintrag lesen.**
5. **Tagebucheintrag anlegen**, sobald absehbar ist, dass geändert oder erkannt wird (R2).
6. **Ist-Zustand prüfen, bevor etwas geändert wird.** Nicht aus der Dokumentation ableiten,
   was der Fall ist. Dokumentation kann veraltet sein.

Wer diese Schritte nicht ausführen kann, sagt das ausdrücklich, bevor er anfängt.

## 6. Während der Arbeit

Bei Widerspruch zwischen Vorgabe und Wirklichkeit geht die Entscheidung sichtbar an den
Zuständigen (§2). Niemand wählt still eine Seite. Sackgassen, Zahlen und wiederkehrende
Handgriffe werden sofort festgehalten, nicht erst am Ende (R2, Art 6, Art 5).

## 7. Abschlussliste (Definition of Done)

Diese Liste wird abgehakt und im Tagebucheintrag zitiert, nicht überflogen.

- [ ] **Tagebucheintrag** vollständig, mit „Sackgassen / Verworfenes“
- [ ] **Entscheidung** dokumentiert, falls eine Grundsatzentscheidung getroffen wurde (Dokument + Kurzfassung in `docs/konzept.md`); **Bauentscheidung** als Zeile `A<nr>` in `docs/annahmen.md`
- [ ] **Protokoll** angelegt, falls ein wichtiges Gespräch stattfand
- [ ] **Ablauf** angelegt oder aktualisiert, falls eine Prozedur wiederholbar sein soll
- [ ] **Faktenblatt** angelegt, falls Zahlen eine Entscheidung tragen
- [ ] **Methodik-Lehre** angelegt, falls sich jemand geirrt hat, den Eintrag im Index `docs/methodik/MEMORY.md` macht, wer zusammenführt
- [ ] **Handbuchkapitel** angelegt oder nachgezogen, falls eine Anwenderfunktion fertig oder geändert ist
- [ ] **Baustufen-Zusammenfassung** geschrieben, falls eine Baustufe abgenommen ist
- [ ] **Bestandslisten und Inventare** nachgezogen, die häufigste vergessene Fläche
- [ ] **`make doku` ausgeführt**, exit 0, Ausgabe im Tagebuch zitiert
- [ ] **Sache und Doku im selben Commit**, Arbeitsverzeichnis sauber, kein Dokument behauptet noch den alten Zustand
- [ ] **Sammeldateien** nicht selbst geändert, außer als Orchestrator oder von ihm beauftragter Worker beim Fast-Forward (dann Übergabe und `CHANGELOG.md` nachgezogen)

Die Prüfung `make doku` ersetzt die Liste nicht. Sie prüft, was maschinell prüfbar ist, und
ist die Untergrenze, nicht das Ziel.

## 8. Namen und Formate

- **Tagebuch und Faktenblatt:** `JJJJ.MM.TT.HH.MM.SS-kurz-beschreibender-name.md`. So
  sortiert eine schlichte Dateiliste chronologisch.
- **Protokoll:** `JJJJ-MM-TT-kurzname.md`.
- **Entscheidung:** `E<nr>-<kurzname>.md`. Die Zählung setzt E1–E31 aus `docs/konzept.md`
  fort. Eine Nummer wird nie neu vergeben, auch nicht nach Rücknahme (dann Status
  „Zurückgezogen“ und Verweis auf die Nachfolgerin).
- **Baustufen-Zusammenfassung:** `B<n>.md`.
- **Methodik-Lehre:** `lehre_kurzer_merksatz.md`, Unterstriche, klein.
- **Ablauf und Handbuchkapitel:** sprechender Name ohne Zeitstempel. Sie werden gepflegt,
  nicht archiviert.
- **Querverweise** in doppelten eckigen Klammern mit dem Dateinamen ohne `.md`, zum Beispiel
  `[[E32-doku-standard]]`. `make doku` meldet Verweise ohne Ziel.
- **Kopf der Übergabe:** zwischen zwei Zeilen aus drei Bindestrichen ganz am Dateianfang, eine
  Zeile je Feld in der Form `feld: wert`. Keine Verschachtelung, keine Listen, keine
  mehrzeiligen Werte.
- **Datumsangaben ausgeschrieben:** `2026-12-16`, nie „letzte Woche“, nie „gestern“.
- **Sprache:** Deutsch. **Rechtschreibung:** die neue („dass“, „muss“), in jeder Datei.

## 9. Keine Infrastrukturdetails

Schwabencode wird Open Source. Die Dokumentation enthält deshalb **keine**:

- Hostnamen und Adressen der eigenen Infrastruktur,
- Pfade außerhalb des Repos (Benutzerverzeichnisse, Server-Verzeichnisse),
- Konten, Benutzernamen, Schlüssel oder Token,
- Personendaten Dritter.

Beispiele verwenden `example.org`, `localhost` oder `127.0.0.1`. Was der Betrieb an solchen
Angaben braucht, gehört in die Konfiguration, nicht in Code oder Doku. Geprüft wird das mit
einer Sperrwortliste, die außerhalb des Repos liegt. Die Prüfung läuft auf dem Host, nicht
über `make doku` im Container, denn dort ist die Liste nicht sichtbar:
`python3 -I werkzeuge/doku_pruefen.py --bauzweig --sperrworte <Liste>`, beim Fast-Forward
durch den Orchestrator.

## 10. Für KI-Agenten, gleich welchen Modells

- **Keine Änderung an fremden Systemen oder an Produktivem ohne Bestätigung** des Zuständigen.
- **Eine neue Grundsatzentscheidung legt ein Agent mit `**Status:** Vorschlag` an,** auch wenn
  er die Wahl für eindeutig hält. Auf „Entschieden“ setzt sie der Eigentümer oder ein Agent auf
  dessen ausdrückliche Anweisung, die im Tagebuch zitiert wird.
- Im Übrigen gilt für Agenten dasselbe wie für Menschen: Kopfzeile (§2), Lehren ins Projekt
  (R6), Herkunft kennzeichnen (R8), Grenzen offen sagen (§5).

## 11. (frei)

Dieser Abschnitt bleibt frei, damit die Nummern dem Gerüst folgen und §14 die Probe bleibt.

## 12. Diese Regeln ändern

Eine Änderung an dieser Datei ist eine Grundsatzentscheidung (§2, R3) und braucht die
Zustimmung des Eigentümers. Regeln, die im Weg stehen, werden geändert, nicht unterlaufen.

## 13. Umfang: Türen müssen Türen bleiben

Dokumentation, die niemand mehr lesen kann, ist keine. `make doku` meldet diese Grenzen:

| Datei | Grenze |
|---|---|
| **`docs/uebergabe.md`** | **≤ 120 Zeilen** |
| **`docs/methodik/MEMORY.md`** | **≤ 80 Zeilen**, eine Zeile je Lehre. Darüber werden verwandte Lehren zu einer Zeile mit mehreren Verweisen verdichtet, die Dateien bleiben. |
| `CHANGELOG.md` | laufendes Jahr; Älteres nach `archiv/CHANGELOG-JJJJ.md` |

Tagebuch, Entscheidungen und Protokolle wachsen unbegrenzt. Sie werden nie am Stück gelesen,
sondern gezielt aufgeschlagen. Deshalb müssen ihre Dateinamen sprechen (§8).

## 14. Die wiederkehrende Probe

**Einmal im Monat und vor jedem Neuzugang** bekommt eine **frische** Sitzung, gern mit einem
anderen Werkzeug, nur das Repo und beantwortet fünf Fragen:

1. Worum geht es in diesem Vorhaben?
2. Was ist gerade der Stand?
3. Was ist gesperrt oder unsicher, und warum?
4. Wer wartet auf wen?
5. Woran würdest du als Nächstes arbeiten, und warum genau daran?

**Bestanden ist die Probe nur, wenn die Antwort auch sagt, was sie *nicht* beantworten
kann.** **Wer die Doku geschrieben hat, darf die Probe nicht selbst abnehmen.** Das Ergebnis
kommt als Protokoll nach `docs/protokolle/`. Was die Probe findet, ist die Reparaturliste.
