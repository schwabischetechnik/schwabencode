"""Rechtematrix aus docs/spec/09 Abschnitt 3: jede Zelle der Tabelle ein Fall."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from schwabencode_kern.rollen import Aktion, Kontext, darf
from schwabencode_kern.zustand import Rolle
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen

L, E, P, A = Rolle.LESER, Rolle.ENTWICKLER, Rolle.LEITUNG, Rolle.ADMIN

# Je Zeile der Tabelle: Aktion, Kontext, und die Antwort für L, E, P, A (in dieser Reihenfolge).
MATRIX: list[tuple[Aktion, Kontext, tuple[bool, bool, bool, bool]]] = [
    (Aktion.ANSEHEN, Kontext(), (True, True, True, True)),
    (Aktion.AUFGABE_ANLEGEN, Kontext(), (False, True, True, True)),
    (Aktion.AUFGABE_AUS_ISSUE, Kontext(), (False, True, True, True)),
    (Aktion.FEHLER_MELDEN, Kontext(), (False, True, True, True)),
    (Aktion.CHAT_NACHRICHT, Kontext(), (False, True, True, True)),
    (Aktion.CHAT_ENTWURF, Kontext(), (False, True, True, True)),
    (Aktion.ENTWURF_ENTSCHEIDEN, Kontext(), (False, True, True, True)),
    (Aktion.LAUF_STARTEN, Kontext(), (False, True, True, True)),
    (Aktion.NEU_STARTEN, Kontext(), (False, True, True, True)),
    (Aktion.MODELLPROFIL_WAEHLEN, Kontext(), (False, True, True, True)),
    (Aktion.RUNDENGRENZE_WEITER, Kontext(), (False, True, True, True)),
    (Aktion.RUNDENGRENZE_ABBRECHEN, Kontext(), (False, False, True, True)),
    (Aktion.FOLGEAUFGABE_ANLEGEN, Kontext(umgebung="int"), (False, True, True, True)),
    (Aktion.FOLGEAUFGABE_ANLEGEN, Kontext(umgebung="live"), (False, False, True, True)),
    (Aktion.FORTSETZEN_IN, Kontext(), (False, False, True, True)),
    (Aktion.HANDERGEBNIS, Kontext(), (False, True, True, True)),
    (Aktion.TRIAGE_URSACHE_ENTSCHEIDEN, Kontext(), (False, True, True, True)),
    (Aktion.BEFUND_ENTSCHEIDEN, Kontext(), (False, True, True, True)),
    (Aktion.UEBERSPRINGEN_LEICHT, Kontext(), (False, True, True, True)),
    (Aktion.PAUSIEREN, Kontext(), (False, True, True, True)),
    (Aktion.FORTSETZEN, Kontext(), (False, True, True, True)),
    (Aktion.DEPLOY_AUSLOESEN, Kontext(umgebung="int"), (False, True, True, True)),
    (Aktion.ENTSCHEIDUNGEN_BEANTWORTEN, Kontext(), (False, False, True, True)),
    (Aktion.PLAN_FREIGEBEN, Kontext(), (False, False, True, True)),
    (Aktion.UEBERSPRINGEN_PRUEFUNG, Kontext(), (False, False, True, True)),
    (Aktion.UEBERSPRINGEN_DEPLOY, Kontext(), (False, False, True, True)),
    (Aktion.DEPLOY_AUSLOESEN, Kontext(umgebung="live"), (False, False, True, True)),
    (Aktion.VORPRUEFUNG_UEBERSTEUERN, Kontext(), (False, False, True, True)),
    (Aktion.ABBRECHEN, Kontext(), (False, False, True, True)),
    (Aktion.OUTBOX_ERNEUT_SENDEN, Kontext(), (False, False, True, True)),
    (Aktion.DEFINITIONSVORSCHLAG_ENTSCHEIDEN, Kontext(), (False, False, True, True)),
    (Aktion.PROJEKT_EINRICHTEN, Kontext(), (False, False, False, True)),
    (Aktion.INSTANZ_VERWALTEN, Kontext(ist_instanz_admin=False), (False, False, False, False)),
]

# So viele Einträge von MATRIX gehören zur jeweils nächsten Zeile der Tabelle in 09 §3.
EINTRAEGE_JE_ZEILE = [1, 3, 3, 3] + [1] * 9 + [2] + [1] * 12
SPEC_ZEILEN = zeilen("09-oberflaeche-und-rechte.md", "## 3. Rollen und Rechtematrix")


def _zeilen_zu_eintraegen() -> dict[int, list[tuple[Aktion, Kontext, tuple[bool, ...]]]]:
    assert sum(EINTRAEGE_JE_ZEILE) == len(MATRIX)
    ergebnis: dict[int, list[tuple[Aktion, Kontext, tuple[bool, ...]]]] = {}
    start = 0
    for nr, anzahl in enumerate(EINTRAEGE_JE_ZEILE, 1):
        ergebnis[nr] = list(MATRIX[start : start + anzahl])
        start += anzahl
    return ergebnis


FAELLE = [
    pytest.param(z, aktion, kontext, rolle, id=zeile_id(z, aktion.value, str(rolle)))
    for z in SPEC_ZEILEN
    for aktion, kontext, _ in _zeilen_zu_eintraegen().get(z.nr, [])
    for rolle in (L, E, P, A)
]


@pytest.mark.parametrize(("zeile", "aktion", "kontext", "rolle"), FAELLE)
def test_matrix_zelle(zeile: Zeile, aktion: Aktion, kontext: Kontext, rolle: Rolle) -> None:
    """Jede Zelle der Tabelle 09 §3: die Erwartung steht in der Spec-Zeile, nicht im Test."""
    spalte = (L, E, P, A).index(rolle) + 1
    zelle = zeile.zellen[spalte]
    erwartet = zelle == "✓"  # leer und „nur Instanz-Admin“ heißen: nicht für die Projektrolle
    assert zelle in ("✓", "", "nur Instanz-Admin")
    assert darf(rolle, aktion, kontext) is erwartet


def test_jede_spec_zeile_hat_eintraege_und_matrix_stimmt_mit_der_spec() -> None:
    assert len(SPEC_ZEILEN) == len(EINTRAEGE_JE_ZEILE)
    for z, (nr, eintraege) in zip(SPEC_ZEILEN, _zeilen_zu_eintraegen().items(), strict=True):
        assert z.nr == nr
        for _, _, erwartung in eintraege:
            assert erwartung == tuple(z.zellen[i] == "✓" for i in range(1, 5))


def test_jede_aktion_steht_in_der_matrix() -> None:
    assert {aktion for aktion, _, _ in MATRIX} == set(Aktion)


def test_ohne_rolle_ist_nichts_erlaubt() -> None:
    assert [darf(None, aktion, Kontext(umgebung="int")) for aktion in Aktion] == [False] * len(
        Aktion
    )


def test_instanz_admin_hat_in_jedem_projekt_die_rolle_admin() -> None:
    kontext = Kontext(ist_instanz_admin=True, umgebung="live")
    assert all(darf(None, aktion, kontext) for aktion in Aktion)


def test_instanz_verwaltung_nur_fuer_instanz_admin_auch_als_projektadmin_nicht() -> None:
    assert not darf(A, Aktion.INSTANZ_VERWALTEN, Kontext())
    assert darf(A, Aktion.INSTANZ_VERWALTEN, Kontext(ist_instanz_admin=True))


@pytest.mark.parametrize("umgebung", [None, "dev", "irgendwas"])
@pytest.mark.parametrize("aktion", [Aktion.DEPLOY_AUSLOESEN, Aktion.FOLGEAUFGABE_ANLEGEN])
def test_deploy_ohne_bekannte_umgebung_ist_abgelehnt(aktion: Aktion, umgebung: str | None) -> None:
    # dev benutzt nur das Programm; unbekannt ist nie ein Freibrief (09 Abschnitt 3).
    assert not darf(A, aktion, Kontext(umgebung=umgebung))


@given(
    aktion=st.sampled_from(list(Aktion)),
    umgebung=st.sampled_from([None, "dev", "int", "live"]),
    admin=st.booleans(),
)
def test_rechte_wachsen_von_leser_zu_admin_nie_zurueck(
    aktion: Aktion, umgebung: str | None, admin: bool
) -> None:
    kontext = Kontext(umgebung=umgebung, ist_instanz_admin=admin)
    antworten = [darf(rolle, aktion, kontext) for rolle in (L, E, P, A)]
    assert antworten == sorted(antworten)
