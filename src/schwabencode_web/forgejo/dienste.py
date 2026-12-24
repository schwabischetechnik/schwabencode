# SPDX-License-Identifier: EUPL-1.2
"""Dienste der App `forgejo` (04 §6, §7, §9): Ratenstand in der Datenbank, Bau des Clients aus einer
Verbindung, Anlegen und Senden der Outbox, Abgleich eines Projekts.

Die Regeln stehen im Kern (`schwabencode_kern.forgejo`): Einordnung der Antworten, Eimer und
Schutzschalter, die Tabelle 04 §9 als reine Funktion. Hier stehen nur Lesen und Schreiben der
Datenbank und die Reihenfolge der Schritte. Über eine Netzanfrage hinweg wird keine Transaktion
offen gehalten (A431): Der Ratenstand muss auch dann bestehen bleiben, wenn danach etwas scheitert.
"""

import logging
import time
import traceback
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from functools import partial
from typing import Any, TypeVar

from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from schwabencode_kern import forgejo
from schwabencode_kern.dienst import pr_nr_aus
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_web.aufgaben.models import (
    Aufgabe,
    AufgabeZustand,
    Epic,
    Notiz,
    NotizQuelle,
    Schrittlauf,
)
from schwabencode_web.forgejo import uebergabe
from schwabencode_web.forgejo.models import Abgleichstand, Aktion, Outbox, OutboxZustand, Ratenstand
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.geheimnisse import entschluesseln
from schwabencode_web.projekte.models import Projekt, Rolle, RolleName, Verbindung
from schwabencode_web.uebersicht.models import Benachrichtigung, Ereignis

logger = logging.getLogger(__name__)
T = TypeVar("T")
ForgejoFabrik = Callable[[Verbindung], forgejo.Forgejo]

WARTEN_ERST_S = 30
WARTEN_HOECHSTENS_S = 3600
ABGLEICH_UEBERLAPPUNG = timedelta(seconds=120)
ABGLEICH_FEHLER_BIS_SPERRE = 5
ABGLEICH_SPERRE = timedelta(minutes=15)
# Ab diesem Fehlschlag desselben Ereignisses eine Störung an die Projekt-Admins (A452).
EREIGNIS_FEHLER_BIS_STOERUNG = 3
ETIKETT_SCHWABENCODE = "schwabencode"

FERTIG = "fertig"
AUSGELASSEN = "ausgelassen"
GESPERRT = "gesperrt"
SCHUTZSCHALTER = "schutzschalter"
FEHLER = "fehler"
FEHLER_GRENZE = 2000  # Zeichen eines Fehlertexts in Spalte, Störung, Log und Ereignis


class SystemUhr:
    def jetzt(self) -> datetime:
        return timezone.now()

    def schlafen(self, sekunden: float) -> None:
        time.sleep(sekunden)


def _zeit(t: datetime) -> str:
    return timezone.localtime(t).strftime("%d.%m.%Y %H:%M")


def _stoerung(nutzer_ids: Iterable[int], text: str, *, projekt: Projekt | None = None) -> None:
    """Benachrichtigung `stoerung`, ohne Aufgabe und Schritt (02 §5). Ist für einen Nutzer schon
    eine mit demselben Text offen, entsteht keine zweite: Ein Fehler, der bei jedem Lauf wieder
    auftritt, meldet sich einmal, bis der Nutzer ihn gelesen hat (A433)."""
    for nutzer_id in nutzer_ids:
        offen = Benachrichtigung.objects.filter(
            nutzer_id=nutzer_id, ereignis=Ereignis.STOERUNG, erledigt_am__isnull=True, text=text
        )
        if not offen.exists():
            Benachrichtigung.objects.create(
                nutzer_id=nutzer_id, projekt=projekt, ereignis=Ereignis.STOERUNG, text=text
            )


def _projekt_admins(projekt: Projekt) -> list[int]:
    return list(
        Rolle.objects.filter(projekt=projekt, rolle=RolleName.ADMIN).values_list(
            "nutzer_id", flat=True
        )
    )


def ladefehler_melden(projekt: Projekt, text: str) -> None:
    """Meldet den Ladefehler mit Repo-Pfad nach der Transaktion an die Projektadmins."""
    _stoerung(_projekt_admins(projekt), text, projekt=projekt)


def _instanz_admins() -> list[int]:
    return list(
        Nutzer.objects.filter(ist_instanz_admin=True, is_active=True).values_list("pk", flat=True)
    )


# --- 04 §7 Ratenstand ---------------------------------------------------------------------------


class RatenzeileDb:
    """Die Zeile `Ratenstand` einer Verbindung (`None`: die Zeile der Anmeldung) als
    `forgejo.Ratenzeile` (A421). Fehlt sie, entsteht sie mit vollem Eimer (wie A409)."""

    def __init__(self, verbindung_id: int | None, uhr: Uhr, stoss: int = 5) -> None:
        self.verbindung_id = verbindung_id
        self.uhr = uhr
        self.stoss = stoss

    def _filter(self) -> dict[str, Any]:
        if self.verbindung_id is None:
            return {"verbindung__isnull": True}
        return {"verbindung_id": self.verbindung_id}

    def _zeile(self) -> Ratenstand:
        gesperrt = Ratenstand.objects.select_for_update()
        zeile = gesperrt.filter(**self._filter()).first()
        if zeile is not None:
            return zeile
        try:
            with transaction.atomic():
                Ratenstand.objects.create(
                    verbindung_id=self.verbindung_id,
                    marken=Decimal(self.stoss),
                    zuletzt_am=self.uhr.jetzt(),
                )
        except IntegrityError:
            pass  # gleichzeitig von einem anderen Prozess angelegt
        return gesperrt.get(**self._filter())

    def aendern(self, f: Callable[[forgejo.Ratenzustand], tuple[forgejo.Ratenzustand, T]]) -> T:
        with transaction.atomic():
            zeile = self._zeile()
            neu, ergebnis = f(
                forgejo.Ratenzustand(
                    marken=float(zeile.marken),
                    zuletzt_am=zeile.zuletzt_am,
                    ablehnungen_in_folge=zeile.ablehnungen_in_folge,
                    sperrstufe=zeile.sperrstufe,
                    gesperrt_bis=zeile.gesperrt_bis,
                    letzte_ablehnung_am=zeile.letzte_ablehnung_am,
                )
            )
            # Abrunden: Beim Speichern entsteht nie ein Bruchteil einer Marke dazu.
            zeile.marken = Decimal(neu.marken).quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
            zeile.zuletzt_am = neu.zuletzt_am
            zeile.ablehnungen_in_folge = neu.ablehnungen_in_folge
            zeile.sperrstufe = neu.sperrstufe
            zeile.gesperrt_bis = neu.gesperrt_bis
            zeile.letzte_ablehnung_am = neu.letzte_ablehnung_am
            zeile.save()
        return ergebnis


def _geheimwerte(v: Verbindung | None) -> tuple[str, ...]:
    """Die nicht leeren Geheimwerte einer Verbindung, als `bekannt` für die Schwärzung (A820).
    Sind sie nicht lesbar, bleibt nur die Schwärzung nach Mustern: Die Verbindung ist dann ohnehin
    kaputt, und `_Versand._verbindung_kaputt` meldet sie."""
    if v is None:
        return ()
    try:
        g = entschluesseln(v.geheimnisse)
    except (InvalidToken, ValueError):  # ValueError umfasst auch kaputtes JSON
        return ()
    return tuple(w for w in g.values() if isinstance(w, str) and w)


def _fehlertext(fehler: str, v: Verbindung | None) -> str:
    """Der eine Fehlertext für Spalte, Störung, Log und Ereignis: geschwärzt mit den Geheimwerten
    der Verbindung und nach Mustern, dann gekürzt (A760, A820)."""
    return kuerzen_geschwaerzt(fehler, FEHLER_GRENZE, bekannt=_geheimwerte(v))


def _unerwartet(was: str, e: BaseException, v: Verbindung | None) -> None:
    """Protokolliert einen unerwarteten Fehler: Meldung geschwärzt, Traceback nur mit Stellen,
    ohne Meldungstext, denn `logger.exception` gäbe `str(e)` ungeschwärzt aus (A820)."""
    stellen = "".join(traceback.format_tb(e.__traceback__))
    meldung = _fehlertext(f"{type(e).__name__}: {e}", v)
    logger.error("%s: unerwarteter Fehler %s\n%s", was, meldung, stellen)


def _sperre_melden(v: Verbindung, bis: datetime, fehler: str) -> None:
    """Schutzschalter offen: Benachrichtigung an die Instanz-Admins (04 §7)."""
    text = f"Forgejo-Verbindung {v.name} gesperrt bis {_zeit(bis)}: {_fehlertext(fehler, v)}"
    _stoerung(_instanz_admins(), text)


def forgejo_fuer(
    verbindung: Verbindung, *, uhr: Uhr, transport: forgejo.Transport | None = None
) -> forgejo.Forgejo:
    """Kern-Client einer Forgejo-Verbindung: Einstellungen, entschlüsselte Geheimnisse, Vorgaben
    aus 02 §2. Der Klartext lebt nur in diesem Objekt (01 §8)."""
    e: Mapping[str, Any] = verbindung.einstellungen
    g = entschluesseln(verbindung.geheimnisse)
    v = forgejo.Verbindung(
        basis_url=str(e["basis_url"]),
        kommentar_token=str(g["kommentar_token"]),
        code_token=str(g["code_token"]),
        bot_name=str(e.get("bot_name") or ""),
        client_zertifikat_pem=str(g.get("client_zertifikat_pem") or ""),
        client_schluessel_pem=str(g.get("client_schluessel_pem") or ""),
        ca_pem=str(g.get("ca_pem") or ""),
        proxy_url=str(e.get("proxy_url") or ""),
        anfragen_je_sekunde=float(e.get("anfragen_je_sekunde", 2.0)),
        stoss=int(e.get("stoss", 5)),
        zeitlimit_s=float(e.get("zeitlimit_s", 30.0)),
    )
    return forgejo.Forgejo(
        v,
        RatenzeileDb(verbindung.pk, uhr, v.stoss),
        uhr,
        transport=transport,
        bei_sperre=partial(_sperre_melden, verbindung),
    )


def _anmeldesperre_melden(bis: datetime, fehler: str) -> None:
    """Schutzschalter der Anmeldung offen (04 §7): Text ohne Verbindungsnamen."""
    # Ohne `Verbindung`-Zeile nur Muster; die Werte der Anmeldung schwärzt schon der Kern.
    text = _fehlertext(fehler, None)
    logger.warning("Anmeldung über Forgejo gesperrt bis %s: %s", _zeit(bis), text)
    _stoerung(_instanz_admins(), f"Anmeldung über Forgejo gesperrt bis {_zeit(bis)}")


def anmeldung_fuer(uhr: Uhr, *, transport: forgejo.Transport | None = None) -> forgejo.Forgejo:
    """Der Client der Anmeldung (04 §1) mit der Zeile `Ratenstand` ohne Verbindung (A485)."""
    return forgejo.client_bauen_anmeldung(
        RatenzeileDb(None, uhr), uhr, transport=transport, bei_sperre=_anmeldesperre_melden
    )


def anmeldung_gesperrt_bis(jetzt: datetime) -> datetime | None:
    """Ende der Sperre der Anmeldung, wenn der Schutzschalter offen ist (04 §1, §7)."""
    bis = (
        Ratenstand.objects.filter(verbindung__isnull=True)
        .values_list("gesperrt_bis", flat=True)
        .first()
    )
    return bis if bis is not None and jetzt < bis else None


def sperre_aufheben(verbindung_id: int | None) -> None:
    """Hebt die Sperre auf (04 §7). Die Folge der Ablehnungen bleibt stehen: Nach einer Sperre gibt
    es nur einen Versuch, bis eine Antwort gelingt (A422, A486)."""
    filter_ = (
        {"verbindung__isnull": True} if verbindung_id is None else {"verbindung_id": verbindung_id}
    )
    Ratenstand.objects.filter(**filter_).update(gesperrt_bis=None, geaendert_am=timezone.now())


def _fabrik(uhr: Uhr, gegeben: ForgejoFabrik | None) -> ForgejoFabrik:
    """Die übergebene Fabrik (Tests: Schein-Transport) oder `forgejo_fuer` mit der Uhr."""
    return gegeben if gegeben is not None else partial(forgejo_fuer, uhr=uhr)


# --- 04 §6 Outbox anlegen ------------------------------------------------------------------------


def _senden_einreihen() -> None:
    from schwabencode_web.forgejo.tasks import outbox_senden_einreihen

    outbox_senden_einreihen()


def outbox_anlegen(
    *,
    projekt: Projekt,
    aktion: str,
    nutzlast: Mapping[str, Any],
    jetzt: datetime,
    aufgabe: Aufgabe | None = None,
    epic: Epic | None = None,
    lauf: Schrittlauf | None = None,
    zaehler: int | None = None,
) -> Outbox | None:
    """Eine Zeile in derselben Transaktion wie der auslösende Zustandswechsel (04 §6).

    Schlüssel `a<aufgabe>:<lauf_nummer oder 0>:<aktion>:<zaehler>` bzw.
    `e<epic>:0:<aktion>:<zaehler>`; ohne `zaehler` die nächste freie Zahl. Ist der Schlüssel
    schon vergeben, entsteht nichts (Rückgabe `None`). `folge` ist die höchste der Aufgabe bzw.
    des Epics plus 1; die Sperre auf Aufgabe bzw. Epic hält beides eindeutig. Nach dem Commit
    wird `outbox_senden` eingereiht."""
    if (aufgabe is None) == (epic is None):
        raise ValueError("genau eines von aufgabe und epic")
    if aktion not in Aktion.values:
        raise ValueError(f"unbekannte Aktion {aktion}")
    with transaction.atomic():
        if aufgabe is not None:
            Aufgabe.objects.select_for_update().only("pk").get(pk=aufgabe.pk)
            zeilen = Outbox.objects.filter(aufgabe=aufgabe)
            kopf = f"a{aufgabe.pk}:{lauf.nummer if lauf is not None else 0}:{aktion}:"
        else:
            assert epic is not None
            Epic.objects.select_for_update().only("pk").get(pk=epic.pk)
            zeilen = Outbox.objects.filter(epic=epic)
            kopf = f"e{epic.pk}:0:{aktion}:"
        if zaehler is None:
            vergeben = zeilen.filter(schluessel__startswith=kopf).values_list(
                "schluessel", flat=True
            )
            zaehler = max((int(s.rsplit(":", 1)[1]) for s in vergeben), default=0) + 1
        schluessel = f"{kopf}{zaehler}"
        if Outbox.objects.filter(schluessel=schluessel).exists():
            return None
        hoechste = zeilen.order_by("-folge").values_list("folge", flat=True).first()
        try:
            with transaction.atomic():
                zeile = Outbox.objects.create(
                    projekt=projekt,
                    aufgabe=aufgabe,
                    epic=epic,
                    lauf=lauf,
                    aktion=aktion,
                    nutzlast=dict(nutzlast),
                    schluessel=schluessel,
                    folge=(hoechste or 0) + 1,
                    naechster_versuch_am=jetzt,
                )
        except IntegrityError:
            # Nur ein gleichzeitig vergebener Schlüssel heißt „schon da“; alles andere ist ein
            # Fehler des Aufrufers und darf nicht still verschwinden.
            if Outbox.objects.filter(schluessel=schluessel).exists():
                return None
            raise
        # robust: Scheitert das Einreihen, ist der Zustandswechsel trotzdem gültig; der Job
        # läuft ohnehin alle 30 Sekunden.
        transaction.on_commit(_senden_einreihen, robust=True)
    return zeile


# --- 04 §6 Outbox senden -------------------------------------------------------------------------

PFLICHT: dict[str, tuple[tuple[str, type], ...]] = {
    Aktion.ISSUE_ANLEGEN: (("titel", str), ("text", str), ("etiketten", list)),
    Aktion.ISSUE_AENDERN: (),
    Aktion.ETIKETTEN_SETZEN: (("etiketten", list),),
    Aktion.KOMMENTAR_ANLEGEN: (("text", str),),
    Aktion.KOMMENTAR_AENDERN: (("text", str),),
    Aktion.ISSUE_SCHLIESSEN: (),
    Aktion.ISSUE_OEFFNEN: (),
}


class Programmfehler(Exception):
    """Die Zeile kann nie gesendet werden (fehlendes Pflichtfeld, unbekanntes Etikett)."""


def nutzlast_unveraendert(zeile: Outbox) -> dict[str, Any]:
    """Die gespeicherte Nutzlast, ohne Aufbereitung."""
    return dict(zeile.nutzlast)


def nutzlast_aufbereiten(zeile: Outbox) -> dict[str, Any]:
    """Vorgabe für `aufbereiten`: der Text aus Lauf, Befund-Sätzen und Aufgabe (A425, A444).
    Der Import steht hier, weil `aufbereitung` über den Speicher wieder dieses Modul braucht."""
    from schwabencode_web.forgejo.aufbereitung import aufbereiten

    return aufbereiten(zeile)


def _vervollstaendigen(zeile: Outbox, nutzlast: dict[str, Any]) -> dict[str, Any]:
    """Pflichtfelder prüfen; jeder Beschreibungstext (`issue_anlegen`, `issue_aendern`) bekommt die
    Marke als erste Zeile, `issue_anlegen` und `etiketten_setzen` das Etikett `schwabencode`
    (04 §6, §9; A429). So entsteht nie ein Soll des Abgleichs ohne Marke."""
    for feld, typ in PFLICHT[zeile.aktion]:
        if not isinstance(nutzlast.get(feld), typ):
            raise Programmfehler(f"Nutzlast von {zeile.aktion}: Pflichtfeld {feld} fehlt")
    if zeile.aktion == Aktion.ISSUE_AENDERN and not ({"titel", "text"} & nutzlast.keys()):
        raise Programmfehler("Nutzlast von issue_aendern: weder titel noch text")
    if "text" in nutzlast and zeile.aktion in (Aktion.ISSUE_ANLEGEN, Aktion.ISSUE_AENDERN):
        if not isinstance(nutzlast["text"], str):
            raise Programmfehler(f"Nutzlast von {zeile.aktion}: text ist kein Text")
        if zeile.aufgabe is not None:
            marke = forgejo.marke_schreiben("aufgabe", zeile.aufgabe.pk, zeile.aufgabe.kette)
        else:
            assert zeile.epic is not None
            marke = forgejo.marke_schreiben("epic", zeile.epic.pk)
        if forgejo.marke_lesen(nutzlast["text"]) is None:
            nutzlast["text"] = f"{marke}\n{nutzlast['text']}"
    if zeile.aktion == Aktion.KOMMENTAR_ANLEGEN and isinstance(nutzlast.get("text"), str):
        # A1001: Jeder neue Kommentar trägt die Marke seiner Outbox-Zeile als erste Zeile, schon
        # beim ersten Versuch. Die gespeicherte Nutzlast enthält sie, sie bleibt das Soll (A429).
        if forgejo.zeilenmarke_lesen(nutzlast["text"]) != _zeilenmarke(zeile):
            marke = forgejo.zeilenmarke_schreiben(*_zeilenmarke(zeile))
            nutzlast["text"] = f"{marke}\n{nutzlast['text']}"
    if zeile.aktion in (Aktion.ISSUE_ANLEGEN, Aktion.ETIKETTEN_SETZEN):
        nutzlast["etiketten"] = sorted({*nutzlast["etiketten"], ETIKETT_SCHWABENCODE})
    return nutzlast


def etiketten_differenz(
    soll: Iterable[str], ist: Iterable[Mapping[str, Any]]
) -> tuple[list[str], list[int]]:
    """Was zu senden ist, damit die verwalteten Etiketten des Issues dem Soll entsprechen
    (04 §3, A454): die hinzuzufügenden Namen und die IDs der zu entfernenden. Fremde Namen im
    Soll und fremde Etiketten im Ist bleiben außen vor."""
    soll_v = set(soll) & forgejo.VERWALTETE_ETIKETTEN
    ist_v = {str(e["name"]): int(e["id"]) for e in ist if e["name"] in forgejo.VERWALTETE_ETIKETTEN}
    return sorted(soll_v - ist_v.keys()), sorted(ist_v[n] for n in ist_v.keys() - soll_v)


def _zeilenmarke(zeile: Outbox) -> tuple[int, str]:
    """ID und Anlagezeit der Zeile, so wie `forgejo.zeilenmarke_lesen` sie liefert (A1001)."""
    return zeile.pk, zeile.angelegt_am.astimezone(UTC).isoformat(timespec="microseconds")


def _kommentar_der_zeile(
    f: forgejo.Forgejo, repo: forgejo.Repo, nr: int, zeile: Outbox
) -> int | None:
    """Vor einer Wiederholung von `kommentar_anlegen`: der älteste Bot-Kommentar des Issues mit
    der Zeilenmarke dieser Outbox-Zeile. Ging die Antwort des ersten Versuchs verloren, steht er
    schon in Forgejo, und die Wiederholung legt keinen zweiten an (04 §6, A484). Der Schlüssel
    gilt je Zeile, nicht je Lauf oder Inhalt (A1001): Auch ein Hinweis ohne `lauf` entsteht nur
    einmal, und die Suche übernimmt keinen Kommentar einer anderen Zeile. (Eine zweite Anlage
    desselben Laufs mit `kommentar_id` erreicht die Suche nicht, siehe `senden`.)"""
    soll = _zeilenmarke(zeile)
    gefunden: list[int] = []
    for roh in f.kommentare_eines_issues(repo, nr):
        if str((roh.get("user") or {}).get("login") or "") != f.v.bot_name:
            continue
        if forgejo.zeilenmarke_lesen(str(roh.get("body") or "")) == soll:
            gefunden.append(int(roh["id"]))
    return min(gefunden, default=None)


@dataclass
class Versandbericht:
    gesendet: int = 0
    gescheitert: int = 0
    wiederholt: int = 0
    gesperrt: set[int] = field(default_factory=set)  # Verbindungen, die diesen Lauf aussetzen


class _Versand:
    def __init__(
        self,
        uhr: Uhr,
        fabrik: ForgejoFabrik,
        aufbereiten: Callable[[Outbox], dict[str, Any]],
    ) -> None:
        self.uhr = uhr
        self.fabrik = fabrik
        self.aufbereiten = aufbereiten
        self.bericht = Versandbericht()
        self._clients: dict[int, forgejo.Forgejo] = {}
        self._etiketten: dict[int, dict[str, int]] = {}

    def _client(self, v: Verbindung) -> forgejo.Forgejo:
        if v.pk not in self._clients:
            self._clients[v.pk] = self.fabrik(v)
        return self._clients[v.pk]

    def _etikett_ids(self, f: forgejo.Forgejo, projekt: Projekt, namen: list[str]) -> list[int]:
        if projekt.pk not in self._etiketten:
            gelesen = f.etiketten(forgejo.Repo(projekt.repo_besitzer, projekt.repo_name))
            self._etiketten[projekt.pk] = {str(e["name"]): int(e["id"]) for e in gelesen}
        bekannt = self._etiketten[projekt.pk]
        fehlen = [n for n in namen if n not in bekannt]
        if fehlen:
            raise Programmfehler(f"Etiketten fehlen in Forgejo: {', '.join(fehlen)}")
        return [bekannt[n] for n in namen]

    def _etiketten_angleichen(
        self, f: forgejo.Forgejo, projekt: Projekt, repo: forgejo.Repo, nr: int, soll: list[str]
    ) -> dict[str, Any]:
        """Nur die Differenz der verwalteten Etiketten zum gelesenen Ist (A454, A670): erst
        hinzufügen, dann je Etikett entfernen. Fremde werden nie gesendet; ein Wiederholen liest
        neu und sendet nur den Rest. Scheitert ein Entfernen endgültig, wird nachgelesen: Ist das
        Etikett weg, ist das Ziel erreicht, sonst scheitert die Zeile (A672)."""
        ist = f.issue_lesen(repo, nr).get("labels") or []
        hinzu, weg = etiketten_differenz(soll, ist)
        if hinzu:
            f.etiketten_hinzufuegen(repo, nr, self._etikett_ids(f, projekt, hinzu))
        for etikett_id in weg:
            try:
                f.etikett_entfernen(repo, nr, etikett_id)
            except forgejo.Endgueltig:
                danach = f.issue_lesen(repo, nr).get("labels") or []
                if any(int(e["id"]) == etikett_id for e in danach):
                    raise
        return {"nummer": nr, "hinzugefuegt": hinzu, "entfernt": weg}

    def _ausfuehren(
        self, f: forgejo.Forgejo, zeile: Outbox, nr: int | None, n: dict[str, Any]
    ) -> dict[str, Any]:
        projekt = zeile.projekt
        repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
        if zeile.aktion == Aktion.ISSUE_ANLEGEN:
            ids = self._etikett_ids(f, projekt, n["etiketten"])
            r = f.issue_anlegen(repo, n["titel"], n["text"], ids)
            return {"nummer": int(r["number"]), "id": int(r["id"])}
        assert nr is not None
        if zeile.aktion == Aktion.ETIKETTEN_SETZEN:
            return self._etiketten_angleichen(f, projekt, repo, nr, n["etiketten"])
        if zeile.aktion == Aktion.ISSUE_AENDERN:
            f.issue_aendern(repo, nr, titel=n.get("titel"), text=n.get("text"))
        elif zeile.aktion == Aktion.ISSUE_SCHLIESSEN:
            f.issue_aendern(repo, nr, zustand="closed")
        elif zeile.aktion == Aktion.ISSUE_OEFFNEN:
            f.issue_aendern(repo, nr, zustand="open")
        elif zeile.aktion == Aktion.KOMMENTAR_ANLEGEN:
            if zeile.versuche > 0:
                vorhanden = _kommentar_der_zeile(f, repo, nr, zeile)
                if vorhanden is not None:
                    return {"id": vorhanden, "ohne_anfrage": True}
            return {"id": int(f.kommentar_anlegen(repo, nr, n["text"])["id"])}
        elif zeile.aktion == Aktion.KOMMENTAR_AENDERN:
            kid = zeile.lauf.kommentar_id if zeile.lauf is not None else None
            if kid is None:
                raise Programmfehler("kommentar_aendern ohne Kommentar-ID des Laufs")
            f.kommentar_aendern(repo, kid, n["text"])
            return {"id": kid}
        return {"nummer": nr}

    def senden(self, zeile: Outbox) -> bool:
        """Eine Zeile. `True`: erledigt (gesendet oder gescheitert), die nächste der Aufgabe darf
        folgen. `False`: Die Aufgabe wartet (nicht fällig, kein Issue, Fehler, Sperre)."""
        ziel: Aufgabe | Epic | None = zeile.aufgabe or zeile.epic
        assert ziel is not None
        v = zeile.projekt.forgejo
        if v.pk in self.bericht.gesperrt:
            return False
        if zeile.aktion != Aktion.ISSUE_ANLEGEN and ziel.issue_nr is None:
            self._ohne_issue(zeile)
            return False
        try:
            # Auch eine Zeile, die ohne Anfrage `gesendet` wird, trägt danach die aufbereitete
            # Nutzlast: Sie ist das Soll des Abgleichs (A429).
            nutzlast = _vervollstaendigen(zeile, self.aufbereiten(zeile))
        except (Programmfehler, KeyError, TypeError, ValueError) as e:
            self._gescheitert(zeile, f"{type(e).__name__}: {e}", v)
            return True
        if zeile.aktion == Aktion.ISSUE_ANLEGEN and ziel.issue_nr is not None:
            self._gesendet(zeile, nutzlast, {"nummer": ziel.issue_nr, "ohne_anfrage": True})
            return True
        lauf_kommentar = zeile.lauf.kommentar_id if zeile.lauf is not None else None
        if zeile.aktion == Aktion.KOMMENTAR_ANLEGEN and lauf_kommentar is not None:
            self._gesendet(zeile, nutzlast, {"id": lauf_kommentar, "ohne_anfrage": True})
            return True
        try:
            f = self._client(v)
        except Exception as e:  # Verbindung falsch eingerichtet: keine Zeile ist schuld (A433)
            self._verbindung_kaputt(v, e)
            return False
        try:
            antwort = self._ausfuehren(f, zeile, ziel.issue_nr, nutzlast)
        except forgejo.Gesperrt:
            self.bericht.gesperrt.add(v.pk)
            return False
        except (forgejo.Endgueltig, Programmfehler, KeyError, TypeError, ValueError) as e:
            self._gescheitert(zeile, f"{type(e).__name__}: {e}", v)
            return True
        except Exception as e:  # Netz, TLS, Ablehnung, Unerwartetes: später erneut (A433)
            if not isinstance(e, forgejo.ForgejoFehler):
                _unerwartet(f"Outbox-Zeile {zeile.pk}", e, v)
            self._spaeter(zeile, e, v)
            return False
        self._gesendet(zeile, nutzlast, antwort)
        return True

    def _ohne_issue(self, zeile: Outbox) -> None:
        """Die Zeile braucht ein Issue, das Ziel hat noch keins (A674). Gibt es eine offene
        `issue_anlegen` desselben Ziels (in der Chat-Phase entsteht sie nach den ersten
        Kommentaren), wird sie jetzt gesendet, sobald fällig, auch mit höherer `folge`. Die Zeile
        wartet und zeigt in `letzter_fehler`, worauf. Im nächsten Durchgang geht es weiter."""
        if zeile.aufgabe_id is not None:
            eigene = Outbox.objects.filter(aufgabe_id=zeile.aufgabe_id)
        else:
            assert zeile.epic_id is not None
            eigene = Outbox.objects.filter(epic_id=zeile.epic_id)
        anlegen = eigene.filter(aktion=Aktion.ISSUE_ANLEGEN)
        offen = (
            anlegen.filter(zustand=OutboxZustand.OFFEN)
            .select_related("projekt__forgejo", "aufgabe", "epic", "lauf")
            .order_by("folge", "pk")
            .first()
        )
        if offen is not None:
            if offen.naechster_versuch_am <= self.uhr.jetzt():
                self.senden(offen)
            grund = "Wartet auf das Issue: issue_anlegen wird gesendet"
        elif anlegen.filter(zustand=OutboxZustand.GESCHEITERT).exists():
            grund = "Wartet auf das Issue: issue_anlegen ist gescheitert"
        else:
            grund = "Wartet auf das Issue: noch kein issue_anlegen"
        Outbox.objects.filter(pk=zeile.pk, zustand=OutboxZustand.OFFEN).exclude(
            letzter_fehler=grund
        ).update(letzter_fehler=grund, geaendert_am=timezone.now())

    def _verbindung_kaputt(self, v: Verbindung, fehler: Exception) -> None:
        """Einstellungen oder Geheimnisse der Verbindung unbrauchbar: Die Verbindung setzt diesen
        Lauf aus, die Zeilen bleiben unberührt, die Instanz-Admins erfahren es einmal."""
        self.bericht.gesperrt.add(v.pk)
        logger.error("Forgejo-Verbindung %s unbrauchbar: %s", v.name, type(fehler).__name__)
        text = f"Forgejo-Verbindung {v.name} ist falsch eingerichtet: {type(fehler).__name__}"
        _stoerung(_instanz_admins(), text)

    def _gesendet(self, zeile: Outbox, nutzlast: dict[str, Any], antwort: dict[str, Any]) -> None:
        with transaction.atomic():
            z = Outbox.objects.select_for_update().get(pk=zeile.pk)
            if z.zustand != OutboxZustand.OFFEN:
                return
            z.zustand = OutboxZustand.GESENDET
            # Die aufbereitete Nutzlast ist das Soll des Abgleichs (04 §9, A425).
            z.nutzlast = {**z.nutzlast, **nutzlast}
            z.antwort = antwort
            z.letzter_fehler = ""
            z.save(
                update_fields=["zustand", "nutzlast", "antwort", "letzter_fehler", "geaendert_am"]
            )
            if z.aktion == Aktion.ISSUE_ANLEGEN and not antwort.get("ohne_anfrage"):
                frei = {"issue_nr__isnull": True}
                if z.aufgabe_id is not None:
                    Aufgabe.objects.filter(pk=z.aufgabe_id, **frei).update(
                        issue_nr=antwort["nummer"]
                    )
                elif z.epic_id is not None:
                    Epic.objects.filter(pk=z.epic_id, **frei).update(issue_nr=antwort["nummer"])
            if z.aktion == Aktion.KOMMENTAR_ANLEGEN and z.lauf_id is not None:
                Schrittlauf.objects.filter(pk=z.lauf_id, kommentar_id__isnull=True).update(
                    kommentar_id=antwort["id"]
                )
        self.bericht.gesendet += 1

    def _spaeter(self, zeile: Outbox, fehler: Exception, v: Verbindung) -> None:
        """Netzfehler, Zeitlimit, 429, 5xx und Ablehnungen: später erneut, ohne Höchstzahl."""
        versuche = zeile.versuche + 1
        warten = getattr(fehler, "warten_s", None)
        if warten is None:
            warten = min(WARTEN_ERST_S * 2**versuche, WARTEN_HOECHSTENS_S)
        Outbox.objects.filter(pk=zeile.pk, zustand=OutboxZustand.OFFEN).update(
            versuche=versuche,
            naechster_versuch_am=self.uhr.jetzt() + timedelta(seconds=warten),
            letzter_fehler=_fehlertext(f"{type(fehler).__name__}: {fehler}", v),
            geaendert_am=timezone.now(),
        )
        self.bericht.wiederholt += 1

    def _gescheitert(self, zeile: Outbox, fehler: str, v: Verbindung) -> None:
        fehler = _fehlertext(fehler, v)  # einmal, für Spalte, Störung, Log und Ereignis
        Outbox.objects.filter(pk=zeile.pk, zustand=OutboxZustand.OFFEN).update(
            zustand=OutboxZustand.GESCHEITERT,
            letzter_fehler=fehler,
            geaendert_am=timezone.now(),
        )
        self.bericht.gescheitert += 1
        wer = f"Aufgabe #{zeile.aufgabe_id}" if zeile.aufgabe_id else f"Epic #{zeile.epic_id}"
        text = f"Forgejo: {zeile.aktion} für {wer} endgültig gescheitert: {fehler}"
        _stoerung(_projekt_admins(zeile.projekt), text, projekt=zeile.projekt)
        logger.warning(text)
        if zeile.aktion == Aktion.ISSUE_ANLEGEN and zeile.aufgabe_id is not None:
            nicht_zugestellt = uebergabe.ereignis_an_kern(
                forgejo.EreignisReaktion(
                    zeile.aufgabe_id, "issue_anlegen_gescheitert", {"fehler": fehler}
                )
            )
            if nicht_zugestellt is not None:  # A673: sichtbar statt erneut zugestellt
                nicht_zugestellt = _fehlertext(nicht_zugestellt, v)
                text = (
                    f"Aufgabe #{zeile.aufgabe_id} konnte nach gescheitertem issue_anlegen nicht "
                    f"pausiert werden: {nicht_zugestellt}"
                )
                _stoerung(_projekt_admins(zeile.projekt), text, projekt=zeile.projekt)
                logger.warning(text)


def outbox_senden_einmal(
    uhr: Uhr,
    *,
    forgejo_fuer: ForgejoFabrik | None = None,
    aufbereiten: Callable[[Outbox], dict[str, Any]] = nutzlast_aufbereiten,
) -> Versandbericht:
    """Ein Durchgang des Jobs `outbox_senden` (04 §6).

    Je Aufgabe bzw. Epic streng nach `folge`: Die erste offene Zeile wird gesendet; ist sie noch
    nicht fällig oder scheitert sie vorübergehend, wartet die ganze Aufgabe. Gescheiterte Zeilen
    blockieren nicht. Verschiedene Aufgaben blockieren einander nicht. Ausnahme (A674): Braucht
    die erste offene Zeile ein Issue und gibt es eine fällige offene `issue_anlegen` des Ziels,
    wird diese zuerst gesendet."""
    versand = _Versand(uhr, _fabrik(uhr, forgejo_fuer), aufbereiten)
    jetzt = uhr.jetzt()
    gruppen: dict[tuple[str, int], list[int]] = defaultdict(list)
    offen = Outbox.objects.filter(zustand=OutboxZustand.OFFEN).order_by("folge", "pk")
    for pk, aufgabe_id, epic_id in offen.values_list("pk", "aufgabe_id", "epic_id"):
        gruppen[("a", aufgabe_id) if aufgabe_id is not None else ("e", epic_id)].append(pk)
    zugehoerig = Outbox.objects.select_related("projekt__forgejo", "aufgabe", "epic", "lauf")
    for pks in gruppen.values():
        for pk in pks:
            zeile = zugehoerig.get(pk=pk)
            if zeile.zustand != OutboxZustand.OFFEN:
                continue
            if zeile.naechster_versuch_am > jetzt or not versand.senden(zeile):
                break
    return versand.bericht


# --- 04 §9 Abgleich ----------------------------------------------------------------------------


def abgleich_faellig(stand: Abgleichstand | None, jetzt: datetime, takt_s: int) -> bool:
    """Fällig nach `SC_ABGLEICH_TAKT_S` seit dem letzten Erfolg, nach einem Fehler seit dem letzten
    Versuch (`geaendert_am`), nie während `gesperrt_bis` (A432)."""
    if stand is None:
        return True
    if stand.gesperrt_bis is not None and jetzt < stand.gesperrt_bis:
        return False
    bezug = stand.geaendert_am if stand.fehler_in_folge else stand.zuletzt_am
    return bezug is None or jetzt - bezug >= timedelta(seconds=takt_s)


def faellige_abgleiche(jetzt: datetime, takt_s: int) -> list[int]:
    projekte = Projekt.objects.filter(aktiv=True, eingerichtet_am__isnull=False)
    staende = {s.projekt_id: s for s in Abgleichstand.objects.filter(projekt__in=projekte)}
    return [
        pk
        for pk in projekte.order_by("pk").values_list("pk", flat=True)
        if abgleich_faellig(staende.get(pk), jetzt, takt_s)
    ]


def _issue_nr(url: str) -> int | None:
    teile = url.rstrip("/").rsplit("/", 2)
    if len(teile) == 3 and teile[1] == "issues" and teile[2].isdigit():
        return int(teile[2])
    return None


def _issue(roh: Mapping[str, Any]) -> forgejo.GelesenesIssue:
    return forgejo.GelesenesIssue(
        nr=int(roh["number"]),
        offen=roh["state"] == "open",
        etiketten=frozenset(str(e["name"]) for e in roh.get("labels") or ()),
        text=str(roh.get("body") or ""),
    )


def _kommentar(roh: Mapping[str, Any]) -> forgejo.GelesenerKommentar | None:
    nr = _issue_nr(str(roh.get("issue_url") or ""))
    if nr is None:
        return None  # Kommentar an einem Pull Request
    return forgejo.GelesenerKommentar(
        id=int(roh["id"]), issue_nr=nr, autor=str(roh["user"]["login"]), text=str(roh["body"])
    )


def _pr(aufgabe_id: int, nr: int, roh: Mapping[str, Any]) -> forgejo.GelesenerPR:
    return forgejo.GelesenerPR(
        nr=nr,
        aufgabe_id=aufgabe_id,
        offen=roh["state"] == "open",
        gemergt=bool(roh["merged"]),
        merge_commit=str(roh.get("merge_commit_sha") or ""),
        # Fehlt der Kopf, ist er nicht lesbar (""), das Einlesen scheitert daran nicht (A1002).
        kopf=str((roh.get("head") or {}).get("sha") or ""),
    )


def _juengste(
    zeilen: list[Outbox], aktionen: tuple[str, ...], feld: str, lauf_id: int | None = None
) -> Outbox | None:
    """Das Soll (A425): die jüngste nicht gescheiterte Zeile mit `feld`; ist sie noch offen, ist
    eine Korrektur unterwegs und es wird nicht verglichen (`None`)."""
    for z in reversed(zeilen):
        if lauf_id is not None and z.lauf_id != lauf_id:
            continue
        if z.aktion in aktionen and feld in z.nutzlast and z.zustand != OutboxZustand.GESCHEITERT:
            return z if z.zustand == OutboxZustand.GESENDET else None
    return None


@dataclass
class _AufgabeDb:
    stand: forgejo.AufgabeStand
    offene_arten: set[str]


def _aufgabe_stand(a: Aufgabe, zeilen: list[Outbox], laeufe: list[Schrittlauf]) -> _AufgabeDb:
    etiketten = _juengste(zeilen, (Aktion.ETIKETTEN_SETZEN,), "etiketten")
    text = _juengste(zeilen, (Aktion.ISSUE_ANLEGEN, Aktion.ISSUE_AENDERN), "text")
    kommentare = (Aktion.KOMMENTAR_ANLEGEN, Aktion.KOMMENTAR_AENDERN)
    laufkommentare: dict[int, forgejo.LaufKommentar] = {}
    ohne_kommentar: dict[int, int] = {}
    mit_kommentar: dict[int, tuple[int, int]] = {}
    for lauf in laeufe:
        if lauf.kommentar_id is not None:
            mit_kommentar[lauf.nummer] = (lauf.pk, lauf.kommentar_id)
            if (soll := _juengste(zeilen, kommentare, "text", lauf.pk)) is not None:
                laufkommentare[lauf.kommentar_id] = forgejo.LaufKommentar(
                    lauf.pk, str(soll.nutzlast["text"])
                )
        elif any(
            z.lauf_id == lauf.pk
            and z.aktion == Aktion.KOMMENTAR_ANLEGEN
            and z.zustand != OutboxZustand.GESCHEITERT
            for z in zeilen
        ):
            ohne_kommentar[lauf.nummer] = lauf.pk
    hinweise = [
        datetime.fromisoformat(z.nutzlast["abgleich_am"])
        for z in zeilen
        if z.nutzlast.get("abgleich") == "etiketten-hinweis" and "abgleich_am" in z.nutzlast
    ]
    stand = forgejo.AufgabeStand(
        id=a.pk,
        issue_nr=a.issue_nr,
        zustand=a.zustand,
        schritt=a.schritt,
        kopf_commit=a.kopf_commit,
        pr_nr=a.pr_nr,
        soll_etiketten=(
            frozenset(map(str, etiketten.nutzlast["etiketten"])) & forgejo.VERWALTETE_ETIKETTEN
            if etiketten is not None
            else None
        ),
        soll_beschreibung=str(text.nutzlast["text"]) if text is not None else None,
        laufkommentare=laufkommentare,
        laeufe_ohne_kommentar=ohne_kommentar,
        lauf_kommentare=mit_kommentar,
        etiketten_hinweis_am=max(hinweise, default=None),
        beendet_hinweis=any(z.nutzlast.get("abgleich") == "beendet-hinweis" for z in zeilen),
        issue_oeffnen_offen=any(
            z.aktion == Aktion.ISSUE_OEFFNEN and z.zustand == OutboxZustand.OFFEN for z in zeilen
        ),
    )
    offen = {
        str(z.nutzlast["abgleich"])
        for z in zeilen
        if z.zustand == OutboxZustand.OFFEN and "abgleich" in z.nutzlast
    }
    return _AufgabeDb(stand, offen)


def _anwenden(
    projekt: Projekt,
    beginn: datetime,
    reaktionen: list[forgejo.Reaktion],
    aufgaben: Mapping[int, Aufgabe],
    offene_arten: Mapping[int, set[str]],
    gelesen_bis: dict[int, int],
) -> list[forgejo.EreignisReaktion]:
    """Schreibt die Reaktionen; Ereignisse kommen zurück und gehen nach dem Commit an den Kern.

    `gelesen_bis`: höchste `folge` je Aufgabe, als das Soll gelesen wurde. Ist seitdem eine
    fremde Zeile dazugekommen, ist das Soll veraltet und die Korrektur entfällt; der nächste
    Lauf vergleicht mit dem neuen Soll (A430)."""
    ereignisse: list[forgejo.EreignisReaktion] = []
    for r in reaktionen:
        if isinstance(r, forgejo.OutboxReaktion):
            arten = offene_arten[r.aufgabe_id]
            if r.art in arten:
                continue  # dieselbe Korrektur ist schon unterwegs (A430)
            Aufgabe.objects.select_for_update().only("pk").get(pk=r.aufgabe_id)
            neuer = Outbox.objects.filter(
                aufgabe_id=r.aufgabe_id, folge__gt=gelesen_bis.get(r.aufgabe_id, 0)
            )
            if neuer.exists():
                continue
            lauf = Schrittlauf.objects.get(pk=r.lauf_id) if r.lauf_id is not None else None
            zeile = outbox_anlegen(
                projekt=projekt,
                aufgabe=aufgaben[r.aufgabe_id],
                aktion=r.aktion,
                nutzlast={**r.nutzlast, "abgleich": r.art, "abgleich_am": beginn.isoformat()},
                lauf=lauf,
                jetzt=beginn,
            )
            if zeile is not None:
                gelesen_bis[r.aufgabe_id] = zeile.folge
            arten.add(r.art)
        elif isinstance(r, forgejo.NotizReaktion):
            if r.kommentar_id is None:
                Notiz.objects.create(
                    aufgabe_id=r.aufgabe_id,
                    quelle=NotizQuelle.ANWENDUNG,
                    autor_name=settings.SC_ANZEIGENAME,
                    text=r.text,
                )
            else:
                Notiz.objects.update_or_create(
                    forgejo_kommentar_id=r.kommentar_id,
                    defaults={
                        "aufgabe_id": r.aufgabe_id,
                        "quelle": NotizQuelle.FORGEJO,
                        "autor_name": r.autor,
                        "text": r.text,
                    },
                )
        elif isinstance(r, forgejo.IssueNrReaktion):
            frei = {"projekt": projekt, "issue_nr__isnull": True}
            if r.aufgabe_id is not None:
                Aufgabe.objects.filter(pk=r.aufgabe_id, **frei).update(issue_nr=r.issue_nr)
            elif r.epic_id is not None:
                Epic.objects.filter(pk=r.epic_id, **frei).update(issue_nr=r.issue_nr)
        elif isinstance(r, forgejo.KommentarIdReaktion):
            # Der ältere Kommentar gilt, auch gegen eine schon gesetzte jüngere ID (04 §6, A484).
            juenger = Q(kommentar_id__isnull=True) | Q(kommentar_id__gt=r.kommentar_id)
            Schrittlauf.objects.filter(juenger, pk=r.lauf_id).update(kommentar_id=r.kommentar_id)
        else:
            ereignisse.append(r)
    return ereignisse


def _abgleich_fehler(projekt: Projekt, beginn: datetime, fehler: str) -> None:
    """04 §9 „Fehler“: Zähler, ab 5 in Folge 15 Minuten Pause und Störung an die Projekt-Admins."""
    fehler = _fehlertext(fehler, projekt.forgejo)  # einmal, für Spalte, Störung und Log
    with transaction.atomic():
        stand = Abgleichstand.objects.select_for_update().get(projekt=projekt)
        stand.letzter_fehler = fehler
        stand.fehler_in_folge += 1
        if stand.fehler_in_folge >= ABGLEICH_FEHLER_BIS_SPERRE:
            stand.gesperrt_bis = beginn + ABGLEICH_SPERRE
            text = (
                f"Forgejo-Abgleich von Projekt {projekt.name} ausgesetzt bis "
                f"{_zeit(stand.gesperrt_bis)} nach {stand.fehler_in_folge} Fehlern: {fehler}"
            )
            _stoerung(_projekt_admins(projekt), text, projekt=projekt)
        stand.save()
    logger.warning("Abgleich Projekt %s gescheitert: %s", projekt.pk, fehler)


_ISSUE_EREIGNISSE = frozenset({"issue_geschlossen"})
_PR_EREIGNISSE = frozenset({"pr_gemergt", "pr_geschlossen", "pr_kopf_geaendert"})


def _schluessel(aufgabe_id: int, ereignis: str, daten: Mapping[str, Any]) -> tuple[Any, ...]:
    """A451, A1005: Ein Ereignis je Aufgabe, Art und gelesener PR-Nummer (`None` ohne Nummer).
    A1007: gelesen über `pr_nr_aus`, `[]` oder `8.0` sprengen den Schlüssel nicht."""
    return (aufgabe_id, ereignis, pr_nr_aus(daten.get("pr_nr")))


def _ueberholt(
    g: Mapping[str, Any], issue_gelesen: set[int], pr_gelesen: Mapping[int, int]
) -> bool:
    """Ein gespeichertes Ereignis ist überholt, wenn diese Runde sein Issue bzw. seinen PR gelesen
    hat. Beim PR zählt die Nummer (A1005): Liest die Runde einen anderen PR der Aufgabe, oder
    trägt das Ereignis keine Nummer, ist es nicht überholt und wird zugestellt."""
    aufgabe_id, ereignis = int(g["aufgabe_id"]), str(g["ereignis"])
    if ereignis in _ISSUE_EREIGNISSE:
        return aufgabe_id in issue_gelesen
    gelesen = pr_gelesen.get(aufgabe_id)
    nummer = pr_nr_aus(g["daten"].get("pr_nr"))
    return ereignis in _PR_EREIGNISSE and gelesen is not None and nummer == gelesen


def _offene_ereignisse(
    gespeichert: list[dict[str, Any]],
    frisch: list[forgejo.EreignisReaktion],
    issue_gelesen: set[int],
    pr_gelesen: Mapping[int, int],
) -> list[dict[str, Any]]:
    """Die Ereignisse, die diese Runde zuzustellen hat (A451). Ein frisches Ereignis ersetzt das
    gespeicherte mit demselben Schlüssel (`_schluessel`) und übernimmt dessen Zähler. Ein
    gespeichertes ohne frischen Nachfolger entfällt, wenn es überholt ist (`_ueberholt`): Dann
    entscheidet die frische Beobachtung (z. B. Issue wieder geöffnet). `pr_gelesen`: Aufgabe →
    Nummer des PR, den diese Runde für sie gelesen hat."""
    frische = {_schluessel(e.aufgabe_id, e.ereignis, e.daten): e for e in frisch}
    alt = {
        _schluessel(int(g["aufgabe_id"]), str(g["ereignis"]), g["daten"]): g for g in gespeichert
    }
    ergebnis: list[dict[str, Any]] = []
    for schluessel, g in alt.items():
        if schluessel not in frische and not _ueberholt(g, issue_gelesen, pr_gelesen):
            ergebnis.append(g)
    for schluessel, e in frische.items():
        vorher = alt.get(schluessel)
        ergebnis.append(
            {
                "aufgabe_id": e.aufgabe_id,
                "ereignis": e.ereignis,
                "daten": dict(e.daten),
                "versuche": int(vorher["versuche"]) if vorher else 0,
                "letzter_fehler": str(vorher["letzter_fehler"]) if vorher else "",
            }
        )
    return ergebnis


def _ereignisse_zustellen(
    projekt: Projekt,
    zustellen: list[dict[str, Any]],
    warten: Callable[[dict[str, Any]], bool],
) -> None:
    """Stellt zu und behält nur die gescheiterten Ereignisse mit einem Versuch mehr. `Abgelehnt`
    ist endgültig und entfällt. Beim N-ten Fehlschlag eine Störung an die Admins (A452, A453).
    Ereignisse, für die `warten` gilt, bleiben unverändert stehen. Die Liste schreibt nur dieser
    Job, je Projekt höchstens einer zugleich (`tasks.abgleich_einreihen`, `lock`)."""
    rest: list[dict[str, Any]] = []
    for e in zustellen:
        if warten(e):
            rest.append(e)
            continue
        fehler = uebergabe.ereignis_an_kern(
            forgejo.EreignisReaktion(int(e["aufgabe_id"]), str(e["ereignis"]), e["daten"])
        )
        if fehler is None:
            continue
        fehler = _fehlertext(fehler, projekt.forgejo)  # einmal, für Liste, Störung und Log
        neu = {**e, "versuche": int(e["versuche"]) + 1, "letzter_fehler": fehler}
        if neu["versuche"] == EREIGNIS_FEHLER_BIS_STOERUNG:
            text = (
                f"Forgejo-Ereignis {neu['ereignis']} für Aufgabe #{neu['aufgabe_id']} ist "
                f"{neu['versuche']}-mal gescheitert und wird bei jedem Abgleich erneut zugestellt: "
                f"{fehler}"
            )
            _stoerung(_projekt_admins(projekt), text, projekt=projekt)
            logger.warning(text)
        rest.append(neu)
    Abgleichstand.objects.filter(projekt=projekt).update(
        offene_ereignisse=rest, geaendert_am=timezone.now()
    )


def _pr_lesen(
    f: forgejo.Forgejo, repo: forgejo.Repo, projekt: Projekt, a: Aufgabe
) -> tuple[int, int, Any] | None:
    """PR einer Aufgabe: (Aufgabe, gelesene Nummer, Antwort), A1005. Gibt es ihn nicht mehr
    (404, 409, 422) oder nennt die Antwort eine andere Nummer (A1010), wird nur er übergangen und
    den Admins gemeldet; der Abgleich des Projekts läuft weiter (A433)."""
    assert a.pr_nr is not None
    try:
        antwort = f.pr_lesen(repo, a.pr_nr)
    except forgejo.Endgueltig as e:
        text = f"Forgejo: PR #{a.pr_nr} der Aufgabe #{a.pk} nicht lesbar (Status {e.status})"
        _stoerung(_projekt_admins(projekt), text, projekt=projekt)
        logger.warning(text)
        return None
    # A1010 (Codex c4bb641 5): Eine Antwort mit anderer oder ohne Nummer ist nicht die von PR
    # `a.pr_nr`. Sie gilt als nicht lesbar, nur dieser PR wird übergangen (A433). Der Text nennt
    # nur den Typ, keinen Wert aus der Antwort (Regel 6, 01 §8; Codex 7efe118 1).
    if pr_nr_aus(antwort.get("number")) != a.pr_nr:
        text = (
            f"Forgejo: PR #{a.pr_nr} der Aufgabe #{a.pk} nicht lesbar "
            f"(Antwort nennt eine andere Nummer, Typ {type(antwort.get('number')).__name__})"
        )
        _stoerung(_projekt_admins(projekt), text, projekt=projekt)
        logger.warning(text)
        return None
    return a.pk, a.pr_nr, antwort


def abgleich(
    projekt_id: int,
    uhr: Uhr,
    *,
    forgejo_fuer: ForgejoFabrik | None = None,
    takt_s: int | None = None,
) -> str:
    """Ein Lauf des Jobs `abgleich(projekt)` (04 §9). Rückgabe: `FERTIG`, `AUSGELASSEN` (nicht
    eingerichtet, nicht aktiv oder im selben Takt schon gelaufen), `GESPERRT` (nach 5 Fehlern),
    `SCHUTZSCHALTER` (Verbindung gesperrt, zählt nicht als Fehler) oder `FEHLER`."""
    projekt = Projekt.objects.select_related("forgejo").get(pk=projekt_id)
    if not projekt.aktiv or projekt.eingerichtet_am is None:
        return AUSGELASSEN
    stand, _ = Abgleichstand.objects.get_or_create(projekt=projekt)
    beginn = uhr.jetzt()
    if stand.gesperrt_bis is not None and beginn < stand.gesperrt_bis:
        return GESPERRT
    takt = timedelta(seconds=settings.SC_ABGLEICH_TAKT_S if takt_s is None else takt_s)
    if not stand.fehler_in_folge and stand.zuletzt_am and beginn - stand.zuletzt_am < takt:
        return AUSGELASSEN  # ein zweiter Job desselben Takts (A432)
    seit = (
        stand.zuletzt_am - ABGLEICH_UEBERLAPPUNG
        if stand.zuletzt_am is not None
        else projekt.eingerichtet_am
    )
    pr_aufgaben = list(
        Aufgabe.objects.filter(
            projekt=projekt,
            zustand__in=(AufgabeZustand.AKTIV, AufgabeZustand.PAUSIERT),
            pr_nr__isnull=False,
            merge_commit="",
        ).order_by("pk")
    )
    try:
        f = _fabrik(uhr, forgejo_fuer)(projekt.forgejo)
        repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
        roh_issues = f.issues_seit(repo, seit)
        roh_kommentare = f.kommentare_seit(repo, seit)
        roh_prs = [p for a in pr_aufgaben if (p := _pr_lesen(f, repo, projekt, a)) is not None]
        issues = tuple(_issue(i) for i in roh_issues)
        kommentare = tuple(k for k in map(_kommentar, roh_kommentare) if k is not None)
        prs = tuple(_pr(aufgabe_id, nr, p) for aufgabe_id, nr, p in roh_prs)
    except forgejo.Gesperrt:
        return SCHUTZSCHALTER
    except Exception as e:  # jeder Fehler beim Lesen zählt, auch TLS und Unerwartetes (A433)
        if not isinstance(e, forgejo.ForgejoFehler):
            _unerwartet(f"Abgleich Projekt {projekt.pk}", e, projekt.forgejo)
        _abgleich_fehler(projekt, beginn, f"{type(e).__name__}: {e}")
        return FEHLER

    marken = [m for m in (forgejo.marke_lesen(i.text) for i in issues) if m is not None]
    nrs = {i.nr for i in issues} | {k.issue_nr for k in kommentare}
    aufgaben = {
        a.pk: a
        for a in Aufgabe.objects.filter(projekt=projekt).filter(
            Q(issue_nr__in=nrs)
            | Q(issue_nr__isnull=True, pk__in=[k for art, k in marken if art == "aufgabe"])
            | Q(pk__in=[a.pk for a in pr_aufgaben])
        )
    }
    zeilen: dict[int, list[Outbox]] = defaultdict(list)
    for z in Outbox.objects.filter(aufgabe__in=aufgaben.keys()).order_by("folge"):
        if z.aufgabe_id is not None:
            zeilen[z.aufgabe_id].append(z)
    lauf_ids = {z.lauf_id for liste in zeilen.values() for z in liste if z.lauf_id is not None}
    laeufe: dict[int, list[Schrittlauf]] = defaultdict(list)
    for lauf in Schrittlauf.objects.filter(pk__in=lauf_ids).order_by("pk"):
        laeufe[lauf.aufgabe_id].append(lauf)
    db = {pk: _aufgabe_stand(a, zeilen[pk], laeufe[pk]) for pk, a in aufgaben.items()}
    epics = Epic.objects.filter(
        projekt=projekt, issue_nr__isnull=True, pk__in=[k for art, k in marken if art == "epic"]
    )
    eingabe = forgejo.AbgleichEingabe(
        jetzt=beginn,
        bot_name=f.v.bot_name,
        aufgaben=tuple(d.stand for d in db.values()),
        epics=tuple(forgejo.EpicStand(e.pk, e.issue_nr) for e in epics),
        notizen={
            kid: text
            for kid, text in Notiz.objects.filter(
                forgejo_kommentar_id__in=[k.id for k in kommentare]
            ).values_list("forgejo_kommentar_id", "text")
            if kid is not None
        },
        issues=issues,
        kommentare=kommentare,
        prs=prs,
    )
    reaktionen = forgejo.abgleich_reaktionen(eingabe)
    gelesen_bis = {pk: max((z.folge for z in zeilen[pk]), default=0) for pk in aufgaben}
    issue_nrs = {i.nr for i in issues}
    # A1005: je Aufgabe die Nummer, unter der diese Runde ihren PR gelesen hat (vor dem Neuladen).
    pr_gelesen = {aufgabe_id: nr for aufgabe_id, nr, _ in roh_prs}
    with transaction.atomic():
        offene = {pk: d.offene_arten for pk, d in db.items()}
        ereignisse = _anwenden(projekt, beginn, reaktionen, aufgaben, offene, gelesen_bis)
        gespeichert = (
            Abgleichstand.objects.select_for_update()
            .values_list("offene_ereignisse", flat=True)
            .get(pk=stand.pk)
        )
        zustellen = _offene_ereignisse(
            gespeichert,
            ereignisse,
            issue_gelesen={pk for pk, a in aufgaben.items() if a.issue_nr in issue_nrs},
            pr_gelesen=pr_gelesen,
        )
        # Outbox-Muster (A451): Die Ereignisse stehen fest, bevor sie zugestellt werden.
        Abgleichstand.objects.filter(pk=stand.pk).update(
            zuletzt_am=beginn,
            fehler_in_folge=0,
            letzter_fehler="",
            gesperrt_bis=None,
            offene_ereignisse=zustellen,
            geaendert_am=timezone.now(),
        )
    if zustellen:
        # Ist der PR nicht lesbar (A433), fehlt die frische Beobachtung: Ein PR-Ereignis wartet.
        pr_unlesbar = {a.pk for a in pr_aufgaben} - pr_gelesen.keys()
        _ereignisse_zustellen(
            projekt,
            zustellen,
            warten=lambda e: e["ereignis"] in _PR_EREIGNISSE and e["aufgabe_id"] in pr_unlesbar,
        )
    return FERTIG


# --- 04 §9 Vollabgleich ------------------------------------------------------------------------


def vollabgleich(projekt_id: int, uhr: Uhr, *, forgejo_fuer: ForgejoFabrik | None = None) -> int:
    """Einmal in 24 Stunden je Projekt (04 Z.201): Für jede aktive Aufgabe die Bot-Kommentare des
    Issues lesen. Fehlt der Kommentar eines Laufs (in Forgejo gelöscht), verliert der Lauf seine
    `kommentar_id`, und eine neue Zeile `kommentar_anlegen` legt ihn neu an; den Text baut die
    Outbox wie sonst aus dem Lauf. Hinweiskommentare ohne Lauf bleiben außen vor. Rückgabe: Zahl
    der neu angelegten Zeilen. Ein Lesefehler endet hier und wird protokolliert (geschwärzt)."""
    projekt = Projekt.objects.select_related("forgejo").get(pk=projekt_id)
    if not projekt.aktiv or projekt.eingerichtet_am is None:
        return 0
    aufgaben = Aufgabe.objects.filter(
        projekt=projekt, zustand=AufgabeZustand.AKTIV, issue_nr__isnull=False
    ).order_by("pk")
    neu = 0
    try:
        f = _fabrik(uhr, forgejo_fuer)(projekt.forgejo)
        repo = forgejo.Repo(projekt.repo_besitzer, projekt.repo_name)
        for a in aufgaben:
            assert a.issue_nr is not None
            da = {
                int(k["id"])
                for k in f.kommentare_eines_issues(repo, a.issue_nr)
                if str((k.get("user") or {}).get("login") or "") == f.v.bot_name
            }
            for lauf in Schrittlauf.objects.filter(aufgabe=a, kommentar_id__isnull=False):
                if lauf.kommentar_id not in da and _kommentar_neu_anlegen(projekt, a, lauf, uhr):
                    neu += 1
    except forgejo.Gesperrt:
        return neu
    except Exception as e:  # wie beim Abgleich: protokollieren, der nächste Tag versucht es neu
        _unerwartet(f"Vollabgleich Projekt {projekt.pk}", e, projekt.forgejo)
    return neu


def _kommentar_neu_anlegen(projekt: Projekt, a: Aufgabe, lauf: Schrittlauf, uhr: Uhr) -> bool:
    """Die jüngste gesendete Kommentarzeile des Laufs als Vorlage; ohne sie nichts."""
    vorlage = (
        Outbox.objects.filter(
            lauf=lauf,
            aktion__in=(Aktion.KOMMENTAR_ANLEGEN, Aktion.KOMMENTAR_AENDERN),
            zustand=OutboxZustand.GESENDET,
        )
        .order_by("-folge")
        .first()
    )
    if vorlage is None:
        return False
    with transaction.atomic():
        weg = Schrittlauf.objects.filter(pk=lauf.pk, kommentar_id=lauf.kommentar_id).update(
            kommentar_id=None
        )
        if not weg:
            return False  # inzwischen geändert: der nächste Vollabgleich sieht es neu
        zeile = outbox_anlegen(
            projekt=projekt,
            aktion=Aktion.KOMMENTAR_ANLEGEN,
            nutzlast=vorlage.nutzlast,
            jetzt=uhr.jetzt(),
            aufgabe=a,
            lauf=lauf,
        )
        if (
            zeile is None
        ):  # ohne neue Zeile behält der Lauf seine ID (sonst scheitert jede Änderung)
            transaction.set_rollback(True)
    return zeile is not None
