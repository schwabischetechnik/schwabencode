# SPDX-License-Identifier: EUPL-1.2
"""Tabelle 04 §9 „Beobachtung → Reaktion“ als Testfälle: je Zeile der Spezifikation ein Fall
`zNN-…`, dazu Grenzfälle. Geprüft wird die reine Funktion `forgejo.abgleich_reaktionen`."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from schwabencode_kern import forgejo
from schwabencode_kern.forgejo import (
    AbgleichEingabe,
    AufgabeStand,
    EpicStand,
    EreignisReaktion,
    GelesenerKommentar,
    GelesenerPR,
    GelesenesIssue,
    IssueNrReaktion,
    KommentarIdReaktion,
    LaufKommentar,
    NotizReaktion,
    OutboxReaktion,
)
from schwabencode_kern.kommentar import maschinenblock
from tests.hilfen.spec_tabelle import Zeile, faelle, zeilen

DATEI = "04-forgejo.md"
UEBERSCHRIFT = "## 9. Abgleich"
JETZT = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
BOT = "schwabencode-bot"

KOPF = '<!-- schwabencode:aufgabe {"v":1,"aufgabe":1,"kette":"haupt"} -->'
PLAN = (
    "<!-- schwabencode:plan:anfang -->\nNoch kein freigegebener Plan.\n"
    "<!-- schwabencode:plan:ende -->"
)
SOLL_TEXT = f"{KOPF}\n\n## Ausgangslage\n\nText\n\n{PLAN}"
SOLL_ETIKETTEN = frozenset({"schwabencode", "kette/haupt", "schritt/umsetzung", "klasse/normal"})

AUFGABE = AufgabeStand(
    id=1,
    issue_nr=12,
    zustand="aktiv",
    schritt="umsetzung",
    soll_etiketten=SOLL_ETIKETTEN,
    soll_beschreibung=SOLL_TEXT,
)
ISSUE = GelesenesIssue(nr=12, offen=True, etiketten=SOLL_ETIKETTEN, text=SOLL_TEXT)


def _eingabe(
    *,
    aufgaben: tuple[AufgabeStand, ...] = (AUFGABE,),
    issues: tuple[GelesenesIssue, ...] = (),
    kommentare: tuple[GelesenerKommentar, ...] = (),
    prs: tuple[GelesenerPR, ...] = (),
    epics: tuple[EpicStand, ...] = (),
    notizen: dict[int, str] | None = None,
) -> AbgleichEingabe:
    return AbgleichEingabe(
        jetzt=JETZT,
        bot_name=BOT,
        aufgaben=aufgaben,
        epics=epics,
        notizen=notizen or {},
        issues=issues,
        kommentare=kommentare,
        prs=prs,
    )


def _reaktionen(**kw: Any) -> list[forgejo.Reaktion]:
    return forgejo.abgleich_reaktionen(_eingabe(**kw))


def test_tabelle_hat_elf_zeilen() -> None:
    assert len(zeilen(DATEI, UEBERSCHRIFT)) == 11


def test_ohne_abweichung_keine_reaktion() -> None:
    assert _reaktionen(issues=(ISSUE,)) == []


@pytest.mark.parametrize("zeile", faelle(DATEI, UEBERSCHRIFT))
def test_zeile(zeile: Zeile) -> None:
    nr = zeile.nr
    if nr == 1:  # Etiketten weichen ab: Soll setzen, fremde bleiben, ein Hinweis
        ist = (SOLL_ETIKETTEN - {"klasse/normal"}) | {"klasse/gross", "bug"}
        r = _reaktionen(issues=(replace(ISSUE, etiketten=ist),))
        assert r == [
            OutboxReaktion(
                1, "etiketten_setzen", {"etiketten": sorted(SOLL_ETIKETTEN | {"bug"})}, "etiketten"
            ),
            OutboxReaktion(
                1,
                "kommentar_anlegen",
                {
                    "text": forgejo.HINWEIS_ETIKETTEN
                    + "\n\n"
                    + maschinenblock({"hinweis": "etiketten", "von": "", "grund": ""})
                },
                "etiketten-hinweis",
            ),
        ]
    elif nr == 2:  # Issue geschlossen, Aufgabe aktiv
        r = _reaktionen(issues=(replace(ISSUE, offen=False),))
        assert r == [EreignisReaktion(1, "issue_geschlossen", {})]
    elif nr == 3:  # Issue offen, Aufgabe beendet: Notiz und Hinweis, Issue bleibt offen
        for zustand in ("abgeschlossen", "abgebrochen"):
            a = replace(AUFGABE, zustand=zustand)
            r = _reaktionen(aufgaben=(a,), issues=(ISSUE,))
            assert r == [
                NotizReaktion(1, None, "", forgejo.NOTIZ_BEENDET_OFFEN),
                OutboxReaktion(
                    1,
                    "kommentar_anlegen",
                    {
                        "text": forgejo.HINWEIS_BEENDET
                        + "\n\n"
                        + maschinenblock({"hinweis": "beendet", "von": "", "grund": ""})
                    },
                    "beendet-hinweis",
                ),
            ]
    elif nr == 4:  # Kommentar eines Menschen: Notiz anlegen oder aktualisieren
        k = GelesenerKommentar(id=501, issue_nr=12, autor="anna", text="Bitte auch X prüfen")
        assert _reaktionen(issues=(ISSUE,), kommentare=(k,)) == [
            NotizReaktion(1, 501, "anna", "Bitte auch X prüfen")
        ]
        geaendert = _reaktionen(kommentare=(k,), notizen={501: "alt"})
        assert geaendert == [NotizReaktion(1, 501, "anna", "Bitte auch X prüfen")]
        assert _reaktionen(kommentare=(k,), notizen={501: "Bitte auch X prüfen"}) == []
    elif nr == 5:  # Kommentar eines Laufs von anderen geändert: Soll zurückschreiben
        a = replace(AUFGABE, laufkommentare={700: LaufKommentar(lauf_id=33, soll="Soll-Text")})
        k = GelesenerKommentar(id=700, issue_nr=12, autor=BOT, text="geändert")
        assert _reaktionen(aufgaben=(a,), kommentare=(k,)) == [
            OutboxReaktion(
                1, "kommentar_aendern", {"text": "Soll-Text"}, "kommentar:700", lauf_id=33
            )
        ]
        assert _reaktionen(aufgaben=(a,), kommentare=(replace(k, text="Soll-Text"),)) == []
    elif nr == 6:  # Plan-Bereich oder erste Zeile weicht ab; Text außerhalb der Marken bleibt
        fremder_kopf = '<!-- schwabencode:aufgabe {"v":1,"aufgabe":2,"kette":"haupt"} -->'
        ist = SOLL_TEXT.replace(KOPF, fremder_kopf).replace("Noch kein", "Fremder")
        ist = ist.replace("Text", "Neuer Text von Hand")
        r = _reaktionen(issues=(replace(ISSUE, text=ist),))
        erwartet = f"{KOPF}\n\n## Ausgangslage\n\nNeuer Text von Hand\n\n{PLAN}"
        assert r == [OutboxReaktion(1, "issue_aendern", {"text": erwartet}, "beschreibung")]
    elif nr == 7:  # PR gemergt
        a = replace(AUFGABE, pr_nr=5, schritt="pull-request")
        pr = GelesenerPR(
            nr=5, aufgabe_id=1, offen=False, gemergt=True, merge_commit="abc", kopf="k1"
        )
        assert _reaktionen(aufgaben=(a,), prs=(pr,)) == [
            EreignisReaktion(1, "pr_gemergt", {"merge_commit_sha": "abc", "kopf": "k1", "pr_nr": 5})
        ]
    elif nr == 8:  # PR geschlossen ohne Merge
        a = replace(AUFGABE, pr_nr=5, schritt="pull-request")
        pr = GelesenerPR(nr=5, aufgabe_id=1, offen=False, gemergt=False, merge_commit="", kopf="k1")
        # A1005 (Codex 4f19f22 3): auch die Schließung trägt die Nummer, unter der gelesen wurde.
        assert _reaktionen(aufgaben=(a,), prs=(pr,)) == [
            EreignisReaktion(1, "pr_geschlossen", {"pr_nr": 5})
        ]
    elif nr == 9:  # PR-Kopf weicht ab, nur im Schritt pull-request
        a = replace(AUFGABE, pr_nr=5, schritt="pull-request", kopf_commit="k1")
        pr = GelesenerPR(nr=5, aufgabe_id=1, offen=True, gemergt=False, merge_commit="", kopf="k2")
        assert _reaktionen(aufgaben=(a,), prs=(pr,)) == [
            EreignisReaktion(1, "pr_kopf_geaendert", {"kopf": "k2", "pr_nr": 5})
        ]
        b = replace(a, schritt="diff-review")
        assert _reaktionen(aufgaben=(b,), prs=(pr,)) == []
    elif nr == 10:  # Marke schwabencode:aufgabe, Aufgabe ohne issue_nr
        a = replace(AUFGABE, issue_nr=None)
        assert _reaktionen(aufgaben=(a,), issues=(replace(ISSUE, nr=40),)) == [
            IssueNrReaktion(40, aufgabe_id=1)
        ]
    elif nr == 11:  # Marke schwabencode:epic, Epic ohne issue_nr
        text = '<!-- schwabencode:epic {"v":1,"epic":3} -->\n\nListe'
        epic_issue = GelesenesIssue(
            nr=41, offen=True, etiketten=frozenset({"schwabencode"}), text=text
        )
        assert _reaktionen(epics=(EpicStand(3, None),), issues=(epic_issue,)) == [
            IssueNrReaktion(41, epic_id=3)
        ]
        assert _reaktionen(epics=(EpicStand(3, 41),), issues=(epic_issue,)) == []
    else:
        pytest.fail(f"Zeile {nr} ohne Fall")


# --- Grenzfälle -------------------------------------------------------------------------------


def test_etiketten_hinweis_hoechstens_einmal_je_stunde() -> None:
    ist = replace(ISSUE, etiketten=SOLL_ETIKETTEN - {"klasse/normal"})
    vor_kurzem = replace(AUFGABE, etiketten_hinweis_am=JETZT - timedelta(minutes=59))
    r = _reaktionen(aufgaben=(vor_kurzem,), issues=(ist,))
    assert [x.art for x in r if isinstance(x, OutboxReaktion)] == ["etiketten"]
    vor_einer_stunde = replace(AUFGABE, etiketten_hinweis_am=JETZT - timedelta(hours=1))
    r = _reaktionen(aufgaben=(vor_einer_stunde,), issues=(ist,))
    assert [x.art for x in r if isinstance(x, OutboxReaktion)] == ["etiketten", "etiketten-hinweis"]


def test_nur_fremde_etiketten_geaendert_ist_keine_abweichung() -> None:
    assert _reaktionen(issues=(replace(ISSUE, etiketten=SOLL_ETIKETTEN | {"bug"}),)) == []


def test_unbekanntes_schritt_etikett_gehoert_den_menschen() -> None:
    """Nur die Etiketten der Tabelle 04 §3 führt die Anwendung, `schritt/foo` ist keines."""
    assert _reaktionen(issues=(replace(ISSUE, etiketten=SOLL_ETIKETTEN | {"schritt/foo"}),)) == []


def test_ohne_soll_wird_nicht_verglichen() -> None:
    """Soll `None`: Die letzte Zeile ist noch unterwegs oder es gibt keine (A425)."""
    a = replace(AUFGABE, soll_etiketten=None, soll_beschreibung=None)
    i = replace(ISSUE, etiketten=frozenset({"schwabencode"}), text="anders")
    assert _reaktionen(aufgaben=(a,), issues=(i,)) == []


def test_beendet_hinweis_nur_einmal() -> None:
    a = replace(AUFGABE, zustand="abgeschlossen", beendet_hinweis=True)
    assert _reaktionen(aufgaben=(a,), issues=(ISSUE,)) == []


def test_geschlossenes_issue_einer_pausierten_aufgabe_ist_kein_ereignis() -> None:
    a = replace(AUFGABE, zustand="pausiert")
    assert _reaktionen(aufgaben=(a,), issues=(replace(ISSUE, offen=False),)) == []


@pytest.mark.parametrize(("offen", "erwartet"), [(True, []), (False, ["issue_geschlossen"])])
def test_geschlossenes_issue_mit_offenem_wiederoeffnen(offen: bool, erwartet: list[str]) -> None:
    """Punkt 4 (A712, ABWEICHUNG von 04 §9): Nach `fortsetzen` steht `issue_oeffnen` noch in der
    Outbox. Solange es offen ist, pausiert ein geschlossenes Issue die Aufgabe nicht wieder."""
    a = replace(AUFGABE, issue_oeffnen_offen=offen)
    r = _reaktionen(aufgaben=(a,), issues=(replace(ISSUE, offen=False),))
    assert [x.ereignis for x in r if isinstance(x, EreignisReaktion)] == erwartet


def test_hinweis_kommentare_des_bots_werden_nicht_verglichen_und_keine_notiz() -> None:
    text = "Hinweis\n\n" + maschinenblock({"hinweis": "pausiert", "von": "anna", "grund": ""})
    k = GelesenerKommentar(id=800, issue_nr=12, autor=BOT, text=text)
    assert _reaktionen(kommentare=(k,)) == []


def test_kommentar_an_fremdem_issue_wird_uebergangen() -> None:
    k = GelesenerKommentar(id=900, issue_nr=99, autor="anna", text="x")
    assert _reaktionen(kommentare=(k,)) == []


def test_verlorene_antwort_aelterer_kommentar_gilt() -> None:
    """04 §6: zwei Kommentare desselben Laufs, der ältere wird `kommentar_id` des Laufs."""
    a = replace(AUFGABE, laeufe_ohne_kommentar={4: 33})
    block = maschinenblock({"lauf": 4, "schritt": "triage", "zustand": "angenommen"})
    k1 = GelesenerKommentar(id=610, issue_nr=12, autor=BOT, text="A\n\n" + block)
    k2 = GelesenerKommentar(id=605, issue_nr=12, autor=BOT, text="A\n\n" + block)
    assert _reaktionen(aufgaben=(a,), kommentare=(k1, k2)) == [KommentarIdReaktion(33, 605)]


def test_verlorene_antwort_aelterer_gilt_auch_bei_gesetzter_kommentar_id() -> None:
    """04 §6, Pflichtpunkt des Leitstands: Die Wiederholung hat schon den jüngeren Kommentar als
    `kommentar_id` gesetzt. Der ältere gilt trotzdem; der jüngere bleibt unverändert stehen, auch
    wenn sein Text vom Soll abweicht (kein `kommentar_aendern` an ihm)."""
    block = maschinenblock({"lauf": 4, "schritt": "triage", "zustand": "angenommen"})
    a = replace(
        AUFGABE,
        laufkommentare={902: LaufKommentar(33, "Soll\n\n" + block)},
        lauf_kommentare={4: (33, 902)},
    )
    aelter = GelesenerKommentar(id=901, issue_nr=12, autor=BOT, text="Soll\n\n" + block)
    juenger = GelesenerKommentar(id=902, issue_nr=12, autor=BOT, text="anders\n\n" + block)
    assert _reaktionen(aufgaben=(a,), kommentare=(juenger, aelter)) == [
        KommentarIdReaktion(33, 901)
    ]


def test_juengerer_kommentar_desselben_laufs_ersetzt_den_aelteren_nicht() -> None:
    block = maschinenblock({"lauf": 4, "schritt": "triage", "zustand": "angenommen"})
    a = replace(
        AUFGABE,
        laufkommentare={901: LaufKommentar(33, "Soll\n\n" + block)},
        lauf_kommentare={4: (33, 901)},
    )
    aelter = GelesenerKommentar(id=901, issue_nr=12, autor=BOT, text="Soll\n\n" + block)
    juenger = GelesenerKommentar(id=902, issue_nr=12, autor=BOT, text="anders\n\n" + block)
    assert _reaktionen(aufgaben=(a,), kommentare=(aelter, juenger)) == []


def test_marke_eines_issues_mit_vergebener_nummer_wird_nicht_zugeordnet() -> None:
    a = replace(AUFGABE, issue_nr=12)
    assert _reaktionen(aufgaben=(a,), issues=(ISSUE,)) == []


@pytest.mark.parametrize(
    ("text", "erwartet"),
    [
        (KOPF + "\nRest", ("aufgabe", 1)),
        ('<!-- schwabencode:epic {"v":1,"epic":3} -->', ("epic", 3)),
        ("Kein Kopf\n" + KOPF, None),
        ('<!-- schwabencode:aufgabe {"v":1,"aufgabe":"x"} -->', None),
        ("<!-- schwabencode:aufgabe kaputt -->", None),
        ("", None),
    ],
)
def test_marke_lesen(text: str, erwartet: tuple[str, int] | None) -> None:
    assert forgejo.marke_lesen(text) == erwartet


def test_marke_schreiben_wie_04_paragraf_4() -> None:
    assert forgejo.marke_schreiben("aufgabe", 42, "haupt") == (
        '<!-- schwabencode:aufgabe {"v":1,"aufgabe":42,"kette":"haupt"} -->'
    )
    assert forgejo.marke_schreiben("epic", 3) == '<!-- schwabencode:epic {"v":1,"epic":3} -->'
    assert forgejo.marke_lesen(forgejo.marke_schreiben("aufgabe", 7, "fehler")) == ("aufgabe", 7)


_AM = "2026-12-15T12:00:00.000001+00:00"


@pytest.mark.parametrize(
    ("text", "erwartet"),
    [
        (f'<!-- schwabencode:zeile {{"v":1,"zeile":42,"am":"{_AM}"}} -->\nRest', (42, _AM)),
        (f'  <!-- schwabencode:zeile {{"v":1,"zeile":42,"am":"{_AM}"}} -->  ', (42, _AM)),
        (f'Rest\n<!-- schwabencode:zeile {{"v":1,"zeile":42,"am":"{_AM}"}} -->', None),
        ('<!-- schwabencode:zeile {"v":1,"zeile":42} -->', None),
        ('<!-- schwabencode:zeile {"v":1,"zeile":42,"am":""} -->', None),
        (f'<!-- schwabencode:zeile {{"v":1,"zeile":true,"am":"{_AM}"}} -->', None),
        (f'<!-- schwabencode:zeile {{"v":1,"zeile":"42","am":"{_AM}"}} -->', None),
        ("<!-- schwabencode:zeile [42] -->", None),
        ("<!-- schwabencode:zeile kaputt -->", None),
        (KOPF, None),
        ("", None),
    ],
)
def test_zeilenmarke_lesen(text: str, erwartet: tuple[int, str] | None) -> None:
    """A1001: die Marke der Outbox-Zeile, nur in der ersten Zeile, mit ganzer Zahl und Zeit."""
    assert forgejo.zeilenmarke_lesen(text) == erwartet


def test_zeilenmarke_schreiben_und_lesen() -> None:
    marke = forgejo.zeilenmarke_schreiben(7, _AM)
    assert marke == f'<!-- schwabencode:zeile {{"v":1,"zeile":7,"am":"{_AM}"}} -->'
    assert forgejo.zeilenmarke_lesen(marke + "\nText") == (7, _AM)
    assert forgejo.marke_lesen(marke) is None  # keine Verwechslung mit der Issue-Marke


def test_beschreibung_ohne_marken_verliert_keinen_text_von_hand() -> None:
    """A426: Eine erste Zeile ohne Marke `schwabencode:` gehört einem Menschen und bleibt stehen;
    die Soll-Zeile kommt davor, der fehlende Plan-Bereich ans Ende."""
    ist = "Nur Text von Hand"
    neu = forgejo.beschreibung_wiederherstellen(ist, SOLL_TEXT)
    assert neu == f"{KOPF}\nNur Text von Hand\n\n{PLAN}"
    assert forgejo.beschreibung_wiederherstellen(neu, SOLL_TEXT) == neu
    assert not forgejo.beschreibung_weicht_ab(neu, SOLL_TEXT)
