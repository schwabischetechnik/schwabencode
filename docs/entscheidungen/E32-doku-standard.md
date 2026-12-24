# E32: Schwabencode bekommt einen Doku-Standard, der ab sofort im Bau gilt

**Status:** **Entschieden (15.12.2026, Eigentümer)**
**Verfasst:** Bauagent der S1-Bahn · Claude (KI), nach dem Plan „Doku-Standard“ vom 15.12.2026
**Gegengelesen:** —
**Betrifft:** gesamte Dokumentation des Projekts; alle Bau-Sitzungen ab S1; Vertragsfassung G-001 v002; später die Projekte, die mit Schwabencode gebaut werden (D1)

Kurzfassung im Entscheidungsprotokoll: `docs/konzept.md`, Eintrag E32. Regelwerk: `docs/ARBEITSREGELN.md`.

## Kontext

Der Eigentümer hat gefragt, ob die Dokumentation bisher zu wenig betrachtet wurde. Die Lage am 15.12.2026:

- **gemessen:** `docs/uebergabe.md` war zuletzt am 12.12. geändert worden. Seitdem kamen 144 Commits hinzu, E30 und E31 fehlten darin.
- **gelesen:** `README.md` nannte noch Baustufe B0 als Stand, der Bau stand in B3.
- **gelesen:** `docs/spec/` ist ein Bauvertrag für Agenten (`00-bauauftrag.md`: „Einstieg für den Agenten“) und keine Doku für Menschen.
- **gelesen:** Keine der Entscheidungen E1–E31 in `docs/konzept.md` sagt, unter welcher Bedingung sie neu zu bewerten ist. `docs/annahmen.md` führt rund 580 Bauentscheidungen als Tabellenzeilen.
- **gelesen:** Die Baugeschichte stand nur außerhalb des Repos, in den Notizen des Leitstands, in Aufgabenordnern und im Gedächtnis der Sitzungen.
- **gelesen:** Ein Benutzerhandbuch war nicht vorgesehen, nur `docs/betrieb.md` für Betreiber in B10.

Vorbild war ein werkzeugneutrales Doku-Regelwerk („Gerüst“). Es hat zehn Dokumentarten mit je genau einem Auslöser, dazu Grundregeln, ein Prüfskript und eine monatliche Probe.

## Erwogene Möglichkeiten

| Möglichkeit | Vorteil | Nachteil | Kosten / Aufwand |
|---|---|---|---|
| **A: eigener Standard, angepasst aus dem Gerüst** | Regeln bewährt, werkzeugneutral, später als Vorlage für das Produkt nutzbar (D1) | Anpassung nötig, Pflichten für jede Bau-Sitzung | Schritte S1–S8, ein Prüfwerkzeug nur mit Standardbibliothek |
| B: das Gerüst unverändert übernehmen | keine Anpassungsarbeit | bringt Gesprächsverläufe, Umfangsstufen, Zeigerdateien für andere Werkzeuge und persönliche Übergaben mit, die D4 und der Bau nicht brauchen | wenig Aufbau, viel Ballast |
| C: nichts tun | kein Aufwand im Bau | die gemessene Lage bleibt: Übergabe veraltet, Baugeschichte nur außerhalb des Repos, keine Anleitung für Anwender | später ein großer Nachholaufwand vor der Veröffentlichung |

Die Fragen D3 und D5–D8 hatten jeweils mehrere Auswahlmöglichkeiten. Hier steht nur die gewählte. Die übrigen sind in diesem Dokument nicht festgehalten, und es werden keine nachgetragen.

## Entscheidung

**Schwabencode bekommt den Doku-Standard A, mit den Festlegungen D1–D8. Er gilt ab sofort im laufenden Bau und wird in der Vertragsfassung G-001 v002 verankert.**

| # | Festlegung | Wortlaut / Auswahl des Eigentümers |
|---|---|---|
| D1 | Ein Standard für beides: das Werkzeug selbst und die Werkzeuge, die damit gebaut werden. Die Produktseite ist ein eigenes Thema. | „Im Grunde beides. Wir müssen das Tool selbst sauber dokumentieren, aber dann auch die Tools die wir mit dem Tool bauen. Wir brauchen maschinenlesbare, menschenlesbare Doku, Anleitungen für Anwender, es müssen alle getroffenen Entscheidungen und wichtige Gespräche dokumentiert werden. In beiden Fällen.“ |
| D2 | Umfangreiche Doku für Menschen ist ausdrücklich gewollt. | „Mir ist umfangreiche menschenlesbare Doku wichtig.“ |
| D3 | Gilt ab sofort im laufenden Bau, verankert in G-001 v002. | Auswahl „Jetzt, im Vertrag“ |
| D4 | Keine Chatverläufe, nur eigens angefertigte Protokolle, im Projekt selbst knapper als später im Werkzeug. | „Nein, keine Chatverläufe, nicht so detailliert. Es müssen immer separate, extra dafür angefertigte Protokolle sein. Im Projekt Schwabencode selbst noch weniger genau, als dann innerhalb des Tools.“ |
| D5 | Ab E32 ein Volldokument je Grundsatzentscheidung. E1–E31 bleiben, mit je einem datierten Nachtrag „Neu zu bewerten, falls …“. A-Nummern bleiben Tabelle, dazu je Baustufe eine lesbare Zusammenfassung. Entscheidungen des Leitstands, die das Projekt betreffen, werden als Protokoll erwähnt. | Auswahl „Ab E32 voll, Rest lesbar“ |
| D6 | Das Benutzerhandbuch wächst je Baustufe, jedes Kapitel wird in der Testphase T (E29) nachvollzogen. | Auswahl „Wachsend je Baustufe“ |
| D7 | Ein Rückblick „Baugeschichte 03.12. bis 15.12.2026“, als nachträglich gekennzeichnet, jede Aussage mit Quelle, ohne Infrastrukturdetails. Danach läuft das Tagebuch. | Auswahl „Ein Rückblick-Dokument“ |
| D8 | Ablage der Planung im Belegordner und in der Aufgabenliste des Orchestrators, kein neues Forgejo-Repo. | Auswahl „Belegordner + Aufgabenliste“ |

Begründung: Die Lage im Kontext zeigt, dass die bisherige Doku dem Bau nicht folgt und Menschen nicht erreicht. Das widerspricht D2 und der Leitlinie „langfristig pflegeleicht“. Nach einer Veröffentlichung als Open Source wäre das teurer nachzuholen als jetzt.

Warum nicht B, die naheliegendste verworfene Möglichkeit: Das Gerüst sichert Gesprächsverläufe, und das schließt D4 ausdrücklich aus. Seine Umfangsstufen, Zeigerdateien und persönlichen Übergaben fügen bewegliche Teile hinzu, die dieser Bau nicht braucht. Übernommen werden die Dokumentarten, die Grundregeln ohne den Teil über Mitschriften, die Abschlussliste, die Längengrenzen und die Probe.

## Folgen

**Erwünscht:**
- Eine neue Sitzung und ein neuer Mensch finden Stand, Entscheidungen und Anleitungen im Repo, ohne Wissen von außerhalb.
- Jede Entscheidung ab E32 nennt ihren Preis und die Bedingung, unter der sie neu zu bewerten ist.
- Das Regelwerk dient später als Vorlage für die Doku der Projekte, die mit Schwabencode gebaut werden (D1).

**Erkauft (was wir dafür in Kauf nehmen):**
- Jeder Auftrag schreibt einen Tagebucheintrag, jede fertige Anwenderfunktion ein Handbuchkapitel. Das kostet in jeder Bau-Sitzung Zeit.
- Die Sammeldateien `docs/uebergabe.md` und `CHANGELOG.md` pflegt nur der Orchestrator beim Fast-Forward. Eine Bahn kann den Stand dort nicht selbst nachtragen.
- Die Vertragsfassung v002 lässt sich nicht still zurücknehmen, nur über eine v003, die der Eigentümer freigibt.

**Was jetzt zu tun ist:**
- [ ] S1 Regelwerk und E32 (dieses Dokument, `docs/ARBEITSREGELN.md`, Vorlagen, Verweise in `CLAUDE.md` und im Bauauftrag) — S1-Bahn — vor S2
- [ ] S2 Prüfwerkzeug und `make doku` — vom Orchestrator vergeben — nach S1
- [ ] S3 Zielvertrag G-001 v002 — Orchestrator nach Freigabe des Eigentümers — nach S2
- [ ] S4 bis S8 (Einstieg und Stand, Geschichte und Lehren, Nachträge zu E1–E31, Handbuch und Abläufe, Protokoll und Probe) — vom Orchestrator vergeben — nach S3, in Bahnen parallel

## Neu zu bewerten, falls …

- falls die Übergabe trotz der Pflege beim Fast-Forward wieder mehr als eine Baustufe hinter dem Bauzweig zurückliegt.
- falls die Doku-Pflichten in einer Baustufe mehr als ein Viertel der Diffzeilen ihrer Aufträge ausmachen.
- falls sich in der Testphase T mehr als ein Handbuchkapitel je Baustufe an der laufenden Anwendung nicht nachvollziehen lässt.
- falls die Entscheidung zum Produktthema (D1, zweiter Teil) dem Standard widerspricht.

## Nachträge

Keine.
