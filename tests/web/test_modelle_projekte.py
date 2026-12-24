"""02 §2 Projekte: Verbindung, Modellprofil, Projekt, Umgebung, Rolle, ein Fall je Zeile."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, models, transaction
from django.db.models import ProtectedError

from schwabencode_web.projekte.models import Modellprofil, Projekt, Rolle, Umgebung, Verbindung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, faelle
from tests.hilfen.web_felder import SPEC_02, Feld, pruefe_zeile, ueberzaehlige_felder

pytestmark = pytest.mark.db

VERBINDUNG = {
    "name": Feld(models.TextField, eindeutig=True),
    "art": Feld(models.CharField, auswahl=("forgejo", "ssh", "llm")),
    "einstellungen": Feld(models.JSONField),
    "geheimnisse": Feld(models.BinaryField),
    "zuletzt_geprueft_am": Feld(models.DateTimeField, null=True, blank=True),
    "zuletzt_geprueft_ergebnis": Feld(models.TextField, blank=True, vorgabe=""),
}

MODELLPROFIL = {
    "name": Feld(models.CharField, auswahl=("klein", "pruefer", "schreiber", "chat")),
    "projekt": Feld(models.ForeignKey, null=True, blank=True, ziel="projekte.Projekt"),
    "verbindung": Feld(models.ForeignKey, null=True, blank=True, ziel="projekte.Verbindung"),
    "modell": Feld(models.TextField, blank=True, vorgabe=""),
    "kontextfenster": Feld(models.IntegerField, vorgabe=32000),
    "eingabe_budget": Feld(models.IntegerField, vorgabe=16000),
    "ausgabe_budget": Feld(models.IntegerField, vorgabe=4000),
    "zeichen_je_token": Feld(models.DecimalField, vorgabe=Decimal("3.0")),
}

PROJEKT = {
    "name": Feld(models.TextField, eindeutig=True),
    "kurz": Feld(models.CharField, eindeutig=True, weitere={"max_length": 30}),
    "forgejo": Feld(models.ForeignKey, ziel="projekte.Verbindung"),
    "repo_besitzer": Feld(models.TextField),
    "repo_name": Feld(models.TextField),
    "hauptzweig": Feld(models.TextField, vorgabe="main"),
    "arbeitsort": Feld(models.CharField, auswahl=("sandbox", "dev_ssh"), vorgabe="sandbox"),
    "sandbox": Feld(models.ForeignKey, null=True, blank=True, ziel="projekte.Verbindung"),
    "sandbox_laufzeit": Feld(models.CharField, auswahl=("podman", "docker"), vorgabe="podman"),
    "chat_darf_lesen": Feld(models.BooleanField, vorgabe=True),
    "integration_automatisch": Feld(models.BooleanField, vorgabe=False),
    "vier_augen": Feld(models.BooleanField, vorgabe=False),
    "aktiv": Feld(models.BooleanField, vorgabe=True),
    "eingerichtet_am": Feld(models.DateTimeField, null=True, blank=True),
}

UMGEBUNG = {
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt"),
    "art": Feld(models.CharField, auswahl=("dev", "int", "live")),
    "ssh": Feld(models.ForeignKey, ziel="projekte.Verbindung"),
    "arbeitsverzeichnis": Feld(models.TextField),
    "erlaubte_befehle": Feld(models.JSONField, blank=True, vorgabe=[]),
    "stand_commit": Feld(models.TextField, blank=True, vorgabe=""),
    "stand_am": Feld(models.DateTimeField, null=True, blank=True),
    "smoke_gescheitert": Feld(models.BooleanField, vorgabe=False),
}

ROLLE = {
    "projekt": Feld(models.ForeignKey, ziel="projekte.Projekt"),
    "nutzer": Feld(models.ForeignKey, ziel="konten.Nutzer"),
    "rolle": Feld(models.CharField, auswahl=("admin", "leitung", "entwickler", "leser")),
}


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Verbindung"))
def test_verbindung(zeile: Zeile) -> None:
    pruefe_zeile(Verbindung, zeile, VERBINDUNG)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Modellprofil"))
def test_modellprofil(zeile: Zeile) -> None:
    pruefe_zeile(Modellprofil, zeile, MODELLPROFIL)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Projekt"))
def test_projekt(zeile: Zeile) -> None:
    pruefe_zeile(Projekt, zeile, PROJEKT)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Umgebung"))
def test_umgebung(zeile: Zeile) -> None:
    pruefe_zeile(Umgebung, zeile, UMGEBUNG)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Rolle"))
def test_rolle(zeile: Zeile) -> None:
    pruefe_zeile(Rolle, zeile, ROLLE)


@pytest.mark.parametrize(
    ("modell", "erwartet"),
    [
        (Verbindung, VERBINDUNG),
        (Modellprofil, MODELLPROFIL),
        (Projekt, PROJEKT),
        (Umgebung, UMGEBUNG),
        (Rolle, ROLLE),
    ],
)
def test_keine_felder_ausser_02(modell: type[models.Model], erwartet: dict[str, Feld]) -> None:
    assert ueberzaehlige_felder(modell, erwartet) == set()


def _abgelehnt(**werte: object) -> None:
    # DataError: Wert länger als die Spalte (`kurz` hat höchstens 30 Zeichen).
    with pytest.raises((IntegrityError, DataError)), transaction.atomic():
        fabrik.projekt(**werte)


@pytest.mark.django_db
def test_verbindung_name_eindeutig_und_art_aus_auswahl() -> None:
    fabrik.verbindung("forgejo", name="a")
    with pytest.raises(IntegrityError), transaction.atomic():
        fabrik.verbindung("ssh", name="a")
    with pytest.raises(IntegrityError), transaction.atomic():
        fabrik.verbindung("ftp", name="b")


@pytest.mark.django_db
def test_instanzprofile_aus_der_ersten_migration() -> None:
    """02 Modellprofil: die vier Instanz-Profile mit leerer Verbindung."""
    profile = Modellprofil.objects.filter(projekt=None)
    assert sorted(p.name for p in profile) == ["chat", "klein", "pruefer", "schreiber"]
    assert all(p.verbindung_id is None for p in profile)


@pytest.mark.django_db
def test_modellprofil_eindeutig_je_projekt_auch_fuer_die_instanz() -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Modellprofil.objects.create(name="klein")  # Instanz-Profil gibt es schon
    p = fabrik.projekt()
    Modellprofil.objects.create(name="klein", projekt=p)
    with pytest.raises(IntegrityError), transaction.atomic():
        Modellprofil.objects.create(name="klein", projekt=p)


@pytest.mark.django_db
def test_projekt_eindeutig() -> None:
    p = fabrik.projekt(name="Eins", kurz="eins", repo_name="r")
    _abgelehnt(name="Eins", kurz="zwei", repo_name="r2")
    _abgelehnt(name="Zwei", kurz="eins", repo_name="r3")
    _abgelehnt(name="Drei", kurz="drei", repo_name="r", forgejo=p.forgejo)


@pytest.mark.django_db
@pytest.mark.parametrize("kurz", ["a", "x" * 31, "Gross", "mit_unterstrich", "ä-ö"])
def test_projekt_kurz_nur_nach_muster(kurz: str) -> None:
    _abgelehnt(kurz=kurz)


@pytest.mark.django_db
def test_projekt_kurz_gueltig() -> None:
    fabrik.projekt(kurz="ab")
    fabrik.projekt(kurz="a-1" + "x" * 27)


@pytest.mark.django_db
def test_projekt_sandbox_pflicht_bei_arbeitsort_sandbox() -> None:
    _abgelehnt(arbeitsort="sandbox", sandbox=None)
    fabrik.projekt(arbeitsort="dev_ssh", sandbox=None)


@pytest.mark.django_db
def test_projekt_verbindung_mit_falscher_art() -> None:
    """„FS Verbindung (Art forgejo)“ und „(Art ssh)“: Prüfung in `clean()` (A410).

    `clean()` direkt, denn `full_clean()` fängt die Art schon über `limit_choices_to` ab und
    ließe ein wirkungsloses `clean()` unbemerkt.
    """
    p = fabrik.projekt()
    p.clean()
    p.forgejo = fabrik.verbindung("ssh")
    with pytest.raises(ValidationError, match="forgejo"):
        p.clean()
    p = fabrik.projekt()
    p.sandbox = fabrik.verbindung("llm")
    with pytest.raises(ValidationError, match="sandbox"):
        p.clean()


@pytest.mark.django_db
def test_modellprofil_verbindung_mit_falscher_art() -> None:
    profil = Modellprofil(name="klein", projekt=fabrik.projekt())
    profil.clean()
    profil.verbindung = fabrik.verbindung("llm")
    profil.clean()
    profil.verbindung = fabrik.verbindung("ssh")
    with pytest.raises(ValidationError, match="verbindung"):
        profil.clean()


@pytest.mark.django_db
def test_umgebung_regeln() -> None:
    p = fabrik.projekt()
    ssh = p.sandbox
    Umgebung.objects.create(projekt=p, art="dev", ssh=ssh, arbeitsverzeichnis="/srv/a")
    with pytest.raises(IntegrityError), transaction.atomic():
        Umgebung.objects.create(projekt=p, art="dev", ssh=ssh, arbeitsverzeichnis="/srv/b")
    with pytest.raises(IntegrityError), transaction.atomic():
        Umgebung.objects.create(projekt=p, art="int", ssh=ssh, arbeitsverzeichnis="relativ")
    with pytest.raises(IntegrityError), transaction.atomic():
        Umgebung.objects.create(projekt=p, art="dev2", ssh=ssh, arbeitsverzeichnis="/a")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("befehle", "gueltig"),
    [
        ([], True),
        (["test", "lint"], True),
        (["test", "lint", "bauen"], True),
        (["test"], False),
        (["bauen"], False),
    ],
)
def test_umgebung_erlaubte_befehle_bei_dev(befehle: list[str], gueltig: bool) -> None:
    p = fabrik.projekt()
    werte = {"projekt": p, "art": "dev", "ssh": p.sandbox, "arbeitsverzeichnis": "/a"}
    if gueltig:
        Umgebung.objects.create(erlaubte_befehle=befehle, **werte)
    else:
        with pytest.raises(IntegrityError), transaction.atomic():
            Umgebung.objects.create(erlaubte_befehle=befehle, **werte)


@pytest.mark.django_db
def test_umgebung_ssh_mit_falscher_art() -> None:
    p = fabrik.projekt()
    Umgebung(projekt=p, art="dev", ssh=p.sandbox, arbeitsverzeichnis="/a").clean()
    u = Umgebung(projekt=p, art="dev", ssh=p.forgejo, arbeitsverzeichnis="/a")
    with pytest.raises(ValidationError, match="ssh"):
        u.clean()


@pytest.mark.django_db
def test_rolle_eindeutig_je_projekt_und_nutzer() -> None:
    p = fabrik.projekt()
    n = fabrik.nutzer("anna")
    Rolle.objects.create(projekt=p, nutzer=n, rolle="leser")
    with pytest.raises(IntegrityError), transaction.atomic():
        Rolle.objects.create(projekt=p, nutzer=n, rolle="admin")
    with pytest.raises(IntegrityError), transaction.atomic():
        Rolle.objects.create(projekt=fabrik.projekt(), nutzer=n, rolle="chef")


@pytest.mark.django_db
def test_loeschen_geschuetzt() -> None:
    """02 §6 und A400: alle FS auf PROTECT."""
    p = fabrik.projekt()
    n = fabrik.nutzer("anna")
    Rolle.objects.create(projekt=p, nutzer=n, rolle="leser")
    with pytest.raises(ProtectedError):
        n.delete()
    with pytest.raises(ProtectedError):
        p.delete()
    with pytest.raises(ProtectedError):
        p.forgejo.delete()
