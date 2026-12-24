# SPDX-License-Identifier: EUPL-1.2
"""Projekte in `/verwaltung/`, nur lesbar (02 §6)."""

from schwabencode_web.projekte.models import Modellprofil, Projekt, Rolle, Umgebung, Verbindung
from schwabencode_web.verwaltung import nur_lesen

nur_lesen(Verbindung, Modellprofil, Projekt, Umgebung, Rolle)

from schwabencode_web.projekte.models import Einrichtungslauf  # noqa: E402  (A455, angehängt)

nur_lesen(Einrichtungslauf)
