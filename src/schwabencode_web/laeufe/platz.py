# SPDX-License-Identifier: EUPL-1.2
"""Platzwahl der Warteschlange `ki` (06 §1; A520, A521, A531, A532).

Eine Advisory-Sperre der Transaktion (`ki-platz`) macht die kurze Auswahl nacheinander: zählen,
den nächsten wartenden Lauf wählen (Priorität, dann Eingang) und ihn über `Dienst.lauf_begonnen`
starten. Die Läufe werden dabei nicht zeilenweise gesperrt; `lauf_begonnen` sperrt Aufgabe, dann
Lauf, in derselben Reihenfolge wie jedes Ereignis des Dienstes (A520).
"""

import re
from datetime import datetime

from django.db import connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.projekte.models import Modellprofil, Verbindung

# Die Planungs- und Fehlerschritte mit Quellen aus dem Stand (`Dienst.rohdaten_planung`) und aus
# dem Spiegel (B4c P3, A531, A539).
PLANUNG = frozenset(
    {
        "erkundung",
        "planentwurf",
        "plan-review",
        "plankorrektur",
        "f-sammeln",
        "f-ursache",
        "f-wege",
        "f-validieren",
    }
)
UMSETZUNG = re.compile(r"umsetzung:n?[1-9][0-9]*")  # `umsetzung:hand` ist nie ein KI-Lauf
# B6: die Unterläufe der Prüfkette (03 Z.86–87): je Ebene ein Audit, ein oder zwei Arme.
PRUEFKETTE = re.compile(r"audit:(db|logik|effizienz|redundanz|security|slop)|diff-review:[12]")
# Tests der Handkette schalten die KI-Umsetzung und die KI-Prüfkette ab (wie sie `KENNUNGEN`
# einschränken, A811).
MIT_UMSETZUNG = True
MIT_PRUEFKETTE = True


class _Positivliste(frozenset[str]):
    """Die festen Kennungen; `in` kennt dazu die Unterläufe `umsetzung:<n>` und `umsetzung:n<n>`
    (B5), deren Zahl der Plan bestimmt, und die der Prüfkette (B6). Gleichheit und
    Mengenoperationen sehen nur die festen."""

    def __contains__(self, schritt: object) -> bool:
        if frozenset.__contains__(self, schritt):
            return True
        if not isinstance(schritt, str):
            return False
        if MIT_UMSETZUNG and UMSETZUNG.fullmatch(schritt) is not None:
            return True
        return MIT_PRUEFKETTE and PRUEFKETTE.fullmatch(schritt) is not None


# Läufe, die die Brücke startet: nur Schritte, deren Pflichtquellen sie liefert (A531, A539). Die
# Liste ist zugleich `ki_wege` jedes Dienstes im Web (K10, A800). `chat:nachricht` fehlt noch
# (B4b). `rueckblick` seit B8.
KENNUNGEN = _Positivliste({"triage", "chat:entwurf", "rueckblick"} | PLANUNG)


def ist_ki_weg(schritt: str) -> bool:
    return schritt in KENNUNGEN


KI_GESAMT = 4  # laufende KI-Läufe über alle Verbindungen; der Worker hat 8 Plätze (A532)
SPERRE = "ki-platz"
OHNE_VERBINDUNG_GLEICHZEITIG = 1  # Schein-KI und Profil ohne Verbindung (A521)

Schluessel = int | None  # die LLM-Verbindung eines Laufs, `None` ohne Verbindung (wie A466)
Zuordnung = dict[tuple[int | None, str], int | None]  # (Projekt, Profilname) → Verbindung


def profilzeile(projekt_id: int, name: str) -> Modellprofil | None:
    """Das Modellprofil des Projekts, sonst das der Instanz (02 Modellprofil)."""
    zeilen = {
        p.projekt_id: p
        for p in Modellprofil.objects.select_related("verbindung").filter(
            Q(projekt_id=projekt_id) | Q(projekt__isnull=True), name=name
        )
    }
    return zeilen.get(projekt_id) or zeilen.get(None)


def profilmodelle(projekt_id: int) -> dict[str, str]:
    """Das Modell je Profilname für die Wahl von Arm 2 (05 §10.11, `dienst.arm2`)."""
    return {
        n: z.modell
        for n in ("pruefer", "schreiber")
        if (z := profilzeile(projekt_id, n)) is not None
    }


def zuordnung() -> Zuordnung:
    """Alle Modellprofile auf einmal; Platzwahl und Tafel rechnen damit (A521, A541)."""
    return {
        (projekt_id, name): verbindung_id
        for projekt_id, name, verbindung_id in Modellprofil.objects.values_list(
            "projekt_id", "name", "verbindung_id"
        )
    }


def schluessel_von(projekt_id: int, profil: str, z: Zuordnung) -> Schluessel:
    """Die Verbindung eines Laufs: Profil des Projekts, sonst der Instanz (02 Modellprofil)."""
    if (projekt_id, profil) in z:
        return z[(projekt_id, profil)]
    return z.get((None, profil))


def schluessel_fuer(x: m.Schrittlauf) -> Schluessel:
    return schluessel_von(x.aufgabe.projekt_id, x.modellprofil, zuordnung())


def ki_laeufe(zustand: str) -> QuerySet[m.Schrittlauf]:
    wege = Q(schritt__in=KENNUNGEN)
    if "umsetzung:1" in KENNUNGEN:  # nicht, wenn ein Test die Liste ersetzt oder abschaltet
        wege |= Q(schritt__regex=f"^{UMSETZUNG.pattern}$")
    if "diff-review:1" in KENNUNGEN:
        wege |= Q(schritt__regex=f"^({PRUEFKETTE.pattern})$")
    return m.Schrittlauf.objects.filter(wege, art=m.LaufArt.KI, zustand=zustand).select_related(
        "aufgabe"
    )


def wartende() -> QuerySet[m.Schrittlauf]:
    """Die Reihenfolge der Schlange: Priorität aufsteigend, dann Eingang (06 §1; Tafel A541)."""
    return ki_laeufe(m.LaufZustand.WARTEND).order_by("prioritaet", "pk")


def gleichzeitig(schluessel: Schluessel) -> int:
    if schluessel is None:
        return OHNE_VERBINDUNG_GLEICHZEITIG
    einstellungen = Verbindung.objects.get(pk=schluessel).einstellungen
    return max(1, int(einstellungen.get("gleichzeitig") or 1))


def lauf_waehlen(schluessel: Schluessel, jetzt: datetime | None = None) -> int | None:
    """Startet den nächsten wartenden Lauf der Verbindung, wenn Platz ist, und gibt seine ID
    zurück; sonst `None`. Ein Kandidat, den der Dienst nicht beginnt (Aufgabe pausiert, Schritt
    nicht aktuell), wird übersprungen."""
    jetzt = jetzt or timezone.now()
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [SPERRE])
        z = zuordnung()
        laufend = [
            schluessel_von(x.aufgabe.projekt_id, x.modellprofil, z)
            for x in ki_laeufe(m.LaufZustand.LAEUFT)
        ]
        if len(laufend) >= KI_GESAMT or laufend.count(schluessel) >= gleichzeitig(schluessel):
            return None
        for x in wartende().select_related("aufgabe__projekt"):
            if schluessel_von(x.aufgabe.projekt_id, x.modellprofil, z) != schluessel:
                continue
            if dienst_fuer(x.aufgabe.projekt).lauf_begonnen(x.aufgabe_id, x.pk, jetzt):
                return x.pk
    return None


def schluessel_mit_wartenden() -> set[Schluessel]:
    z = zuordnung()
    return {
        schluessel_von(x.aufgabe.projekt_id, x.modellprofil, z)
        for x in ki_laeufe(m.LaufZustand.WARTEND)
    }
