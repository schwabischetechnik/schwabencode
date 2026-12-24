# SPDX-License-Identifier: EUPL-1.2
"""Die Kette: Aufgabe, Lauf und die reine Übergangsfunktion (docs/spec/03 §5 bis §8).

`wirkung` und `zurueckweisung` lesen nur ihre Argumente und liefern, was zu tun ist. Angewendet
wird es von `dienst` in einer Transaktion. Zeit und Speicher kennt dieses Modul nicht.
"""

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.zustand import (
    SCHRITT_NACH_KENNUNG,
    AufgabeZustand,
    Kette,
    Klasse,
    LaufArt,
    LaufZustand,
    PauseGrund,
    Rolle,
    Vorgabe,
    grundkennung,
    schritt,
)

MAX_PRUEF_RUNDE = 3
# Die Werte von `absicht` in schritte/f-ursache/schema.json (Pflichtfeld, enum).
ABSICHTEN = frozenset({"defekt", "gewollt", "gewollt_aber_unsichtbar"})
# 05 Z.339: eine `epic` hat 2 bis 12 Unteraufgaben (die obere Grenze setzt das Schema).
EPIC_MIN_UNTERAUFGABEN = 2
KURZTITEL_MAX = 40
_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
AKTIV = frozenset({LaufZustand.WARTEND, LaufZustand.LAEUFT})
OFFEN_LAUF = frozenset({LaufZustand.WARTEND, LaufZustand.LAEUFT, LaufZustand.ERGEBNIS})
EBENEN_ALLE = ("db", "logik", "effizienz", "redundanz", "security", "slop")
EBENEN_TRIVIAL = ("logik", "slop")
# 03 §7, Zeile „niemand“: kein Überspringen von Hand.
NIE_UEBERSPRINGEN = frozenset(
    {
        "triage",
        "planentwurf",
        "entscheidungen",
        "plankorrektur",
        "plan-freigabe",
        "umsetzung",
        "pruefungen",
        "befunde",
        "pull-request",
        "f-sammeln",
        "f-ursache",
        "f-wege",
        "f-validieren",
        "f-freigabe",
    }
)


_PLAN_SCHRITTE = frozenset(
    {"planentwurf", "plan-review", "entscheidungen", "plankorrektur", "plan-freigabe"}
)
_CODE_SCHRITTE = frozenset({"umsetzung", "pruefungen", "audit", "diff-review", "befunde"})
# Schritte 13 bis 16: ABWEICHUNG von 02 Z.166 („sonst 0“), Entscheidung des Eigentümers, A94.
_NACH_MERGE_SCHRITTE = frozenset(
    {"pull-request", "deploy-integration", "deploy-live", "rueckblick"}
)


class AusgabeFehlt(ValueError):
    """Ein Pflichtfeld der Ausgabe fehlt oder hat die falsche Art (A89).

    Die Kette erfindet keinen Wert dafür. Der Dienst prüft jede Ausgabe vorher gegen das Schema
    (A4g), also ist das ein Programmfehler und kein Fehler der KI."""

    def __init__(self, schritt: str, feld: str, grund: str = "fehlt") -> None:
        super().__init__(f"{schritt}: Pflichtfeld {feld!r} der Ausgabe {grund}")
        self.schritt = schritt
        self.feld = feld


@dataclass(frozen=True)
class Aufgabe:
    id: int
    kette: Kette = Kette.HAUPT
    zustand: AufgabeZustand = AufgabeZustand.AKTIV
    schritt: str = "chat"
    klasse: Klasse = Klasse.UNBESTIMMT
    sperrliste: tuple[str, ...] = ()
    plan_entwurf: Mapping[str, Any] | None = None
    plan: Mapping[str, Any] | None = None
    plan_runde: int = 0
    plan_grenze: int = 3
    pruef_runde: int = 0
    durchgang: int = 0
    # 02 Z.146, 03 Z.89: die Nacharbeit-Planschritte des Durchgangs (Form wie `plan.schritte`),
    # bei jedem Eintritt in `umsetzung` neu gesetzt; leer heißt keine Nacharbeit (A189).
    nacharbeit: tuple[Mapping[str, Any], ...] = ()
    issue_nr: int | None = None
    # 02 Aufgabe `titel`, `beschreibung`: gesetzt beim Anlegen aus Issue, Fehlermeldung, Epic
    # und Folgeaufgabe, beim Chat mit der Annahme des Entwurfs (Kernplan A4r-3, A273).
    titel: str = ""
    beschreibung: str = ""
    # 02 Aufgabe `epic`: Kennung der Aufgabe, deren Entwurf das Epic auslöste, Schlüssel
    # `epic:{id}` der Outbox (A274); leer ohne Epic.
    epic: int | None = None
    zweig: str = ""
    basis_commit: str = ""
    kopf_commit: str = ""
    pr_nr: int | None = None
    merge_commit: str = ""
    pause_grund: PauseGrund = PauseGrund.LEER
    angelegt_von: str = ""  # 02 Z.153; Vorgabe leer nur im Kern, in der Datenbank Pflicht (A172)
    projekt: str = ""  # 02 Z.129: Kennung `Projekt.kurz`, gesetzt vom Dienst (A178); Vorgabe leer
    version: int = 1


@dataclass(frozen=True)
class Lauf:
    id: int
    aufgabe_id: int
    schritt: str
    art: LaufArt
    zustand: LaufZustand
    runde: int = 0  # gesetzt von `aktuelle_runde` beim Anlegen (02 Z.166)
    # 02 Z.170–172: Nutzerkennungen (A4q, A174); leer heißt `None` (vom Programm, nicht gesetzt).
    ausgeloest_von: str | None = None
    ausgefuehrt_von: str | None = None  # nur bei `art = mensch` gesetzt (A175)
    entschieden_von: str | None = None
    grund: str = ""
    ausgabe: Mapping[str, Any] = field(default_factory=dict)
    # 02 Z.178: das vollständige Eingabepaket als JSON-Wert (A96). Bei KI-Läufen die Pakete, wie
    # `ausfuehrer.eingabe_json` sie baut; bei Deploy-Läufen `{"commit": merge_commit}`; sonst None.
    eingabe: Any = None
    # 02 Z.182: alle rohen Modellantworten, auch ungültige und auch bei Fehlschlag (A97).
    rohausgaben: tuple[str, ...] = ()
    # 02 Z.174–175: Hash und Quelle (`anwendung`, `projekt`) der benutzten Schrittdefinition,
    # beim Anlegen gesetzt. Ein Lauf ohne Definition trägt beide leer (A97).
    definition_hash: str = ""
    definition_quelle: str = ""
    # 02 Z.176: Name des Modellprofils; bei KI-Läufen gesetzt, sonst leer (A187).
    modellprofil: str = ""
    # 02 Z.184: Fehlertext bei `fehlgeschlagen` (A4k-3b); `grund` bleibt dort leer.
    fehler: str = ""
    # 02 Z.185: gesetzt von `lauf_begonnen` mit der Zeit des Aufrufers (A4k-3a, Regel 6).
    begonnen_am: datetime | None = None
    # 02 Schrittlauf `eingabe_hash`, `gekuerzt`: aus `eingabe` abgeleitet, wenn ein KI-Lauf sein
    # Paket meldet (Kernplan A4p-2, A268).
    eingabe_hash: str = ""
    gekuerzt: bool = False
    # 02 Schrittlauf `modell`, `beendet_am`, `dauer_ms`, `token_*`: was der Ausführer liefert, und
    # das Ende mit der Zeit des Aufrufers (Kernplan A4r-2, A270). Leer heißt `None` bzw. "".
    modell: str = ""
    beendet_am: datetime | None = None
    dauer_ms: int | None = None
    token_eingabe: int | None = None
    token_ausgabe: int | None = None
    # 02 Schrittlauf `prioritaet`, `nummer`: vom Dienst beim Anlegen gesetzt (A4r-1, A272).
    prioritaet: int = 5
    nummer: int = 0


class ChatRolle(StrEnum):
    """Wer eine Chatnachricht geschrieben hat (02 Z.234). Keine Rolle der Anwendung."""

    NUTZER = "nutzer"
    KI = "ki"
    WERKZEUG = "werkzeug"


ANWENDUNGSNAME = "Schwabencode"
"""Der Name der Anwendung als Urheber eigener Einträge, etwa `Notiz.autor_name` (A101)."""


class NotizQuelle(StrEnum):
    """Woher eine Notiz stammt (02 Z.245)."""

    FORGEJO = "forgejo"
    ANWENDUNG = "anwendung"


@dataclass(frozen=True)
class Chatnachricht:
    """Eine Nachricht im Verlauf des Planungs-Chats (02 Z.228–237, A98).

    `nutzer` ist eine undurchsichtige Nutzerkennung, `None` heißt „leer“. `lauf` ist die Kennung
    des Laufs, der die KI-Antwort erzeugt hat."""

    aufgabe_id: int
    rolle: ChatRolle
    text: str
    nutzer: str | None = None
    lauf: int | None = None


@dataclass(frozen=True)
class Notiz:
    """Ein freier Kommentar aus Forgejo oder ein Hinweis der Anwendung (02 Z.239–248, A98).

    `forgejo_kommentar_id` ist eindeutig, sobald sie gesetzt ist."""

    aufgabe_id: int
    quelle: NotizQuelle
    autor_name: str
    text: str
    forgejo_kommentar_id: int | None = None


class NotizDoppelt(ValueError):
    """Eine Notiz mit schon vergebener `forgejo_kommentar_id` (02 Z.248)."""

    def __init__(self, forgejo_kommentar_id: int) -> None:
        super().__init__(f"Die Forgejo-Kommentarnummer {forgejo_kommentar_id} ist schon vergeben")
        self.forgejo_kommentar_id = forgejo_kommentar_id


def aktuelle_runde(a: Aufgabe, schritt_kennung: str) -> int:
    """Die Runde, die ein Lauf von `schritt_kennung` jetzt trägt (02 Z.166, A93).

    Die einzige Stelle dieser Regel: `Lauf.runde` beim Anlegen und jeder Vergleich „ist dieser
    Lauf aktuell“ (`x.runde == aktuelle_runde(a, x.schritt)`) benutzen sie."""
    kennung = grundkennung(schritt_kennung)
    if kennung in _PLAN_SCHRITTE:
        return a.plan_runde
    if kennung in _CODE_SCHRITTE or kennung in _NACH_MERGE_SCHRITTE:
        return a.durchgang
    return 0


@dataclass(frozen=True)
class Stand:
    """Tatsachen außerhalb von Aufgabe und Lauf, die die Wirkung braucht (Annahme A-kette)."""

    laeufe: tuple[Lauf, ...] = ()
    belegt: int = 0  # belegte Befunde der aktuellen Runde
    offene_faelle: int = 0  # unentschieden oder kritisch vermutet (§6)
    beantwortete_entscheidungen: int = 0
    offene_entscheidungen: int = 1
    diff_zeilen: int = 0
    db_bezug: bool = True
    integration_automatisch: bool = False
    hat_int: bool = True
    hat_live: bool = True
    planschritte: int = 1
    gescheiterte_pruefungen: int = 0
    # 03 Z.89 (A189): die Nacharbeit-Planschritte je belegtem Befund der Runde und je gescheiterter
    # sperrender Prüfung des aktuellen `pruefungen`-Laufs, vom Dienst gebildet.
    nacharbeit_befunde: tuple[Mapping[str, Any], ...] = ()
    nacharbeit_pruefungen: tuple[Mapping[str, Any], ...] = ()
    funde: tuple[str, ...] = ()
    # Quelle `werkzeug_treffer` der `triage` (05 §10.1): `aus_text(Aufgabentext)`, vom Dienst.
    werkzeug_treffer: tuple[str, ...] = ()
    # Quelle: die Ausgabe des angenommenen `f-ursache`. Leer heißt: es gibt keine. Gelesen wird
    # sie nur bei der Annahme von `f-ursache`, dort ist ein leerer Wert ein benannter Fehler.
    absicht: str = ""
    # Fehlerkette: Fixplan je Weg (`minimal`, `strukturell`) aus dem angenommenen `f-validieren`.
    fixplaene: Mapping[str, Any] = field(default_factory=dict)
    # Der Chatverlauf der Aufgabe in Anlagereihenfolge (A100), vom Dienst im Schritt `chat` gefüllt.
    chatverlauf: tuple[Chatnachricht, ...] = ()
    # Umfeld der Programmregeln 9, 10, 11 (05 §10.5, §10.6; A216), vom Dienst gefüllt: die Nummern
    # der offenen Entscheidungen des aktuellen Plans, die beantworteten Nummern (Quelle wie
    # `beantwortete_entscheidungen`), die Fingerabdrücke der belegten Plan-Befunde der Runde und ob
    # die Plankorrektur auf eine Zurückweisung der Freigabe folgt.
    offene_nummern: tuple[int, ...] = ()
    beantwortete_nummern: tuple[int, ...] = ()
    belegte_fingerabdruecke: tuple[str, ...] = ()
    plan_zurueckgewiesen: bool = False


def chat_eintraege(verlauf: Sequence[Chatnachricht]) -> tuple[str, ...]:
    """Rohdaten der Quelle `chat` (05 §10.0): ein Eintrag `rolle: text` je Nachricht (A100)."""
    return tuple(f"{n.rolle.value}: {n.text}" for n in verlauf)


def _verlauf_daten(verlauf: Sequence[Chatnachricht]) -> dict[str, Any]:
    """Nutzlast des Sammelkommentars `chatverlauf` (04 Z.92, A100); der Zitatblock entsteht beim
    Versand."""
    return {
        "hinweis": "chatverlauf",
        "nachrichten": [
            {"rolle": n.rolle.value, "nutzer": n.nutzer or "", "text": n.text} for n in verlauf
        ],
    }


@dataclass(frozen=True)
class NeuerLauf:
    schritt: str
    art: LaufArt
    grund: str = ""


@dataclass(frozen=True)
class OutboxEintrag:
    aktion: str
    schluessel: str
    daten: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Benachrichtigung:
    art: str
    rolle: Rolle
    text: str = ""
    # 02 Z.316: die Nutzerkennung des Empfängers; leer heißt „alle mit `rolle`“ (A191).
    nutzer: str = ""


@dataclass(frozen=True)
class NeueAufgabe:
    """Eine weitere Aufgabe aus einem Epic (05 §10.0): `chat` übersprungen, Schritt `triage`.
    `epic` ist die Kennung der Aufgabe, deren Entwurf das Epic auslöste (A274)."""

    titel: str
    beschreibung: str
    epic: int


@dataclass(frozen=True)
class Wirkung:
    felder: Mapping[str, Any] = field(default_factory=dict)
    neue_laeufe: tuple[NeuerLauf, ...] = ()
    outbox: tuple[OutboxEintrag, ...] = ()
    benachrichtigungen: tuple[Benachrichtigung, ...] = ()
    neue_aufgaben: tuple[NeueAufgabe, ...] = ()


def _klasse(wert: object, vorgabe: Klasse) -> Klasse:
    if isinstance(wert, str):
        try:
            return Klasse(wert)
        except ValueError:
            pass
    return vorgabe


@dataclass(frozen=True)
class Projekt:
    """Projekttatsachen, die die Speicher-Schnittstelle je Aufgabe liefert."""

    hat_int: bool = True
    hat_live: bool = True
    integration_automatisch: bool = False
    db_bezug: bool = True
    diff_zeilen: int = 0
    # 02 Z.88: wer einen Plan von Hand entworfen oder korrigiert hat, gibt ihn nicht selbst frei.
    vier_augen: bool = False


def klassen_max(a: Klasse, b: Klasse) -> Klasse:
    return a if a.rang >= b.rang else b


def pflicht_gross(a: Aufgabe) -> bool:
    return a.klasse is Klasse.GROSS or bool(a.sperrliste)


def ebenen(a: Aufgabe, s: Stand) -> tuple[str, ...]:
    """Audit-Ebenen nach 03 §7."""
    if a.klasse is Klasse.TRIVIAL and not a.sperrliste:
        return EBENEN_TRIVIAL
    return tuple(e for e in EBENEN_ALLE if e != "db" or s.db_bezug or pflicht_gross(a))


def arme(a: Aufgabe) -> tuple[str, ...]:
    return ("diff-review:1", "diff-review:2") if pflicht_gross(a) else ("diff-review:1",)


def erwartet(a: Aufgabe, s: Stand, grund: str) -> tuple[str, ...]:
    """Unterläufe, die für `grund` (audit, diff-review) in diesem Durchgang nötig sind."""
    if grund == "audit":
        return tuple(f"audit:{e}" for e in ebenen(a, s))
    return arme(a)


def unterlaeufe(a: Aufgabe, s: Stand) -> tuple[str, ...]:
    """Die Kennungen der Unterläufe, die `a.schritt` jetzt kennt (03 Z.78–89, A188): `chat` den
    Lauf je Nachricht und den Entwurf; `umsetzung` je Planschritt `umsetzung:<n>`, in der Nacharbeit
    je Nacharbeit-Planschritt `umsetzung:n<n>`, dazu `umsetzung:hand`; `audit` und `diff-review`
    die erwarteten nach 03 §7. Andere Schritte haben keine (leer)."""
    if a.schritt == "chat":
        return ("chat:nachricht", "chat:entwurf")
    if a.schritt == "umsetzung":
        vorsilbe, gesamt = ("n", len(a.nacharbeit)) if a.nacharbeit else ("", s.planschritte)
        return (*(f"umsetzung:{vorsilbe}{n}" for n in range(1, gesamt + 1)), "umsetzung:hand")
    if a.schritt in ("audit", "diff-review"):
        return erwartet(a, s, a.schritt)
    return ()


def anlage_ablehnung(a: Aufgabe, s: Stand, neu: Lauf) -> str | None:
    """Prüfung der Anlage eines Laufs (02 Z.190, A4t-1): höchstens ein Lauf je Aufgabe im Zustand
    `wartend` oder `laeuft`. Gibt `None` zurück, wenn `neu` angelegt werden darf, sonst den Grund.

    Geprüft wird nur, was in `AKTIV` entsteht; Anlagen in Endzuständen und in `ergebnis` sind
    keine aktiven Läufe. Dieselbe Kennung zweimal aktiv ist nie erlaubt. Die beiden Ausnahmen
    kommen aus `erwartet`, keine zweite Liste: im Schritt `audit` die Ebenen, im Schritt
    `diff-review` die Arme, jeweils nur innerhalb eines Durchgangs (gleiche `runde`)."""
    if neu.zustand not in AKTIV:
        return None
    aktive = [x for x in s.laeufe if x.aufgabe_id == a.id and x.zustand in AKTIV]
    if any(x.schritt == neu.schritt for x in aktive):
        return "Es läuft schon ein Lauf"
    if not aktive:
        return None
    if a.schritt in ("audit", "diff-review"):
        erlaubt = erwartet(a, s, a.schritt)
        if neu.schritt in erlaubt and all(
            x.schritt in erlaubt and x.runde == neu.runde for x in aktive
        ):
            return None
    return f"Es läuft schon ein anderer Lauf dieser Aufgabe ({aktive[0].schritt})"


def _fertig(a: Aufgabe, s: Stand, grund: str, neu: str = "") -> bool:
    """Alle Unterläufe von `grund` des Durchgangs sind angenommen (der soeben angenommene gilt)."""
    angenommen = {
        x.schritt
        for x in s.laeufe
        if x.aufgabe_id == a.id
        and x.runde == aktuelle_runde(a, x.schritt)
        and x.zustand is LaufZustand.ANGENOMMEN
        and grundkennung(x.schritt) == grund
        and not (x.art is LaufArt.UEBERSPRUNGEN and a.sperrliste)
    }
    if neu:
        angenommen.add(neu)
    return set(erwartet(a, s, grund)) <= angenommen


def _ki(kennung: str) -> NeuerLauf:
    return NeuerLauf(kennung, LaufArt.KI)


def _rolle_fuer(kennung: str) -> Rolle:
    return Rolle.LEITUNG if schritt(kennung).annahme.value.endswith("pplus") else Rolle.ENTWICKLER


def meldung_mensch(kennung: str) -> Benachrichtigung:
    """Die Meldung, dass der Schritt `kennung` (Grundkennung) auf einen Menschen wartet; auch für
    die wirksame Vorgabe `mensch` ohne KI-Weg (`Dienst._vorgabe_wirksam`, A800)."""
    art = {
        "plan-freigabe": "freigabe_offen",
        "f-freigabe": "freigabe_offen",
        "entscheidungen": "entscheidung_offen",
    }.get(kennung, "handarbeit_offen")
    return Benachrichtigung(art, _rolle_fuer(kennung))


def eintritt(a: Aufgabe, s: Stand, nacharbeit: bool = False) -> Wirkung:
    """Was beim Erreichen von `a.schritt` von selbst geschieht (03 §8, Vorgabe-Läufe, und §7)."""
    k = a.schritt
    st = SCHRITT_NACH_KENNUNG[k]
    trivial = a.klasse is Klasse.TRIVIAL and not a.sperrliste
    if k in ("erkundung", "plan-review") and trivial:
        return Wirkung(neue_laeufe=(NeuerLauf(k, LaufArt.UEBERSPRUNGEN, "Klasse trivial"),))
    if k == "diff-review" and trivial and s.diff_zeilen <= 300:
        return Wirkung(neue_laeufe=(NeuerLauf(k + ":1", LaufArt.UEBERSPRUNGEN, "Klasse trivial"),))
    if k == "entscheidungen" and s.offene_entscheidungen == 0:
        grund = "keine offenen Entscheidungen"
        return Wirkung(neue_laeufe=(NeuerLauf(k, LaufArt.UEBERSPRUNGEN, grund),))
    if k == "chat" or (k == "deploy-live" and s.hat_live):
        return Wirkung()
    if k == "deploy-integration":
        if not s.hat_int:
            grund = "keine Integrationsumgebung"
            return Wirkung(neue_laeufe=(NeuerLauf(k, LaufArt.UEBERSPRUNGEN, grund),))
        if s.integration_automatisch:
            return Wirkung(neue_laeufe=(NeuerLauf(k, LaufArt.PROGRAMM),))
        return Wirkung(benachrichtigungen=(Benachrichtigung("deploy_bereit", Rolle.ENTWICKLER),))
    if k == "deploy-live":
        return Wirkung(neue_laeufe=(NeuerLauf(k, LaufArt.UEBERSPRUNGEN, "keine Liveumgebung"),))
    if st.vorgabe is Vorgabe.MENSCH:
        return Wirkung(benachrichtigungen=(meldung_mensch(k),))
    if k == "umsetzung":
        return Wirkung(neue_laeufe=(_ki("umsetzung:n1" if nacharbeit else "umsetzung:1"),))
    if k == "audit":
        return Wirkung(neue_laeufe=tuple(_ki(x) for x in erwartet(a, s, "audit")))
    if k == "diff-review":
        return Wirkung(neue_laeufe=tuple(_ki(x) for x in arme(a)))
    art = LaufArt.PROGRAMM if st.vorgabe is Vorgabe.PROGRAMM else LaufArt.KI
    return Wirkung(neue_laeufe=(NeuerLauf(k, art),))


def _kommentar(lauf: Lauf, wort: str) -> OutboxEintrag:
    return OutboxEintrag("kommentar_anlegen", f"kommentar:{lauf.id}:{wort}", {"lauf": lauf.id})


def stand_felder(a: Aufgabe) -> dict[str, Any]:
    """Das Feld `stand` der Kommentare (04 §5 Z.124), aus der Aufgabe im Kern."""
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
        "pause_grund": a.pause_grund,
    }


def hinweis(a: Aufgabe, art: str, von: str, grund: str = "", **felder: str) -> OutboxEintrag:
    """Hinweis-Kommentar mit dem `stand` der Aufgabe (04 §5). `a` ist die Aufgabe NACH der
    Wirkung des Ereignisses; der Schlüssel trägt ihre Version und einen kurzen Hash des Grunds
    (der Text bleibt in der Nutzlast), je Ereignis entsteht eine Zeile. `felder` kommen als
    zusätzliche Felder in die Nutzlast; ein `fingerabdruck` hängt der Schlüssel an (A171)."""
    stand = stand_felder(a)
    zusatz = f":{felder['fingerabdruck']}" if "fingerabdruck" in felder else ""
    return OutboxEintrag(
        "kommentar_anlegen",
        f"hinweis:{a.id}:{art}:{a.version}:{hashlib.sha256(grund.encode()).hexdigest()[:16]}{zusatz}",
        {"hinweis": art, "von": von, "grund": grund, **felder, "stand": stand},
    )


def _weiter(a: Aufgabe, s: Stand, ziel: str, felder: dict[str, Any], **extra: Any) -> Wirkung:
    """Wechsel zu `ziel`: Felder setzen, dann die Eintrittswirkung des Ziels anhängen."""
    neu = Aufgabe(**{**a.__dict__, **felder, "schritt": ziel})
    ein = eintritt(neu, s, nacharbeit=bool(extra.get("nacharbeit")))
    return Wirkung(
        felder={**felder, "schritt": ziel},
        neue_laeufe=ein.neue_laeufe,
        outbox=tuple(extra.get("outbox", ())),
        benachrichtigungen=ein.benachrichtigungen + tuple(extra.get("meldungen", ())),
        neue_aufgaben=tuple(extra.get("neue_aufgaben", ())),
    )


def _pflicht(ausgabe: Mapping[str, Any], feld: str, schritt: str, vorsilbe: str = "") -> Any:
    """Pflichtfeld der Ausgabe, streng gelesen: fehlt es, gilt `AusgabeFehlt` (A89)."""
    if feld not in ausgabe:
        raise AusgabeFehlt(schritt, vorsilbe + feld)
    return ausgabe[feld]


def _text_daten(eintrag: Any, vorsilbe: str = "") -> dict[str, str]:
    """`titel` und `beschreibung` eines Entwurfs oder einer Unteraufgabe (beide Pflicht, Texte)."""
    daten: dict[str, str] = {}
    for feld in ("titel", "beschreibung"):
        wert = _pflicht(eintrag, feld, "chat-entwurf", vorsilbe)
        if not isinstance(wert, str):
            raise AusgabeFehlt("chat-entwurf", vorsilbe + feld, "ist kein Text")
        daten[feld] = wert
    return daten


def _chat_entwurf(
    a: Aufgabe, ausgabe: Mapping[str, Any]
) -> tuple[list[OutboxEintrag], list[NeueAufgabe]]:
    """Issues und weitere Aufgaben aus der Ausgabe von `chat:entwurf` (05 §10.0).

    Alle fünf Felder sind Pflicht (schritte/chat-entwurf/schema.json). Das Schema setzt für die
    Zahl der Unteraufgaben nur `maxItems`; bei `epic` verlangt 05 Z.339 mindestens zwei, sonst
    endet die Annahme hier mit `AusgabeFehlt` (A92). Der Dienst lehnt dieselbe Ausgabe schon
    vor der Annahme ab (A83)."""
    art = _pflicht(ausgabe, "art", "chat-entwurf")
    unter = _pflicht(ausgabe, "unteraufgaben", "chat-entwurf")
    if not isinstance(unter, list | tuple):
        raise AusgabeFehlt("chat-entwurf", "unteraufgaben", "ist keine Liste")
    kopf = _text_daten(ausgabe)
    if art == "epic" and len(unter) < EPIC_MIN_UNTERAUFGABEN:
        raise AusgabeFehlt("chat-entwurf", "unteraufgaben", "epic braucht mindestens zwei")
    if art != "epic":
        return [OutboxEintrag("issue_anlegen", f"issue:{a.id}", kopf)], []
    erste = _text_daten(unter[0], "unteraufgaben.")
    return (
        [
            OutboxEintrag("issue_anlegen", f"epic:{a.id}", kopf),
            OutboxEintrag("issue_anlegen", f"issue:{a.id}", erste),
        ],
        [NeueAufgabe(**_text_daten(u, "unteraufgaben."), epic=a.id) for u in unter[1:]],
    )


def _umsetzung_weiter(a: Aufgabe, lauf: Lauf, s: Stand) -> Wirkung | None:
    """Nächster Unterlauf von `umsetzung`, oder None, wenn der letzte angenommen ist."""
    teil = lauf.schritt.split(":", 1)[1] if ":" in lauf.schritt else ""
    if teil == "hand":
        return None
    nacharbeit = teil.startswith("n")
    nr = int(teil[1:] if nacharbeit else teil)
    gesamt = len(a.nacharbeit) if nacharbeit else s.planschritte
    if nr < gesamt:
        kennung = f"umsetzung:{'n' if nacharbeit else ''}{nr + 1}"
        return Wirkung(neue_laeufe=(_ki(kennung),))
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().translate(_UMLAUTE))


def kurztitel(titel: str, *, bekannt: Iterable[str] = ()) -> str:
    """02 Z.156: Kleinbuchstaben, ä→ae ö→oe ü→ue ß→ss, alles außer `[a-z0-9]` wird `-`, mehrfache
    `-` zusammengezogen, höchstens 40 Zeichen. Randstriche entfernt A92 (02 schweigt dazu).

    A821: Erst wird der ganze Titel geschwärzt, dann der Slug gebildet und geschnitten. Ohne
    Geheimnis im Titel ist das Ergebnis dasselbe wie nach 02. Der Slug selbst wird nicht noch
    einmal geschwärzt: Er kann einem Muster gleichen, das im Titel nicht steht (Kalt-Review)."""
    rein = _slug(schwaerzen(titel, bekannt=bekannt))
    return rein[:KURZTITEL_MAX].strip("-")


def zweigname(issue_nr: int, titel: str, *, bekannt: Iterable[str] = ()) -> str:
    """02 Z.148: `schwabencode/<issue_nr>-<kurztitel>`; ohne Kurztitel nur `<issue_nr>` (A92)."""
    kurz = kurztitel(titel, bekannt=bekannt)
    return f"schwabencode/{issue_nr}-{kurz}" if kurz else f"schwabencode/{issue_nr}"


def _freigabe(a: Aufgabe, s: Stand, lauf: Lauf, plan: Mapping[str, Any] | None) -> Wirkung:
    if a.issue_nr is None:
        raise ValueError("Freigabe ohne issue_nr")
    # 03 Z.122 (`plan-freigabe`) und Z.146 (`f-freigabe`): „`zweig` setzen“.
    felder: dict[str, Any] = {
        "plan": plan,
        "zweig": zweigname(a.issue_nr, a.titel),
        "pruef_runde": 0,
        "durchgang": a.durchgang + 1,
    }
    felder["nacharbeit"] = ()
    return _weiter(
        a,
        s,
        "umsetzung",
        felder,
        outbox=[OutboxEintrag("issue_aendern", f"plan:{a.id}:{a.durchgang + 1}", {"plan": True})],
        meldungen=(),
    )


def wirkung(a: Aufgabe, lauf: Lauf, s: Stand) -> Wirkung:
    """Wirkung der Annahme von `lauf` (oder des Überspringens, dann mit leerer Ausgabe)."""
    kennung = grundkennung(lauf.schritt)
    protokoll = (_kommentar(lauf, "angenommen"),) if lauf.schritt != "chat:nachricht" else ()
    if lauf.schritt == "chat:nachricht":
        return Wirkung()
    if kennung != a.schritt:
        return Wirkung(outbox=protokoll)
    w = _wirkung_schritt(a, lauf, s)
    return Wirkung(
        w.felder, w.neue_laeufe, protokoll + w.outbox, w.benachrichtigungen, w.neue_aufgaben
    )


def _wirkung_schritt(a: Aufgabe, lauf: Lauf, s: Stand) -> Wirkung:
    k = grundkennung(lauf.schritt)
    ausgabe = lauf.ausgabe
    if k == "chat":
        sammel = OutboxEintrag("issue_anlegen", f"issue:{a.id}", {})
        verlauf = OutboxEintrag(
            "kommentar_anlegen", f"chatverlauf:{a.id}", _verlauf_daten(s.chatverlauf)
        )
        if lauf.art is LaufArt.UEBERSPRUNGEN:
            if a.issue_nr is not None:
                return _weiter(a, s, "triage", {})
            # 03 §7: Aufgabe direkt aus einem Formular; wie eine Annahme mit leerer Ausgabe,
            # der Sammelkommentar entfällt ohne Chatnachricht.
            hat_chat = any(x.aufgabe_id == a.id and x.schritt == "chat:nachricht" for x in s.laeufe)
            return _weiter(a, s, "triage", {}, outbox=[sammel, verlauf] if hat_chat else [sammel])
        issues, weitere = _chat_entwurf(a, ausgabe)
        # Titel und Beschreibung der Aufgabe sind die ihres Issues (bei einem Epic die der ersten
        # Unteraufgabe, die dann selbst zum Epic gehört; A273, A274).
        eigenes = next(i for i in issues if i.schluessel == f"issue:{a.id}")
        aus_entwurf: dict[str, Any] = {
            "titel": eigenes.daten["titel"],
            "beschreibung": eigenes.daten["beschreibung"],
        }
        if weitere:
            aus_entwurf["epic"] = a.id
        return _weiter(
            a,
            s,
            "triage",
            aus_entwurf,
            outbox=[*issues, verlauf],
            neue_aufgaben=weitere,
        )
    if k == "triage":
        # A89: `klasse` und `sperrliste` sind Pflicht (schritte/triage/schema.json), kein Rückfall.
        # Ein Wert, der keine Klasse ist, lässt die Klasse der Aufgabe stehen (`_klasse`).
        klasse = _klasse(_pflicht(ausgabe, "klasse", "triage"), a.klasse)
        roh = _pflicht(ausgabe, "sperrliste", "triage")
        if not isinstance(roh, list | tuple):
            raise AusgabeFehlt("triage", "sperrliste", "ist keine Liste")
        neu = tuple(str(x) for x in roh)
        # 03 §5 und §7: `klasse` und `sperrliste` aus der Ausgabe, die Klasse wird nie gesenkt.
        # A87: Die `sperrliste` einer Aufgabe wird nie kleiner (R6, 03 Z.203). Eine weitere
        # `triage` vereinigt: erst die alte Liste, dann die neuen Einträge der Ausgabe in der
        # Reihenfolge ihres Auftretens, dann die `werkzeug_treffer`, ohne Doppelte.
        sperr = tuple(dict.fromkeys((*a.sperrliste, *neu)))
        # 05 §10.1 (A86): Jede Kategorie der Stichwortsuche steht danach in der `sperrliste`, und
        # die Klasse ist mindestens `gross`, was auch immer die Ausgabe meldet. Eine Kategorie,
        # die nur die KI meldet, hebt die Klasse nicht.
        klasse = klassen_max(a.klasse, klasse)
        if s.werkzeug_treffer:
            sperr = tuple(dict.fromkeys((*sperr, *s.werkzeug_treffer)))
            klasse = klassen_max(klasse, Klasse.GROSS)
        return _weiter(a, s, "erkundung", {"klasse": klasse, "sperrliste": sperr})
    if k == "erkundung":
        return _weiter(a, s, "planentwurf", {})
    if k == "planentwurf":
        felder: dict[str, Any] = {"plan_entwurf": ausgabe}
        if a.plan_runde == 0:
            felder["plan_runde"] = 1
        return _weiter(a, s, "plan-review", felder)
    if k == "plan-review":
        return _weiter(a, s, "entscheidungen", {})
    if k == "entscheidungen":
        weiter = s.belegt > 0 or s.beantwortete_entscheidungen > 0
        return _weiter(a, s, "plankorrektur" if weiter else "plan-freigabe", {})
    if k == "plankorrektur":
        # 05 §10.6 und schritte/plankorrektur/schema.json: die Ausgabe ist `{plan, aenderungen}`,
        # der Plan ist nur `plan`. Den Rückfall „die Ausgabe ist der Plan“ gibt es nicht (A89).
        plan = _pflicht(ausgabe, "plan", "plankorrektur")
        if a.plan_runde < a.plan_grenze:
            return _weiter(
                a, s, "plan-review", {"plan_entwurf": plan, "plan_runde": a.plan_runde + 1}
            )
        return _weiter(a, s, "plan-freigabe", {"plan_entwurf": plan})
    if k == "plan-freigabe":
        return _freigabe(a, s, lauf, a.plan_entwurf)
    if k == "f-sammeln":
        return _weiter(a, s, "f-ursache", {})
    if k == "f-ursache":
        if s.absicht not in ABSICHTEN:
            raise AusgabeFehlt("f-ursache", "absicht", "fehlt oder ist unbekannt")
        if s.absicht == "gewollt":
            # 03 Z.143 „mit Hinweis“: ein Hinweis-Kommentar (04 §5), nicht `pause_grund` (02 Z.136
            # kennt den Wert dort nicht, A181).
            fertig = Aufgabe(**{**a.__dict__, "zustand": AufgabeZustand.ABGESCHLOSSEN})
            return Wirkung(
                felder={"zustand": AufgabeZustand.ABGESCHLOSSEN},
                outbox=(
                    hinweis(fertig, "abgeschlossen", "programm", "kein Fehler: gewollt"),
                    OutboxEintrag("issue_schliessen", f"schliessen:{a.id}"),
                ),
            )
        return _weiter(a, s, "f-wege", {})
    if k == "f-wege":
        return _weiter(a, s, "f-validieren", {})
    if k == "f-validieren":
        return _weiter(a, s, "f-freigabe", {})
    if k == "f-freigabe":
        # 03 §5, 05 §10.F5: `plan` ist der Fixplan des gewählten Wegs (`weg`). Fehlt er, hat der
        # Dienst die Freigabe vorher nicht abgelehnt: ein Programmfehler, kein Rückfall (A81).
        weg = ausgabe.get("weg")
        fix = s.fixplaene.get(weg) if isinstance(weg, str) else None
        if fix is None:
            raise ValueError(f"f-freigabe: kein Fixplan zum Weg {weg!r} aus f-validieren")
        w = _freigabe(a, s, lauf, fix)
        return Wirkung(
            {**w.felder, "klasse": klassen_max(a.klasse, Klasse.NORMAL)},
            w.neue_laeufe,
            w.outbox,
            w.benachrichtigungen,
        )
    if k == "umsetzung":
        nxt = _umsetzung_weiter(a, lauf, s)
        if nxt is not None:
            return nxt
        # 05 §10.8, 02 Z.158–190: Der Commit steht nur in der Ausgabe, der Lauf hat kein eigenes
        # Feld dafür (A91). Jeder Lauf `umsetzung` hat einen `commit` (ohne Änderung der
        # unveränderte Kopf). Fehlt er, ist er leer oder `null`, wird der alte Kopf nicht
        # weitergetragen (A89, A90).
        commit = _pflicht(lauf.ausgabe, "commit", "umsetzung")
        if not isinstance(commit, str) or not commit:
            raise AusgabeFehlt("umsetzung", "commit", "ist leer oder null")
        return _weiter(a, s, "pruefungen", {"kopf_commit": commit})
    if k == "pruefungen":
        sperr = tuple(dict.fromkeys((*a.sperrliste, *s.funde)))
        klasse = a.klasse
        if sperr and klasse.rang < Klasse.GROSS.rang:
            klasse = Klasse.GROSS
        return _weiter(a, s, "audit", {"sperrliste": sperr, "klasse": klasse})
    if k in ("audit", "diff-review"):
        if not _fertig(a, s, k, lauf.schritt):
            return Wirkung()
        return _weiter(a, s, "diff-review" if k == "audit" else "befunde", {})
    if k == "befunde":
        return _befunde(a, s)
    if k == "pull-request":
        # Die Ausgabe von `pull-request` hat kein Feld `commit` (Schema: pr_nr, pr_url,
        # kopf_commit). Der Merge-Commit kommt aus dem beobachteten Merge (03 §5 Z.132) und steht
        # an der Aufgabe: der Dienst setzt `merge_commit` vor der Annahme (A91).
        if not a.merge_commit:
            raise AusgabeFehlt("pull-request", "merge_commit", "ist an der Aufgabe nicht gesetzt")
        return _weiter(a, s, "deploy-integration", {"merge_commit": a.merge_commit})
    if k == "deploy-integration":
        # 09 Z.139 (`live_bereit`, „`deploy-live` erreicht“) und 03 Z.133: Die Meldung sagt, dass
        # die Liveumgebung bereit zum Ausrollen ist. Ohne Liveumgebung überspringt `eintritt`
        # `deploy-live` sofort, dann gibt es nichts, was bereit wäre (A92).
        meldungen = (Benachrichtigung("live_bereit", Rolle.LEITUNG),) if s.hat_live else ()
        return _weiter(a, s, "deploy-live", {}, meldungen=meldungen)
    if k == "deploy-live":
        return _weiter(a, s, "rueckblick", {})
    if k == "rueckblick":
        return Wirkung(
            felder={"zustand": AufgabeZustand.ABGESCHLOSSEN},
            outbox=(OutboxEintrag("issue_schliessen", f"schliessen:{a.id}"),),
        )
    return Wirkung()


def _befunde(a: Aufgabe, s: Stand) -> Wirkung:
    if s.belegt > 0:
        if a.pruef_runde < MAX_PRUEF_RUNDE:
            return _weiter(
                a,
                s,
                "umsetzung",
                {
                    "pruef_runde": a.pruef_runde + 1,
                    "durchgang": a.durchgang + 1,
                    "nacharbeit": s.nacharbeit_befunde,
                },
                nacharbeit=True,
            )
        return Wirkung(
            benachrichtigungen=(Benachrichtigung("entscheidung_offen", Rolle.ENTWICKLER),)
        )
    if s.offene_faelle > 0:
        return Wirkung(
            benachrichtigungen=(Benachrichtigung("entscheidung_offen", Rolle.ENTWICKLER),)
        )
    return _weiter(a, s, "pull-request", {})


def zurueckweisung(a: Aufgabe, lauf: Lauf, s: Stand) -> Wirkung:
    """Wirkung einer Zurückweisung nach 03 §5 (Tabelle „Zurückweisung“)."""
    k = grundkennung(lauf.schritt)
    protokoll = (_kommentar(lauf, "zurueckgewiesen"),)
    if k == "plan-freigabe":
        w = _weiter(a, s, "plankorrektur", {"plan_grenze": a.plan_runde + 2})
    elif k == "f-ursache":
        w = Wirkung(neue_laeufe=(_ki("f-ursache"),))
    elif k == "f-freigabe":
        w = _weiter(a, s, "f-wege", {})
    elif k == "pruefungen":
        if a.pruef_runde < MAX_PRUEF_RUNDE:
            w = _weiter(
                a,
                s,
                "umsetzung",
                {
                    "pruef_runde": a.pruef_runde + 1,
                    "durchgang": a.durchgang + 1,
                    "nacharbeit": s.nacharbeit_pruefungen,
                },
                nacharbeit=True,
            )
        else:
            w = Wirkung(
                benachrichtigungen=(Benachrichtigung("entscheidung_offen", Rolle.ENTWICKLER),)
            )
    elif k == "pull-request":
        w = Wirkung(
            felder={"zustand": AufgabeZustand.PAUSIERT, "pause_grund": PauseGrund.PR_GESCHLOSSEN},
            benachrichtigungen=(Benachrichtigung("entscheidung_offen", Rolle.LEITUNG),),
        )
    else:
        w = Wirkung()  # chat, triage: kein Schrittwechsel
    return Wirkung(
        w.felder, w.neue_laeufe, protokoll + w.outbox, w.benachrichtigungen, w.neue_aufgaben
    )
