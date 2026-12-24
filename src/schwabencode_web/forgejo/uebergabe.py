# SPDX-License-Identifier: EUPL-1.2
"""Die eine Übergabestelle für Ereignisse aus Forgejo an den Kern (A420, A446–A448, A673).

Ereignisse: `issue_geschlossen`, `pr_gemergt`, `pr_geschlossen`, `pr_kopf_geaendert` (Abgleich,
04 §9) und `issue_anlegen_gescheitert` (Outbox, 04 §6). Aufrufer rufen immer
`uebergabe.ereignis_an_kern`, nie einen eigenen Weg.

Jedes Ereignis geht über `dienst_fuer(projekt)` an die Methode des Dienstes. Kommt dasselbe
Ereignis zweimal (Abgleich nach verlorener Antwort), lehnt der Dienst das zweite ab (`Abgelehnt`),
und seine Transaktion nimmt alles zurück (03 §9, R9). Die Ablehnung wird protokolliert. Ein
Ereignis, das an einer Ausnahme scheitert, hält der Abgleich fest und stellt es erneut zu (A451)."""

import logging
import traceback
from collections.abc import Callable

from schwabencode_kern.dienst import Abgelehnt, Dienst, SpiegelNichtBereit, pr_nr_aus
from schwabencode_kern.forgejo import EreignisReaktion
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen

# Modul statt Name: `speicher` importiert `forgejo.dienste`, und das importiert diese Datei.
from schwabencode_web.aufgaben import speicher
from schwabencode_web.aufgaben.models import Aufgabe

logger = logging.getLogger(__name__)

_METHODEN: dict[str, Callable[[Dienst, EreignisReaktion], None]] = {
    "issue_geschlossen": lambda d, e: d.issue_geschlossen(e.aufgabe_id),
    # A1002: Ein Ereignis ohne `kopf` (festgehalten vor diesem Stand, A451) gilt als nicht lesbar.
    # A1003, A1005: Die beobachtete Nummer bindet jedes PR-Ereignis an den PR, unter dem es
    # gelesen wurde. A1007: gelesen über `pr_nr_aus`; was keine echte Ganzzahl ≥ 1 ist, kommt
    # als „keine Nummer“ an, und der Dienst lehnt ab.
    "pr_gemergt": lambda d, e: d.pr_gemergt(
        e.aufgabe_id,
        str(e.daten["merge_commit_sha"]),
        pr_nr_aus(e.daten.get("pr_nr")),
        kopf=str(e.daten.get("kopf") or ""),
    ),
    "pr_geschlossen": lambda d, e: d.pr_geschlossen(e.aufgabe_id, pr_nr_aus(e.daten.get("pr_nr"))),
    "pr_kopf_geaendert": lambda d, e: d.pr_kopf_geaendert(
        e.aufgabe_id, str(e.daten["kopf"]), pr_nr_aus(e.daten.get("pr_nr"))
    ),
    # 04 §6: Scheitert `issue_anlegen` endgültig, wird die Aufgabe pausiert (A288, A673).
    "issue_anlegen_gescheitert": lambda d, e: d.issue_anlegen_gescheitert(e.aufgabe_id),
}


def ereignis_an_kern(ereignis: EreignisReaktion) -> str | None:
    """Gibt das Ereignis an den Dienst. Wirft nie: Eine Ablehnung oder ein Fehler betrifft nur
    dieses Ereignis, die übrigen der Runde laufen weiter (A448).

    Rückgabe: der Fehlertext, wenn eine Ausnahme das Zustellen verhindert hat; der Abgleich hält
    das Ereignis dann fest und stellt es erneut zu (A451). `None`, wenn es zugestellt ist, wenn
    der Dienst es ablehnt (`Abgelehnt` ist fachlich endgültig) oder wenn es keine Methode hat.
    `SpiegelNichtBereit` ist vorübergehend und kein `Abgelehnt`: Der Text kommt zurück, das
    Ereignis bleibt offen (A1578). Der Text geht geschwärzt zurück (B-S1, A1579)."""
    methode = _METHODEN.get(ereignis.ereignis)
    if methode is None:
        logger.warning(
            "Forgejo-Ereignis %s für Aufgabe %s unbekannt, nur protokolliert: %s",
            ereignis.ereignis,
            ereignis.aufgabe_id,
            dict(ereignis.daten),
        )
        return None
    try:
        projekt = Aufgabe.objects.select_related("projekt").get(pk=ereignis.aufgabe_id).projekt
        methode(speicher.dienst_fuer(projekt), ereignis)
    except Abgelehnt as e:
        logger.info(
            "Forgejo-Ereignis %s für Aufgabe %s abgelehnt: %s",
            ereignis.ereignis,
            ereignis.aufgabe_id,
            schwaerzen(str(e)),
        )
    except SpiegelNichtBereit as e:
        text = kuerzen_geschwaerzt(f"{type(e).__name__}: {e}", 2000)
        logger.warning(
            "Forgejo-Ereignis %s für Aufgabe %s: %s", ereignis.ereignis, ereignis.aufgabe_id, text
        )
        return text
    except Exception as e:
        # Ohne Meldungstext: `logger.exception` gäbe `str(e)` ungeschwärzt aus. Zurück geht die
        # Meldung nach Mustern geschwärzt (A1579), aber ungekürzt: Mit den Geheimwerten der
        # Verbindung schwärzt und kürzt erst der Aufrufer (`dienste._fehlertext`, A820). Ein
        # Schnitt davor ließe einen Wert, der über die Grenze reicht, halb stehen (A1676).
        logger.error(
            "Forgejo-Ereignis %s für Aufgabe %s gescheitert (%s)\n%s",
            ereignis.ereignis,
            ereignis.aufgabe_id,
            type(e).__name__,
            "".join(traceback.format_tb(e.__traceback__)),
        )
        return schwaerzen(f"{type(e).__name__}: {e}")
    return None
