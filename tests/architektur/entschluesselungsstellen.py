"""Die Entschlüsselungsstellen im Web-Code als Daten (fix2c Plan v2 §5, A1562, A1587, A1632).

Je Eintrag: (Modul, Stelle, Art, Beleg). Modul ist der Punktpfad unter `src/schwabencode_web`,
Stelle die umschließende `def`/`class`-Kette oder `<modul>`. Art `Worker`: nur ein Task erreicht die
Stelle, Beleg ist `Datei:Zeile` dieses Tasks. Art `vorbestehend`: Beleg sind Kennungen der
Aufgabenliste. Art `Ausnahme 01:180`: das Token des angemeldeten Nutzers (Spec 01 Z.180).
"""

type Stelle = tuple[str, str, str, str]

STELLEN: list[Stelle] = [
    ("aufgaben.handumsetzung", "<modul>", "vorbestehend", "T-023"),
    ("aufgaben.handumsetzung", "einreichen", "vorbestehend", "T-023"),
    ("aufgaben.zweig", "vorbereiten", "Worker", "aufgaben/tasks.py:28"),
    ("forgejo.dienste", "forgejo_fuer", "vorbestehend", "T-023, T-024, T-029"),
    ("forgejo.dienste", "_geheimwerte", "vorbestehend", "T-023, T-024, T-029"),
    ("forgejo.dienste", "_fabrik", "Worker", "forgejo/tasks.py:33"),
    ("forgejo.dienste", "outbox_senden_einmal", "Worker", "forgejo/tasks.py:33"),
    ("forgejo.dienste", "abgleich", "Worker", "forgejo/tasks.py:38"),
    ("forgejo.dienste", "vollabgleich", "Worker", "forgejo/tasks.py:58"),
    ("konten.anmeldung", "nutzer_token", "Ausnahme 01:180", "Nutzer.oauth_token"),
    # B5: der SSH-Schlüssel des Sandbox-Rechners, nur über `dienst_fuer(mit_arbeitsplatz=True)`
    # der Läufe im Worker (A1682).
    ("laeufe.arbeitsplatz", "sandbox_fabrik.oeffnen", "Worker", "laeufe/tasks.py:51"),
    ("laeufe.bruecke", "_profil", "Worker", "laeufe/tasks.py:51"),
    # B7: der SSH-Schlüssel der Umgebung für `deploy.sh`, nur im Job `laeufe.deploy_lauf`.
    ("laeufe.auslieferung", "deploy_lauf", "Worker", "laeufe/tasks.py:103"),
    ("laeufe.umsetzung", "spiegel_bereit", "Worker", "laeufe/tasks.py:51"),  # auch :89
    ("laeufe.spiegel", "spiegel_oeffnen", "Worker", "laeufe/tasks.py:51"),
    ("projekte.einrichtung", "git_zugang", "vorbestehend", "T-023"),
    ("projekte.einrichtung", "_schritte_5_und_6", "Worker", "projekte/tasks.py:18"),
    ("projekte.verbindungen", "_forgejo_client", "vorbestehend", "T-024"),
    ("projekte.verbindungen", "_gesetzt", "vorbestehend", "T-024"),
    ("projekte.verbindungen", "geheimnisse_lesen", "vorbestehend", "T-024"),
    ("projekte.verbindungen", "projektgeheimnisse", "Worker", "laeufe/tasks.py:51"),
    ("projekte.verbindungen", "ssh_verbindung", "vorbestehend", "T-024"),
    ("projekte.verbindungen", "verbindung_aendern", "vorbestehend", "T-024"),
    ("uebersicht.neue_aufgabe", "_issue_von_forgejo", "vorbestehend", "T-029"),
]
