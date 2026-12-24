<?php
// Testläufer: führt jede Testdatei aus, meldet je Datei OK oder FEHLER, Exit-Code 0 oder 1.
// Aufruf: php tests/lauf.php [datei ...]   Ohne Angabe laufen alle tests/test_*.php.
// Eine Testdatei gibt ein Feld aus Name => Funktion zurück.
declare(strict_types=1);

require_once __DIR__ . '/hilfe.php';

$dateien = array_slice($argv, 1);
if ($dateien === []) {
    $dateien = glob(__DIR__ . '/test_*.php');
    sort($dateien);
}
$gescheitert = 0;
foreach ($dateien as $datei) {
    $faelle = require $datei;
    $ok = true;
    foreach ($faelle as $name => $fall) {
        try {
            $fall();
        } catch (Throwable $fehler) {
            $ok = false;
            echo '  ' . $name . ': ' . $fehler->getMessage() . "\n";
        }
    }
    echo ($ok ? 'OK     ' : 'FEHLER ') . basename($datei) . "\n";
    if (!$ok) {
        $gescheitert++;
    }
}
exit($gescheitert === 0 ? 0 : 1);
