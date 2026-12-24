# SPDX-License-Identifier: EUPL-1.2
"""Aufgaben in `/verwaltung/`, nur lesbar (02 §6)."""

from schwabencode_web.aufgaben.models import (
    Aufgabe,
    Befund,
    Chatnachricht,
    Deployprotokoll,
    Epic,
    Notiz,
    Schrittlauf,
    Werkzeugaufruf,
)
from schwabencode_web.verwaltung import nur_lesen

nur_lesen(Epic, Aufgabe, Schrittlauf, Befund, Werkzeugaufruf, Chatnachricht, Notiz, Deployprotokoll)
