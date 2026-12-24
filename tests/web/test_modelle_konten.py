"""02 §1 Konten: Nutzer und Kanaleinstellung, ein Fall je Zeile der Tabelle."""

import pytest
from django.db import IntegrityError, models
from django.db.models import ProtectedError

from schwabencode_web.konten.models import Kanaleinstellung, Nutzer
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.spec_tabelle import Zeile, faelle
from tests.hilfen.web_felder import SPEC_02, Feld, pruefe_zeile, ueberzaehlige_felder

pytestmark = pytest.mark.db

KANAELE = ("email", "telegram", "webhook")

NUTZER = {
    "username": Feld(models.CharField, eindeutig=True, weitere={"max_length": 150}),
    "forgejo_id": Feld(models.BigIntegerField, eindeutig=True),
    "anzeigename": Feld(models.TextField),
    "email": Feld(models.EmailField, blank=True),
    "ist_instanz_admin": Feld(models.BooleanField, vorgabe=False),
    "oauth_token": Feld(models.BinaryField),
    "oauth_token_ablauf": Feld(models.DateTimeField, null=True, blank=True),
}
# Felder aus AbstractUser, die 02 nicht nennt; sie bleiben, damit Djangos Rechte und Admin arbeiten.
NUTZER_GEERBT = frozenset(
    {
        "password",
        "last_login",
        "is_superuser",
        "groups",
        "user_permissions",
        "first_name",
        "last_name",
        "is_staff",
        "is_active",
        "date_joined",
    }
)

KANALEINSTELLUNG = {
    "nutzer": Feld(models.ForeignKey, ziel="konten.Nutzer"),
    "kanal": Feld(models.CharField, auswahl=KANAELE),
    "ziel": Feld(models.BinaryField),
    "aktiv": Feld(models.BooleanField, vorgabe=True),
}


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Nutzer"))
def test_nutzer(zeile: Zeile) -> None:
    pruefe_zeile(Nutzer, zeile, NUTZER)


@pytest.mark.parametrize("zeile", faelle(SPEC_02, "### Kanaleinstellung"))
def test_kanaleinstellung(zeile: Zeile) -> None:
    pruefe_zeile(Kanaleinstellung, zeile, KANALEINSTELLUNG)


def test_keine_felder_ausser_02() -> None:
    assert ueberzaehlige_felder(Nutzer, NUTZER, NUTZER_GEERBT) == set()
    assert ueberzaehlige_felder(Kanaleinstellung, KANALEINSTELLUNG) == set()


@pytest.mark.django_db
def test_nutzer_ohne_passwort() -> None:
    """02 §1: Passwörter gibt es nicht, `set_unusable_password()` bei der Anlage."""
    n = Nutzer.objects.create_user(username="anna", forgejo_id=1, anzeigename="Anna")
    assert not n.has_usable_password()
    n.refresh_from_db()
    assert not n.has_usable_password()


@pytest.mark.django_db
def test_nutzer_eindeutig() -> None:
    fabrik.nutzer("anna", forgejo_id=7)
    with pytest.raises(IntegrityError):
        fabrik.nutzer("anna2", forgejo_id=7)


@pytest.mark.django_db
def test_nutzer_wird_nicht_geloescht_solange_verwiesen() -> None:
    """02 §6: FS auf Nutzer stehen auf PROTECT."""
    n = fabrik.nutzer("anna")
    Kanaleinstellung.objects.create(nutzer=n, kanal="email", ziel=b"x")
    with pytest.raises(ProtectedError):
        n.delete()


@pytest.mark.django_db
def test_kanal_eindeutig_je_nutzer() -> None:
    n = fabrik.nutzer("anna")
    Kanaleinstellung.objects.create(nutzer=n, kanal="email", ziel=b"x")
    with pytest.raises(IntegrityError):
        Kanaleinstellung.objects.create(nutzer=n, kanal="email", ziel=b"y")


@pytest.mark.django_db
def test_kanal_nur_aus_auswahl() -> None:
    n = fabrik.nutzer("anna")
    with pytest.raises(IntegrityError):
        Kanaleinstellung.objects.create(nutzer=n, kanal="fax", ziel=b"x")
