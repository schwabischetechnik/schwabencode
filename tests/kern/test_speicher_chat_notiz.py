"""T-002 B1, A4i-1: Chatnachricht und Notiz im Speicher (A98).

Fundstellen: 02 Z.228–248 (Chatnachricht, Notiz), 02 §6 (nichts wird gelöscht).

Die Datensätze tragen Kennungen statt Fremdschlüssel. `forgejo_kommentar_id` ist eindeutig,
sobald sie gesetzt ist; leer darf sie beliebig oft sein."""

import pytest

from schwabencode_kern.kette import (
    Aufgabe,
    Chatnachricht,
    ChatRolle,
    Notiz,
    NotizDoppelt,
    NotizQuelle,
)
from tests.hilfen.speicher import MemSpeicher


def _sp() -> tuple[MemSpeicher, int, int]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0))
    b = sp.aufgabe_neu(Aufgabe(id=0))
    return sp, a.id, b.id


def test_enum_werte_genau_nach_02() -> None:
    assert [r.value for r in ChatRolle] == ["nutzer", "ki", "werkzeug"]
    assert [q.value for q in NotizQuelle] == ["forgejo", "anwendung"]


def test_chatnachricht_vorgaben_leer_erlaubt() -> None:
    n = Chatnachricht(aufgabe_id=1, rolle=ChatRolle.NUTZER, text="Hallo")
    assert n.nutzer is None
    assert n.lauf is None


def test_chatnachricht_anlegen_und_lesen() -> None:
    sp, a, _ = _sp()
    n = Chatnachricht(aufgabe_id=a, rolle=ChatRolle.NUTZER, nutzer="u-7", text="Hallo")
    assert sp.chatnachricht_anlegen(n) == n
    assert sp.chatnachrichten(a) == (n,)


def test_chatnachrichten_in_anlegereihenfolge() -> None:
    sp, a, _ = _sp()
    erste = Chatnachricht(aufgabe_id=a, rolle=ChatRolle.NUTZER, nutzer="u-7", text="Z")
    zweite = Chatnachricht(aufgabe_id=a, rolle=ChatRolle.KI, text="A", lauf=3)
    dritte = Chatnachricht(aufgabe_id=a, rolle=ChatRolle.WERKZEUG, text="M")
    for n in (erste, zweite, dritte):
        sp.chatnachricht_anlegen(n)
    assert sp.chatnachrichten(a) == (erste, zweite, dritte)


def test_chatnachrichten_je_aufgabe_getrennt() -> None:
    sp, a, b = _sp()
    sp.chatnachricht_anlegen(Chatnachricht(aufgabe_id=a, rolle=ChatRolle.KI, text="a"))
    assert sp.chatnachrichten(b) == ()
    assert len(sp.chatnachrichten(a)) == 1


def test_chatnachrichten_ergebnis_ist_kopie() -> None:
    sp, a, _ = _sp()
    sp.chatnachricht_anlegen(Chatnachricht(aufgabe_id=a, rolle=ChatRolle.KI, text="a"))
    gelesen = sp.chatnachrichten(a)
    sp.chatnachricht_anlegen(Chatnachricht(aufgabe_id=a, rolle=ChatRolle.KI, text="b"))
    assert len(gelesen) == 1
    assert len(sp.chatnachrichten(a)) == 2


def test_notiz_anlegen_und_lesen() -> None:
    sp, a, _ = _sp()
    n = Notiz(
        aufgabe_id=a,
        quelle=NotizQuelle.FORGEJO,
        autor_name="erika",
        text="Kommentar",
        forgejo_kommentar_id=41,
    )
    assert sp.notiz_anlegen(n) == n
    assert sp.notizen(a) == (n,)


def test_notiz_vorgabe_kommentar_id_leer() -> None:
    n = Notiz(aufgabe_id=1, quelle=NotizQuelle.ANWENDUNG, autor_name="abgleich", text="x")
    assert n.forgejo_kommentar_id is None


def test_notizen_in_anlegereihenfolge_und_je_aufgabe_getrennt() -> None:
    sp, a, b = _sp()
    n1 = Notiz(
        aufgabe_id=a, quelle=NotizQuelle.FORGEJO, autor_name="x", text="2", forgejo_kommentar_id=9
    )
    n2 = Notiz(aufgabe_id=a, quelle=NotizQuelle.ANWENDUNG, autor_name="abgleich", text="1")
    n3 = Notiz(aufgabe_id=b, quelle=NotizQuelle.ANWENDUNG, autor_name="abgleich", text="3")
    for n in (n1, n2, n3):
        sp.notiz_anlegen(n)
    assert sp.notizen(a) == (n1, n2)
    assert sp.notizen(b) == (n3,)


def test_doppelte_gesetzte_kommentar_id_wird_abgelehnt() -> None:
    sp, a, _ = _sp()
    sp.notiz_anlegen(
        Notiz(
            aufgabe_id=a,
            quelle=NotizQuelle.FORGEJO,
            autor_name="x",
            text="1",
            forgejo_kommentar_id=5,
        )
    )
    with pytest.raises(NotizDoppelt):
        sp.notiz_anlegen(
            Notiz(
                aufgabe_id=a,
                quelle=NotizQuelle.FORGEJO,
                autor_name="y",
                text="2",
                forgejo_kommentar_id=5,
            )
        )
    assert len(sp.notizen(a)) == 1


def test_kommentar_id_ist_ueber_aufgaben_eindeutig() -> None:
    sp, a, b = _sp()
    sp.notiz_anlegen(
        Notiz(
            aufgabe_id=a,
            quelle=NotizQuelle.FORGEJO,
            autor_name="x",
            text="1",
            forgejo_kommentar_id=5,
        )
    )
    with pytest.raises(NotizDoppelt):
        sp.notiz_anlegen(
            Notiz(
                aufgabe_id=b,
                quelle=NotizQuelle.FORGEJO,
                autor_name="x",
                text="1",
                forgejo_kommentar_id=5,
            )
        )
    assert sp.notizen(b) == ()


def test_zweimal_leere_kommentar_id_ist_erlaubt() -> None:
    sp, a, _ = _sp()
    for t in ("1", "2"):
        sp.notiz_anlegen(
            Notiz(aufgabe_id=a, quelle=NotizQuelle.ANWENDUNG, autor_name="abgleich", text=t)
        )
    assert len(sp.notizen(a)) == 2


def test_notiz_doppelt_ist_ein_value_error() -> None:
    assert issubclass(NotizDoppelt, ValueError)
