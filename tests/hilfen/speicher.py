"""Speicher im Arbeitsspeicher für die Tests des Dienstes (setzt `schnittstellen.Speicher` um)."""

import copy
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime

from schwabencode_kern.befund import BefundSatz, Dateiliste
from schwabencode_kern.deploy import DeployUmgebung, Projektdaten
from schwabencode_kern.kette import (
    Aufgabe,
    Benachrichtigung,
    Chatnachricht,
    Lauf,
    Notiz,
    NotizDoppelt,
    OutboxEintrag,
    Projekt,
)

NUTZER = "nutzer-test"  # undurchsichtige Nutzerkennung für `chat_nachricht` (A99)


class MemHauptzweig:
    """`dienst.Hauptzweigleser` im Arbeitsspeicher (A576, A585): der Stand des Hauptzweigs als
    Pfad → Inhalt. Eine Klasse auf Modulebene, denn Eigenschaftstests kopieren den Dienst per
    pickle. `aufrufe` zählt die Aufrufe (Spion für E2)."""

    def __init__(self, dateien: Mapping[str, str] | None = None) -> None:
        self.dateien = dict(dateien or {})
        self.aufrufe = 0

    def __call__(self) -> Dateiliste:
        self.aufrufe += 1
        return Dateiliste(self.dateien, self.dateien.get)


class MemSpeicher:
    def __init__(self, projekt: Projekt | None = None) -> None:
        self.aufgaben: dict[int, Aufgabe] = {}
        self.gesperrte_umgebungen: list[str] = []
        self.laeufe_je: dict[int, list[Lauf]] = {}
        self.outbox: dict[int, list[OutboxEintrag]] = {}
        self.chat: dict[int, list[Chatnachricht]] = {}
        self.notizen_je: dict[int, list[Notiz]] = {}
        self.meldungen: list[tuple[int, Benachrichtigung]] = []
        self.projekt_wert = projekt or Projekt()
        # A178: `projekt_eingerichtet` antwortet mit `eingerichtet` und merkt sich die Kennung.
        self.eingerichtet = True
        self.eingerichtet_gefragt: list[str] = []
        self.deploy = (
            DeployUmgebung("live"),
            Projektdaten(
                jetzt=datetime(2026, 12, 7, 12, 0, tzinfo=UTC),
                merge_im_hauptzweig=True,
                deploy_sh_vorhanden=True,
                ssh_test_ok=True,
                ssh_test_zeit=datetime(2026, 12, 7, 11, 0, tzinfo=UTC),
            ),
        )
        self.befund_saetze: list[BefundSatz] = []
        self.stand_commits: list[tuple[int, str, str]] = []
        self.smoke_gescheitert: dict[str, bool] = {}
        self._lauf_nr = 0
        self._tiefe = 0

    @contextmanager
    def ereignis(self) -> Iterator[None]:
        """Die Transaktion des Ereignisses (03 §9): bei jeder Ausnahme zurück auf den Stand davor,
        das ganze `__dict__` wird durch die Kopie ersetzt. Ein verschachtelter Aufruf gehört zur
        äußeren Transaktion und reicht die Ausnahme nur durch."""
        if self._tiefe:
            yield
            return
        stand = copy.deepcopy(self.__dict__)
        self._tiefe = 1
        try:
            yield
        except BaseException:
            self.__dict__.clear()
            self.__dict__.update(stand)
            raise
        self._tiefe = 0

    def aufgabe_neu(self, aufgabe: Aufgabe) -> Aufgabe:
        neu = replace(aufgabe, id=len(self.aufgaben) + 1)
        self.aufgaben[neu.id] = neu
        self.laeufe_je[neu.id] = []
        self.outbox[neu.id] = []
        self.chat[neu.id] = []
        self.notizen_je[neu.id] = []
        return neu

    def aufgabe_sperren(self, aufgabe_id: int) -> Aufgabe:
        return self.aufgaben[aufgabe_id]

    def umgebung_sperren(self, art: str) -> None:
        self.gesperrte_umgebungen.append(art)

    def aufgabe_zu_issue(self, issue_nr: int) -> Aufgabe | None:
        return next((a for a in self.aufgaben.values() if a.issue_nr == issue_nr), None)

    def befund_anlegen(self, satz: BefundSatz) -> None:
        self.befund_saetze.append(satz)

    def befunde(self, aufgabe_id: int, runde: int) -> tuple[BefundSatz, ...]:
        return tuple(x for x in self.befund_saetze if (x.aufgabe, x.runde) == (aufgabe_id, runde))

    def befund_aendern(self, satz: BefundSatz) -> None:
        schluessel = (satz.aufgabe, satz.runde, satz.fingerabdruck)
        for i, x in enumerate(self.befund_saetze):
            if (x.aufgabe, x.runde, x.fingerabdruck) == schluessel:
                self.befund_saetze[i] = satz
                return
        raise KeyError(satz.fingerabdruck)

    def aufgabe_speichern(self, aufgabe: Aufgabe) -> None:
        self.aufgaben[aufgabe.id] = aufgabe

    def laeufe(self, aufgabe_id: int) -> tuple[Lauf, ...]:
        return tuple(self.laeufe_je[aufgabe_id])

    def lauf_anlegen(self, lauf: Lauf) -> Lauf:
        self._lauf_nr += 1
        neu = replace(lauf, id=self._lauf_nr)
        self.laeufe_je[lauf.aufgabe_id].append(neu)
        return neu

    def lauf_aendern(self, lauf: Lauf) -> None:
        liste = self.laeufe_je[lauf.aufgabe_id]
        for i, x in enumerate(liste):
            if x.id == lauf.id:
                # Die Herkunft ist nach der Anlage unveränderlich (wie im Django-Speicher).
                liste[i] = replace(
                    lauf, definition_hash=x.definition_hash, definition_quelle=x.definition_quelle
                )
                return
        raise KeyError(lauf.id)

    def chatnachricht_anlegen(self, nachricht: Chatnachricht) -> Chatnachricht:
        self.chat[nachricht.aufgabe_id].append(nachricht)
        return nachricht

    def chatnachrichten(self, aufgabe_id: int) -> tuple[Chatnachricht, ...]:
        return tuple(self.chat[aufgabe_id])

    def notiz_anlegen(self, notiz: Notiz) -> Notiz:
        kid = notiz.forgejo_kommentar_id
        if kid is not None and any(
            n.forgejo_kommentar_id == kid for liste in self.notizen_je.values() for n in liste
        ):
            raise NotizDoppelt(kid)
        self.notizen_je[notiz.aufgabe_id].append(notiz)
        return notiz

    def notizen(self, aufgabe_id: int) -> tuple[Notiz, ...]:
        return tuple(self.notizen_je[aufgabe_id])

    def outbox_zeilen(self, aufgabe_id: int) -> tuple[OutboxEintrag, ...]:
        return tuple(self.outbox[aufgabe_id])

    def outbox_anlegen(self, aufgabe_id: int, eintrag: OutboxEintrag) -> None:
        if any(z.schluessel == eintrag.schluessel for z in self.outbox[aufgabe_id]):
            return
        self.outbox[aufgabe_id].append(eintrag)

    def benachrichtigung_anlegen(self, aufgabe_id: int, meldung: Benachrichtigung) -> None:
        self.meldungen.append((aufgabe_id, meldung))

    def projekt(self, aufgabe_id: int) -> Projekt:
        return self.projekt_wert

    def projekt_eingerichtet(self, kurz: str) -> bool:
        self.eingerichtet_gefragt.append(kurz)
        return self.eingerichtet

    def stand_commit_setzen(
        self, aufgabe_id: int, umgebung: str, commit: str, *, smoke_gescheitert: bool = False
    ) -> None:
        self.stand_commits.append((aufgabe_id, umgebung, commit))
        self.smoke_gescheitert[umgebung] = smoke_gescheitert

    def deploy_fakten(self, aufgabe_id: int, umgebung: str) -> tuple[DeployUmgebung, Projektdaten]:
        return replace(self.deploy[0], art=umgebung), self.deploy[1]
