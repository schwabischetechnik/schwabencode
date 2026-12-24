"""02 §3 Aufgaben: Epic, Aufgabe, Schrittlauf, Befund, Werkzeugaufruf, Chatnachricht, Notiz,
Deployprotokoll, ein Fall je Zeile der Tabelle."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from django.db import IntegrityError, models, transaction
from django.db.models import ProtectedError

from schwabencode_web.aufgaben.models import (
    Aufgabe,
    Befund,
    Chatnachricht,
    Deployprotokoll,
    Epic,
    Notiz,
    Schrittlauf,
    Werkzeugaufruf,
)
from schwabencode_web.grundmodelle import LoeschenVerboten
from schwabencode_web.projekte.models import Umgebung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, faelle
from tests.hilfen.web_felder import SPEC_02, Feld, pruefe_zeile, ueberzaehlige_felder

pytestmark = pytest.mark.db

NUTZER = "konten.Nutzer"
LEER_FS = {"null": True, "blank": True}


def text(**werte: Any) -> Feld:
    return Feld(models.TextField, **werte)


def zahl(*vorgabe: int) -> Feld:
    """Ganzzahl, Pflicht; mit Argument die Vorgabe aus 02."""
    return Feld(models.IntegerField, **({"vorgabe": vorgabe[0]} if vorgabe else {}))


SPAETER = {"blank": True, "vorgabe": ""}  # Text, der erst später gesetzt wird (A403)
OPTIONAL_ZAHL = {"null": True, "blank": True}

EPIC = {
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt"),
    "titel": text(),
    "issue_nr": Feld(models.BigIntegerField, **OPTIONAL_ZAHL),
}

AUFGABE = {
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt"),
    "epic": Feld(models.ForeignKey, ziel="aufgaben.Epic", **LEER_FS),
    "kette": Feld(models.CharField, auswahl=("haupt", "fehler")),
    "titel": text(**SPAETER),
    "beschreibung": text(**SPAETER),
    "issue_nr": Feld(models.BigIntegerField, **OPTIONAL_ZAHL),
    "zustand": Feld(
        models.CharField,
        auswahl=("aktiv", "pausiert", "abgeschlossen", "abgebrochen"),
        vorgabe="aktiv",
    ),
    "pause_grund": Feld(
        models.CharField,
        auswahl=(
            "",
            "nutzer",
            "issue_geschlossen",
            "pr_geschlossen",
            "merge_ohne_pruefung",
            "issue_anlegen_gescheitert",
        ),
        blank=True,
        vorgabe="",
    ),
    "schritt": text(),
    "klasse": Feld(
        models.CharField, auswahl=("unbestimmt", "trivial", "normal", "gross"), vorgabe="unbestimmt"
    ),
    "sperrliste": Feld(models.JSONField, blank=True, vorgabe=[]),
    "plan": Feld(models.JSONField, **LEER_FS),
    "plan_entwurf": Feld(models.JSONField, **LEER_FS),
    "plan_runde": zahl(0),
    "plan_grenze": zahl(3),
    "pruef_runde": zahl(0),
    "durchgang": zahl(0),
    "nacharbeit": Feld(models.JSONField, blank=True, vorgabe=[]),
    "hand_paket": Feld(models.JSONField, **LEER_FS),
    "zweig": text(**SPAETER),
    "basis_commit": text(**SPAETER),
    "kopf_commit": text(**SPAETER),
    "pr_nr": Feld(models.BigIntegerField, **OPTIONAL_ZAHL),
    "merge_commit": text(**SPAETER),
    "angelegt_von": Feld(models.ForeignKey, ziel=NUTZER),
    "version": zahl(1),
}

LAUF_ZUSTAENDE = (
    "wartend",
    "laeuft",
    "ergebnis",
    "angenommen",
    "zurueckgewiesen",
    "fehlgeschlagen",
    "abgebrochen",
)
SCHRITTLAUF = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "schritt": text(),
    "prioritaet": zahl(5),
    "runde": zahl(),
    "nummer": zahl(),
    "art": Feld(models.CharField, auswahl=("ki", "mensch", "programm", "uebersprungen")),
    "zustand": Feld(models.CharField, auswahl=LAUF_ZUSTAENDE),
    "ausgeloest_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
    "ausgefuehrt_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
    "entschieden_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
    "grund": text(**SPAETER),
    "definition_hash": text(**SPAETER),
    "definition_quelle": Feld(
        models.CharField, auswahl=("anwendung", "projekt"), blank=True, vorgabe=""
    ),
    "modellprofil": text(**SPAETER),
    "modell": text(**SPAETER),
    "eingabe": Feld(models.JSONField),
    "eingabe_hash": text(**SPAETER),
    "gekuerzt": Feld(models.BooleanField, vorgabe=False),
    "ausgabe": Feld(models.JSONField, **LEER_FS),
    "rohausgaben": Feld(models.JSONField, blank=True, vorgabe=[]),
    "protokoll": Feld(models.JSONField, blank=True, vorgabe=[]),
    "fehler": text(**SPAETER),
    "begonnen_am": Feld(models.DateTimeField, **LEER_FS),
    "beendet_am": Feld(models.DateTimeField, **LEER_FS),
    "dauer_ms": Feld(models.IntegerField, **OPTIONAL_ZAHL),
    "token_eingabe": Feld(models.IntegerField, **OPTIONAL_ZAHL),
    "token_ausgabe": Feld(models.IntegerField, **OPTIONAL_ZAHL),
    "kommentar_id": Feld(models.BigIntegerField, **OPTIONAL_ZAHL),
}

BEFUND_STATUS = (
    "vermutet",
    "belegt",
    "widerlegt",
    "gewollt",
    "unentschieden",
    "behoben",
    "angenommen",
)
BEFUND = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "lauf": Feld(models.ForeignKey, ziel="aufgaben.Schrittlauf"),
    "weitere_laeufe": Feld(models.ManyToManyField, blank=True, ziel="aufgaben.Schrittlauf"),
    "fingerabdruck": text(),
    "runde": zahl(),
    "quelle": text(),
    "art": text(),
    "schwere": Feld(models.CharField, auswahl=("kritisch", "warnung")),
    "datei": text(**SPAETER),
    "zeile": Feld(models.IntegerField, **OPTIONAL_ZAHL),
    "titel": Feld(models.CharField, weitere={"max_length": 120}),
    "stelle": text(),
    "folge": text(),
    "vorschlag": text(),
    "beleg": Feld(models.JSONField, **LEER_FS),
    "status": Feld(models.CharField, auswahl=BEFUND_STATUS, vorgabe="vermutet"),
    "status_grund": text(**SPAETER),
    "entschieden_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
}

WERKZEUGAUFRUF = {
    "lauf": Feld(models.ForeignKey, ziel="aufgaben.Schrittlauf"),
    "nummer": zahl(),
    "werkzeug": Feld(
        models.CharField,
        auswahl=("lesen", "suchen", "aendern", "ausfuehren", "fertig", "antworten"),
    ),
    "argumente": Feld(models.JSONField),
    "ergebnis": text(),
    "erfolg": Feld(models.BooleanField),
    "dauer_ms": zahl(),
}

CHATNACHRICHT = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "rolle": Feld(models.CharField, auswahl=("nutzer", "ki", "werkzeug")),
    "nutzer": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
    "text": text(),
    "lauf": Feld(models.ForeignKey, ziel="aufgaben.Schrittlauf", **LEER_FS),
}

NOTIZ = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "quelle": Feld(models.CharField, auswahl=("forgejo", "anwendung")),
    "autor_name": text(),
    "text": text(),
    "forgejo_kommentar_id": Feld(models.BigIntegerField, eindeutig=True, **OPTIONAL_ZAHL),
}

DEPLOYPROTOKOLL = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "lauf": Feld(models.ForeignKey, ziel="aufgaben.Schrittlauf"),
    "umgebung": Feld(models.ForeignKey, ziel="projekte.Umgebung"),
    "commit": text(),
    "skript": Feld(models.CharField, auswahl=("deploy", "smoke")),
    "skript_hash": text(),
    "exit_code": Feld(models.IntegerField, **OPTIONAL_ZAHL),
    "ausgabe": text(),
    "begonnen_am": Feld(models.DateTimeField),
    "beendet_am": Feld(models.DateTimeField),
    "ausgeloest_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER_FS),
}

TABELLEN = [
    ("### Epic", Epic, EPIC),
    ("### Aufgabe", Aufgabe, AUFGABE),
    ("### Schrittlauf", Schrittlauf, SCHRITTLAUF),
    ("### Befund", Befund, BEFUND),
    ("### Werkzeugaufruf", Werkzeugaufruf, WERKZEUGAUFRUF),
    ("### Chatnachricht", Chatnachricht, CHATNACHRICHT),
    ("### Notiz", Notiz, NOTIZ),
    ("### Deployprotokoll", Deployprotokoll, DEPLOYPROTOKOLL),
]


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Epic"))
def test_epic(zeile: Zeile) -> None:
    pruefe_zeile(Epic, zeile, EPIC)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Aufgabe"))
def test_aufgabe(zeile: Zeile) -> None:
    pruefe_zeile(Aufgabe, zeile, AUFGABE)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Schrittlauf"))
def test_schrittlauf(zeile: Zeile) -> None:
    pruefe_zeile(Schrittlauf, zeile, SCHRITTLAUF)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Befund"))
def test_befund(zeile: Zeile) -> None:
    pruefe_zeile(Befund, zeile, BEFUND)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Werkzeugaufruf"))
def test_werkzeugaufruf(zeile: Zeile) -> None:
    pruefe_zeile(Werkzeugaufruf, zeile, WERKZEUGAUFRUF)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Chatnachricht"))
def test_chatnachricht(zeile: Zeile) -> None:
    pruefe_zeile(Chatnachricht, zeile, CHATNACHRICHT)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Notiz"))
def test_notiz(zeile: Zeile) -> None:
    pruefe_zeile(Notiz, zeile, NOTIZ)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Deployprotokoll"))
def test_deployprotokoll(zeile: Zeile) -> None:
    pruefe_zeile(Deployprotokoll, zeile, DEPLOYPROTOKOLL)


@pytest.mark.parametrize(
    ("ueberschrift", "modell", "erwartet"), TABELLEN, ids=[t[0] for t in TABELLEN]
)
def test_keine_felder_ausser_02(
    ueberschrift: str, modell: type[models.Model], erwartet: dict[str, Feld]
) -> None:
    assert ueberzaehlige_felder(modell, erwartet) == set()


def _abgelehnt(fabrikfunktion: Callable[..., object], **werte: object) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        fabrikfunktion(**werte)


@pytest.mark.django_db
def test_aufgabe_issue_nr_eindeutig_je_projekt_sobald_gesetzt() -> None:
    a = fabrik.aufgabe(issue_nr=5)
    fabrik.aufgabe(projekt=a.projekt)  # zwei ohne Nummer
    fabrik.aufgabe(projekt=a.projekt)
    fabrik.aufgabe(issue_nr=5)  # anderes Projekt
    _abgelehnt(fabrik.aufgabe, projekt=a.projekt, issue_nr=5)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("feld", "wert"),
    [
        ("kette", "neben"),
        ("zustand", "schlafend"),
        ("pause_grund", "laune"),
        ("klasse", "riesig"),
    ],
)
def test_aufgabe_auswahl_in_der_datenbank(feld: str, wert: str) -> None:
    _abgelehnt(fabrik.aufgabe, **{feld: wert})


@pytest.mark.django_db
def test_aufgabe_angelegt_von_pflicht() -> None:
    """Fundliste B1 Punkt 5: `angelegt_von` ist in der Datenbank Pflicht."""
    _abgelehnt(fabrik.aufgabe, angelegt_von=None)


@pytest.mark.django_db
def test_schrittlauf_nummer_eindeutig_je_aufgabe() -> None:
    lauf = fabrik.lauf(nummer=1)
    fabrik.lauf(nummer=1)  # andere Aufgabe
    _abgelehnt(fabrik.lauf, aufgabe=lauf.aufgabe, nummer=1)


def test_schrittlauf_index_aufgabe_schritt_runde() -> None:
    indizes = [tuple(i.fields) for i in Schrittlauf._meta.indexes]
    assert ("aufgabe", "schritt", "runde") in indizes


@pytest.mark.django_db
def test_schrittlauf_grund_pflicht_bei_uebersprungen() -> None:
    _abgelehnt(fabrik.lauf, art="uebersprungen", zustand="angenommen", grund="")
    fabrik.lauf(art="uebersprungen", zustand="angenommen", grund="weil")


@pytest.mark.django_db
def test_schrittlauf_grund_pflicht_bei_zurueckgewiesen() -> None:
    """02 Z.173; seit A183 setzt der Kern den Grund auf jedem Weg (A443, überholt A407)."""
    _abgelehnt(fabrik.lauf, art="programm", zustand="zurueckgewiesen", grund="")
    fabrik.lauf(art="programm", zustand="zurueckgewiesen", grund="Prüfungen nicht bestanden")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("feld", "wert"),
    [("art", "orakel"), ("zustand", "schlaeft"), ("definition_quelle", "fremd")],
)
def test_schrittlauf_auswahl_in_der_datenbank(feld: str, wert: str) -> None:
    _abgelehnt(fabrik.lauf, **{feld: wert})


def _befund(lauf: Schrittlauf, **werte: object) -> Befund:
    daten: dict[str, object] = {
        "aufgabe": lauf.aufgabe,
        "lauf": lauf,
        "fingerabdruck": "f1",
        "runde": 0,
        "quelle": "plan-review",
        "art": "logik",
        "schwere": "warnung",
        "titel": "Titel",
        "stelle": "x",
        "folge": "y",
        "vorschlag": "z",
    }
    daten.update(werte)
    return Befund.objects.create(**daten)


@pytest.mark.django_db
def test_befund_eindeutig_und_status_grund() -> None:
    lauf = fabrik.lauf()
    b = _befund(lauf)
    _befund(lauf, runde=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        _befund(lauf)
    for status in ("gewollt", "angenommen"):
        with pytest.raises(IntegrityError), transaction.atomic():
            _befund(lauf, fingerabdruck=status, status=status)
        _befund(lauf, fingerabdruck=status, status=status, status_grund="so gewollt")
    with pytest.raises(IntegrityError), transaction.atomic():
        _befund(lauf, fingerabdruck="s", schwere="egal")
    zweiter = fabrik.lauf(aufgabe=lauf.aufgabe)
    b.weitere_laeufe.add(zweiter)
    assert list(b.weitere_laeufe.all()) == [zweiter]


@pytest.mark.django_db
def test_werkzeugaufruf_nummer_eindeutig_je_lauf() -> None:
    lauf = fabrik.lauf()
    werte = {"lauf": lauf, "werkzeug": "lesen", "argumente": {}, "ergebnis": "", "erfolg": True}
    Werkzeugaufruf.objects.create(nummer=1, dauer_ms=3, **werte)
    with pytest.raises(IntegrityError), transaction.atomic():
        Werkzeugaufruf.objects.create(nummer=1, dauer_ms=3, **werte)
    with pytest.raises(IntegrityError), transaction.atomic():
        Werkzeugaufruf.objects.create(nummer=2, dauer_ms=3, **{**werte, "werkzeug": "loeschen"})


@pytest.mark.django_db
def test_chatnachricht_und_notiz() -> None:
    a = fabrik.aufgabe()
    Chatnachricht.objects.create(aufgabe=a, rolle="ki", text="hallo")
    with pytest.raises(IntegrityError), transaction.atomic():
        Chatnachricht.objects.create(aufgabe=a, rolle="system", text="x")
    Notiz.objects.create(aufgabe=a, quelle="anwendung", autor_name="sc", text="a")
    Notiz.objects.create(aufgabe=a, quelle="anwendung", autor_name="sc", text="b")
    Notiz.objects.create(
        aufgabe=a, quelle="forgejo", autor_name="anna", text="c", forgejo_kommentar_id=9
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Notiz.objects.create(
            aufgabe=a, quelle="forgejo", autor_name="anna", text="d", forgejo_kommentar_id=9
        )


def _deployprotokoll(skript: str = "deploy") -> Deployprotokoll:
    lauf = fabrik.lauf(art="programm", schritt="deploy-integration")
    p = lauf.aufgabe.projekt
    umgebung = Umgebung.objects.create(projekt=p, art="int", ssh=p.sandbox, arbeitsverzeichnis="/a")
    jetzt = datetime(2026, 12, 12, tzinfo=UTC)
    return Deployprotokoll.objects.create(
        aufgabe=lauf.aufgabe,
        lauf=lauf,
        umgebung=umgebung,
        commit="abc",
        skript=skript,
        skript_hash="h",
        ausgabe="ok",
        begonnen_am=jetzt,
        beendet_am=jetzt,
    )


@pytest.mark.django_db
def test_deployprotokoll_skript_aus_auswahl() -> None:
    _deployprotokoll("smoke")
    with pytest.raises(IntegrityError), transaction.atomic():
        _deployprotokoll("rollback")


@pytest.mark.django_db
def test_nie_geloescht() -> None:
    """02 §6: Aufgaben, Läufe, Befunde und Deployprotokolle werden nie gelöscht."""
    d = _deployprotokoll()
    lauf = d.lauf
    befund = _befund(lauf)
    for zeile in (d, befund, lauf, lauf.aufgabe):
        with pytest.raises(LoeschenVerboten):
            zeile.delete()
        with pytest.raises(LoeschenVerboten):
            type(zeile).objects.filter(pk=zeile.pk).delete()
    with pytest.raises(ProtectedError):
        lauf.aufgabe.projekt.delete()
    with pytest.raises(ProtectedError):
        lauf.aufgabe.angelegt_von.delete()
