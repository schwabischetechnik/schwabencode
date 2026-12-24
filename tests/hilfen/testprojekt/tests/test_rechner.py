from rechner import addieren, multiplizieren, subtrahieren


def test_addieren() -> None:
    assert addieren(2, 3) == 5


def test_subtrahieren() -> None:
    assert subtrahieren(2, 3) == -1


def test_multiplizieren() -> None:
    assert multiplizieren(2, 3) == 6
