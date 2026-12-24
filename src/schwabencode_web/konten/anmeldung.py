# SPDX-License-Identifier: EUPL-1.2
"""Anmeldung über Forgejo (E24, 09 §1, 04 §1) und die Repo-Abfrage der Sichtbarkeit (09 §2).

Der OAuth2-Ablauf mit PKCE ist hier selbst umgesetzt, ohne Fremdbibliothek. Alle Anfragen an
Forgejo gehen über den Client der Anmeldung (`forgejo.client_bauen_anmeldung`, Eimer und
Schutzschalter der Zeile `Ratenstand` ohne Verbindung). Das Token des Nutzers liegt nur
verschlüsselt in der Datenbank (`geheimnisse.py`); eine Erneuerung im Hintergrund gibt es nicht.
"""

import logging
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from schwabencode_kern import forgejo
from schwabencode_web import sichtbarkeit
from schwabencode_web.forgejo.dienste import SystemUhr, anmeldung_fuer
from schwabencode_web.konten import bremse
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.geheimnisse import oauth_token_lesen, verschluesseln
from schwabencode_web.projekte.models import Projekt

logger = logging.getLogger(__name__)

SITZUNG = "sc_oauth"
# Schlüssel der Advisory-Sperre: Nur eine Anmeldung zugleich prüft „erster Nutzer der Instanz“.
SPERRE_ERSTER_NUTZER = 0x5C0A_0001
# So lange gilt ein `state` nach dem Beginn der Anmeldung (A490).
STATE_GUELTIG = timedelta(minutes=10)


def _standard_client() -> forgejo.Forgejo:
    return anmeldung_fuer(SystemUhr())


# Austauschbar für Tests (Schein-Transport); im Betrieb der Client aus `SC_OAUTH_*`.
client_fabrik: Callable[[], forgejo.Forgejo] = _standard_client


class AnmeldungGescheitert(Exception):
    """Forgejo hat die Anmeldung nicht bestätigt. `status` ist der HTTP-Status der Seite."""

    def __init__(self, text: str, status: int) -> None:
        super().__init__(text)
        self.status = status


class KontoInaktiv(Exception):
    """Das Konto ist in der Anwendung deaktiviert (09 §4 „Nutzer“)."""


@dataclass(frozen=True)
class Beginn:
    """Was die Sitzung zwischen Weiterleitung und Rückkehr hält."""

    state: str
    quelle: str  # PKCE code_verifier
    weiter: str
    beginn: float  # Zeitpunkt als Unix-Zeit; der `state` gilt `STATE_GUELTIG` lang (A490)

    def als_sitzung(self) -> dict[str, str | float]:
        return {
            "state": self.state,
            "quelle": self.quelle,
            "weiter": self.weiter,
            "beginn": self.beginn,
        }


def beginnen(weiter: str, jetzt: datetime) -> Beginn:
    return Beginn(secrets.token_urlsafe(32), secrets.token_urlsafe(64), weiter, jetzt.timestamp())


def rueckkehr_adresse() -> str:
    return settings.SC_BASIS_URL.rstrip("/") + "/anmelden/rueckkehr/"


def weiterleitung(beginn: Beginn) -> str:
    return forgejo.anmelde_adresse(
        beginn.state,
        forgejo.pruefwert(beginn.quelle),
        client_id=settings.SC_OAUTH_CLIENT_ID,
        rueckkehr=rueckkehr_adresse(),
    )


def state_passt(gemerkt: Mapping[str, Any] | None, state: str, jetzt: datetime) -> bool:
    """Der `state` aus der eigenen Sitzung, gleich und nicht älter als `STATE_GUELTIG`."""
    erwartet = str((gemerkt or {}).get("state") or "")
    beginn = (gemerkt or {}).get("beginn")
    if not isinstance(beginn, int | float) or isinstance(beginn, bool):
        return False
    if not 0 <= jetzt.timestamp() - beginn <= STATE_GUELTIG.total_seconds():
        return False
    return bool(erwartet) and secrets.compare_digest(erwartet.encode(), state.encode())


def _ablauf(daten: Mapping[str, Any], jetzt: datetime) -> datetime | None:
    sekunden = daten.get("expires_in")
    if isinstance(sekunden, int) and not isinstance(sekunden, bool) and sekunden > 0:
        return jetzt + timedelta(seconds=sekunden)
    return None


def _nutzer_speichern(daten: Mapping[str, Any], token: str, ablauf: datetime | None) -> Nutzer:
    """Legt den Nutzer aus den Forgejo-Daten an oder aktualisiert ihn (09 §1). Der allererste
    Nutzer der Instanz wird Instanz-Admin; die Advisory-Sperre schließt zwei gleichzeitige erste
    Anmeldungen aus (A486)."""
    forgejo_id = int(daten["id"])
    login = str(daten["login"])
    werte: dict[str, Any] = {
        "username": login,
        "anzeigename": str(daten.get("full_name") or "").strip() or login,
        "email": str(daten.get("email") or ""),
        "oauth_token": verschluesseln({"token": token}),
        "oauth_token_ablauf": ablauf,
    }
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", [SPERRE_ERSTER_NUTZER])
        nutzer = Nutzer.objects.select_for_update().filter(forgejo_id=forgejo_id).first()
        if nutzer is None:
            erster = not Nutzer.objects.exists()
            return Nutzer.objects.create_user(
                forgejo_id=forgejo_id, ist_instanz_admin=erster, **werte
            )
        if not nutzer.is_active:
            raise KontoInaktiv(login)
        for feld, wert in werte.items():
            setattr(nutzer, feld, wert)
        nutzer.save(update_fields=[*werte, "geaendert_am"])
        return nutzer


def abschliessen(gemerkt: Mapping[str, Any], code: str, adresse: str) -> Nutzer:
    """Code-Tausch, Abfrage des Nutzers, Anlegen oder Aktualisieren (09 §1, 04 §1).

    Vor dem Tausch steht die Bremse (A490): Ist eine ihrer Grenzen für `adresse` erreicht, geht
    keine Anfrage an Forgejo."""
    versuch = bremse.versuch_beginnen(adresse, timezone.now())
    if versuch is None:
        raise AnmeldungGescheitert(
            "Zu viele Anmeldeversuche. Bitte in einigen Minuten erneut versuchen.", 429
        )
    try:
        f = client_fabrik()
        antwort = f.token_tauschen(
            code,
            str(gemerkt["quelle"]),
            settings.SC_OAUTH_CLIENT_ID,
            settings.SC_OAUTH_CLIENT_SECRET,
            rueckkehr_adresse(),
        )
        token = antwort.get("access_token") if isinstance(antwort, dict) else None
        if not isinstance(token, str) or not token:
            raise AnmeldungGescheitert("Forgejo hat kein Token geliefert.", 502)
        bremse.versuch_gelungen(versuch)
        daten = f.anmelde_nutzer(token)
        if not isinstance(daten, dict):
            raise AnmeldungGescheitert("Forgejo hat keinen Nutzer geliefert.", 502)
        return _nutzer_speichern(daten, token, _ablauf(antwort, timezone.now()))
    except (AnmeldungGescheitert, KontoInaktiv):
        raise
    except forgejo.Gesperrt as e:
        raise AnmeldungGescheitert("Anmeldung vorübergehend gesperrt.", 503) from e
    except forgejo.ForgejoFehler as e:
        logger.warning("Anmeldung gescheitert: %s", type(e).__name__)
        raise AnmeldungGescheitert("Forgejo hat die Anmeldung nicht bestätigt.", 502) from e
    except Exception as e:  # Zertifikat, Antwort ohne Pflichtfeld: protokolliert, nie ein 500
        logger.exception("Anmeldung gescheitert")
        raise AnmeldungGescheitert("Forgejo hat die Anmeldung nicht bestätigt.", 502) from e


# --- Anschluss der Sichtbarkeit (09 §2, A473) -----------------------------------------------------


def nutzer_token(nutzer: Nutzer) -> str:
    """Das entschlüsselte OAuth-Token, gelesen über die Ausnahme A1 (01 §8) aus der Datenbank. Fehlt
    es oder ist es unlesbar: neu anmelden (09 §1)."""
    try:
        token = oauth_token_lesen(nutzer.pk)
    except Exception as e:
        raise sichtbarkeit.TokenUngueltig("Token nicht lesbar") from e
    if not isinstance(token, str) or not token:
        raise sichtbarkeit.TokenUngueltig("Kein Token gespeichert")
    return token


def leserecht_ueber_forgejo(nutzer: Nutzer, projekt: Projekt) -> bool:
    """Bedingung 2: `GET /repos/{o}/{r}` mit dem Token des Nutzers (09 §2, A427)."""
    token = nutzer_token(nutzer)
    repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
    try:
        return client_fabrik().leserecht(repo, token)
    except forgejo.TokenUngueltig as e:
        raise sichtbarkeit.TokenUngueltig(str(e)) from e
    except forgejo.ForgejoFehler as e:
        raise sichtbarkeit.AbfrageFehler(f"{type(e).__name__}: {e}") from e
    except Exception as e:  # etwa ein nicht ladbares Zertifikat: wie ein Netzfehler
        logger.exception("Repo-Abfrage der Sichtbarkeit gescheitert")
        raise sichtbarkeit.AbfrageFehler(type(e).__name__) from e


def anmelde_instanz(projekt: Projekt) -> bool:
    """E27: Liegt das Projekt auf der Anmelde-Instanz? Ohne `basis_url` gilt die strengere Regel."""
    einstellungen = projekt.forgejo.einstellungen or {}
    basis = str(einstellungen.get("basis_url") or "").strip()
    return True if not basis else forgejo.auf_anmelde_instanz(basis)
