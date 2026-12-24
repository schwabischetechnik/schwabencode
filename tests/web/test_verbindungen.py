# SPDX-License-Identifier: EUPL-1.2
"""Verbindungen (`/instanz/verbindungen/`, 09 §4; 02 §2 „Inhalt je Art“; 04 §7, §8; 07 §3).

Tabelle „Inhalt je Art“: je Art die Felder mit Pflicht und Vorgabe. Geheimnisse werden nie
angezeigt, nur „gesetzt“ oder „leer“. Netz-Werkzeuge sind Scheine; keine Anfrage verlässt den
Prozess (A487).
"""

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from django.test import Client
from django.utils import timezone

from schwabencode_kern import ssh
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.forgejo.models import Ratenstand
from schwabencode_web.projekte import verbindungen
from schwabencode_web.projekte.geheimnisse import entschluesseln, verschluesseln
from schwabencode_web.projekte.models import Verbindung
from schwabencode_web.rechte import KeinRecht
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.forgejo_schein import ScheinForgejo
from tests.hilfen.kuerzstellen import SCHLUESSEL_TEXT
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_seiten import angemeldet

pytestmark = pytest.mark.db

TABELLE = zeilen("02-datenmodell.md", "### Verbindung")
INHALT = zeilen("02-datenmodell.md", "### Verbindung", nr=2)  # „Inhalt je Art“
BOT = "schwabencode-bot"
KOMMENTAR = "kommentar-wert-zum-test"
CODE = "code-wert-zum-test"
HOSTZEILE = (
    "sandbox.example.org ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBeispielBeispielBeispielBeispiel123"
)


@dataclass
class ScheinSsh:
    """Schein für `werkzeuge.ssh_befehle` und `werkzeuge.hostschluessel`."""

    ergebnisse: list[Befehlsergebnis] = field(default_factory=list)
    aufrufe: list[tuple[ssh.SshVerbindung, list[list[str]]]] = field(default_factory=list)
    zeilen: list[str] = field(default_factory=lambda: [HOSTZEILE])

    def befehle(self, v: ssh.SshVerbindung, befehle: Any) -> list[Befehlsergebnis]:
        self.aufrufe.append((v, [list(b) for b in befehle]))
        return self.ergebnisse or [Befehlsergebnis(0, "", 5, False)]

    def hostschluessel(self, host: str, port: int) -> list[str]:
        return self.zeilen


@pytest.fixture
def schein(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinForgejo:
    s = ScheinForgejo()
    s.wenn("GET", "/version", lambda r: httpx.Response(200, json={"version": "11.0"}))
    s.wenn("GET", "/user", lambda r: httpx.Response(200, json={"login": BOT}))
    uhr = FestUhr()
    uhr.zeit = timezone.now()
    monkeypatch.setattr(
        verbindungen.werkzeuge,
        "forgejo",
        lambda v: forgejo_dienste.forgejo_fuer(v, uhr=uhr, transport=s.transport()),
    )
    return s


@pytest.fixture
def schein_ssh(monkeypatch: pytest.MonkeyPatch) -> ScheinSsh:
    s = ScheinSsh()
    monkeypatch.setattr(verbindungen.werkzeuge, "ssh_befehle", s.befehle)
    monkeypatch.setattr(verbindungen.werkzeuge, "hostschluessel", s.hostschluessel)
    return s


@pytest.fixture
def admin(db: None) -> Client:
    return angemeldet(fabrik.nutzer("chefin", ist_instanz_admin=True))


def _forgejo_daten(**werte: str) -> dict[str, str]:
    return {
        "name": "Werkstatt-Forgejo",
        "basis_url": "https://forgejo.example.org",
        "bot_name": BOT,
        "kommentar_token": KOMMENTAR,
        "code_token": CODE,
    } | werte


def _anlegen(client: Client, art: str, daten: dict[str, str]) -> Any:
    return client.post(f"/instanz/verbindungen/neu/{art}/", daten)


def _forgejo(**einstellungen: Any) -> Verbindung:
    return fabrik.verbindung(
        "forgejo",
        einstellungen={"basis_url": "https://forgejo.example.org", "bot_name": BOT} | einstellungen,
        geheimnisse=verschluesseln({"kommentar_token": KOMMENTAR, "code_token": CODE}),
    )


def _ssh() -> Verbindung:
    return fabrik.verbindung(
        "ssh",
        einstellungen={
            "host": "sandbox.example.org",
            "port": 22,
            "benutzer": "sc",
            "hostschluessel": HOSTZEILE,
        },
        geheimnisse=verschluesseln({"privater_schluessel": SCHLUESSEL_TEXT + "\n"}),
    )


# --- Tabelle „Inhalt je Art“ (02 §2) ---------------------------------------------------------


@pytest.mark.parametrize("zeile", INHALT, ids=[zeile_id(z) for z in INHALT])
def test_felder_je_art_wie_in_02(zeile: Zeile) -> None:
    art = zeile.name
    _, einstellungen, geheimnisse = zeile.zellen
    namen = {f.name for f in verbindungen.FELDER[art]}
    gefunden: set[str] = set()
    for zelle, geheim in ((einstellungen, False), (geheimnisse, True)):
        for teil in re.findall(r"`([a-z_]+)`(?: \(([^)]*)\))?", zelle):
            name, zusatz = teil
            if name in ("json_schema", "json_object", "keiner", "known_hosts", "/v1"):
                continue
            feld = verbindungen.feld(art, name)
            assert feld is not None, f"{art}: {name} fehlt"
            gefunden.add(name)
            assert feld.geheim is geheim, f"{art}: {name} geheim?"
            pflicht = "leer erlaubt" not in zusatz and "Vorgabe" not in zusatz
            assert feld.pflicht is pflicht, f"{art}: {name} Pflicht?"
            if vorgabe := re.search(r"Vorgabe `?([^`),;]+)`?", zusatz):
                assert str(feld.vorgabe) == vorgabe.group(1), f"{art}: {name} Vorgabe"
    assert gefunden == namen, f"{art}: Felder ohne Zeile in 02: {namen - gefunden}"


def test_tabelle_verbindung_hat_die_felder_des_modells() -> None:
    namen = {z.name.strip("`") for z in TABELLE}
    assert {f.name for f in Verbindung._meta.get_fields()} >= namen


# --- Seite und Anlegen -----------------------------------------------------------------------


def test_liste_zeigt_verbindungen_ohne_geheimnisse(admin: Client) -> None:
    _forgejo()
    text = admin.get("/instanz/verbindungen/").content.decode()
    assert "Verbindung anlegen" in text and "forgejo" in text
    assert KOMMENTAR not in text and CODE not in text


@pytest.mark.parametrize("wer", ["fremder", "projekt_admin"])
def test_seite_ohne_recht(db: None, wer: str) -> None:
    nutzer = fabrik.nutzer()
    if wer == "projekt_admin":
        projekt = fabrik.projekt()
        projekt.rollen.create(nutzer=nutzer, rolle="admin")
    assert angemeldet(nutzer).get("/instanz/verbindungen/").status_code == 403
    assert (
        angemeldet(nutzer).post("/instanz/verbindungen/neu/forgejo/", _forgejo_daten()).status_code
        == 403
    )
    assert not Verbindung.objects.filter(name="Werkstatt-Forgejo").exists()


def test_forgejo_anlegen_mit_vorgaben(admin: Client) -> None:
    antwort = _anlegen(admin, "forgejo", _forgejo_daten())
    v = Verbindung.objects.get(name="Werkstatt-Forgejo")
    assert antwort.status_code == 302 and antwort["Location"] == f"/instanz/verbindungen/{v.pk}/"
    assert v.art == "forgejo"
    assert v.einstellungen == {
        "basis_url": "https://forgejo.example.org",
        "proxy_url": "",
        "anfragen_je_sekunde": 2.0,
        "stoss": 5,
        "zeitlimit_s": 30.0,
        "bot_name": BOT,
    }
    assert entschluesseln(v.geheimnisse) == {
        "kommentar_token": KOMMENTAR,
        "code_token": CODE,
        "client_zertifikat_pem": "",
        "client_schluessel_pem": "",
        "ca_pem": "",
    }


def test_pflicht_geheimnis_fehlt_beim_anlegen(admin: Client) -> None:
    antwort = _anlegen(admin, "forgejo", _forgejo_daten(code_token=""))
    assert antwort.status_code == 200
    assert "Dieses Feld ist zwingend erforderlich." in antwort.content.decode()
    assert not Verbindung.objects.exists()


def test_ssh_anlegen_schluessel_mehrzeilig(admin: Client) -> None:
    daten = {
        "name": "Sandbox",
        "host": "sandbox.example.org",
        "benutzer": "sc",
        "hostschluessel": HOSTZEILE,
        "privater_schluessel": SCHLUESSEL_TEXT.replace("\n", "\r\n"),
    }
    assert _anlegen(admin, "ssh", daten).status_code == 302
    v = Verbindung.objects.get(name="Sandbox")
    assert v.einstellungen["port"] == 22
    assert entschluesseln(v.geheimnisse)["privater_schluessel"] == SCHLUESSEL_TEXT + "\n"


@pytest.mark.parametrize(
    ("feld", "wert"),
    [("hostschluessel", "eins\nzwei"), ("host", "-oProxyCommand=x"), ("port", "70000")],
)
def test_ssh_ungueltige_angaben(admin: Client, feld: str, wert: str) -> None:
    daten = {
        "name": "Sandbox",
        "host": "sandbox.example.org",
        "port": "22",
        "benutzer": "sc",
        "hostschluessel": HOSTZEILE,
        "privater_schluessel": SCHLUESSEL_TEXT,
    } | {feld: wert}
    assert _anlegen(admin, "ssh", daten).status_code == 200
    assert not Verbindung.objects.exists()


@pytest.mark.parametrize(
    ("proxy", "angelegt"),
    [
        ("", True),
        ("http://proxy.example.org:3128", True),
        ("http://konto:pw@proxy.example.org", False),
    ],
)
def test_proxy_adresse_ohne_zugangsdaten(admin: Client, proxy: str, angelegt: bool) -> None:
    """Die Proxy-Adresse ist kein Geheimfeld: Nutzer und Kennwort darin weist das Formular ab."""
    antwort = _anlegen(admin, "forgejo", _forgejo_daten(proxy_url=proxy))
    assert antwort.status_code == (302 if angelegt else 200)
    assert Verbindung.objects.filter(name="Werkstatt-Forgejo").exists() is angelegt


def test_llm_basis_url_endet_auf_v1(admin: Client) -> None:
    daten = {"name": "KI", "basis_url": "https://ki.example.org/api"}
    assert _anlegen(admin, "llm", daten).status_code == 200
    daten["basis_url"] = "https://ki.example.org/v1"
    assert _anlegen(admin, "llm", daten).status_code == 302
    v = Verbindung.objects.get(name="KI")
    assert v.einstellungen["schema_modus"] == "json_schema"
    assert v.einstellungen["zeitlimit_s"] == 600 and v.einstellungen["gleichzeitig"] == 1
    assert entschluesseln(v.geheimnisse) == {"api_schluessel": ""}


def test_unbekannte_art(admin: Client) -> None:
    assert _anlegen(admin, "ftp", {"name": "x"}).status_code == 404


# --- Ändern ----------------------------------------------------------------------------------


def test_seite_zeigt_gesetzt_und_leer_aber_nie_den_wert(admin: Client) -> None:
    v = _forgejo()
    text = admin.get(f"/instanz/verbindungen/{v.pk}/").content.decode()
    assert KOMMENTAR not in text and CODE not in text
    assert "gesetzt" in text and "leer" in text
    assert 'name="ca_pem_leeren"' in text
    assert 'name="kommentar_token_leeren"' not in text


def test_leeres_geheimnis_bleibt_neues_ersetzt(admin: Client) -> None:
    v = _forgejo()
    daten = _forgejo_daten(name=v.name, kommentar_token="", code_token="neuer-code-wert")
    assert admin.post(f"/instanz/verbindungen/{v.pk}/", daten).status_code == 302
    v.refresh_from_db()
    g = entschluesseln(v.geheimnisse)
    assert g["kommentar_token"] == KOMMENTAR and g["code_token"] == "neuer-code-wert"


def test_leeren_nur_bei_leer_erlaubt(admin: Client) -> None:
    v = _forgejo()
    daten = _forgejo_daten(name=v.name, ca_pem=SCHLUESSEL_TEXT)
    admin.post(f"/instanz/verbindungen/{v.pk}/", daten)
    daten = _forgejo_daten(
        name=v.name,
        kommentar_token="",
        code_token="",
        ca_pem_leeren="on",
        kommentar_token_leeren="on",
    )
    assert admin.post(f"/instanz/verbindungen/{v.pk}/", daten).status_code == 302
    v.refresh_from_db()
    g = entschluesseln(v.geheimnisse)
    assert g["ca_pem"] == "" and g["kommentar_token"] == KOMMENTAR


def test_art_bleibt_fest(admin: Client) -> None:
    v = _forgejo()
    admin.post(f"/instanz/verbindungen/{v.pk}/", _forgejo_daten(name=v.name, art="ssh"))
    v.refresh_from_db()
    assert v.art == "forgejo"


def test_name_eindeutig(admin: Client) -> None:
    _forgejo(bot_name=BOT)
    vorhanden = Verbindung.objects.get()
    antwort = _anlegen(admin, "forgejo", _forgejo_daten(name=vorhanden.name))
    assert antwort.status_code == 200
    assert Verbindung.objects.count() == 1


def test_dienst_prueft_das_recht_selbst(db: None) -> None:
    with pytest.raises(KeinRecht):
        verbindungen.verbindung_anlegen(fabrik.nutzer(), "forgejo", _forgejo_daten())
    v = _forgejo()
    with pytest.raises(KeinRecht):
        verbindungen.sperre_aufheben(fabrik.nutzer(), v)
    with pytest.raises(KeinRecht):
        verbindungen.verbindung_testen(fabrik.nutzer(), v)


# --- Verbindung testen (04 §8 Schritte 1–2, 07 §3) -------------------------------------------


def test_forgejo_testen_alles_gruen(admin: Client, schein: ScheinForgejo) -> None:
    v = _forgejo()
    antwort = admin.post(f"/instanz/verbindungen/{v.pk}/testen/")
    assert antwort.status_code == 200
    text = antwort.content.decode()
    assert text.count("bestanden") == 3
    assert schein.pfade() == ["GET /version", "GET /user", "GET /user"]
    kopf = [r.headers.get("authorization") for r in schein.anfragen]
    assert kopf == [None, f"token {KOMMENTAR}", f"token {CODE}"]
    v.refresh_from_db()
    assert v.zuletzt_geprueft_am is not None
    assert "Fehler" not in v.zuletzt_geprueft_ergebnis


def test_forgejo_testen_falscher_bot_name(admin: Client, schein: ScheinForgejo) -> None:
    v = _forgejo(bot_name="anderer-bot")
    text = admin.post(f"/instanz/verbindungen/{v.pk}/testen/").content.decode()
    assert "anderer-bot" in text and "gescheitert" in text
    assert schein.pfade() == ["GET /version", "GET /user"]
    v.refresh_from_db()
    assert "Fehler" in v.zuletzt_geprueft_ergebnis


def test_forgejo_testen_bricht_beim_ersten_fehler_ab(admin: Client, schein: ScheinForgejo) -> None:
    schein.regeln.insert(0, lambda r: httpx.Response(503, json={}))
    v = _forgejo()
    admin.post(f"/instanz/verbindungen/{v.pk}/testen/")
    assert schein.pfade() == ["GET /version"]


def test_forgejo_testen_mit_kaputten_geheimnissen(admin: Client, schein: ScheinForgejo) -> None:
    v = fabrik.verbindung("forgejo", einstellungen={"basis_url": "https://x.example.org"})
    antwort = admin.post(f"/instanz/verbindungen/{v.pk}/testen/")
    assert antwort.status_code == 200 and "gescheitert" in antwort.content.decode()
    assert schein.anfragen == []


def test_ssh_testen(admin: Client, schein_ssh: ScheinSsh) -> None:
    v = _ssh()
    assert "bestanden" in admin.post(f"/instanz/verbindungen/{v.pk}/testen/").content.decode()
    verbindung, befehle = schein_ssh.aufrufe[0]
    assert verbindung.host == "sandbox.example.org" and verbindung.hostschluessel == HOSTZEILE
    assert befehle == []
    schein_ssh.ergebnisse = [Befehlsergebnis(255, "Host key verification failed.", 5, False)]
    text = admin.post(f"/instanz/verbindungen/{v.pk}/testen/").content.decode()
    assert "Host key verification failed." in text


def test_llm_hat_keine_testschaltflaeche(admin: Client) -> None:
    v = fabrik.verbindung("llm", einstellungen={"basis_url": "https://ki.example.org/v1"})
    text = admin.get(f"/instanz/verbindungen/{v.pk}/").content.decode()
    assert "Verbindung testen" not in text
    assert admin.post(f"/instanz/verbindungen/{v.pk}/testen/").status_code == 404


# --- Hostschlüssel (07 §3) ----------------------------------------------------------------------


def test_hostschluessel_abrufen_und_uebernehmen(admin: Client, schein_ssh: ScheinSsh) -> None:
    v = _ssh()
    neu = HOSTZEILE.replace("Beispiel1", "Beispiel2")
    schein_ssh.zeilen = [neu]
    text = admin.post(f"/instanz/verbindungen/{v.pk}/hostschluessel/").content.decode()
    assert neu in text and "SHA256:" in text
    v.refresh_from_db()
    assert v.einstellungen["hostschluessel"] == HOSTZEILE  # erst nach Bestätigung
    admin.post(f"/instanz/verbindungen/{v.pk}/hostschluessel/uebernehmen/", {"zeile": neu})
    v.refresh_from_db()
    assert v.einstellungen["hostschluessel"] == neu


def test_hostschluessel_nur_bei_ssh(admin: Client, schein_ssh: ScheinSsh) -> None:
    v = _forgejo()
    assert admin.post(f"/instanz/verbindungen/{v.pk}/hostschluessel/").status_code == 404


# --- Sperre (04 §7) ----------------------------------------------------------------------------


def test_sperre_anzeigen_und_aufheben(admin: Client) -> None:
    v = _forgejo()
    bis = timezone.now() + timedelta(minutes=30)
    Ratenstand.objects.create(
        verbindung=v,
        marken=5,
        zuletzt_am=timezone.now(),
        gesperrt_bis=bis,
        ablehnungen_in_folge=3,
        sperrstufe=2,
    )
    text = admin.get("/instanz/verbindungen/").content.decode()
    assert "gesperrt bis" in text
    text = admin.get(f"/instanz/verbindungen/{v.pk}/").content.decode()
    assert "Sperre aufheben" in text
    assert admin.post(f"/instanz/verbindungen/{v.pk}/sperre-aufheben/").status_code == 302
    zeile = Ratenstand.objects.get(verbindung=v)
    assert zeile.gesperrt_bis is None
    assert zeile.ablehnungen_in_folge == 0
    assert zeile.sperrstufe == 2


def test_ohne_sperre_keine_schaltflaeche(admin: Client) -> None:
    v = _forgejo()
    assert "Sperre aufheben" not in admin.get(f"/instanz/verbindungen/{v.pk}/").content.decode()
