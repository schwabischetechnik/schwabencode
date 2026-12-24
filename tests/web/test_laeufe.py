# SPDX-License-Identifier: EUPL-1.2
"""Brücke `laeufe/` (06 §1, §6; B4a): KI-Läufe als Jobs der Warteschlange `ki`, nur mit Schein-KI
bzw. einem httpx-Schein-Transport, ohne Netz und ohne echten Schlüssel (A520–A533)."""

import json
import logging
from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from django.db import DataError, OperationalError
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern.definition import LadeFehler
from schwabencode_kern.dienst import WIEDERHOLUNG, Akteur, Dienst, KiWegeFehlen, SpiegelNichtBereit
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.llm import ANTWORTTEXT_MAX, AnbieterFehler
from schwabencode_kern.schema import programmregeln_pruefen
from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo.aufbereitung import hinweiskommentar, laufkommentar
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.laeufe import bruecke, platz, tasks
from schwabencode_web.projekte import geheimnisse
from schwabencode_web.projekte.models import Modellprofil, Verbindung, VerbindungArt
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.spiegel import Ursprung
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_seiten import Besetzung
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, name, zeile

pytestmark = pytest.mark.db

SCHEIN = Path(__file__).resolve().parents[1] / "hilfen" / "schein"
# Ein Schlüssel ohne bekanntes Geheimnismuster: nur das wörtliche Ersetzen schwärzt ihn.
SCHLUESSEL = "Zq8vN2pLx7RtW4kY9mB3"


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


@pytest.fixture
def mit_verbindung(settings: Any) -> None:
    """compose.test.yml setzt `SC_SCHEIN_KI=1`; diese Tests prüfen den Weg über eine Verbindung
    mit httpx-Schein-Transport (kein Netz)."""
    settings.SC_SCHEIN_KI = False


def _wartend(b: Besetzung, a: KernAufgabe, schritt: str, profil: str, **kw: Any) -> int:
    return lauf(b, a, schritt, LaufZustand.WARTEND, modellprofil=profil, **kw).id


def _verbindung(gleichzeitig: int = 1) -> Verbindung:
    return Verbindung.objects.create(
        name=f"llm-{gleichzeitig}-{Verbindung.objects.count()}",
        art=VerbindungArt.LLM,
        einstellungen={
            "basis_url": "http://example.org/v1",  # nie erreicht: MockTransport
            "gleichzeitig": gleichzeitig,
            "schema_modus": "json_schema",
        },
        geheimnisse=geheimnisse.verschluesseln({"api_schluessel": SCHLUESSEL}),
    )


def _profil(b: Besetzung, name: str, v: Verbindung) -> None:
    Modellprofil.objects.create(projekt=b.projekt, name=name, verbindung=v, modell="testmodell")


def _antwort(inhalt: str) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": inhalt}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }


def _transport(*antworten: httpx.Response) -> httpx.MockTransport:
    folge = list(antworten)

    def senden(anfrage: httpx.Request) -> httpx.Response:
        return folge.pop(0)

    return httpx.MockTransport(senden)


def _triage_antwort() -> dict[str, Any]:
    return dict(json.loads((SCHEIN / "triage" / "antwort.json").read_text()))


def _triage_mit_verbindung(b: Besetzung) -> tuple[KernAufgabe, int, Verbindung]:
    v = _verbindung()
    _profil(b, "klein", v)
    a = aufgabe(b, "triage")
    return a, _wartend(b, a, "triage", "klein"), v


# --- Lauf angenommen, abgelehnt, Programmfehler -------------------------------------------


def test_triage_mit_schein_ki_endet_im_ergebnis_ohne_schein_fall_im_paket(b: Besetzung) -> None:
    """triage ist `mensch_eplus`: das Ergebnis wartet auf E+. Der Fallname wählt die Datei und
    steht nicht im Eingabepaket (06 §2)."""
    a = aufgabe(b, "triage", beschreibung="SCHEIN-FALL: gross\nBitte die Tabelle ändern.")
    lauf_id = _wartend(b, a, "triage", "klein")

    assert tasks.ki_platz_ausfuehren(None) == lauf_id

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.ERGEBNIS and x.modell == "schein"
    assert x.ausgabe == json.loads((SCHEIN / "triage" / "antwort.gross.json").read_text())
    assert x.begonnen_am is not None and x.beendet_am is not None
    paket = json.dumps(x.eingabe, ensure_ascii=False)
    assert "Bitte die Tabelle ändern." in paket and "SCHEIN-FALL" not in paket
    assert zeile(a).schritt == "triage"


def test_reparatur_ueber_den_haken_und_automatische_annahme(
    b: Besetzung, mit_verbindung: None
) -> None:
    """f-wege nimmt automatisch an. Die erste Antwort verletzt `wege-arten` (Programmregel, A252),
    der Haken `programmregeln=` lässt den Ausführer reparieren (A250), die zweite gilt."""
    gueltig = json.loads((SCHEIN / "f-wege" / "antwort.json").read_text())
    falsch = json.loads(json.dumps(gueltig))
    falsch["wege"][1]["art"] = "minimal"
    v = _verbindung()
    _profil(b, "schreiber", v)
    a = aufgabe(b, "f-wege", kette=Kette.FEHLER)
    lauf_id = _wartend(b, a, "f-wege", "schreiber")
    transport = _transport(
        httpx.Response(200, json=_antwort(json.dumps(falsch))),
        httpx.Response(200, json=_antwort(json.dumps(gueltig))),
    )

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        return {**bruecke.kern_rohdaten(dienst, k), "ursache": "Die Ursache."}

    # Die Quellen kommen hier aus der Naht, ohne Spiegel (§10.1 R3).
    bruecke.lauf_starten_und_ausfuehren(
        lauf_id, transport=transport, rohdaten_fabrik=fabrik, spiegel_fabrik=None
    )

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.ANGENOMMEN, x.fehler
    assert len(x.rohausgaben) == 2 and x.ausgabe == gueltig
    assert x.modell == "testmodell" and x.token_eingabe == 14
    assert zeile(a).schritt == "f-validieren"


def test_vom_dienst_abgelehntes_ergebnis_endet_fehlgeschlagen(b: Besetzung) -> None:
    """Lehnt der Dienst das Ergebnis ab, endet der Lauf `fehlgeschlagen` mit dem Grund, und der
    Job endet ohne Ausnahme (06 §6). Hier: der Schritt ist während des Laufs nicht mehr aktuell."""
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        m.Aufgabe.objects.filter(pk=k.id).update(schritt="erkundung")
        return bruecke.kern_rohdaten(dienst, k)

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler.startswith("Ergebnis abgelehnt:") and "nicht aktuell" in x.fehler
    assert len(x.rohausgaben) == 1


def test_lauf_ergebnis_mit_nicht_bereitem_spiegel(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1581: Ein nicht bereiter Spiegel ist keine Ablehnung des Ergebnisses. Während
    `lauf_ergebnis` setzt "Spiegel nicht bereit: ...", nie "Ergebnis abgelehnt: ..."."""
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")

    def nicht_bereit(self: Dienst, *args: Any, **kw: Any) -> None:
        raise SpiegelNichtBereit("Hauptzweig main fehlt im Spiegel")

    monkeypatch.setattr(Dienst, "lauf_ergebnis", nicht_bereit)
    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == "Spiegel nicht bereit: Hauptzweig main fehlt im Spiegel"


@pytest.mark.echter_spiegel
@pytest.mark.parametrize("zeitpunkt", ["haken", "lauf_ergebnis"])
def test_planentwurf_meldet_lesefehler(
    b: Besetzung, planspiegel: Ursprung, monkeypatch: pytest.MonkeyPatch, zeitpunkt: str
) -> None:
    planspiegel.commit(".schwabencode/projekt.toml", "[befehle")
    a = aufgabe(b, "planentwurf", plan_runde=1)
    lauf_id = _wartend(b, a, "planentwurf", "schreiber", runde=1)
    if zeitpunkt == "lauf_ergebnis":
        monkeypatch.setattr(bruecke, "haken", lambda *args, **kw: None)

    def quellen(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        roh = {"erkundung": "Probe", "projektbeschreibung": "Probe"}
        return {**bruecke.kern_rohdaten(dienst, k), **roh}

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=quellen, spiegel_fabrik=None)
    x = m.Schrittlauf.objects.get(pk=lauf_id)
    anfang = "Ergebnis abgelehnt" if zeitpunkt == "lauf_ergebnis" else "Abgelehnt"
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == (
        f"{anfang}: Die Projektdatei .schwabencode/projekt.toml "
        "ist auf dem Hauptzweig nicht lesbar: 1 Fehler"
    )


@pytest.mark.parametrize(
    ("datei", "erwartet"),
    [
        (bruecke.SCHRITTE / "triage" / "prompt.md", "schritte/triage/prompt.md"),
        (Path("/srv/geheim/x/prompt.md"), "prompt.md"),  # kein Serverpfad im Text (E12)
    ],
)
def test_fehler_der_anwendungsdefinition_nennt_die_datei_des_fehlers(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch, datei: Path, erwartet: str
) -> None:
    """Der Pfad kommt aus `e.datei`, relativ zur Anwendung: nicht immer `schritt.toml`, nie mit
    `.schwabencode/` und nie als Serverpfad."""

    def definition(self: Dienst, kennung: str) -> None:
        raise LadeFehler(datei, "prompt", "unbekannter Platzhalter X")

    monkeypatch.setattr(Dienst, "definition", definition)
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == f"LadeFehler: {erwartet}: prompt: unbekannter Platzhalter X"
    assert ".schwabencode" not in x.fehler and "/srv" not in x.fehler


def test_fehlendes_modellprofil_ist_ein_fehlschlag_mit_text(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "gibtsnicht")

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert "Modellprofil gibtsnicht fehlt" in x.fehler
    assert Benachrichtigung.objects.filter(aufgabe_id=a.id, ereignis="lauf_fehlgeschlagen").exists()


def test_anbieterfehler_schwaerzt_den_schluessel(b: Besetzung, mit_verbindung: None) -> None:
    v = _verbindung()
    _profil(b, "klein", v)
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")
    transport = _transport(httpx.Response(401, text=f"Incorrect API key provided: {SCHLUESSEL}"))

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=transport)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler.startswith("AnbieterFehler") and SCHLUESSEL not in x.fehler
    assert "[geschwärzt]" in x.fehler


class _KaputtesGateway:
    """Stellt den Kernteil nach K8 nach: ein Anbieterfehler mit ungekürztem Text (A538)."""

    ist_schein = False

    def __init__(self, text: str) -> None:
        self._text = text

    def anfragen(self, *args: Any, **kw: Any) -> Any:
        raise AnbieterFehler(self._text)


def test_schluessel_ueber_der_kuerzungsgrenze_nirgends_als_praefix(
    b: Besetzung, mit_verbindung: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A538: erst schwärzen, dann kürzen. Der Schlüssel liegt genau über der Grenze von 2000
    Zeichen; in `fehler`, Benachrichtigung und Kommentar steht weder er noch sein Präfix."""
    a, lauf_id, _ = _triage_mit_verbindung(b)
    vor = ANTWORTTEXT_MAX - 6
    text = f"{'x' * (vor - 1)} {SCHLUESSEL} Ende"
    assert text[vor : vor + 6] == SCHLUESSEL[:6]
    monkeypatch.setattr(bruecke, "gateway_fuer", lambda *a, **kw: _KaputtesGateway(text))

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN and "[geschwärzt]" in x.fehler
    assert x.fehler.endswith(" Ende")  # die Brücke kürzt nicht
    meldungen = [n.text for n in Benachrichtigung.objects.filter(aufgabe_id=a.id)]
    kommentare = [
        laufkommentar(z)
        for z in Outbox.objects.filter(aufgabe_id=a.id, aktion="kommentar_anlegen", lauf=lauf_id)
    ]
    assert meldungen and kommentare
    assert all("[geschwärzt]" in t for t in kommentare)
    for t in [x.fehler, *meldungen, *kommentare]:
        assert SCHLUESSEL[:6] not in t


def test_neustart_waehrend_der_reparatur_keine_weitere_anfrage(
    b: Besetzung, mit_verbindung: None
) -> None:
    """A536: Die Abbruchprüfung läuft vor jeder Anfrage, auch vor der Reparatur. Neustart während
    der ersten Anfrage: der alte Lauf schickt keine weitere, er bleibt `abgebrochen`, und der neue
    läuft danach allein über dieselbe Verbindung (gleichzeitig=1)."""
    a, alt, v = _triage_mit_verbindung(b)
    anfragen: list[str] = []

    def senden(anfrage: httpx.Request) -> httpx.Response:
        anfragen.append(lauf_zeile_zustand(alt))
        if len(anfragen) == 1:
            dienst_fuer(b.projekt).neu_starten(
                Akteur(None, ist_instanz_admin=True),
                a.id,
                name(b, "entwickler"),
                modellprofil="klein",
            )
        return httpx.Response(200, json=_antwort("kein JSON"))

    bruecke.lauf_starten_und_ausfuehren(alt, transport=httpx.MockTransport(senden))

    assert anfragen == [LaufZustand.LAEUFT]
    assert lauf_zeile_zustand(alt) == LaufZustand.ABGEBROCHEN
    neu = m.Schrittlauf.objects.get(aufgabe_id=a.id, zustand=LaufZustand.WARTEND).pk
    assert platz.lauf_waehlen(v.pk) == neu
    gueltig = json.dumps(_triage_antwort())
    bruecke.lauf_ausfuehren(neu, transport=_transport(httpx.Response(200, json=_antwort(gueltig))))
    assert lauf_zeile_zustand(neu) == LaufZustand.ERGEBNIS
    assert lauf_zeile_zustand(alt) == LaufZustand.ABGEBROCHEN


def test_ungueltig_nach_allen_versuchen_behaelt_die_rohausgaben(
    b: Besetzung, mit_verbindung: None
) -> None:
    """triage hat 2 Reparaturversuche: drei ungültige Antworten, alle drei bleiben am Lauf."""
    _, lauf_id, _ = _triage_mit_verbindung(b)
    transport = _transport(
        *(httpx.Response(200, json=_antwort(f"kein JSON {i}")) for i in range(3))
    )

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=transport)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN and x.fehler.startswith("AusgabeUngueltig")
    assert x.rohausgaben == [f"kein JSON {i}" for i in range(3)]


# --- Fehlerweg nach dem Start (A534, A535) -------------------------------------------------


def _mit_nul(b: Besetzung) -> tuple[KernAufgabe, int, httpx.MockTransport, dict[str, Any]]:
    a, lauf_id, _ = _triage_mit_verbindung(b)
    wert = _triage_antwort()
    roh = {**wert, "begruendung": wert["begruendung"] + "\u0000"}
    return a, lauf_id, _transport(httpx.Response(200, json=_antwort(json.dumps(roh)))), wert


def test_nul_in_der_antwort_wird_vor_dem_dienst_entfernt(
    b: Besetzung, mit_verbindung: None
) -> None:
    _, lauf_id, transport, wert = _mit_nul(b)

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=transport)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.ERGEBNIS, x.fehler
    assert x.ausgabe == wert


def test_datenfehler_nach_dem_start_endet_fehlgeschlagen(
    b: Besetzung, mit_verbindung: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ohne die Bereinigung lehnt PostgreSQL `\\u0000` in jsonb ab (DataError in `lauf_ergebnis`):
    der Lauf endet trotzdem `fehlgeschlagen` und belegt die Verbindung nicht weiter."""
    a, lauf_id, transport, _ = _mit_nul(b)
    monkeypatch.setattr(bruecke, "_ohne_nul", lambda wert: wert)

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=transport)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN and x.fehler.startswith("DataError"), x.fehler
    assert len(x.rohausgaben) == 1
    assert Benachrichtigung.objects.filter(aufgabe_id=a.id, ereignis="lauf_fehlgeschlagen").exists()


def _lauf_fehlgeschlagen_scheitert(monkeypatch: pytest.MonkeyPatch, mal: int) -> list[str]:
    echt = Dienst.lauf_fehlgeschlagen
    texte: list[str] = []

    def kaputt(
        self: Dienst, aufgabe_id: int, lauf_id: int, fehler: str, *a: Any, **kw: Any
    ) -> None:
        texte.append(fehler)
        if len(texte) <= mal:
            raise (DataError if mal == 1 else OperationalError)("kaputt")
        echt(self, aufgabe_id, lauf_id, fehler, *a, **kw)

    monkeypatch.setattr(Dienst, "lauf_fehlgeschlagen", kaputt)
    return texte


def test_fehlschlag_nicht_speicherbar_gibt_trotzdem_frei(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stufe 2 (A534): scheitert der volle Fehlschlag, schreibt die Brücke einen kurzen."""
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "gibtsnicht")
    texte = _lauf_fehlgeschlagen_scheitert(monkeypatch, 1)

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert len(texte) == 2 and "Modellprofil gibtsnicht fehlt" in texte[0]
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert x.fehler == "Fehlschlag nicht speicherbar (ValueError, DataError)"


def test_ohne_schreibbare_datenbank_geht_der_fehler_nach_oben(
    b: Besetzung, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stufe 3 (A534): ist auch der kurze Fehlschlag nicht schreibbar, bleibt der Lauf `laeuft`
    für die Rückholung (B5, A530), und der Fehler geht nach oben."""
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "gibtsnicht")
    _lauf_fehlgeschlagen_scheitert(monkeypatch, 2)

    with pytest.raises(OperationalError):
        bruecke.lauf_starten_und_ausfuehren(lauf_id)

    assert lauf_zeile_zustand(lauf_id) == LaufZustand.LAEUFT


# Ein Schlüssel ohne Geheimnismuster, dessen JSON- und URL-Form vom Wert abweichen (A703).
ZEICHENSCHLUESSEL = 'Wert/mit+Zeichen"und\\Ende'


def test_fehlertext_nennt_fuer_jede_ablehnung_abgelehnt() -> None:
    """A1476: Eine Unterklasse von `Abgelehnt` (ProjektLadefehler) zeigt keinen Klassennamen."""
    from schwabencode_kern.dienst import Abgelehnt, ProjektLadefehler

    assert bruecke.fehlertext(Abgelehnt("zu"), ()) == "Abgelehnt: zu"
    assert bruecke.fehlertext(ProjektLadefehler("zu"), ()) == "Abgelehnt: zu"
    assert bruecke.fehlertext(ValueError("zu"), ()) == "ValueError: zu"


def test_fehlertext_ruft_die_kernschwaerzung(
    b: Besetzung, mit_verbindung: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auflage 4, A810: Die Brücke schwärzt nicht selbst, sie ruft die eine Schwärzung des Kerns
    mit dem Schlüssel der Verbindung als `bekannt`. Ohne diesen Aufruf (Mutante) wird der Test
    rot; die Formen selbst prüft tests/kern/pruefungen/test_geheimnisse.py."""
    v = _verbindung()
    v.geheimnisse = geheimnisse.verschluesseln({"api_schluessel": ZEICHENSCHLUESSEL})
    v.save()
    _profil(b, "klein", v)
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")
    formen = (json.dumps(ZEICHENSCHLUESSEL)[1:-1], quote(ZEICHENSCHLUESSEL, safe=""))
    assert all(f != ZEICHENSCHLUESSEL for f in formen)
    text = f"Echo: {formen[0]} und {formen[1]}"
    monkeypatch.setattr(bruecke, "gateway_fuer", lambda *a, **kw: _KaputtesGateway(text))
    aufrufe: list[tuple[str, tuple[str, ...]]] = []
    kern = bruecke.schwaerzen

    def huelle(t: str, *, bekannt: Sequence[str] = ()) -> str:
        aufrufe.append((t, tuple(bekannt)))
        return kern(t, bekannt=bekannt)

    monkeypatch.setattr(bruecke, "schwaerzen", huelle)

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert [k for _, k in aufrufe] == [(ZEICHENSCHLUESSEL,)]
    assert all(f not in x.fehler for f in formen) and x.fehler.count("[geschwärzt]") == 2


def _zeitlimit_verbindung(zeitlimit_s: int | None) -> Verbindung:
    v = _verbindung()
    if zeitlimit_s is not None:
        v.einstellungen = {**v.einstellungen, "zeitlimit_s": zeitlimit_s}
        v.save()
    return v


@pytest.mark.parametrize(("zeitlimit_s", "erwartet"), [(5, 5), (None, 600), (0, 600)])
def test_profil_liest_zeitlimit_der_verbindung(
    b: Besetzung, zeitlimit_s: int | None, erwartet: int
) -> None:
    """A583, Abschlussliste B4: `_profil` liest `zeitlimit_s` der Verbindung (02 Z.54, Vorgabe
    600, wie ein leeres Feld)."""
    _profil(b, "klein", _zeitlimit_verbindung(zeitlimit_s))

    profil, _ = bruecke._profil(b.projekt, "klein")

    assert profil.verbindung is not None and profil.verbindung.zeitlimit_s == erwartet


def test_zeitlimit_der_verbindung_wird_uebergeben(b: Besetzung, mit_verbindung: None) -> None:
    """Je Versuch gilt höchstens das Zeitlimit der Verbindung, hier 5 statt der Restzeit."""
    erwartet = 5
    _profil(b, "klein", _zeitlimit_verbindung(erwartet))
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")
    zeiten: list[float] = []

    def senden(anfrage: httpx.Request) -> httpx.Response:
        zeiten.append(anfrage.extensions["timeout"]["read"])
        return httpx.Response(200, json=_antwort(json.dumps(_triage_antwort())))

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=httpx.MockTransport(senden))

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand != LaufZustand.FEHLGESCHLAGEN, x.fehler
    assert zeiten and all(z == erwartet for z in zeiten)


def _immer(status: int) -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(status, text="nein"))


def _laeufe(a: KernAufgabe, schritt: str) -> list[m.Schrittlauf]:
    return list(m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt=schritt).order_by("pk"))


def test_anbieterfehler_wird_einmal_wiederholt(
    b: Besetzung, mit_verbindung: None, caplog: pytest.LogCaptureFixture
) -> None:
    """W3 (A537, A598): 503 nach allen Versuchen ist ein technischer Fehler. Der Lauf endet
    `fehlgeschlagen`, die Brücke legt über den Kern genau eine Wiederholung an (triage:
    `wiederholungen = 1`), ohne Akteur und mit Grund. Der zweite Fehlschlag legt keinen weiteren
    Lauf an. Der Hinweis im Kommentar hat seine Überschrift (E12)."""
    a, lauf_id, _ = _triage_mit_verbindung(b)
    uhr = FestUhr()
    uhr.zeit = timezone.now()

    bruecke.lauf_starten_und_ausfuehren(lauf_id, uhr=uhr, transport=_immer(503))

    erst, neu = _laeufe(a, "triage")
    assert erst.zustand == LaufZustand.FEHLGESCHLAGEN and "AnbieterFehler" in erst.fehler
    assert (neu.zustand, neu.art, neu.ausgeloest_von_id) == (
        LaufZustand.WARTEND,
        LaufArt.KI,
        None,
    )
    assert neu.grund.startswith(WIEDERHOLUNG) and neu.modellprofil == erst.modellprofil
    hinweis = Outbox.objects.get(aufgabe_id=a.id, nutzlast__hinweis="lauf_wiederholt")
    assert hinweiskommentar(hinweis).startswith("### Lauf wird wiederholt")

    with caplog.at_level(logging.INFO, logger=bruecke.__name__):
        bruecke.lauf_starten_und_ausfuehren(neu.pk, uhr=uhr, transport=_immer(503))

    assert [x.zustand for x in _laeufe(a, "triage")] == [LaufZustand.FEHLGESCHLAGEN] * 2
    assert f"Lauf {neu.pk}: keine Wiederholung (Wiederholungen erschöpft)" in caplog.messages


def test_fehler_beim_wiederholen_beendet_den_job_nicht(
    b: Besetzung,
    mit_verbindung: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """E3: Der Job endet immer erfolgreich (06 §6); ein unerwarteter Fehler beim Anlegen der
    Wiederholung wird mit Stack protokolliert, der Fehlschlag bleibt geschrieben."""
    a, lauf_id, _ = _triage_mit_verbindung(b)

    def kaputt(self: Dienst, aufgabe_id: int, lauf_id: int) -> None:
        raise RuntimeError("Datenbank weg")

    monkeypatch.setattr(Dienst, "lauf_wiederholen", kaputt)

    bruecke.lauf_starten_und_ausfuehren(lauf_id, uhr=FestUhr(), transport=_immer(503))

    assert [x.zustand for x in _laeufe(a, "triage")] == [LaufZustand.FEHLGESCHLAGEN]
    eintrag = next(r for r in caplog.records if "Wiederholung nicht angelegt" in r.message)
    assert eintrag.exc_info is not None and "Datenbank weg" in str(eintrag.exc_info[1])


def test_ki_wege_fehlen_beim_wiederholen_gehen_nach_oben(
    b: Besetzung, mit_verbindung: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A808: Der Programmfehler `KiWegeFehlen` wird auch beim Wiederholen nicht geschluckt."""
    _, lauf_id, _ = _triage_mit_verbindung(b)

    def ohne_wege(self: Dienst, aufgabe_id: int, lauf_id: int) -> None:
        raise KiWegeFehlen("ohne ki_wege")

    monkeypatch.setattr(Dienst, "lauf_wiederholen", ohne_wege)

    with pytest.raises(KiWegeFehlen):
        bruecke.lauf_starten_und_ausfuehren(lauf_id, uhr=FestUhr(), transport=_immer(503))
    assert m.Schrittlauf.objects.get(pk=lauf_id).zustand == LaufZustand.FEHLGESCHLAGEN


def test_nul_im_geheimwert_wird_vor_dem_schwaerzen_entfernt(
    b: Besetzung, mit_verbindung: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kalt-Review: Erst NUL entfernen, dann schwärzen. Andersherum fände die Schwärzung den Wert
    mit eingeschobenem NUL nicht, und das Entfernen setzte ihn danach im Klartext zusammen."""
    v = _verbindung()
    v.geheimnisse = geheimnisse.verschluesseln({"api_schluessel": ZEICHENSCHLUESSEL})
    v.save()
    _profil(b, "klein", v)
    lauf_id = _wartend(b, aufgabe(b, "triage"), "triage", "klein")
    mit_nul = ZEICHENSCHLUESSEL.replace("+", "+\x00")
    monkeypatch.setattr(
        bruecke, "gateway_fuer", lambda *a, **kw: _KaputtesGateway(f"bad key {mit_nul}")
    )

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert ZEICHENSCHLUESSEL not in x.fehler and "bad key [geschwärzt]" in x.fehler


@pytest.mark.parametrize("status", [401, 404])
def test_ablehnung_des_anbieters_wird_nicht_wiederholt(
    b: Besetzung, mit_verbindung: None, status: int
) -> None:
    """E18, A598: 400–499 außer 408 und 429 ist Konfiguration; kein neuer Lauf."""
    a, lauf_id, _ = _triage_mit_verbindung(b)

    bruecke.lauf_starten_und_ausfuehren(lauf_id, transport=_immer(status))

    assert [x.zustand for x in _laeufe(a, "triage")] == [LaufZustand.FEHLGESCHLAGEN]
    assert not Outbox.objects.filter(aufgabe_id=a.id, nutzlast__hinweis="lauf_wiederholt")


def test_fehlende_pflichtquelle_endet_fehlgeschlagen(b: Besetzung) -> None:
    """audit braucht `diff` aus dem Spiegel (B6); ohne Basis- und Kopf-Commit der Aufgabe endet die
    Brücke mit einem sauberen Fehlschlag. Die Schritte von B4c P3 prüft test_laeufe_planung.py,
    umsetzung test_laeufe_umsetzung.py, die Prüfkette mit Spiegel test_laeufe_pruefkette.py."""
    a = aufgabe(b, "audit", issue_nr=44)
    lauf_id = _wartend(b, a, "audit:logik", "pruefer")

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert "Prüfkette ohne basis_commit oder kopf_commit" in x.fehler, x.fehler


def test_umsetzung_ohne_plan_endet_fehlgeschlagen(b: Besetzung) -> None:
    a = aufgabe(b, "umsetzung")
    lauf_id = _wartend(b, a, "umsetzung:1", "schreiber")

    bruecke.lauf_starten_und_ausfuehren(lauf_id)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.FEHLGESCHLAGEN
    assert "Planschritt 1 gibt es nicht" in x.fehler


def test_melder_schreibt_das_protokoll(b: Besetzung) -> None:
    """A525: f-validieren (`je_frage`) meldet jede Frage; die Brücke hängt die Meldungen an
    `Schrittlauf.protokoll` an, in Reihenfolge und ohne Überschreiben."""
    a = aufgabe(b, "f-validieren", kette=Kette.FEHLER)
    lauf_id = _wartend(b, a, "f-validieren", "klein")

    def fabrik(dienst: Dienst, k: KernAufgabe) -> Mapping[str, str | Sequence[str]]:
        roh = {"ursache": "Die Ursache.", "wege": "Zwei Wege.", "konsumenten": "Keine."}
        return {**bruecke.kern_rohdaten(dienst, k), **roh}

    bruecke.lauf_starten_und_ausfuehren(lauf_id, rohdaten_fabrik=fabrik, spiegel_fabrik=None)

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert [e["text"] for e in x.protokoll] == ["Frage 1 von 2", "Frage 2 von 2"], x.fehler
    assert all(e["stufe"] == "info" and e["zeit"] for e in x.protokoll)


def test_haken_bindet_frage_quellen_und_umfeld() -> None:
    """A524, A774: Ohne `umfeld_von` nur `{"frage": …}` bzw. nichts; mit ihm kommt das Umfeld des
    Dienstes dazu, unverändert, und die Frage des Ausführers gilt vor einem gleichen Schlüssel."""
    wert: dict[str, Any] = {"wege": []}
    haken = bruecke.haken("f-wege")
    assert haken(wert, None, {}) == programmregeln_pruefen("f-wege", wert, LaufArt.KI, None)
    erwartet = programmregeln_pruefen("f-wege", wert, LaufArt.KI, {"frage": "x"})
    assert haken(wert, "x", {}) == erwartet
    u: dict[str, Any] = {"offene": (1, 2)}  # die offene Entscheidung 2 hat keine Antwort
    antwort: dict[str, Any] = {"antworten": [{"nr": 1, "gewaehlt": "a", "anmerkung": None}]}
    erwartet = programmregeln_pruefen("entscheidungen", antwort, LaufArt.KI, {**u, "frage": "x"})
    assert erwartet  # sonst prüfte der Test nichts
    assert bruecke.haken("entscheidungen", umfeld_von=lambda: u)(antwort, "x", {}) == erwartet
    assert u == {"offene": (1, 2)}
    gelesen: list[int] = []

    def lesen() -> dict[str, Any]:
        gelesen.append(1)
        return u

    je_pruefung = bruecke.haken("entscheidungen", umfeld_von=lesen)
    assert gelesen == []  # beim Bau des Hakens wird nichts gelesen
    assert je_pruefung(antwort, "x", {}) == erwartet and je_pruefung(antwort, "x", {}) == erwartet
    assert len(gelesen) == 2  # das Umfeld entsteht je Prüfung neu (A1429)
    urteil: dict[str, Any] = {"urteil": "tritt_ein"}  # passt nicht zur Linse `absicht`
    erwartet = programmregeln_pruefen(
        "befund-linse", urteil, LaufArt.KI, {"x": 1, "frage": "absicht"}
    )
    linse = bruecke.haken("befund-linse", umfeld_von=lambda: {"x": 1, "frage": "kern"})
    assert erwartet and linse(urteil, "absicht", {}) == erwartet  # die Frage gilt vor `kern`


@pytest.mark.parametrize("suche", ["a.py:3: x", ["a.py:3: x"]])
def test_haken_reicht_treffer_suche_und_umfeld_durch(suche: str | list[str]) -> None:
    """A774, A1430: `treffer_suche` aus den Quellen, als Text oder als Liste (so liefert sie der
    Lauf), kommt als Umfeld in die Regel `treffer-in-suche`. Die Quellen sind schreibgeschützt:
    der Haken schreibt nie hinein."""
    quellen = MappingProxyType({"treffer_suche": suche})
    innen: dict[str, Any] = {"treffer": [{"datei": "a.py"}]}
    fremd: dict[str, Any] = {"treffer": [{"datei": "fremd.py"}]}
    haken = bruecke.haken("erkundung")
    assert haken(innen, None, quellen) == []
    fehler = haken(fremd, None, quellen)
    assert len(fehler) == 1
    assert "fremd.py" in fehler[0] and "steht nicht in treffer_suche" in fehler[0]
    assert haken(fremd, None, {}) == []  # ohne die Quelle leer erfüllt (A772)
    mit_umfeld = bruecke.haken("erkundung", umfeld_von=lambda: {"offene": (1,)})
    assert mit_umfeld(fremd, None, quellen) == fehler


def test_lauf_bindet_das_umfeld_des_dienstes(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    """A774: Der Lauf übergibt dem Haken `umfeld_von` für seine Aufgabe und seinen Schritt. Ohne
    die Bindung bleibt die Liste der Aufrufe leer."""
    aufrufe: list[tuple[int, str]] = []
    monkeypatch.setattr(Dienst, "programmregel_umfeld", lambda _, nr, k: aufrufe.append((nr, k)))
    a = aufgabe(b, "triage")

    bruecke.lauf_starten_und_ausfuehren(_wartend(b, a, "triage", "klein"))

    assert aufrufe and set(aufrufe) == {(a.id, "triage")}


# --- Idempotenz und Sperre ----------------------------------------------------------------


def test_zweimal_zugestellt_wirkt_einmal(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    lauf_id = _wartend(b, a, "triage", "klein")

    bruecke.lauf_starten_und_ausfuehren(lauf_id)
    erst = m.Schrittlauf.objects.get(pk=lauf_id)
    bruecke.lauf_starten_und_ausfuehren(lauf_id)
    assert tasks.ki_platz_ausfuehren(None) is None

    x = m.Schrittlauf.objects.get(pk=lauf_id)
    assert x.zustand == LaufZustand.ERGEBNIS and x.rohausgaben == erst.rohausgaben
    assert x.beendet_am == erst.beendet_am
    assert m.Schrittlauf.objects.filter(aufgabe_id=a.id).count() == 1


def test_sperre_greift_bei_gleichzeitig_eins(b: Besetzung) -> None:
    eins = aufgabe(b, "triage")
    lauf(b, eins, "triage", LaufZustand.LAEUFT, modellprofil="klein")
    zwei = aufgabe(b, "triage", issue_nr=43)
    lauf_id = _wartend(b, zwei, "triage", "klein")

    assert platz.lauf_waehlen(None) is None
    assert lauf_zeile_zustand(lauf_id) == LaufZustand.WARTEND


def test_gleichzeitig_zwei_startet_den_zweiten(b: Besetzung) -> None:
    v = _verbindung(gleichzeitig=2)
    _profil(b, "klein", v)
    eins = aufgabe(b, "triage")
    lauf(b, eins, "triage", LaufZustand.LAEUFT, modellprofil="klein")
    zwei = aufgabe(b, "triage", issue_nr=43)
    lauf_id = _wartend(b, zwei, "triage", "klein")

    assert platz.lauf_waehlen(None) is None  # anderer Schlüssel
    assert platz.lauf_waehlen(v.pk) == lauf_id
    assert lauf_zeile_zustand(lauf_id) == LaufZustand.LAEUFT
    assert platz.lauf_waehlen(v.pk) is None


def test_prioritaet_vor_eingang(b: Besetzung) -> None:
    alt = _wartend(b, aufgabe(b, "triage"), "triage", "klein")
    neu = _wartend(b, aufgabe(b, "triage", issue_nr=43), "triage", "klein", prioritaet=1)

    assert platz.lauf_waehlen(None) == neu
    assert lauf_zeile_zustand(alt) == LaufZustand.WARTEND


def test_nicht_startbarer_kandidat_wird_uebersprungen(b: Besetzung) -> None:
    pausiert = aufgabe(b, "triage", zustand=AufgabeZustand.PAUSIERT)
    erst = _wartend(b, pausiert, "triage", "klein")
    zweit = _wartend(b, aufgabe(b, "triage", issue_nr=43), "triage", "klein")

    assert platz.lauf_waehlen(None) == zweit
    assert lauf_zeile_zustand(erst) == LaufZustand.WARTEND


def test_nur_schritte_der_positivliste(b: Besetzung) -> None:
    """chat:nachricht (B4b) und `umsetzung:hand` bleiben wartend (A531, A539): kein Fehlschlag.
    Die Schritte von B4c P3, `umsetzung:<n>` und die Unterläufe der Prüfkette (B6, eigene Tests
    in test_laeufe_pruefkette.py) startet die Platzwahl."""
    wartend = [
        _wartend(b, aufgabe(b, "umsetzung"), "umsetzung:hand", "schreiber"),
        _wartend(b, aufgabe(b, "chat", issue_nr=43), "chat:nachricht", "chat"),
    ]

    assert platz.lauf_waehlen(None) is None
    assert platz.KENNUNGEN == {"triage", "chat:entwurf", "rueckblick"} | platz.PLANUNG  # B8
    assert [lauf_zeile_zustand(i) for i in wartend] == [LaufZustand.WARTEND] * 2
    assert not Benachrichtigung.objects.exists()


def test_schritte_von_b4c_p3_startet_die_platzwahl(b: Besetzung) -> None:
    """Gegenstück: ein wartender erkundung-Lauf wird gewählt und gestartet (B4c P3)."""
    lauf_id = _wartend(b, aufgabe(b, "erkundung"), "erkundung", "klein")

    assert platz.lauf_waehlen(None) == lauf_id
    assert lauf_zeile_zustand(lauf_id) == LaufZustand.LAEUFT


def test_obergrenze_ueber_alle_verbindungen(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platz, "KI_GESAMT", 1)
    v = _verbindung()
    _profil(b, "klein", v)
    lauf(b, aufgabe(b, "triage"), "triage", LaufZustand.LAEUFT, modellprofil="schreiber")
    _wartend(b, aufgabe(b, "triage", issue_nr=43), "triage", "klein")

    assert platz.lauf_waehlen(v.pk) is None


def lauf_zeile_zustand(lauf_id: int) -> str:
    return str(m.Schrittlauf.objects.get(pk=lauf_id).zustand)


# --- Einreihen ----------------------------------------------------------------------------


def _jobs() -> list[ProcrastinateJob]:
    return list(ProcrastinateJob.objects.filter(task_name="laeufe.ki_platz"))


def test_neuer_ki_lauf_reiht_ki_platz_ein(
    b: Besetzung, django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        _wartend(b, aufgabe(b, "triage"), "triage", "klein")
        _wartend(b, aufgabe(b, "umsetzung", issue_nr=43), "umsetzung:hand", "schreiber")
        _wartend(b, aufgabe(b, "chat", issue_nr=45), "chat:nachricht", "chat")
        lauf(
            b, aufgabe(b, "triage", issue_nr=44), "triage", LaufZustand.WARTEND, art=LaufArt.MENSCH
        )

    jobs = _jobs()
    assert len(jobs) == 1
    assert jobs[0].queue_name == "ki" and jobs[0].args == {"schluessel": None}


def test_nachschub_reiht_hoechstens_einen_je_schluessel_ein(b: Besetzung) -> None:
    _wartend(b, aufgabe(b, "triage"), "triage", "klein")
    _wartend(b, aufgabe(b, "triage", issue_nr=43), "triage", "klein")
    ProcrastinateJob.objects.all().delete()

    tasks.nachschub_ausfuehren()
    tasks.nachschub_ausfuehren()

    jobs = _jobs()
    assert len(jobs) == 1 and jobs[0].queueing_lock == tasks.nachschub_sperre(None)


def test_nach_laufende_wird_nachgereiht(b: Besetzung) -> None:
    """06 §1: Jeder KI-Lauf, der endet, reiht einen neuen `ki_platz` ein; ohne gestarteten Lauf
    reiht der Job nichts ein."""
    lauf_id = _wartend(b, aufgabe(b, "triage"), "triage", "klein")
    ProcrastinateJob.objects.all().delete()

    assert tasks.ki_platz_ausfuehren(None) == lauf_id
    jobs = _jobs()
    assert len(jobs) == 1 and jobs[0].queue_name == "ki"
    assert jobs[0].args == {"schluessel": None}

    ProcrastinateJob.objects.all().delete()
    assert tasks.ki_platz_ausfuehren(None) is None
    assert _jobs() == []


def test_neuer_programmlauf_pruefungen_reiht_programm_lauf_ein(
    b: Besetzung, django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        a = aufgabe(b, "pruefungen", issue_nr=43)
        x = lauf(b, a, "pruefungen", LaufZustand.WARTEND, art=LaufArt.PROGRAMM)
        lauf(b, aufgabe(b, "deploy-integration", issue_nr=44), "deploy-integration",
             LaufZustand.WARTEND, art=LaufArt.PROGRAMM)  # fmt: skip
    jobs = list(ProcrastinateJob.objects.filter(task_name="laeufe.programm_lauf"))
    assert [(j.queue_name, j.args) for j in jobs] == [("standard", {"lauf_id": x.id})]
    tasks.programm_nachschub()  # der Job wartet schon: kein zweiter
    assert ProcrastinateJob.objects.filter(task_name="laeufe.programm_lauf").count() == 1


def test_wiederanlauf_bricht_ueberfaellige_ab_und_wiederholt(b: Besetzung) -> None:
    """03 Z.248, S10 ohne Worker: Zeitlimit 600 s plus 120 s überschritten → „Worker-Abbruch“
    und eine Wiederholung; ein frischer laufender Lauf bleibt."""
    uhr = FestUhr()
    alt = aufgabe(b, "triage")
    tot = lauf(b, alt, "triage", LaufZustand.LAEUFT, modellprofil="klein",
               begonnen_am=uhr.jetzt() - timedelta(seconds=721))  # fmt: skip
    frisch_a = aufgabe(b, "triage", issue_nr=44)
    frisch = lauf(b, frisch_a, "triage", LaufZustand.LAEUFT, modellprofil="klein",
                  begonnen_am=uhr.jetzt() - timedelta(seconds=700))  # fmt: skip

    assert tasks.wiederanlauf_ausfuehren(uhr) == [tot.id]

    x = m.Schrittlauf.objects.get(pk=tot.id)
    assert (x.zustand, x.fehler) == (LaufZustand.FEHLGESCHLAGEN, "Worker-Abbruch")
    neu = m.Schrittlauf.objects.filter(aufgabe_id=alt.id, zustand=LaufZustand.WARTEND).get()
    assert neu.grund.startswith(WIEDERHOLUNG) and neu.modellprofil == "klein"
    assert lauf_zeile_zustand(frisch.id) == LaufZustand.LAEUFT
    assert tasks.wiederanlauf_ausfuehren(uhr) == []  # die Wiederholung wartet, nichts läuft mehr
