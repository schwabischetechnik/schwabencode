# SPDX-License-Identifier: EUPL-1.2
"""Bremse vor dem Code-Tausch der Anmeldung (Entscheidung des Leitstands 12.12.2026, A490).

Eine 400 beim Code-Tausch zählt als Ablehnung für den Schutzschalter (04 §7). Einen gültigen
`state` bekommt jeder, der die Anmeldung beginnt; ohne Bremse könnten Besucher mit falschen Codes
den Schutzschalter auslösen und Forgejo eine Folge von Ablehnungen von der Betriebsadresse sehen.

Gezählt werden Tauschversuche, die nicht gelungen sind (ein Versuch zählt ab dem Eintrag vor der
Anfrage und fällt weg, sobald Forgejo ein Token liefert), je Client-Adresse und für alle zusammen
im `ZEITRAUM`. Ist eine Grenze erreicht, wird nicht getauscht und Forgejo nicht gefragt.

Bekannte Grenze: Ein verteilter Angreifer kann die Anmeldung über die Gesamtgrenze eine Weile
blockieren. Er bringt die Anwendung aber nie dazu, Forgejo in schneller Folge abzuweisende
Anfragen zu senden.
"""

import hashlib
import hmac
import ipaddress
from datetime import datetime, timedelta

from django.conf import settings
from django.db import connection, transaction
from django.http import HttpRequest

from schwabencode_kern import forgejo
from schwabencode_web.konten.models import Anmeldeversuch

ZEITRAUM = timedelta(minutes=5)
GRENZE_JE_ADRESSE = 1
# Unter der Schwelle des Schutzschalters: In einem Zeitraum lösen Besucher ihn nicht aus.
GRENZE_GESAMT = forgejo.ABLEHNUNGEN_BIS_SPERRE - 1
# Schlüssel der Advisory-Sperre: Zählen und Eintragen geschehen für alle Prozesse nacheinander.
SPERRE_BREMSE = 0x5C0A_0002


def _ip(wert: str) -> str | None:
    try:
        return str(ipaddress.ip_address(wert.strip()))
    except ValueError:
        return None


def client_adresse(request: HttpRequest) -> str:
    """`REMOTE_ADDR`, oder der letzte Eintrag des Kopfes aus `SC_PROXY_ADRESSKOPF`.

    Ohne Einstellung wird kein Kopf aus der Anfrage übernommen. Mit Einstellung zählt nur der
    letzte Eintrag, denn ihn hat der vertrauenswürdige Proxy angehängt; die Einträge davor kann
    der Besucher selbst setzen. Ein fehlender oder ungültiger Wert fällt auf `REMOTE_ADDR` zurück.
    """
    direkt = str(request.META.get("REMOTE_ADDR") or "")
    kopf = str(getattr(settings, "SC_PROXY_ADRESSKOPF", "") or "")
    if kopf:
        wert = request.headers.get(kopf, "")
        if wert and (adresse := _ip(wert.split(",")[-1])):
            return adresse
    return direkt


def _kennung(adresse: str) -> str:
    """HMAC der Adresse: Die Tabelle hält keine Adresse im Klartext."""
    schluessel = settings.SECRET_KEY.encode()
    return hmac.new(schluessel, adresse.encode(), hashlib.sha256).hexdigest()


def versuch_beginnen(adresse: str, jetzt: datetime) -> int | None:
    """Trägt einen Tauschversuch ein, wenn beide Grenzen es erlauben, und liefert seine Kennung.
    `None` heißt gebremst: Es darf keine Anfrage an Forgejo gehen."""
    kennung = _kennung(adresse)
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(%s)", [SPERRE_BREMSE])
        Anmeldeversuch.objects.filter(am__lte=jetzt - ZEITRAUM).delete()
        offen = Anmeldeversuch.objects.all()
        if offen.count() >= GRENZE_GESAMT:
            return None
        if offen.filter(adresse=kennung).count() >= GRENZE_JE_ADRESSE:
            return None
        return Anmeldeversuch.objects.create(adresse=kennung, am=jetzt).pk


def versuch_gelungen(kennung: int) -> None:
    """Forgejo hat ein Token geliefert: Der Versuch zählt nicht gegen die Grenzen."""
    Anmeldeversuch.objects.filter(pk=kennung).delete()
