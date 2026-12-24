"""Gemeinsame Hilfen der Ende-zu-Ende-Tests (12 §3) und das Gerüst der Abläufe (12 §4).

Kein `tests/e2e/conftest.py`: jede Datei unter tests/e2e trägt die Marke `e2e`
(tests/architektur/test_tabellen_b0.py, 12 §1), die Hilfen liegen deshalb hier. Fixtures werden
in den Testdateien importiert (`from tests.hilfen.e2e import werte  # noqa: F401`);
`ssh_zaehlung` (Modulumfang) und `jobs_aufraeumen` (je Test) wirken schon durch den Import
(autouse).

Gerüst nach plan-w5c-2 §3.1 mit §9 (Befunde 11 und 14):
- `tls_weiterleitung`: Forgejo über eine TLS-Weiterleitung mit Test-CA. Die Verbindungen der
  Abläufe bekommen `basis_url = w.adresse` (https) und `ca_pem` (git und HTTP, A694). Die Adresse
  ist nicht die der Anmeldung, die Sichtbarkeit gilt also nur über Rollen (E27, A745).
- `als`: angemeldeter Django-Client mit der echten `forgejo_id` aus den Testwerten (A643).
- `projekt_e2e`: Verbindungen, Projekt und Rollen über die Seiten, dann „Projekt einrichten“;
  die Bausteine `verbindungen_anlegen`, `verbindung_testen`, `projekt_anlegen`, `einrichten`
  nutzt S01 einzeln, `oauth_anmelden` ist die echte Anmeldung von S01.
- `aufgabe_bis`: Aufgabe aus eigenem Issue bis in einen Schritt, über Schein-KI und
  Annahme-Seite oder das Handformular (S06a, später S07/S09).
- `jobs_abarbeiten`: Jobs im Testprozess. Nur `projekte.einrichten`,
  `aufgaben.zweig_vorbereiten` und `laeufe.ki_platz` (Schein-KI, `SC_SCHEIN_KI=1`) laufen;
  Senden, Abgleich und `laeufe.ki_nachschub` werden gezählt und abgebrochen. Gesendet und
  abgeglichen wird nur über `outbox_leeren`/`abgleich_einmal` mit der `ScheinUhr` (eine Uhr,
  Befund 11).
- `forgejo_als`, `bis`: Handeingriffe in Forgejo und begrenztes Nachfragen (A742).
- `ssh_zaehlung`: laufende ssh-Prozesse am Anfang und Ende jeder Datei (Befund 14).
"""

import html
import importlib
import json
import os
import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import httpx
import pytest
from django.apps import apps as django_apps
from django.test import Client
from django.urls import resolve
from django.utils import timezone
from procrastinate.contrib.django import app
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern.zustand import SCHRITT_NACH_KENNUNG, Annahme, grundkennung
from schwabencode_web.aufgaben import schrittformulare
from schwabencode_web.aufgaben import tasks as aufgaben_tasks
from schwabencode_web.aufgaben.models import Aufgabe, AufgabeZustand, Schrittlauf
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo.dienste import (
    ABGLEICH_UEBERLAPPUNG,
    Versandbericht,
    abgleich,
    outbox_senden_einmal,
)
from schwabencode_web.forgejo.models import Abgleichstand, Outbox, OutboxZustand
from schwabencode_web.konten import anmeldung
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.laeufe import tasks as laeufe_tasks
from schwabencode_web.projekte import tasks as projekte_tasks
from schwabencode_web.projekte.models import Einrichtungslauf, Projekt, RolleName
from tests.hilfen.weiterleitung import Weiterleitung
from tests.hilfen.zertifikate import ca_anlegen, server_kontext

SCHEIN = Path(__file__).resolve().parent / "schein"
SSHZIEL = os.environ.get("SC_TEST_SSHZIEL", "sshziel")
SSHSCHLUESSEL = Path(os.environ.get("SC_TEST_SSHSCHLUESSEL", "/schluessel/test"))
ORGANISATION = "werkstatt"
INSTANZ_ADMIN = "anna"  # wie nach ihrer ersten Anmeldung in S01 (J14)
MITGLIEDER = {"anna": RolleName.LEITUNG, "bert": RolleName.ENTWICKLER, "lea": RolleName.LESER}
# Ausgeführt im Testprozess (Muster tests/web/test_einrichten.py `_job`).
# `laeufe.ki_platz` führt einen wartenden KI-Lauf mit der Schein-KI aus (compose.test.yml setzt
# `SC_SCHEIN_KI=1`): So durchlaufen e2e-Aufgaben die KI-Schritte, die B3 beim Eintritt anlegt.
AUSFUEHREN: dict[str, Callable[..., None]] = {
    "projekte.einrichten": projekte_tasks.einrichten,
    "aufgaben.zweig_vorbereiten": aufgaben_tasks.zweig_vorbereiten,
    "laeufe.ki_platz": laeufe_tasks.ki_platz,
    "laeufe.programm_lauf": laeufe_tasks.programm_lauf,  # Schritt 9 `pruefungen` (B5)
    "laeufe.deploy_lauf": laeufe_tasks.deploy_lauf,  # Schritte 14 und 15 (B7)
}
# Gezählt und abgebrochen: Sie liefen mit der SystemUhr (Befund 11); der Nachschub ist der
# periodische Ersatz für verlorene `ki_platz` und wird im Testprozess nicht gebraucht.
ABBRECHEN = frozenset(
    {
        "forgejo.outbox_senden",
        "forgejo.abgleich",
        "forgejo.abgleich_planen",
        "laeufe.ki_nachschub",
        "laeufe.programm_nachschub",
        "laeufe.wiederanlauf",  # S10 ruft ihn selbst auf
        "laeufe.container_aufraeumen",
    }
)


def werte_der_testumgebung() -> dict[str, Any]:
    """Die Werte aus werkzeuge/forgejo_einrichten.py. Fehlen sie, ist das ein Fehler und kein
    Skip (12 §5): Die Testumgebung ist dann nicht eingerichtet."""
    datei = Path(os.environ.get("SC_TEST_WERTE", ""))
    if not datei.is_file():
        raise RuntimeError(
            f"Testwerte fehlen ({datei}): zuerst `bash werkzeuge/testumgebung.sh hoch`"
        )
    werte: dict[str, Any] = json.loads(datei.read_text(encoding="utf-8"))
    return werte


def forgejo_url() -> str:
    """Das Test-Forgejo aus compose.test.yml, nie ein anderer Host."""
    return os.environ["SC_TEST_FORGEJO_URL"].rstrip("/")


def leser(werte: dict[str, Any]) -> httpx.Client:
    """Liest das Test-Forgejo mit dem Lese-Schlüssel (anna, nur lesende Bereiche)."""
    return httpx.Client(
        base_url=f"{forgejo_url()}/api/v1",
        headers={"Authorization": f"token {werte['tokens']['leser']['wert']}"},
        timeout=30,
    )


@pytest.fixture(scope="module")
def werte() -> dict[str, Any]:
    return werte_der_testumgebung()


# --- Uhr -----------------------------------------------------------------------------------------


class ScheinUhr:
    """Die eine Uhr der Abläufe (`schnittstellen.Uhr`): die Systemzeit plus ein Versatz. Sie läuft
    mit der Systemzeit mit, damit Zeiten, die Seiten und Jobs später mit der SystemUhr setzen
    (etwa `naechster_versuch_am`), fällig werden (Befund 11). `schlafen` (Eimer, Wartezeiten)
    und `vor` vergrößern den Versatz, nie zurück."""

    def __init__(self) -> None:
        self.versatz = timedelta(0)
        self.geschlafen: list[float] = []

    def jetzt(self) -> datetime:
        return timezone.now() + self.versatz

    def schlafen(self, sekunden: float) -> None:
        self.geschlafen.append(sekunden)
        self.vor(sekunden)

    def vor(self, sekunden: float) -> None:
        if sekunden < 0:
            raise ValueError(f"Die Uhr geht nur vorwärts, nicht um {sekunden} s zurück")
        self.versatz += timedelta(seconds=sekunden)


# --- TLS-Weiterleitung ---------------------------------------------------------------------------


class TlsWeiterleitung(NamedTuple):
    w: Weiterleitung
    ca_pem: str


@contextmanager
def tls_weiterleitung_oeffnen(ordner: Path) -> Iterator[TlsWeiterleitung]:
    """Weiterleitung `https://127.0.0.1:<frei>` → Test-Forgejo mit einer frischen Test-CA."""
    teile = urlsplit(forgejo_url())
    assert teile.hostname and teile.port, forgejo_url()
    ca = ca_anlegen()
    kontext = server_kontext(ca.ausstellen("127.0.0.1"), ordner)
    with Weiterleitung(teile.hostname, teile.port, tls=kontext) as w:
        yield TlsWeiterleitung(w, ca.zertifikat.zertifikat_pem)


@pytest.fixture
def tls_weiterleitung(tmp_path: Path) -> Iterator[TlsWeiterleitung]:
    with tls_weiterleitung_oeffnen(tmp_path / "tls") as t:
        yield t


# --- Nutzer und Seiten ---------------------------------------------------------------------------


def nutzer_anlegen(nutzername: str, werte: Mapping[str, Any], *, instanz_admin: bool) -> Nutzer:
    """Der Nutzer mit der echten `forgejo_id` aus den Testwerten; legt ihn an, falls er fehlt."""
    forgejo_id = int(werte["nutzer"][nutzername]["id"])
    nutzer = Nutzer.objects.filter(username=nutzername).first()
    if nutzer is None:
        return Nutzer.objects.create_user(
            username=nutzername,
            forgejo_id=forgejo_id,
            anzeigename=nutzername,
            ist_instanz_admin=instanz_admin,
        )
    assert nutzer.forgejo_id == forgejo_id, (nutzername, nutzer.forgejo_id, forgejo_id)
    if nutzer.ist_instanz_admin != instanz_admin:
        nutzer.ist_instanz_admin = instanz_admin
        nutzer.save(update_fields=["ist_instanz_admin"])
    return nutzer


def als(nutzername: str, werte: Mapping[str, Any], *, instanz_admin: bool = False) -> Client:
    """Django-Client, angemeldet mit `force_login` (A643). anna ist immer Instanz-Admin."""
    client = Client()
    admin = instanz_admin or nutzername == INSTANZ_ADMIN
    client.force_login(nutzer_anlegen(nutzername, werte, instanz_admin=admin))
    return client


def _gespeichert(antwort: Any, was: str) -> str:
    """Erwartet die Weiterleitung nach Erfolg (POST-Redirect-GET); sonst die Fehler der Seite."""
    if antwort.status_code != 302:
        kontext = antwort.context or {}
        fehler = [f.errors for f in (kontext.get("formular"), kontext.get("rolle_formular")) if f]
        raise AssertionError(f"{was}: Status {antwort.status_code}, Fehler {fehler}")
    return str(antwort["Location"])


def _verbindung_anlegen(client: Client, art: str, daten: Mapping[str, str]) -> int:
    ziel = _gespeichert(
        client.post(f"/instanz/verbindungen/neu/{art}/", daten), f"Verbindung {art}"
    )
    return int(resolve(ziel).kwargs["pk"])


def _hostschluessel_uebernehmen(client: Client, pk: int) -> None:
    """„Hostschlüssel abrufen“, dann den angebotenen ed25519-Schlüssel übernehmen (07 §3)."""
    antwort = client.post(f"/instanz/verbindungen/{pk}/hostschluessel/")
    assert antwort.status_code == 200, antwort.status_code
    angeboten = [
        html.unescape(z)
        for z in re.findall(r'name="zeile" value="([^"]*)"', antwort.content.decode())
    ]
    zeile = next((z for z in angeboten if " ssh-ed25519 " in z), None)
    assert zeile, f"kein ed25519-Hostschlüssel angeboten: {angeboten}"
    _gespeichert(
        client.post(f"/instanz/verbindungen/{pk}/hostschluessel/uebernehmen/", {"zeile": zeile}),
        "Hostschlüssel übernehmen",
    )


def neues_kurz() -> str:
    """Ein je Aufruf eindeutiges `kurz`: Jeder Test legt sein eigenes Projekt an."""
    return f"e2e-{uuid.uuid4().hex[:6]}"


class Verbindungen(NamedTuple):
    forgejo: int
    ssh: int


def verbindungen_anlegen(
    client_admin: Client,
    werte: Mapping[str, Any],
    w: Weiterleitung,
    ca_pem: str,
    kurz: str,
    *,
    kommentar_token: str | None = None,
) -> Verbindungen:
    """Forgejo-Verbindung über `w` mit `ca_pem` und SSH-Verbindung zu sshziel (Konto `ziel`) mit
    übernommenem ed25519-Hostschlüssel, über die Seiten des Instanz-Admins `client_admin`.
    `kommentar_token`: ein eigener Kommentar-Schlüssel von sc-bot statt des gemeinsamen der
    Testwerte (S09 widerruft ihn, der gemeinsame bleibt heil)."""
    tokens = werte["tokens"]
    forgejo_pk = _verbindung_anlegen(
        client_admin,
        "forgejo",
        {
            "name": f"Forgejo {kurz}",
            "basis_url": w.adresse,
            "proxy_url": "",
            # Schneller als die Vorgabe 2/5: Die erste Einrichtung legt alle Etiketten an.
            "anfragen_je_sekunde": "20",
            "stoss": "20",
            "zeitlimit_s": "30",
            "bot_name": str(tokens["kommentar"]["nutzer"]),
            "kommentar_token": kommentar_token or str(tokens["kommentar"]["wert"]),
            "code_token": str(tokens["code"]["wert"]),
            "client_zertifikat_pem": "",
            "client_schluessel_pem": "",
            "ca_pem": ca_pem,
        },
    )
    ssh_pk = _verbindung_anlegen(
        client_admin,
        "ssh",
        {
            "name": f"Sandbox {kurz}",
            "host": SSHZIEL,
            "port": "22",
            "benutzer": "ziel",
            "hostschluessel": "wird abgerufen",
            "privater_schluessel": SSHSCHLUESSEL.read_text(encoding="utf-8"),
        },
    )
    _hostschluessel_uebernehmen(client_admin, ssh_pk)
    return Verbindungen(forgejo_pk, ssh_pk)


def verbindung_testen(client_admin: Client, pk: int) -> str:
    """„Verbindung testen“ über die Seite (04 §8 Schritte 1–2, 07 §3). Erwartet jede Prüfzeile
    bestanden, das Ergebnis auf der Seite und in der Liste der Verbindungen; gibt den
    gespeicherten Text zurück."""
    antwort = client_admin.post(f"/instanz/verbindungen/{pk}/testen/")
    assert antwort.status_code == 200, antwort.status_code
    zeilen = list(antwort.context["pruefung"])
    assert zeilen and all(z.ok for z in zeilen), [(z.schritt, z.meldung) for z in zeilen]
    seite = antwort.content.decode()
    assert "Ergebnis der Prüfung" in seite
    for z in zeilen:
        assert f"bestanden: {html.escape(z.schritt)}" in seite, z.schritt
    liste = client_admin.get("/instanz/verbindungen/").context["zeilen"]
    zeile = next(z for z in liste if z["v"].pk == pk)
    assert zeile["ergebnis"] == "bestanden", zeile
    assert zeile["v"].zuletzt_geprueft_am is not None
    return str(zeile["v"].zuletzt_geprueft_ergebnis)


def projekt_anlegen(
    client_admin: Client,
    werte: Mapping[str, Any],
    v: Verbindungen,
    kurz: str,
    repo: str = "testprojekt",
    rollen: Mapping[str, str] = MITGLIEDER,
) -> None:
    """Projekt auf `werkstatt/<repo>` mit Arbeitsort sandbox (docker) über die Instanzseite, dann
    die Rollen über die Einrichtungsseite (Vorgabe anna=Leitung, bert=Entwickler, lea=Leser)."""
    ziel = _gespeichert(
        client_admin.post(
            "/instanz/projekte/",
            {
                "neu-name": f"Testprojekt {kurz}",
                "neu-kurz": kurz,
                "neu-forgejo": str(v.forgejo),
                "neu-repo_besitzer": ORGANISATION,
                "neu-repo_name": repo,
                "neu-hauptzweig": "main",
                "neu-arbeitsort": "sandbox",
                "neu-sandbox": str(v.ssh),
                "neu-sandbox_laufzeit": "docker",
            },
        ),
        "Projekt anlegen",
    )
    assert ziel == f"/p/{kurz}/einrichtung/", ziel
    for name, rolle in rollen.items():
        nutzer = nutzer_anlegen(name, werte, instanz_admin=name == INSTANZ_ADMIN)
        _gespeichert(
            client_admin.post(
                f"/p/{kurz}/einrichtung/rollen/",
                {"rollen-nutzer": str(nutzer.pk), "rollen-rolle": rolle},
            ),
            f"Rolle {name}",
        )


def einrichten(client_admin: Client, kurz: str) -> Projekt:
    """„Projekt einrichten“ über die Seite, dann `jobs_abarbeiten()`. Gibt das Projekt zurück,
    eingerichtet oder nicht; die Prüfzeilen stehen im `Einrichtungslauf`."""
    _gespeichert(client_admin.post(f"/p/{kurz}/einrichtung/einrichten/"), "Einrichten")
    jobs_abarbeiten()
    return Projekt.objects.get(kurz=kurz)


def projekt_e2e(
    client_admin: Client,
    werte: Mapping[str, Any],
    w: Weiterleitung,
    ca_pem: str,
    repo: str = "testprojekt",
    *,
    kommentar_token: str | None = None,
) -> Projekt:
    """Ein eingerichtetes Projekt auf `werkstatt/<repo>`, angelegt über dieselben POSTs wie ein
    Mensch (Instanz-Admin `client_admin`): `verbindungen_anlegen`, `projekt_anlegen` mit den
    Rollen anna=Leitung, bert=Entwickler, lea=Leser, dann `einrichten`. `kurz` ist je Aufruf
    eindeutig. Scheitert die Einrichtung, nennt der Fehler die Prüfzeilen."""
    kurz = neues_kurz()
    v = verbindungen_anlegen(client_admin, werte, w, ca_pem, kurz, kommentar_token=kommentar_token)
    projekt_anlegen(client_admin, werte, v, kurz, repo)
    projekt = einrichten(client_admin, kurz)
    if projekt.eingerichtet_am is None:
        lauf = Einrichtungslauf.objects.filter(projekt=projekt).first()
        zeilen = lauf.zeilen if lauf else "kein Lauf"
        raise AssertionError(f"Projekt {kurz} nicht eingerichtet: {zeilen}")
    return projekt


# --- Aufgaben über die Seiten --------------------------------------------------------------------

# Die Schritte, die `aufgabe_bis` ansteuern kann, und die mit Handformular auf dem Weg dorthin.
AUFGABE_ZIELE = (
    "triage",
    "erkundung",
    "planentwurf",
    "plan-review",
    "entscheidungen",
    "plan-freigabe",
)
HANDWEG = frozenset({"triage", "erkundung", "planentwurf", "plan-review", "plankorrektur"})


def beispielausgabe(schritt: str) -> dict[str, Any]:
    """Die Beispielausgabe der Schein-KI eines Schritts (`tests/hilfen/schein/<schritt>/`), wie
    sie die Handformulare in tests/web absenden: Teilantworten je Frage zusammengeführt, Listen
    aneinandergehängt (05 §1); Varianten (`antwort.<fall>.json`) und `folge.json` zählen nicht."""
    gesamt: dict[str, Any] = {}
    dateien = sorted((SCHEIN / schritt).glob("*.json"))
    assert dateien, f"keine Beispielausgabe für {schritt}"
    for datei in dateien:
        if datei.name == "folge.json" or "." in datei.stem:
            continue
        for feld, wert in json.loads(datei.read_text(encoding="utf-8")).items():
            if isinstance(wert, list) and isinstance(gesamt.get(feld), list):
                gesamt[feld] = gesamt[feld] + wert
            else:
                gesamt[feld] = wert
    return gesamt


def _weiter(antwort: Any, was: str, aufgabe_id: int | None = None) -> str:
    """Erwartet die Weiterleitung nach Erfolg; sonst Status, Meldung und Feldfehler der Seite und
    die Läufe der Aufgabe (Art und Zustand), damit ein Fehlerbild ohne Nachlaufen lesbar ist."""
    if antwort.status_code == 302:
        return str(antwort["Location"])
    kontext = antwort.context or {}
    laeufe = _laeufe(aufgabe_id) if aufgabe_id is not None else []
    raise AssertionError(
        f"{was}: Status {antwort.status_code}, Meldung {kontext.get('meldung')!r}, "
        f"Feldfehler {kontext.get('fehlerzahl')}, Läufe {laeufe}"
    )


def instanzprofile_wie_nach_der_migration() -> None:
    """Die vier Instanz-Modellprofile, wie sie die Datenmigration projekte/0002 bei jeder
    Installation anlegt (dieselbe Funktion `anlegen`, idempotent). `transaction=True` leert die
    Tabellen nach jedem Test, die Seed-Zeilen fehlen dann (plan-w5c-2 §9 NICHT GEPRÜFT); die
    Schein-KI braucht das Profil ihres Schritts. `serialized_rollback=True` scheidet aus: nach
    einem anderen transaktionalen Test bricht es an doppelten `django_content_type`-Zeilen."""
    migration = importlib.import_module("schwabencode_web.projekte.migrations.0002_instanzprofile")
    migration.anlegen(django_apps, None)


def _laeufe(aufgabe_id: int) -> list[tuple[str, str, str, str]]:
    """Kennung, Art, Zustand und Fehlertext der Läufe einer Aufgabe, für Fehlerbilder."""
    return list(
        Schrittlauf.objects.filter(aufgabe_id=aufgabe_id)
        .order_by("nummer")
        .values_list("schritt", "art", "zustand", "fehler")
    )


def annehmen(clients: Mapping[str, Client], projekt: Projekt, lauf: Schrittlauf, wer: str) -> None:
    """Nimmt das Ergebnis `lauf` über die Annahme-Seite an (09 §4 „Annahme“), mit den Feldern,
    die die Seite vorbelegt: Die Ausgabe der Schein-KI bleibt unverändert."""
    url = f"/p/{projekt.kurz}/a/{lauf.aufgabe_id}/lauf/{lauf.nummer}/annahme/"
    seite = clients[wer].get(url)
    assert seite.status_code == 200, f"Annahme {lauf.schritt}: Status {seite.status_code}"
    form = seite.context["form"]
    daten: dict[str, Any] = {}
    for name, feld in form.fields.items():
        wert = form.initial.get(name, feld.initial)
        daten[name] = wert if isinstance(wert, list) else ("" if wert is None else str(wert))
    _weiter(clients[wer].post(url, daten), f"Annahme {lauf.schritt}", lauf.aufgabe_id)


def issue_kommentare(werte: Mapping[str, Any], projekt: Projekt, nr: int | None) -> list[Any]:
    """Alle Kommentare des Issues `nr` im Repo des Projekts, gelesen mit dem Lese-Schlüssel."""
    assert nr is not None, "die Aufgabe hat kein Issue"
    pfad = f"/repos/{projekt.repo_besitzer}/{projekt.repo_name}/issues/{nr}/comments"
    alle: list[Any] = []
    with leser(dict(werte)) as f:
        for seite in range(1, 21):
            antwort = f.get(pfad, params={"limit": 50, "page": seite})
            assert antwort.status_code == 200, antwort.text[:300]
            teil = antwort.json()
            alle += teil
            if len(teil) < 50:
                return alle
    raise AssertionError(f"mehr als 20 Seiten Kommentare in #{nr}")


def handausgabe(projekt: Projekt, a: Aufgabe) -> dict[str, Any]:
    """Die Ausgabe, die ein Mensch im Handformular des aktuellen Schritts von `a` einreicht: die
    Beispielausgabe, für `plankorrektur` dazu je belegtem Befund des Plan-Reviews dieser Runde ein
    Eintrag in `aenderungen` mit seinem Fingerabdruck als Anlass (Programmregel
    `anlass-deckt-befunde-und-antworten`, 05). Die Befunde liest sie wie die Befunde-Seite über den
    Speicher; geschrieben wird nichts.

    Nur für die Plankorrektur OHNE beantwortete Entscheidung und OHNE Zurückweisung der Freigabe:
    Dann verlangt die Regel zusätzlich `entscheidung:<n>` bzw. `zurueckweisung` (Kern
    `Dienst._umfeld`). Die Hilfe bildet das nicht nach und bricht in diesen Fällen ab."""
    ausgabe = beispielausgabe(a.schritt)
    if a.schritt == "plankorrektur":
        laeufe = list(Schrittlauf.objects.filter(aufgabe=a).order_by("nummer"))
        sonderfall = [
            (x.schritt, x.zustand)
            for x in laeufe
            if (
                grundkennung(x.schritt) == "entscheidungen"
                and x.zustand == "angenommen"
                and (x.ausgabe or {}).get("antworten")
            )
            or (grundkennung(x.schritt) == "plan-freigabe" and x.zustand == "zurueckgewiesen")
        ]
        assert not sonderfall, (
            f"handausgabe: Antworten oder Zurückweisung nicht nachgebildet {sonderfall}"
        )
        da = {x["anlass"] for x in ausgabe["aenderungen"]}
        belegt = [
            b.fingerabdruck
            for b in DjangoSpeicher(projekt).befunde(a.pk, a.plan_runde)
            if grundkennung(b.quelle) == "plan-review" and b.status.sperrt
        ]
        ausgabe["aenderungen"] += [
            {"anlass": f, "was": "Im Plan berücksichtigt."} for f in belegt if f not in da
        ]
    return beweise_fuers_testprojekt(ausgabe)


def beweise_fuers_testprojekt(ausgabe: dict[str, Any]) -> dict[str, Any]:
    """Seit B5 laufen die Beweise der Handumsetzung in der Sandbox (07 §4). Die Beispielpläne
    nennen `tests/test_beispiel.py` (Spiegel der Webtests); das e2e-Testprojekt hat dafür
    `tests/test_rechner.py`. Die Hilfe tauscht nur dieses Argument, sonst nichts."""
    text = json.dumps(ausgabe, ensure_ascii=False)
    return dict(json.loads(text.replace('"tests/test_beispiel.py"', '"tests/test_rechner.py"')))


def hand_einreichen(
    client: Client,
    projekt: Projekt,
    a: Aufgabe,
    kennung: str | None = None,
    ausgabe: Mapping[str, Any] | None = None,
) -> None:
    """Reicht das Handformular der Laufkennung `kennung` (Vorgabe: die Handkennung des aktuellen
    Schritts von `a`, bei umsetzung `umsetzung:hand`) mit `ausgabe` (Vorgabe: `beispielausgabe`)
    und der Version von `a` ein, wie ein Mensch über die Seite. Erwartet die Weiterleitung nach
    Erfolg."""
    kennung = kennung or schrittformulare.HAND_KENNUNG.get(a.schritt, a.schritt)
    wert = beispielausgabe(grundkennung(kennung)) if ausgabe is None else dict(ausgabe)
    daten: dict[str, Any] = dict(
        schrittformulare.formdaten(schrittformulare.formschema_fuer(kennung), wert)
    )
    daten["erwartete_version"] = str(a.version)
    url = f"/p/{projekt.kurz}/a/{a.pk}/schritt/{kennung}/hand/"
    _weiter(client.post(url, daten), f"Handformular {kennung}", a.pk)


def aufgabe_bis(
    clients: Mapping[str, Client],
    projekt: Projekt,
    ziel: str,
    werte: Mapping[str, Any],
    uhr: ScheinUhr,
    *,
    entwickler: str = "bert",
    leitung: str = "anna",
    fall: str = "testprojekt",
) -> Aufgabe:
    """Eine Aufgabe mit eigenem Issue, über die Wege des Produkts bis in den Schritt `ziel`.
    `fall` ist der Schein-Fall der Aufgabe (erste Zeile `SCHEIN-FALL:` der Beschreibung, 06 §2);
    `entscheidungen` ist als Ziel nur sinnvoll, wenn der Plan offene Entscheidungen hat.

    `entwickler` legt das Issue im Test-Forgejo an (Basic) und übernimmt es mit „Aufgabe aus
    Issue“. Je Schritt dann:
    - Wartet ein KI-Lauf, führt `jobs_abarbeiten` ihn über `laeufe.ki_platz` mit der Schein-KI
      aus. Steht sein Ergebnis zur Annahme durch einen Menschen an, nimmt `entwickler` (E+) bzw.
      `leitung` (P+) es über die Annahme-Seite an; sonst nimmt das Programm es selbst an.
    - Wartet kein KI-Lauf, reicht `entwickler` das Handformular mit `handausgabe` ein (die
      Beispielausgabe, bei plankorrektur mit den Anlässen der belegten Befunde).
    Nach K10 (A800) legt B3 einen wartenden KI-Lauf nur für Kennungen mit KI-Weg an
    (`laeufe.platz.KENNUNGEN`), die Testumgebung führt ihn mit `SC_SCHEIN_KI=1` aus. Seit B4c P3
    stehen dort auch die Planungsschritte (`platz.PLANUNG`): `jobs_abarbeiten` führt dann
    erkundung bis plankorrektur in einem Zug über die Schein-KI aus, ein Ziel dazwischen wird nicht
    angehalten. Die Schein-Pläne erzeugen gegen das Testprojekt einen belegten Befund (README.md
    fehlt), die Schein-plankorrektur nennt ihn (A812); nach `plan_grenze` folgt plan-freigabe. Das
    Handformular gilt für Schritte ohne KI-Weg, etwa mit der Liste vor B4c P3 (A811).
    Wartet ein KI-Lauf, den kein Job ausführt, ist das ein Fehler mit den Läufen der Aufgabe.
    Nichts wird am Modell vorbei geschrieben. Am Ende `jobs_abarbeiten`, `outbox_leeren` und
    `abgleich_einmal` mit `uhr`: Die Läufe stehen dann als Kommentare im Issue. `clients` hält
    die angemeldeten Clients je Nutzername (`als`)."""
    assert ziel in AUFGABE_ZIELE, ziel
    instanzprofile_wie_nach_der_migration()
    repo = f"{projekt.repo_besitzer}/{projekt.repo_name}"
    with forgejo_als(entwickler, werte) as f:
        titel = f"e2e {projekt.kurz} {uuid.uuid4().hex[:6]}"
        # Der Schein-Fall `testprojekt` nennt in der Erkundung eine Datei, die es im e2e-Testprojekt
        # gibt; die Vorgabe `standard` passt zum Spiegel der Webtests (treffer-in-suche, A772).
        body = f"SCHEIN-FALL: {fall}\nAufgabe eines e2e-Ablaufs."
        antwort = f.post(f"/repos/{repo}/issues", json={"title": titel, "body": body})
        assert antwort.status_code == 201, f"Issue anlegen: {antwort.status_code} {antwort.text}"
        nr = int(antwort.json()["number"])
    c = clients[entwickler]
    ort = _weiter(
        c.post(f"/p/{projekt.kurz}/aus-issue/", {"nr": str(nr), "aktion": "uebernehmen"}),
        "Aufgabe aus Issue",
    )
    aufgabe_id = int(resolve(ort).kwargs["aufgabe_id"])
    for _ in range(20):
        jobs_abarbeiten()
        laeufe = _laeufe(aufgabe_id)
        assert not [x for x in laeufe if x[2] == "fehlgeschlagen"], f"Lauf gescheitert: {laeufe}"
        a = Aufgabe.objects.get(pk=aufgabe_id)
        assert a.zustand == AufgabeZustand.AKTIV, (a.schritt, a.zustand, _laeufe(aufgabe_id))
        if a.schritt == ziel:
            break
        offen = [
            x
            for x in Schrittlauf.objects.filter(aufgabe_id=aufgabe_id).order_by("nummer")
            if grundkennung(x.schritt) == a.schritt
            and x.zustand in ("wartend", "laeuft", "ergebnis")
        ]
        if offen:
            lauf = offen[-1]
            if lauf.zustand != "ergebnis":
                raise AssertionError(
                    f"Schritt {a.schritt}: Lauf {lauf.schritt} ({lauf.art}) bleibt "
                    f"{lauf.zustand}, kein Job führt ihn aus; Läufe {_laeufe(aufgabe_id)}"
                )
            annahme = SCHRITT_NACH_KENNUNG[a.schritt].annahme
            wer = leitung if annahme is Annahme.MENSCH_PPLUS else entwickler
            annehmen(clients, projekt, lauf, wer)
            continue
        if a.schritt not in HANDWEG:
            raise AssertionError(f"Schritt {a.schritt} liegt nicht auf dem Handweg nach {ziel}")
        hand_einreichen(c, projekt, a, ausgabe=handausgabe(projekt, a))
    else:
        raise AssertionError(f"Aufgabe {aufgabe_id} erreicht {ziel} nicht")
    jobs_abarbeiten()
    outbox_leeren(uhr)
    abgleich_einmal(projekt, uhr)
    return Aufgabe.objects.get(pk=aufgabe_id)


# --- Jobs, Outbox, Abgleich ----------------------------------------------------------------------


def jobs_abarbeiten(runden: int = 20) -> dict[str, int]:
    """Arbeitet die wartenden Procrastinate-Jobs ab, bis keiner mehr wartet (höchstens `runden`
    Durchgänge). `AUSFUEHREN` läuft wie im Worker, danach ist der Job nicht mehr offen; ein
    Fehler des Jobs bleibt ein Fehler des Tests (kein Wiederholen). `ABBRECHEN` wird nur
    gezählt. Jeder andere Job ist ein Fehler; vor jedem Fehler werden die offenen Jobs
    abgebrochen. Rückgabe: Zahl je Taskname."""
    zahlen: Counter[str] = Counter()
    for _ in range(runden):
        wartend = list(ProcrastinateJob.objects.filter(status="todo").order_by("id"))
        if not wartend:
            return dict(zahlen)
        for job in wartend:
            zahlen[job.task_name] += 1
            if job.task_name in ABBRECHEN:
                app.job_manager.cancel_job_by_id(job.id)
                continue
            task = AUSFUEHREN.get(job.task_name)
            if task is None:
                jobs_abbrechen()
                raise AssertionError(f"Job {job.task_name} ist im Gerüst nicht vorgesehen")
            try:
                task(**job.args)
            finally:
                app.job_manager.cancel_job_by_id(job.id)
    offen = list(ProcrastinateJob.objects.filter(status="todo").values_list("task_name", flat=True))
    jobs_abbrechen()
    raise AssertionError(f"Nach {runden} Runden warten noch Jobs: {offen}")


def jobs_abbrechen() -> None:
    """Bricht alle wartenden und laufenden Jobs ab. Laufende holt erst `retry_job_by_id` auf
    `todo` zurück (wie B5 einen hängenden Job), denn abbrechen lässt sich nur ein wartender."""
    for job in ProcrastinateJob.objects.filter(status__in=("todo", "doing")):
        if job.status == "doing":
            app.job_manager.retry_job_by_id(job.id, retry_at=timezone.now())
        app.job_manager.cancel_job_by_id(job.id)


@pytest.fixture(autouse=True)
def jobs_aufraeumen(transactional_db: None) -> None:
    """Zu Testbeginn wartet und läuft kein Job. `procrastinate_jobs` gehört einem nicht von Django
    verwalteten Modell (`managed = False`); `transaction=True` leert die Tabelle darum nicht, und
    ein Job eines früheren Tests liefe sonst in `jobs_abarbeiten` mit. Wirkt durch den Import."""
    jobs_abbrechen()


def _offen() -> list[tuple[int, str, datetime, int]]:
    return list(
        Outbox.objects.filter(zustand=OutboxZustand.OFFEN)
        .order_by("folge", "pk")
        .values_list("pk", "aktion", "naechster_versuch_am", "versuche")
    )


def outbox_leeren(
    uhr: ScheinUhr, runden: int = 50, *, erwartet_leer: bool = True
) -> list[Versandbericht]:
    """`outbox_senden_einmal` mit der Schein-Uhr, solange eine fällige offene Zeile da ist und ein
    Durchgang etwas bewirkt (höchstens `runden` Durchgänge).

    `erwartet_leer` (Vorgabe): Danach darf keine Zeile mehr offen sein, sonst AssertionError mit
    den offenen Zeilen. Das fängt Zeilen, die nie fällig wurden, und Durchgänge, die nichts
    gesendet haben. `erwartet_leer=False` nur, wenn Zeilen bewusst auf `naechster_versuch_am`
    warten (S08, Forgejo gesperrt)."""
    berichte: list[Versandbericht] = []
    for _ in range(runden):
        jetzt = uhr.jetzt()
        if not any(z[2] <= jetzt for z in _offen()):
            break
        bericht = outbox_senden_einmal(uhr)
        berichte.append(bericht)
        if not (bericht.gesendet or bericht.gescheitert or bericht.wiederholt):
            break
    else:
        raise AssertionError(f"Outbox nach {runden} Durchgängen nicht leer: {_offen()}")
    if erwartet_leer and (offen := _offen()):
        raise AssertionError(
            f"Outbox nicht leer (jetzt {uhr.jetzt().isoformat()}): {offen}; Berichte {berichte}"
        )
    return berichte


def abgleich_einmal(projekt: Projekt, uhr: ScheinUhr) -> str:
    """Ein Lauf des Abgleichs (04 §9) mit der Schein-Uhr und `takt_s=0` (nie „im selben Takt
    schon gelaufen“); Rückgabe wie `dienste.abgleich`.

    Der Abgleich fragt Forgejo nach allem seit `zuletzt_am - 120 s` (`ABGLEICH_UEBERLAPPUNG`),
    und `zuletzt_am` ist die Schein-Zeit seines letzten Laufs. Läge dieser Zeitpunkt in der
    Zukunft der echten Uhr (Forgejo läuft mit derselben Systemzeit), entgingen ihm Handeingriffe.
    Darum bricht die Hilfe dann ab: Für den Abgleich darf die Uhr höchstens 120 s vorgehen."""
    stand = Abgleichstand.objects.filter(projekt=projekt).first()
    if stand is not None and stand.zuletzt_am is not None:
        seit = stand.zuletzt_am - ABGLEICH_UEBERLAPPUNG
        if seit > timezone.now():
            raise AssertionError(
                f"Abgleich fragte ab {seit.isoformat()}, das liegt nach der echten Zeit: "
                f"die Schein-Uhr ging beim letzten Abgleich mehr als 120 s vor"
            )
    return abgleich(projekt.pk, uhr, takt_s=0)


# --- Forgejo direkt ------------------------------------------------------------------------------


def forgejo_als(nutzername: str, werte: Mapping[str, Any]) -> httpx.Client:
    """Das Test-Forgejo mit Basic-Anmeldung des Nutzers, für Handeingriffe. Nie ein anderer Host."""
    passwort = str(werte["nutzer"][nutzername]["passwort"])
    return httpx.Client(base_url=f"{forgejo_url()}/api/v1", auth=(nutzername, passwort), timeout=30)


def etiketten_im_repo(werte: Mapping[str, Any], repo: str) -> set[str]:
    """Namen aller Etiketten von `repo` (`besitzer/name`), gelesen mit dem Lese-Schlüssel."""
    namen: set[str] = set()
    with leser(dict(werte)) as f:
        for seite in range(1, 21):
            antwort = f.get(f"/repos/{repo}/labels", params={"limit": 50, "page": seite})
            assert antwort.status_code == 200, antwort.text[:300]
            teil = antwort.json()
            namen |= {str(e["name"]) for e in teil}
            if len(teil) < 50:
                return namen
    raise AssertionError(f"mehr als 20 Seiten Etiketten in {repo}")


def _attribut(tag: str, name: str) -> str | None:
    # Nicht `data-name` oder `aria-…`: vor dem Namen steht ein Leerzeichen.
    treffer = re.search(rf'\s{name}="([^"]*)"', tag)
    return html.unescape(treffer.group(1)) if treffer else None


def versteckte_felder(seite: str) -> dict[str, str]:
    """Die versteckten Felder einer Forgejo-Seite, gleich in welcher Reihenfolge die Attribute
    stehen. Forgejo 15 schützt Formulare über die Herkunft der Anfrage; ein `_csrf`-Feld gibt es
    nur in älteren Fassungen und geht dann mit."""
    felder: dict[str, str] = {}
    for tag in re.findall(r"<input\b[^>]*>", seite):
        name = _attribut(tag, "name")
        if _attribut(tag, "type") == "hidden" and name:
            felder[name] = _attribut(tag, "value") or ""
    return felder


def oauth_anmelden(client: Client, nutzername: str, werte: Mapping[str, Any]) -> Any:
    """Die echte Anmeldung über die OAuth-Anwendung des Test-Forgejo (S01, J14).

    `client` sendet `POST /anmelden/` und bekommt die Weiterleitung auf `…/login/oauth/authorize`
    (mit `state` und PKCE aus der Anwendung). Ein httpx-Browser gegen das Test-Forgejo meldet den
    Nutzer am Login-Formular an, folgt authorize und, falls Forgejo fragt, grant, und hält bei der
    Weiterleitung auf die Rückkehradresse an. `client` ruft dann die Rückkehr mit `code` und
    `state` auf; deren Antwort ist das Ergebnis. Nie ein anderer Host als `forgejo_url()`."""
    antwort = client.post("/anmelden/")
    assert antwort.status_code == 302, antwort.status_code
    frage = urlsplit(antwort["Location"])
    assert f"{frage.scheme}://{frage.netloc}" == forgejo_url(), antwort["Location"]
    assert frage.path == "/login/oauth/authorize", frage.path
    passwort = str(werte["nutzer"][nutzername]["passwort"])
    with httpx.Client(base_url=forgejo_url(), timeout=30) as browser:
        login = versteckte_felder(browser.get("/user/login").text)
        seite = browser.post(
            "/user/login", data=login | {"user_name": nutzername, "password": passwort}
        )
        assert seite.status_code in (302, 303), f"Login {seite.status_code}: {seite.text[:300]}"
        seite = browser.get(f"{frage.path}?{frage.query}")
        if seite.status_code == 200:  # Seite „Zugriff gewähren“
            felder = versteckte_felder(seite.text) | {"granted": "true"}
            seite = browser.post("/login/oauth/grant", data=felder)
        assert seite.status_code in (302, 303), f"authorize {seite.status_code}: {seite.text[:300]}"
        rueck = urlsplit(seite.headers["location"])
    assert f"{rueck.scheme}://{rueck.netloc}{rueck.path}" == anmeldung.rueckkehr_adresse(), rueck
    return client.get(f"{rueck.path}?{rueck.query}")


def bis[T](bedingung: Callable[[], T], versuche: int = 20) -> T:
    """Fragt höchstens `versuche` Mal nach und gibt das erste wahre Ergebnis zurück (A742). Kein
    `sleep`: Jeder Versuch ist selbst eine Anfrage an Forgejo."""
    for _ in range(versuche):
        if ergebnis := bedingung():
            return ergebnis
    raise AssertionError(f"Bedingung nach {versuche} Versuchen nicht erfüllt")


# --- ssh-Prozesse (Befund 14) --------------------------------------------------------------------


def ssh_prozesse() -> int:
    """Zahl der laufenden `ssh`-Prozesse im Container des Testprozesses (`/proc/*/comm`)."""
    zahl = 0
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            zahl += comm.read_text(encoding="utf-8").strip() == "ssh"
        except OSError:
            continue  # Prozess inzwischen beendet
    return zahl


@pytest.fixture(scope="module", autouse=True)
def ssh_zaehlung(record_testsuite_property: Callable[[str, object], None]) -> Iterator[None]:
    """Hält die Zahl der ssh-Prozesse am Anfang und Ende der Datei im JUnit-Bericht fest."""
    record_testsuite_property("ssh_master_vorher", ssh_prozesse())
    yield
    record_testsuite_property("ssh_master_nachher", ssh_prozesse())
