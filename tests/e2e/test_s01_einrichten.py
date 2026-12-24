"""S01 Projekt einrichten (12 §4, plan-w5c-2 §3.2 mit §9 Befunde 13 und 21).

anna meldet sich über die echte OAuth-Anwendung des Test-Forgejo an und wird als erster Nutzer
Instanz-Admin. Danach legt sie über die Seiten die Forgejo- und die SSH-Verbindung an, testet
beide, richtet `werkstatt/testprojekt` ein und versucht dasselbe mit `werkstatt/leer`, dem die
`projekt.toml` fehlt.

Zusatz W5 (Prüfpunkt „Organisations-Etiketten fremder Herkunft“, Abschlussliste W5): anna ist
Besitzerin von werkstatt (werkzeuge/forgejo_einrichten.py) und legt vor der Einrichtung ein
Etikett der Organisation an. Die Einrichtung scheitert daran nicht. Gemessen wird auch, dass
`GET /repos/…/labels` das Org-Etikett nicht liefert. OFFEN (zweiter Teil des Prüfpunkts, kommt mit
S07 nach K10): ein Org-Etikett an einem geführten Issue, mit fremdem und mit verwaltetem Namen,
durch die Etiketten-Korrektur des Abgleichs.
"""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from django.test import Client

from schwabencode_kern import forgejo
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Einrichtungslauf, Verbindung
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ORGANISATION,
    TlsWeiterleitung,
    einrichten,
    etiketten_im_repo,
    forgejo_als,
    jobs_aufraeumen,
    neues_kurz,
    oauth_anmelden,
    projekt_anlegen,
    ssh_zaehlung,
    tls_weiterleitung,
    verbindung_testen,
    verbindungen_anlegen,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

# Wörtlich aus projekte/einrichtung.py (`_schritte_1_bis_4` Schritt 4: Meldung „<n> angelegt“,
# bei 0 leer; `_schritte_5_und_6` Schritt 6).
SCHRITT_4 = "4 Etiketten lesen und fehlende anlegen"
SCHRITT_6 = "6 projekt.toml vom Hauptzweig lesen und prüfen"
TOML_FEHLT = ".schwabencode/projekt.toml fehlt auf dem Hauptzweig"


def _zeilen(kurz: str) -> list[dict[str, Any]]:
    lauf = Einrichtungslauf.objects.get(projekt__kurz=kurz)
    return list(lauf.zeilen)


def _alle_schritte_bestanden(zeilen: list[dict[str, Any]]) -> bool:
    """Jede Zeile bestanden, und die Schritte 1 bis 8 (04 §8) kommen alle vor; Schritt 2 hat
    zwei Zeilen, je Schlüssel eine."""
    nummern = {int(str(z["schritt"]).split(" ", 1)[0]) for z in zeilen}
    return nummern == set(range(1, 9)) and all(z["ok"] for z in zeilen)


@pytest.fixture
def org_etikett(werte: dict[str, Any]) -> Iterator[dict[str, Any]]:  # noqa: F811
    """Ein Etikett der Organisation werkstatt, angelegt von anna (Besitzerin). Danach wird es
    wieder gelöscht: Es gilt für alle Repos der Organisation, auch in anderen Tests. Reste eines
    hart abgebrochenen Laufs (`org-fremd-…`) werden vorher entfernt: Das Test-Forgejo lebt bis
    `runter`."""
    daten = {"name": f"org-fremd-{uuid.uuid4().hex[:8]}", "color": "#5a5a5a"}
    with forgejo_als("anna", werte) as f:
        liste = f.get(f"/orgs/{ORGANISATION}/labels", params={"limit": 50})
        assert liste.status_code == 200, liste.status_code
        for alt in liste.json():
            if str(alt.get("name", "")).startswith("org-fremd-"):
                weg = f.delete(f"/orgs/{ORGANISATION}/labels/{alt['id']}")
                assert weg.status_code in (204, 404), weg.status_code
        antwort = f.post(f"/orgs/{ORGANISATION}/labels", json=daten)
        assert antwort.status_code == 201, f"Org-Etikett: {antwort.status_code} {antwort.text}"
        etikett = antwort.json()
    yield etikett
    with forgejo_als("anna", werte) as f:
        weg = f.delete(f"/orgs/{ORGANISATION}/labels/{etikett['id']}")
        assert weg.status_code == 204, weg.status_code


def test_S01_projekt_einrichten(
    settings: Any,
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    org_etikett: dict[str, Any],
) -> None:
    oauth = werte["oauth"]
    settings.SC_OAUTH_CLIENT_ID = oauth["client_id"]
    settings.SC_OAUTH_CLIENT_SECRET = oauth["client_secret"]

    # --- Anmeldung: echte OAuth-Anwendung, erste Anmeldung der Instanz ---
    assert not Nutzer.objects.exists(), "S01 prüft die erste Anmeldung einer leeren Instanz"
    anna = Client()
    antwort = oauth_anmelden(anna, "anna", werte)
    assert antwort.status_code == 302 and antwort["Location"] == "/", antwort.status_code
    nutzer = Nutzer.objects.get(pk=anna.session["_auth_user_id"])
    assert nutzer.username == "anna"
    assert nutzer.forgejo_id == werte["nutzer"]["anna"]["id"]
    assert nutzer.ist_instanz_admin, "die erste Anmeldung macht anna zur Instanz-Admin (J14)"
    assert nutzer.oauth_token, "das Token der Anmeldung liegt verschlüsselt vor"
    assert anna.get("/instanz/verbindungen/").status_code == 200

    # --- Verbindungen anlegen und testen (über die Seiten, als anna) ---
    w, ca_pem = tls_weiterleitung
    kurz = neues_kurz()
    v = verbindungen_anlegen(anna, werte, w, ca_pem, kurz)
    for pk in v:
        ergebnis = verbindung_testen(anna, pk)
        gespeichert = Verbindung.objects.get(pk=pk)
        assert gespeichert.zuletzt_geprueft_am is not None
        assert gespeichert.zuletzt_geprueft_ergebnis == ergebnis
        assert "Fehler" not in ergebnis and "bestanden" in ergebnis, ergebnis
    assert w.bytes_hin > 0, "der Forgejo-Test lief über die TLS-Weiterleitung"

    # --- werkstatt/testprojekt einrichten ---
    # Das Forgejo-Volumen lebt über die Läufe, und andere Tests richten dasselbe Repo ein: Welche
    # Etiketten fehlen, steht erst hier fest. Schritt 4 legt genau diese an und nennt ihre Zahl.
    vorher = etiketten_im_repo(werte, f"{ORGANISATION}/testprojekt")
    fehlten = len(set(forgejo.ETIKETT_FARBEN) - vorher)
    projekt_anlegen(anna, werte, v, kurz, "testprojekt")
    projekt = einrichten(anna, kurz)
    zeilen = _zeilen(kurz)
    assert projekt.eingerichtet_am is not None, zeilen
    assert _alle_schritte_bestanden(zeilen), zeilen
    schritt_4 = next(z for z in zeilen if z["schritt"] == SCHRITT_4)
    assert schritt_4["meldung"] == (f"{fehlten} angelegt" if fehlten else ""), (fehlten, schritt_4)
    seite = anna.get(f"/p/{kurz}/einrichtung/").content.decode()
    assert "Das Projekt ist eingerichtet." in seite
    im_repo = etiketten_im_repo(werte, f"{ORGANISATION}/testprojekt")
    fehlend = set(forgejo.ETIKETT_FARBEN) - im_repo
    assert not fehlend, f"Etiketten fehlen in Forgejo: {sorted(fehlend)}"
    # Zusatz W5: Das Org-Etikett bestand während der Einrichtung. Die Etiketten des Repos (04 §2)
    # liefern es nicht, Schritt 4 zählte es also weder mit noch legte er es an.
    assert org_etikett["name"] not in im_repo, sorted(im_repo)
    with forgejo_als("anna", werte) as f:
        org = f.get(f"/orgs/{ORGANISATION}/labels/{org_etikett['id']}")
        assert org.status_code == 200 and org.json()["name"] == org_etikett["name"], org.text

    # --- werkstatt/leer: projekt.toml fehlt, Abbruch in Schritt 6 ---
    kurz_leer = neues_kurz()
    projekt_anlegen(anna, werte, v, kurz_leer, "leer")
    leer = einrichten(anna, kurz_leer)
    assert leer.eingerichtet_am is None
    zeilen = _zeilen(kurz_leer)
    assert zeilen[-1] == {"schritt": SCHRITT_6, "ok": False, "meldung": TOML_FEHLT}, zeilen
    assert all(z["ok"] for z in zeilen[:-1]), zeilen
    assert not Einrichtungslauf.objects.get(projekt=leer).eingerichtet
    seite = anna.get(f"/p/{kurz_leer}/einrichtung/").content.decode()
    assert f"{SCHRITT_6} – {TOML_FEHLT}" in seite
    assert "Vorlage für .schwabencode/projekt.toml" in seite
