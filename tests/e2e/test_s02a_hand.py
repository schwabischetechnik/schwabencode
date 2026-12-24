"""S02a Hauptkette von Hand bis zur Umsetzung (12 §4 S2 Teil a, plan-w5c-2 §3.2).

bert legt über „Neue Aufgabe“ eine Aufgabe mit einer ersten Chatnachricht an. Danach geht jede
Station bis `pruefungen` über die Wege eines Menschen (A754):
- chat über „Entwurf erzeugen“ und triage über die Schein-KI, je mit Annahme durch bert: Beide
  haben in B3 einen KI-Weg (`laeufe.platz.KENNUNGEN`), der Eintritt in triage legt einen
  wartenden KI-Lauf an, und das Handformular meldet dann „Es läuft schon ein Lauf“. Den Titel
  des Issues liefert nur der Entwurf (A615);
- erkundung, planentwurf, plan-review und plankorrektur über das Handformular (bert);
- entscheidungen übergeht das Programm (der Plan hat keine offene Entscheidung);
- plan-freigabe über die Freigabe-Seite (anna, Leitung);
- umsetzung über das Handformular `umsetzung:hand` mit einem Commit, den bert über die
  Contents-API auf den Aufgabenzweig legt (kein git im Container).
Nach jedem Schritt: Jobs, Outbox und Abgleich. Belegt wird dann: je Lauf außer `chat:nachricht`
genau ein Bot-Kommentar mit lesbarem Teil und Maschinenblock (Kennung `lauf`, 04 §5), dazu einmal
der Sammelkommentar `chatverlauf`; das Etikett `schritt/…` folgt dem Schritt. Nach der Freigabe
steht der Plan im Plan-Bereich der Beschreibung. Vor dem Vorbereiten zeigt das Handformular
„Zweig wird vorbereitet“, danach steht der Zweig in Forgejo (Push über die TLS-Weiterleitung).
Maske 12: Ein Commit auf einem fremden Zweig und eine erfundene Kennung stehen als Fehler am Feld
„Commit“. Der richtige Commit wird angenommen, `kopf_commit` ist er, der Lauf trägt die
Beweise aus der Sandbox (seit B5, kein Vermerk Baustufe). Ende: `schritt == "pruefungen"`.
"""

import base64
import html
import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.test import Client
from django.urls import resolve

from schwabencode_kern import kommentar
from schwabencode_kern.forgejo import PLAN_ANFANG, PLAN_ENDE
from schwabencode_kern.kommentar import lesen as kommentar_lesen
from schwabencode_kern.kommentar import plan_als_markdown
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.forgejo.aufbereitung import _AUFFORDERUNG
from schwabencode_web.laeufe import platz
from schwabencode_web.projekte.models import Projekt
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    annehmen,
    beispielausgabe,
    forgejo_als,
    hand_einreichen,
    handausgabe,
    instanzprofile_wie_nach_der_migration,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_aufraeumen,
    leser,
    outbox_leeren,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

ZUSAMMENFASSUNG = "Die Begrüßung nimmt den Namen entgegen."
ENDZUSTAENDE = ("angenommen", "zurueckgewiesen", "fehlgeschlagen", "abgebrochen")
# Die Kennungen, deren lesbarer Teil bis K8d Teil 2 fehlte (A754, A814). Die Brücke
# `BRUECKE_OHNE_LESBAR` ist abgerissen: `kommentar.lesbar` liefert für sie einen Teil nach 04 §5
# Z.116 (A724). S02a prüft ihren lesbaren Teil wieder wie bei jedem anderen Lauf.
FRUEHER_OHNE_LESBAR = ("chat:entwurf", "triage", "erkundung", "planentwurf")
# Die Erwähnung (04 §5: „@name …: <Aufforderung>“, nur wenn ein Mensch handeln muss) gehört nicht
# zum lesbaren Teil; sie ist der letzte Absatz vor dem Verweis (`kommentar.erzeugen`). Rein ist sie
# nur in der Form, die das Produkt bildet (`aufbereitung._erwaehnung`): Namen allein oder Namen mit
# Aufforderungen aus `_AUFFORDERUNG`, durch Leerzeichen verbunden. Jeder andere Text hinter
# „@name: “ zählt als lesbar (Codex 10, A834).
ERWAEHNUNG = re.compile(r"(@[^\s:]+(?: @[^\s:]+)*)(?:: (.+))?", re.DOTALL)
AUFFORDERUNGEN = frozenset(_AUFFORDERUNG.values())


def _repo(projekt: Projekt) -> str:
    return f"{projekt.repo_besitzer}/{projekt.repo_name}"


def _nachziehen(projekt: Projekt, uhr: ScheinUhr) -> None:
    """Nach jedem Schritt: Jobs, Outbox, Abgleich."""
    jobs_abarbeiten()
    outbox_leeren(uhr)
    abgleich_einmal(projekt, uhr)


def _reine_erwaehnung(absatz: str) -> bool:
    """Ob `absatz` die Erwähnung in Produktform ist (A834): „@a @b“ oder „@a @b: <Aufforderung> …“
    mit Aufforderungen nur aus `_AUFFORDERUNG`, wie `aufbereitung._erwaehnung` sie verbindet."""
    treffer = ERWAEHNUNG.fullmatch(absatz.strip())
    if treffer is None:
        return False
    rest = treffer.group(2)
    if rest is None:
        return True
    while rest:
        passend = [x for x in AUFFORDERUNGEN if rest == x or rest.startswith(f"{x} ")]
        if not passend:
            return False
        rest = rest[len(max(passend, key=len)) :].lstrip(" ")
    return True


def _lesbarer_teil(text: str) -> str:
    """Der lesbare Teil eines Laufkommentars (`kommentar.erzeugen`: Kopf, „Ausgeführt von“,
    lesbarer Teil, Erwähnung, Verweis, Block, getrennt durch Leerzeilen): alles zwischen der Zeile
    „Ausgeführt von“ und dem Verweis bzw. dem Block, ohne die Erwähnung. Bis 0821e3f zählte die
    Erwähnung mit, und ein Kommentar ohne lesbaren Teil galt als lesbar, wenn danach ein Mensch
    handeln musste (falsch grün, A814). Bis f153719 fiel jeder Absatz der Form „@name: …“ weg,
    auch lesbarer Text (falsch rot, Codex 10); jetzt nur der letzte, und nur in Produktform."""
    teile = text.split("\n\n")[:-1]  # ohne den Maschinenblock
    teile = [t for t in teile if not t.startswith("[In Schwabencode ansehen]")]
    von = [i for i, t in enumerate(teile) if t.startswith("**Ausgeführt von:**")]
    assert von, f"ohne Zeile „Ausgeführt von“: {text[:300]}"
    inhalt = teile[von[0] + 1 :]
    if inhalt and _reine_erwaehnung(inhalt[-1]):
        inhalt = inhalt[:-1]
    return "\n\n".join(inhalt).strip()


def _belegen(
    testwerte: dict[str, Any], projekt: Projekt, aufgabe_id: int, *, vollstaendig: bool = False
) -> Aufgabe:
    """Die Zusicherungen nach jedem Schritt (12 §4 S2): Kommentare je Lauf und Etikett. Jeder
    Bot-Kommentar eines Laufs hat einen lesbaren Teil (04 §5 Z.116; die Brücke aus A814 ist mit
    A724 abgerissen). Mit `vollstaendig` (am Ende, alle Kommentare des Issues) muss jede der
    früher überbrückten Kennungen mindestens einen Kommentar haben, sonst prüfte S02a ihren
    lesbaren Teil nicht."""
    a = Aufgabe.objects.get(pk=aufgabe_id)
    bot = str(projekt.forgejo.einstellungen["bot_name"])
    je_lauf: dict[int, list[dict[str, Any]]] = {}
    hinweise: Counter[str] = Counter()
    ohne_lesbar: list[str] = []
    mit_lauf: set[str] = set()
    for k in issue_kommentare(testwerte, projekt, a.issue_nr):
        if k["user"]["login"] != bot:
            continue
        text = str(k["body"] or "")
        block = kommentar_lesen(text)
        assert block is not None, f"Bot-Kommentar ohne Maschinenblock: {text[:200]}"
        if "lauf" in block.daten:
            mit_lauf.add(str(block.daten.get("schritt")))
            if not _lesbarer_teil(text):
                ohne_lesbar.append(str(block.daten.get("schritt")))
            je_lauf.setdefault(int(block.daten["lauf"]), []).append(block.daten)
        elif "hinweis" in block.daten:
            hinweise[str(block.daten["hinweis"])] += 1
    # 04 §5 Z.92: Ein Lauf im Endzustand hat genau einen Kommentar, dessen Block seinen Schritt und
    # Zustand trägt. Ein Lauf in `ergebnis` wartet immer auf einen Menschen (automatisch
    # angenommene Läufe verlassen `ergebnis` im selben Ereignis) und hat seit K8d C7 (A714) GENAU
    # einen Kommentar mit Zustand `ergebnis`; die Brücke „genau 0“ aus A834 ist abgerissen.
    # Abrissbedingung dieser Prüfung: keine, sie ist die Regel aus 04 §5 Z.92. Läufe in `wartend`
    # oder `laeuft` haben keinen.
    zustaende = list(
        Schrittlauf.objects.filter(aufgabe=a).values_list("nummer", "schritt", "art", "zustand")
    )
    nummern = {nr for nr, *_ in zustaende}
    assert set(je_lauf) <= nummern, (a.schritt, zustaende, sorted(je_lauf))
    for nr, schritt, _art, zustand in zustaende:
        bloecke = je_lauf.get(nr, [])
        if schritt == "chat:nachricht":
            assert not bloecke, (nr, bloecke)
        elif zustand in ENDZUSTAENDE:
            assert len(bloecke) == 1, (a.schritt, nr, schritt, zustand, bloecke, zustaende)
            assert (bloecke[0]["schritt"], bloecke[0]["zustand"]) == (schritt, zustand), bloecke
        elif zustand == "ergebnis":
            assert len(bloecke) == 1, (a.schritt, nr, schritt, zustand, bloecke, zustaende)
            assert (bloecke[0]["schritt"], bloecke[0]["zustand"]) == (schritt, zustand), bloecke
        else:
            assert not bloecke, (a.schritt, nr, schritt, zustand, bloecke)
    assert hinweise["chatverlauf"] == 1, (a.schritt, dict(hinweise))
    assert not ohne_lesbar, f"ohne lesbaren Teil: {ohne_lesbar}"
    if vollstaendig:
        assert set(FRUEHER_OHNE_LESBAR) <= mit_lauf, (sorted(mit_lauf), FRUEHER_OHNE_LESBAR)
    with leser(testwerte) as f:
        antwort = f.get(f"/repos/{_repo(projekt)}/issues/{a.issue_nr}/labels")
    assert antwort.status_code == 200, antwort.status_code
    schritte = {e["name"] for e in antwort.json() if str(e["name"]).startswith("schritt/")}
    assert schritte == {f"schritt/{a.schritt}"}, (a.schritt, schritte)
    return a


def _issue_text(testwerte: dict[str, Any], projekt: Projekt, nr: int | None) -> str:
    with leser(testwerte) as f:
        antwort = f.get(f"/repos/{_repo(projekt)}/issues/{nr}")
    assert antwort.status_code == 200, antwort.status_code
    return str(antwort.json()["body"] or "")


def _datei_anlegen(
    testwerte: dict[str, Any], projekt: Projekt, zweig: str, pfad: str, *, neuer_zweig: str = ""
) -> str:
    """Ein Commit über die Contents-API als bert (Basic), Rückgabe: seine Kennung. Mit
    `neuer_zweig` entsteht der Commit auf einem neuen Zweig, abgezweigt von `zweig`."""
    daten: dict[str, Any] = {
        "content": base64.b64encode(f"# {pfad}\nwert = 1\n".encode()).decode(),
        "message": f"e2e S02a: {pfad}",
        "branch": zweig,
    }
    if neuer_zweig:
        daten["new_branch"] = neuer_zweig
    with forgejo_als("bert", testwerte) as f:
        antwort = f.post(f"/repos/{_repo(projekt)}/contents/{pfad}", json=daten)
    assert antwort.status_code == 201, f"Datei anlegen: {antwort.status_code} {antwort.text[:300]}"
    return str(antwort.json()["commit"]["sha"])


@pytest.fixture
def fremde_zweige(werte: dict[str, Any]) -> Iterator[list[tuple[str, str]]]:  # noqa: F811
    """Zweige, die der Test für den Fall „fremder Zweig“ anlegt; danach gelöscht (nur im Test).
    Einträge: (Repo, Zweig)."""
    angelegt: list[tuple[str, str]] = []
    yield angelegt
    with forgejo_als("bert", werte) as f:
        for repo, zweig in angelegt:
            weg = f.delete(f"/repos/{repo}/branches/{zweig}")
            assert weg.status_code in (204, 404), weg.status_code


def _umsetzung_senden(client: Client, projekt: Projekt, a: Aufgabe, commit: str) -> Any:
    kennung = "umsetzung:hand"
    wert = {"zusammenfassung": ZUSAMMENFASSUNG, "commit": commit}
    daten: dict[str, Any] = dict(sf.formdaten(sf.formschema_fuer(kennung), wert))
    daten["erwartete_version"] = str(a.version)
    return client.post(f"/p/{projekt.kurz}/a/{a.pk}/schritt/{kennung}/hand/", daten)


def _am_feld_commit(antwort: Any, text: str) -> None:
    """Maske 12: 409, der Grund steht am Feld „Commit“, das Feld ist als ungültig markiert."""
    inhalt = antwort.content.decode()
    assert antwort.status_code == 409, (antwort.status_code, inhalt[-1500:])
    fehler = re.search(r'<p id="fehler-/commit">!([^<]*)</p>', inhalt)
    assert fehler is not None and text in html.unescape(fehler.group(1)), inhalt[-1500:]
    feld = re.search(r'<input[^>]*name="/commit"[^>]*>', inhalt)
    assert feld is not None, inhalt[-1500:]
    assert 'aria-invalid="true"' in feld.group(0), feld.group(0)
    assert 'aria-describedby="fehler-/commit"' in feld.group(0), feld.group(0)
    assert 'id="fehler-/zusammenfassung"' not in inhalt, "nur das Feld Commit ist falsch"


def test_S02a_hand_bis_umsetzung(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    fremde_zweige: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hand_bis_audit(tls_weiterleitung, werte, fremde_zweige, monkeypatch)


def hand_bis_audit(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    fremde_zweige: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    vorher: Callable[[Projekt], None] = lambda _p: None,
) -> tuple[Projekt, dict[str, Client], Aufgabe, ScheinUhr]:
    """S2 Teil a bis `audit`; `vorher` läuft nach dem Anlegen des Projekts (S2 ganz: Umgebungen).
    Gibt Projekt, Clients, Aufgabe und Uhr zurück."""
    # A811: S2 ist die Hauptkette von Hand (12 §4); die Planungsschritte ohne KI-Weg (Liste vor
    # B4c P3). Jobs und Seiten laufen im Testprozess und lesen die Liste zur Laufzeit.
    monkeypatch.setattr(platz, "KENNUNGEN", frozenset({"triage", "chat:entwurf"}))
    monkeypatch.setattr(platz, "MIT_UMSETZUNG", False)
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    vorher(projekt)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    bert, anna = clients["bert"], clients["anna"]
    uhr = ScheinUhr()
    instanzprofile_wie_nach_der_migration()

    # --- 0 chat: Neue Aufgabe als bert, Entwurf erzeugen, Annahme durch bert (A754) ---
    antwort = bert.post(
        f"/p/{projekt.kurz}/neu/", {"nachricht": "Die Begrüßung soll den Namen nennen."}
    )
    assert antwort.status_code == 302, antwort.status_code
    aufgabe_id = int(resolve(antwort["Location"]).kwargs["aufgabe_id"])
    a = Aufgabe.objects.get(pk=aufgabe_id)
    assert (a.schritt, a.issue_nr) == ("chat", None)
    antwort = bert.post(
        f"/p/{projekt.kurz}/a/{a.pk}/chat/",
        {"aktion": "entwurf", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.status_code
    jobs_abarbeiten()
    entwurf = Schrittlauf.objects.get(aufgabe=a, schritt="chat:entwurf", zustand="ergebnis")
    annehmen(clients, projekt, entwurf, "bert")
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)
    assert a.schritt == "triage" and a.issue_nr is not None and a.titel

    # --- 1 triage: Schein-KI, Annahme durch bert (A754) ---
    lauf = Schrittlauf.objects.get(aufgabe=a, schritt="triage", zustand="ergebnis")
    annehmen(clients, projekt, lauf, "bert")
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)

    # --- 2–6: Handformulare bis zur Freigabe; entscheidungen übergeht das Programm, nach der
    # Plankorrektur folgt der nächste Plan-Review (Planrunde), bis keiner mehr sperrt ---
    besucht: list[str] = []
    for _ in range(12):
        if a.schritt == "plan-freigabe":
            break
        besucht.append(a.schritt)
        hand_einreichen(bert, projekt, a, ausgabe=handausgabe(projekt, a))
        _nachziehen(projekt, uhr)
        a = _belegen(werte, projekt, aufgabe_id)
    else:
        raise AssertionError(f"plan-freigabe nicht erreicht: {besucht}")
    assert besucht[:4] == ["erkundung", "planentwurf", "plan-review", "plankorrektur"], besucht
    assert set(besucht) == {"erkundung", "planentwurf", "plan-review", "plankorrektur"}, besucht
    uebergangen = Schrittlauf.objects.filter(aufgabe=a, schritt="entscheidungen")
    assert uebergangen.exists() and all(
        (x.art, x.zustand) == ("uebersprungen", "angenommen") for x in uebergangen
    ), list(uebergangen.values_list("art", "zustand"))

    # --- 7 plan-freigabe: anna (Leitung) ---
    assert a.schritt == "plan-freigabe", a.schritt
    basis = f"/p/{projekt.kurz}/a/{a.pk}"
    antwort = anna.post(f"{basis}/schritt/plan-freigabe/", {"erwartete_version": str(a.version)})
    assert antwort.status_code == 302, antwort.status_code
    a.refresh_from_db()
    assert a.schritt == "umsetzung" and not a.basis_commit
    seite = bert.get(f"{basis}/schritt/umsetzung:hand/hand/")
    assert seite.status_code == 200 and "Zweig wird vorbereitet" in seite.content.decode()
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)
    text = _issue_text(werte, projekt, a.issue_nr)
    assert PLAN_ANFANG in text and PLAN_ENDE in text, text[:500]
    plan = text[text.index(PLAN_ANFANG) : text.index(PLAN_ENDE)]
    korrektur = (
        Schrittlauf.objects.filter(aufgabe=a, schritt="plankorrektur", zustand="angenommen")
        .order_by("-nummer")
        .first()
    )
    assert korrektur is not None and korrektur.ausgabe is not None
    # Der freigegebene Plan ist der der jüngsten Plankorrektur, und genau er steht im Plan-Bereich
    # (`ziel` allein unterscheidet die Beispielausgaben von planentwurf und plankorrektur nicht).
    assert a.plan == korrektur.ausgabe["plan"]
    assert plan_als_markdown(a.plan).strip() in plan, plan[:800]

    # --- 8 umsetzung: Zweig vorbereitet (Job, Push über die TLS-Weiterleitung) ---
    assert a.zweig and a.basis_commit, (a.zweig, a.basis_commit)
    with leser(werte) as f:
        zweig = f.get(f"/repos/{_repo(projekt)}/branches/{a.zweig}")
    assert zweig.status_code == 200, zweig.status_code
    assert zweig.json()["commit"]["id"] == a.basis_commit

    fremd = f"e2e-fremd-{uuid.uuid4().hex[:8]}"
    fremde_zweige.append((_repo(projekt), fremd))
    fremder = _datei_anlegen(werte, projekt, a.zweig, f"fremd/{fremd}.py", neuer_zweig=fremd)
    antwort = _umsetzung_senden(bert, projekt, a, fremder)
    _am_feld_commit(antwort, "liegt nicht auf dem Aufgabenzweig")
    _am_feld_commit(_umsetzung_senden(bert, projekt, a, "d" * 40), "gibt es nicht")
    a.refresh_from_db()
    assert a.schritt == "umsetzung" and a.kopf_commit != fremder

    commit = _datei_anlegen(werte, projekt, a.zweig, f"rechner/s02a_{uuid.uuid4().hex[:8]}.py")
    antwort = _umsetzung_senden(bert, projekt, a, commit)
    assert antwort.status_code == 302, antwort.content.decode()[-1500:]
    a.refresh_from_db()
    assert a.kopf_commit == commit
    hand = Schrittlauf.objects.get(aufgabe=a, schritt="umsetzung:hand")
    assert (hand.art, hand.zustand) == ("mensch", "angenommen")
    seite = bert.get(f"{basis}/lauf/{hand.nummer}/")
    # A1682: Der web-Prozess öffnet keinen Arbeitsplatz; der Vermerk sagt, dass Schritt 9 im
    # Worker prüft (er läuft unten durch).
    assert seite.status_code == 200 and 'id="vermerk-baustufe"' in seite.content.decode()
    assert "Schritt 9 prüft im Worker" in seite.content.decode()

    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id, vollstaendig=True)
    # Seit B5 läuft Schritt 9 als Programmlauf in der Sandbox durch; `audit` hat bis B6 keinen
    # KI-Weg und wartet. Am Ende steht jeder Lauf im Endzustand, für alle gilt die
    # Kommentarprüfung oben ohne Ausnahme.
    assert a.schritt == "audit", a.schritt
    pruefung = Schrittlauf.objects.get(aufgabe=a, schritt="pruefungen")
    assert (pruefung.art, pruefung.zustand) == ("programm", "angenommen"), pruefung.fehler
    offen = Schrittlauf.objects.filter(aufgabe=a).exclude(zustand__in=ENDZUSTAENDE)
    assert not offen.exists(), list(offen.values_list("schritt"))
    return projekt, clients, a, uhr


def _laufkommentar(lesbar: str, erwaehnung: str) -> str:
    return kommentar.erzeugen(
        kopf="### Schritt 1 · Triage · Runde 1 · angenommen",
        daten={"lauf": 2, "schritt": "triage"},
        lesbar=lesbar,
        ausgefuehrt="**Ausgeführt von:** KI (Profil `schreiber`, Modell `schein`)",
        erwaehnung=erwaehnung,
        link="https://schwabencode.example.org/p/x/a/1/lauf/2",
    )


def test_lesbarer_teil_ohne_erwaehnung() -> None:
    """A814: Die Erwähnung zählt nicht als lesbarer Teil. Ein Kommentar, der nur sie trägt, hat
    keinen; mit lesbarem Teil bleibt genau dieser übrig."""
    for erwaehnung in (
        "@bert: Bitte den Schritt bearbeiten.",
        "@anna @bert: Bitte freigeben.",
        "@bert",
    ):
        assert _lesbarer_teil(_laufkommentar("", erwaehnung)) == "", erwaehnung
        assert _lesbarer_teil(_laufkommentar("Text des Schritts.", erwaehnung)) == (
            "Text des Schritts."
        ), erwaehnung
    assert _lesbarer_teil(_laufkommentar("Text des Schritts.", "")) == "Text des Schritts."


@pytest.mark.parametrize(
    "erwaehnung",
    [
        "@bert",
        "@anna @bert",
        "@bert: Bitte den Schritt bearbeiten.",
        "@anna @bert: Bitte den Schritt bearbeiten. Bitte freigeben.",
        "@anna: Bitte das Ergebnis annehmen oder zurückweisen. Bitte Entscheidungen treffen.",
    ],
)
def test_lesbarer_teil_reine_erwaehnung_faellt_weg(erwaehnung: str) -> None:
    """Codex 10, A834, Form 1: Die reine Erwähnung in Produktform (Namen allein oder mit einer
    oder mehreren Aufforderungen aus `_AUFFORDERUNG`, wie `aufbereitung._erwaehnung` sie verbindet)
    ist kein lesbarer Teil."""
    assert _lesbarer_teil(_laufkommentar("", erwaehnung)) == "", erwaehnung


@pytest.mark.parametrize(
    "absatz",
    [
        "@bert: Der Aufrufer fehlt.",
        "@bert: Bitte den Schritt bearbeiten. Der Aufrufer fehlt.",
        "@bert: Bitte freigeben, sobald der Aufrufer da ist.",
    ],
)
def test_lesbarer_teil_text_in_erwaehnungsform_zaehlt(absatz: str) -> None:
    """Codex 10, A834, Form 2: „@bert: <Text>“ mit einem Text, der keine Aufforderung des Produkts
    ist, zählt als lesbar, allein und vor einer echten Erwähnung."""
    assert _lesbarer_teil(_laufkommentar(absatz, "")) == absatz
    assert _lesbarer_teil(_laufkommentar(absatz, "@anna: Bitte freigeben.")) == absatz


@pytest.mark.parametrize("kennung", FRUEHER_OHNE_LESBAR)
def test_lesbar_liefert_einen_teil_fuer_frueher_ueberbrueckte(kennung: str) -> None:
    """Umgedrehter Stolperdraht (A814, abgerissen mit A724): Für jede früher überbrückte Kennung
    liefert `kommentar.lesbar` einen Teil, für die Ausgabe, die S02a erzeugt (Beispielausgabe der
    Schein-KI). Fällt er wieder weg, wird dieser Test rot. Ohne e2e deckt das
    tests/kern/test_kommentar_lesbar_schritte.py ab."""
    ausgabe = beispielausgabe(kennung.replace(":", "-"))
    assert kommentar.lesbar(kennung, ausgabe).strip(), f"{kennung}: kein lesbarer Teil (A724)"
