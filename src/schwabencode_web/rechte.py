# SPDX-License-Identifier: EUPL-1.2
"""Rechte der Web-Seite (09 §3): Brücke von Nutzer und Projekt zu `rollen.darf`.

`schwabencode_kern.rollen.darf` ist die einzige Stelle, die entscheidet. Dieses Modul liest nur
die Rolle aus der Datenbank, baut den `Kontext` und gibt die Antwort weiter. Ansichten,
Dienstfunktionen und Vorlagen fragen `darf` oder `verlangen`.
"""

from typing import Any

from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from schwabencode_kern.rollen import Aktion, Kontext
from schwabencode_kern.rollen import darf as kern_darf
from schwabencode_kern.zustand import Rolle as KernRolle
from schwabencode_web.projekte.models import Projekt, Rolle

ROLLENNAMEN = {
    KernRolle.LESER: gettext_lazy("Leser"),
    KernRolle.ENTWICKLER: gettext_lazy("Entwickler"),
    KernRolle.LEITUNG: gettext_lazy("Leitung"),
    KernRolle.ADMIN: gettext_lazy("Admin"),
}
INSTANZ_ADMIN = gettext_lazy("Instanz-Admin")


class KeinRecht(PermissionDenied):
    """Fehlendes Recht. Der Text nennt die nötige Rolle, die 403-Seite zeigt ihn (09 §4)."""

    def __init__(self, aktion: Aktion, umgebung: str | None = None) -> None:
        self.aktion = aktion
        self.noetig = noetige_rolle(aktion, umgebung)
        super().__init__(_("Nötige Rolle: %(rolle)s") % {"rolle": self.noetig})


def ist_aktiv(nutzer: Any) -> bool:
    """Angemeldet und aktiv. Anonyme Nutzer und `None` haben keine Rechte."""
    return bool(nutzer is not None and nutzer.is_authenticated and nutzer.is_active)


def token_abgelaufen(nutzer: Any) -> bool:
    """Ist das Forgejo-Token der Anmeldung abgelaufen? Dann gilt der Nutzer als abgemeldet, auf
    jeder Seite und in `/verwaltung/` (09 §1, keine Erneuerung)."""
    ablauf = getattr(nutzer, "oauth_token_ablauf", None)
    return ablauf is not None and ablauf <= timezone.now()


def rolle_von(nutzer: Any, projekt: Projekt | None) -> KernRolle | None:
    """Rolle aus der Tabelle `Rolle`; ohne Projekt oder ohne Eintrag `None`."""
    if projekt is None or not ist_aktiv(nutzer):
        return None
    wert = Rolle.objects.filter(projekt=projekt, nutzer=nutzer).values_list("rolle", flat=True)
    eintrag = wert.first()
    return KernRolle(eintrag) if eintrag is not None else None


def darf(nutzer: Any, projekt: Projekt | None, aktion: Aktion, umgebung: str | None = None) -> bool:
    if not ist_aktiv(nutzer):
        return False
    kontext = Kontext(umgebung=umgebung, ist_instanz_admin=bool(nutzer.ist_instanz_admin))
    return kern_darf(rolle_von(nutzer, projekt), aktion, kontext)


def verlangen(
    nutzer: Any, projekt: Projekt | None, aktion: Aktion, umgebung: str | None = None
) -> None:
    """Wirft `KeinRecht`, wenn `darf` verneint. Jede Dienstfunktion ruft das selbst auf."""
    if not darf(nutzer, projekt, aktion, umgebung):
        raise KeinRecht(aktion, umgebung)


def noetige_rolle(aktion: Aktion, umgebung: str | None = None) -> str:
    """Kleinste Rolle, der der Kern die Aktion erlaubt; sonst „Instanz-Admin“."""
    kontext = Kontext(umgebung=umgebung)
    for rolle in KernRolle:
        if kern_darf(rolle, aktion, kontext):
            return str(ROLLENNAMEN[rolle])
    return str(INSTANZ_ADMIN)
