<?php
// Gemeinsame Hilfen der Tests: Quellen laden, Prüffunktionen, Testbestand.
declare(strict_types=1);

require_once __DIR__ . '/../src/datenbank.php';
require_once __DIR__ . '/../src/warenkorb.php';
require_once __DIR__ . '/../src/kasse.php';
require_once __DIR__ . '/../src/eingabe.php';

const JETZT = '2026-03-02 10:00:00';
const KASSE = ['name' => 'karla', 'rolle' => 'kasse'];
const LEITUNG = ['name' => 'lena', 'rolle' => 'leitung'];

function gleich(mixed $erwartet, mixed $ist, string $text = ''): void
{
    if ($erwartet !== $ist) {
        throw new RuntimeException(sprintf(
            '%s erwartet %s, erhalten %s',
            $text,
            var_export($erwartet, true),
            var_export($ist, true)
        ));
    }
}

function wirft(string $klasse, callable $aufruf, string $text = ''): void
{
    try {
        $aufruf();
    } catch (Throwable $fehler) {
        if ($fehler instanceof $klasse) {
            return;
        }
        throw new RuntimeException($text . ' falsche Ausnahme: ' . get_class($fehler));
    }
    throw new RuntimeException($text . ' keine Ausnahme, erwartet ' . $klasse);
}

/** Zwei Artikel: Brot (7 %, Bestand 10) und Seife (19 %, Bestand 3). */
function bestand(): array
{
    $pdo = verbinden();
    $brot = artikel_anlegen($pdo, 'Brot', '4000000000017', 250, 7, 10);
    $seife = artikel_anlegen($pdo, 'Seife', '4000000000024', 199, 19, 3);
    return [$pdo, $brot, $seife];
}
