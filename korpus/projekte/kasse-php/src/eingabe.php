<?php
// HTTP-nahe Eingabe: Formularwerte und Rechte prüfen, Fachlogik aufrufen, Antwort bauen.
declare(strict_types=1);

const ROLLE_KASSE = 'kasse';
const ROLLE_LEITUNG = 'leitung';

const RECHTE = [
    'suchen' => [ROLLE_KASSE, ROLLE_LEITUNG],
    'artikel_anlegen' => [ROLLE_LEITUNG],
    'preis_aendern' => [ROLLE_LEITUNG],
    'bestand_buchen' => [ROLLE_LEITUNG],
    'stornieren' => [ROLLE_KASSE, ROLLE_LEITUNG],
    'tagesumsatz' => [ROLLE_LEITUNG],
];

final class EingabeFehler extends RuntimeException
{
}

function ganzzahl(array $werte, string $name): int
{
    $text = trim((string) ($werte[$name] ?? ''));
    if (!preg_match('/^[0-9]{1,9}$/', $text)) {
        throw new EingabeFehler($name . ' muss eine positive Ganzzahl sein');
    }
    return (int) $text;
}

function text(array $werte, string $name, int $hoechstens = 100): string
{
    $text = trim((string) ($werte[$name] ?? ''));
    if ($text === '') {
        throw new EingabeFehler($name . ' fehlt');
    }
    if (strlen($text) > $hoechstens) {
        throw new EingabeFehler($name . ' ist zu lang');
    }
    return $text;
}

function ean(array $werte): string
{
    $ean = trim((string) ($werte['ean'] ?? ''));
    if (!preg_match('/^[0-9]{13}$/', $ean)) {
        throw new EingabeFehler('ean muss 13 Ziffern haben');
    }
    return $ean;
}

function aktion_ausfuehren(PDO $pdo, string $aktion, array $werte, array $nutzer, string $zeitpunkt): array
{
    switch ($aktion) {
        case 'suchen':
            return [200, ['artikel' => artikel_suchen($pdo, text($werte, 'text'))]];
        case 'artikel_anlegen':
            $satz = ganzzahl($werte, 'mwst_satz');
            if (!in_array($satz, MWST_SAETZE, true)) {
                throw new EingabeFehler('mwst_satz ist unbekannt');
            }
            $id = artikel_anlegen(
                $pdo,
                text($werte, 'name'),
                ean($werte),
                ganzzahl($werte, 'preis_cent'),
                $satz,
                isset($werte['bestand']) ? ganzzahl($werte, 'bestand') : 0
            );
            return [201, ['id' => $id]];
        case 'preis_aendern':
            $stmt = $pdo->prepare('UPDATE artikel SET preis_cent = ? WHERE id = ?');
            $stmt->execute([ganzzahl($werte, 'preis_cent'), ganzzahl($werte, 'artikel_id')]);
            return $stmt->rowCount() === 1 ? [200, []] : [404, ['fehler' => 'Artikel unbekannt']];
        case 'bestand_buchen':
            bestand_aendern($pdo, ganzzahl($werte, 'artikel_id'), ganzzahl($werte, 'menge'));
            return [200, []];
        case 'stornieren':
            $beleg = beleg_holen($pdo, ganzzahl($werte, 'beleg_id'));
            if ($beleg === null) {
                return [404, ['fehler' => 'Beleg unbekannt']];
            }
            if ($nutzer['rolle'] !== ROLLE_LEITUNG && $beleg['kassierer'] !== $nutzer['name']) {
                return [403, ['fehler' => 'Nur eigene Belege stornieren']];
            }
            stornieren($pdo, (int) $beleg['id'], $zeitpunkt);
            return [200, []];
        case 'tagesumsatz':
            $tag = text($werte, 'tag', 10);
            if (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $tag)) {
                throw new EingabeFehler('tag muss die Form JJJJ-MM-TT haben');
            }
            return [200, ['umsatz_cent' => tagesumsatz_cent($pdo, $tag)]];
    }
    return [404, ['fehler' => 'unbekannte Aktion']];
}

/** @param array{name:string, rolle:string}|null $nutzer */
function bearbeiten(PDO $pdo, string $aktion, array $werte, ?array $nutzer, string $zeitpunkt): array
{
    if ($nutzer === null) {
        return [401, ['fehler' => 'nicht angemeldet']];
    }
    if (!isset(RECHTE[$aktion])) {
        return [404, ['fehler' => 'unbekannte Aktion']];
    }
    if (!in_array($nutzer['rolle'], RECHTE[$aktion], true)) {
        return [403, ['fehler' => 'keine Berechtigung']];
    }
    try {
        return aktion_ausfuehren($pdo, $aktion, $werte, $nutzer, $zeitpunkt);
    } catch (EingabeFehler $fehler) {
        return [400, ['fehler' => $fehler->getMessage()]];
    } catch (KassenFehler $fehler) {
        return [409, ['fehler' => $fehler->getMessage()]];
    } catch (PDOException $fehler) {
        return [409, ['fehler' => 'Datensatz verletzt eine Bedingung']];
    }
}
