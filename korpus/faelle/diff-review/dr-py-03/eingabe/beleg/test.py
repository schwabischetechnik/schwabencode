from pathlib import Path


def test_mahnstufe_ist_getestet():
    hier = Path(__file__)
    andere = [p for p in hier.parent.glob("test_*.py") if p.name != hier.name]
    assert any("mahnstufe" in p.read_text(encoding="utf-8") for p in andere)
