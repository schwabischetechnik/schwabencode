"""Jede Dienstfunktion von W3a prüft das Recht selbst, auch ohne Ansicht (09 §3, §9).

Je Dienstfunktion: Ablehnung für jede Rolle unterhalb der nötigen, ohne dass sich die Datenbank
ändert; Annahme für die nötige Rolle. Dazu die Regeln der Funktionen (A475–A479).
"""

from collections.abc import Callable
from typing import Any
from unittest import mock

import pytest
from django.core.exceptions import ValidationError
from django.forms.models import model_to_dict

from schwabencode_web.konten import dienste as konten_dienste
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte import dienste
from schwabencode_web.projekte.models import Modellprofil, Projekt, Rolle, Umgebung
from schwabencode_web.rechte import KeinRecht
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import Besetzung, besetzung

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None) -> Besetzung:
    return besetzung()


def _bild() -> dict[str, list[dict[str, Any]]]:
    """Alle Zeilen der Tabellen, die W3a schreibt."""
    tabellen: list[type[Any]] = [Projekt, Umgebung, Rolle, Modellprofil, Nutzer]
    return {t.__name__: [model_to_dict(z) for z in t.objects.order_by("pk")] for t in tabellen}


def _stammdaten(p: Projekt, **werte: Any) -> dict[str, Any]:
    daten = {f: getattr(p, f) for f in dienste.STAMMDATEN}
    return daten | werte


def _arbeitsort(p: Projekt, **werte: Any) -> dict[str, Any]:
    return {f: getattr(p, f) for f in dienste.ARBEITSORT} | werte


def _umgebung(**werte: Any) -> dict[str, Any]:
    return {
        "ssh": fabrik.verbindung("ssh"),
        "arbeitsverzeichnis": "/srv/app",
        "erlaubte_befehle": [],
    } | werte


def _profil(**werte: Any) -> dict[str, Any]:
    return {
        "verbindung": None,
        "modell": "kleines-modell",
        "kontextfenster": 32000,
        "eingabe_budget": 16000,
        "ausgabe_budget": 4000,
        "zeichen_je_token": 3,
    } | werte


def _anlegen() -> dict[str, Any]:
    return {
        "name": "Neues Projekt",
        "kurz": "neu",
        "forgejo": fabrik.verbindung("forgejo"),
        "repo_besitzer": "werkstatt",
        "repo_name": "neu",
        "hauptzweig": "main",
        "arbeitsort": "sandbox",
        "sandbox": fabrik.verbindung("ssh"),
        "sandbox_laufzeit": "podman",
    }


# Je Dienstfunktion: Name, Aufruf (nutzer, besetzung) und wer ablehnen muss.
PROJEKT_ADMIN_NOETIG = ("fremder", "inaktiv", "leser", "entwickler", "leitung")
INSTANZ_ADMIN_NOETIG = (*PROJEKT_ADMIN_NOETIG, "admin")

DIENSTE: list[tuple[str, Callable[[Nutzer, Besetzung], object], tuple[str, ...]]] = [
    (
        "projekt_anlegen",
        lambda n, b: dienste.projekt_anlegen(n, _anlegen()),
        INSTANZ_ADMIN_NOETIG,
    ),
    (
        "stammdaten_aendern",
        lambda n, b: dienste.stammdaten_aendern(n, b.projekt, _stammdaten(b.projekt, name="X")),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "arbeitsort_aendern",
        lambda n, b: dienste.arbeitsort_aendern(
            n, b.projekt, _arbeitsort(b.projekt, sandbox_laufzeit="docker")
        ),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "umgebung_speichern",
        lambda n, b: dienste.umgebung_speichern(n, b.projekt, "int", _umgebung()),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "rolle_vergeben",
        lambda n, b: dienste.rolle_vergeben(n, b.projekt, b.fremder, "leser"),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "rolle_entziehen",
        lambda n, b: dienste.rolle_entziehen(n, b.projekt, b.nutzer("leser")),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "projektprofil_speichern",
        lambda n, b: dienste.projektprofil_speichern(
            n, b.projekt, "chat", _profil(modell="neues-modell")
        ),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "projektprofil_entfernen",
        lambda n, b: dienste.projektprofil_entfernen(n, b.projekt, "chat"),
        PROJEKT_ADMIN_NOETIG,
    ),
    (
        "instanzprofil_aendern",
        lambda n, b: dienste.instanzprofil_aendern(n, "klein", _profil(modell="anderes")),
        INSTANZ_ADMIN_NOETIG,
    ),
    (
        "nutzer_aktiv_setzen",
        lambda n, b: konten_dienste.nutzer_aktiv_setzen(n, b.fremder, False),
        INSTANZ_ADMIN_NOETIG,
    ),
    (
        "instanz_admin_setzen",
        lambda n, b: konten_dienste.instanz_admin_setzen(n, b.fremder, True),
        INSTANZ_ADMIN_NOETIG,
    ),
]
ABLEHNUNGEN = [(name, aufruf, wer) for name, aufruf, alle in DIENSTE for wer in alle]


@pytest.mark.parametrize(
    ("name", "aufruf", "wer"), ABLEHNUNGEN, ids=[f"{n}-{w}" for n, _, w in ABLEHNUNGEN]
)
def test_dienst_lehnt_ohne_recht_ab(
    b: Besetzung, name: str, aufruf: Callable[[Nutzer, Besetzung], object], wer: str
) -> None:
    # Ein Projektprofil zum Entfernen gibt es schon, damit die Ablehnung etwas zu schützen hat.
    dienste.projektprofil_speichern(b.instanz_admin, b.projekt, "chat", _profil())
    vorher = _bild()
    with pytest.raises(KeinRecht):
        aufruf(b.nutzer(wer), b)
    assert _bild() == vorher


@pytest.mark.parametrize(("name", "aufruf", "_"), DIENSTE, ids=[n for n, _, _ in DIENSTE])
def test_dienst_mit_recht(
    b: Besetzung, name: str, aufruf: Callable[[Nutzer, Besetzung], object], _: object
) -> None:
    dienste.projektprofil_speichern(b.instanz_admin, b.projekt, "chat", _profil())
    vorher = _bild()
    aufruf(b.instanz_admin, b)
    assert _bild() != vorher


# Dienste, die ein Projekt-Admin aufrufen darf. Die Dienste nur für Instanz-Admins (projekt_anlegen,
# instanzprofil_aendern, nutzer_aktiv_setzen, instanz_admin_setzen) belegen oben die Ablehnung des
# Projekt-Admins und das Gelingen als Instanz-Admin; hier entsteht für sie kein Fall.
PROJEKT_DIENSTE = [d for d in DIENSTE if "admin" not in d[2]]


@pytest.mark.parametrize(
    ("name", "aufruf"), [(n, a) for n, a, _ in PROJEKT_DIENSTE], ids=[d[0] for d in PROJEKT_DIENSTE]
)
def test_projekt_admin_darf_einrichten(
    b: Besetzung, name: str, aufruf: Callable[[Nutzer, Besetzung], object]
) -> None:
    dienste.projektprofil_speichern(b.instanz_admin, b.projekt, "chat", _profil())
    aufruf(b.nutzer("admin"), b)


# --- Regeln der Dienstfunktionen -------------------------------------------------------------


def test_anlegen_prueft_die_regeln_aus_02(b: Besetzung) -> None:
    # Muster von `kurz` und Sandbox-Pflicht sind CheckConstraints (A407): Fehler ohne Feld.
    for falsch in ({"kurz": "Gross"}, {"sandbox": None}):
        with pytest.raises(ValidationError):
            dienste.projekt_anlegen(b.instanz_admin, _anlegen() | falsch)
    assert not Projekt.objects.filter(name="Neues Projekt").exists()


def test_anlegen_mit_falscher_verbindungsart(b: Besetzung) -> None:
    daten = _anlegen() | {"forgejo": fabrik.verbindung("ssh")}
    with pytest.raises(ValidationError) as fehler:
        dienste.projekt_anlegen(b.instanz_admin, daten)
    assert "forgejo" in fehler.value.message_dict


def test_aenderung_der_einrichtungsangaben_setzt_eingerichtet_zurueck(b: Besetzung) -> None:
    Projekt.objects.filter(pk=b.projekt.pk).update(eingerichtet_am="2026-12-01T10:00:00Z")
    b.projekt.refresh_from_db()
    p = dienste.stammdaten_aendern(b.instanz_admin, b.projekt, _stammdaten(b.projekt, name="Y"))
    assert p.eingerichtet_am is not None
    p = dienste.stammdaten_aendern(b.instanz_admin, p, _stammdaten(p, hauptzweig="entwicklung"))
    assert p.eingerichtet_am is None


def test_arbeitsort_aendern_setzt_eingerichtet_zurueck(b: Besetzung) -> None:
    Projekt.objects.filter(pk=b.projekt.pk).update(eingerichtet_am="2026-12-01T10:00:00Z")
    b.projekt.refresh_from_db()
    p = dienste.arbeitsort_aendern(
        b.instanz_admin, b.projekt, _arbeitsort(b.projekt, sandbox_laufzeit="docker")
    )
    assert p.eingerichtet_am is None


def test_kurz_ist_keine_stammdate() -> None:
    assert "kurz" not in dienste.STAMMDATEN and "kurz" not in dienste.ARBEITSORT


def test_umgebung_anlegen_und_aendern(b: Besetzung) -> None:
    u = dienste.umgebung_speichern(b.instanz_admin, b.projekt, "dev", _umgebung())
    u2 = dienste.umgebung_speichern(
        b.instanz_admin, b.projekt, "dev", _umgebung(erlaubte_befehle=["test", "lint", "bau"])
    )
    assert u.pk == u2.pk and u2.erlaubte_befehle == ["test", "lint", "bau"]


@pytest.mark.parametrize(
    "werte",
    [{"arbeitsverzeichnis": "relativ"}, {"erlaubte_befehle": ["bau"]}, {"ssh": None}],
)
def test_umgebung_regeln_aus_02(b: Besetzung, werte: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        dienste.umgebung_speichern(b.instanz_admin, b.projekt, "dev", _umgebung(**werte))
    assert not Umgebung.objects.filter(projekt=b.projekt).exists()


def test_umgebung_unbekannte_art(b: Besetzung) -> None:
    with pytest.raises(ValidationError):
        dienste.umgebung_speichern(b.instanz_admin, b.projekt, "test", _umgebung())


def test_rolle_vergeben_aendern_entziehen(b: Besetzung) -> None:
    dienste.rolle_vergeben(b.instanz_admin, b.projekt, b.fremder, "leser")
    dienste.rolle_vergeben(b.instanz_admin, b.projekt, b.fremder, "leitung")
    assert Rolle.objects.get(projekt=b.projekt, nutzer=b.fremder).rolle == "leitung"
    dienste.rolle_entziehen(b.instanz_admin, b.projekt, b.fremder)
    assert not Rolle.objects.filter(projekt=b.projekt, nutzer=b.fremder).exists()
    with pytest.raises(ValidationError):
        dienste.rolle_vergeben(b.instanz_admin, b.projekt, b.fremder, "chef")


def test_projektprofil_und_rueckfall_auf_die_instanz(b: Besetzung) -> None:
    p = dienste.projektprofil_speichern(b.instanz_admin, b.projekt, "pruefer", _profil())
    assert p.projekt == b.projekt
    dienste.projektprofil_entfernen(b.instanz_admin, b.projekt, "pruefer")
    assert not Modellprofil.objects.filter(projekt=b.projekt, name="pruefer").exists()
    assert Modellprofil.objects.filter(projekt=None, name="pruefer").exists()


@pytest.mark.parametrize(
    "werte",
    [
        {"zeichen_je_token": 0},
        {"kontextfenster": 0},
        {"eingabe_budget": -5},
        {"ausgabe_budget": 0},
    ],
)
def test_profil_untergrenzen(b: Besetzung, werte: dict[str, Any]) -> None:
    """A483: Der Kern teilt durch `zeichen_je_token` und rechnet mit den Budgets."""
    with pytest.raises(ValidationError) as fehler:
        dienste.instanzprofil_aendern(b.instanz_admin, "klein", _profil(**werte))
    assert set(fehler.value.message_dict) == set(werte)
    assert Modellprofil.objects.get(projekt=None, name="klein").modell == ""


def test_gleichzeitige_anlage_wird_formularfehler(b: Besetzung) -> None:
    """Zwei Anfragen legen dieselbe Rolle an: die zweite scheitert an der Eindeutigkeit der
    Datenbank. Das ergibt `ValidationError` statt `IntegrityError` (kein 500)."""
    doppelt = Rolle(projekt=b.projekt, nutzer=b.nutzer("leser"), rolle="admin")
    with mock.patch.object(Rolle, "full_clean"), pytest.raises(ValidationError):
        dienste._speichern(doppelt)
    assert Rolle.objects.get(projekt=b.projekt, nutzer=b.nutzer("leser")).rolle == "leser"


def test_profil_mit_falscher_verbindungsart(b: Besetzung) -> None:
    with pytest.raises(ValidationError):
        dienste.instanzprofil_aendern(
            b.instanz_admin, "klein", _profil(verbindung=fabrik.verbindung("ssh"))
        )


def test_letzter_instanz_admin_bleibt(b: Besetzung) -> None:
    with pytest.raises(ValidationError):
        konten_dienste.instanz_admin_setzen(b.instanz_admin, b.instanz_admin, False)
    with pytest.raises(ValidationError):
        konten_dienste.nutzer_aktiv_setzen(b.instanz_admin, b.instanz_admin, False)
    b.instanz_admin.refresh_from_db()
    assert b.instanz_admin.is_active and b.instanz_admin.ist_instanz_admin
    zweiter = fabrik.nutzer(ist_instanz_admin=True)
    konten_dienste.instanz_admin_setzen(zweiter, b.instanz_admin, False)
    b.instanz_admin.refresh_from_db()
    assert not b.instanz_admin.ist_instanz_admin


# --- A1695: eine SSH-Verbindung einer Live-Umgebung dient nur ihr -------------------------------


def test_live_ssh_eines_projekts_ist_fuer_andere_gesperrt(b: Besetzung) -> None:
    """Der Admin eines anderen Projekts kann den Live-Zugang weder als Umgebung noch als Sandbox
    wählen; „Live nur durch Leitung“ hinge sonst an der Rolle im fremden Projekt."""
    live = fabrik.verbindung("ssh")
    dienste.umgebung_speichern(b.instanz_admin, b.projekt, "live", _umgebung(ssh=live))
    fremd = fabrik.projekt(kurz="fremd", repo_name="fremd")
    for art in ("dev", "int", "live"):
        with pytest.raises(ValidationError, match="Live-Umgebung"):
            dienste.umgebung_speichern(b.instanz_admin, fremd, art, _umgebung(ssh=live))
    with pytest.raises(ValidationError, match="Live-Umgebung"):
        dienste.arbeitsort_aendern(
            b.instanz_admin, fremd, _arbeitsort(fremd, arbeitsort="sandbox", sandbox=live)
        )
    # auch im eigenen Projekt nicht für dev oder int
    with pytest.raises(ValidationError, match="Live-Umgebung"):
        dienste.umgebung_speichern(b.instanz_admin, b.projekt, "dev", _umgebung(ssh=live))
    # die Live-Umgebung selbst bleibt änderbar
    dienste.umgebung_speichern(
        b.instanz_admin, b.projekt, "live", _umgebung(ssh=live, arbeitsverzeichnis="/srv/neu")
    )


def test_geteilte_verbindung_wird_nicht_zu_live(b: Besetzung) -> None:
    geteilt = fabrik.verbindung("ssh")
    fremd = fabrik.projekt(kurz="fremd", repo_name="fremd")
    dienste.umgebung_speichern(b.instanz_admin, fremd, "dev", _umgebung(ssh=geteilt))
    with pytest.raises(ValidationError, match="Live-Umgebung"):
        dienste.umgebung_speichern(b.instanz_admin, b.projekt, "live", _umgebung(ssh=geteilt))
    sandbox = fabrik.verbindung("ssh")
    dienste.arbeitsort_aendern(
        b.instanz_admin, fremd, _arbeitsort(fremd, arbeitsort="sandbox", sandbox=sandbox)
    )
    with pytest.raises(ValidationError, match="Live-Umgebung"):
        dienste.umgebung_speichern(b.instanz_admin, b.projekt, "live", _umgebung(ssh=sandbox))
    # Ohne Live dürfen Verbindungen weiter geteilt werden (02: Verbindungen gehören der Instanz).
    dienste.umgebung_speichern(b.instanz_admin, b.projekt, "dev", _umgebung(ssh=geteilt))
