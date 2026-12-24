# SPDX-License-Identifier: EUPL-1.2
"""Schein-KI (06 §2): je Unterlauf der Umsetzung eine eigene Folge `folge.<fall>.<teil>.json`."""

import json
from pathlib import Path

from schwabencode_kern.llm import ScheinGateway
from tests.hilfen.uhr import FestUhr


def test_teil_vor_fall_und_vorgabe(tmp_path: Path) -> None:
    for name in ("folge.s20.2.json", "folge.s20.json", "folge.json"):
        (tmp_path / name).write_text(json.dumps([{"aus": name}]), encoding="utf-8")
    assert ScheinGateway(tmp_path, FestUhr(), fall="s20", teil="2")._datei("folge") == (
        tmp_path / "folge.s20.2.json"
    )
    assert ScheinGateway(tmp_path, FestUhr(), fall="s20", teil="1")._datei("folge") == (
        tmp_path / "folge.s20.json"
    )
    assert ScheinGateway(tmp_path, FestUhr(), fall="s20")._datei("folge") == (
        tmp_path / "folge.s20.json"
    )
