# SPDX-License-Identifier: EUPL-1.2
"""Chat: Nachladen über htmx und Statuszeile „sieht nach: …“ (09 §4 „Chat“, 06 §5, A626; W5d).

SSE ist nicht gebaut (A630). Solange ein `chat:*`-Lauf wartet oder läuft, lädt sich der Bereich
`#chat-stand` alle 3 s nach; danach fehlt der Auslöser. Der nachgeladene Teil bringt die
Versionsfelder der Formulare als OOB-Tausch mit, damit sie nach der KI-Antwort nicht veralten."""

from typing import Any

import pytest

from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import models as m
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, senden, text, version

pytestmark = pytest.mark.db

AUSLOESER = 'hx-trigger="every 3s"'


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _adresse(b: Besetzung, a: Any) -> str:
    return f"/p/{b.projekt.kurz}/a/{a.id}/chat/"


def _mit_nachricht(b: Besetzung) -> tuple[Any, m.Schrittlauf]:
    """Nachricht über die Seite, dann ein wartender `chat:nachricht` wie von der KI (A804: ohne
    KI-Weg auf der Positivliste legt der Dienst ihn bis B4b nicht selbst an)."""
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    daten = {"erwartete_version": version(a), "aktion": "nachricht", "text": "Wo liegt der Zähler?"}
    assert senden(b, "entwickler", _adresse(b, a), daten).status_code == 302
    x = lauf(b, a, "chat:nachricht", LaufZustand.WARTEND)
    return a, m.Schrittlauf.objects.get(pk=x.id)


def _beenden(x: m.Schrittlauf) -> None:
    """Die Antwort der KI ist da (LEHRE W5b-2: ein wartender Lauf sperrt weitere Handlungen)."""
    m.Schrittlauf.objects.filter(pk=x.pk).update(zustand=LaufZustand.ANGENOMMEN)


def _aufruf(x: m.Schrittlauf, nummer: int, werkzeug: str, **argumente: Any) -> None:
    m.Werkzeugaufruf.objects.create(
        lauf=x,
        nummer=nummer,
        werkzeug=werkzeug,
        argumente=argumente,
        ergebnis="",
        erfolg=True,
        dauer_ms=5,
    )


def _seite(b: Besetzung, a: Any, wer: str = "entwickler", htmx: bool = False) -> Any:
    kopf = {"HX-Request": "true"} if htmx else {}
    antwort = angemeldet(b.nutzer(wer)).get(_adresse(b, a), headers=kopf)
    assert antwort.status_code == 200
    return antwort


def test_nachladen_solange_die_ki_arbeitet(b: Besetzung) -> None:
    a, x = _mit_nachricht(b)
    inhalt = text(_seite(b, a))
    assert 'id="chat-stand"' in inhalt and AUSLOESER in inhalt
    assert 'hx-select="#chat-stand"' in inhalt
    _beenden(x)
    danach = text(_seite(b, a))
    assert 'id="chat-stand"' in danach and AUSLOESER not in danach


def test_kein_nachladen_ohne_lauf(b: Besetzung) -> None:
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    assert AUSLOESER not in text(_seite(b, a, "leser"))


def test_sieht_nach_aus_dem_juengsten_werkzeugaufruf(b: Besetzung) -> None:
    a, x = _mit_nachricht(b)
    assert "Die KI arbeitet." in text(_seite(b, a))
    _aufruf(x, 1, "lesen", pfad="src/zaehler.py", ab_zeile=1)
    assert "sieht nach: src/zaehler.py" in text(_seite(b, a, "leser"))
    _aufruf(x, 2, "suchen", muster="offene_freigaben", pfad=".")
    inhalt = text(_seite(b, a, "leser", htmx=True))
    assert "sieht nach: offene_freigaben" in inhalt and "src/zaehler.py" not in inhalt
    _beenden(x)
    assert "sieht nach" not in text(_seite(b, a))


def test_versionsfelder_kommen_beim_nachladen_mit(b: Besetzung) -> None:
    a, x = _mit_nachricht(b)
    voll = text(_seite(b, a))
    for name in ("nachricht", "entwurf", "ueberspringen"):
        assert f'id="version-{name}"' in voll, name
    assert 'hx-swap-oob="true"' not in voll
    _beenden(x)
    m.Aufgabe.objects.filter(pk=a.id).update(version=version(a) + 1)
    antwort = _seite(b, a, htmx=True)
    assert "HX-Request" in antwort["Vary"]
    teil = text(antwort)
    for name in ("nachricht", "entwurf", "ueberspringen"):
        erwartet = f'id="version-{name}" value="{version(a)}" hx-swap-oob="true"'
        assert erwartet in teil, name


def test_leser_bekommt_keine_versionsfelder(b: Besetzung) -> None:
    a, _x = _mit_nachricht(b)
    teil = text(_seite(b, a, "leser", htmx=True))
    assert "version-nachricht" not in teil and "hx-swap-oob" not in teil
