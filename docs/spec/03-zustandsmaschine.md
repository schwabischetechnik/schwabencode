# 03 Zustandsmaschine

> Umsetzung im Kern: `schwabencode_kern/kette.py` und `zustand.py`. Die Kette ist fest im Programm (E12). Dieses Dokument ist die Tabelle, nach der gebaut und getestet wird.

## 1. Begriffe

- **Aufgabe:** eine Arbeit in einem Projekt, ein Issue in Forgejo. Hat eine Kette (`haupt` oder `fehler`), einen Zustand und einen aktuellen Schritt.
- **Schritt:** eine Station der Kette, fest im Katalog (Abschnitt 3 und 4).
- **Schrittlauf (Lauf):** ein Versuch, einen Schritt auszuführen. Art `ki`, `mensch`, `programm` oder `uebersprungen`.
- **Annahme:** die Entscheidung, dass das Ergebnis eines Laufs gilt. Sie geschieht automatisch oder durch einen Menschen mit passender Rolle.
- **Runde:** Zähler für Schleifen. `plan_runde` zählt Review-Runden des Plans, `pruef_runde` zählt Rücksprünge aus der Prüfung in die Umsetzung (nur für die Rundengrenze).
- **Durchgang:** `Aufgabe.durchgang` steigt bei jedem Eintritt in `umsetzung` und bei jeder Rückkehr nach `pruefungen`, auch wenn `pruef_runde` nicht steigt. Läufe und Befunde der Schritte 8 bis 12 tragen den Durchgang in `runde`. „Aktuelle Runde“ heißt bei diesen Schritten immer: aktueller Durchgang. Läufe und Befunde früherer Durchgänge stehen damit nie im Weg.

## 2. Zustände

### Aufgabe

| Zustand | Bedeutung | Wechsel nach |
|---|---|---|
| `aktiv` | läuft durch die Kette | `pausiert`, `abgeschlossen`, `abgebrochen` |
| `pausiert` | angehalten, nichts läuft | `aktiv`, `abgebrochen` |
| `abgeschlossen` | Kette zu Ende, Issue geschlossen | — |
| `abgebrochen` | von der Leitung beendet, mit Grund | — |

### Schrittlauf

```
            ┌──────────► abgebrochen
 wartend ───┤
            └──► laeuft ──┬──► ergebnis ──┬──► angenommen
                          │               ├──► zurueckgewiesen
                          │               ├──► fehlgeschlagen
                          │               └──► abgebrochen
                          ├──► fehlgeschlagen
                          └──► abgebrochen
```

| Zustand | Bedeutung |
|---|---|
| `wartend` | in der Warteschlange |
| `laeuft` | Worker arbeitet daran |
| `ergebnis` | ein schemagültiges Ergebnis liegt vor und wartet auf Annahme |
| `angenommen` | Ergebnis gilt, die Kette geht weiter |
| `zurueckgewiesen` | Ergebnis gilt nicht, mit Grund |
| `fehlgeschlagen` | technischer Fehler oder Grenze erreicht (Zeit, Runden, Reparaturversuche) |
| `abgebrochen` | von einem Menschen oder durch Pause beendet |

Ein Lauf der Art `mensch` wird beim Absenden des Formulars direkt im Zustand `ergebnis` angelegt. Ein Lauf der Art `uebersprungen` wird direkt als `angenommen` angelegt und trägt den Grund.

Alle Endzustände sind endgültig. Ein neuer Versuch ist immer ein neuer Lauf.

## 3. Hauptkette

Spalten: **Ausführer** = erlaubte Arten. **Vorgabe** = Art, die beim Erreichen des Schritts von selbst startet (über die Schrittdefinition änderbar, 05). **Annahme** = wer das Ergebnis annimmt. Rollen: L = Leser, E = Entwickler, P = Projektleitung, A = Admin. „E+“ heißt Entwickler, Leitung oder Admin. „P+“ heißt Leitung oder Admin.

| Nr | Kennung | Titel | Ausführer | Vorgabe | Annahme |
|---|---|---|---|---|---|
| 0 | `chat` | Planungs-Chat | ki, mensch | ki | Mensch E+ |
| 1 | `triage` | Triage | ki, mensch | ki | Mensch E+ |
| 2 | `erkundung` | Erkundung | ki, mensch | ki | automatisch |
| 3 | `planentwurf` | Planentwurf | ki, mensch | ki | automatisch |
| 4 | `plan-review` | Kalter Plan-Review | ki, mensch | ki | automatisch |
| 5 | `entscheidungen` | Offene Entscheidungen | mensch | mensch | Mensch P+ (der Ausführende selbst) |
| 6 | `plankorrektur` | Plankorrektur | ki, mensch | ki | automatisch |
| 7 | `plan-freigabe` | Freigabe des Plans | mensch | mensch | Mensch P+ |
| 8 | `umsetzung` | Umsetzung | ki, mensch | ki | automatisch |
| 9 | `pruefungen` | Mechanische Prüfungen | programm | programm | automatisch |
| 10 | `audit` | Audit-Ebenen | ki, mensch | ki | automatisch |
| 11 | `diff-review` | Kalter Diff-Review | ki, mensch | ki | automatisch |
| 12 | `befunde` | Befunde zusammenführen und prüfen (das Programm stellt dabei KI-Anfragen über die Definition `befund-linse`) | programm, mensch | programm | automatisch, bei offenen Fällen Mensch E+ |
| 13 | `pull-request` | Pull Request und Merge | programm | programm | automatisch durch beobachteten Merge |
| 14 | `deploy-integration` | Deploy auf die Integration | programm | je Projekt | automatisch |
| 15 | `deploy-live` | Deploy auf Live | programm | nie von selbst | automatisch |
| 16 | `rueckblick` | Rückblick | ki, mensch | ki | automatisch |

„Automatisch“ heißt: Sobald ein Lauf den Zustand `ergebnis` erreicht, setzt das Programm ihn auf `angenommen` und wendet die Wirkung aus Abschnitt 5 an. Bei Läufen der Art `ki` und `programm` geschieht das in der Transaktion, die das Ergebnis speichert. Bei einem Handergebnis reiht `web` den Job `nachbearbeiten(lauf)` ein, der im Worker zuerst die Programmteile des Schritts ausführt (Programmregeln mit Dateizugriff, Belegprüfung, Abholen und Prüfen eines gemeldeten Commits) und dann annimmt. Scheitert ein Programmteil, wird der Lauf `fehlgeschlagen` mit der Begründung.

### Unterläufe

Vier Schritte bestehen aus mehreren Läufen. Die Schrittkennung im Lauf (`Schrittlauf.schritt`) trägt dann einen Zusatz nach einem Doppelpunkt. `Aufgabe.schritt` trägt immer die Kennung ohne Zusatz.

| Schritt | Unterläufe | Reihenfolge |
|---|---|---|
| `chat` | je Nachricht des Nutzers ein Lauf `chat:nachricht` (automatisch angenommen, ohne Wirkung auf die Kette und ohne Forgejo-Kommentar). Der Entwurf des Issues ist ein Lauf `chat:entwurf`. **Nur dessen Annahme durch E+ gilt als Annahme des Schritts `chat`.** | nach Bedarf |
| `umsetzung` | je Planschritt ein Lauf: `umsetzung:1`, `umsetzung:2` … Nacharbeit aus Prüfungen und Befunden: `umsetzung:n1`, `umsetzung:n2` … Handarbeit: ein Lauf `umsetzung:hand` deckt alle noch offenen Planschritte der Runde ab (05 Abschnitt 10.8). | nacheinander |
| `audit` | je Ebene ein Lauf: `audit:db`, `audit:logik`, `audit:effizienz`, `audit:redundanz`, `audit:security`, `audit:slop` | alle zugleich in die Warteschlange |
| `diff-review` | `diff-review:1`, bei Klasse `gross` oder berührter Sperrliste zusätzlich `diff-review:2` (Abschnitt 7) | zugleich in die Warteschlange |

Die Schritte `umsetzung`, `audit` und `diff-review` gelten als erledigt, wenn alle ihre Unterläufe der aktuellen Runde `angenommen` sind. Nacharbeit-Planschritte (`n1`, `n2` …) entstehen so: je belegtem Befund oder gescheiterter sperrender Prüfung ein Planschritt mit `art = aenderung`, `ziel` = Titel des Befunds beziehungsweise „Prüfung <name> bestehen“, `dateien` = die Datei des Befunds, `aenderung` = Vorschlag des Befunds beziehungsweise die Ausgabe der Prüfung, `beweis` = der Befehl `test` ohne Argumente mit `erwartet = gruen`. Sie werden an `Aufgabe.plan.schritte` nicht angehängt, sondern stehen in `Aufgabe.nacharbeit` (bei jedem Eintritt in `umsetzung` neu gesetzt). Bei einer gescheiterten Prüfung, die ein Projektbefehl ist, ist `beweis` dieser Befehl statt `test`.

**Status `behoben`:** Ein Befund, der in Durchgang n `belegt` war, wird `behoben`, sobald der Schritt `befunde` in einem späteren Durchgang endet, ohne dass derselbe Fingerabdruck dort wieder `belegt` ist.

## 4. Fehlerkette

Eine Aufgabe der Kette `fehler` entsteht über das Formular „Fehler melden“ (09). Sie durchläuft F1 bis F5 und geht dann in Schritt 8 der Hauptkette weiter. Die Schritte 0 bis 7 entfallen für sie.

| Nr | Kennung | Titel | Ausführer | Vorgabe | Annahme |
|---|---|---|---|---|---|
| F1 | `f-sammeln` | Sammeln | ki, mensch | ki | automatisch |
| F2 | `f-ursache` | Ursache | ki, mensch | ki | Mensch E+ |
| F3 | `f-wege` | Zwei Wege | ki, mensch | ki | automatisch |
| F4 | `f-validieren` | Validieren | ki, mensch | ki | automatisch |
| F5 | `f-freigabe` | Wegwahl und Freigabe des Fixplans | mensch | mensch | Mensch P+ |

## 5. Wirkungen: was nach einer Annahme geschieht

Die Übergangsfunktion `kette.wirkung(aufgabe, lauf) -> Wirkung` ist rein. Sie liefert den nächsten Schritt, geänderte Felder der Aufgabe, neu anzulegende Läufe, Outbox-Einträge und Benachrichtigungen. Die Dienstfunktion in `aufgaben/dienste.py` wendet sie in einer Transaktion an.

### Hauptkette

| Nach Annahme von | Bedingung | Wirkung |
|---|---|---|
| `chat` | — | Issue anlegen (Outbox), danach ein Sammelkommentar mit dem Chatverlauf (Outbox), weiter zu `triage` |
| `triage` | — | `klasse` und `sperrliste` aus der Ausgabe setzen, weiter zu `erkundung` |
| `erkundung` | — | weiter zu `planentwurf` |
| `planentwurf` | — | `plan_entwurf` = Ausgabe, `plan_runde` = 1, wenn sie 0 war (sonst unverändert), weiter zu `plan-review` |
| `plan-review` | — | Befunde speichern, Belegprüfung ausführen (05 Abschnitt 7), weiter zu `entscheidungen` |
| `entscheidungen` | belegte Befunde dieser Runde > 0 **oder** beantwortete Entscheidungen > 0 | weiter zu `plankorrektur` |
| `entscheidungen` | sonst | weiter zu `plan-freigabe` |
| `plankorrektur` | `plan_runde` < `plan_grenze` | `plan_entwurf` = Ausgabe, `plan_runde` + 1, weiter zu `plan-review` |
| `plankorrektur` | `plan_runde` = `plan_grenze` | `plan_entwurf` = Ausgabe, weiter zu `plan-freigabe`. Die Freigabeseite zeigt den Hinweis „Rundengrenze erreicht“ und alle noch belegten Befunde. |
| `plan-freigabe` | `issue_nr` ist gesetzt (sonst ist die Freigabe gesperrt, die Seite zeigt „wartet auf Forgejo“) | `plan` = `plan_entwurf`, Issue-Beschreibung aktualisieren (Outbox), `zweig` setzen, `pruef_runde` = 0, `durchgang` + 1, weiter zu `umsetzung`, Lauf `umsetzung:1` nach der Regel für Vorgabe-Läufe (Abschnitt 8). Die Freigabe reiht in derselben Transaktion den Job `zweig_vorbereiten` ein: Spiegel aktualisieren, `basis_commit` = Kopf des Hauptzweigs (ein schon gesetzter `basis_commit` bleibt unverändert), Zweig im Spiegel auf `basis_commit` anlegen und nach Forgejo hochladen. Jeder Lauf `umsetzung` setzt einen gesetzten `basis_commit` voraus und führt den Job sonst zuerst selbst aus. Das Handformular der Umsetzung zeigt Zweig und `basis_commit` und bis dahin „Zweig wird vorbereitet“. |
| `umsetzung:k` | weitere Planschritte offen | nächsten Unterlauf anlegen |
| `umsetzung:k` | letzter Planschritt | `kopf_commit` setzen, weiter zu `pruefungen` |
| `pruefungen` | alle sperrenden Prüfungen bestanden | `sperrliste` um Funde ergänzen, `klasse` wenn nötig anheben (Abschnitt 7), weiter zu `audit` |
| `audit` (alle Ebenen) | — | Befunde speichern, weiter zu `diff-review` |
| `diff-review` (alle Arme) | — | Befunde speichern, weiter zu `befunde` |
| `befunde` | mindestens ein Befund `belegt` und `pruef_runde` < 3 | `pruef_runde` + 1, `durchgang` + 1, weiter zu `umsetzung`, je belegtem Befund ein Nacharbeit-Planschritt, Lauf `umsetzung:n1` nach der Regel für Vorgabe-Läufe (Abschnitt 8) |
| `befunde` | mindestens ein Befund `belegt` und `pruef_runde` = 3 | Aufgabe bleibt in `befunde`, Benachrichtigung `entscheidung_offen` an E+ (Abschnitt 6, Fall „Rundengrenze“) |
| `befunde` | kein Befund `belegt`, aber offene Fälle (Abschnitt 6) | Aufgabe bleibt in `befunde`, Benachrichtigung `entscheidung_offen` an E+ |
| `befunde` | keine belegten und keine offenen Fälle | weiter zu `pull-request` |
| `pull-request` | Merge beobachtet | `merge_commit` setzen, weiter zu `deploy-integration` |
| `deploy-integration` | — | `Umgebung.stand_commit` setzen, weiter zu `deploy-live`, Benachrichtigung `live_bereit` an P+ |
| `deploy-live` | — | `Umgebung.stand_commit` setzen, weiter zu `rueckblick` |
| `rueckblick` | — | Aufgabe `abgeschlossen`, Issue schließen (Outbox) |

### Fehlerkette

| Nach Annahme von | Bedingung | Wirkung |
|---|---|---|
| `f-sammeln` | — | weiter zu `f-ursache` |
| `f-ursache` | `absicht` ist `defekt` oder `gewollt_aber_unsichtbar` | weiter zu `f-wege` |
| `f-ursache` | `absicht` ist `gewollt` | Aufgabe `abgeschlossen` mit Hinweis „kein Fehler: gewollt“, Issue schließen |
| `f-wege` | — | weiter zu `f-validieren` |
| `f-validieren` | — | weiter zu `f-freigabe` |
| `f-freigabe` | `issue_nr` ist gesetzt | `plan` = Fixplan des gewählten Wegs, Issue-Beschreibung aktualisieren, `klasse` = `normal`, `zweig` setzen, `pruef_runde` = 0, `durchgang` + 1, weiter zu `umsetzung`, Lauf `umsetzung:1` nach der Regel für Vorgabe-Läufe (Abschnitt 8) (`basis_commit` wie bei `plan-freigabe`) |

### Zurückweisung

| Zurückgewiesen wird | Durch | Wirkung |
|---|---|---|
| `chat` | Mensch E+ | Chat geht weiter, kein Schrittwechsel |
| `triage` | Mensch E+ | Formular zur Handausführung öffnet sich mit der KI-Ausgabe als Vorbelegung |
| `plan-freigabe` | Mensch P+, Grund Pflicht | `plan_grenze` = `plan_runde` + 2 (`plan_runde` bleibt, so tragen neue Befunde nie die Runde alter), weiter zu `plankorrektur`. Die Plankorrektur nach einer Zurückweisung bekommt keine Befunde, nur den Grund: Die Quelle `befunde_belegt` ist dann leer, und die Programmregel verlangt nur `zurueckweisung` als `anlass` (05 Abschnitt 10.6). Der Grund geht als Quelle `zurueckweisung` ins Eingabepaket. |
| `pruefungen` | Programm, wenn eine sperrende Prüfung scheitert und `pruef_runde` < 3 | `pruef_runde` + 1, `durchgang` + 1, weiter zu `umsetzung`, ein Nacharbeit-Planschritt je gescheiterter Prüfung |
| `pruefungen` | Programm, `pruef_runde` = 3 | Aufgabe bleibt in `pruefungen`, Benachrichtigung `entscheidung_offen` an E+ (Abschnitt 6, Fall „Rundengrenze“) |
| `pull-request` | Programm, wenn der PR ohne Merge geschlossen wurde | Aufgabe `pausiert`, Benachrichtigung `entscheidung_offen` an P+. Die Leitung wählt `fortsetzen_in` (zurück in die Umsetzung) oder `abbrechen`. |
| `f-ursache` | Mensch E+, Grund Pflicht | neuer Lauf `f-ursache`, der Grund geht ins Eingabepaket |
| `f-freigabe` | Mensch P+, Grund Pflicht | weiter zu `f-wege`, der Grund geht ins Eingabepaket |

Ein automatisch angenommener Schritt kann nicht zurückgewiesen werden. Es gibt bewusst kein Ereignis, das einen schon verlassenen Schritt wiederholt: Jeder solche Rücksprung müsste Zähler, Befunde und Unterläufe mitführen und wäre eine zweite, selten geübte Kette. Wer mit einem automatisch angenommenen Ergebnis nicht einverstanden ist, greift an der nächsten Station ein, die ein Mensch entscheidet: Plan-Freigabe mit Grund zurückweisen, Befunde entscheiden, den Pull Request nicht mergen oder schließen (dann `fortsetzen_in`), oder die Aufgabe abbrechen. Solange der Schritt noch aktuell ist, gilt `neu_starten`.

### Sonderfall Pull Request

- Beim Erreichen von `pull-request` legt das Programm einen Lauf an, der den Zweig hochlädt und den PR anlegt. Der Lauf bleibt im Zustand `ergebnis`, bis der Abgleich (04) einen Merge oder eine Schließung beobachtet.
- Hat der PR beim Abgleich einen anderen Kopf-Commit als `kopf_commit` (jemand hat von Hand nachgeschoben) und steht die Aufgabe im Schritt `pull-request`, dann gilt: Der Abgleich holt den neuen Stand mit `zweig_abholen` in den Spiegel (07 Abschnitt 2), `kopf_commit` wird auf den neuen Wert gesetzt, der Lauf `pull-request` wird `abgebrochen`, `durchgang` steigt, die Aufgabe geht zurück zu `pruefungen`. Der PR bleibt offen. Nach erneut bestandenen Schritten 9 bis 12 wird kein zweiter PR angelegt, der vorhandene wird weiterverwendet.
- Wird der PR gemergt, obwohl die Aufgabe nicht in `pull-request` steht (Merge an der Anwendung vorbei), setzt der Abgleich `merge_commit`, pausiert die Aufgabe und benachrichtigt P+ mit dem Text „Merge ohne abgeschlossene Prüfung“. Die Leitung kann die Aufgabe mit Grund in `deploy-integration` fortsetzen oder abbrechen.

## 6. Menschliche Entscheidungen innerhalb von Schritten

| Fall | Wer | Auswahl | Wirkung |
|---|---|---|---|
| Befund `unentschieden`, oder `vermutet` mit Schwere `kritisch` (Schritt `befunde`) | E+ | je Befund: „beheben“, „gewollt“ (Grund), „annehmen“ (Grund) | „beheben“ setzt `belegt`. „gewollt“ und „annehmen“ setzen den jeweiligen Status. Sind alle Fälle entschieden, läuft die Wirkung für `befunde` erneut. |
| Rundengrenze in `pruefungen` oder `befunde` | E+ | „noch eine Runde mit KI“, „Nacharbeit von Hand“, P+ zusätzlich: „Aufgabe abbrechen“ | Ereignis `rundengrenze_entscheiden`. Beide führen zurück zu `umsetzung` (`durchgang` + 1), ohne `pruef_runde` zu erhöhen. „Noch eine Runde mit KI“ legt den Lauf `umsetzung:n1` an. „Nacharbeit von Hand“ legt keinen Lauf an, sondern die Benachrichtigung `handarbeit_offen`. Der Lauf `umsetzung:hand` entsteht wie jeder Handlauf erst beim Absenden. |
| Lauf `fehlgeschlagen` (jeder Schritt außer `deploy-integration` und `deploy-live`) | E+ | „erneut“, „von Hand“, „anderes Modellprofil“ | neuer Lauf |
| Deploy `fehlgeschlagen` | E+ (Integration), P+ (Live) | „erneut“ (das ist ein neues `deploy_ausloesen`), „Folgeaufgabe anlegen“ | „Folgeaufgabe“ legt eine Aufgabe der Kette `fehler` an, vorbelegt mit dem Deployprotokoll. Die ursprüngliche Aufgabe bleibt im Deploy-Schritt stehen. |

Jede Auswahl wird als Kommentar in Forgejo festgehalten (04), mit Namen und Grund.

## 7. Klasse und Pflichtschritte

Die Klasse stammt aus der Triage und wird nie gesenkt. Schritt `pruefungen` hebt sie an, wenn der Diff die Sperrliste berührt: dann mindestens `gross`.

| Schritt | `trivial` | `normal` | `gross` oder Sperrliste berührt |
|---|---|---|---|
| `erkundung` | Programm überspringt | Pflicht | Pflicht |
| `plan-review` | Programm überspringt | Pflicht | Pflicht |
| `entscheidungen` | Pflicht, wenn offene Entscheidungen | ebenso | ebenso |
| `plan-freigabe` | Pflicht | Pflicht | Pflicht |
| `audit`-Ebenen | `logik`, `slop` | alle sechs; `db` nur, wenn der Diff Datenbankbezug hat (08 Abschnitt 9) | alle sechs |
| `diff-review` | Programm überspringt, außer der Diff hat mehr als 300 geänderte Zeilen | ein Arm | zwei Arme |

Wenn die Entscheidung in Schritt 5 nichts zu fragen hat (die Ausgabe von `planentwurf` oder `plankorrektur` enthält keine offenen Entscheidungen), legt das Programm einen Lauf der Art `uebersprungen` mit dem Grund „keine offenen Entscheidungen“ an.

Wenn ein Projekt keine Umgebung `int` hat, überspringt das Programm `deploy-integration` mit dem Grund „keine Integrationsumgebung“. Ebenso `deploy-live` ohne Umgebung `live`.

### Überspringen von Hand

| Schritt | Wer darf überspringen (immer mit Grund) |
|---|---|
| `chat` | E+ (Aufgabe aus bestehendem Issue oder direkt aus einem Formular) |
| `erkundung`, `rueckblick` | E+ |
| `plan-review`, einzelne `audit`-Ebene, `diff-review` | P+. **Niemand**, wenn die Sperrliste berührt ist. |
| `deploy-integration`, `deploy-live` | P+ |
| `triage`, `planentwurf`, `entscheidungen`, `plankorrektur`, `plan-freigabe`, `umsetzung`, `pruefungen`, `befunde`, `pull-request`, alle F-Schritte | niemand |

## 8. Ereignisse von außen

Die Dienstschicht (`schwabencode_kern/dienst.py`, 01 Abschnitt 3) kennt genau diese Ereignisse. Jedes prüft zuerst das Recht (09) und den Zustand, sonst wird es abgelehnt.

| Ereignis | Wer | Vorbedingung | Wirkung |
|---|---|---|---|
| `aufgabe_anlegen` | E+ | Projekt eingerichtet | Aufgabe `aktiv`, Schritt `chat` (Hauptkette) |
| `aufgabe_aus_issue` | E+ | Issue existiert, noch keine Aufgabe dazu | Aufgabe mit `issue_nr`, `chat` übersprungen, Schritt `triage` |
| `fehler_melden` | E+ | — | Aufgabe Kette `fehler`, Issue anlegen, Schritt `f-sammeln` |
| `chat_nachricht` | E+ | Aufgabe `aktiv` im Schritt `chat`, Parameter `text` | `Chatnachricht` des Nutzers anlegen, Lauf `chat:nachricht` anlegen |
| `chat_entwurf` | E+ | Aufgabe `aktiv` im Schritt `chat`, mindestens eine Nachricht | Lauf `chat:entwurf` anlegen |
| `lauf_starten` | E+ | Schritt ist aktuell und weder `chat` noch `deploy-integration` noch `deploy-live`, kein Lauf dieses Schritts `wartend` oder `laeuft` | neuer Lauf mit gewählter Art und gewähltem Modellprofil |
| `neu_starten` | E+ | Schritt ist aktuell, mit denselben Ausschlüssen wie `lauf_starten` (für die Deploy-Schritte gibt es nur `deploy_ausloesen`). Bei Schritten mit Unterläufen betrifft es den gewählten Unterlauf. | laufenden oder wartenden Lauf abbrechen, neuen anlegen |
| `rundengrenze_entscheiden` | Abschnitt 6 | Abschnitt 6 | Abschnitt 6 |
| `fortsetzen_in` | P+ | Aufgabe `pausiert` nach „Merge ohne abgeschlossene Prüfung“ oder nach geschlossenem PR, Grund Pflicht | nach Merge: Aufgabe `aktiv` im Schritt `deploy-integration`. Nach geschlossenem PR: Aufgabe `aktiv` im Schritt `umsetzung` (`durchgang` + 1, `pr_nr` geleert), ohne Lauf, mit der Benachrichtigung `handarbeit_offen`. |
| `folgeaufgabe_anlegen` | Abschnitt 6 | Deploy-Lauf `fehlgeschlagen` | Abschnitt 6 |
| `handergebnis` | E+ (bei `entscheidungen`, `plan-freigabe`, `f-freigabe`: P+) | Schritt ist aktuell, Art `mensch` erlaubt | Lauf Art `mensch` im Zustand `ergebnis`, danach Annahme nach Tabelle |
| `annehmen`, `zurueckweisen` | nach Spalte Annahme | Lauf im Zustand `ergebnis` | Abschnitt 5 |
| `ueberspringen` | Abschnitt 7 | Schritt ist aktuell | Lauf Art `uebersprungen`, Wirkung wie Annahme mit leerer Ausgabe |
| `deploy_ausloesen` | Integration: E+. Live: P+ | Schritt ist aktuell, Vorprüfungen bestanden (10). Parameter `uebersteuern_grund` (nur P+) für Vorprüfung V10. | Lauf Art `programm` |
| `pausieren` | E+ | Aufgabe `aktiv` | laufende und wartende Läufe `abgebrochen`, Aufgabe `pausiert` |
| `fortsetzen` | E+ | Aufgabe `pausiert` und `pause_grund` weder `pr_geschlossen` noch `merge_ohne_pruefung` (dafür gibt es nur `fortsetzen_in`) | Aufgabe `aktiv`, Vorgabe-Lauf des aktuellen Schritts neu anlegen |
| `abbrechen` | P+ | Aufgabe `aktiv` oder `pausiert`, Grund Pflicht | Aufgabe `abgebrochen`, Issue schließen |
| `befund_entscheiden` | E+ | Abschnitt 6 | Abschnitt 6 |

Ereignisse des Programms: `lauf_begonnen`, `lauf_ergebnis`, `lauf_fehlgeschlagen`, `zweig_vorbereitet` (setzt `basis_commit`, Abschnitt 5), `pr_gemergt`, `pr_geschlossen`, `pr_kopf_geaendert`, `issue_geschlossen` (wirkt wie `pausieren`), `issue_geoeffnet` (keine Wirkung, nur Notiz).

### Vorgabe-Läufe

Erreicht eine Aufgabe einen Schritt, legt das Programm den Lauf mit der Vorgabe-Art an und stellt ihn in die Warteschlange. Ausnahmen:

- Vorgabe `mensch`: kein Lauf, stattdessen eine Benachrichtigung `handarbeit_offen` (bei `plan-freigabe` und `f-freigabe`: `freigabe_offen`, bei `entscheidungen`: `entscheidung_offen`) an alle Nutzer mit der nötigen Rolle.
- `deploy-integration`: Lauf nur, wenn `Projekt.integration_automatisch` wahr ist. Sonst Benachrichtigung `deploy_bereit` an E+.
- `deploy-live`: nie von selbst.
- `chat`: kein Lauf beim Erreichen. Jede Nachricht des Nutzers erzeugt einen Lauf.

## 9. Absturzsicherheit

- Jeder Zustandswechsel ist eine Datenbanktransaktion, die die Aufgabe mit `select_for_update()` sperrt und `version` erhöht.
- Wirkungen nach außen (Forgejo) entstehen nur als Outbox-Zeilen in derselben Transaktion. Der Versand ist ein eigener Job (04).
- Ein Job, der einen Lauf ausführt, ist idempotent: Er prüft zu Beginn, ob der Lauf noch `wartend` ist, und setzt ihn auf `laeuft`. Findet er ihn in einem anderen Zustand, endet er ohne Wirkung.
- **Wiederanlauf:** Beim Start des Workers und danach alle 5 Minuten sucht ein Job Läufe im Zustand `laeuft`, deren `begonnen_am` älter ist als das Zeitlimit der Schrittdefinition plus 120 Sekunden. Solche Läufe werden `fehlgeschlagen` mit dem Fehlertext „Worker-Abbruch“. Hat die Schrittdefinition noch Wiederholungen übrig, wird sofort ein neuer Lauf angelegt.
- Ein Arbeitsplatz (07) wird beim Wiederanlauf verworfen und neu aufgebaut. Der Stand der Umsetzung ist der letzte Commit auf dem Arbeitszweig im Spiegel des Workers.

## 10. Unveränderliche Regeln (als Eigenschaftstests)

`tests/kern/test_kette_eigenschaften.py` erzeugt mit Hypothesis zufällige Folgen aller Ereignisse aus Abschnitt 8 mit zufälligen Rollen und Ausgaben und prüft nach jedem Schritt:

| Nr | Regel |
|---|---|
| R1 | Eine Aufgabe erreicht `umsetzung` nur, wenn ein Lauf `plan-freigabe` oder `f-freigabe` von einem Menschen mit Rolle Leitung oder Admin `angenommen` wurde. |
| R2 | Ein Lauf `deploy-live` der Art `programm` existiert nur mit `ausgeloest_von` in Rolle Leitung oder Admin. Er entsteht nie ohne Ereignis `deploy_ausloesen`. |
| R3 | Ein Lauf `pull-request` existiert nur, wenn ein Lauf `pruefungen` angenommen ist, dessen Ausgabefeld `commit` gleich `kopf_commit` ist. |
| R4 | Ein Deploy-Lauf trägt als Commit immer `merge_commit`. |
| R5 | `klasse` sinkt nie. |
| R6 | Ist die Sperrliste nicht leer, erreicht die Aufgabe `befunde` nur mit zwei angenommenen Läufen `diff-review:1` und `diff-review:2` des aktuellen Durchgangs, und keiner davon hat die Art `uebersprungen`. |
| R7 | Jede Annahme, Zurückweisung und jedes Überspringen erzeugt genau einen Outbox-Eintrag `kommentar_anlegen` oder, wenn es für den Lauf schon eine Outbox-Zeile `kommentar_anlegen` gibt (gleich ob schon gesendet), `kommentar_aendern`, mit eindeutigem Idempotenzschlüssel. Ausgenommen sind Läufe `chat:nachricht`. |
| R8 | Aus jedem Zustand einer aktiven Aufgabe ist mindestens ein Ereignis für mindestens eine Rolle zulässig. Für `abgeschlossen` und `abgebrochen` ist keines zulässig. |
| R9 | Ein Ereignis ohne passende Rolle ändert nichts. |
| R10 | `plan_runde` übersteigt nie `plan_grenze`, `pruef_runde` übersteigt nie 3. `plan_runde` sinkt nie. |
| R11 | Kein Lauf der Art `ki` trägt in `eingabe` eine Quelle, die die Blind-Regel seiner Schrittdefinition ausschließt. |
| R12 | Ein Schritt aus der Zeile „niemand“ in Abschnitt 7 hat nie einen von Hand ausgelösten Lauf der Art `uebersprungen`. |

Dazu Beispieltests für jede Zeile der Tabellen in Abschnitt 5 und 6.
