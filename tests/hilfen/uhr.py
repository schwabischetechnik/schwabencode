"""Uhr und Melder für Tests: Die Zeit rückt nur vor, wenn jemand schläft oder sie vorstellt."""

from datetime import UTC, datetime, timedelta

# Feste Zeit für `Dienst.lauf_begonnen(…, jetzt)` in den Tests; dieselbe, mit der `FestUhr` beginnt.
BEGINN = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)


class FestUhr:
    def __init__(self) -> None:
        self.zeit = BEGINN
        self.geschlafen: list[float] = []

    def jetzt(self) -> datetime:
        return self.zeit

    def schlafen(self, sekunden: float) -> None:
        self.geschlafen.append(sekunden)
        self.vor(sekunden)

    def vor(self, sekunden: float) -> None:
        self.zeit += timedelta(seconds=sekunden)


class SammelMelder:
    def __init__(self) -> None:
        self.meldungen: list[str] = []

    def melden(self, text: str) -> None:
        self.meldungen.append(text)
