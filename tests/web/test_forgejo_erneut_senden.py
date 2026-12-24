"""„erneut senden“ einer gescheiterten Outbox-Zeile (04 Z.136, 09 Z.55, A674 Fall b, A647).

Nur Leitung und Admin (P+). Der Dienst prüft das Recht selbst (09 §3). Die Zeile wird `offen`,
`versuche` 0 und sofort fällig. Nach dem Commit wird `outbox_senden` eingereiht. Eine gescheiterte
`issue_anlegen` gibt danach den Weg frei, und die wartenden Zeilen der Aufgabe folgen.
"""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.forgejo import dienste, handlungen
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.projekte.models import Rolle
from schwabencode_web.rechte import KeinRecht
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_forgejo import Aufbau, aufbau_mit_aufzeichnung, forgejo_verbindung
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import bereit, text

pytestmark = pytest.mark.db

ISSUE = {"titel": "Login reparieren", "text": "## Ausgangslage\nText", "etiketten": ["kette/haupt"]}
DUERFEN = ("leitung", "admin", "instanz_admin")
NICHT = ("leser", "entwickler", "fremder", "inaktiv")


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch, forgejo=forgejo_verbindung())


def _gescheitert(projekt: Any, aktion: str = "issue_anlegen") -> Outbox:
    uhr = FestUhr()
    aufgabe = fabrik.aufgabe(projekt=projekt)
    zeile = dienste.outbox_anlegen(
        projekt=projekt, aufgabe=aufgabe, aktion=aktion, nutzlast=ISSUE, jetzt=uhr.jetzt()
    )
    assert zeile is not None
    Outbox.objects.filter(pk=zeile.pk).update(
        zustand="gescheitert", versuche=4, letzter_fehler="Endgueltig: 422"
    )
    zeile.refresh_from_db()
    return zeile


def _bild(zeile: Outbox) -> tuple[Any, ...]:
    zeile.refresh_from_db()
    return (zeile.zustand, zeile.versuche, zeile.naechster_versuch_am, zeile.letzter_fehler)


# --- Dienst ------------------------------------------------------------------------------------


@pytest.mark.parametrize("wer", DUERFEN)
def test_dienst_setzt_die_zeile_offen_und_sofort_faellig(
    b: Besetzung, wer: str, django_capture_on_commit_callbacks: Any
) -> None:
    zeile = _gescheitert(b.projekt)
    uhr = FestUhr()
    uhr.zeit += timedelta(hours=1)
    with django_capture_on_commit_callbacks(execute=True) as rueckrufe:
        handlungen.erneut_senden(b.nutzer(wer), zeile.pk, uhr)
    assert _bild(zeile) == ("offen", 0, uhr.jetzt(), "")
    assert len(rueckrufe) == 1
    assert ProcrastinateJob.objects.filter(task_name="forgejo.outbox_senden").count() == 1


@pytest.mark.parametrize("wer", NICHT)
def test_dienst_lehnt_ohne_recht_ab(b: Besetzung, wer: str) -> None:
    zeile = _gescheitert(b.projekt)
    vorher = _bild(zeile)
    with pytest.raises(KeinRecht):
        handlungen.erneut_senden(b.nutzer(wer), zeile.pk, FestUhr())
    assert _bild(zeile) == vorher


def test_pausierte_aufgabe_bleibt_pausiert(b: Besetzung) -> None:
    """A647: erneut senden setzt nur die Zeile zurück, die Aufgabe nicht fort."""
    zeile = _gescheitert(b.projekt)
    Aufgabe.objects.filter(pk=zeile.aufgabe_id).update(
        zustand="pausiert", pause_grund="issue_anlegen_gescheitert"
    )
    handlungen.erneut_senden(b.nutzer("leitung"), zeile.pk, FestUhr())
    aufgabe = Aufgabe.objects.get(pk=zeile.aufgabe_id)
    assert (aufgabe.zustand, aufgabe.pause_grund) == ("pausiert", "issue_anlegen_gescheitert")


@pytest.mark.parametrize(
    ("alt", "jung", "ueberholt"),
    [
        ("etiketten_setzen", "etiketten_setzen", True),
        ("issue_schliessen", "issue_oeffnen", True),
        ("issue_aendern", "issue_aendern", True),
        ("etiketten_setzen", "issue_aendern", False),
        ("kommentar_anlegen", "kommentar_anlegen", False),
    ],
)
def test_ueberholte_standzeile_wird_nicht_erneut_gesendet(
    b: Besetzung, alt: str, jung: str, ueberholt: bool
) -> None:
    zeile = _gescheitert(b.projekt, alt)
    uhr = FestUhr()
    dienste.outbox_anlegen(
        projekt=b.projekt,
        aufgabe=zeile.aufgabe,
        aktion=jung,
        nutzlast={"etiketten": ["kette/haupt"], "text": "neu"},
        jetzt=uhr.jetzt(),
    )
    if ueberholt:
        vorher = _bild(zeile)
        with pytest.raises(handlungen.Ueberholt):
            handlungen.erneut_senden(b.nutzer("leitung"), zeile.pk, uhr)
        assert _bild(zeile) == vorher
        antwort = angemeldet(b.nutzer("leitung")).post(_adresse(b, zeile))
        assert antwort.status_code == 409
    else:
        handlungen.erneut_senden(b.nutzer("leitung"), zeile.pk, uhr)
        assert _bild(zeile)[0] == "offen"


@pytest.mark.parametrize("zustand", ["offen", "gesendet"])
def test_nur_gescheiterte_zeilen(b: Besetzung, zustand: str) -> None:
    zeile = _gescheitert(b.projekt)
    Outbox.objects.filter(pk=zeile.pk).update(zustand=zustand)
    vorher = _bild(zeile)
    with pytest.raises(handlungen.NichtGescheitert):
        handlungen.erneut_senden(b.nutzer("leitung"), zeile.pk, FestUhr())
    assert _bild(zeile) == vorher


# --- A674 Fall b: gescheitertes issue_anlegen, danach fließt alles nach -------------------------


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


def test_gescheitertes_issue_anlegen_wird_offen_und_die_aufgabe_fliesst_nach(
    aufbau: Aufbau,
) -> None:
    aufgabe = aufbau.aufgabe()
    anlegen = aufbau.zeile(aufgabe, "issue_anlegen", ISSUE)
    kommentare = [aufbau.zeile(aufgabe, "kommentar_anlegen", {"text": f"k{i}"}) for i in (1, 2)]
    abweisen = aufbau.schein.regeln
    abweisen.insert(0, lambda r: httpx.Response(422) if r.method == "POST" else None)
    aufbau.senden()
    anlegen.refresh_from_db()
    assert anlegen.zustand == "gescheitert"
    wartend = Outbox.objects.get(pk=kommentare[0].pk)
    assert wartend.letzter_fehler == "Wartet auf das Issue: issue_anlegen ist gescheitert"
    abweisen.pop(0)
    leitung = fabrik.nutzer()
    Rolle.objects.create(projekt=aufbau.projekt, nutzer=leitung, rolle="leitung")
    handlungen.erneut_senden(leitung, anlegen.pk, aufbau.uhr)
    aufbau.senden()
    zustaende = Outbox.objects.filter(aufgabe=aufgabe).order_by("folge")
    assert [z.zustand for z in zustaende] == ["gesendet", "gesendet", "gesendet"]


# --- Ansicht und Seite -------------------------------------------------------------------------


def _adresse(b: Besetzung, zeile: Outbox) -> str:
    return f"/p/{b.projekt.kurz}/outbox/{zeile.pk}/erneut-senden/"


@pytest.mark.parametrize(
    ("wer", "status"),
    [("leitung", 302), ("admin", 302), ("entwickler", 403), ("leser", 403), ("fremder", 404)],
)
def test_ansicht_rechte(b: Besetzung, wer: str, status: int) -> None:
    zeile = _gescheitert(b.projekt)
    antwort = angemeldet(b.nutzer(wer)).post(_adresse(b, zeile))
    assert antwort.status_code == status
    if status == 302:
        assert antwort["Location"] == f"/p/{b.projekt.kurz}/a/{zeile.aufgabe_id}/"
        assert _bild(zeile)[0] == "offen"
    else:
        assert _bild(zeile)[0] == "gescheitert"


def test_ansicht_nur_post(b: Besetzung) -> None:
    zeile = _gescheitert(b.projekt)
    assert angemeldet(b.nutzer("leitung")).get(_adresse(b, zeile)).status_code == 405


def test_ansicht_zeile_eines_anderen_projekts_404(b: Besetzung) -> None:
    fremd = _gescheitert(fabrik.projekt())
    antwort = angemeldet(b.nutzer("leitung")).post(_adresse(b, fremd))
    assert antwort.status_code == 404
    assert _bild(fremd)[0] == "gescheitert"


def test_ansicht_nicht_gescheitert_409(b: Besetzung) -> None:
    zeile = _gescheitert(b.projekt)
    Outbox.objects.filter(pk=zeile.pk).update(zustand="gesendet")
    antwort = angemeldet(b.nutzer("leitung")).post(_adresse(b, zeile))
    assert antwort.status_code == 409
    assert _bild(zeile)[0] == "gesendet"


@pytest.mark.parametrize(("wer", "knopf"), [("leitung", True), ("entwickler", False)])
def test_aufgabenseite_zeigt_spiegel_unvollstaendig(b: Besetzung, wer: str, knopf: bool) -> None:
    zeile = _gescheitert(b.projekt)
    inhalt = text(angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/a/{zeile.aufgabe_id}/"))
    assert "Forgejo-Spiegel unvollständig" in inhalt
    assert (f'action="{_adresse(b, zeile)}"' in inhalt) is knopf


def test_ohne_gescheiterte_zeile_kein_hinweis(b: Besetzung) -> None:
    zeile = _gescheitert(b.projekt)
    Outbox.objects.filter(pk=zeile.pk).update(zustand="gesendet")
    inhalt = text(angemeldet(b.nutzer("leitung")).get(f"/p/{b.projekt.kurz}/a/{zeile.aufgabe_id}/"))
    assert "Forgejo-Spiegel unvollständig" not in inhalt
    assert "erneut-senden" not in inhalt
