# Masken der Oberfläche: Zweck und Gewichtung

Stand 27.12.2026. Diese Datei beschreibt jede Seite der Weboberfläche: wozu es sie gibt, wer sie benutzt
und was dort Vorrang hat. Sie ist die Vorgabe für die Bildentwürfe und für die neue Gestaltung. Welche
Inhalte eine Seite hat, legt weiterhin `docs/spec/09-oberflaeche-und-rechte.md` §4 fest. Diese Datei
regelt, **wie stark** etwas hervortritt.

## Entscheidung zur Gestaltung

Der Eigentümer hat am 27.12.2026 aus drei Bildrichtungen gewählt (Wortlaut): „A vom Aufbau her, B vom Stil
her. C vom Stil her als Nachtmodus, aber immer Aufbau A“. Die zweite Bildrunde hat er freigegeben („Ja passt
so“). Daraus folgt:

- **Aufbau:** Seitenleiste links mit Logo und Anzeigename, „Wartet auf mich“ mit Zähler, „Projekte“ und für
  Instanz-Admins „Verwaltung“; Version unten. Oben eine dünne Kopfzeile mit Brotkrumen links, Konto und
  Abmelden rechts. Auf schmalen Bildschirmen wandert die Seitenleiste nach oben.
- **Heller Modus:** gebrochenes Weiß, Seitenleiste in Leinen, Waldgrün als Akzent, Salbei für die aktuelle
  Seite, Überschriften mit Serifen.
- **Dunkler Modus:** dunkler Grund, Cyan als Akzent, Petrol für die aktuelle Seite, derselbe Aufbau.
- Beide Modi sind ein Stylesheet mit zwei Farbsätzen; der Modus folgt der Systemeinstellung.

## Grundsatz

Vorgabe des Eigentümers (27.12.2026, Wortlaut):

> So wenig Informationen auf einer Seite wie möglich, aber so daß es noch sinnvoll ist. Es gibt nichts
> schlimmeres als überladene Seiten. Insgesamt best practices UI. Möglichst wenig scrollen, möglichst viel
> auf einem Bildschirm.

Daraus folgt für jede Maske:

- **Eine Hauptaufgabe je Seite.** Sie steht oben, und ihre Schaltfläche ist die einzige hervorgehobene.
- **Weniger zeigen heißt nicht weglassen.** Was die Spezifikation verlangt, bleibt erreichbar: über
  Reiter, Aufklappen oder eine Folgeseite. Jede Maske nennt unten unter „Bei Bedarf“, was zurücktreten
  darf.
- **Ein Bildschirm.** Der Desktop mit 1440 × 900 zeigt die Hauptaufgabe ohne Scrollen. Lange Inhalte wie
  Pläne, Protokolle und Eingabepakete scrollen in ihrem eigenen Feld, nicht die ganze Seite.
- **Zustände sind auf einen Blick lesbar:** Text und Farbe, nie Farbe allein.

Feste Vorgaben aus 09 §5, die jede Gestaltung einhält:

- ein eigenes Stylesheet, höchstens 600 Zeilen, ohne Framework;
- Farben über CSS-Variablen, heller und dunkler Modus nach Systemeinstellung;
- Bedienung mit der Tastatur, sichtbarer Fokus, Beschriftung an jedem Feld, Kontrast mindestens 4.5:1;
- ohne JavaScript benutzbar; htmx lädt nur nach;
- Zeiten im Format `TT.MM.JJJJ HH:MM`;
- Code, Diffs und Protokolle in fester Schrift.

**Rollen** (09 §3): Leser (L), Entwickler (E), Leitung (P), Admin (A) je Projekt, dazu der Instanz-Admin.
Die Rollen sind gestaffelt: Jede schließt die Rechte der vorherigen ein.

**Kernmasken der ersten Bilderrunde** sind mit ★ markiert.

---

## Rahmen (alle angemeldeten Seiten)

- **Vorlage:** `templates/basis.html`, `templates/rahmen.html`
- **Zweck:** Orientierung. Wo bin ich, was wartet auf mich, wie komme ich zurück?
- **Immer sichtbar:**
  - Name der Instanz (`SC_ANZEIGENAME`) als Weg zur Startseite;
  - „Wartet auf mich“ mit Zähler;
  - eigenes Konto und Abmelden;
  - Brotkrumen (Projekt › Aufgabe › Lauf).
- **Nur für Instanz-Admins:** Verwaltung mit Projekte, Nutzer, Modellprofile, Verbindungen, Betrieb. Diese
  Punkte sind selten gebraucht und dürfen in einem Menü zusammengefasst werden.
- **Fußzeile:** Version. Unauffällig.
- **Noch nicht gebaut, Platz vorsehen:** Projektwahl in der Kopfzeile, je Projekt Archiv, Kennzahlen und
  Definitionsvorschläge.

## Allgemein

### Anmeldung
- **Adresse und Vorlage:** `/anmelden/`, `konten/anmelden.html`
- **Wer:** alle, nicht angemeldet
- **Zweck:** Mit dem Forgejo-Konto anmelden. Eigene Passwörter gibt es nicht.
- **Hauptaufgabe:** Schaltfläche „Mit Forgejo anmelden“.
- **Immer sichtbar:** Name der Instanz, die Schaltfläche.
- **Zustände:** Fehler der Anmeldung; vorübergehend gesperrt (mit Zeit, statt der Schaltfläche).

### ★ Start: „Wartet auf mich“
- **Adresse und Vorlage:** `/`, `uebersicht/start.html`
- **Wer:** alle angemeldeten Nutzer
- **Zweck:** Zeigt, was **jetzt** meine Entscheidung braucht, und führt mit einem Klick dorthin.
- **Hauptaufgabe:** den ältesten offenen Eintrag öffnen.
- **Immer sichtbar:**
  - Störungen, falls es welche gibt, ganz oben, mit „Gelesen“;
  - die Eingangsliste, gruppiert nach Art: Freigabe, Entscheidung, Annahme und so weiter. Je Eintrag
    Aufgabe, Schritt und „offen seit“.
- **Darunter, knapp:** meine Projekte, je Projekt
  - Name;
  - Zahl der aktiven Aufgaben;
  - offene Freigaben;
  - Stand der Umgebungen als kleines Zeichen (Commit, Smoke-Test gescheitert).
- **Bei Bedarf:** volle Commit-Kennung und Zeit der Umgebungen (Tooltip oder Projekttafel).
- **Zustände:**
  - leer: „Nichts wartet auf dich“ als ruhige, positive Meldung;
  - Störung: hervorgehoben;
  - noch kein Projekt sichtbar.

### Mein Konto
- **Adresse und Vorlage:** `/konto/`, `konten/konto.html`
- **Wer:** alle angemeldeten Nutzer
- **Zweck:** Wer bin ich hier, welche Rollen habe ich, wie werde ich benachrichtigt?
- **Hauptaufgabe:** Kanäle ansehen. Speichern und „Testnachricht senden“ kommen mit B8; bis dahin sind die
  Felder nur zur Ansicht.
- **Immer sichtbar:** Anzeigename, Anmeldename, Rollen je Projekt.
- **Bei Bedarf:** Einstellungen je Kanal (E-Mail, Telegram), aufklappbar.
- **Zustände:** Kanal vom Betreiber nicht eingerichtet; aktiv; inaktiv; Ziel leer.

## Projekt

### ★ Projekttafel
- **Adresse und Vorlage:** `/p/<kurz>/`, `uebersicht/tafel.html` mit `_tafel.html` und `_karte.html`
- **Wer:** alle mit Sicht auf das Projekt; anlegen ab E
- **Zweck:** Wo steht jede Aufgabe des Projekts, und wo hakt es?
- **Hauptaufgabe:** eine Aufgabe öffnen. Danach kommt „Neue Aufgabe“.
- **Immer sichtbar:**
  - acht Spalten nach Schritt: Planung, Plan-Prüfung, Freigabe, Umsetzung, Prüfung, Pull Request,
    Auslieferung, Rückblick;
  - Karten mit Titel, Issue-Nummer, aktuellem Schritt, Klasse und einem Zustandszeichen: läuft, wartet auf
    Mensch, fehlgeschlagen, pausiert.
- **Kopfleiste, eine schmale Zeile:**
  - Stand je Umgebung (Commit, Smoke-Test);
  - KI-Warteschlange (läuft, wartet);
  - offene Freigaben als Zahl.
- **Aktionen:** „Neue Aufgabe“ hervorgehoben; „Aufgabe aus Issue“ und „Fehler melden“ zurückgenommen.
- **Bei Bedarf:**
  - Liste der wartenden KI-Läufe mit Platz;
  - Liste der Freigaben;
  - weitere Karten einer vollen Spalte („+3 weitere“).
- **Zustände:**
  - leere Spalte, ruhig und klein;
  - leeres Projekt mit Hinweis auf „Neue Aufgabe“;
  - Smoke-Test gescheitert, deutlich;
  - kein Recht zum Anlegen: nennt, wer anlegen darf.
- Die Tafel lädt sich alle 15 s neu. Das darf nicht flackern.

### Neue Aufgabe
- **Adresse und Vorlage:** `/p/<kurz>/neu/`, `uebersicht/handlung_neu.html`
- **Wer:** ab E
- **Zweck:** Ein Anliegen in eigenen Worten beschreiben. Der Chat klärt es danach.
- **Hauptaufgabe:** Text eingeben, „Aufgabe anlegen und Chat öffnen“.
- **Immer sichtbar:** ein großes Textfeld und ein Satz Anleitung.

### Aufgabe aus Issue
- **Adresse und Vorlage:** `/p/<kurz>/aus-issue/`, `uebersicht/handlung_aus_issue.html`
- **Wer:** ab E
- **Zweck:** Ein bestehendes Forgejo-Issue als Aufgabe übernehmen.
- **Hauptaufgabe:** Nummer eingeben, „Issue lesen“, dann prüfen und „Übernehmen“.
- **Zustände:** vor dem Lesen nur das Nummernfeld; danach Titel und Text zur Bestätigung; Fehlermeldung.

### Fehler melden
- **Adresse und Vorlage:** `/p/<kurz>/fehler/`, `aufgaben/fehler_melden.html`
- **Wer:** ab E
- **Zweck:** Einen Fehler so beschreiben, dass er sich nachstellen lässt.
- **Hauptaufgabe:** Formular ausfüllen und absenden.
- **Felder:**
  - Titel;
  - erwartet;
  - beobachtet;
  - Schritte zum Nachstellen;
  - Protokollauszug (optional);
  - betroffene Umgebung.
- **Immer sichtbar:** Hinweis, dass alle Felder beim Speichern geschwärzt werden.
- „Erwartet“ und „beobachtet“ dürfen nebeneinander stehen.

### Einrichtung des Projekts
- **Adresse und Vorlage:** `/p/<kurz>/einrichtung/`, `projekte/einrichtung.html` mit `_stammdaten`,
  `_verbindungen`, `_arbeitsort`, `_umgebungen`, `_rollen`, `_profile` und `_einrichten`
- **Wer:** A
- **Zweck:** Ein Projekt betriebsbereit machen und halten.
- **Hauptaufgabe:** „Projekt einrichten“ mit der Ergebnisliste. Die Abschnitte davor liefern die Angaben.
- **Heute:** sieben Formulare untereinander auf einer langen Seite. **Künftig** eine Abschnittsnavigation
  (links oder als Reiter):
  - Stammdaten;
  - Verbindungen;
  - Arbeitsort;
  - Umgebungen (dev, int, live);
  - Rollen;
  - Modellprofile;
  - Einrichten.
  Ein Abschnitt zur Zeit, je mit Zustand (angelegt, fehlt).
- **Immer sichtbar:** Projektname und Kurzname; eingerichtet am … oder „Nicht eingerichtet“.
- **Bei Bedarf:**
  - Vorlage für `projekt.toml`;
  - gelesene `projekt.toml`;
  - überschriebene Schrittdefinitionen.
- **Zustände:**
  - Einrichtung läuft: jede Zeile mit bestanden, gescheitert oder ausstehend;
  - abgebrochen;
  - eingerichtet;
  - gespeichert, als kurze Bestätigung am Abschnitt.

## Aufgabe

### ★ Aufgabe
- **Adresse und Vorlage:** `/p/<kurz>/a/<id>/`, `aufgaben/aufgabe.html` mit `_aufgabe_kopf.html`
- **Wer:** alle mit Sicht; Schaltflächen je nach Rolle
- **Zweck:** Was geschieht mit dieser Aufgabe gerade, und was ist **mein** nächster Schritt?
- **Hauptaufgabe:** der aktuelle Schritt. Er ist groß dargestellt: Satz zur Lage („wartet auf Freigabe
  durch Leitung“), seit wann, und die erlaubten Schaltflächen:
  - starten;
  - neu starten;
  - von Hand;
  - überspringen;
  - pausieren;
  - abbrechen.
  Pflichtgründe stehen als Feld daneben.
- **Kopf, kompakt:**
  - Kennung und Titel;
  - Zustand, Klasse, Fehlerkette;
  - Verweise auf Issue, Zweig und Pull Request;
  - „Sperrliste berührt“ als deutliches Zeichen.
- **Schrittleiste:** alle Schritte der Kette als schmale Leiste oder Fortschrittsband. Gruppen wie auf der
  Tafel, je Schritt Zustand mit Zeichen und Text: offen, läuft, Ergebnis, angenommen, zurückgewiesen,
  übersprungen, fehlgeschlagen.
- **Bei Bedarf, als Reiter:**
  - Plan;
  - Befunde (Kurztabelle);
  - Notizen;
  - Chat;
  - Deployprotokolle;
  - Forgejo-Ausgang (mit „erneut senden“ ab P);
  - Laufverlauf, neueste oben, je Lauf aufklappbar mit „Lauf öffnen“.
- **Zustände:**
  - läuft: Kopf lädt alle 5 s neu;
  - wartet auf Mensch;
  - pausiert mit Grund;
  - fehlgeschlagen mit Fehler;
  - abgeschlossen;
  - Forgejo-Spiegel unvollständig.

### Lauf
- **Adresse und Vorlage:** `/p/<kurz>/a/<id>/lauf/<nummer>/`, `aufgaben/lauf.html`
- **Wer:** alle mit Sicht
- **Zweck:** Nachvollziehen, was ein einzelner Lauf (KI, Programm, Hand) getan und geliefert hat.
- **Hauptaufgabe:** das Ergebnis lesen; falls offen, „Ergebnis annehmen oder zurückweisen“.
- **Immer sichtbar:**
  - Nummer und Titel;
  - Zustand, Art, Dauer, Modell;
  - Fehler, falls vorhanden.
- **Bei Bedarf:**
  - übrige Laufdaten (Runde, ausgelöst, ausgeführt und entschieden von, Zeiten, Token, gekürzt,
    Definitions- und Eingabe-Hash), kompakt in einem Seitenfeld;
  - Reiter Ergebnis, Eingabepaket (gekürzte Quellen markiert), Rohausgaben, Werkzeugaufrufe, Protokoll;
  - Verweis auf den Forgejo-Kommentar.

### Handformular
- **Adresse und Vorlage:** `…/schritt/<kennung>/hand/`, `aufgaben/schritt_hand.html` mit
  `schritt_feld.html`
- **Wer:** ab E (Entscheidungen und Freigaben haben eigene Seiten)
- **Zweck:** Einen Schritt von Hand erledigen statt durch die KI, mit derselben Prüfung.
- **Hauptaufgabe:** das Formular ausfüllen und „Ergebnis abgeben“.
- **Aufbau:** zwei Spalten.
  - Links das Eingabepaket, je Quelle aufklappbar, mit eigenem Scrollbereich.
  - Rechts das Formular.
  - Fehler stehen am Feld, die Zahl der Fehler oben.
- **Bei Bedarf:** Arbeitszweig und Basis-Commit (nur im Schritt Umsetzung).
- **Zustände:**
  - „nicht dran“ mit Verweis zurück zur Aufgabe;
  - Zweig wird vorbereitet;
  - Fehler am Feld.

### Annahme
- **Adresse und Vorlage:** `…/lauf/<nummer>/annahme/`, `aufgaben/handlung_annahme.html`
- **Wer:** ab E
- **Zweck:** Ein Ergebnis prüfen, bevor die Kette weitergeht.
- **Hauptaufgabe:** „Annehmen“. Gleichrangig daneben, aber nicht hervorgehoben, steht „Zurückweisen“ mit
  Pflichtgrund.
- **Immer sichtbar:** das Ergebnis lesbar. Bei Triage, Chat-Entwurf und Ursache als änderbare Felder; beim
  Epic die Unteraufgaben.
- **Bei Bedarf:** „Ergebnis wie geliefert“ als Rohtext.

### Planungs-Chat
- **Adresse und Vorlage:** `…/chat/`, `aufgaben/handlung_chat.html`
- **Wer:** ab E
- **Zweck:** Mit der KI klären, was die Aufgabe genau ist, bis ein Entwurf entsteht.
- **Hauptaufgabe:** Nachricht schreiben und senden. Wie ein Messenger: Verlauf füllt die Fläche,
  Eingabefeld unten fest.
- **Weitere Aktionen:** „Entwurf erzeugen“ deutlich, „Ohne Chat fortfahren“ (mit Grund) zurückgenommen.
- **Zustände:**
  - KI arbeitet, mit Statuszeile „sieht nach: …“;
  - Entwurf liegt vor, mit Verweis zur Annahme;
  - KI konnte nicht antworten;
  - noch kein Chat.

### ★ Offene Entscheidungen
- **Adresse und Vorlage:** `…/schritt/entscheidungen/`, `aufgaben/handlung_entscheidungen.html`
- **Wer:** P, A
- **Zweck:** Die Fragen beantworten, die der Plan offen lässt, damit die KI weiterarbeiten kann.
- **Hauptaufgabe:** je Frage eine Option wählen, dann einmal „Antworten absenden“.
- **Je Entscheidung ein Block in fester Form:**
  - **Was:** die Frage, als Überschrift;
  - **Warum:** warum sie offen ist, ein bis zwei Sätze;
  - **Empfehlung:** hervorgehoben, mit Begründung;
  - **Auswahl:** die Optionen als große Wahlfelder, je mit ihrer Folge. Die empfohlene Option ist markiert.
    Dazu „Eigene Antwort“ mit Pflicht-Anmerkung.
- Bei mehreren Fragen sieht man sofort, wie viele es sind und welche schon beantwortet sind.
- **Zustände:**
  - keine offenen Entscheidungen;
  - Fehler am Block, zum Beispiel eigene Antwort ohne Anmerkung.

### Freigabe (Plan oder Fixplan)
- **Adresse und Vorlage:** `…/schritt/plan-freigabe/` und `…/schritt/f-freigabe/`,
  `aufgaben/handlung_freigabe.html`
- **Wer:** P, A
- **Zweck:** Entscheiden, ob ein Plan umgesetzt werden darf.
- **Hauptaufgabe:** „Freigeben“ (beim Fixplan mit Wahl des Wegs). Daneben „Zurückweisen“ mit Pflichtgrund.
- **Immer sichtbar, in fester Form:**
  - **Was** wird freigegeben: der Plan, mit eigenem Scrollbereich;
  - **Warum jetzt:** Runde, Rundengrenze;
  - **Empfehlung des Programms:** zum Beispiel „keine belegten Befunde offen“.
- **Bei Bedarf:** Befunde und beantwortete Fragen dieser Runde.
- **Zustände:** Vier-Augen-Hinweis statt der Freigabe, wenn ich den Plan selbst von Hand geschrieben habe.

### Befunde
- **Adresse und Vorlage:** `…/befunde/`, `aufgaben/befunde.html`
- **Wer:** alle mit Sicht; entscheiden ab E
- **Zweck:** Alle Befunde der Prüfungen einer Aufgabe sichten und offene Fälle entscheiden.
- **Hauptaufgabe:** offene Fälle entscheiden: beheben, gewollt, annehmen, jeweils mit Grund.
- **Immer sichtbar:**
  - Zahl der offenen Fälle;
  - Filter nach Runde, Quelle, Status und Schwere, als eine schmale Leiste;
  - je Befund eine Zeile mit Titel, Schwere, Status und Stelle.
- **Bei Bedarf:** je Befund aufklappbar Folge, Vorschlag, Beleg (fester Schrift) und Linsen.

### Deploy (Integration oder Live)
- **Adresse und Vorlage:** `…/schritt/deploy-integration/` und `…/schritt/deploy-live/`,
  `aufgaben/handlung_deploy.html`
- **Wer:** Integration ab E, Live ab P
- **Zweck:** Einen geprüften Stand auf eine Umgebung ausliefern.
- **Hauptaufgabe:** „Auslösen“.
  - Bei Live erst nach Eintippen des Projekt-Kurznamens.
  - Gesperrt, solange eine sperrende Vorprüfung scheitert.
  - Übersteuern mit Grund ist nur ab P möglich.
- **Immer sichtbar:**
  - Umgebung und Commit;
  - Vorprüfungen als Liste mit bestanden oder nicht bestanden und „sperrend“.
- **Bei Bedarf:** bisherige Protokolle dieser Umgebung, aufklappbar.
- Live soll sich deutlich von Integration unterscheiden, zum Beispiel durch eine Warnfarbe im Kopf der Seite.

## Verwaltung der Instanz (nur Instanz-Admin)

### Projekte
- **Adresse und Vorlage:** `/instanz/projekte/`, `projekte/instanz_projekte.html`
- **Zweck:** Alle Projekte der Instanz überblicken und neue anlegen.
- **Hauptaufgabe:** ein Projekt öffnen (zur Einrichtung). Danach kommt „Projekt anlegen“.
- **Immer sichtbar:** Tabelle mit Name, Kurzname, Repository und Zustand: eingerichtet, nicht eingerichtet
  oder inaktiv.
- **Bei Bedarf:** das Formular „Projekt anlegen“, aufklappbar oder als eigene Ansicht.

### Nutzer
- **Adresse und Vorlage:** `/instanz/nutzer/`, `konten/instanz_nutzer.html`
- **Zweck:** Nutzer aktivieren oder deaktivieren und Instanz-Admins bestimmen.
- **Hauptaufgabe:** einen Schalter umlegen.
- **Immer sichtbar:** Tabelle mit Anmeldename, Anzeigename und den Schaltern „aktiv“ und „Instanz-Admin“.
  Die Schalter wirken sofort, ohne ganze Seite neu zu laden.

### Modellprofile
- **Adresse und Vorlage:** `/instanz/modelle/`, `projekte/instanz_modelle.html` mit `_instanzprofil.html`
- **Zweck:** Festlegen, welches Sprachmodell für welche Art von Arbeit benutzt wird.
- **Hauptaufgabe:** ein Profil ändern und speichern.
- **Immer sichtbar:**
  - die vier Profile als Karten, je mit Verbindung und Modell;
  - der Hinweis „Ohne Verbindung antwortet die Schein-KI“.
- **Bei Bedarf:** die Einzelwerte je Profil; „Testanfrage senden“ (Spezifikation, noch nicht gebaut).

### Verbindungen
- **Adresse und Vorlage:** `/instanz/verbindungen/`, `projekte/instanz_verbindungen.html`
- **Zweck:** Alle Zugänge nach außen auf einen Blick: Forgejo, SSH-Rechner, Sprachmodelle.
- **Hauptaufgabe:** eine Verbindung öffnen. Danach kommt „Verbindung anlegen“ je Art.
- **Immer sichtbar:** Tabelle mit Name, Art, zuletzt geprüft, Ergebnis (bestanden oder gescheitert) und
  Sperre.
- **Zustände:** noch keine Verbindungen, mit Hinweis, womit man anfängt (Forgejo); gesperrt.

### ★ Verbindung (anlegen oder ändern)
- **Adresse und Vorlage:** `/instanz/verbindungen/<pk>/` und `/instanz/verbindungen/neu/<art>/`,
  `projekte/verbindung.html`
- **Zweck:** Einen Zugang einrichten und beweisen, dass er funktioniert.
- **Hauptaufgabe:** Angaben ausfüllen, speichern, „Verbindung testen“.
- **Immer sichtbar:**
  - Name und Art;
  - die Angaben je Art:
    - Forgejo: Adresse, Bot-Konto, zwei Schlüssel, optional Zertifikate;
    - SSH: Host, Port, Benutzer, Hostschlüssel, privater Schlüssel;
    - LLM: Adresse, Zeitlimit, gleichzeitige Anfragen, Schema-Modus, API-Schlüssel.
  - Geheimnisse zeigen nur „gesetzt“ oder „leer“ und lassen sich nur neu setzen.
- **Ergebnis der Prüfung:** gut sichtbar neben oder über dem Formular, je Prüfschritt bestanden oder
  gescheitert mit Meldung.
- **Bei Bedarf:**
  - seltene Angaben (Proxy, Anfragen je Sekunde, Stoß, Zeitlimit, Zertifikate), aufklappbar;
  - bei SSH „Hostschlüssel abrufen“ mit Fingerabdruck und „übernehmen“.
- **Zustände:**
  - neu: noch nicht testbar;
  - geprüft;
  - gescheitert;
  - gesperrt bis …, mit „Sperre aufheben“.

### Betrieb
- **Adresse und Vorlage:** `/instanz/betrieb/`, `uebersicht/betrieb.html`
- **Zweck:** Läuft die Anlage? Herzschlag, Rückstau, Fehler im Abgleich.
- **Hauptaufgabe:** auf einen Blick erkennen, ob etwas klemmt.
- **Immer sichtbar:** vier Kacheln mit Zustand:
  - Worker (Herzschlag);
  - Warteschlangen;
  - Outbox (offen und gescheitert);
  - Abgleich je Projekt.
- **Bei Bedarf:** die Tabellen dahinter; zuletzt gescheiterte Outbox-Zeilen mit Fehler.

## Fehlerseiten

- **403 „Kein Recht“** (`templates/403.html`): nennt, welches Recht fehlt.
- **404 „Nicht gefunden“** (`templates/404.html`): Die Seite gibt es nicht oder sie ist unsichtbar.
- **409 „Noch nicht bereit“** (`templates/409.html`): ein vorübergehender Zustand, bitte später erneut
  versuchen.
- Alle drei sind schlicht, mit einem Weg zurück zur Startseite.
