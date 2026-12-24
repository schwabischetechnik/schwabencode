# SPDX-License-Identifier: EUPL-1.2
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
STATIC = SRC / "schwabencode_web" / "static"
CHAT = STATIC / "chatstrom.js"


def test_nur_eine_eigene_js_datei_hoechstens_150_zeilen() -> None:
    assert set(SRC.rglob("*.js")) - {STATIC / "htmx.min.js"} == {CHAT}
    assert len(CHAT.read_text(encoding="utf-8").splitlines()) <= 150


def test_chatstrom_ohne_innerhtml() -> None:
    js = CHAT.read_text(encoding="utf-8")
    assert "innerHTML" not in js
    assert "new EventSource(" in js
    assert 'addEventListener("status",' in js and "status.textContent =" in js
    assert 'addEventListener("stueck",' in js and "antwort.textContent +=" in js
    assert '"#chat-antwort"' in js


def test_chatstrom_ereignisnamen_und_ziel() -> None:
    js = CHAT.read_text(encoding="utf-8")
    for name in ("ende", "fehler"):
        assert f'addEventListener("{name}", nachladen)' in js
    assert "strom.close()" in js
    assert 'htmx.ajax("GET", location.pathname,' in js
    assert 'target: "#chat-stand"' in js
    assert 'select: "#chat-stand"' in js
    assert 'swap: "outerHTML"' in js
