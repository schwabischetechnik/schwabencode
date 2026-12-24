# SPDX-License-Identifier: EUPL-1.2
"""`schnittstellen.Speicher` gegen die Modelle aus 02 (01 §3): der Speicher, mit dem der Dienst des
Kerns in der Anwendung arbeitet.

Ein `DjangoSpeicher` gehört zu genau einem Projekt (A435): `aufgabe_zu_issue` kennt nur die
Issue-Nummer, und die ist nur je Projekt eindeutig (02 Z.134). `dienst_fuer(projekt)` baut den
Dienst dazu. Der Kern sieht Nutzer als Kennung, das ist `Nutzer.username` (A434).

Was die Datenbank anders hält als der Kern-Datensatz, wird hier umgewandelt: Tupel ↔ JSON-Liste,
Enum ↔ Auswahltext, Nutzerkennung ↔ FS Nutzer, `epic` (Kennung der auslösenden Aufgabe, A274) ↔
FS Epic, `eingabe` None ↔ JSON-null (A436), `ausgabe` {} ↔ NULL, `Befund.datei` None ↔ "".
"""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from functools import partial
from typing import Any

from django.db import transaction
from django.db.models import JSONField, Q, Value

from schwabencode_kern import befund as kern_befund
from schwabencode_kern import kette
from schwabencode_kern.befund import BefundSatz, Status
from schwabencode_kern.deploy import DeployUmgebung, Projektdaten
from schwabencode_kern.dienst import Dienst, Hauptzweigleser
from schwabencode_kern.kette import NotizDoppelt
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    PauseGrund,
    Rolle,
)
from schwabencode_web.aufgaben import models as m
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.forgejo.models import Outbox, OutboxZustand
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Projekt, Umgebung, UmgebungArt, zuletzt_bestanden
from schwabencode_web.uebersicht.models import Benachrichtigung, Ereignis

KERN = "kern"
"""Schlüssel der Nutzlast, unter dem eine Outbox-Zeile des Kerns ihren Kern-Schlüssel und ihre
Kern-Daten trägt (A440). Zeilen ohne ihn stammen aus dem Abgleich oder dem Versand."""

_ROLLEN = list(Rolle)  # leser < entwickler < leitung < admin (zustand.Rolle)


def hauptzweigleser(projekt: Projekt) -> Hauptzweigleser:
    """Der Leser des Hauptzweigs aus dem Spiegel (A576). Der Import steht in der Funktion (E8),
    damit `aufgaben` beim Laden nicht von `laeufe` abhängt."""
    from schwabencode_web.laeufe.spiegel import spiegel_hauptzweig

    return partial(spiegel_hauptzweig, projekt)


def befund_satz(b: m.Befund, weitere_laeufe: tuple[int, ...]) -> BefundSatz:
    """Die Modellzeile als Befund des Kerns (02 Z.192–214). Die weiteren Läufe liest der
    Aufrufer."""
    beleg: Mapping[str, Any] = b.beleg or {}
    roh = beleg.get("pruefung")
    pruefung = (
        kern_befund.Pruefung(roh["art"], roh["pfad"], roh["muster"], roh["erwartet"])
        if roh is not None
        else None
    )
    return BefundSatz(
        aufgabe=b.aufgabe_id,
        lauf=b.lauf_id,
        weitere_laeufe=weitere_laeufe,
        fingerabdruck=b.fingerabdruck,
        runde=b.runde,
        quelle=b.quelle,
        befund=kern_befund.Befund(
            art=b.art,
            schwere=kern_befund.Schwere(b.schwere),
            datei=b.datei or None,
            zeile=b.zeile,
            titel=b.titel,
            stelle=b.stelle,
            folge=b.folge,
            vorschlag=b.vorschlag,
            pruefung=pruefung,
        ),
        beleg=beleg.get("ergebnis"),
        status=Status(b.status),
        status_grund=b.status_grund,
        entschieden_von=b.entschieden_von.username if b.entschieden_von else "",
    )


def ist_offen(b: m.Befund) -> bool:
    """Offener Fall nach der EINEN Regel des Kerns (`BefundSatz.offen`, 03 §6 Z.173). Sie hängt
    nicht an den weiteren Läufen, darum ohne deren Abfrage."""
    return befund_satz(b, ()).offen


def dienst_fuer(
    projekt: Projekt,
    *,
    planbefehle: Callable[[], frozenset[str] | None] | None = None,
    mit_arbeitsplatz: bool = False,
) -> Dienst:
    """Der Dienst des Kerns für ein Projekt; `Projekt.kurz` ist die einzige Quelle von
    `Aufgabe.projekt` (A178, A435). Er bekommt immer den Leser des Hauptzweigs, ohne ihn nimmt
    der Kern keinen plan-review an (A585). Die KI-Wege sind die Positivliste der Brücke, die einzige
    Quelle (A800); der Import steht in der Funktion (E8), wie bei `hauptzweigleser`.
    `mit_arbeitsplatz` setzen nur die Läufe im Worker (`umsetzung:<n>`, `pruefungen`): Ohne ihn
    hat der Dienst keine Arbeitsplatz-Fabrik, ein Request entschlüsselt so keinen SSH-Schlüssel
    des Sandbox-Rechners (01 Z.180, A1682)."""
    from schwabencode_web.aufgaben import handumsetzung
    from schwabencode_web.forgejo.dienste import ladefehler_melden
    from schwabencode_web.laeufe import arbeitsplatz, platz, spiegel

    if planbefehle is None:
        planbefehle = partial(handumsetzung.planbefehle, projekt)
    return Dienst(
        DjangoSpeicher(projekt),
        projekt=partial(spiegel.definitionsordner, projekt),
        projekt_kurz=projekt.kurz,
        hauptzweig=hauptzweigleser(projekt),
        ki_wege=platz.KENNUNGEN,
        planbefehle=planbefehle,
        ladefehler=partial(ladefehler_melden, projekt),
        fabriken=arbeitsplatz.fabriken(projekt) if mit_arbeitsplatz else {},
        profilmodelle=partial(platz.profilmodelle, projekt.pk),
    )


def stand_der_aufgabe(a: kette.Aufgabe) -> dict[str, Any]:
    """Feld `stand` des Maschinenblocks (04 §5 Z.124), dieselbe Form wie `kette.hinweis`."""
    return {
        "klasse": a.klasse.value,
        "sperrliste": list(a.sperrliste),
        "plan_runde": a.plan_runde,
        "plan_grenze": a.plan_grenze,
        "pruef_runde": a.pruef_runde,
        "durchgang": a.durchgang,
        "basis_commit": a.basis_commit,
        "kopf_commit": a.kopf_commit,
        "pr_nr": a.pr_nr,
        "pause_grund": a.pause_grund.value,
    }


def _name(n: Nutzer | None) -> str | None:
    return n.username if n is not None else None


class DjangoSpeicher:
    def __init__(self, projekt: Projekt, uhr: Uhr | None = None) -> None:
        self.projektzeile = projekt
        self.uhr: Uhr = uhr or forgejo_dienste.SystemUhr()
        self._tiefe = 0
        # @-Erwähnung (04 §5, 09 §6 Nr. 1, A449): je Aufgabe die zuletzt in DIESEM äußersten
        # Ereignis angelegte Kommentarzeile und die Empfänger seiner Benachrichtigungen.
        self._kommentarzeile: dict[int, int] = {}
        self._empfaenger: dict[int, list[tuple[list[str], str, str]]] = {}

    # --- Transaktion -----------------------------------------------------------------------

    @contextmanager
    def ereignis(self) -> Iterator[None]:
        """03 §9: `transaction.atomic()` um das äußerste Ereignis. Ein verschachtelter Aufruf
        gehört zur äußeren Transaktion, ohne eigenen Sicherungspunkt (wie `MemSpeicher`): eine
        innen gefangene Ausnahme nimmt nichts zurück, eine Ausnahme außen alles."""
        if self._tiefe:
            yield
            return
        self._tiefe = 1
        self._kommentarzeile, self._empfaenger = {}, {}
        try:
            with transaction.atomic():
                yield
                self._erwaehnung_schreiben()
        finally:
            self._tiefe = 0
            self._kommentarzeile, self._empfaenger = {}, {}

    def _erwaehnung_schreiben(self) -> None:
        """Am Ende des Ereignisses, noch in seiner Transaktion: die Empfänger in die letzte
        Kommentarzeile der Aufgabe aus diesem Ereignis (`nutzlast["kern"]["erwaehnung"]`). Nur
        eine noch offene Zeile wird angefasst; ohne Kommentarzeile im Ereignis keine Erwähnung."""
        for aufgabe_id, meldungen in self._empfaenger.items():
            pk = self._kommentarzeile.get(aufgabe_id)
            if pk is None:
                continue
            zeile = Outbox.objects.filter(pk=pk, zustand=OutboxZustand.OFFEN).first()
            if zeile is None:
                continue
            nutzer = list(dict.fromkeys(n for namen, _, _ in meldungen for n in namen))
            if not nutzer:
                continue
            arten = [
                {"art": art, "text": text}
                for art, text in dict.fromkeys((art, text) for _, art, text in meldungen)
            ]
            nutzlast = dict(zeile.nutzlast)
            erwaehnung = {"nutzer": nutzer, "meldungen": arten}
            nutzlast[KERN] = {**nutzlast[KERN], "erwaehnung": erwaehnung}
            zeile.nutzlast = nutzlast
            zeile.save(update_fields=["nutzlast", "geaendert_am"])

    # --- Nutzer ----------------------------------------------------------------------------

    def _nutzer(self, kennung: str) -> Nutzer:
        """Die Nutzerkennung des Kerns ist der Anmeldename (A434). Eine leere oder unbekannte
        Kennung ist ein Programmfehler: 02 verlangt hier einen Nutzer."""
        if not kennung.strip():
            raise ValueError("Nutzerkennung fehlt")
        try:
            return Nutzer.objects.get(username=kennung)
        except Nutzer.DoesNotExist:
            raise ValueError(f"Unbekannter Nutzer {kennung!r}") from None

    def _nutzer_oder_leer(self, kennung: str | None) -> Nutzer | None:
        return self._nutzer(kennung) if kennung else None

    # --- Aufgabe ---------------------------------------------------------------------------

    def _aufgaben(self) -> Any:
        return m.Aufgabe.objects.filter(projekt=self.projektzeile).select_related("angelegt_von")

    def _zeile(self, aufgabe_id: int, sperren: bool = False) -> m.Aufgabe:
        qs = self._aufgaben()
        if sperren:
            qs = qs.select_for_update(of=("self",))
        try:
            zeile: m.Aufgabe = qs.get(pk=aufgabe_id)
        except m.Aufgabe.DoesNotExist:
            raise KeyError(aufgabe_id) from None
        return zeile

    def _epic_kennung(self, zeile: m.Aufgabe) -> int | None:
        """A274: die Kennung der auslösenden Aufgabe. Sie entsteht vor ihren Unteraufgaben und hat
        darum die kleinste Kennung unter den Aufgaben des Epics (A437)."""
        if zeile.epic_id is None:
            return None
        erste: int | None = (
            m.Aufgabe.objects.filter(epic_id=zeile.epic_id)
            .order_by("pk")
            .values_list("pk", flat=True)
            .first()
        )
        return erste

    def _epic_fuer(self, ausloeser_id: int) -> m.Epic:
        """Das Epic der auslösenden Aufgabe; hat sie noch keins, entsteht es (Titel aus der
        Outbox-Zeile `epic:<id>`, A437)."""
        ausloeser = self._zeile(ausloeser_id, sperren=True)
        if ausloeser.epic_id is not None:
            return m.Epic.objects.get(pk=ausloeser.epic_id)
        epic = m.Epic.objects.create(projekt=self.projektzeile, titel="")
        m.Aufgabe.objects.filter(pk=ausloeser.pk).update(epic=epic)
        return epic

    def _aufgabe_kern(self, z: m.Aufgabe) -> kette.Aufgabe:
        return kette.Aufgabe(
            id=z.pk,
            kette=Kette(z.kette),
            zustand=AufgabeZustand(z.zustand),
            schritt=z.schritt,
            klasse=Klasse(z.klasse),
            sperrliste=tuple(z.sperrliste),
            plan_entwurf=z.plan_entwurf,
            plan=z.plan,
            plan_runde=z.plan_runde,
            plan_grenze=z.plan_grenze,
            pruef_runde=z.pruef_runde,
            durchgang=z.durchgang,
            nacharbeit=tuple(z.nacharbeit),
            issue_nr=z.issue_nr,
            titel=z.titel,
            beschreibung=z.beschreibung,
            epic=self._epic_kennung(z),
            zweig=z.zweig,
            basis_commit=z.basis_commit,
            kopf_commit=z.kopf_commit,
            pr_nr=z.pr_nr,
            merge_commit=z.merge_commit,
            pause_grund=PauseGrund(z.pause_grund),
            angelegt_von=z.angelegt_von.username,
            projekt=self.projektzeile.kurz,
            version=z.version,
        )

    def _aufgabe_schreiben(self, z: m.Aufgabe, a: kette.Aufgabe) -> None:
        """Alle Felder des Kern-Datensatzes; `hand_paket` und die Zeitstempel bleiben."""
        if a.projekt not in ("", self.projektzeile.kurz):
            raise ValueError(
                f"Aufgabe des Projekts {a.projekt!r} im Speicher {self.projektzeile.kurz!r}"
            )
        z.kette = a.kette.value
        z.zustand = a.zustand.value
        z.schritt = a.schritt
        z.klasse = a.klasse.value
        z.sperrliste = list(a.sperrliste)
        z.plan_entwurf = dict(a.plan_entwurf) if a.plan_entwurf is not None else None
        z.plan = dict(a.plan) if a.plan is not None else None
        z.plan_runde = a.plan_runde
        z.plan_grenze = a.plan_grenze
        z.pruef_runde = a.pruef_runde
        z.durchgang = a.durchgang
        z.nacharbeit = [dict(x) for x in a.nacharbeit]
        z.issue_nr = a.issue_nr
        z.titel = a.titel
        z.beschreibung = a.beschreibung
        z.epic = self._epic_fuer(a.epic) if a.epic is not None else None
        z.zweig = a.zweig
        z.basis_commit = a.basis_commit
        z.kopf_commit = a.kopf_commit
        z.pr_nr = a.pr_nr
        z.merge_commit = a.merge_commit
        z.pause_grund = a.pause_grund.value
        z.angelegt_von = self._nutzer(a.angelegt_von)
        z.version = a.version

    def aufgabe_neu(self, aufgabe: kette.Aufgabe) -> kette.Aufgabe:
        z = m.Aufgabe(projekt=self.projektzeile)
        self._aufgabe_schreiben(z, aufgabe)
        z.save()
        return self._aufgabe_kern(self._zeile(z.pk))

    def aufgabe_sperren(self, aufgabe_id: int) -> kette.Aufgabe:
        return self._aufgabe_kern(self._zeile(aufgabe_id, sperren=True))

    def umgebung_sperren(self, art: str) -> None:
        # Nach der Aufgabe gesperrt, in jedem Ereignis in dieser Reihenfolge: keine Verklemmung.
        list(Umgebung.objects.select_for_update().filter(projekt=self.projektzeile, art=art))

    def aufgabe_lesen(self, aufgabe_id: int) -> kette.Aufgabe:
        """Ohne Sperre, außerhalb eines Ereignisses (der Versand hält keine Transaktion, A431)."""
        return self._aufgabe_kern(self._zeile(aufgabe_id))

    def aufgabe_zu_issue(self, issue_nr: int) -> kette.Aufgabe | None:
        z = self._aufgaben().filter(issue_nr=issue_nr).first()
        return self._aufgabe_kern(z) if z is not None else None

    def aufgabe_speichern(self, aufgabe: kette.Aufgabe) -> None:
        z = self._zeile(aufgabe.id)
        # 03 Z.122: Die Freigabe setzt `zweig` und reiht in derselben Transaktion den Job
        # `zweig_vorbereiten` ein. Hier schreibt jede Freigabe (plan- und f-freigabe) das Feld.
        zweig_neu = not z.zweig and bool(aufgabe.zweig) and not aufgabe.basis_commit
        self._aufgabe_schreiben(z, aufgabe)
        z.save()
        if zweig_neu:
            from schwabencode_web.aufgaben import tasks  # tasks → zweig → speicher

            tasks.zweig_vorbereiten_einreihen(z.pk, self.projektzeile.pk)

    # --- Lauf ------------------------------------------------------------------------------

    def _lauf_kern(self, x: m.Schrittlauf) -> kette.Lauf:
        return kette.Lauf(
            id=x.pk,
            aufgabe_id=x.aufgabe_id,
            schritt=x.schritt,
            art=LaufArt(x.art),
            zustand=LaufZustand(x.zustand),
            runde=x.runde,
            ausgeloest_von=_name(x.ausgeloest_von),
            ausgefuehrt_von=_name(x.ausgefuehrt_von),
            entschieden_von=_name(x.entschieden_von),
            grund=x.grund,
            ausgabe=x.ausgabe if x.ausgabe is not None else {},
            eingabe=x.eingabe,
            rohausgaben=tuple(x.rohausgaben),
            definition_hash=x.definition_hash,
            definition_quelle=x.definition_quelle,
            modellprofil=x.modellprofil,
            fehler=x.fehler,
            begonnen_am=x.begonnen_am,
            eingabe_hash=x.eingabe_hash,
            gekuerzt=x.gekuerzt,
            modell=x.modell,
            beendet_am=x.beendet_am,
            dauer_ms=x.dauer_ms,
            token_eingabe=x.token_eingabe,
            token_ausgabe=x.token_ausgabe,
            prioritaet=x.prioritaet,
            nummer=x.nummer,
        )

    def _lauf_schreiben(self, x: m.Schrittlauf, lauf: kette.Lauf) -> None:
        """Alle Felder des Kern-Datensatzes; `kommentar_id` (setzt der Versand) und `protokoll`
        bleiben unberührt."""
        x.schritt = lauf.schritt
        x.art = lauf.art.value
        x.zustand = lauf.zustand.value
        x.runde = lauf.runde
        x.ausgeloest_von = self._nutzer_oder_leer(lauf.ausgeloest_von)
        x.ausgefuehrt_von = self._nutzer_oder_leer(lauf.ausgefuehrt_von)
        x.entschieden_von = self._nutzer_oder_leer(lauf.entschieden_von)
        x.grund = lauf.grund
        x.ausgabe = dict(lauf.ausgabe) if lauf.ausgabe else None
        # A436: ein Lauf ohne Paket trägt JSON-null; die Spalte bleibt Pflicht wie in 02 Z.178.
        x.eingabe = lauf.eingabe if lauf.eingabe is not None else Value(None, JSONField())
        x.rohausgaben = list(lauf.rohausgaben)
        x.definition_hash = lauf.definition_hash
        x.definition_quelle = lauf.definition_quelle
        x.modellprofil = lauf.modellprofil
        x.fehler = lauf.fehler
        x.begonnen_am = lauf.begonnen_am
        x.eingabe_hash = lauf.eingabe_hash
        x.gekuerzt = lauf.gekuerzt
        x.modell = lauf.modell
        x.beendet_am = lauf.beendet_am
        x.dauer_ms = lauf.dauer_ms
        x.token_eingabe = lauf.token_eingabe
        x.token_ausgabe = lauf.token_ausgabe
        x.prioritaet = lauf.prioritaet
        x.nummer = lauf.nummer

    _LAUF_FELDER = (
        "schritt art zustand runde ausgeloest_von ausgefuehrt_von entschieden_von grund ausgabe "
        "eingabe rohausgaben modellprofil fehler begonnen_am "
        "eingabe_hash gekuerzt modell beendet_am dauer_ms token_eingabe token_ausgabe prioritaet "
        "nummer geaendert_am"
    ).split()

    def laeufe(self, aufgabe_id: int) -> tuple[kette.Lauf, ...]:
        qs = m.Schrittlauf.objects.filter(
            aufgabe_id=aufgabe_id, aufgabe__projekt=self.projektzeile
        ).select_related("ausgeloest_von", "ausgefuehrt_von", "entschieden_von")
        return tuple(self._lauf_kern(x) for x in qs.order_by("pk"))

    def lauf_anlegen(self, lauf: kette.Lauf) -> kette.Lauf:
        x = m.Schrittlauf(aufgabe=self._zeile(lauf.aufgabe_id))
        self._lauf_schreiben(x, lauf)
        x.save()
        return kette.Lauf(**{**lauf.__dict__, "id": x.pk})

    def lauf_aendern(self, lauf: kette.Lauf) -> None:
        try:
            x = m.Schrittlauf.objects.get(
                pk=lauf.id, aufgabe_id=lauf.aufgabe_id, aufgabe__projekt=self.projektzeile
            )
        except m.Schrittlauf.DoesNotExist:
            raise KeyError(lauf.id) from None
        self._lauf_schreiben(x, lauf)
        x.save(update_fields=self._LAUF_FELDER)

    # --- Befund ----------------------------------------------------------------------------

    def _befund_kern(self, b: m.Befund) -> BefundSatz:
        weitere = (
            m.Befund.weitere_laeufe.through.objects.filter(befund_id=b.pk)
            .order_by("id")
            .values_list("schrittlauf_id", flat=True)
        )
        return befund_satz(b, tuple(weitere))

    def _befund_schreiben(self, b: m.Befund, s: BefundSatz) -> None:
        inhalt = s.befund
        pruefung = kern_befund.als_dict(inhalt)["pruefung"]
        b.lauf_id = s.lauf
        b.quelle = s.quelle
        b.art = inhalt.art
        b.schwere = inhalt.schwere.value
        b.datei = inhalt.datei or ""
        b.zeile = inhalt.zeile
        b.titel = inhalt.titel
        b.stelle = inhalt.stelle
        b.folge = inhalt.folge
        b.vorschlag = inhalt.vorschlag
        # A438: Prüfvorschlag der KI und Ergebnis der Belegprüfung (02 Z.210).
        b.beleg = (
            {"pruefung": pruefung, "ergebnis": s.beleg}
            if pruefung is not None or s.beleg is not None
            else None
        )
        b.status = s.status.value
        b.status_grund = s.status_grund
        b.entschieden_von = self._nutzer_oder_leer(s.entschieden_von or None)

    def _weitere_setzen(self, b: m.Befund, laeufe: tuple[int, ...]) -> None:
        """M2M in der Reihenfolge des Kerns: die Zwischentabelle hält sie über ihre Kennung."""
        durch = m.Befund.weitere_laeufe.through
        jetzt = list(
            durch.objects.filter(befund_id=b.pk)
            .order_by("id")
            .values_list("schrittlauf_id", flat=True)
        )
        if jetzt == list(laeufe):
            return
        b.weitere_laeufe.clear()
        durch.objects.bulk_create([durch(befund_id=b.pk, schrittlauf_id=n) for n in laeufe])

    def befund_anlegen(self, satz: BefundSatz) -> None:
        b = m.Befund(
            aufgabe=self._zeile(satz.aufgabe), fingerabdruck=satz.fingerabdruck, runde=satz.runde
        )
        self._befund_schreiben(b, satz)
        b.save()
        self._weitere_setzen(b, satz.weitere_laeufe)

    def befunde(self, aufgabe_id: int, runde: int) -> tuple[BefundSatz, ...]:
        qs = m.Befund.objects.filter(
            aufgabe_id=aufgabe_id, aufgabe__projekt=self.projektzeile, runde=runde
        ).select_related("entschieden_von")
        return tuple(self._befund_kern(b) for b in qs.order_by("pk"))

    def befund_aendern(self, satz: BefundSatz) -> None:
        try:
            b = m.Befund.objects.get(
                aufgabe_id=satz.aufgabe,
                aufgabe__projekt=self.projektzeile,
                runde=satz.runde,
                fingerabdruck=satz.fingerabdruck,
            )
        except m.Befund.DoesNotExist:
            raise KeyError(satz.fingerabdruck) from None
        self._befund_schreiben(b, satz)
        b.save()
        self._weitere_setzen(b, satz.weitere_laeufe)

    # --- Chat und Notiz --------------------------------------------------------------------

    def chatnachricht_anlegen(self, nachricht: kette.Chatnachricht) -> kette.Chatnachricht:
        m.Chatnachricht.objects.create(
            aufgabe=self._zeile(nachricht.aufgabe_id),
            rolle=nachricht.rolle.value,
            nutzer=self._nutzer_oder_leer(nachricht.nutzer),
            text=nachricht.text,
            lauf_id=nachricht.lauf,
        )
        return nachricht

    def chatnachrichten(self, aufgabe_id: int) -> tuple[kette.Chatnachricht, ...]:
        qs = m.Chatnachricht.objects.filter(
            aufgabe_id=aufgabe_id, aufgabe__projekt=self.projektzeile
        ).select_related("nutzer")
        return tuple(
            kette.Chatnachricht(
                aufgabe_id=c.aufgabe_id,
                rolle=kette.ChatRolle(c.rolle),
                text=c.text,
                nutzer=_name(c.nutzer),
                lauf=c.lauf_id,
            )
            for c in qs.order_by("pk")
        )

    def notiz_anlegen(self, notiz: kette.Notiz) -> kette.Notiz:
        kid = notiz.forgejo_kommentar_id
        # Vorher prüfen: ein Fehler der Datenbank ließe die Transaktion des Ereignisses unbrauchbar
        # zurück. Die Eindeutigkeit in der Datenbank bleibt die Sicherung.
        if kid is not None and m.Notiz.objects.filter(forgejo_kommentar_id=kid).exists():
            raise NotizDoppelt(kid)
        m.Notiz.objects.create(
            aufgabe=self._zeile(notiz.aufgabe_id),
            quelle=notiz.quelle.value,
            autor_name=notiz.autor_name,
            text=notiz.text,
            forgejo_kommentar_id=kid,
        )
        return notiz

    def notizen(self, aufgabe_id: int) -> tuple[kette.Notiz, ...]:
        qs = m.Notiz.objects.filter(aufgabe_id=aufgabe_id, aufgabe__projekt=self.projektzeile)
        return tuple(
            kette.Notiz(
                aufgabe_id=n.aufgabe_id,
                quelle=kette.NotizQuelle(n.quelle),
                autor_name=n.autor_name,
                text=n.text,
                forgejo_kommentar_id=n.forgejo_kommentar_id,
            )
            for n in qs.order_by("pk")
        )

    # --- Outbox ----------------------------------------------------------------------------

    def _outbox_des_kerns(self, aufgabe_id: int) -> Any:
        epic_zeilen = Q(epic__isnull=False, nutzlast__kern__schluessel=f"epic:{aufgabe_id}")
        return Outbox.objects.filter(
            Q(aufgabe_id=aufgabe_id) | epic_zeilen,
            projekt=self.projektzeile,
            nutzlast__has_key=KERN,
        ).order_by("pk")

    def outbox_zeilen(self, aufgabe_id: int) -> tuple[kette.OutboxEintrag, ...]:
        return tuple(
            kette.OutboxEintrag(
                z.aktion, z.nutzlast[KERN]["schluessel"], dict(z.nutzlast[KERN]["daten"])
            )
            for z in self._outbox_des_kerns(aufgabe_id)
        )

    def outbox_anlegen(self, aufgabe_id: int, eintrag: kette.OutboxEintrag) -> None:
        """Eine Zeile nach 04 §6 (Schlüssel, `folge`, Einreihen nach dem Commit) über
        `forgejo.dienste.outbox_anlegen`. Der Kern-Schlüssel steht in der Nutzlast und hält das
        Anlegen idempotent (A440). `epic:<id>` ist eine Zeile am Epic (A437)."""
        if Outbox.objects.filter(
            projekt=self.projektzeile, nutzlast__kern__schluessel=eintrag.schluessel
        ).exists():
            return
        daten = dict(eintrag.daten)
        kern: dict[str, Any] = {"schluessel": eintrag.schluessel, "daten": daten}
        aufgabe = self._zeile(aufgabe_id)
        lauf = None
        if "lauf" in daten and eintrag.aktion.startswith("kommentar_"):
            lauf = m.Schrittlauf.objects.get(pk=int(daten["lauf"]), aufgabe=aufgabe)
            # 04 §5 Z.122: `stand` ist der Stand NACH der Wirkung dieses Laufs. Der Dienst legt
            # die Zeile nach dem Speichern der Felder an; gesendet wird sie vielleicht später
            # (A445). Ebenso der Zustand des Laufs, den der Kommentar meldet.
            kern["stand"] = stand_der_aufgabe(self._aufgabe_kern(aufgabe))
            kern["zustand"] = lauf.zustand
        nutzlast = {**daten, KERN: kern}
        if eintrag.schluessel.startswith("epic:"):
            epic = self._epic_fuer(int(eintrag.schluessel.split(":", 1)[1]))
            if not epic.titel and isinstance(daten.get("titel"), str):
                epic.titel = daten["titel"]
                epic.save(update_fields=["titel", "geaendert_am"])
            forgejo_dienste.outbox_anlegen(
                projekt=self.projektzeile,
                aktion=eintrag.aktion,
                nutzlast=nutzlast,
                jetzt=self.uhr.jetzt(),
                epic=epic,
            )
            return
        zeile = forgejo_dienste.outbox_anlegen(
            projekt=self.projektzeile,
            aktion=eintrag.aktion,
            nutzlast=nutzlast,
            jetzt=self.uhr.jetzt(),
            aufgabe=aufgabe,
            lauf=lauf,
        )
        if zeile is not None and self._tiefe and eintrag.aktion.startswith("kommentar_"):
            self._kommentarzeile[aufgabe_id] = zeile.pk

    # --- Benachrichtigung ------------------------------------------------------------------

    def benachrichtigung_anlegen(self, aufgabe_id: int, meldung: kette.Benachrichtigung) -> None:
        """Je Empfänger eine Zeile (02 Z.316). Ohne `nutzer` alle aktiven Nutzer mit mindestens
        der Rolle `rolle` im Projekt (A191, A439). Eine gleiche offene Zeile entsteht nicht
        zweimal (02 Z.325)."""
        a = self._zeile(aufgabe_id)
        if meldung.nutzer:
            empfaenger = [self._nutzer(meldung.nutzer)]
        else:
            rollen = [r.value for r in _ROLLEN[_ROLLEN.index(meldung.rolle) :]]
            empfaenger = list(
                Nutzer.objects.filter(
                    rollen__projekt=self.projektzeile, rollen__rolle__in=rollen, is_active=True
                )
                .distinct()
                .order_by("pk")
            )
        if self._tiefe and meldung.art != Ereignis.STOERUNG:  # 09 §6: Störung ohne Erwähnung
            namen = [n.username for n in empfaenger]
            self._empfaenger.setdefault(aufgabe_id, []).append((namen, meldung.art, meldung.text))
        for n in empfaenger:
            offen = Benachrichtigung.objects.filter(
                nutzer=n,
                aufgabe=a,
                schritt=a.schritt,
                ereignis=meldung.art,
                erledigt_am__isnull=True,
            )
            if not offen.exists():
                Benachrichtigung.objects.create(
                    nutzer=n,
                    projekt=self.projektzeile,
                    aufgabe=a,
                    ereignis=meldung.art,
                    schritt=a.schritt,
                    text=meldung.text,
                )

    # --- Projekt und Deploy ----------------------------------------------------------------

    def _umgebungen(self) -> set[str]:
        return set(Umgebung.objects.filter(projekt=self.projektzeile).values_list("art", flat=True))

    def projekt(self, aufgabe_id: int) -> kette.Projekt:
        """`db_bezug` und `diff_zeilen` stehen nicht in der Datenbank; es gelten die Vorgaben des
        Kern-Datensatzes (A441)."""
        self._zeile(aufgabe_id)
        p = Projekt.objects.get(pk=self.projektzeile.pk)
        arten = self._umgebungen()
        return kette.Projekt(
            hat_int=UmgebungArt.INT in arten,
            hat_live=UmgebungArt.LIVE in arten,
            integration_automatisch=p.integration_automatisch,
            vier_augen=p.vier_augen,
        )

    def projekt_eingerichtet(self, kurz: str) -> bool:
        return Projekt.objects.filter(kurz=kurz, eingerichtet_am__isnull=False).exists()

    def stand_commit_setzen(
        self, aufgabe_id: int, umgebung: str, commit: str, *, smoke_gescheitert: bool = False
    ) -> None:
        self._zeile(aufgabe_id)
        geaendert = Umgebung.objects.filter(projekt=self.projektzeile, art=umgebung).update(
            stand_commit=commit, stand_am=self.uhr.jetzt(), smoke_gescheitert=smoke_gescheitert
        )
        if geaendert != 1:
            raise KeyError(umgebung)

    def deploy_fakten(self, aufgabe_id: int, umgebung: str) -> tuple[DeployUmgebung, Projektdaten]:
        """Was die Datenbank weiß. Tatsachen aus Git, Skript und SSH-Test stehen hier nicht und
        gelten als nicht erfüllt: die Vorprüfung scheitert, statt ungeprüft durchzulassen (A442)."""
        self._zeile(aufgabe_id)
        p = Projekt.objects.get(pk=self.projektzeile.pk)
        u = (
            Umgebung.objects.filter(projekt=self.projektzeile, art=umgebung)
            .select_related("ssh")
            .first()
        )
        gescheitert = Outbox.objects.filter(
            aufgabe_id=aufgabe_id, zustand=OutboxZustand.GESCHEITERT
        ).count()
        andere = set(
            m.Schrittlauf.objects.filter(
                aufgabe__projekt=self.projektzeile,
                schritt=f"deploy-{'integration' if umgebung == 'int' else 'live'}",
                zustand__in=(m.LaufZustand.WARTEND, m.LaufZustand.LAEUFT),
            )
            .exclude(aufgabe_id=aufgabe_id)
            .values_list("zustand", flat=True)
        )
        return (
            DeployUmgebung(umgebung, u.stand_commit if u is not None else ""),
            Projektdaten(
                jetzt=self.uhr.jetzt(),
                merge_im_hauptzweig=False,
                deploy_sh_vorhanden=False,
                ssh_test_ok=u is not None and zuletzt_bestanden(u.ssh),
                ssh_test_zeit=u.ssh.zuletzt_geprueft_am if u is not None else None,
                automatisch_int=p.integration_automatisch,
                hat_int_umgebung=UmgebungArt.INT in self._umgebungen(),
                gescheiterte_outbox=gescheitert,
                stand_ist_vorfahre=False,
                andere_deploys_aktiv=m.LaufZustand.LAEUFT in andere,
                andere_deploys_wartend=m.LaufZustand.WARTEND in andere,
            ),
        )
