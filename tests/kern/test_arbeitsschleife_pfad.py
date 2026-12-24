# SPDX-License-Identifier: EUPL-1.2
"""Lesepfad der Werkzeugschleife (docs/spec/06 §4, Z.126 und Z.190)."""

import posixpath

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from schwabencode_kern.arbeitsschleife import _aenderpfad, _lesepfad, rundenschema

FELDER = ["pfad", "ab_zeile", "zeilen", "muster", "alt", "neu", "befehl"]
FELDER += ["befehlsargumente", "zusammenfassung"]
TEILE = ["..", ".", ".git", ".GIT", ".schwabencode", ".SchwabenCode", "a", "", "x\x00"]


@pytest.mark.parametrize(
    "pfad",
    ["../x", "a/../b", "/x", ".git/x", ".git", "a/.git/x", "a/.GIT/x", "", "a\x00b"],
    ids=repr,
)
def test_pfad_abgelehnt(pfad: str) -> None:
    assert _lesepfad(pfad)


@pytest.mark.parametrize("pfad", ["a.py", "src/a.py", ".schwabencode/x", ".gitignore"])
def test_pfad_erlaubt(pfad: str) -> None:
    assert _lesepfad(pfad) is None


@settings(max_examples=300, deadline=None)
@given(
    teile=st.lists(st.sampled_from(TEILE)),
    absolut=st.booleans(),
)
def test_kein_angenommener_pfad_ausserhalb(teile: list[str], absolut: bool) -> None:
    pfad = ("/" if absolut else "") + "/".join(teile)
    if _lesepfad(pfad) is None:
        ziel = posixpath.normpath("/w/" + pfad)
        assert pfad and not absolut and "\x00" not in pfad
        assert ziel == "/w" or ziel.startswith("/w/")
        assert ".git" not in [t.casefold() for t in ziel.split("/")]


@settings(max_examples=500, deadline=None)
@given(teile=st.lists(st.sampled_from(TEILE)), absolut=st.booleans())
def test_kein_angenommener_aenderpfad_ausserhalb(teile: list[str], absolut: bool) -> None:
    """06 Z.190, schreibender Teil: nie außerhalb, nie unter `.git/` oder `.schwabencode/`."""
    pfad = ("/" if absolut else "") + "/".join(teile)
    if _aenderpfad(pfad) is None:
        ziel = posixpath.normpath("/w/" + pfad)
        assert pfad and not absolut and "\x00" not in pfad
        assert ziel.startswith("/w/")
        erstes = ziel.split("/")[2].casefold()
        assert erstes != ".schwabencode"
        assert ".git" not in [t.casefold() for t in ziel.split("/")]


@pytest.mark.parametrize("werkzeuge", [("lesen", "suchen", "antworten"), ("antworten",)])
def test_rundenschema_enum_nur_erlaubte(werkzeuge: tuple[str, ...]) -> None:
    schema = rundenschema(werkzeuge)
    assert schema["required"] == ["ueberlegung", "werkzeug", "argumente"]
    assert schema["properties"]["werkzeug"] == {"enum": list(werkzeuge)}
    assert schema["properties"]["argumente"]["required"] == FELDER
