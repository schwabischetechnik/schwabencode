# SPDX-License-Identifier: EUPL-1.2
"""Brücke Datenbank → Kern-Ausführer (06 §6; A520, A524–A528, A533–A538).

`lauf_ausfuehren` sind die Schritte 2 bis 6 von 06 §6 für einen Lauf, den `platz.lauf_waehlen`
schon auf `laeuft` gesetzt hat (Schritt 1, A520). Alles nach dem Laden des Laufs läuft in
`_abschluss`: Jede Ausnahme, auch eine aus `lauf_ergebnis`, beendet den Lauf über den Dienst mit
`fehlgeschlagen` und gibt damit seine Verbindung frei (A534). Nur wenn auch ein kurzer Fehlschlag
nicht schreibbar ist (Datenbank weg), geht der Fehler nach oben; der Lauf bleibt dann `laeuft` bis
zur Rückholung (B5, A530).
"""

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import connection
from django.db.models import F, JSONField, Value
from django.db.models.expressions import CombinedExpression
from django.utils import timezone

from schwabencode_kern import befund, paket
from schwabencode_kern.ausfuehrer import (
    Modellprofil,
    Programmregel,
    ScheinEinstellung,
    Verbindung,
    ausfuehren,
    eingabe_json,
    gateway_fuer,
    wiederholbar,
)
from schwabencode_kern.cli import SCHEIN_ORDNER
from schwabencode_kern.definition import Frage, LadeFehler, projektdatei_lesen
from schwabencode_kern.dienst import (
    ARM2,
    Abgelehnt,
    Dienst,
    KiWegeFehlen,
    Messwerte,
    SpiegelNichtBereit,
    arm2_temperatur,
    aufgabentext,
)
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.pruefungen.typen import Treffer
from schwabencode_kern.schema import programmregeln_pruefen
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import LaufArt
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.forgejo.dienste import SystemUhr
from schwabencode_web.laeufe import platz, pruefkette, umsetzung
from schwabencode_web.laeufe.spiegel import Spiegelfabrik, Spiegelstand, spiegel_oeffnen
from schwabencode_web.projekte.einrichtung import erlaubte_befehle
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.projekte.verbindungen import geheimnisse_lesen, projektgeheimnisse

logger = logging.getLogger(__name__)

WURZEL = Path(__file__).resolve().parents[3]
SCHRITTE = WURZEL / "schritte"
SCHEIN_FALL = "SCHEIN-FALL:"

Rohdaten = Mapping[str, str | Sequence[str]]
# Liefert die Rohdaten eines Laufs aus dem Kern (A527); für die Schritte von `platz.PLANUNG`
# kommen die Quellen aus `planung_rohdaten` dazu (B4c P3).
Rohdatenfabrik = Callable[[Dienst, KernAufgabe], Rohdaten]


class LaufAbgebrochen(RuntimeError):
    """Der Lauf ist nicht mehr `laeuft` (neu gestartet, pausiert, abgebrochen; A536)."""


def schein_fall(beschreibung: str) -> str:
    """Der Fallname der Schein-KI aus der ersten Zeile der Beschreibung (06 §2)."""
    erste = beschreibung.partition("\n")[0].strip()
    if erste.startswith(SCHEIN_FALL):
        return erste.removeprefix(SCHEIN_FALL).strip() or "standard"
    return "standard"


def _ohne_schein_fall(beschreibung: str) -> str:
    erste, _, rest = beschreibung.partition("\n")
    return rest if erste.strip().startswith(SCHEIN_FALL) else beschreibung


def kern_rohdaten(dienst: Dienst, a: KernAufgabe) -> Rohdaten:
    """Die Quellen, die der Kern heute liefert (A527): `issue_text` ohne die Zeile `SCHEIN-FALL`
    (06 §2: der Fallname steht nicht im Eingabepaket) und `chat`."""
    return {"issue_text": _aufgabentext_ohne_schein_fall(a), "chat": dienst.chat_rohdaten(a.id)}


def _aufgabentext_ohne_schein_fall(a: KernAufgabe) -> str:
    return aufgabentext(replace(a, beschreibung=_ohne_schein_fall(a.beschreibung)))


def haken(
    kennung: str, *, umfeld_von: Callable[[], Mapping[str, Any] | None] | None = None
) -> Programmregel:
    """Der Haken `programmregeln` des Laufs `kennung` (A232, A253, A524, A774). Das Umfeld der
    Regeln entsteht bei jeder Prüfung neu (A1429): das des Dienstes (`umfeld_von`, W1), darüber
    die Frage des Ausführers, dazu `treffer_suche` aus den Quellen (A1430)."""

    def pruefen(wert: dict[str, Any], frage: str | None, quellen: Rohdaten) -> list[str]:
        umfeld: dict[str, Any] = dict(umfeld_von() or {}) if umfeld_von else {}
        if frage:
            umfeld["frage"] = frage
        suche = quellen.get("treffer_suche")
        if suche is not None:
            umfeld["treffer_suche"] = suche if isinstance(suche, str) else tuple(suche)
        return programmregeln_pruefen(kennung, wert, LaufArt.KI, umfeld or None)

    return pruefen


def _laeuft_noch(lauf_id: int) -> None:
    zustand = m.Schrittlauf.objects.filter(pk=lauf_id).values_list("zustand", flat=True).first()
    if zustand != m.LaufZustand.LAEUFT:
        raise LaufAbgebrochen(f"Der Lauf ist nicht mehr laufend ({zustand})")


class _Pruefgateway:
    """Das Gateway des Laufs mit der Abbruchprüfung vor JEDER Anfrage, auch vor Reparatur- und
    Folgeanfragen und bei jedem Schritt (A536). Die eine Anfrage, die schon läuft, endet noch."""

    def __init__(self, gateway: Any, lauf_id: int) -> None:
        self._gateway = gateway
        self._lauf_id = lauf_id

    @property
    def ist_schein(self) -> bool:
        return bool(self._gateway.ist_schein)

    def anfragen(self, *args: Any, **kw: Any) -> Any:
        _laeuft_noch(self._lauf_id)
        return self._gateway.anfragen(*args, **kw)


def _treffer(spiegel: Spiegelstand, namen: Iterable[str]) -> list[Treffer]:
    """Suchtreffer je Name; ein leerer Name träfe jede Zeile (`git grep -e ""`) und fällt weg."""
    return [t for n in namen if n.strip() for t in spiegel.suchen(n)]


MIN_BEGRIFF = 3  # wie die Begriffe aus dem Fehlerbericht (`paket.begriffe_aus_text`, A586)


def _projektbeschreibung(projekt: Projekt, spiegel: Spiegelstand) -> str:
    """05 Z.141: aus `projekt.toml` des Hauptzweigs, gelesen wie in der Einrichtung (Arbeitsort
    und erlaubte Befehle des Projekts). Ohne lesbare Datei leer (A586)."""
    text = spiegel.projektdatei()
    if text is None:
        return ""
    lesung = projektdatei_lesen(text, projekt.arbeitsort, erlaubte_befehle(projekt))
    return paket.projektbeschreibung_text(lesung)


_MIT_BESCHREIBUNG = frozenset({"erkundung", "planentwurf", "f-sammeln", "f-validieren"})
_MIT_DATEIEN = frozenset(
    {"planentwurf", "plan-review", "plankorrektur", "f-ursache", "f-wege", "f-validieren"}
)
_MIT_KONSUMENTEN = frozenset({"plan-review", "f-wege", "f-validieren"})


def spiegel_quellen(
    projekt: Projekt,
    kennung: str,
    plan: Mapping[str, Any] | None,
    planung: Rohdaten,
    spiegel: Spiegelstand,
) -> dict[str, str | Sequence[str]]:
    """Die Quellen aus dem Spiegel je Schritt (plan-b4c-p23 §4.1). Welche Dateien und Namen,
    sagt der Kern (`paket.spiegelbedarf`); den Text machen die reinen Quellen im Kern (05 Z.135).
    `treffer_suche` der erkundung kommt erst mit den Begriffen (`_Quelle.ergaenzen`)."""
    bedarf = paket.spiegelbedarf(kennung, plan, planung)
    q: dict[str, str | Sequence[str]] = {}
    if kennung in _MIT_BESCHREIBUNG:
        q["projektbeschreibung"] = _projektbeschreibung(projekt, spiegel)
    if kennung in _MIT_DATEIEN:
        q["dateien_aus_plan"] = [
            paket.datei_text(p, t)
            for p in bedarf.dateien
            if (t := spiegel.dateizugriff.lies(p)) is not None
        ]
    if kennung in _MIT_KONSUMENTEN:
        q["konsumenten"] = paket.treffer_text(_treffer(spiegel, bedarf.namen))
    if kennung == "plan-review":
        geprueft = befund.behauptungen_pruefen(plan or {}, spiegel.dateizugriff)
        q["behauptungen_pruefung"] = befund.behauptungen_text(geprueft)
    if kennung == "f-sammeln":
        treffer = _treffer(spiegel, bedarf.namen)
        q["treffer_suche"] = paket.treffer_text(treffer)
        dateien = list(dict.fromkeys(t.datei for t in treffer))
        q["letzte_commits"] = paket.commits_text(spiegel.letzte_commits(dateien))
    if kennung == "f-ursache":
        # Nur Pfade, die der Baum kennt: Ein KI-Pfad wie `/srv/app/x.py` brächte `git log` zum
        # Scheitern und mit ihm den Lauf, obwohl die Quelle optional ist (Kalt-Review).
        bekannt = [p for p in bedarf.dateien if spiegel.dateizugriff.finde(p) == [p]]
        q["letzte_commits"] = paket.commits_text(spiegel.letzte_commits(bekannt))
    return q


def planung_rohdaten(
    dienst: Dienst, a: KernAufgabe, kennung: str, projekt: Projekt, spiegel: Spiegelstand | None
) -> Rohdaten:
    """Die Quellen eines Planungs- oder Fehlerschritts: aus dem Stand der Aufgabe (W2) und, mit
    Spiegel, aus dem Hauptzweig. Ohne Spiegel (keine Fabrik) fehlen die Spiegelquellen, und eine
    fehlende Pflichtquelle endet im Paketbau als Programmfehler (§7)."""
    planung = dict(dienst.rohdaten_planung(a.id))
    if "fehlerbericht" in planung:  # A580 `aufgabentext(a)`, ohne die Zeile SCHEIN-FALL (06 §2)
        planung["fehlerbericht"] = _aufgabentext_ohne_schein_fall(a)
    if spiegel is None:
        return planung
    plan = a.plan_entwurf or a.plan
    return {**planung, **spiegel_quellen(projekt, kennung, plan, planung, spiegel)}


class _Quelle:
    """`ausfuehrer.RohdatenQuelle`: feste Rohdaten; `ergaenzen` holt für die Frage `begriffe` der
    erkundung die Suchtreffer im selben Spiegelstand (A594)."""

    def __init__(self, roh: Rohdaten, spiegel: Spiegelstand | None = None) -> None:
        self._roh = roh
        self._spiegel = spiegel

    def holen(self) -> Rohdaten:
        return self._roh

    def ergaenzen(self, frage: Frage, ausgabe: dict[str, Any]) -> Rohdaten:
        if frage.kennung != "begriffe" or self._spiegel is None:
            return {}
        roh = (str(b).strip() for b in ausgabe.get("begriffe") or ())
        begriffe = [b for b in roh if len(b) >= MIN_BEGRIFF]
        return {"treffer_suche": paket.treffer_text(_treffer(self._spiegel, begriffe))}


class _Melder:
    """Hängt `{zeit, stufe, text}` an `Schrittlauf.protokoll` an (02 Z.183, A525)."""

    def __init__(self, lauf_id: int) -> None:
        self._lauf_id = lauf_id

    def melden(self, text: str) -> None:
        eintrag = [{"zeit": timezone.now().isoformat(), "stufe": "info", "text": _ohne_nul(text)}]
        # Anhängen in der Datenbank (jsonb `||`), damit gleichzeitige Leser nichts verlieren.
        neu = CombinedExpression(F("protokoll"), "||", Value(eintrag, output_field=JSONField()))
        m.Schrittlauf.objects.filter(pk=self._lauf_id).update(protokoll=neu)


def _profil(projekt: Projekt, name: str) -> tuple[Modellprofil, tuple[str, ...]]:
    """Das Profil des Kerns und die Geheimwerte, die nie in einem Fehlertext stehen dürfen."""
    z = platz.profilzeile(projekt.pk, name)
    if z is None:
        raise ValueError(f"Modellprofil {name} fehlt")
    verbindung = None
    geheim: tuple[str, ...] = ()
    if z.verbindung is not None:
        e = z.verbindung.einstellungen
        schluessel = str(geheimnisse_lesen(z.verbindung).get("api_schluessel") or "")
        geheim = (schluessel,) if schluessel else ()
        # `llm.SchemaModus` ist nur über den Ausführer erreichbar (01 §6); der Wert ist im
        # Formular geprüft (A411).
        modus: Any = e.get("schema_modus") or "json_schema"
        # 02 Z.54 (A583): Ein leeres Feld lässt die Vorgabe von `Verbindung` stehen (600).
        zeitlimit = {"zeitlimit_s": int(s)} if (s := e.get("zeitlimit_s")) else {}
        verbindung = Verbindung(str(e["basis_url"]), schluessel, modus, **zeitlimit)
    profil = Modellprofil(
        name=z.name,
        modell=z.modell,
        eingabe_budget=z.eingabe_budget,
        ausgabe_budget=z.ausgabe_budget,
        zeichen_je_token=float(z.zeichen_je_token),
        kontextfenster=z.kontextfenster,
        verbindung=verbindung,
    )
    return profil, geheim


def _schein_wurzel() -> Path:
    for ordner in SCHEIN_ORDNER:
        if (WURZEL / ordner).is_dir():
            return WURZEL / ordner
    return WURZEL / SCHEIN_ORDNER[0]


def _rahmen() -> str:
    datei = SCHRITTE / "_gemeinsam" / "rahmen.md"
    return datei.read_text(encoding="utf-8") if datei.is_file() else ""


def _ohne_nul(wert: Any) -> Any:
    """Entfernt `\\x00` aus jeder Zeichenkette, auch aus Schlüsseln (A535): PostgreSQL speichert
    es weder in text noch in jsonb, und in Text trägt es keine Bedeutung."""
    if isinstance(wert, str):
        return wert.replace("\x00", "")
    if isinstance(wert, dict):
        return {_ohne_nul(k): _ohne_nul(v) for k, v in wert.items()}
    if isinstance(wert, list | tuple):
        return type(wert)(_ohne_nul(v) for v in wert)
    return wert


def fehlertext(e: BaseException, geheim: Sequence[str]) -> str:
    """Fehlertext ohne Geheimnisse (01 §8, A538, A810): die eine Schwärzung des Kerns über den
    VOLLEN Text, mit den Geheimwerten der Verbindung in allen Formen (A703). Die Brücke kürzt
    nicht (A762); wer später kürzt, sieht nur Geschwärztes."""
    # Erst NUL weg, dann schwärzen: Sonst entginge ein Wert mit eingeschobenem NUL der Schwärzung
    # und stünde nach dem Entfernen wieder ganz da (Kalt-Review).
    # Eine Ablehnung heißt im Nutzertext immer "Abgelehnt", auch als Unterklasse (ProjektLadefehler,
    # A1476): kein Klassenname, und der Austausch in `_beenden` greift weiter.
    if isinstance(e, SpiegelNichtBereit):  # der Text trägt schon "Spiegel nicht bereit: " (A1581)
        return schwaerzen(_ohne_nul(str(e)), bekannt=geheim)
    name = "Abgelehnt" if isinstance(e, Abgelehnt) else type(e).__name__
    return schwaerzen(_ohne_nul(f"{name}: {e}"), bekannt=geheim)


@dataclass
class _Stand:
    """Was `_abschluss` für den Fehlschlag braucht; der Körper füllt es, sobald er es kennt."""

    geheim: tuple[str, ...] = field(default=(), repr=False)
    rohausgaben: tuple[str, ...] = ()
    messwerte: Messwerte | None = None
    im_ergebnis: bool = False  # `lauf_ergebnis` gerufen: ein `Abgelehnt` ist eine Ablehnung


def wiederholung_anschliessen(dienst: Dienst, x: m.Schrittlauf, e: BaseException) -> None:
    """W3 (A537, E3): Nach einem geschriebenen Fehlschlag (eigene Transaktion, A581) legt der Kern
    einen neuen Lauf an, wenn der Fehler technisch ist (`ausfuehrer.wiederholbar`, A598) und
    `lauf.wiederholungen` nicht erschöpft ist. Beides entscheidet der Kern. Der Job endet immer
    erfolgreich (06 §6): Jede Ausnahme hier wird protokolliert, außer dem Programmfehler
    `KiWegeFehlen`, der nach oben geht (A808)."""
    if not wiederholbar(e):
        return
    try:
        dienst.lauf_wiederholen(x.aufgabe_id, x.pk)
    except Abgelehnt as grund:
        logger.info("Lauf %s: keine Wiederholung (%s)", x.pk, grund)
    except KiWegeFehlen:
        raise
    except Exception:
        logger.exception("Lauf %s: Wiederholung nicht angelegt", x.pk)


def _fehlschlag_melden(
    dienst: Dienst,
    x: m.Schrittlauf,
    text: str,
    rohausgaben: Sequence[str],
    messwerte: Messwerte | None,
    uhr: Uhr,
) -> bool:
    """`True`, wenn der Fehlschlag geschrieben ist. Lehnt der Dienst ab, ist der Lauf nicht mehr
    `laeuft` (abgebrochen, neu gestartet) oder die Aufgabe nicht aktiv: nur protokollieren."""
    try:
        dienst.lauf_fehlgeschlagen(
            x.aufgabe_id,
            x.pk,
            text,
            tuple(rohausgaben),
            messwerte=messwerte,
            beendet_am=uhr.jetzt(),
        )
    except Abgelehnt as grund:
        logger.info("Lauf %s: Fehlschlag nicht gespeichert (%s)", x.pk, grund)
        return False
    return True


def _tote_verbindung_schliessen() -> None:
    """Außerhalb einer Transaktion: eine abgerissene Datenbankverbindung schließen, damit Django
    beim nächsten Zugriff neu verbindet. Der Worker hat keinen Request-Zyklus, der das täte."""
    if connection.in_atomic_block or connection.connection is None:
        return
    if not connection.is_usable():
        connection.close()


def _beenden(dienst: Dienst, x: m.Schrittlauf, e: Exception, st: _Stand, uhr: Uhr) -> bool:
    """Die Leiter der Freigabe (A534): erst der volle Fehlschlag, dann ein kurzer ohne Rohausgaben
    und Messwerte, jeweils auf einer lebenden Verbindung. Scheitert auch der, geht dessen Fehler
    nach oben, ohne die Kette zum ungeschwärzten Ausgangsfehler (01 §8)."""
    text = fehlertext(e, st.geheim)
    if st.im_ergebnis and isinstance(e, Abgelehnt):
        text = text.replace("Abgelehnt: ", "Ergebnis abgelehnt: ", 1)
    roh = _ohne_nul(tuple(getattr(e, "rohausgaben", None) or st.rohausgaben))
    _tote_verbindung_schliessen()
    try:
        return _fehlschlag_melden(dienst, x, text, roh, st.messwerte, uhr)
    except Exception as f:
        kurz = f"Fehlschlag nicht speicherbar ({type(e).__name__}, {type(f).__name__})"
        logger.warning("Lauf %s: %s; %s", x.pk, kurz, text)
        _tote_verbindung_schliessen()
        try:
            return _fehlschlag_melden(dienst, x, kurz, (), None, uhr)
        except Exception as g:
            if not connection.in_atomic_block:
                connection.close()  # der Thread des Workers behält keine tote Verbindung
            raise g from None


@contextmanager
def _abschluss(dienst: Dienst, x: m.Schrittlauf, uhr: Uhr) -> Iterator[_Stand]:
    """06 §6: Jede Ausnahme nach dem Start → `fehlgeschlagen` und damit Freigabe der Verbindung,
    an genau dieser einen Stelle (A534)."""
    st = _Stand()
    try:
        yield st
    except Exception as e:
        beendet = _beenden(dienst, x, e, st, uhr)
        if isinstance(e, KiWegeFehlen):
            raise  # Programmfehler (A808): nach dem Fehlschlag als Job-Fehler, ohne Wiederholung
        if beendet:
            wiederholung_anschliessen(dienst, x, e)


def lauf_starten_und_ausfuehren(
    lauf_id: int,
    *,
    uhr: Uhr | None = None,
    transport: Any = None,
    rohdaten_fabrik: Rohdatenfabrik = kern_rohdaten,
    spiegel_fabrik: Spiegelfabrik | None = spiegel_oeffnen,
) -> None:
    """06 §6 Schritte 1–6 ohne Warteschlange: beginnt der Dienst den Lauf nicht, ohne Wirkung."""
    uhr = uhr or SystemUhr()
    x = m.Schrittlauf.objects.select_related("aufgabe__projekt").get(pk=lauf_id)
    if not dienst_fuer(x.aufgabe.projekt).lauf_begonnen(x.aufgabe_id, x.pk, uhr.jetzt()):
        return
    lauf_ausfuehren(
        lauf_id,
        uhr=uhr,
        transport=transport,
        rohdaten_fabrik=rohdaten_fabrik,
        spiegel_fabrik=spiegel_fabrik,
    )


def lauf_ausfuehren(
    lauf_id: int,
    *,
    uhr: Uhr | None = None,
    transport: Any = None,  # `llm.Transport` (httpx) für Tests; `laeufe` importiert kein httpx
    rohdaten_fabrik: Rohdatenfabrik = kern_rohdaten,
    spiegel_fabrik: Spiegelfabrik | None = spiegel_oeffnen,
) -> None:
    """06 §6 Schritte 2–6 für einen Lauf in `laeuft`; jeder andere Zustand: ohne Wirkung. Endet
    ohne Ausnahme, außer die Datenbank ist nicht schreibbar (A534) oder der Dienst hat keine
    KI-Wege (`KiWegeFehlen`, Programmfehler, A808)."""
    uhr = uhr or SystemUhr()
    x = m.Schrittlauf.objects.select_related("aufgabe__projekt").get(pk=lauf_id)
    if x.zustand != m.LaufZustand.LAEUFT:
        return
    projekt = x.aufgabe.projekt
    dienst = dienst_fuer(projekt, mit_arbeitsplatz=umsetzung.ist_unterlauf(x.schritt))
    with _abschluss(dienst, x, uhr) as st:
        try:
            definition = dienst.definition(x.schritt)
        except LadeFehler as e:
            # Hier erreicht nur ein Fehler der Anwendungsdefinition den Zweig (ein Fehler der
            # Projektdefinition ist schon ein ProjektLadefehler). Der Pfad kommt aus der Datei des
            # Fehlers, relativ zur Anwendung: nie als Repo-Datei `.schwabencode/…` und nie als
            # Serverpfad (E12).
            datei = Path(e.datei)
            pfad = (
                datei.relative_to(SCHRITTE.parent)
                if datei.is_relative_to(SCHRITTE.parent)
                else datei.name
            )
            raise LadeFehler(str(pfad), e.feld, e.text) from None
        if definition is None:
            raise ValueError(f"Keine Schrittdefinition f\u00fcr {x.schritt}")
        neuer_hash, quelle = dienst.herkunft(x.schritt)
        if (neuer_hash, quelle) != (x.definition_hash, x.definition_quelle):
            m.Schrittlauf.objects.filter(pk=x.pk).update(
                definition_hash=neuer_hash, definition_quelle=quelle
            )
            _Melder(x.pk).melden("Definition seit der Anlage ge\u00e4ndert")
        profil, st.geheim = _profil(projekt, x.modellprofil)
        a = DjangoSpeicher(projekt).aufgabe_lesen(x.aufgabe_id)
        schein = ScheinEinstellung(
            _schein_wurzel() / definition.kennung,
            fall=schein_fall(a.beschreibung),
            runde=x.runde,
            teil=x.schritt.partition(":")[2] if umsetzung.ist_unterlauf(x.schritt) else "",
        )
        roh: dict[str, str | Sequence[str]] = {}
        spiegel = None
        if x.schritt in platz.PLANUNG:
            # Ein fetch je Lauf, außerhalb jeder Transaktion; ein Fehler endet hier (A594).
            spiegel = spiegel_fabrik(projekt) if spiegel_fabrik is not None else None
            roh |= planung_rohdaten(dienst, a, x.schritt, projekt, spiegel)
        elif x.schritt == "rueckblick":
            roh |= dienst.rohdaten_rueckblick(a.id)  # B8, 05 §10.16: nur aus dem Stand
        temperatur: float | None = None
        if pruefkette.ist_pruefkette(x.schritt):
            roh |= pruefkette.rohdaten(projekt, a, x.schritt, projektgeheimnisse(projekt))
            eigen = definition.modell.profil if definition.modell is not None else ""
            if x.schritt == ARM2:  # 05 §10.11, R6: am Modell entschieden, das jetzt läuft
                temperatur = arm2_temperatur(x.modellprofil, eigen, platz.profilmodelle(projekt.pk))
        roh |= rohdaten_fabrik(dienst, a)  # die Kernquellen; als Naht in Tests auch mehr
        gateway = gateway_fuer(
            profil,
            schein,
            uhr=uhr,
            schein_erzwingen=settings.SC_SCHEIN_KI,
            transport=transport,
        )
        if umsetzung.ist_unterlauf(x.schritt):
            # Fehlertexte des Arbeitsplatzes können Werte des Projekts tragen (Ausgaben, git).
            st.geheim = tuple(dict.fromkeys((*st.geheim, *projektgeheimnisse(projekt))))
            ergebnis = umsetzung.ausfuehren(
                dienst,
                x,
                a,
                definition,
                profil,
                _Pruefgateway(gateway, x.pk),
                uhr,
                rahmen=_rahmen(),
            )
        else:
            ergebnis = ausfuehren(
                definition,
                profil,
                _Quelle(roh, spiegel),
                _Pruefgateway(gateway, x.pk),
                uhr,
                _Melder(x.pk),
                rahmen=_rahmen(),
                ebene=pruefkette.ebene(x.schritt),
                projektname=projekt.name,
                runde=x.runde,
                temperatur=temperatur,
                programmregeln=haken(
                    x.schritt,
                    umfeld_von=partial(dienst.programmregel_umfeld, x.aufgabe_id, x.schritt),
                ),
                bekannt=projektgeheimnisse(projekt),
            )
        st.rohausgaben = _ohne_nul(ergebnis.rohausgaben)
        st.messwerte = Messwerte(
            modell=ergebnis.modell,
            dauer_ms=ergebnis.dauer_ms,
            token_eingabe=ergebnis.token_eingabe,
            token_ausgabe=ergebnis.token_ausgabe,
        )
        st.im_ergebnis = True
        dienst.lauf_ergebnis(
            x.aufgabe_id,
            x.pk,
            _ohne_nul(ergebnis.ausgabe),
            _ohne_nul(eingabe_json(ergebnis.eingabe)),
            st.rohausgaben,
            messwerte=st.messwerte,
            beendet_am=uhr.jetzt(),
        )
