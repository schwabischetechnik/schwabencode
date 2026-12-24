# SPDX-License-Identifier: EUPL-1.2
"""Mein Konto: Kanalformular ohne `kanaele.py` (09 §4, §7, Maske 03-konto; W5d, A638).

Die Felder „aktiv“ und „Zieladresse“ stehen je beim Betreiber aktivem Kanal da, ausgegraut.
Speichern und „Testnachricht senden“ kommen mit B8; ein deutlicher Hinweis sagt das."""

import re
from typing import Any

import pytest

from schwabencode_web.konten.models import Kanaleinstellung
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import bereit, text

pytestmark = pytest.mark.db

HINWEIS = "Speichern und „Testnachricht senden“ folgen mit den Kanälen (Baustufe B8)."


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch, settings: Any) -> Besetzung:
    settings.SC_SMTP_URL = "smtp://absender@localhost:25"
    settings.SC_TELEGRAM_TOKEN = ""
    return bereit(monkeypatch)


def test_kanalformular_ausgegraut_mit_hinweis(b: Besetzung) -> None:
    nutzer = b.nutzer("entwickler")
    Kanaleinstellung.objects.create(
        nutzer=nutzer, kanal="webhook", ziel=b"verschluesselt", aktiv=False
    )
    Kanaleinstellung.objects.create(nutzer=nutzer, kanal="email", ziel=b"auch-geheim", aktiv=True)
    antwort = angemeldet(nutzer).get("/konto/")
    assert antwort.status_code == 200
    inhalt = text(antwort)
    assert HINWEIS in inhalt
    # E-Mail und Webhook sind beim Betreiber aktiv: je ein Feld „aktiv“ und „Zieladresse“.
    assert inhalt.count('name="email-aktiv"') == 1 and inhalt.count('name="webhook-ziel"') == 1
    assert 'name="telegram-aktiv"' not in inhalt
    assert "SC_TELEGRAM_TOKEN" in inhalt
    assert inhalt.count("disabled") >= 4
    # Das Ziel ist verschlüsselt und erscheint nie, auch nicht als Wert des Feldes.
    assert "verschluesselt" not in inhalt and "auch-geheim" not in inhalt
    # Vorbelegt mit der eigenen Einstellung: der Webhook ist inaktiv, die E-Mail aktiv.
    webhook = re.search(r'<input[^>]*name="webhook-aktiv"[^>]*>', inhalt)
    assert webhook is not None and "checked" not in webhook.group(0)
    email = re.search(r'<input[^>]*name="email-aktiv"[^>]*>', inhalt)
    assert email is not None and "checked" in email.group(0)
    assert ">Speichern<" not in inhalt


def test_kein_schreibweg(b: Besetzung) -> None:
    antwort = angemeldet(b.nutzer("entwickler")).post("/konto/", {"webhook-aktiv": "on"})
    assert antwort.status_code == 405
    assert not Kanaleinstellung.objects.exists()
