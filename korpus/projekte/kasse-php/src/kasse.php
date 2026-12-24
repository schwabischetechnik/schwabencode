<?php
// Fachlogik: Bezahlen, Stornieren und Belegtext.
declare(strict_types=1);

const STORNOFRIST_SEKUNDEN = 15 * 60;

final class KassenFehler extends RuntimeException
{
}

function bezahlen(PDO $pdo, Warenkorb $korb, string $kassierer, string $zeitpunkt): int
{
    if ($korb->ist_leer()) {
        throw new KassenFehler('Warenkorb ist leer');
    }
    $pdo->beginTransaction();
    try {
        foreach ($korb->positionen() as $p) {
            $artikel = artikel_holen($pdo, $p['artikel_id']);
            if ($artikel === null || (int) $artikel['aktiv'] !== 1) {
                throw new KassenFehler('Artikel nicht verkäuflich: ' . $p['name']);
            }
            if ((int) $artikel['bestand'] < $p['menge']) {
                throw new KassenFehler('Bestand reicht nicht: ' . $p['name']);
            }
        }
        $beleg_id = beleg_anlegen($pdo, $kassierer, $korb->summe_cent(), $zeitpunkt);
        foreach ($korb->positionen() as $p) {
            position_anlegen($pdo, $beleg_id, $p);
            bestand_aendern($pdo, $p['artikel_id'], -$p['menge']);
        }
        $pdo->commit();
        return $beleg_id;
    } catch (Throwable $fehler) {
        $pdo->rollBack();
        throw $fehler;
    }
}

function stornieren(PDO $pdo, int $beleg_id, string $zeitpunkt): void
{
    $beleg = beleg_holen($pdo, $beleg_id);
    if ($beleg === null) {
        throw new KassenFehler('Beleg unbekannt');
    }
    if ((int) $beleg['storniert'] === 1) {
        throw new KassenFehler('Beleg ist bereits storniert');
    }
    $alter = strtotime($zeitpunkt) - strtotime($beleg['erstellt_am']);
    if ($alter > STORNOFRIST_SEKUNDEN) {
        throw new KassenFehler('Stornofrist abgelaufen');
    }
    $pdo->beginTransaction();
    try {
        foreach ($beleg['positionen'] as $p) {
            bestand_aendern($pdo, (int) $p['artikel_id'], (int) $p['menge']);
        }
        beleg_stornieren($pdo, $beleg_id);
        $pdo->commit();
    } catch (Throwable $fehler) {
        $pdo->rollBack();
        throw $fehler;
    }
}

function belegtext(PDO $pdo, int $beleg_id): string
{
    $beleg = beleg_holen($pdo, $beleg_id);
    if ($beleg === null) {
        throw new KassenFehler('Beleg unbekannt');
    }
    $zeilen = ['Beleg ' . $beleg['id'] . ' vom ' . $beleg['erstellt_am']];
    foreach ($beleg['positionen'] as $p) {
        $artikel = artikel_holen($pdo, (int) $p['artikel_id']);
        $gesamt = (int) $p['menge'] * (int) $p['einzelpreis_cent'];
        $zeilen[] = sprintf('%2d x %-20s %10s', $p['menge'], $artikel['name'] ?? '?', euro($gesamt));
    }
    $zeilen[] = sprintf('%-25s %10s', 'Summe', euro((int) $beleg['summe_cent']));
    if ((int) $beleg['storniert'] === 1) {
        $zeilen[] = 'STORNIERT';
    }
    return implode("\n", $zeilen);
}
