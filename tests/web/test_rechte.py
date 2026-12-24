"""Brücke der Web-Seite zu `rollen.darf` (09 §3).

Die Rechtematrix selbst steht als Tabelle in `tests/kern/test_rollen.py` (jede Zelle ein Fall)
und wird hier nicht wiederholt. Hier wird geprüft, dass die Web-Seite die Rolle aus der Datenbank
liest und die Antwort des Kerns unverändert weitergibt.
"""

import pytest
from django.contrib.auth.models import AnonymousUser

from schwabencode_kern.rollen import Aktion, Kontext
from schwabencode_kern.rollen import darf as kern_darf
from schwabencode_kern.zustand import Rolle as KernRolle
from schwabencode_web import rechte
from schwabencode_web.rechte import KeinRecht
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import ROLLEN, Besetzung, besetzung

pytestmark = pytest.mark.db

# Je Aktion eine Umgebung, wo der Kern eine verlangt.
FAELLE = [
    (a, "live" if a in {Aktion.DEPLOY_AUSLOESEN, Aktion.FOLGEAUFGABE_ANLEGEN} else None)
    for a in Aktion
]


@pytest.fixture
def b(db: None) -> Besetzung:
    return besetzung()


@pytest.mark.parametrize("rolle", ROLLEN)
@pytest.mark.parametrize(("aktion", "umgebung"), FAELLE, ids=[a for a, _ in FAELLE])
def test_rolle_aus_der_datenbank_an_den_kern(
    b: Besetzung, rolle: str, aktion: Aktion, umgebung: str | None
) -> None:
    erwartet = kern_darf(KernRolle(rolle), aktion, Kontext(umgebung=umgebung))
    assert rechte.darf(b.nutzer(rolle), b.projekt, aktion, umgebung) is erwartet


@pytest.mark.parametrize(("aktion", "umgebung"), FAELLE, ids=[a for a, _ in FAELLE])
def test_instanz_admin_ohne_rolle_darf_alles(
    b: Besetzung, aktion: Aktion, umgebung: str | None
) -> None:
    assert rechte.darf(b.instanz_admin, b.projekt, aktion, umgebung)


@pytest.mark.parametrize("wer", ["fremder", "inaktiv"])
def test_ohne_rolle_oder_inaktiv_nichts(b: Besetzung, wer: str) -> None:
    for aktion, umgebung in FAELLE:
        assert not rechte.darf(b.nutzer(wer), b.projekt, aktion, umgebung)


def test_anonym_nichts(b: Besetzung) -> None:
    assert not rechte.darf(AnonymousUser(), b.projekt, Aktion.ANSEHEN)


def test_rolle_gilt_nur_im_eigenen_projekt(b: Besetzung) -> None:
    anderes = fabrik.projekt()
    assert not rechte.darf(b.nutzer("admin"), anderes, Aktion.ANSEHEN)
    assert rechte.rolle_von(b.nutzer("admin"), anderes) is None


def test_instanz_verwalten_nur_instanz_admin(b: Besetzung) -> None:
    assert not rechte.darf(b.nutzer("admin"), None, Aktion.INSTANZ_VERWALTEN)
    assert rechte.darf(b.instanz_admin, None, Aktion.INSTANZ_VERWALTEN)


@pytest.mark.parametrize(
    ("aktion", "umgebung", "noetig"),
    [
        (Aktion.ANSEHEN, None, "Leser"),
        (Aktion.AUFGABE_ANLEGEN, None, "Entwickler"),
        (Aktion.DEPLOY_AUSLOESEN, "int", "Entwickler"),
        (Aktion.DEPLOY_AUSLOESEN, "live", "Leitung"),
        (Aktion.PROJEKT_EINRICHTEN, None, "Admin"),
        (Aktion.INSTANZ_VERWALTEN, None, "Instanz-Admin"),
    ],
)
def test_noetige_rolle(aktion: Aktion, umgebung: str | None, noetig: str) -> None:
    assert rechte.noetige_rolle(aktion, umgebung) == noetig


def test_verlangen_wirft_mit_noetiger_rolle(b: Besetzung) -> None:
    with pytest.raises(KeinRecht, match="Nötige Rolle: Admin"):
        rechte.verlangen(b.nutzer("leitung"), b.projekt, Aktion.PROJEKT_EINRICHTEN)
    rechte.verlangen(b.nutzer("admin"), b.projekt, Aktion.PROJEKT_EINRICHTEN)
