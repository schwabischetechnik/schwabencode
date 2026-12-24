# SPDX-License-Identifier: EUPL-1.2
"""Forgejo-Tabellen in `/verwaltung/`, nur lesbar (02 §6)."""

from schwabencode_web.forgejo.models import Abgleichstand, Outbox, Ratenstand
from schwabencode_web.verwaltung import nur_lesen

nur_lesen(Outbox, Abgleichstand, Ratenstand)
