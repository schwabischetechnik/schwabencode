# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4i-3: Das Ereignis `issue_geoeffnet` legt eine Notiz an (03 Z.232, 02 Z.239–248, A101).
Sonst hat es keine Wirkung: keine Feldänderung, kein Lauf, keine Outbox, nichts wird gelöscht."""

from dataclasses import asdict

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import ANWENDUNGSNAME, Notiz, NotizQuelle
from schwabencode_kern.zustand import Rolle
from tests.hilfen.speicher import MemSpeicher

ENTW = Akteur(Rolle.ENTWICKLER)
WORTLAUT = "Issue wieder geöffnet"


def _neu() -> tuple[Dienst, MemSpeicher, int]:
    sp = MemSpeicher()
    d = Dienst(sp)
    return d, sp, d.aufgabe_anlegen(ENTW, "anna").id


def test_anwendungsname_ist_schwabencode() -> None:
    assert ANWENDUNGSNAME == "Schwabencode"


def test_issue_geoeffnet_legt_genau_eine_notiz_an() -> None:
    d, sp, aid = _neu()
    d.issue_geoeffnet(aid)
    assert sp.notizen(aid) == (
        Notiz(
            aufgabe_id=aid,
            quelle=NotizQuelle.ANWENDUNG,
            autor_name="Schwabencode",
            text=WORTLAUT,
            forgejo_kommentar_id=None,
        ),
    )


def test_zweites_issue_geoeffnet_ergibt_zweite_notiz() -> None:
    d, sp, aid = _neu()
    d.issue_geoeffnet(aid)
    d.issue_geoeffnet(aid)
    assert len(sp.notizen(aid)) == 2
    assert sp.notizen(aid)[0] == sp.notizen(aid)[1]


def test_sonst_aendert_sich_nichts() -> None:
    d, sp, aid = _neu()
    vorher = (asdict(sp.aufgabe_sperren(aid)), sp.laeufe(aid), sp.outbox_zeilen(aid))
    d.issue_geoeffnet(aid)
    nachher = (asdict(sp.aufgabe_sperren(aid)), sp.laeufe(aid), sp.outbox_zeilen(aid))
    assert nachher == vorher
