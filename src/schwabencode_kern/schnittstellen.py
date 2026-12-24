# SPDX-License-Identifier: EUPL-1.2
"""Protokolle, über die der Kern von außen bekommt, was er braucht (docs/spec/01 §3).

Der Kern kennt weder Django noch eine Datenbank. Django setzt `Speicher` und `Ratenspeicher` mit
dem ORM um, die Tests mit Objekten im Arbeitsspeicher.
"""

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from schwabencode_kern.befund import BefundSatz
from schwabencode_kern.deploy import DeployUmgebung, Projektdaten
from schwabencode_kern.kette import (
    Aufgabe,
    Benachrichtigung,
    Chatnachricht,
    Lauf,
    Notiz,
    OutboxEintrag,
    Projekt,
)


class Uhr(Protocol):
    def jetzt(self) -> datetime: ...

    def schlafen(self, sekunden: float) -> None:
        """Wartet. Die echte Uhr schläft, die Uhr der Tests rückt nur die Zeit vor."""
        ...


class Melder(Protocol):
    """Nimmt Meldungen an Menschen entgegen, die nicht in die Kette gehören (Warnungen)."""

    def melden(self, text: str) -> None: ...


class Speicher(Protocol):
    """Alles, was `dienst` lesen und schreiben darf. Jeder Aufruf läuft in der Transaktion des
    Ereignisses (03 §9; der Dienst öffnet sie über `ereignis()`): `aufgabe_sperren` ist das
    `select_for_update`."""

    def ereignis(self) -> AbstractContextManager[None]:
        """Die Transaktion des Ereignisses (03 §9). `dienst` öffnet sie um jedes öffentliche
        Ereignis; bei jeder Ausnahme, auch `Abgelehnt`, nimmt der Speicher alles zurück. Ein
        verschachtelter Aufruf gehört zur äußeren Transaktion. Django: `transaction.atomic()`."""
        ...

    def aufgabe_neu(self, aufgabe: Aufgabe) -> Aufgabe: ...

    def aufgabe_sperren(self, aufgabe_id: int) -> Aufgabe: ...

    def umgebung_sperren(self, art: str) -> None:
        """Sperrt die Umgebung `art` (`int`, `live`) des Projekts bis zum Ende des Ereignisses:
        Zwei Aufgaben lösen ihren Deploy dorthin nur nacheinander aus (A1692)."""
        ...

    def aufgabe_zu_issue(self, issue_nr: int) -> Aufgabe | None:
        """Die Aufgabe, die zu diesem Issue gehört (03 §8, `aufgabe_aus_issue`), sonst `None`."""
        ...

    def aufgabe_speichern(self, aufgabe: Aufgabe) -> None: ...

    def befund_anlegen(self, satz: BefundSatz) -> None:
        """Legt den Befund an (02 Z.192–214); Schlüssel: `aufgabe`, `runde`, `fingerabdruck`."""
        ...

    def befunde(self, aufgabe_id: int, runde: int) -> tuple[BefundSatz, ...]:
        """Die gespeicherten Befunde dieser Runde in Anlegereihenfolge (Plan- und Code-Befunde)."""
        ...

    def befund_aendern(self, satz: BefundSatz) -> None:
        """Ersetzt den Befund mit gleicher (`aufgabe`, `runde`, `fingerabdruck`)."""
        ...

    def laeufe(self, aufgabe_id: int) -> tuple[Lauf, ...]: ...

    def lauf_anlegen(self, lauf: Lauf) -> Lauf: ...

    def lauf_aendern(self, lauf: Lauf) -> None: ...

    def chatnachricht_anlegen(self, nachricht: Chatnachricht) -> Chatnachricht: ...

    def chatnachrichten(self, aufgabe_id: int) -> tuple[Chatnachricht, ...]:
        """Der Verlauf dieser Aufgabe, älteste zuerst (02 Z.228–237), ungelöscht (02 §6)."""
        ...

    def notiz_anlegen(self, notiz: Notiz) -> Notiz:
        """Legt die Notiz an. Eine schon vergebene `forgejo_kommentar_id` wirft `NotizDoppelt`
        (02 Z.248: eindeutig, sobald gesetzt)."""
        ...

    def notizen(self, aufgabe_id: int) -> tuple[Notiz, ...]:
        """Die Notizen dieser Aufgabe in Anlegereihenfolge (02 Z.239–248)."""
        ...

    def outbox_zeilen(self, aufgabe_id: int) -> tuple[OutboxEintrag, ...]: ...

    def outbox_anlegen(self, aufgabe_id: int, eintrag: OutboxEintrag) -> None: ...

    def benachrichtigung_anlegen(self, aufgabe_id: int, meldung: Benachrichtigung) -> None: ...

    def projekt(self, aufgabe_id: int) -> Projekt: ...

    def projekt_eingerichtet(self, kurz: str) -> bool:
        """Ob das Projekt mit der Kennung `kurz` eingerichtet ist (02 Z.90 `eingerichtet_am`
        gesetzt). Vorbedingung von `aufgabe_anlegen` (03 Z.213; 04 Z.171, A178)."""
        ...

    def stand_commit_setzen(
        self, aufgabe_id: int, umgebung: str, commit: str, *, smoke_gescheitert: bool = False
    ) -> None:
        """`Umgebung.stand_commit` und `smoke_gescheitert` setzen (03 §5, 10 §4 Punkt 5 und 6).
        `umgebung` ist `int` oder `live`."""
        ...

    def deploy_fakten(
        self, aufgabe_id: int, umgebung: str
    ) -> tuple[DeployUmgebung, Projektdaten]: ...


class Ratenspeicher(Protocol):
    """Zeile des Ratenstands eines Forgejo-Zugangs: sperren, lesen, schreiben (04, 08).

    Bleibt, weil 01 §3 ihn nennt (A292). Im Betrieb trägt `forgejo.Ratenzeile` Eimer und
    Schutzschalter (A421); dieses Protokoll hat keinen Aufrufer."""

    def sperren(self, schluessel: str) -> None: ...

    def lesen(self, schluessel: str) -> tuple[float, float]: ...

    def schreiben(self, schluessel: str, stand: tuple[float, float]) -> None: ...
