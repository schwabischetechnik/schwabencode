# SPDX-License-Identifier: EUPL-1.2
"""Übersicht in `/verwaltung/`, nur lesbar (02 §6)."""

from schwabencode_web.uebersicht.models import Benachrichtigung, Definitionsvorschlag, Herzschlag
from schwabencode_web.verwaltung import nur_lesen

nur_lesen(Benachrichtigung, Herzschlag, Definitionsvorschlag)
