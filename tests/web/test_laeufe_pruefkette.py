# SPDX-License-Identifier: EUPL-1.2
"""B6: die Prüfkette im Worker. Nach Schritt 9 laufen `audit:<ebene>` und `diff-review:<n>` als
KI-Unterläufe mit Quellen aus dem Spiegel (05 §10.10, §10.11), danach `befunde` als Programmlauf
mit Belegprüfung, Linsen und Abwägung (05 §10.12). Schein-KI, lokaler Arbeitsplatz."""

from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.laeufe import arbeitsplatz, bruecke, platz, programm, pruefkette
from schwabencode_web.projekte.models import Modellprofil
from tests.hilfen.web_seiten import angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit
from tests.web.handumsetzung_hilfen import Aufbau, aufbauen, zeile_von

pytestmark = [pytest.mark.db, pytest.mark.django_db, pytest.mark.arbeitsplatz]

GEHEIM = "wert-9f8e7d6c5b4a"  # ein bekannter Wert des Projekts, kein Muster


def test_positivliste_und_handkennungen_der_pruefkette() -> None:
    for k in ("audit:db", "audit:slop", "diff-review:1", "diff-review:2"):
        assert k in platz.KENNUNGEN and sf.ist_handkennung(k)
    for k in ("audit", "audit:xyz", "diff-review:3", "diff-review"):
        assert k not in platz.KENNUNGEN and not sf.ist_handkennung(k)
    assert sf.ist_handkennung("befunde") and "befunde" not in platz.KENNUNGEN


def _bis_audit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Aufbau:
    for profil in ("klein", "pruefer", "schreiber"):
        Modellprofil.objects.get_or_create(projekt=None, name=profil)
    u = aufbauen(
        monkeypatch,
        tmp_path,
        dateien={
            ".gitignore": "__pycache__/\n.pytest_cache/\n",
            "src/beispiel.py": "x = 1\n",
            "tests/test_beispiel.py": "def test_name():\n    assert True\n",
        },
    )
    neu = f'NAME = "{GEHEIM}"\n\ndef teilen(a, b):\n    return a // b\n'
    commit = u.commit_auf_dem_zweig("src/beispiel.py", neu)
    assert u.senden(commit).status_code == 302
    monkeypatch.setattr(
        arbeitsplatz,
        "fabriken",
        lambda _p: {"sandbox": lambda w: LokalArbeitsplatz(w.befehle, w.befehle.keys())},
    )
    x = m.Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt="pruefungen")
    programm.ausfuehren(x.pk)
    x.refresh_from_db()
    rot = [(p["name"], p["ausgabe"][-300:]) for p in x.ausgabe["pruefungen"] if not p["bestanden"]]
    assert x.zustand == "angenommen", rot
    assert isinstance(x.ausgabe["diff_zeilen"], int) and x.ausgabe["db_bezug"] is False
    assert zeile_von(u).schritt == "audit"
    return u


def _ki(u: Aufbau, schritt: str) -> m.Schrittlauf:
    x = m.Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt=schritt, art="ki")
    bruecke.lauf_starten_und_ausfuehren(x.pk)
    x.refresh_from_db()
    return x


def test_rohdaten_der_pruefkette_aus_dem_spiegel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Diff und Dateien vom Kopf, geschwärzt; Werkzeugtreffer nur beim Audit; keine Quelle aus
    dem Aufgabentext (blind, 05 §10.10)."""
    u = _bis_audit(monkeypatch, tmp_path)
    a = bruecke.DjangoSpeicher(u.b.projekt).aufgabe_lesen(u.aufgabe_id)
    roh = pruefkette.rohdaten(u.b.projekt, a, "audit:logik", (GEHEIM,))
    assert set(roh) == {"diff", "dateien_aus_diff", "konsumenten", "werkzeug_treffer"}
    text = str(roh)
    assert "teilen" in str(roh["diff"]) and GEHEIM not in text
    assert set(pruefkette.rohdaten(u.b.projekt, a, "diff-review:1", ())) == {
        "diff",
        "dateien_aus_diff",
        "konsumenten",
    }


def test_audit_diff_review_und_befunde_laufen_durch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    u = _bis_audit(monkeypatch, tmp_path)
    ebenen = sorted(
        m.Schrittlauf.objects.filter(
            aufgabe_id=u.aufgabe_id, schritt__startswith="audit:", art="ki"
        ).values_list("schritt", flat=True)
    )
    assert ebenen and all(platz.PRUEFKETTE.fullmatch(e) for e in ebenen)
    for e in ebenen:
        x = _ki(u, e)
        assert x.zustand == "angenommen", (e, x.zustand, x.fehler)
        paket = str(x.eingabe)
        assert "teilen" in paket
        assert zeile_von(u).titel not in paket  # blind: kein Aufgabentext (05 §10.10)
    assert zeile_von(u).schritt == "diff-review"
    x = _ki(u, "diff-review:1")
    assert x.zustand == "angenommen", (x.zustand, x.fehler)
    assert zeile_von(u).schritt == "befunde"
    b = m.Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt="befunde")
    assert (b.art, b.zustand) == ("programm", "wartend")
    # Eine Programmprüfung, deren Trefferzeile den bekannten Wert des Projekts trägt.
    erster = m.Befund.objects.filter(aufgabe_id=u.aufgabe_id).order_by("pk").first()
    assert erster is not None
    pruefung = {"art": "muster_vorhanden", "pfad": "src/beispiel.py", "muster": "NAME"}
    erster.beleg = {"pruefung": pruefung | {"erwartet": None}, "ergebnis": None}
    erster.save()
    # Der Wert gilt als Geheimnis einer Verbindung des Projekts (01 §8).
    monkeypatch.setattr(programm, "projektgeheimnisse", lambda _p: (GEHEIM,))
    programm.ausfuehren(b.pk)
    b.refresh_from_db()
    erster.refresh_from_db()
    assert erster.beleg["ergebnis"]["treffer"], erster.beleg
    assert GEHEIM not in str(b.ausgabe) and GEHEIM not in str(erster.beleg)
    assert b.zustand in ("ergebnis", "angenommen"), (b.zustand, b.fehler)
    stati = {e["fingerabdruck"]: e["status"] for e in b.ausgabe["befunde"]}
    gespeichert = {
        z.fingerabdruck: z.status for z in m.Befund.objects.filter(aufgabe_id=u.aufgabe_id)
    }
    assert stati and set(stati) <= set(gespeichert)


def test_audit_ueberspringen_nur_mit_recht_und_grund(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """03 §7: eine Audit-Ebene überspringt P+ mit Grund; E+ bekommt 403, ohne Grund 400."""
    u = _bis_audit(monkeypatch, tmp_path)
    a = zeile_von(u)
    assert not a.sperrliste, a.sperrliste
    url = f"/p/{u.b.projekt.kurz}/a/{u.aufgabe_id}/schritt/ueberspringen/"
    daten = {"grund": "Ebene hier ohne Bezug", "erwartete_version": str(a.version)}
    assert angemeldet(u.b.nutzer("entwickler")).post(url, daten).status_code == 403
    leitung = angemeldet(u.b.nutzer("leitung"))
    assert leitung.post(url, daten | {"grund": " "}).status_code == 400
    assert zeile_von(u).version == a.version
    antwort = leitung.post(url, daten | {"kennung": "audit:logik"})
    assert antwort.status_code == 302, antwort.content.decode()[-400:]
    laeufe = m.Schrittlauf.objects.filter(
        aufgabe_id=u.aufgabe_id, schritt="audit:logik", runde=a.durchgang
    ).values_list("art", "zustand")
    assert ("uebersprungen", "angenommen") in set(laeufe), list(laeufe)


def test_handformular_der_pruefkette_ohne_vorhandene_unterlaeufe(
    db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ohne KI-Weg legt der Kern keine Unterläufe an; der Verweis „Von Hand“ nennt trotzdem den
    ersten erwarteten Unterlauf (aus `erwartet`, nicht aus vorhandenen Läufen)."""
    b = bereit(monkeypatch)
    a = aufgabe(b, "audit")
    zeile = m.Aufgabe.objects.get(pk=a.id)
    assert not m.Schrittlauf.objects.filter(aufgabe=zeile, schritt__startswith="audit:").exists()
    url = sf.hand_url(b.nutzer("entwickler"), b.projekt, zeile, aktiver_lauf=False)
    # Ohne Lauf `pruefungen` gilt die Vorgabe für `db_bezug`: die erste Ebene ist `db`.
    assert url == f"/p/{b.projekt.kurz}/a/{a.id}/schritt/audit:db/hand/", url
