# SPDX-License-Identifier: EUPL-1.2
"""ASGI-Einstieg für den Dienst `web` (01 §1, gunicorn mit Uvicorn-Worker)."""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "schwabencode_web.einstellungen")

application = get_asgi_application()
