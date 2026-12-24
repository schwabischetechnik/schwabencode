"""S08 Forgejo-Ausfall (12 §4 S8, 04 §6/§7, plan-w5c-2 §3.2 mit §10 und §11.1).

Die Weiterleitung zu Forgejo wird während eines Schrittwechsels gesperrt und später geöffnet. Das
geschieht in beiden Formen, die ein Netz zeigt (A749), je mit eigener Aufgabe: auf dem Handweg
nacheinander in EINEM Test, auf dem KI-Weg je Variante ein Test:
- Variante V: Die Verbindung wird verweigert (`sperren(art="verweigern")`, ECONNREFUSED).
- Variante T: Die Weiterleitung nimmt an und schließt (`sperren()`, TLS-Client sieht EOF).

Beide Ausfälle sind vorübergehend (K9, `forgejo.einordnen`): Die Kette läuft in der Anwendung
weiter, die Outbox-Zeilen bleiben `offen`, `versuche` steigt, der Schutzschalter bleibt zu (kein
Ablehnungszähler, `gesperrt_bis` leer, keine Störung an die Instanz-Admins). Nach `oeffnen()` und
dem Vorstellen der Uhr erscheinen alle Kommentare in der Folge der Läufe, keiner doppelt (Kennung
`lauf` im Maschinenblock). Beide Formen lassen kein Byte zu Forgejo durch; „keiner doppelt“ heißt
hier: Nach dem Öffnen geht keine Zeile ein zweites Mal hinaus. Den Fall „gesendet, Antwort
verloren“ (04 §6) belegt tests/web/test_forgejo_outbox.py (A749).

Der Schrittwechsel: Die Aufgabe steht in `erkundung` (Schein-KI und Annahme für triage). Während
der Sperre reicht bert die Handformulare von erkundung und planentwurf ein (zwei Handergebnisse);
die Aufgabe steht danach in `plan-review`.

HANDWEG MIT MONKEYPATCH (A811, A813): `test_S08_forgejo_ausfall` setzt `platz.KENNUNGEN` auf die
Liste vor B4c P3. Mit der ausgelieferten Liste führt die Schein-KI erkundung bis plan-freigabe in
einem Zug aus, und jeder Planungslauf holt den Spiegel über Forgejo. Bei einem Ausfall scheitert
er an `git.GitNetzfehler`, wird wiederholt (`ausfuehrer.wiederholbar`, R7) und scheitert, solange
der Ausfall dauert, auch in den Wiederholungen. Das ist die festgehaltene Grenze (A1691,
Eigentümer 22.12.2026): Die Aufgabe bleibt im Planungsschritt stehen, ein Mensch startet nach dem
Ausfall neu. `test_S08_forgejo_ausfall_ki_weg` prüft je Variante genau diese Form und dazu die
Outbox wie im Handweg; jede andere Form ist rot.
"""

import logging
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import pytest

from schwabencode_kern.dienst import WIEDERHOLUNG
from schwabencode_kern.kommentar import lesen as kommentar_lesen
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.forgejo.dienste import outbox_senden_einmal
from schwabencode_web.forgejo.models import Aktion, Outbox, OutboxZustand, Ratenstand
from schwabencode_web.laeufe import bruecke, platz
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.uebersicht.models import Benachrichtigung, Ereignis
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    annehmen,
    aufgabe_bis,
    hand_einreichen,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_aufraeumen,
    outbox_leeren,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)
from tests.hilfen.weiterleitung import Weiterleitung

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

# Je Variante: Art der Sperre und Sendeversuche während der Sperre.
VARIANTEN = (("verweigern", 3), ("trennen", 3))


def _offene_zeilen(aufgabe_id: int) -> list[tuple[int, int]]:
    return list(
        Outbox.objects.filter(aufgabe_id=aufgabe_id, zustand=OutboxZustand.OFFEN)
        .order_by("folge", "pk")
        .values_list("pk", "versuche")
    )


def _bis_zum_naechsten_versuch(uhr: ScheinUhr, aufgabe_id: int) -> None:
    """Stellt die Uhr auf `naechster_versuch_am` der ersten offenen Zeile der Aufgabe (plus 1 s):
    Die Outbox sendet je Aufgabe streng nach `folge`."""
    faellig = (
        Outbox.objects.filter(aufgabe_id=aufgabe_id, zustand=OutboxZustand.OFFEN)
        .order_by("folge", "pk")
        .values_list("naechster_versuch_am", flat=True)
        .first()
    )
    assert faellig is not None, "keine offene Zeile"
    uhr.vor(max(0.0, (faellig - uhr.jetzt()).total_seconds()) + 1)


def _laeufe_der_kommentare(testwerte: dict[str, Any], projekt: Projekt, a: Aufgabe) -> list[int]:
    """Die Laufnummern aus dem Maschinenblock der Bot-Kommentare des Issues, in der Folge, in der
    Forgejo sie angelegt hat (aufsteigende ID)."""
    bot = str(projekt.forgejo.einstellungen["bot_name"])
    nummern: list[int] = []
    alle = issue_kommentare(testwerte, projekt, a.issue_nr)
    for k in sorted(alle, key=lambda k: int(k["id"])):
        if k["user"]["login"] != bot:
            continue
        block = kommentar_lesen(str(k["body"] or ""))
        if block is not None and "lauf" in block.daten:
            nummern.append(int(block.daten["lauf"]))
    return nummern


def _laeufe_der_outbox(aufgabe_id: int) -> list[int]:
    """Die Laufnummern der Zeilen `kommentar_anlegen` der Aufgabe, in der Folge der Outbox."""
    return list(
        Outbox.objects.filter(
            aufgabe_id=aufgabe_id, aktion=Aktion.KOMMENTAR_ANLEGEN, lauf__isnull=False
        )
        .order_by("folge", "pk")
        .values_list("lauf__nummer", flat=True)
    )


# Vorübergehende Netzfehler, wie git (libcurl, GnuTLS) sie in stderr meldet; gemessen in diesem
# Test je Variante (A813, 14.12.2026): verweigern „Could not connect to server“ (ECONNREFUSED),
# trennen „The TLS connection was non-properly terminated.“ (EOF im Handshake). Für httpx ordnet
# `forgejo.einordnen` dieselben Fälle als vorübergehend ein (Verbindungsfehler, `_SSL_NETZ`).
# Der Test liest die Klasse am Typ (`GitNetzfehler`) und zusätzlich am Text von git.
NETZFEHLER = ("Could not connect to server", "The TLS connection was non-properly terminated.")
# Eintrag von `bruecke.wiederholung_anschliessen`, wenn das Anlegen der Wiederholung selbst
# scheitert: immer rot. „keine Wiederholung (Wiederholungen erschöpft)“ ist dagegen erwartet.
SCHLUCKER = ("Wiederholung nicht angelegt",)


def _netzfehler(fehler: str) -> bool:
    """Ob `fehler` (Text der Brücke: „<Typ>: <Meldung>“) ein vorübergehender Netzfehler von git
    ist: Typ genau `GitNetzfehler` und ein gemessener Netzfehler im Text."""
    typ, _, meldung = fehler.partition(": ")
    return typ == "GitNetzfehler" and any(n in meldung for n in NETZFEHLER)


def _grenze_pruefen(
    zeilen: Iterable[tuple[str, int, str, str, str]], art: str, schlucker: Sequence[str]
) -> None:
    """`zeilen`: (schritt, runde, zustand, fehler, grund) der Läufe in `nummer`-Folge. Je
    (schritt, runde) zählt der letzte Lauf. Die Grenze (A1691) ist genau: Mindestens ein Lauf ist
    endgültig gescheitert, jeder davon liegt in `platz.PLANUNG`, endet an einem Netzfehler von git
    und wurde in seiner (schritt, runde) wiederholt, und das Anlegen keiner Wiederholung ist
    gescheitert. Alles andere ist rot."""
    assert not schlucker, f"{art}: Wiederholung nicht angelegt: {list(schlucker)}"
    letzte: dict[tuple[str, int], tuple[str, str]] = {}
    wiederholt: set[tuple[str, int]] = set()
    for schritt, runde, zustand, fehler, grund in zeilen:
        letzte[(schritt, runde)] = (zustand, fehler)
        if grund.startswith(WIEDERHOLUNG):
            wiederholt.add((schritt, runde))
    gescheitert = {k: f for k, (z, f) in letzte.items() if z == "fehlgeschlagen"}
    assert gescheitert, f"{art}: kein Planungslauf gescheitert, die Grenze ist überholt (A1691)"
    anders = {
        k: f
        for k, f in gescheitert.items()
        if k[0] not in platz.PLANUNG or not _netzfehler(f) or k not in wiederholt
    }
    assert not anders, f"{art}: gescheitert, nicht in der Form der Grenze ({wiederholt}): {anders}"


def _laufzeilen(aufgabe_id: int) -> list[tuple[str, int, str, str, str]]:
    return list(
        Schrittlauf.objects.filter(aufgabe_id=aufgabe_id)
        .order_by("nummer")
        .values_list("schritt", "runde", "zustand", "fehler", "grund")
    )


def _ausfall_pruefen(
    testwerte: dict[str, Any],
    projekt: Projekt,
    w: Weiterleitung,
    uhr: ScheinUhr,
    art: str,
    a: Aufgabe,
    schrittwechsel: Callable[[str, Aufgabe], list[int]],
) -> None:
    """Eine Variante (`art` aus `VARIANTEN`): Sperre, `schrittwechsel` in der Anwendung (gibt die
    Nummern der neuen Läufe, deren Kommentare danach im Issue stehen müssen), Sendeversuche während
    der Sperre, Öffnen. Je Variante ein Aufruf, damit ein erwarteter Fehler der einen die andere
    nicht verdeckt (Codex 2)."""
    v = projekt.forgejo
    versuche = dict(VARIANTEN)[art]
    assert not _offene_zeilen(a.pk), f"{art}: vor der Sperre ist alles gesendet"
    vorher_kommentare = _laeufe_der_kommentare(testwerte, projekt, a)
    assert vorher_kommentare, f"{art}: die Läufe bis zum Schrittwechsel stehen im Issue"

    # --- Sperre, dann der Schrittwechsel in der Anwendung ---
    w.sperren(art=art)
    bytes_gesperrt = w.bytes_hin
    neue = schrittwechsel(art, a)
    a.refresh_from_db()
    assert _offene_zeilen(a.pk), f"{art}: der Schrittwechsel erzeugt Zeilen für Forgejo"

    # --- Sendeversuche während der Sperre: vorübergehend, der Schalter bleibt zu ---
    outbox_leeren(uhr, erwartet_leer=False)
    for nr in range(2, versuche + 1):
        _bis_zum_naechsten_versuch(uhr, a.pk)
        bericht = outbox_senden_einmal(uhr)
        assert bericht.wiederholt >= 1 and not bericht.gesendet, (art, nr, bericht)
        assert not bericht.gesperrt, (art, nr, bericht)
    erste = _offene_zeilen(a.pk)[0]
    assert erste[1] == versuche, f"{art}: versuche steigt je Durchgang ({erste})"
    fehler = Outbox.objects.get(pk=erste[0]).letzter_fehler
    assert fehler.startswith("Voruebergehend: "), (art, fehler)
    assert w.bytes_hin == bytes_gesperrt, f"{art}: trotz Sperre ein Byte an Forgejo"
    stand = Ratenstand.objects.get(verbindung=v)
    assert (stand.ablehnungen_in_folge, stand.gesperrt_bis) == (0, None), (art, stand)
    assert not Benachrichtigung.objects.filter(ereignis=Ereignis.STOERUNG).exists(), art
    assert _laeufe_der_kommentare(testwerte, projekt, a) == vorher_kommentare, art

    # --- Öffnen: alle Kommentare in der Folge der Läufe, keiner doppelt ---
    w.oeffnen()
    _bis_zum_naechsten_versuch(uhr, a.pk)
    outbox_leeren(uhr)
    assert w.bytes_hin > bytes_gesperrt, art
    im_issue = _laeufe_der_kommentare(testwerte, projekt, a)
    assert len(im_issue) == len(set(im_issue)), f"{art}: doppelter Kommentar {im_issue}"
    assert im_issue == sorted(im_issue), f"{art}: Folge der Läufe verletzt {im_issue}"
    assert im_issue == _laeufe_der_outbox(a.pk), (art, im_issue)
    assert set(neue) <= set(im_issue), f"{art}: Kommentare der neuen Läufe fehlen"
    assert im_issue[: len(vorher_kommentare)] == vorher_kommentare, art
    stand = Ratenstand.objects.get(verbindung=v)
    assert (stand.ablehnungen_in_folge, stand.gesperrt_bis) == (0, None), (art, stand)


def test_S08_forgejo_ausfall(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Handweg (A811, A813): Während der Sperre reicht bert die Handformulare von erkundung und
    planentwurf ein; die Aufgabe steht danach in plan-review."""
    # A811: der Handweg ohne KI-Weg für die Planungsschritte (Liste vor B4c P3); Jobs und Seiten
    # laufen im Testprozess und lesen die Liste zur Laufzeit.
    monkeypatch.setattr(platz, "KENNUNGEN", frozenset({"triage", "chat:entwurf"}))
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()

    # Beide Aufgaben vor der ersten Sperre: `aufgabe_bis` gleicht ab, und der Abgleich verträgt
    # keine Uhr, die mehr als 120 s vorgeht (`abgleich_einmal`); die Sendeversuche stellen sie vor.
    aufgaben = {art: aufgabe_bis(clients, projekt, "erkundung", werte, uhr) for art, _ in VARIANTEN}

    def handergebnisse(art: str, a: Aufgabe) -> list[int]:
        for kennung in ("erkundung", "planentwurf"):
            hand_einreichen(clients["bert"], projekt, Aufgabe.objects.get(pk=a.pk), kennung)
        jobs_abarbeiten()
        a.refresh_from_db()
        assert a.schritt == "plan-review", f"{art}: die Kette läuft weiter ({a.schritt})"
        neue = list(
            Schrittlauf.objects.filter(aufgabe=a, schritt__in=("erkundung", "planentwurf"))
            .order_by("nummer")
            .values_list("nummer", flat=True)
        )
        assert len(neue) == 2, (art, neue)
        return neue

    for art, _ in VARIANTEN:
        _ausfall_pruefen(werte, projekt, w, uhr, art, aufgaben[art], handergebnisse)


@pytest.mark.parametrize("art", [art for art, _ in VARIANTEN])
def test_S08_forgejo_ausfall_ki_weg(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    caplog: pytest.LogCaptureFixture,
    art: str,
) -> None:
    """KI-Weg mit der ausgelieferten Liste (A813, Auflage Leitstand), dieselben Prüfungen wie
    S08, je Variante ein Test: Die Aufgabe steht in triage (Ergebnis der Schein-KI wartet). Während
    der Sperre nimmt bert triage an (der Schrittwechsel); die Kette läuft in der Anwendung weiter,
    über die Schein-KI bis plan-freigabe (wie im Handweg bis plan-review), kein Lauf endet
    endgültig, und die Kommentare aller neuen Läufe erscheinen nach dem Öffnen. Heute endet
    erkundung an einem Netzfehler von git, auch in der Wiederholung: die Grenze (A1691), geprüft
    mit `_grenze_pruefen`. Die Aufgabe bleibt im Planungsschritt; die Outbox prüft
    `_ausfall_pruefen` wie im Handweg."""
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()
    aufgabe = aufgabe_bis(clients, projekt, "triage", werte, uhr)

    def triage_annehmen(art: str, a: Aufgabe) -> list[int]:
        lauf = Schrittlauf.objects.get(aufgabe=a, schritt="triage", zustand="ergebnis")
        with caplog.at_level(logging.INFO, logger=bruecke.__name__):
            annehmen(clients, projekt, lauf, "bert")
            jobs_abarbeiten()
        schlucker = [
            r.getMessage()
            for r in caplog.records
            if r.name == bruecke.__name__ and any(s in r.getMessage() for s in SCHLUCKER)
        ]
        _grenze_pruefen(_laufzeilen(a.pk), art, schlucker)
        a.refresh_from_db()
        assert a.schritt in platz.PLANUNG, f"{art}: steht im Planungsschritt ({a.schritt})"
        return list(
            Schrittlauf.objects.filter(aufgabe=a, nummer__gte=lauf.nummer)
            .order_by("nummer")
            .values_list("nummer", flat=True)
        )

    _ausfall_pruefen(werte, projekt, w, uhr, art, aufgabe, triage_annehmen)


# --- Gegenproben der Einordnung mit Schein-Zeilen (A1691) -----------------------------------------

_VERBINDUNG = (
    "GitNetzfehler: git fetch gescheitert: fatal: unable to access "
    "'https://forgejo.example.org/werkstatt/testprojekt.git/': Failed to connect to "
    "forgejo.example.org port 443 after 0 ms: Could not connect to server"
)
_TLS_EOF = (
    "GitNetzfehler: git fetch gescheitert: fatal: unable to access "
    "'https://forgejo.example.org/werkstatt/testprojekt.git/': GnuTLS, handshake failed: The TLS "
    "connection was non-properly terminated."
)
_TRIAGE = ("triage", 0, "angenommen", "", "")


def _erkundung(fehler: str, *, wiederholt: bool) -> list[tuple[str, int, str, str, str]]:
    zeilen = [_TRIAGE, ("erkundung", 1, "fehlgeschlagen", fehler, "")]
    if wiederholt:
        zeilen.append(("erkundung", 1, "fehlgeschlagen", fehler, f"{WIEDERHOLUNG} (1 von 1)"))
    return zeilen


@pytest.mark.parametrize("fehler", [_VERBINDUNG, _TLS_EOF], ids=["verweigern", "trennen"])
def test_grenze_netzfehler_mit_wiederholung_ist_gruen(fehler: str) -> None:
    _grenze_pruefen(_erkundung(fehler, wiederholt=True), "probe", ())


@pytest.mark.parametrize(
    ("zeilen", "schlucker"),
    [
        (_erkundung(_VERBINDUNG, wiederholt=False), ()),
        (_erkundung("GitFehler: git fetch gescheitert: unbekannte Referenz", wiederholt=True), ()),
        (_erkundung("GitFehler: " + _VERBINDUNG.partition(": ")[2], wiederholt=True), ()),
        ([("triage", 0, "fehlgeschlagen", _VERBINDUNG, "")], ()),
        ([_TRIAGE, ("erkundung", 1, "angenommen", "", "")], ()),
        (_erkundung(_VERBINDUNG, wiederholt=True), ("Lauf 7: Wiederholung nicht angelegt",)),
    ],
    ids=[
        "ohne-wiederholung",
        "nicht-voruebergehend",
        "falscher-typ",
        "ausserhalb-der-planung",
        "ohne-fehlschlag",
        "wiederholung-nicht-angelegt",
    ],
)
def test_grenze_andere_form_ist_rot(
    zeilen: list[tuple[str, int, str, str, str]], schlucker: tuple[str, ...]
) -> None:
    with pytest.raises(AssertionError):
        _grenze_pruefen(zeilen, "probe", schlucker)
