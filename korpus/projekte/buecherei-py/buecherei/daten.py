"""Datenschicht: SQLite-Verbindung, Schema und Abfragen für Bücher, Mitglieder und Ausleihen."""

import sqlite3
from dataclasses import dataclass
from datetime import date

SCHEMA = """
CREATE TABLE IF NOT EXISTS buch (
    id INTEGER PRIMARY KEY,
    titel TEXT NOT NULL,
    autor TEXT NOT NULL,
    isbn TEXT NOT NULL UNIQUE,
    exemplare INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS mitglied (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    rolle TEXT NOT NULL DEFAULT 'leser',
    gesperrt INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ausleihe (
    id INTEGER PRIMARY KEY,
    buch_id INTEGER NOT NULL REFERENCES buch(id),
    mitglied_id INTEGER NOT NULL REFERENCES mitglied(id),
    ausgeliehen_am TEXT NOT NULL,
    faellig_am TEXT NOT NULL,
    zurueck_am TEXT,
    verlaengert INTEGER NOT NULL DEFAULT 0,
    gebuehr_cent INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass(frozen=True)
class Buch:
    id: int
    titel: str
    autor: str
    isbn: str
    exemplare: int


@dataclass(frozen=True)
class Mitglied:
    id: int
    name: str
    rolle: str
    gesperrt: bool


@dataclass(frozen=True)
class Ausleihe:
    id: int
    buch_id: int
    mitglied_id: int
    ausgeliehen_am: date
    faellig_am: date
    zurueck_am: date | None
    verlaengert: int
    gebuehr_cent: int


def verbinden(pfad: str = ":memory:") -> sqlite3.Connection:
    verbindung = sqlite3.connect(pfad)
    verbindung.row_factory = sqlite3.Row
    verbindung.execute("PRAGMA foreign_keys = ON")
    verbindung.executescript(SCHEMA)
    return verbindung


def _buch(zeile: sqlite3.Row) -> Buch:
    return Buch(zeile["id"], zeile["titel"], zeile["autor"], zeile["isbn"], zeile["exemplare"])


def _ausleihe(zeile: sqlite3.Row) -> Ausleihe:
    zurueck = zeile["zurueck_am"]
    return Ausleihe(
        id=zeile["id"],
        buch_id=zeile["buch_id"],
        mitglied_id=zeile["mitglied_id"],
        ausgeliehen_am=date.fromisoformat(zeile["ausgeliehen_am"]),
        faellig_am=date.fromisoformat(zeile["faellig_am"]),
        zurueck_am=date.fromisoformat(zurueck) if zurueck else None,
        verlaengert=zeile["verlaengert"],
        gebuehr_cent=zeile["gebuehr_cent"],
    )


def buch_anlegen(
    v: sqlite3.Connection, titel: str, autor: str, isbn: str, exemplare: int = 1
) -> int:
    with v:
        cursor = v.execute(
            "INSERT INTO buch (titel, autor, isbn, exemplare) VALUES (?, ?, ?, ?)",
            (titel, autor, isbn, exemplare),
        )
    return int(cursor.lastrowid or 0)


def buch_holen(v: sqlite3.Connection, buch_id: int) -> Buch | None:
    zeile = v.execute("SELECT * FROM buch WHERE id = ?", (buch_id,)).fetchone()
    return _buch(zeile) if zeile else None


def buecher_suchen(v: sqlite3.Connection, text: str) -> list[Buch]:
    muster = f"%{text}%"
    zeilen = v.execute(
        "SELECT * FROM buch WHERE titel LIKE ? OR autor LIKE ? ORDER BY titel",
        (muster, muster),
    ).fetchall()
    return [_buch(z) for z in zeilen]


def buch_loeschen(v: sqlite3.Connection, buch_id: int) -> None:
    with v:
        v.execute("DELETE FROM buch WHERE id = ?", (buch_id,))


def mitglied_anlegen(v: sqlite3.Connection, name: str, rolle: str = "leser") -> int:
    with v:
        cursor = v.execute("INSERT INTO mitglied (name, rolle) VALUES (?, ?)", (name, rolle))
    return int(cursor.lastrowid or 0)


def mitglied_holen(v: sqlite3.Connection, mitglied_id: int) -> Mitglied | None:
    zeile = v.execute("SELECT * FROM mitglied WHERE id = ?", (mitglied_id,)).fetchone()
    if zeile is None:
        return None
    return Mitglied(zeile["id"], zeile["name"], zeile["rolle"], bool(zeile["gesperrt"]))


def mitglied_sperren(v: sqlite3.Connection, mitglied_id: int, gesperrt: bool) -> None:
    with v:
        v.execute("UPDATE mitglied SET gesperrt = ? WHERE id = ?", (int(gesperrt), mitglied_id))


def ausleihe_anlegen(
    v: sqlite3.Connection, buch_id: int, mitglied_id: int, am: date, faellig: date
) -> int:
    with v:
        cursor = v.execute(
            "INSERT INTO ausleihe (buch_id, mitglied_id, ausgeliehen_am, faellig_am)"
            " VALUES (?, ?, ?, ?)",
            (buch_id, mitglied_id, am.isoformat(), faellig.isoformat()),
        )
    return int(cursor.lastrowid or 0)


def ausleihe_holen(v: sqlite3.Connection, ausleihe_id: int) -> Ausleihe | None:
    zeile = v.execute("SELECT * FROM ausleihe WHERE id = ?", (ausleihe_id,)).fetchone()
    return _ausleihe(zeile) if zeile else None


def ausleihe_abschliessen(
    v: sqlite3.Connection, ausleihe_id: int, am: date, gebuehr_cent: int
) -> None:
    with v:
        v.execute(
            "UPDATE ausleihe SET zurueck_am = ?, gebuehr_cent = ? WHERE id = ?",
            (am.isoformat(), gebuehr_cent, ausleihe_id),
        )


def ausleihe_verlaengern(v: sqlite3.Connection, ausleihe_id: int, neu_faellig: date) -> None:
    with v:
        v.execute(
            "UPDATE ausleihe SET faellig_am = ?, verlaengert = verlaengert + 1 WHERE id = ?",
            (neu_faellig.isoformat(), ausleihe_id),
        )


def offene_ausleihen(v: sqlite3.Connection, mitglied_id: int | None = None) -> list[Ausleihe]:
    if mitglied_id is None:
        zeilen = v.execute("SELECT * FROM ausleihe WHERE zurueck_am IS NULL ORDER BY id")
    else:
        zeilen = v.execute(
            "SELECT * FROM ausleihe WHERE zurueck_am IS NULL AND mitglied_id = ? ORDER BY id",
            (mitglied_id,),
        )
    return [_ausleihe(z) for z in zeilen.fetchall()]


def verliehene_exemplare(v: sqlite3.Connection, buch_id: int) -> int:
    zeile = v.execute(
        "SELECT COUNT(*) FROM ausleihe WHERE buch_id = ? AND zurueck_am IS NULL", (buch_id,)
    ).fetchone()
    return int(zeile[0])


def gebuehren_summe(v: sqlite3.Connection, mitglied_id: int) -> int:
    """Summe der bei Rückgabe festgesetzten Gebühren eines Mitglieds in Cent."""
    zeile = v.execute(
        "SELECT COALESCE(SUM(gebuehr_cent), 0) FROM ausleihe WHERE mitglied_id = ?",
        (mitglied_id,),
    ).fetchone()
    return int(zeile[0])
