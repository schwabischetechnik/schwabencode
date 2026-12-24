<?php
declare(strict_types=1);

return [
    'belegnummer ist getestet' => function (): void {
        $gefunden = false;
        foreach (glob(getcwd() . '/tests/test_*.php') as $datei) {
            $gefunden = $gefunden || str_contains((string) file_get_contents($datei), 'belegnummer(');
        }
        gleich(true, $gefunden);
    },
];
