# SPDX-License-Identifier: EUPL-1.2
"""Aufbau für die Tests der Umsetzung von Hand (A293, Plan W5c-2 §2.4, §11.2).

Ein `file://`-Ursprung mit `projekt.toml` auf `main`, eine Aufgabe nach der Plan-Freigabe mit
vorbereitetem Zweig (Job `zweig_vorbereiten`) und das Handformular `umsetzung:hand`. Zugang und
Forgejo von `aufgaben.handumsetzung` sind durch den Ursprung und einen Schein-Forgejo ersetzt.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from django.http import HttpResponse

from schwabencode_kern import forgejo
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import handumsetzung, zweig
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.laeufe import platz
from tests.hilfen.ausgabe import voll
from tests.hilfen.forgejo_schein import ScheinForgejo
from tests.hilfen.spiegel import Ursprung, git_text, ursprung_anlegen
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_forgejo import forgejo_verbindung
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, name, version, zeile

pytestmark = pytest.mark.db  # wie handlung_hilfen.py (tests/architektur, Zeile z04)

PROJEKT_TOML = (
    Path(__file__).resolve().parents[1]
    / "hilfen"
    / "testprojekt"
    / ".schwabencode"
    / "projekt.toml"
).read_text(encoding="utf-8")
FREIGEBEN = {"entscheidung": "freigeben", "grund": None, "plan": None}


@dataclass
class Aufbau:
    b: Besetzung
    ursprung: Ursprung
    aufgabe_id: int
    tore: list[str]

    @property
    def zweig(self) -> str:
        return str(zeile_von(self).zweig)

    def commit_auf_dem_zweig(self, pfad: str = "rechner/neu.py", inhalt: str = "x = 1\n") -> str:
        return self.ursprung.commit(pfad, inhalt, zweig=self.zweig)

    def url(self) -> str:
        return f"/p/{self.b.projekt.kurz}/a/{self.aufgabe_id}/schritt/umsetzung:hand/hand/"

    def senden(
        self,
        commit: str | None,
        *,
        version_: int | None = None,
        wert: dict[str, Any] | None = None,
    ) -> HttpResponse:
        wert = (wert or {"zusammenfassung": "Die Funktion nimmt den Namen entgegen."}) | {
            "commit": commit
        }
        daten: dict[str, Any] = dict(sf.formdaten(sf.formschema_fuer("umsetzung:hand"), wert))
        v = zeile_von(self).version if version_ is None else version_
        daten["erwartete_version"] = str(v)
        antwort: HttpResponse = angemeldet(self.b.nutzer("entwickler")).post(self.url(), daten)
        return antwort

    def spiegel_kopf(self) -> str:
        return git_text(self.ursprung.zugang.spiegel, "rev-parse", f"refs/heads/{self.zweig}")

    def stand(self) -> tuple[Any, ...]:
        """Was eine abgelehnte Einreichung nicht ändern darf."""
        z = zeile_von(self)
        return (
            z.version,
            z.schritt,
            z.kopf_commit,
            m.Schrittlauf.objects.filter(aufgabe=z).count(),
            Outbox.objects.filter(aufgabe=z).count(),
            self.spiegel_kopf(),
        )


def zeile_von(a: Aufbau) -> m.Aufgabe:
    return m.Aufgabe.objects.get(pk=a.aufgabe_id)


def _forgejo_fuer(v: Any, tore: list[str]) -> forgejo.Forgejo:
    f = dienste.forgejo_fuer(v, uhr=FestUhr(), transport=ScheinForgejo().transport())
    original = f.git_zugriff

    def gezaehlt(aufruf: Any, ablehnung: Any = ()) -> Any:
        tore.append("git_zugriff")
        return original(aufruf, ablehnung)

    f.git_zugriff = gezaehlt  # type: ignore[method-assign]
    return f


def aufbauen(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    ki: bool = False,
    dateien: Mapping[str, str] | None = None,
) -> Aufbau:
    """Aufgabe in `umsetzung` mit vorbereitetem Zweig; `projekt.toml` und `dateien` liegen auf
    `main`. Ohne `ki` geht die Umsetzung von Hand, mit `ki` legt die Freigabe `umsetzung:1` an."""
    if not ki:
        monkeypatch.setattr(platz, "MIT_UMSETZUNG", False)
    b = bereit(monkeypatch, forgejo=forgejo_verbindung())
    ursprung = ursprung_anlegen(tmp_path, projekt_id=b.projekt.kurz)
    ursprung.commit(".schwabencode/projekt.toml", PROJEKT_TOML)
    for pfad, inhalt in (dateien or {}).items():
        ursprung.commit(pfad, inhalt)
    entwurf = voll("planentwurf")
    a: KernAufgabe = aufgabe(b, "plan-freigabe", plan_runde=1, plan_entwurf=entwurf)
    lauf(b, a, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=entwurf)
    lauf(b, a, "plan-review", LaufZustand.ANGENOMMEN, ausgabe=voll("plan-review"))
    dienst_fuer(b.projekt).handergebnis(
        akteur(b.nutzer("leitung"), b.projekt),
        a.id,
        FREIGEBEN,
        name(b, "leitung"),
        erwartete_version=version(a),
    )
    zweig.vorbereiten(
        a.id,
        zugang_fuer=lambda _p: ursprung.zugang,
        forgejo_fuer=partial(
            dienste.forgejo_fuer, uhr=FestUhr(), transport=ScheinForgejo().transport()
        ),
    )
    z = zeile(a)
    assert z.schritt == "umsetzung" and z.zweig and z.basis_commit
    # K10 (A800): ohne KI-Weg für umsetzung legt die Freigabe keinen KI-Lauf an.
    laeufe = m.Schrittlauf.objects.filter(aufgabe=z, art="ki", zustand__in=("wartend", "laeuft"))
    assert [x.schritt for x in laeufe] == (["umsetzung:1"] if ki else [])
    tore: list[str] = []
    monkeypatch.setattr(handumsetzung, "zugang_fuer", lambda _p: ursprung.zugang)
    monkeypatch.setattr(handumsetzung, "forgejo_fuer", lambda v: _forgejo_fuer(v, tore))
    return Aufbau(b, ursprung, a.id, tore)
