# SPDX-License-Identifier: EUPL-1.2
"""Kanalformular der Kontoseite (09 §4 „Mein Konto“, §7, Maske 03-konto), Baustein W5d.

Nur Anzeige: Speichern und „Testnachricht senden“ brauchen `kanaele.py` (Prüfung des Ziels,
Versand) und kommen mit B8 (A638). Bis dahin sind alle Felder ausgegraut, und das verschlüsselte
Ziel erscheint nie als Wert.
"""

from typing import Any

from django import forms
from django.utils.translation import gettext_lazy


class KanalFormular(forms.Form):
    aktiv = forms.BooleanField(label=gettext_lazy("aktiv"), required=False, disabled=True)
    ziel = forms.CharField(label=gettext_lazy("Zieladresse"), required=False, disabled=True)

    def __init__(self, kanal: str, aktiv: bool, **kw: Any) -> None:
        super().__init__(prefix=kanal, auto_id="kanal-%s", initial={"aktiv": aktiv}, **kw)
