"""Einstellungen für die Django-Tests und für das mypy-Plugin.

Die Pflichtvariablen aus 01 §7, die `compose.test.yml` nicht setzt, bekommen hier einen Wert.
Die Schlüssel entstehen bei jedem Start zufällig, im Repo steht keiner. Danach gelten die
Einstellungen des Betriebs unverändert.
"""

import os
import secrets

from cryptography.fernet import Fernet

os.environ.setdefault("SC_GEHEIMSCHLUESSEL", secrets.token_urlsafe(50))
os.environ.setdefault("SC_DATENSCHLUESSEL", Fernet.generate_key().decode())
os.environ.setdefault("SC_BASIS_URL", "http://localhost:8000")
os.environ.setdefault("SC_OAUTH_FORGEJO_URL", "http://forgejo:3000")
os.environ.setdefault("SC_OAUTH_CLIENT_ID", "schwabencode-test")
os.environ.setdefault("SC_OAUTH_CLIENT_SECRET", secrets.token_urlsafe(30))

from schwabencode_web.einstellungen import *  # noqa: E402, F403

# Statische Dateien ohne vorheriges collectstatic.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
