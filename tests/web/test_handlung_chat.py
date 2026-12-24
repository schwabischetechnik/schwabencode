# SPDX-License-Identifier: EUPL-1.2
"""Chat von Hand (09 §4 „Chat“, Masken 17-chat*, W5b-2): Nachricht, Entwurf erzeugen, Ohne Chat
fortfahren. Leser sehen den Verlauf ohne Formulare."""

from typing import Any

import pytest

from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import platz
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, senden, text, version, zeile

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _chat(b: Besetzung) -> Any:
    return aufgabe(b, "chat", issue_nr=None, titel="")


def _adresse(b: Besetzung, a: Any) -> str:
    return f"/p/{b.projekt.kurz}/a/{a.id}/chat/"


def _nachricht(b: Besetzung, a: Any, text_: str = "Bitte bündle die Freigaben.") -> Any:
    daten = {"erwartete_version": version(a), "aktion": "nachricht", "text": text_}
    return senden(b, "entwickler", _adresse(b, a), daten)


def test_nachricht_senden(b: Besetzung) -> None:
    a = _chat(b)
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a)))
    assert 'name="text"' in inhalt and "Entwurf erzeugen" in inhalt
    assert "Chat überspringen" in inhalt and "csrfmiddlewaretoken" in inhalt
    antwort = _nachricht(b, a)
    assert antwort.status_code == 302
    assert antwort["Location"] == _adresse(b, a)
    assert m.Chatnachricht.objects.get(aufgabe_id=a.id).text == "Bitte bündle die Freigaben."
    # A804: `chat:nachricht` steht nicht auf der Positivliste der Brücke (B4b): kein Lauf.
    assert not m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt="chat:nachricht").exists()
    verlauf = text(angemeldet(b.nutzer("leser")).get(_adresse(b, a)))
    assert "Bitte bündle die Freigaben." in verlauf


def test_leere_nachricht_ist_fehler(b: Besetzung) -> None:
    a = _chat(b)
    assert _nachricht(b, a, "   ").status_code == 400
    assert not m.Chatnachricht.objects.filter(aufgabe_id=a.id).exists()


def test_entwurf_erzeugen(b: Besetzung) -> None:
    a = _chat(b)
    _nachricht(b, a)
    # A804: Ohne KI-Weg für `chat:nachricht` entsteht kein Lauf, der den Entwurf sperren könnte.
    daten = {"erwartete_version": version(a), "aktion": "entwurf"}
    antwort = senden(b, "entwickler", _adresse(b, a), daten)
    assert antwort.status_code == 302, text(antwort).split("<main", 1)[-1][:600]
    assert m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt="chat:entwurf").exists()


def test_entwurf_ohne_nachricht_lehnt_der_dienst_ab(b: Besetzung) -> None:
    a = _chat(b)
    daten = {"erwartete_version": version(a), "aktion": "entwurf"}
    antwort = senden(b, "entwickler", _adresse(b, a), daten)
    assert antwort.status_code == 400
    assert "Keine Nachricht im Chat" in text(antwort)


def test_entwurf_zur_annahme_verlinkt(b: Besetzung) -> None:
    a = _chat(b)
    lauf(b, a, "chat:entwurf", LaufZustand.ERGEBNIS, ausgabe=voll("chat-entwurf"))
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a)))
    assert f"/a/{a.id}/lauf/1/annahme/" in inhalt
    # Eine spätere Nachricht verdeckt den wartenden Entwurf nicht (Kalt-Review W5b-2).
    assert _nachricht(b, a, "Noch ein Gedanke").status_code == 302
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a)))
    assert f"/a/{a.id}/lauf/1/annahme/" in inhalt


@pytest.mark.parametrize("zustand", [LaufZustand.WARTEND, LaufZustand.LAEUFT])
def test_nachricht_waehrend_entwurf_abgelehnt(b: Besetzung, zustand: LaufZustand) -> None:
    """A804 (Review C2 B1): Solange ein Entwurf wartet oder läuft, nimmt der Chat keine weitere
    Nachricht an, auch ohne KI-Weg für `chat:nachricht` (Regel der Anlage, 02 Z.190)."""
    a = _chat(b)
    lauf(b, a, "chat:entwurf", zustand)
    antwort = _nachricht(b, a, "Noch ein Gedanke")
    assert antwort.status_code == 400
    assert "Es läuft schon ein anderer Lauf dieser Aufgabe (chat:entwurf)" in text(antwort)
    assert not m.Chatnachricht.objects.filter(aufgabe_id=a.id).exists()


def test_veraltetes_ohne_chat_nach_nachricht_abgelehnt(b: Besetzung) -> None:
    """A804 (Review C2 O2): Eine Nachricht erhöht die Version auch ohne Lauf (A182), ein „Ohne
    Chat fortfahren“ aus einem zweiten Tab mit dem Stand davor wird abgelehnt."""
    a = _chat(b)
    vorher = version(a)
    assert _nachricht(b, a).status_code == 302
    daten = {
        "erwartete_version": vorher,
        "aktion": "ueberspringen",
        "grund": "Die Aufgabe ist klar",
    }
    antwort = senden(b, "entwickler", _adresse(b, a), daten)
    assert antwort.status_code == 400
    assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert zeile(a).schritt == "chat"


def test_ohne_chat_fortfahren(b: Besetzung) -> None:
    a = _chat(b)
    ohne = {"erwartete_version": version(a), "aktion": "ueberspringen", "grund": ""}
    assert senden(b, "entwickler", _adresse(b, a), ohne).status_code == 400
    mit = ohne | {"grund": "Die Aufgabe ist klar"}
    antwort = senden(b, "entwickler", _adresse(b, a), mit)
    assert antwort.status_code == 302
    chat = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="chat")
    assert chat.art == LaufArt.UEBERSPRUNGEN
    assert zeile(a).schritt != "chat"


@pytest.mark.parametrize("aktion", ["nachricht", "entwurf", "ueberspringen"])
def test_veraltete_version(b: Besetzung, aktion: str) -> None:
    a = _chat(b)
    _nachricht(b, a)
    vorher = m.Schrittlauf.objects.filter(aufgabe_id=a.id).count()
    daten = {
        "erwartete_version": version(a) - 1,
        "aktion": aktion,
        "text": "noch etwas",
        "grund": "klar",
    }
    antwort = senden(b, "entwickler", _adresse(b, a), daten)
    assert antwort.status_code == 400
    assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert m.Schrittlauf.objects.filter(aufgabe_id=a.id).count() == vorher


def test_leser_sieht_verlauf_ohne_formulare(b: Besetzung) -> None:
    a = _chat(b)
    seite = angemeldet(b.nutzer("leser")).get(_adresse(b, a))
    assert seite.status_code == 200
    inhalt = text(seite)
    assert 'name="text"' not in inhalt and "Entwurf erzeugen" not in inhalt


@pytest.mark.parametrize("aktion", ["nachricht", "entwurf", "ueberspringen"])
@pytest.mark.parametrize(("wer", "status"), [("leser", 403), ("fremder", 404)])
def test_rechte(b: Besetzung, aktion: str, wer: str, status: int) -> None:
    a = _chat(b)
    daten = {"erwartete_version": version(a), "aktion": aktion, "text": "x", "grund": "y"}
    antwort = angemeldet(b.nutzer(wer)).post(_adresse(b, a), daten)
    assert antwort.status_code == status
    if status == 403:
        assert "Nötige Rolle: Entwickler" in text(antwort)
    assert not m.Chatnachricht.objects.filter(aufgabe_id=a.id).exists()
    assert zeile(a).schritt == "chat"
    assert angemeldet(b.nutzer("fremder")).get(_adresse(b, a)).status_code == 404


def test_ausserhalb_des_chats_keine_formulare(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(_adresse(b, a)))
    assert 'name="text"' not in inhalt


def test_fehlschlag_sichtbar_im_chat(b: Besetzung, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platz, "KENNUNGEN", platz.KENNUNGEN | {"chat:nachricht"})
    a = _chat(b)
    assert _nachricht(b, a, "Frage").status_code == 302
    assert m.Chatnachricht.objects.get(aufgabe_id=a.id).text == "Frage"
    versuch = m.Schrittlauf.objects.get(aufgabe_id=a.id, schritt="chat:nachricht")
    versuch.zustand = LaufZustand.FEHLGESCHLAGEN
    versuch.fehler = "Fehler <A>"
    versuch.save(update_fields=["zustand", "fehler"])
    lauf(b, a, "chat:entwurf", LaufZustand.FEHLGESCHLAGEN, fehler="Anderer Schritt")
    client = angemeldet(b.nutzer("leser"))
    inhalt = text(client.get(_adresse(b, a)))
    assert "Die KI konnte nicht antworten: Fehler &lt;A&gt;" in inhalt

    lauf(b, a, "chat:nachricht", LaufZustand.ANGENOMMEN)
    seite = client.get(_adresse(b, a))
    assert seite.status_code == 200
    assert "Die KI konnte nicht antworten" not in text(seite)


def test_entwurfsfehler_ohne_fehlerzeile_im_chat(b: Besetzung) -> None:
    a = _chat(b)
    lauf(b, a, "chat:entwurf", LaufZustand.FEHLGESCHLAGEN, fehler="Anderer Schritt")
    seite = angemeldet(b.nutzer("leser")).get(_adresse(b, a))
    assert seite.status_code == 200
    assert "Die KI konnte nicht antworten" not in text(seite)
