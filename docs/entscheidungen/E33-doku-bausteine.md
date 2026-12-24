# E33: Schwabencode legt in betreuten Projekten sechs Doku-Arten als Dateien im Repo an, nur über den Zweig der Aufgabe

**Status:** **Entschieden (15.12.2026, Eigentümer)**
**Verfasst:** Bauagent der Doku-Bahn · Claude (KI), nach dem Plan „Doku-Bausteine im Produkt“ vom 15.12.2026
**Gegengelesen:** —
**Betrifft:** die Projekte, die Schwabencode betreut; Spezifikation und Bau im eigenen Ziel G-002 nach Abnahme von G-001; bis dahin nur Doku im Repo von Schwabencode

Kurzfassung im Entscheidungsprotokoll: `docs/konzept.md`, Eintrag E33.

## Kontext

E32 regelt die Doku von Schwabencode selbst (gelesen, E32). Nach D1 von dort soll derselbe Standard auch für die Projekte gelten, die Schwabencode betreut. Offen war, welche Doku das Produkt in einem betreuten Projekt anlegt, wo sie liegt, wer sie schreibt und wie sie geprüft wird. Die Fragen P1–P10 hat der Eigentümer am 15.12.2026 einzeln beantwortet, P11 nach dem kalten Review des Plans.

P1–P11 hat der Eigentümer am 15.12.2026 einzeln entschieden (Quelle: Planung „Doku-Bausteine im Produkt“ im Belegordner des Baus, unverändert). Verallgemeinerung von P10 nach ARBEITSREGELN §9 durch den Leitstand nach dem Muster von V-20, nicht Wortlaut des Eigentümers.

**gemessen** am 15.12.2026 auf dem Bauzweig `88c17b0`, vom kalten Review bestätigt (Kapitelnummern meinen `docs/spec/`, die Angaben gelten für diesen Stand):

- Ins Repo eines betreuten Projekts schreibt Schwabencode nur auf einem Weg. Die Plan-Freigabe legt den Zweig an (Job `zweig_vorbereiten`, 03 §5). Commits entstehen nur im Arbeitsplatz in `umsetzung` (05 §10.8). Der Spiegel ist ein nacktes Repository, und `git.py` kann keinen Commit anlegen (07 §2). Danach kommt der Pull Request, den ein Mensch mergt (03 §3 Nr. 13). Schwabencode benutzt keinen Endpunkt für ein Wiki oder für Dateien (04 §2).
- `deploy-integration`, `deploy-live` und `rueckblick` laufen nach dem Merge (03 §3).
- Die Kette ist eine feste Tabelle (E12) mit den Eigenschaftstests R1–R12 (03 §10).
- Audit und Diff-Review sind blind für `issue_text, chat, plan, erkundung, autor_urteil`. Die Programmprüfung vergleicht nur Quellennamen (`paket._pruefen_blind`). Was im Diff steht, sehen die Prüfer immer.
- Klasse trivial ohne Diff-Review gilt nur bis 300 geänderte Zeilen, gezählt über alle Dateien (03 §7).
- Die Plankorrektur entfernt beantwortete offene Entscheidungen. Der freigegebene Plan enthält sie also nicht mehr. Die Antworten stehen in den Läufen von `entscheidungen` (05 §8, §10.5).
- `rueckblick` erzeugt `Definitionsvorschlag`. Übernommen wird über eine neue Aufgabe der Kette (02, 13 §6).
- E22 begrenzt G-001 auf Haupt- und Fehlerkette.

**gelesen:** Der kalte Review der ersten Planfassung meldete 19 Befunde, davon 11 belegt. Unter anderem stünde Doku im Zweig im Diff, den Audit und Diff-Review sehen: Das Protokoll entspricht der Quelle `chat`, Entscheidung und Handbuch entsprechen `plan`, das Tagebuch entspricht `autor_urteil`. Die Doku zählte in die 300-Zeilen-Grenze, und der Spiegel kann keinen Commit anlegen. Daraus entstand die Frage P11.

## Erwogene Möglichkeiten

| Möglichkeit | Vorteil | Nachteil | Kosten / Aufwand |
|---|---|---|---|
| **A: Doku als Dateien im Repo des Projekts, nur über den Zweig der Aufgabe, ohne neuen Schritt in der Kette (P1–P11)** | ein einziger Schreibweg ins Repo, den Merge macht ein Mensch (P1); die Tabelle der Kette und R1–R12 bleiben (P3) | Audit und Diff-Review sehen die Doku-Pfade nicht (P11); das Protokoll ist vor dem Merge über 40 000 Zeichen nicht wiederherstellbar | eigenes Ziel G-002 mit Spezifikation und Bau (P9) |
| B: Wiki | nicht überliefert | Schwabencode benutzt keinen Endpunkt für ein Wiki (04 §2) | nicht überliefert |
| C: neuer Schritt in der Kette | nicht überliefert | Die Kette ist eine feste Tabelle (E12) mit den Eigenschaftstests R1–R12. | nicht überliefert |
| D: erste Planfassung, vom kalten Review bemängelt: Doku für die Prüfer sichtbar, mit eigenem Commit | nicht überliefert | Die Blind-Regel wird umgangen, obwohl R11 grün bleibt. Die Doku zählt in die 300-Zeilen-Grenze. Der Spiegel kann keinen Commit anlegen. | nicht überliefert |
| E: Lehren als `Definitionsvorschlag` | nicht überliefert | Die Felder passen nicht, Hineinpacken wäre verlustbehaftet. | nicht überliefert |

Die Fragen P1–P11 hatten jeweils mehrere Auswahlmöglichkeiten. Hier steht nur, was die Planung ausdrücklich verwirft oder was der kalte Review an der ersten Planfassung bemängelt hat. Die übrigen Auswahlmöglichkeiten sind nicht festgehalten, und es werden keine nachgetragen. „Nichts tun“ ist nicht als Möglichkeit überliefert.

## Entscheidung

**Schwabencode legt in den Projekten, die es betreut, sechs Doku-Arten als Dateien im Repo des Projekts an. Sie kommen nur über den Zweig der Aufgabe hinein, ohne neuen Schritt in der Kette, und die Prüfung `doku` in Schritt 9 prüft sie sperrend. Gebaut wird das als eigenes Ziel G-002 nach Abnahme von G-001.**

| # | Festlegung | Auswahl des Eigentümers |
|---|---|---|
| P1 | Die Doku liegt als Dateien im Repo des betreuten Projekts und kommt nur über den Zweig der Aufgabe hinein, also durch Merge durch einen Menschen. Die Schrittkommentare im Issue bleiben der Spiegel. Kein Wiki. | „Repo, über den Zweig“ |
| P2 | Was ins Repo soll, entsteht vor dem Pull Request. Der Changelog-Eintrag ist eine Datei je Aufgabe. Das Deploy schreibt keine Datei, sein Kommentar nennt die live gegangenen Einträge. Lehren aus dem Rückblick werden Vorschläge. Wer übernimmt, startet eine Doku-Aufgabe durch die normale Kette. | „Vor dem PR, Lehren als Vorschlag“ |
| P3 | Kein neuer Schritt in der Kette. Protokoll und Entscheidung füllt das Programm aus Formulardaten in Vorlagen. Prosa (Tagebuch, Changelog, Handbuch) ist ein Pflicht-Planschritt. | „Kein neuer Schritt“ |
| P4 | Sechs Arten: Protokoll, Entscheidung, Tagebuch, Changelog-Eintrag, Handbuchkapitel, Lehre. | „Die sechs Kernarten“ |
| P5 | Das Chat-Protokoll ist ausführlich und fest: Rückfragen mit den Antworten zusammengefasst, Aussagen mit Gewicht im Wortlaut, verworfene Richtungen mit Grund, gesichtete Code-Stellen. Kein Schalter, kürzer nur über die Vorlage. Kein Chatverlauf. | „Ausführlich, fest“ |
| P6 | Die neue Prüfung `doku` in Schritt 9 ist sperrend. Ein Projekt schaltet einzelne Arten in `projekt.toml` mit Grund ab, sichtbar im Kommentar. | „Sperrend, mit Ausweg“ |
| P7 | Vorlagen werden mitgeliefert und lassen sich unter `.schwabencode/vorlagen/` mit freiem Text überschreiben. Die Pflichtüberschriften stehen fest im Programm. | „Text frei, Pflicht fest“ |
| P8 | Die Ablageorte sind in `projekt.toml` einstellbar und haben Vorgaben. | „Einstellbar, mit Vorgabe“ |
| P9 | Eigenes Ziel G-002 nach Abnahme von G-001. Jetzt nur E33 und der abgelegte Plan. | „Eigenes Ziel nach B10“ |
| P10 | Ablage wie beim Doku-Standard (E32): Belegordner und Aufgabenliste des Orchestrators. | „Wie beim Doku-Standard (E32): Belege + Liste“ |
| P11 | (Nach dem kalten Review gestellt.) Die Doku-Pfade fehlen im Diff von Audit und Diff-Review, in der 300-Zeilen-Zählung und in der Planabdeckung. Protokoll und Entscheidung legt das Programm im Doku-Planschritt in die Arbeitskopie, ohne eigenen Commit. Den Inhalt prüft der Mensch beim Merge, Vollständigkeit und Form prüft Prüfung `doku`. | „Doku-Pfade für Prüfer ausblenden“ |

Annahmen des Planers, mit der Freigabe des Plans bestätigt und einzeln widersprechbar (im Wortlaut):

- ANNAHME: Je beantworteter offener Entscheidung entsteht ein Entscheidungsdokument, ohne offene Entscheidungen keines. — Grund: Körnung von E32.
- ANNAHME: `neu_bewerten_falls` schlägt die KI je offener Entscheidung vor. Im Formular `entscheidungen` steht es vorbefüllt und änderbar, gespeichert wird es in der Antwort. — Grund: Der Mensch verantwortet es, ohne es neu schreiben zu müssen.
- ANNAHME: Ob ein Handbuchkapitel Pflicht ist, legt der Plan fest (`doku.anwenderfunktion`). Der Plan-Review bekommt dafür eine Frage. — Grund: Nur der Plan kennt die Änderung.
- ANNAHME: Lehrvorschläge bekommen eine eigene Tabelle `Lehrvorschlag` (`aufgabe, titel, fall, lehre, erkennungsmerkmale, pruef_frage, status, entschieden_von`). Seite und Übernahme-Ablauf teilen sie mit den Definitionsvorschlägen. — Grund: Felder von `Definitionsvorschlag` passen nicht, Hineinpacken wäre verlustbehaftet (Review).
- ANNAHME: Ein Protokoll ist nur Pflicht, wenn in der Aufgabe `chat-entwurf` angenommen wurde. Bei `aufgabe_aus_issue`, weiteren Unteraufgaben eines Epics (Verweis auf das Protokoll der ersten) und der Fehlerkette entfällt es. — Grund: ohne Gespräch kein Protokoll.
- ANNAHME: Changelog-Einträge sind Einzeldateien `changelog.d/<issue>-<kurz>.md`. Das Zusammenführen bleibt Sache des Projekts. — Grund: keine Konflikte zwischen parallelen Aufgaben (Sammeldatei-Lehre aus dem Doku-Standard, E32).
- ANNAHME: Mitgeliefert werden deutsche Vorlagen. — Grund: Die Oberfläche ist Deutsch.

Begründung: Die Festlegungen folgen der Lage im Kontext. Ins Repo eines betreuten Projekts führt nur der Weg über den Zweig der Aufgabe und den Pull Request, den ein Mensch mergt, und Schwabencode benutzt keinen Endpunkt für ein Wiki oder für Dateien (P1). Die Kette ist eine feste Tabelle mit R1–R12 (P3). Audit und Diff-Review sind blind für `issue_text, chat, plan, erkundung, autor_urteil`, sehen aber alles, was im Diff steht, und die 300-Zeilen-Grenze zählt über alle Dateien (P11). E22 begrenzt G-001 auf Haupt- und Fehlerkette (P9).

Warum nicht C, ein eigener Doku-Schritt in der Kette: Die Kette ist eine feste Tabelle (E12) mit den Eigenschaftstests R1–R12, und die Tabelle in 03 §3 und R1–R12 in 03 §10 bleiben im Wortlaut. Stattdessen füllt das Programm Protokoll und Entscheidung aus Formulardaten in Vorlagen, und die Prosa ist ein Pflicht-Planschritt (P3).

## Folgen

**Erwünscht:**
- Die Doku eines betreuten Projekts liegt nach dem Merge in dessen Repo.
- Die Tabelle der Kette (03 §3) und R1–R12 (03 §10) bleiben im Wortlaut.
- Ein Projekt kann einzelne Arten mit Grund abschalten, sichtbar im Kommentar (P6).
- Ablageorte und Vorlagentexte sind je Projekt einstellbar, die Pflichtüberschriften stehen fest im Programm (P7, P8).

**Erkauft (was wir dafür in Kauf nehmen):**
- Den Inhalt der Doku prüft der Mensch beim Merge. Audit und Diff-Review sehen die Doku-Pfade nicht. Das Programm prüft sie weiter mit `geheimnisse` und `sperrliste`, damit Geheimnisse in der Doku auffallen, und Vollständigkeit und Form mit der Prüfung `doku` (P11).
- Vor dem Merge steckt das Protokoll in der Ausgabe von `chat-entwurf`. Wird der Block über 40 000 Zeichen ausgelassen, ist es nicht wiederherstellbar. Das ist eine zugegebene Lücke wie in E26.
- Jeder Plan hat genau einen Pflicht-Doku-Schritt, außer alle drei Prosa-Arten sind abgeschaltet. In einem Hauptkettenplan ist er der letzte Schritt, in einem Fixplan der vorletzte, damit Regel 16 (Nachstelltest zuletzt) unverändert bleibt (P3).
- Lehren werden erst über eine Folgeaufgabe durch die normale Kette zu Doku (P2).
- P8 erleichtert die Einführung in bestehende Projekte, löst sie nicht.

**Was jetzt zu tun ist:**
- [ ] Phase 0: E33 in `docs/konzept.md` und dieses Dokument — Bauagent — jetzt, unter G-001
- [ ] Vorschlag für den Zielvertrag G-002 als Text im Belegordner — Bauagent — jetzt; das Ziel G-002 legt nach Abnahme von G-001 der Eigentümer an und gibt es frei
- [ ] Zeile „G-002 Doku-Bausteine, Plan im Belegordner“ in `docs/uebergabe.md` — Orchestrator — beim Fast-Forward
- [ ] S1 Spezifikation `docs/spec/14-doku-bausteine.md` mit Nachträgen und kaltem Plan-Review. Offen für S1: der Beweis des Doku-Schritts, ob `f-wege` in der Fehlerkette ein Entscheidungsdokument erzeugt, ob die Nacharbeit den Tagebucheintrag ergänzt, Zeilenangaben gegen den Kopf prüfen — Ziel G-002 (wer: nicht überliefert) — nach Abnahme von G-001
- [ ] S2 Bau nach der geprüften Spezifikation: Kern, dann Dienst und Worker, dann Oberfläche — Ziel G-002 (wer: nicht überliefert) — nach S1

## Neu zu bewerten, falls …

- falls ein Projekt Doku außerhalb des Repos braucht.
- falls lokale Modelle den Doku-Schritt messbar oft verfehlen (M0 oder Betrieb).
- falls Lehren ohne Folgeaufgabe sichtbar sein sollen.
- falls die Doku doch eine KI-Prüfung des Inhalts braucht.

## Nachträge

Keine.
