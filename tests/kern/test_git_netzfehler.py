"""R7: Ein vorübergehender Netzfehler von git wird wiederholt, eine Ablehnung und ein lokaler
Fehler nicht (`git.GitNetzfehler`, `ausfuehrer.wiederholbar`)."""

from typing import Any

import pytest

from schwabencode_kern import git
from schwabencode_kern.ausfuehrer import wiederholbar

# stderr von git, wie S08 sie gemessen hat (A813), und Gegenfälle.
VERWEIGERT = "fatal: unable to access 'https://f.example.org/a/b.git/': Could not connect to server"
TLS_ENDE = (
    "fatal: unable to access 'https://f.example.org/a/b.git/': "
    "The TLS connection was non-properly terminated."
)
ABGELEHNT = (
    "fatal: unable to access 'https://f.example.org/a/b.git/': "
    "The requested URL returned error: 403"
)


# `_pflicht` reicht den Zugang nur an `_lauf` weiter, und das ersetzt der Test: Er braucht keinen.
def _mit_stderr(monkeypatch: pytest.MonkeyPatch, stderr: str) -> None:
    def lauf(*_a: Any, **_k: Any) -> tuple[int, bytes, str]:
        return 128, b"", stderr

    monkeypatch.setattr(git, "_lauf", lauf)


@pytest.mark.parametrize("stderr", [VERWEIGERT, TLS_ENDE], ids=["verweigert", "tls-ende"])
def test_netzfehler_ist_wiederholbar(monkeypatch: pytest.MonkeyPatch, stderr: str) -> None:
    _mit_stderr(monkeypatch, stderr)
    with pytest.raises(git.GitNetzfehler) as e:
        git._pflicht(None, ["fetch"], netz=True)  # type: ignore[arg-type]
    assert wiederholbar(e.value)


def test_ablehnung_ist_nicht_wiederholbar(monkeypatch: pytest.MonkeyPatch) -> None:
    _mit_stderr(monkeypatch, ABGELEHNT)
    with pytest.raises(git.GitAblehnung) as e:
        git._pflicht(None, ["fetch"], netz=True)  # type: ignore[arg-type]
    assert not wiederholbar(e.value)


def test_ohne_netz_bleibt_es_ein_gewoehnlicher_fehler(monkeypatch: pytest.MonkeyPatch) -> None:
    _mit_stderr(monkeypatch, VERWEIGERT)
    with pytest.raises(git.GitFehler) as e:
        git._pflicht(None, ["show"], netz=False)  # type: ignore[arg-type]
    assert type(e.value) is git.GitFehler and not wiederholbar(e.value)
