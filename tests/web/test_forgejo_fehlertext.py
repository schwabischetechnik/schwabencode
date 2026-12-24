"""K9b S1 (A820): Jeder Fehlerweg von `forgejo/dienste.py` schwärzt, bevor ein Text in Spalte,
Störung, Log oder Ereignis landet. Die Wege werden direkt aufgerufen, denn der Kern schwärzt die
Token schon selbst, durch ihn hindurch sickerte nichts (R9 des Plan-Reviews).

Jeder Test läuft zweimal: einmal echt, einmal mit der Mutante „`_fehlertext` kürzt nur“. Die
Mutante muss durchsickern, sonst misst der Test den Weg nicht. Testwerte sind harmlos und als
Geheimnis der Verbindung bekannt (`GEHEIMNISSE`). Wo keine Verbindung da ist, prüft ein
Anschlusstest (`sonde`), dass der Text über die Kürzung des Kerns läuft; die Muster selbst prüft
tests/kern/pruefungen/test_geheimnisse.py. Kein Testwert hat die Form eines Geheimnisses."""

import logging
from collections.abc import Iterable
from datetime import timedelta
from typing import Any

import pytest

from schwabencode_kern import forgejo
from schwabencode_web.forgejo import dienste, uebergabe
from schwabencode_web.forgejo.models import Abgleichstand, Outbox
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.web_forgejo import GEHEIMNISSE, Aufbau, aufbau_mit_aufzeichnung, aufbauen

pytestmark = pytest.mark.db

WERT = GEHEIMNISSE["code_token"]  # harmlos, der Verbindung als Geheimnis bekannt
FEHLER = f"HTTPStatusError: Antwort spiegelt {WERT} zurück"
HARMLOS = "harmloswert4711"  # harmlos; nur die Sonde gibt ihn der Schwärzung als bekannt mit


@pytest.fixture
def aufbau(db: None, monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    return aufbau_mit_aufzeichnung(monkeypatch)


@pytest.fixture
def sonde(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Anschlusstest (Muster W5d): Ohne lesbare Verbindung bleibt nur die Schwärzung nach Mustern.
    Hier zählt der Anschluss: Der Text läuft über `kuerzen_geschwaerzt` des Kerns. Die Sonde
    zeichnet je Aufruf `bekannt` auf und schwärzt zusätzlich `HARMLOS`. Fehlt der Anschluss,
    bleibt `HARMLOS` stehen."""
    echt = dienste.kuerzen_geschwaerzt
    aufrufe: list[tuple[str, ...]] = []

    def kuerzen(text: str, grenze: int, *, bekannt: Iterable[str] = (), ende: bool = False) -> str:
        aufrufe.append(tuple(bekannt))
        return echt(text, grenze, bekannt=(*bekannt, HARMLOS), ende=ende)

    monkeypatch.setattr(dienste, "kuerzen_geschwaerzt", kuerzen)
    return aufrufe


@pytest.fixture(params=[False, True], ids=["echt", "mutante"])
def mutante(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    if request.param:
        monkeypatch.setattr(dienste, "_fehlertext", lambda f, v: f[: dienste.FEHLER_GRENZE])
    return bool(request.param)


def _pruefen(texte: list[str], mutante: bool, wert: str = WERT) -> None:
    assert texte and all(texte), texte
    if mutante:
        assert any(wert in t for t in texte), texte
    else:
        assert not any(wert in t for t in texte), texte
        assert all("[geschwärzt]" in t for t in texte), texte


def _meldungen(nutzer: Any) -> list[str]:
    return list(Benachrichtigung.objects.filter(nutzer=nutzer).values_list("text", flat=True))


def _versand(aufbau: Aufbau) -> dienste._Versand:
    return dienste._Versand(aufbau.uhr, aufbau.fabrik(), lambda z: dict(z.nutzlast))


def test_sperre_melden(aufbau: Aufbau, mutante: bool) -> None:
    v = aufbau.projekt.forgejo
    dienste._sperre_melden(v, aufbau.uhr.jetzt() + timedelta(hours=1), FEHLER)
    texte = _meldungen(aufbau.instanz_admin)
    assert len(texte) == 1 and v.name in texte[0]
    _pruefen(texte, mutante)


def test_anmeldesperre_melden_schwaerzt_das_log(
    aufbau: Aufbau,
    mutante: bool,
    caplog: pytest.LogCaptureFixture,
    sonde: list[tuple[str, ...]],
) -> None:
    """Ohne `Verbindung`-Zeile schwärzt nur das Muster: über den Kern, mit `bekannt=()`."""
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        dienste._anmeldesperre_melden(aufbau.uhr.jetzt(), f"ProxyError: {HARMLOS}/pfad")
    _pruefen([r.getMessage() for r in caplog.records], mutante, HARMLOS)
    assert sonde == ([] if mutante else [()])


def test_spaeter(aufbau: Aufbau, mutante: bool) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    _versand(aufbau)._spaeter(zeile, RuntimeError(FEHLER), aufbau.projekt.forgejo)
    zeile.refresh_from_db()
    assert zeile.versuche == 1
    _pruefen([zeile.letzter_fehler], mutante)


def test_gescheitert(aufbau: Aufbau, mutante: bool, caplog: pytest.LogCaptureFixture) -> None:
    """Spalte, Störung, Log und die Daten des Ereignisses an die Übergabe."""
    aufgabe = aufbau.aufgabe()
    zeile = aufbau.zeile(aufgabe, "issue_anlegen", {"titel": "t", "text": "x", "etiketten": []})
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        _versand(aufbau)._gescheitert(zeile, FEHLER, aufbau.projekt.forgejo)
    zeile.refresh_from_db()
    assert zeile.zustand == "gescheitert"
    [ereignis] = aufbau.ereignisse
    texte = [
        zeile.letzter_fehler,
        *_meldungen(aufbau.projekt_admin),
        *(r.getMessage() for r in caplog.records),
        str(ereignis.daten["fehler"]),
    ]
    assert len(texte) == 4, texte
    _pruefen(texte, mutante)


def test_abgleich_fehler(aufbau: Aufbau, mutante: bool, caplog: pytest.LogCaptureFixture) -> None:
    """Spalte, Störung (ab dem fünften Fehler in Folge) und Log."""
    Abgleichstand.objects.create(projekt=aufbau.projekt, fehler_in_folge=4)
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        dienste._abgleich_fehler(aufbau.projekt, aufbau.uhr.jetzt(), FEHLER)
    stand = Abgleichstand.objects.get(projekt=aufbau.projekt)
    assert stand.gesperrt_bis is not None
    texte = [
        stand.letzter_fehler,
        *_meldungen(aufbau.projekt_admin),
        *(r.getMessage() for r in caplog.records),
    ]
    assert len(texte) == 3, texte
    _pruefen(texte, mutante)


def test_ereignisse_zustellen(
    aufbau: Aufbau,
    mutante: bool,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liste der offenen Ereignisse, Störung beim N-ten Fehlschlag und Log."""
    monkeypatch.setattr(uebergabe, "ereignis_an_kern", lambda e: FEHLER)
    Abgleichstand.objects.create(projekt=aufbau.projekt)
    e = {
        "aufgabe_id": aufbau.aufgabe().pk,
        "ereignis": "issue_geschlossen",
        "daten": {},
        "versuche": dienste.EREIGNIS_FEHLER_BIS_STOERUNG - 1,
        "letzter_fehler": "",
    }
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        dienste._ereignisse_zustellen(aufbau.projekt, [e], lambda _: False)
    [offen] = Abgleichstand.objects.get(projekt=aufbau.projekt).offene_ereignisse
    texte = [
        str(offen["letzter_fehler"]),
        *_meldungen(aufbau.projekt_admin),
        *(r.getMessage() for r in caplog.records),
    ]
    assert len(texte) == 3, texte
    _pruefen(texte, mutante)


def test_unerwartet_protokolliert_ohne_meldungstext_im_traceback(
    aufbau: Aufbau, mutante: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """R8: `logger.exception` gäbe `str(e)` ungeschwärzt aus; `_unerwartet` nur die Stellen."""
    try:
        raise RuntimeError(FEHLER)
    except RuntimeError as fehler:
        with caplog.at_level(logging.ERROR, logger=dienste.logger.name):
            dienste._unerwartet("Outbox-Zeile 1", fehler, aufbau.projekt.forgejo)
    [eintrag] = caplog.records
    assert eintrag.exc_info is None and "raise RuntimeError" in eintrag.getMessage()
    _pruefen([eintrag.getMessage()], mutante)


def test_geheimwerte_unlesbar_schwaerzt_nur_nach_muster(
    aufbau: Aufbau, sonde: list[tuple[str, ...]]
) -> None:
    """Unlesbare Geheimnisse: `_fehlertext` läuft über den Kern, mit `bekannt=()`."""
    v = aufbau.projekt.forgejo
    v.geheimnisse = b"kein fernet"
    assert dienste._geheimwerte(v) == ()
    text = dienste._fehlertext(f"x {HARMLOS}/p {WERT}", v)
    assert sonde == [()]
    assert HARMLOS not in text and "[geschwärzt]" in text and WERT in text


def test_gescheitert_und_nicht_zugestellt(
    aufbau: Aufbau,
    mutante: bool,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auch der Rückgabetext der Übergabe („nicht pausiert werden: …“) geht geschwärzt hinaus."""
    monkeypatch.setattr(uebergabe, "ereignis_an_kern", lambda e: FEHLER)
    zeile = aufbau.zeile(aufbau.aufgabe(), "issue_anlegen", {"titel": "t", "text": "x"})
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        _versand(aufbau)._gescheitert(zeile, "Endgueltig: 422", aufbau.projekt.forgejo)
    meldungen = [t for t in _meldungen(aufbau.projekt_admin) if "nicht pausiert" in t]
    logs = [r.getMessage() for r in caplog.records if "nicht pausiert" in r.getMessage()]
    assert len(meldungen) == len(logs) == 1
    _pruefen(meldungen + logs, mutante)


def test_uebergabe_protokolliert_ohne_meldungstext(
    db: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Die Übergabe gibt den Text ungekürzt zurück; schwärzen und kürzen tut der Aufrufer mit den
    Geheimwerten der Verbindung. Ihr Log trägt nur Typ und Stellen."""
    aufgabe = aufbauen([]).aufgabe()

    def wirft(projekt: object) -> None:
        raise RuntimeError(FEHLER + "x" * dienste.FEHLER_GRENZE)

    monkeypatch.setattr(uebergabe.speicher, "dienst_fuer", wirft)
    with caplog.at_level(logging.INFO, logger=uebergabe.logger.name):
        rueck = uebergabe.ereignis_an_kern(
            forgejo.EreignisReaktion(aufgabe.pk, "issue_geschlossen", {})
        )
    assert rueck == f"RuntimeError: {FEHLER}" + "x" * dienste.FEHLER_GRENZE
    assert caplog.records and "RuntimeError" in caplog.text and "wirft" in caplog.text
    assert WERT not in caplog.text


# --- Verdrahtung: Kommt an jeder Aufrufstelle die Verbindung an? (Kalt-Review Commit 1) ---------


@pytest.fixture(params=[False, True], ids=["echt", "ohne-verbindung"])
def ohne_verbindung(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Mutante: Kommt die Verbindung nicht an, bleibt nur die Schwärzung nach Mustern."""
    if request.param:
        monkeypatch.setattr(dienste, "_geheimwerte", lambda v: ())
    return bool(request.param)


def test_senden_unerwarteter_fehler(
    aufbau: Aufbau, ohne_verbindung: bool, caplog: pytest.LogCaptureFixture
) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})
    aufbau.schein.regeln.insert(0, lambda r: RuntimeError(FEHLER) if r.method == "POST" else None)
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        aufbau.senden()
    zeile.refresh_from_db()
    assert (zeile.zustand, zeile.versuche) == ("offen", 1)
    _pruefen([zeile.letzter_fehler, caplog.text], ohne_verbindung)


def test_senden_programmfehler(aufbau: Aufbau, ohne_verbindung: bool) -> None:
    zeile = aufbau.zeile(aufbau.aufgabe(issue_nr=1), "kommentar_anlegen", {"text": "x"})

    def aufbereiten(z: Outbox) -> dict[str, Any]:
        raise ValueError(FEHLER)

    dienste.outbox_senden_einmal(aufbau.uhr, forgejo_fuer=aufbau.fabrik(), aufbereiten=aufbereiten)
    zeile.refresh_from_db()
    assert zeile.zustand == "gescheitert"
    _pruefen([zeile.letzter_fehler, *_meldungen(aufbau.projekt_admin)], ohne_verbindung)


def test_abgleich_unerwarteter_fehler(
    aufbau: Aufbau, ohne_verbindung: bool, caplog: pytest.LogCaptureFixture
) -> None:
    aufbau.schein.regeln.insert(0, lambda r: RuntimeError(FEHLER))
    with caplog.at_level(logging.WARNING, logger=dienste.logger.name):
        assert aufbau.abgleich() == dienste.FEHLER
    stand = Abgleichstand.objects.get(projekt=aufbau.projekt)
    _pruefen([stand.letzter_fehler, caplog.text], ohne_verbindung)
