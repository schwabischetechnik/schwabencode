<?php
// Datenschicht: Verbindung, Schema und Abfragen für Artikel und Belege.
declare(strict_types=1);

const SCHEMA = <<<'SQL'
CREATE TABLE IF NOT EXISTS artikel (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    ean TEXT NOT NULL UNIQUE,
    preis_cent INTEGER NOT NULL,
    mwst_satz INTEGER NOT NULL,
    bestand INTEGER NOT NULL DEFAULT 0,
    aktiv INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS beleg (
    id INTEGER PRIMARY KEY,
    erstellt_am TEXT NOT NULL,
    kassierer TEXT NOT NULL,
    summe_cent INTEGER NOT NULL,
    storniert INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS position (
    id INTEGER PRIMARY KEY,
    beleg_id INTEGER NOT NULL REFERENCES beleg(id),
    artikel_id INTEGER NOT NULL REFERENCES artikel(id),
    menge INTEGER NOT NULL,
    einzelpreis_cent INTEGER NOT NULL,
    mwst_satz INTEGER NOT NULL
);
SQL;

function verbinden(string $pfad = ':memory:'): PDO
{
    $pdo = new PDO('sqlite:' . $pfad);
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
    $pdo->exec('PRAGMA foreign_keys = ON');
    $pdo->exec(SCHEMA);
    return $pdo;
}

function artikel_anlegen(PDO $pdo, string $name, string $ean, int $preis_cent, int $mwst_satz, int $bestand = 0): int
{
    $stmt = $pdo->prepare(
        'INSERT INTO artikel (name, ean, preis_cent, mwst_satz, bestand) VALUES (?, ?, ?, ?, ?)'
    );
    $stmt->execute([$name, $ean, $preis_cent, $mwst_satz, $bestand]);
    return (int) $pdo->lastInsertId();
}

function artikel_holen(PDO $pdo, int $id): ?array
{
    $stmt = $pdo->prepare('SELECT * FROM artikel WHERE id = ?');
    $stmt->execute([$id]);
    $zeile = $stmt->fetch();
    return $zeile === false ? null : $zeile;
}

function artikel_nach_ean(PDO $pdo, string $ean): ?array
{
    $stmt = $pdo->prepare('SELECT * FROM artikel WHERE ean = ? AND aktiv = 1');
    $stmt->execute([$ean]);
    $zeile = $stmt->fetch();
    return $zeile === false ? null : $zeile;
}

function artikel_suchen(PDO $pdo, string $text): array
{
    $stmt = $pdo->prepare('SELECT * FROM artikel WHERE aktiv = 1 AND name LIKE ? ORDER BY name');
    $stmt->execute(['%' . $text . '%']);
    return $stmt->fetchAll();
}

function bestand_aendern(PDO $pdo, int $id, int $differenz): void
{
    $stmt = $pdo->prepare('UPDATE artikel SET bestand = bestand + ? WHERE id = ?');
    $stmt->execute([$differenz, $id]);
}

function artikel_deaktivieren(PDO $pdo, int $id): void
{
    $stmt = $pdo->prepare('UPDATE artikel SET aktiv = 0 WHERE id = ?');
    $stmt->execute([$id]);
}

function beleg_anlegen(PDO $pdo, string $kassierer, int $summe_cent, string $zeitpunkt): int
{
    $stmt = $pdo->prepare('INSERT INTO beleg (erstellt_am, kassierer, summe_cent) VALUES (?, ?, ?)');
    $stmt->execute([$zeitpunkt, $kassierer, $summe_cent]);
    return (int) $pdo->lastInsertId();
}

function position_anlegen(PDO $pdo, int $beleg_id, array $position): void
{
    $stmt = $pdo->prepare(
        'INSERT INTO position (beleg_id, artikel_id, menge, einzelpreis_cent, mwst_satz)'
        . ' VALUES (?, ?, ?, ?, ?)'
    );
    $stmt->execute([
        $beleg_id,
        $position['artikel_id'],
        $position['menge'],
        $position['einzelpreis_cent'],
        $position['mwst_satz'],
    ]);
}

function beleg_holen(PDO $pdo, int $id): ?array
{
    $stmt = $pdo->prepare('SELECT * FROM beleg WHERE id = ?');
    $stmt->execute([$id]);
    $beleg = $stmt->fetch();
    if ($beleg === false) {
        return null;
    }
    $stmt = $pdo->prepare('SELECT * FROM position WHERE beleg_id = ? ORDER BY id');
    $stmt->execute([$id]);
    $beleg['positionen'] = $stmt->fetchAll();
    return $beleg;
}

function beleg_stornieren(PDO $pdo, int $id): void
{
    $stmt = $pdo->prepare('UPDATE beleg SET storniert = 1 WHERE id = ?');
    $stmt->execute([$id]);
}

function tagesumsatz_cent(PDO $pdo, string $tag): int
{
    $stmt = $pdo->prepare(
        'SELECT COALESCE(SUM(summe_cent), 0) FROM beleg WHERE storniert = 0 AND erstellt_am LIKE ?'
    );
    $stmt->execute([$tag . '%']);
    return (int) $stmt->fetchColumn();
}
