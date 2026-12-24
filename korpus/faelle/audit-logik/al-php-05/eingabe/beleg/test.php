<?php
declare(strict_types=1);

return [
    'umsatz eines anderen tages' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        bezahlen($pdo, $korb, 'karla', '2026-03-03 09:00:00');
        gleich(250, tagesumsatz_cent($pdo, '2026-03-03'));
    },
];
