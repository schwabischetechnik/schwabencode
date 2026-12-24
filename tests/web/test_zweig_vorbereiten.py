"""Job `zweig_vorbereiten` (03 Z.122, 00 Z.72, A692, A696).

Die Plan-Freigabe reiht ihn in derselben Transaktion ein. Er aktualisiert den Spiegel, setzt
`basis_commit` auf den Kopf des Hauptzweigs (ein gesetzter bleibt), legt den Arbeitszweig an,
lädt ihn hoch und meldet `Dienst.zweig_vorbereitet`. git-Netzzugriffe laufen in
`Forgejo.git_zugriff` (04 Z.146). Das Handformular der Umsetzung zeigt Zweig und Commit, bis
dahin „Zweig wird vorbereitet“.
"""

import subprocess
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from django.db import transaction
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern import forgejo, git
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import tasks, zweig
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo import dienste
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen.ausgabe import voll
from tests.hilfen.forgejo_schein import ScheinForgejo
from tests.hilfen.spiegel import Ursprung, git_text, ursprung_anlegen
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_forgejo import forgejo_verbindung
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, name, senden, text, version, zeile

pytestmark = pytest.mark.db

JOB = "aufgaben.zweig_vorbereiten"
FREIGEBEN = {"entscheidung": "freigeben", "grund": None, "plan": None}


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch, forgejo=forgejo_verbindung())


def _vor_der_freigabe(b: Besetzung) -> KernAufgabe:
    entwurf = voll("planentwurf")
    a = aufgabe(b, "plan-freigabe", plan_runde=1, plan_entwurf=entwurf)
    lauf(b, a, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=entwurf)
    lauf(b, a, "plan-review", LaufZustand.ANGENOMMEN, ausgabe=voll("plan-review"))
    return a


def _freigeben(b: Besetzung, a: KernAufgabe) -> None:
    ak = akteur(b.nutzer("leitung"), b.projekt)
    dienst_fuer(b.projekt).handergebnis(
        ak, a.id, FREIGEBEN, name(b, "leitung"), erwartete_version=version(a)
    )


def _jobs(aufgabe_id: int) -> list[ProcrastinateJob]:
    return list(ProcrastinateJob.objects.filter(task_name=JOB, args={"aufgabe_id": aufgabe_id}))


# --- Einreihen in der Freigabe -----------------------------------------------------------------


def test_plan_freigabe_ueber_die_seite_reiht_den_job_ein(b: Besetzung) -> None:
    a = _vor_der_freigabe(b)
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/plan-freigabe/"
    daten = {"erwartete_version": version(a), "aktion": "freigeben"}
    antwort = senden(b, "leitung", adresse, daten)
    assert antwort.status_code == 302, text(antwort)
    assert zeile(a).schritt == "umsetzung" and zeile(a).zweig
    jobs = _jobs(a.id)
    assert len(jobs) == 1 and jobs[0].status == "todo" and jobs[0].queue_name == "standard"


def _vor_der_fixfreigabe(b: Besetzung) -> tuple[KernAufgabe, str]:
    a = aufgabe(b, "f-freigabe", kette="fehler")
    lauf(b, a, "f-ursache", LaufZustand.ANGENOMMEN, ausgabe=voll("f-ursache"))
    lauf(b, a, "f-wege", LaufZustand.ANGENOMMEN, ausgabe=voll("f-wege"))
    validiert = voll("f-validieren")
    lauf(b, a, "f-validieren", LaufZustand.ANGENOMMEN, ausgabe=validiert)
    return a, str(validiert["validierungen"][0]["art"])


def test_f_freigabe_reiht_den_job_ein(b: Besetzung) -> None:
    """03 Z.146: Auch die Fixplan-Freigabe der Fehlerkette setzt `zweig` und reiht den Job ein
    (A692). Die gemeinsame Transaktion belegt der Test darunter."""
    a, weg = _vor_der_fixfreigabe(b)
    assert _jobs(a.id) == [] and not zeile(a).zweig
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/f-freigabe/"
    daten = {"erwartete_version": version(a), "aktion": "freigeben", "weg": weg}
    antwort = senden(b, "leitung", adresse, daten)
    assert antwort.status_code == 302, text(antwort)
    assert zeile(a).schritt == "umsetzung" and zeile(a).zweig
    jobs = _jobs(a.id)
    assert len(jobs) == 1 and jobs[0].status == "todo" and jobs[0].queue_name == "standard"


@pytest.mark.parametrize("schritt", ["plan-freigabe", "f-freigabe"])
def test_job_entsteht_in_der_transaktion_der_freigabe(b: Besetzung, schritt: str) -> None:
    if schritt == "plan-freigabe":
        a, ausgabe = _vor_der_freigabe(b), FREIGEBEN
    else:
        a, weg = _vor_der_fixfreigabe(b)
        ausgabe = FREIGEBEN | {"weg": weg}
    ak = akteur(b.nutzer("leitung"), b.projekt)
    with pytest.raises(RuntimeError), transaction.atomic():
        dienst_fuer(b.projekt).handergebnis(
            ak, a.id, ausgabe, name(b, "leitung"), erwartete_version=version(a)
        )
        assert len(_jobs(a.id)) == 1 and zeile(a).zweig
        raise RuntimeError("danach scheitert die Transaktion")
    assert _jobs(a.id) == []
    assert zeile(a).schritt == schritt and not zeile(a).zweig


def test_nur_beim_ersten_setzen_von_zweig(b: Besetzung) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    tasks.app.job_manager.cancel_job_by_id(_jobs(a.id)[0].id)
    # Ein weiteres Speichern derselben Aufgabe (anderes Feld) reiht nichts neu ein.
    z = zeile(a)
    speicher = dienst_fuer(b.projekt).s
    speicher.aufgabe_speichern(replace(speicher.aufgabe_lesen(z.pk), titel="Neuer Titel"))
    assert zeile(a).titel == "Neuer Titel"
    assert len(_jobs(a.id)) == 1


# --- Der Job -----------------------------------------------------------------------------------


@pytest.fixture
def ursprung(b: Besetzung, tmp_path: Path) -> Ursprung:
    return ursprung_anlegen(tmp_path, projekt_id=b.projekt.kurz)


def _git_tore(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """Zeichnet auf, welche git-Funktion in `Forgejo.git_zugriff` lief."""
    original = forgejo.Forgejo.git_zugriff
    tore: list[tuple[str, Any]] = []

    def zugriff(self: forgejo.Forgejo, aufruf: Any, ablehnung: Any = ()) -> Any:
        tore.append((aufruf.__name__, ablehnung))
        return original(self, aufruf, ablehnung)

    monkeypatch.setattr(forgejo.Forgejo, "git_zugriff", zugriff)
    return tore


def _vorbereiten(b: Besetzung, ursprung: Ursprung, aufgabe_id: int) -> None:
    zweig.vorbereiten(
        aufgabe_id,
        zugang_fuer=lambda _projekt: ursprung.zugang,
        forgejo_fuer=partial(
            dienste.forgejo_fuer, uhr=FestUhr(), transport=ScheinForgejo().transport()
        ),
    )


def _fern(ursprung: Ursprung, ref: str) -> str:
    return git_text(ursprung.ordner / "forgejo" / "besitzer" / "repo.git", "rev-parse", ref)


def test_job_legt_den_zweig_an_laedt_ihn_hoch_und_meldet(
    b: Besetzung, ursprung: Ursprung, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    tore = _git_tore(monkeypatch)
    _vorbereiten(b, ursprung, a.id)
    z = zeile(a)
    kopf = _fern(ursprung, "refs/heads/main")
    assert z.basis_commit == kopf
    assert _fern(ursprung, f"refs/heads/{z.zweig}") == kopf
    assert [name for name, _ in tore] == ["spiegel_aktualisieren", "hochladen"]
    assert all(ablehnung == (git.GitAblehnung,) for _, ablehnung in tore)


def test_zweiter_lauf_aendert_nichts_und_basis_bleibt(b: Besetzung, ursprung: Ursprung) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    _vorbereiten(b, ursprung, a.id)
    vorher = zeile(a)
    ursprung.commit("NEU.md", "main ist weiter\n")
    _vorbereiten(b, ursprung, a.id)
    nachher = zeile(a)
    assert nachher.basis_commit == vorher.basis_commit
    assert nachher.version == vorher.version
    assert _fern(ursprung, f"refs/heads/{nachher.zweig}") == vorher.basis_commit


def test_vorhandener_zweig_bleibt_basis_wenn_main_weiterrueckt(
    b: Besetzung, ursprung: Ursprung
) -> None:
    """Ein früherer Versuch legte den Zweig an und scheiterte vor der Meldung; main rückte
    weiter. Basis ist der Kopf des Zweigs, nicht der neue Kopf von main (sonst zeigte der Diff
    die main-Änderungen als zurückgenommen)."""
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    z = zeile(a)
    alt = _fern(ursprung, "refs/heads/main")
    git.zweig_anlegen(ursprung.zugang, z.zweig, alt)
    neu = ursprung.commit("NEU.md", "main ist weiter\n")
    assert neu != alt
    _vorbereiten(b, ursprung, a.id)
    assert zeile(a).basis_commit == alt
    assert _fern(ursprung, f"refs/heads/{z.zweig}") == alt


def test_job_sperrt_den_spiegel_des_projekts_und_wiederholt_voruebergehendes(
    b: Besetzung,
) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    job = _jobs(a.id)[0]
    assert job.lock == f"spiegel-{b.projekt.pk}"
    assert job.queueing_lock == f"zweig-vorbereiten-{a.id}"
    wiederholung = tasks.WIEDERHOLUNG
    assert wiederholung.max_attempts and wiederholung.max_attempts > 1
    assert set(wiederholung.retry_exceptions or ()) == {
        git.GitFehler,
        forgejo.Voruebergehend,
        forgejo.Gesperrt,
    }
    assert not issubclass(forgejo.Abgelehnt, tuple(wiederholung.retry_exceptions or ()))


def test_beendete_aufgabe_ohne_wirkung(b: Besetzung, ursprung: Ursprung) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    m.Aufgabe.objects.filter(pk=a.id).update(zustand="abgebrochen")
    _vorbereiten(b, ursprung, a.id)
    assert not zeile(a).basis_commit
    with pytest.raises(subprocess.CalledProcessError):  # nichts hochgeladen
        _fern(ursprung, f"refs/heads/{zeile(a).zweig}")


def test_fehlender_hauptzweig_wird_stoerung_der_projekt_admins(
    b: Besetzung, ursprung: Ursprung
) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    b.projekt.hauptzweig = "trunk"
    b.projekt.save(update_fields=["hauptzweig"])
    with pytest.raises(git.GitFehler, match="Hauptzweig trunk fehlt in Forgejo"):
        _vorbereiten(b, ursprung, a.id)
    stoerung = Benachrichtigung.objects.get(nutzer=b.nutzer("admin"), ereignis="stoerung")
    assert f"Arbeitszweig für Aufgabe #{a.id} nicht vorbereitet" in stoerung.text
    assert "Hauptzweig trunk fehlt in Forgejo" in stoerung.text
    assert not zeile(a).basis_commit


# --- Anzeige im Handformular -------------------------------------------------------------------


def test_handformular_zeigt_zweig_wird_vorbereitet_und_danach_den_commit(
    b: Besetzung, ursprung: Ursprung
) -> None:
    a = _vor_der_freigabe(b)
    _freigeben(b, a)
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/umsetzung:hand/hand/"
    client = angemeldet(b.nutzer("entwickler"))
    inhalt = text(client.get(adresse))
    assert "Zweig wird vorbereitet" in inhalt and zeile(a).zweig in inhalt
    _vorbereiten(b, ursprung, a.id)
    inhalt = text(client.get(adresse))
    assert "Zweig wird vorbereitet" not in inhalt
    assert zeile(a).zweig in inhalt and zeile(a).basis_commit in inhalt
