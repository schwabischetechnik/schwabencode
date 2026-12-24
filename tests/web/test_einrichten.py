# SPDX-License-Identifier: EUPL-1.2
"""„Projekt einrichten“ (04 §8 Schritte 1–8) und das Umhängen der Forgejo-Verbindung (A488).

Forgejo ist ein Schein-Transport, git und ssh sind Scheine in `verbindungen.werkzeuge`; keine
Anfrage und kein Prozess verlässt den Test. `projekt.toml` prüft der Kern-Leser
(`definition.projektdatei_lesen`, A489).
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern import forgejo, git, ssh
from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.forgejo.models import Ratenstand
from schwabencode_web.projekte import einrichtung, tasks, verbindungen
from schwabencode_web.projekte.geheimnisse import verschluesseln
from schwabencode_web.projekte.models import Einrichtungslauf, Projekt, Rolle
from schwabencode_web.rechte import KeinRecht
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.forgejo_schein import ScheinForgejo, seiten
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_forgejo import BOT, forgejo_verbindung
from tests.hilfen.web_seiten import ScheinAbfrage, angemeldet, schein_einsetzen

pytestmark = pytest.mark.db

SHA = "a" * 40
TOML = """[projekt]
beschreibung = "Ein Testprojekt."

[befehle]
einrichten = ""
test = "pytest -q"
lint = ""

[sandbox]
abbild = "python:3.13"
"""
HOSTZEILE = (
    "sandbox.example.org ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBeispielBeispielBeispielBeispiel123"
)
VORHANDEN = [{"id": 1, "name": "schwabencode", "color": "ff0000"}]


@dataclass
class Werkzeuge:
    """Scheine für git und ssh mit Aufzeichnung."""

    zweige: dict[str, str] = field(default_factory=lambda: {"main": SHA})
    dateien: dict[str, str] = field(default_factory=lambda: {".schwabencode/projekt.toml": TOML})
    git_version: str = "git version 2.43.0"
    scheitert: set[str] = field(default_factory=set)  # Programme, die mit 1 enden
    ssh_ausgabe: str = ""  # Ausgabe des ssh-Aufrufs selbst (K9b)
    aufrufe: list[str] = field(default_factory=list)
    zugaenge: list[git.GitZugang] = field(default_factory=list)
    ssh_befehle_liste: list[list[str]] = field(default_factory=list)
    nebenbei: Callable[[], None] = lambda: None  # läuft während des Spiegelns
    lesefehler: str = ""  # gesetzt: datei_lesen scheitert so, wie git.py es meldet

    def fern_pruefen(self, z: git.GitZugang) -> dict[str, str]:
        self.aufrufe.append("fern_pruefen")
        self.zugaenge.append(z)
        return self.zweige

    def spiegel(self, z: git.GitZugang) -> None:
        self.aufrufe.append("spiegel")
        self.nebenbei()

    def datei_lesen(self, z: git.GitZugang, commit: str, pfad: str) -> bytes:
        self.aufrufe.append(f"lesen {commit} {pfad}")
        if self.lesefehler:
            raise git.GitFehler(self.lesefehler)
        if pfad not in self.dateien:
            # Wortlaut wie `git show` unter LANG=C.UTF-8, mit dem Vorsatz aus git._pflicht.
            raise git.GitFehler(
                f"git show gescheitert: fatal: path '{pfad}' does not exist in '{commit}'"
            )
        return self.dateien[pfad].encode()

    def ssh_befehle(
        self, v: ssh.SshVerbindung, befehle: Sequence[Sequence[str]]
    ) -> list[Befehlsergebnis]:
        self.aufrufe.append("ssh")
        code = 0 if "ssh" not in self.scheitert else 255
        ergebnisse = [Befehlsergebnis(code, self.ssh_ausgabe, 1, False)]
        for argv in befehle:
            self.ssh_befehle_liste.append(list(argv))
            # Nach `<lz> run --rm --init --network none <abbild>` steht das Werkzeug.
            programm = argv[7] if len(argv) > 7 else argv[-1]
            code = 1 if programm in self.scheitert else 0
            ausgabe = self.git_version if programm == "git" else ""
            ergebnisse.append(Befehlsergebnis(code, ausgabe, 1, False))
        return ergebnisse


@dataclass
class Aufbau:
    schein: ScheinForgejo
    werkzeuge: Werkzeuge
    projekt: Projekt
    admin: Client
    abfrage: ScheinAbfrage
    nutzer: Any


def _ssh() -> Any:
    return fabrik.verbindung(
        "ssh",
        einstellungen={
            "host": "sandbox.example.org",
            "port": 22,
            "benutzer": "sc",
            "hostschluessel": HOSTZEILE,
        },
        geheimnisse=verschluesseln({"privater_schluessel": "schluessel-zum-test\n"}),
    )


def _repo(r: httpx.Request) -> httpx.Response:
    schluessel = r.headers.get("authorization", "")
    rechte = {"pull": True, "push": "code" in schluessel}
    return httpx.Response(200, json={"permissions": rechte})


@pytest.fixture
def a(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    cache.clear()
    abfrage = ScheinAbfrage(ergebnis=True)
    schein_einsetzen(monkeypatch, abfrage)
    projekt = fabrik.projekt(forgejo=forgejo_verbindung(), sandbox=_ssh())
    pfad = f"/repos/{projekt.repo_besitzer}/{projekt.repo_name}"
    s = ScheinForgejo(vorgabe=lambda r: httpx.Response(201, json={"id": 9}))
    s.wenn("GET", "/version", lambda r: httpx.Response(200, json={"version": "11.0"}))
    s.wenn("GET", "/user", lambda r: httpx.Response(200, json={"login": BOT}))
    s.wenn("GET", pfad, _repo)
    s.wenn("GET", f"{pfad}/labels", seiten(VORHANDEN))
    uhr = FestUhr()
    uhr.zeit = timezone.now()
    monkeypatch.setattr(
        verbindungen.werkzeuge,
        "forgejo",
        lambda v: forgejo_dienste.forgejo_fuer(v, uhr=uhr, transport=s.transport()),
    )
    w = Werkzeuge()
    monkeypatch.setattr(verbindungen.werkzeuge, "git_fern_pruefen", w.fern_pruefen)
    monkeypatch.setattr(verbindungen.werkzeuge, "git_spiegel", w.spiegel)
    monkeypatch.setattr(verbindungen.werkzeuge, "git_datei_lesen", w.datei_lesen)
    monkeypatch.setattr(verbindungen.werkzeuge, "ssh_befehle", w.ssh_befehle)
    admin = fabrik.nutzer()
    Rolle.objects.create(projekt=projekt, nutzer=admin, rolle="admin")
    return Aufbau(s, w, projekt, angemeldet(admin), abfrage, admin)


def _job() -> Einrichtungslauf:
    """Führt den eingereihten Job aus wie der Worker und gibt danach seine Sperre frei."""
    job = ProcrastinateJob.objects.get(task_name="projekte.einrichten", status="todo")
    tasks.einrichten(**job.args)
    tasks.app.job_manager.cancel_job_by_id(job.id)  # wie ein beendeter Job: nicht mehr offen
    return Einrichtungslauf.objects.get(pk=job.args["lauf_id"])


def _einrichten(a: Aufbau, client: Client | None = None) -> str:
    """POST (Job einreihen), Job ausführen, dann die Seite lesen."""
    c = client or a.admin
    antwort = c.post(f"/p/{a.projekt.kurz}/einrichtung/einrichten/")
    assert antwort.status_code == 302
    _job()
    a.projekt.refresh_from_db()
    return str(c.get(f"/p/{a.projekt.kurz}/einrichtung/").content.decode())


def _lauf(a: Aufbau) -> Einrichtungslauf:
    """Startet und führt aus, ohne Seite; liefert den Lauf."""
    einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    lauf = _job()
    a.projekt.refresh_from_db()
    return lauf


# --- alles grün --------------------------------------------------------------------------------


def test_alle_schritte_gruen_setzt_eingerichtet_am(a: Aufbau) -> None:
    text = _einrichten(a)
    assert a.projekt.eingerichtet_am is not None
    assert text.count("bestanden") == 9  # Schritte 1, 2 (zwei Schlüssel), 3–8
    assert "Ein Testprojekt." in text


def test_git_netz_nur_ueber_git_zugriff(a: Aufbau, monkeypatch: pytest.MonkeyPatch) -> None:
    """Netzzugriffe von git (ls-remote, fetch) laufen in `Forgejo.git_zugriff` (vier Marken,
    Schutzschalter); `datei_lesen` liest den Spiegel ohne Netz mit dem SHA aus `fern_pruefen`."""
    original = forgejo.Forgejo.git_zugriff
    innen: list[str] = []

    def zugriff(self: forgejo.Forgejo, aufruf: Any, ablehnung: Any = ()) -> Any:
        vorher = len(a.werkzeuge.aufrufe)
        ergebnis = original(self, aufruf, ablehnung)
        innen.extend(a.werkzeuge.aufrufe[vorher:])
        assert ablehnung == (git.GitAblehnung,)
        return ergebnis

    monkeypatch.setattr(forgejo.Forgejo, "git_zugriff", zugriff)
    _einrichten(a)
    assert innen == ["fern_pruefen", "spiegel"]
    assert f"lesen {SHA} .schwabencode/projekt.toml" in a.werkzeuge.aufrufe


def test_leere_pem_werden_none(a: Aufbau) -> None:
    _einrichten(a)
    z = a.werkzeuge.zugaenge[0]
    assert z.mtls_zertifikat is None and z.mtls_schluessel is None and z.mtls_ca is None
    assert z.schluessel == "code-wert-zum-test" and z.hauptzweig == "main"


def test_fehlende_etiketten_werden_angelegt_vorhandene_nicht(a: Aufbau) -> None:
    _einrichten(a)
    angelegt = [
        r for r in a.schein.anfragen if r.method == "POST" and r.url.path.endswith("/labels")
    ]
    import json

    namen = {json.loads(r.content)["name"]: json.loads(r.content)["color"] for r in angelegt}
    assert "schwabencode" not in namen
    assert namen == {n: f for n, f in forgejo.ETIKETT_FARBEN.items() if n != "schwabencode"}


# --- Abbruch beim ersten Fehler (04 §8) --------------------------------------------------------


def _fehler(a: Aufbau, schritt: int) -> None:
    pfad = f"/repos/{a.projekt.repo_besitzer}/{a.projekt.repo_name}"
    if schritt == 1:
        a.schein.regeln.insert(
            0, lambda r: httpx.Response(503) if r.url.path.endswith("/version") else None
        )
    elif schritt == 2:
        a.schein.regeln.insert(
            0,
            lambda r: (
                httpx.Response(200, json={"login": "fremd"})
                if r.url.path.endswith("/user")
                else None
            ),
        )
    elif schritt == 3:
        a.schein.regeln.insert(
            0,
            lambda r: (
                httpx.Response(200, json={"permissions": {"pull": True, "push": False}})
                if r.url.path.endswith(pfad)
                else None
            ),
        )
    elif schritt == 4:
        a.schein.vorgabe = lambda r: httpx.Response(422, json={})
    elif schritt == 5:
        a.werkzeuge.zweige = {"entwicklung": SHA}
    elif schritt == 6:
        a.werkzeuge.dateien = {}
    elif schritt == 7:
        a.werkzeuge.scheitert = {"version"}
    elif schritt == 8:
        a.werkzeuge.git_version = "git version 2.20.1"


@pytest.mark.parametrize("schritt", range(1, 9))
def test_abbruch_beim_ersten_fehler(a: Aufbau, schritt: int) -> None:
    _fehler(a, schritt)
    zeilen = _lauf(a).zeilen
    assert a.projekt.eingerichtet_am is None
    assert [z["ok"] for z in zeilen].count(False) == 1
    assert zeilen[-1]["ok"] is False
    assert zeilen[-1]["schritt"].startswith(str(schritt))
    assert all(z["ok"] for z in zeilen[:-1])


def test_fehlende_projektdatei_zeigt_die_vorlage(a: Aufbau) -> None:
    _fehler(a, 6)
    text = _einrichten(a)
    assert "[befehle]" in text and "Vorlage" in text


def test_ungueltige_projektdatei_nennt_die_felder(a: Aufbau) -> None:
    a.werkzeuge.dateien[".schwabencode/projekt.toml"] = "[projekt]\n"
    text = _einrichten(a)
    assert "projekt.beschreibung" in text
    assert a.projekt.eingerichtet_am is None
    assert "ssh" not in a.werkzeuge.aufrufe


def test_werkzeug_scheitert_nennt_den_namen(a: Aufbau) -> None:
    a.werkzeuge.scheitert = {"realpath", "cat"}
    text = _einrichten(a)
    assert "realpath" in text and "cat" in text
    assert a.projekt.eingerichtet_am is None


def test_ssh_ausgabe_wird_vor_dem_schnitt_geschwaerzt(
    a: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """K9b S2 (A821): Die letzten 500 Zeichen der ssh-Ausgabe, erst nach dem Schwärzen. Geprüft
    wird die Reihenfolge, nicht das Muster: Ein harmloser Wert geht über `bekannt=` in die eine
    Schwärzung des Kerns; erst gekürzt, wäre sein angeschnittener Rest nicht mehr zu erkennen."""
    wert = "harmloswert4711"
    echt = geheimnisse.schwaerzen

    def schwaerzen(text: str, *, bekannt: Iterable[str] = ()) -> str:
        return echt(text, bekannt=(*bekannt, wert))

    monkeypatch.setattr(geheimnisse, "schwaerzen", schwaerzen)
    a.werkzeuge.scheitert = {"ssh"}
    a.werkzeuge.ssh_ausgabe = (wert + " ") * 100
    text = _einrichten(a)
    assert "ssh:" in text and "[geschwärzt]" in text
    erst_gekuerzt = schwaerzen(a.werkzeuge.ssh_ausgabe.strip()[-500:])  # Gegenprobe: Mutante
    assert any(wert[i : i + 4] in erst_gekuerzt for i in range(len(wert) - 3))
    assert not any(wert[i : i + 4] in text for i in range(len(wert) - 3))


def test_werkzeugpruefung_ohne_netz_im_abbild(a: Aufbau) -> None:
    _einrichten(a)
    laeufe = [b for b in a.werkzeuge.ssh_befehle_liste if "run" in b]
    assert {b[7] for b in laeufe} == {"git", "timeout", "realpath", "grep", "cat"}
    for b in laeufe:
        # `--init`: ein Init-Prozess räumt Kindprozesse im Behälter ab (W5c-2 Punkt 5).
        assert b[:7] == ["podman", "run", "--rm", "--init", "--network", "none", "python:3.13"]
    assert ["podman", "version"] in a.werkzeuge.ssh_befehle_liste


def test_grep_ohne_treffer_gilt_als_bestanden(a: Aufbau) -> None:
    a.werkzeuge.scheitert = {"grep"}  # Exit 1: kein Treffer
    _einrichten(a)
    assert a.projekt.eingerichtet_am is not None


def test_dev_ssh_ohne_schritte_7_und_8(a: Aufbau) -> None:
    Projekt.objects.filter(pk=a.projekt.pk).update(arbeitsort="dev_ssh")
    text = _einrichten(a)
    assert a.projekt.eingerichtet_am is not None
    assert "ssh" not in a.werkzeuge.aufrufe
    assert "entfällt" in text


def test_gesperrte_verbindung_sendet_nichts(a: Aufbau) -> None:
    Ratenstand.objects.create(
        verbindung=a.projekt.forgejo,
        marken=5,
        zuletzt_am=timezone.now(),
        gesperrt_bis=timezone.now() + timezone.timedelta(minutes=10),
    )
    _einrichten(a)
    assert a.schein.anfragen == [] and a.werkzeuge.aufrufe == []
    assert a.projekt.eingerichtet_am is None


# --- Anzeige aus dem Repo nur mit Bedingung 2 oder E27 (A472) ---------------------------------


def test_ueberschriebene_schrittdateien_werden_angezeigt(a: Aufbau) -> None:
    a.werkzeuge.dateien[".schwabencode/schritte/audit/ebenen/logik.md"] = "Eigene Prüfpunkte."
    a.werkzeuge.dateien[".schwabencode/schritte/triage/prompt.md"] = "Eigener Prompt."
    text = _einrichten(a)
    assert "Eigene Prüfpunkte." in text and "Eigener Prompt." in text
    assert ".schwabencode/schritte/audit/ebenen/logik.md" in text


def test_instanz_admin_ohne_leserecht_sieht_keine_repo_inhalte(a: Aufbau) -> None:
    a.abfrage.ergebnis = False
    a.werkzeuge.dateien[".schwabencode/schritte/triage/prompt.md"] = "Eigener Prompt."
    chef = angemeldet(fabrik.nutzer(ist_instanz_admin=True))
    text = _einrichten(a, chef)
    assert a.projekt.eingerichtet_am is not None
    assert "Ein Testprojekt." not in text and "Eigener Prompt." not in text
    assert "python:3.13" not in text  # das Abbild steht in projekt.toml


def test_ohne_leserecht_keine_feldnamen_aus_dem_repo(a: Aufbau) -> None:
    """Unbekannte Tabellen- und Schlüsselnamen sind Text aus dem Repo (09 §2, A472)."""
    a.abfrage.ergebnis = False
    a.werkzeuge.dateien[".schwabencode/projekt.toml"] = TOML + "\n[geheime_tabelle_xy]\n"
    chef = angemeldet(fabrik.nutzer(ist_instanz_admin=True))
    text = _einrichten(a, chef)
    assert "geheime_tabelle_xy" not in text and "Einzelheiten nur mit Leserecht" in text
    a.abfrage.ergebnis = True
    cache.clear()  # die Sichtbarkeit ist zwischengespeichert
    assert "geheime_tabelle_xy" in _einrichten(a)  # mit Leserecht erscheint der Name


# --- Befunde des Kalt-Reviews ------------------------------------------------------------------


def test_anderer_git_fehler_ist_kein_fehlen_der_datei(a: Aufbau) -> None:
    a.werkzeuge.lesefehler = "git show gescheitert: fatal: bad object " + SHA
    text = _einrichten(a)
    assert "bad object" in text and "Vorlage" not in text
    assert a.projekt.eingerichtet_am is None


@pytest.mark.parametrize(
    ("meldung", "fehlt"),
    [
        ("git show gescheitert: fatal: path 'a/b' does not exist in 'abc'", True),
        ("git show gescheitert: fatal: path 'a/b' exists on disk, but not in 'abc'", True),
        ("git show gescheitert: fatal: invalid object name 'abc'", False),
        ("Der Spiegel fehlt; zuerst spiegel_aktualisieren aufrufen", False),
        ("git show: Zeitlimit von 300 s erreicht", False),
    ],
)
def test_muster_fuer_fehlende_datei(meldung: str, fehlt: bool) -> None:
    assert bool(einrichtung._PFAD_FEHLT.search(meldung)) is fehlt


def test_abbild_darf_keine_option_sein(a: Aufbau) -> None:
    a.werkzeuge.dateien[".schwabencode/projekt.toml"] = TOML.replace(
        '"python:3.13"', '"--privileged"'
    )
    text = _einrichten(a)
    assert "darf nicht mit" in text and "ssh" not in a.werkzeuge.aufrufe
    assert a.projekt.eingerichtet_am is None


def test_aenderung_waehrend_des_laufs_verhindert_den_stempel(a: Aufbau) -> None:
    a.werkzeuge.nebenbei = lambda: Projekt.objects.filter(pk=a.projekt.pk).update(
        hauptzweig="anders", eingerichtet_am=None
    )
    text = _einrichten(a)
    assert a.projekt.eingerichtet_am is None and "Während der Prüfung geändert" in text


# --- Recht -------------------------------------------------------------------------------------


def test_ohne_recht(a: Aufbau) -> None:
    leser = fabrik.nutzer()
    Rolle.objects.create(projekt=a.projekt, nutzer=leser, rolle="leitung")
    assert angemeldet(leser).post(f"/p/{a.projekt.kurz}/einrichtung/einrichten/").status_code == 403
    with pytest.raises(KeinRecht):
        einrichtung.einrichtung_starten(leser, a.projekt)
    assert a.schein.anfragen == [] and not ProcrastinateJob.objects.exists()


def test_nur_post(a: Aufbau) -> None:
    assert a.admin.get(f"/p/{a.projekt.kurz}/einrichtung/einrichten/").status_code == 405


# --- Forgejo-Verbindung umhängen (A488) ----------------------------------------------------------


def test_umhaengen_leert_eingerichtet_am(a: Aufbau) -> None:
    Projekt.objects.filter(pk=a.projekt.pk).update(eingerichtet_am=timezone.now())
    neu = forgejo_verbindung()
    antwort = a.admin.post(
        f"/p/{a.projekt.kurz}/einrichtung/verbindungen/", {"verbindungen-forgejo": neu.pk}
    )
    assert antwort.status_code == 302
    a.projekt.refresh_from_db()
    assert a.projekt.forgejo == neu and a.projekt.eingerichtet_am is None


def test_umhaengen_nur_auf_forgejo(a: Aufbau) -> None:
    alt = a.projekt.forgejo
    antwort = a.admin.post(
        f"/p/{a.projekt.kurz}/einrichtung/verbindungen/",
        {"verbindungen-forgejo": a.projekt.sandbox_id},
    )
    assert antwort.status_code == 200
    a.projekt.refresh_from_db()
    assert a.projekt.forgejo == alt


def test_umhaengen_eindeutig_als_feldfehler(a: Aufbau) -> None:
    neu = forgejo_verbindung()
    fabrik.projekt(
        forgejo=neu, repo_besitzer=a.projekt.repo_besitzer, repo_name=a.projekt.repo_name
    )
    antwort = a.admin.post(
        f"/p/{a.projekt.kurz}/einrichtung/verbindungen/",
        {"verbindungen-forgejo": neu.pk},
        HTTP_HX_REQUEST="true",
    )
    text = antwort.content.decode()
    assert "dieses Repository" in text
    a.projekt.refresh_from_db()
    assert a.projekt.forgejo != neu


@pytest.mark.parametrize("was", ["aktiv", "pausiert", "outbox"])
def test_umhaengen_nicht_bei_laufender_arbeit(a: Aufbau, was: str) -> None:
    from schwabencode_web.forgejo.models import Outbox

    if was == "outbox":
        Outbox.objects.create(
            projekt=a.projekt,
            epic=fabrik.epic(projekt=a.projekt),
            aktion="kommentar_anlegen",
            nutzlast={},
            schluessel="umhaengen-test",
            folge=1,
            naechster_versuch_am=timezone.now(),
        )
    else:
        fabrik.aufgabe(projekt=a.projekt, zustand=was)
    alt, neu = a.projekt.forgejo, forgejo_verbindung()
    antwort = a.admin.post(
        f"/p/{a.projekt.kurz}/einrichtung/verbindungen/",
        {"verbindungen-forgejo": neu.pk},
        HTTP_HX_REQUEST="true",
    )
    assert "Outbox leer" in antwort.content.decode()
    a.projekt.refresh_from_db()
    assert a.projekt.forgejo == alt


# --- Einrichten als Job (A455 bis A458) --------------------------------------------------------

EINRICHTEN = "/p/{}/einrichtung/einrichten/"


def test_job_in_der_warteschlange_standard_mit_sperre_je_projekt(a: Aufbau) -> None:
    assert tasks.einrichten.queue == "standard"
    lauf = einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    job = ProcrastinateJob.objects.get(id=lauf.job_id)
    sperre = f"projekt-einrichten-{a.projekt.pk}"
    assert (job.queue_name, job.lock, job.queueing_lock) == ("standard", sperre, sperre)
    assert job.args == {"lauf_id": lauf.pk} and lauf.zustand == "wartet"
    assert a.schein.anfragen == []  # die Anfrage selbst prüft nichts


def test_zweiter_start_waehrend_des_laufs_wird_abgelehnt(a: Aufbau) -> None:
    assert a.admin.post(EINRICHTEN.format(a.projekt.kurz)).status_code == 302
    zweiter = a.admin.post(EINRICHTEN.format(a.projekt.kurz))
    assert zweiter.status_code == 200 and "läuft bereits" in zweiter.content.decode()
    assert ProcrastinateJob.objects.filter(task_name="projekte.einrichten").count() == 1
    with pytest.raises(einrichtung.EinrichtungLaeuft):
        einrichtung.einrichtung_starten(a.nutzer, a.projekt)


def test_zweiter_start_auch_waehrend_der_job_laeuft(a: Aufbau) -> None:
    """Die Einreihungssperre gilt nur für wartende Jobs; einen laufenden erkennt der Lauf."""
    lauf = einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    lauf.zustand = "laeuft"
    lauf.save()
    with connection.cursor() as c:  # wie der Worker beim Abholen
        c.execute("UPDATE procrastinate_jobs SET status = 'doing' WHERE id = %s", [lauf.job_id])
    with pytest.raises(einrichtung.EinrichtungLaeuft):
        einrichtung.einrichtung_starten(a.nutzer, a.projekt)


def test_htmx_start_liefert_den_abschnitt_mit_nachladen(a: Aufbau) -> None:
    antwort = a.admin.post(EINRICHTEN.format(a.projekt.kurz), HTTP_HX_REQUEST="true")
    text = antwort.content.decode()
    assert antwort.status_code == 200 and text.startswith('<section id="einrichten"')
    assert 'hx-trigger="every 2s"' in text and "einrichten/stand/" in text
    assert "ausstehend: 2 " in text and "Stand neu laden" in text


def test_stand_ohne_nachladen_nach_dem_lauf(a: Aufbau) -> None:
    _lauf(a)
    text = a.admin.get(f"/p/{a.projekt.kurz}/einrichtung/einrichten/stand/").content.decode()
    assert "hx-trigger" not in text and "beendet" in text and "ausstehend" not in text
    assert text.count("bestanden") == 9


def test_fortschritt_wird_nach_jedem_schritt_gespeichert(
    a: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ein Abbruch mitten im Lauf (Worker beendet) lässt die Zeilen bis dahin und `laeuft`."""

    def beenden(z: git.GitZugang) -> dict[str, str]:
        raise KeyboardInterrupt  # kein Exception: wie ein beendeter Prozess

    monkeypatch.setattr(verbindungen.werkzeuge, "git_fern_pruefen", beenden)
    einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    job = ProcrastinateJob.objects.get(task_name="projekte.einrichten")
    with pytest.raises(KeyboardInterrupt):
        tasks.einrichten(**job.args)
    lauf = Einrichtungslauf.objects.get(pk=job.args["lauf_id"])
    assert lauf.zustand == "laeuft"
    assert [z["schritt"][0] for z in lauf.zeilen] == ["1", "2", "2", "3", "4"]


def test_lauf_mit_totem_job_blockiert_nicht_und_heisst_abgebrochen(a: Aufbau) -> None:
    lauf = einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    lauf.zustand = "laeuft"
    lauf.save()
    tasks.app.job_manager.cancel_job_by_id(lauf.job_id)  # etwa von B5 zurückgeholt
    text = a.admin.get(f"/p/{a.projekt.kurz}/einrichtung/").content.decode()
    assert "abgebrochen" in text and "hx-trigger" not in text
    assert einrichtung.einrichtung_starten(a.nutzer, a.projekt).job_id != lauf.job_id


def test_recht_wird_im_job_erneut_geprueft(a: Aufbau) -> None:
    einrichtung.einrichtung_starten(a.nutzer, a.projekt)
    Rolle.objects.filter(projekt=a.projekt, nutzer=a.nutzer).update(rolle="leser")
    lauf = _job()
    assert [(z["schritt"], z["ok"]) for z in lauf.zeilen] == [("Recht", False)]
    assert a.schein.anfragen == [] and a.werkzeuge.aufrufe == []


def test_unerwarteter_fehler_beendet_den_lauf_ohne_repo_text(
    a: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    a.abfrage.ergebnis = False
    chef = fabrik.nutzer(ist_instanz_admin=True)

    def kaputt(e: Any, projekt: Projekt) -> None:
        raise RuntimeError("geheimer_repo_text")

    monkeypatch.setattr(einrichtung, "_pruefen", kaputt)
    einrichtung.einrichtung_starten(chef, a.projekt)
    job = ProcrastinateJob.objects.get(task_name="projekte.einrichten")
    with pytest.raises(RuntimeError):
        tasks.einrichten(**job.args)
    lauf = Einrichtungslauf.objects.get(pk=job.args["lauf_id"])
    assert lauf.zustand == "beendet" and "geheimer_repo_text" not in str(lauf.zeilen)


def test_betrachter_ohne_sicht_sieht_keine_einzelheiten_des_starters(a: Aufbau) -> None:
    """Der Lauf eines Starters mit Sicht; ein Betrachter ohne Sicht (A457)."""
    a.werkzeuge.dateien[".schwabencode/projekt.toml"] = "[projekt]\n[geheime_tabelle_xy]\n"
    _lauf(a)
    a.abfrage.ergebnis = False
    cache.clear()
    chef = angemeldet(fabrik.nutzer(ist_instanz_admin=True))
    text = chef.get(f"/p/{a.projekt.kurz}/einrichtung/").content.decode()
    assert "geheime_tabelle_xy" not in text and "Einzelheiten nur mit Leserecht" in text
    assert "gescheitert: 6 projekt.toml" in text
    a.abfrage.ergebnis = True
    cache.clear()
    assert "geheime_tabelle_xy" in a.admin.get(f"/p/{a.projekt.kurz}/einrichtung/").content.decode()


def test_stand_nur_mit_recht(a: Aufbau) -> None:
    leser = fabrik.nutzer()
    Rolle.objects.create(projekt=a.projekt, nutzer=leser, rolle="leitung")
    adresse = f"/p/{a.projekt.kurz}/einrichtung/einrichten/stand/"
    assert angemeldet(leser).get(adresse).status_code == 403
