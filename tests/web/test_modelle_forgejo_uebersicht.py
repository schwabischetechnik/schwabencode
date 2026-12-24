"""02 §4 Forgejo (Outbox, Abgleichstand, Ratenstand) und §5 Übersicht (Benachrichtigung, Herzschlag,
Definitionsvorschlag), ein Fall je Zeile der Tabelle."""

from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from django.db import IntegrityError, models, transaction

from schwabencode_web.forgejo.models import Abgleichstand, Outbox, Ratenstand
from schwabencode_web.grundmodelle import LoeschenVerboten
from schwabencode_web.uebersicht.models import Benachrichtigung, Definitionsvorschlag, Herzschlag
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, faelle
from tests.hilfen.web_felder import SPEC_02, Feld, pruefe, pruefe_zeile, ueberzaehlige_felder

pytestmark = pytest.mark.db

NUTZER = "konten.Nutzer"
LEER = {"null": True, "blank": True}
JETZT = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
_SCHLUESSEL = count(1)

OUTBOX = {
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt"),
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe", **LEER),
    "epic": Feld(models.ForeignKey, ziel="aufgaben.Epic", **LEER),
    "aktion": Feld(
        models.CharField,
        auswahl=(
            "issue_anlegen",
            "issue_aendern",
            "kommentar_anlegen",
            "kommentar_aendern",
            "etiketten_setzen",
            "issue_schliessen",
            "issue_oeffnen",
        ),
    ),
    "nutzlast": Feld(models.JSONField),
    "schluessel": Feld(models.TextField, eindeutig=True),
    "folge": Feld(models.IntegerField),
    "zustand": Feld(
        models.CharField, auswahl=("offen", "gesendet", "gescheitert"), vorgabe="offen"
    ),
    "versuche": Feld(models.IntegerField, vorgabe=0),
    "naechster_versuch_am": Feld(models.DateTimeField),
    "letzter_fehler": Feld(models.TextField, blank=True, vorgabe=""),
    "antwort": Feld(models.JSONField, **LEER),
    "lauf": Feld(models.ForeignKey, ziel="aufgaben.Schrittlauf", **LEER),
}

ABGLEICHSTAND = {
    "projekt": Feld(models.OneToOneField, ziel="projekte.Projekt", eindeutig=True),
    "zuletzt_am": Feld(models.DateTimeField, **LEER),
    "letzter_fehler": Feld(models.TextField, blank=True, vorgabe=""),
    "fehler_in_folge": Feld(models.IntegerField, vorgabe=0),
    "gesperrt_bis": Feld(models.DateTimeField, **LEER),
}

RATENSTAND = {
    "verbindung": Feld(models.ForeignKey, ziel="projekte.Verbindung", **LEER),
    "marken": Feld(models.DecimalField),
    "zuletzt_am": Feld(models.DateTimeField),
    "ablehnungen_in_folge": Feld(models.IntegerField, vorgabe=0),
    "sperrstufe": Feld(models.IntegerField, vorgabe=0),
    "gesperrt_bis": Feld(models.DateTimeField, **LEER),
    "letzte_ablehnung_am": Feld(models.DateTimeField, **LEER),
}

EREIGNISSE = (
    "stoerung",
    "handarbeit_offen",
    "annahme_offen",
    "freigabe_offen",
    "entscheidung_offen",
    "lauf_fehlgeschlagen",
    "merge_offen",
    "deploy_bereit",
    "live_bereit",
    "abgeschlossen",
)
BENACHRICHTIGUNG = {
    "nutzer": Feld(models.ForeignKey, ziel=NUTZER),
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt", **LEER),
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe", **LEER),
    "ereignis": Feld(models.CharField, auswahl=EREIGNISSE),
    "schritt": Feld(models.TextField, blank=True, vorgabe=""),
    "text": Feld(models.TextField),
    "erledigt_am": Feld(models.DateTimeField, **LEER),
    "gesendet": Feld(models.JSONField, blank=True, vorgabe={}),
}

DEFINITIONSVORSCHLAG = {
    "aufgabe": Feld(models.ForeignKey, ziel="aufgaben.Aufgabe"),
    "schritt": Feld(models.TextField),
    "begruendung": Feld(models.TextField),
    "aenderung": Feld(models.TextField),
    "status": Feld(models.CharField, auswahl=("offen", "uebernommen", "verworfen")),
    "entschieden_von": Feld(models.ForeignKey, ziel=NUTZER, **LEER),
}

HERZSCHLAG = {"zuletzt_am": Feld(models.DateTimeField)}


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Outbox"))
def test_outbox(zeile: Zeile) -> None:
    pruefe_zeile(Outbox, zeile, OUTBOX)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Abgleichstand"))
def test_abgleichstand(zeile: Zeile) -> None:
    pruefe_zeile(Abgleichstand, zeile, ABGLEICHSTAND)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Ratenstand"))
def test_ratenstand(zeile: Zeile) -> None:
    pruefe_zeile(Ratenstand, zeile, RATENSTAND)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Benachrichtigung"))
def test_benachrichtigung(zeile: Zeile) -> None:
    pruefe_zeile(Benachrichtigung, zeile, BENACHRICHTIGUNG)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Definitionsvorschlag"))
def test_definitionsvorschlag(zeile: Zeile) -> None:
    pruefe_zeile(Definitionsvorschlag, zeile, DEFINITIONSVORSCHLAG)


# Felder, die nicht in der Tabelle 02 stehen, je mit der Annahme, die sie trägt. Jedes wird
# einzeln geprüft; `test_keine_felder_ausser_02` verlangt genau diese zusätzlich.
ABGLEICHSTAND_AUSSER_02 = frozenset({"offene_ereignisse"})


def test_abgleichstand_offene_ereignisse() -> None:
    """A451 (W4d): noch nicht zugestellte Ereignisse an den Kern."""
    pruefe(Abgleichstand, "offene_ereignisse", Feld(models.JSONField, blank=True, vorgabe=[]))


def test_herzschlag_felder() -> None:
    """02 §5 Herzschlag hat keine Tabelle: eine Zeile mit `zuletzt_am`."""
    for name, soll in HERZSCHLAG.items():
        pruefe(Herzschlag, name, soll)


@pytest.mark.parametrize(
    ("modell", "erwartet"),
    [
        (Outbox, OUTBOX),
        (Abgleichstand, ABGLEICHSTAND),
        (Ratenstand, RATENSTAND),
        (Benachrichtigung, BENACHRICHTIGUNG),
        (Herzschlag, HERZSCHLAG),
        (Definitionsvorschlag, DEFINITIONSVORSCHLAG),
    ],
)
def test_keine_felder_ausser_02(modell: type[models.Model], erwartet: dict[str, Feld]) -> None:
    ausser_02 = ABGLEICHSTAND_AUSSER_02 if modell is Abgleichstand else frozenset()
    assert ueberzaehlige_felder(modell, erwartet) == ausser_02


def _outbox(**werte: Any) -> Outbox:
    daten: dict[str, Any] = {
        "aktion": "kommentar_anlegen",
        "nutzlast": {},
        "folge": 1,
        "naechster_versuch_am": JETZT,
    }
    daten.update(werte)
    if "projekt" not in daten:
        quelle = daten.get("aufgabe") or daten.get("epic")
        daten["projekt"] = quelle.projekt if quelle else fabrik.projekt()
    # Eigener Schlüssel je Aufruf, damit eine Ablehnung nur an der geprüften Regel liegen kann.
    daten.setdefault("schluessel", f"s-{next(_SCHLUESSEL)}")
    return Outbox.objects.create(**daten)


def _abgelehnt(regel: str, **werte: Any) -> None:
    """Die Datenbank lehnt ab, und zwar wegen genau dieser Regel (Name in der Fehlermeldung)."""
    with pytest.raises(IntegrityError, match=regel), transaction.atomic():
        _outbox(**werte)


@pytest.mark.django_db
def test_outbox_schluessel_idempotent() -> None:
    """Fundliste B1 Punkt 4: derselbe Schlüssel ergibt keine zweite Zeile."""
    a = fabrik.aufgabe()
    _outbox(aufgabe=a, schluessel="k1", folge=1)
    _abgelehnt("schluessel", aufgabe=a, schluessel="k1", folge=2)
    assert Outbox.objects.filter(schluessel="k1").count() == 1


@pytest.mark.django_db
def test_outbox_genau_eines_von_aufgabe_und_epic() -> None:
    a = fabrik.aufgabe()
    e = fabrik.epic(projekt=a.projekt)
    _outbox(aufgabe=a)
    _outbox(epic=e)
    _abgelehnt("outbox_aufgabe_oder_epic", projekt=a.projekt)
    _abgelehnt("outbox_aufgabe_oder_epic", aufgabe=a, epic=e, folge=2)


@pytest.mark.django_db
def test_outbox_folge_fortlaufend_je_aufgabe_und_epic() -> None:
    a = fabrik.aufgabe()
    e = fabrik.epic(projekt=a.projekt)
    _outbox(aufgabe=a, folge=1)
    _outbox(epic=e, folge=1)
    _outbox(aufgabe=fabrik.aufgabe(projekt=a.projekt), folge=1)
    _abgelehnt("outbox_folge_je_aufgabe", aufgabe=a, folge=1)
    _abgelehnt("outbox_folge_je_epic", epic=e, folge=1)


@pytest.mark.django_db
def test_outbox_auswahl_und_nie_geloescht() -> None:
    a = fabrik.aufgabe()
    _abgelehnt("outbox_aktion_auswahl", aufgabe=a, aktion="repo_loeschen")
    _abgelehnt("outbox_zustand_auswahl", aufgabe=a, zustand="vergessen", folge=2)
    zeile = _outbox(aufgabe=a, folge=3)
    with pytest.raises(LoeschenVerboten):
        zeile.delete()
    with pytest.raises(LoeschenVerboten):
        Outbox.objects.filter(pk=zeile.pk).delete()


@pytest.mark.django_db
def test_abgleichstand_eindeutig_je_projekt() -> None:
    p = fabrik.projekt()
    Abgleichstand.objects.create(projekt=p)
    with pytest.raises(IntegrityError), transaction.atomic():
        Abgleichstand.objects.create(projekt=p)


@pytest.mark.django_db
def test_ratenstand_zeile_der_anmeldung() -> None:
    """02 §4: genau eine Zeile ohne Verbindung, angelegt von einer Migration."""
    anmeldung = Ratenstand.objects.get(verbindung=None)
    assert anmeldung.marken == Decimal("5")
    with pytest.raises(IntegrityError), transaction.atomic():
        Ratenstand.objects.create(verbindung=None, marken=1, zuletzt_am=JETZT)
    v = fabrik.verbindung("forgejo")
    Ratenstand.objects.create(verbindung=v, marken=1, zuletzt_am=JETZT)
    with pytest.raises(IntegrityError), transaction.atomic():
        Ratenstand.objects.create(verbindung=v, marken=1, zuletzt_am=JETZT)


@pytest.mark.django_db
def test_benachrichtigung_eindeutig_solange_offen() -> None:
    """02 §5: eindeutig (nutzer, aufgabe, schritt, ereignis) mit `erledigt_am` leer."""
    a = fabrik.aufgabe()
    n = a.angelegt_von
    werte = {"nutzer": n, "aufgabe": a, "schritt": "plan-freigabe", "ereignis": "freigabe_offen"}
    erste = Benachrichtigung.objects.create(text="x", **werte)
    with pytest.raises(IntegrityError), transaction.atomic():
        Benachrichtigung.objects.create(text="y", **werte)
    erste.erledigt_am = JETZT
    erste.save()
    Benachrichtigung.objects.create(text="z", **werte)
    # Zwei offene Störungen ohne Aufgabe sind erlaubt (A408).
    Benachrichtigung.objects.create(nutzer=n, ereignis="stoerung", text="a")
    Benachrichtigung.objects.create(nutzer=n, ereignis="stoerung", text="b")
    with pytest.raises(IntegrityError), transaction.atomic():
        Benachrichtigung.objects.create(nutzer=n, ereignis="laerm", text="c")


@pytest.mark.django_db
def test_herzschlag_nur_eine_zeile() -> None:
    Herzschlag.objects.update_or_create(pk=1, defaults={"zuletzt_am": JETZT})
    Herzschlag.objects.update_or_create(pk=1, defaults={"zuletzt_am": JETZT})
    assert Herzschlag.objects.count() == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        Herzschlag.objects.create(pk=2, zuletzt_am=JETZT)


@pytest.mark.django_db
def test_definitionsvorschlag_status_aus_auswahl() -> None:
    a = fabrik.aufgabe()
    werte = {"aufgabe": a, "schritt": "triage", "begruendung": "b", "aenderung": "d"}
    Definitionsvorschlag.objects.create(status="offen", **werte)
    with pytest.raises(IntegrityError), transaction.atomic():
        Definitionsvorschlag.objects.create(status="vielleicht", **werte)
